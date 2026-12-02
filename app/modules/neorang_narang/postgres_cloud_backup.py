"""Dedicated product connection; no Core role reuse or MySQL fallback."""
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from fastapi import HTTPException


class PostgresNeorangBackupStore:
    def __init__(self, connector):
        self._connect = connector

    @contextmanager
    def transaction(self, owner):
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
                    "FROM pg_roles WHERE rolname=current_user"
                ).fetchone()
                if role != {'expected': True, 'restricted': True}:
                    raise HTTPException(503, 'Backup role rejected')
                db.execute("SELECT set_config('jesuslife.nn_owner', %s, true)", (str(owner),))
                yield db
        except psycopg.Error:
            failed = True
        if failed:
            raise HTTPException(503, 'PostgreSQL backup unavailable')

    @staticmethod
    def _consent(db, owner, create=False):
        if create:
            db.execute(
                'INSERT INTO jl_nn_backup.consents (owner_id) VALUES (%s) ON CONFLICT DO NOTHING',
                (str(owner),),
            )
        return db.execute(
            'SELECT generation,active FROM jl_nn_backup.consents WHERE owner_id=%s FOR UPDATE',
            (str(owner),),
        ).fetchone()

    def status(self, owner):
        with self.transaction(owner) as db:
            row = self._consent(db, owner)
            return row or {'generation': 0, 'active': False}

    def grant(self, owner):
        with self.transaction(owner) as db:
            row = self._consent(db, owner, create=True)
            if not row['active']:
                row = db.execute(
                    'UPDATE jl_nn_backup.consents SET generation=generation+1,active=true '
                    'WHERE owner_id=%s RETURNING generation,active', (str(owner),),
                ).fetchone()
            return row

    def revoke(self, owner):
        with self.transaction(owner) as db:
            self._consent(db, owner, create=True)
            db.execute('DELETE FROM jl_nn_backup.snapshots WHERE owner_id=%s', (str(owner),))
            return db.execute(
                'UPDATE jl_nn_backup.consents SET active=false WHERE owner_id=%s '
                'RETURNING generation,active', (str(owner),),
            ).fetchone()

    def load(self, owner):
        with self.transaction(owner) as db:
            consent = self._consent(db, owner)
            if not consent or not consent['active']:
                raise HTTPException(403, 'Backup consent required')
            row = db.execute(
                'SELECT generation,revision,envelope FROM jl_nn_backup.snapshots '
                'WHERE owner_id=%s AND generation=%s', (str(owner), consent['generation']),
            ).fetchone()
            if row is None:
                raise HTTPException(404, 'No backup')
            return row

    def save(self, owner, command):
        with self.transaction(owner) as db:
            consent = self._consent(db, owner)
            if not consent or not consent['active']:
                raise HTTPException(403, 'Backup consent required')
            if consent['generation'] != command.generation:
                raise HTTPException(409, 'Backup generation changed')
            row = db.execute(
                'SELECT generation,revision,envelope FROM jl_nn_backup.snapshots WHERE owner_id=%s',
                (str(owner),),
            ).fetchone()
            revision = row['revision'] if row else 0
            # Exact retry after lost response is safe; stale replacement remains rejected.
            if row and row['generation'] == command.generation and row['envelope'] == command.envelope:
                if command.base_revision == revision - 1:
                    return {'generation': command.generation, 'revision': revision}
            if command.base_revision != revision:
                raise HTTPException(409, 'Backup revision changed')
            revision += 1
            db.execute(
                'INSERT INTO jl_nn_backup.snapshots (owner_id,generation,revision,envelope) '
                'VALUES (%s,%s,%s,%s) ON CONFLICT (owner_id) DO UPDATE SET '
                'generation=EXCLUDED.generation,revision=EXCLUDED.revision,envelope=EXCLUDED.envelope',
                (str(owner), command.generation, revision, command.envelope),
            )
            return {'generation': command.generation, 'revision': revision}
