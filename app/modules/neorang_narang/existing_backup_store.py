"""Existing UUID/bytea snapshots, with PostgreSQL consent and deletion fences.

No MySQL fallback. Existing owners require verified consent/identity adoption;
there is deliberately no automatic adoption or latest-generation recovery.
"""
from contextlib import contextmanager
from uuid import UUID

from fastapi import HTTPException
import psycopg
from psycopg.rows import dict_row


class ExistingNeorangBackupStore:
    requires_revoke_generation = True
    def __init__(self, connector):
        self._connect = connector

    @contextmanager
    def transaction(self, account):
        account = str(UUID(str(account)))
        failed = False
        try:
            with self._connect() as db:
                if db.autocommit:
                    raise HTTPException(503, 'Backup transaction required')
                db.row_factory = dict_row
                db.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED')
                db.execute('SET LOCAL search_path TO pg_catalog, pg_temp')
                role = db.execute(
                    "SELECT current_user='jl_nn_backup_runtime' AS expected, "
                    "NOT rolsuper AND NOT rolbypassrls AND NOT rolcreatedb AND NOT rolcreaterole "
                    "AND NOT rolreplication AND NOT rolinherit AS restricted "
                    "FROM pg_roles WHERE rolname=current_user").fetchone()
                if role != {'expected': True, 'restricted': True}:
                    raise HTTPException(503, 'Backup role rejected')
                ready = db.execute(
                    'SELECT version,legacy_writers_stopped,identity_reviewed '
                    'FROM jl_nn_backup.common_backup_readiness WHERE singleton=true').fetchone()
                if ready != {'version': 1, 'legacy_writers_stopped': True, 'identity_reviewed': True}:
                    raise HTTPException(503, 'Existing backup migration not ready')
                db.execute("SELECT set_config('jesuslife.account_id', %s, true)", (account,))
                # Also serializes first-consent creation; legacy writers do NOT use
                # this lock and must have been stopped before readiness activation.
                db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 941307))', (account,))
                yield db
        except psycopg.Error:
            failed = True
        if failed:
            raise HTTPException(503, 'PostgreSQL backup unavailable')

    @staticmethod
    def _row(db, account, create=False):
        row = db.execute('SELECT generation,active,deletion_through FROM jl_nn_backup.common_consents '
            'WHERE account_id=%s FOR UPDATE', (str(account),)).fetchone()
        if row is None:
            legacy = db.execute(
                'SELECT EXISTS(SELECT 1 FROM jl_nn_backup.snapshots WHERE account_id=%s) '
                'OR EXISTS(SELECT 1 FROM jl_nn_backup.deletion_fences WHERE account_id=%s) AS found',
                (str(account), str(account))).fetchone()
            if legacy['found']:
                raise HTTPException(409, 'Existing consent and identity migration required')
            if create:
                row = db.execute('INSERT INTO jl_nn_backup.common_consents(account_id) VALUES (%s) '
                    'RETURNING generation,active,deletion_through', (str(account),)).fetchone()
        return row

    @staticmethod
    def _fence(db, account):
        row = db.execute('SELECT generation FROM jl_nn_backup.deletion_fences WHERE account_id=%s',
                         (str(account),)).fetchone()
        return row['generation'] if row else 0

    @classmethod
    def _authorized(cls, db, account):
        row = cls._row(db, account)
        if (not row or not row['active'] or
                row['generation'] <= max(row['deletion_through'], cls._fence(db, account))):
            raise HTTPException(403, 'Backup consent required')
        return row

    def status(self, account):
        with self.transaction(account) as db:
            row = self._row(db, account)
            if not row:
                return {'generation': 0, 'active': False}
            return {'generation': row['generation'], 'active': bool(row['active']) and
                row['generation'] > max(row['deletion_through'], self._fence(db, account))}

    def grant(self, account):
        with self.transaction(account) as db:
            row = self._row(db, account, create=True)
            floor = max(row['deletion_through'], self._fence(db, account))
            if not row['active'] or row['generation'] <= floor:
                row = db.execute('UPDATE jl_nn_backup.common_consents SET generation=%s,active=true '
                    'WHERE account_id=%s RETURNING generation,active',
                    (max(row['generation'], floor) + 1, str(account))).fetchone()
            return {'generation': row['generation'], 'active': bool(row['active'])}

    def revoke(self, account, *, generation):
        if type(generation) is not int or generation < 1:
            raise HTTPException(422, 'Invalid consent generation')
        with self.transaction(account) as db:
            row = self._row(db, account, create=False)
            if not row or generation > row['generation']:
                raise HTTPException(409, 'Consent conflict')
            # Replaying an old deletion must not revoke a later explicit grant.
            active = bool(row['active']) and generation != row['generation']
            through = max(generation, row['deletion_through'], self._fence(db, account))
            active = active and row['generation'] > through
            db.execute('INSERT INTO jl_nn_backup.deletion_fences AS fence(account_id,generation) '
                'VALUES (%s,%s) ON CONFLICT(account_id) DO UPDATE SET '
                'generation=GREATEST(fence.generation,EXCLUDED.generation)', (str(account), through))
            db.execute('DELETE FROM jl_nn_backup.snapshots WHERE account_id=%s AND generation<=%s',
                       (str(account), through))
            result = db.execute('UPDATE jl_nn_backup.common_consents SET active=%s,deletion_through=%s '
                'WHERE account_id=%s RETURNING generation,active', (active, through, str(account))).fetchone()
            return {'generation': result['generation'], 'active': bool(result['active'])}

    def load(self, account):
        with self.transaction(account) as db:
            consent = self._authorized(db, account)
            row = db.execute('SELECT generation,revision,envelope FROM jl_nn_backup.snapshots '
                'WHERE account_id=%s AND generation=%s', (str(account), consent['generation'])).fetchone()
            if row is None:
                raise HTTPException(404, 'No backup')
            try:
                envelope = bytes(row['envelope']).decode('ascii')
            except (UnicodeError, TypeError):
                raise HTTPException(503, 'Stored backup unavailable') from None
            return {'generation': row['generation'], 'revision': row['revision'], 'envelope': envelope}

    def save(self, account, command):
        try:
            encoded = command.envelope.encode('ascii')
        except UnicodeError:
            raise HTTPException(422, 'Invalid backup envelope') from None
        if not 64 <= len(encoded) <= 1048576:
            raise HTTPException(422, 'Invalid backup envelope size')
        with self.transaction(account) as db:
            consent = self._authorized(db, account)
            if consent['generation'] != command.generation:
                raise HTTPException(409, 'Consent generation changed')
            row = db.execute('SELECT revision,envelope FROM jl_nn_backup.snapshots '
                'WHERE account_id=%s AND generation=%s', (str(account), command.generation)).fetchone()
            revision = row['revision'] if row else 0
            # Preserve original same-envelope retry semantics; no snapshot mutation.
            if row and bytes(row['envelope']) == encoded:
                return {'generation': command.generation, 'revision': revision}
            if command.base_revision != revision:
                raise HTTPException(409, 'Backup revision changed')
            if row:
                db.execute('UPDATE jl_nn_backup.snapshots SET revision=%s,envelope=%s '
                    'WHERE account_id=%s AND generation=%s',
                    (revision + 1, encoded, str(account), command.generation))
            else:
                db.execute('INSERT INTO jl_nn_backup.snapshots(account_id,generation,revision,envelope) '
                    'VALUES (%s,%s,1,%s)', (str(account), command.generation, encoded))
            return {'generation': command.generation, 'revision': revision + 1}
