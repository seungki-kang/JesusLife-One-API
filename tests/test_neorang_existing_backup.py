"""Offline compatibility logic and real common-auth HTTP router tests.
SQLite bypasses transaction/RLS/role/advisory-lock checks: NOT native PG proof.
"""
import base64
from contextlib import contextmanager
import sqlite3
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from app.modules.neorang_narang.existing_backup_store import ExistingNeorangBackupStore
from app.modules.neorang_narang.cloud_backup import BackupUpdate
from tests import test_neorang_cloud_backup as original

ENVELOPE = base64.urlsafe_b64encode(b'x'*64).decode().rstrip('=')
OTHER = base64.urlsafe_b64encode(b'y'*64).decode().rstrip('=')

class SQLiteExisting(ExistingNeorangBackupStore):
    def __init__(self):
        self.db=sqlite3.connect(':memory:',check_same_thread=False)
        self.db.row_factory=sqlite3.Row
        self.db.executescript('''
          CREATE TABLE common_consents(account_id TEXT PRIMARY KEY,
            generation INTEGER NOT NULL DEFAULT 0,active BOOLEAN NOT NULL DEFAULT false,
            deletion_through INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE snapshots(account_id TEXT,generation INTEGER,revision INTEGER,envelope BLOB,
            PRIMARY KEY(account_id,generation));
          CREATE TABLE deletion_fences(account_id TEXT PRIMARY KEY,generation INTEGER);
        ''')
    @contextmanager
    def transaction(self, account):
        raw=self.db
        class DB:
            def execute(self, sql, params=()):
                sql=sql.replace('jl_nn_backup.','').replace('%s','?').replace(' FOR UPDATE','')
                sql=sql.replace('GREATEST(', 'MAX(')
                return original.Rows(raw.execute(sql,params))
        try:
            yield DB()
            raw.commit()
        except BaseException:
            raw.rollback()
            raise

class ExistingStoreTest(unittest.TestCase):
    def setUp(self):
        self.store=SQLiteExisting()
        self.addCleanup(self.store.db.close)
        self.owner=str(uuid4())
    def cmd(self, generation=1, revision=0, envelope=ENVELOPE):
        return BackupUpdate(generation=generation,base_revision=revision,envelope=envelope)
    def denied(self, code, operation):
        with self.assertRaises(HTTPException) as caught:operation()
        self.assertEqual(caught.exception.status_code,code)
    def old_snapshot(self, generation=5):
        self.store.db.execute('INSERT INTO snapshots VALUES(?,?,?,?)',
            (self.owner,generation,3,ENVELOPE.encode('ascii')))
        self.store.db.commit()
    def adopted(self, generation=5,active=True,through=0):
        # Fixture only: production API has NO automatic legacy-adoption method.
        self.store.db.execute('INSERT INTO common_consents VALUES(?,?,?,?)',
            (self.owner,generation,active,through))
        self.store.db.commit()
    def test_new_owner_explicit_consent_and_404(self):
        self.assertEqual(self.store.status(self.owner),{'generation':0,'active':False})
        self.denied(403,lambda:self.store.load(self.owner))
        self.assertEqual(self.store.grant(self.owner)['generation'],1)
        self.assertEqual(self.store.grant(self.owner)['generation'],1)
        self.denied(404,lambda:self.store.load(self.owner))
    def test_ascii_bytes_and_original_idempotency(self):
        self.store.grant(self.owner)
        self.store.save(self.owner,self.cmd())
        raw=self.store.db.execute('SELECT envelope FROM snapshots').fetchone()[0]
        self.assertEqual(raw,ENVELOPE.encode('ascii'))
        self.assertEqual(self.store.load(self.owner)['envelope'],ENVELOPE)
        self.assertEqual(self.store.save(self.owner,self.cmd(revision=90))['revision'],1)
    def test_revision_conflict_and_replacement(self):
        self.store.grant(self.owner);self.store.save(self.owner,self.cmd())
        self.denied(409,lambda:self.store.save(self.owner,self.cmd(envelope=OTHER)))
        self.assertEqual(self.store.save(self.owner,self.cmd(revision=1,envelope=OTHER))['revision'],2)
    def test_unadopted_legacy_snapshot_blocks_every_operation_unchanged(self):
        self.old_snapshot()
        for op in (self.store.status,self.store.grant,self.store.load):
            self.denied(409,lambda op=op:op(self.owner))
        self.denied(409,lambda:self.store.revoke(self.owner,generation=5))
        self.denied(409,lambda:self.store.save(self.owner,self.cmd(generation=5)))
        self.assertEqual(self.store.db.execute('SELECT envelope FROM snapshots').fetchone()[0],ENVELOPE.encode('ascii'))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM common_consents').fetchone()[0],0)
    def test_fence_only_owner_not_auto_initialized(self):
        self.store.db.execute('INSERT INTO deletion_fences VALUES(?,8)',(self.owner,));self.store.db.commit()
        self.denied(409,lambda:self.store.grant(self.owner))
    def test_adopted_same_generation_reads_old_bytes_without_rewrite(self):
        self.old_snapshot();self.adopted()
        self.assertEqual(self.store.load(self.owner)['revision'],3)
        self.assertEqual(self.store.load(self.owner)['generation'],5)
    def test_inactive_adopted_consent_cannot_restore(self):
        self.old_snapshot();self.adopted(active=False)
        self.denied(403,lambda:self.store.load(self.owner))
    def test_revoke_atomic_fence_and_regrant(self):
        self.old_snapshot();self.adopted()
        self.assertFalse(self.store.revoke(self.owner,generation=5)['active'])
        self.store.revoke(self.owner,generation=5)
        self.assertEqual(self.store.db.execute('SELECT generation FROM deletion_fences').fetchone()[0],5)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM snapshots').fetchone()[0],0)
        self.assertEqual(self.store.grant(self.owner)['generation'],6)
        self.denied(409,lambda:self.store.save(self.owner,self.cmd(generation=5)))
        self.store.save(self.owner,self.cmd(generation=6))
    def test_fence_overrides_active_consent_and_regrant_advances(self):
        self.old_snapshot();self.adopted()
        self.store.db.execute('INSERT INTO deletion_fences VALUES(?,7)',(self.owner,));self.store.db.commit()
        self.denied(403,lambda:self.store.load(self.owner))
        self.denied(403,lambda:self.store.save(self.owner,self.cmd(generation=5)))
        self.assertFalse(self.store.status(self.owner)['active'])
        self.assertEqual(self.store.grant(self.owner)['generation'],8)
    def test_revoke_does_not_reduce_fence(self):
        self.adopted();self.store.db.execute('INSERT INTO deletion_fences VALUES(?,8)',(self.owner,));self.store.db.commit()
        self.store.revoke(self.owner,generation=5)
        self.assertEqual(self.store.db.execute('SELECT generation FROM deletion_fences').fetchone()[0],8)
    def test_revoke_failure_rolls_back_fence_and_deletion(self):
        self.old_snapshot();self.adopted()
        self.store.db.execute("CREATE TRIGGER fail_revoke BEFORE UPDATE ON common_consents BEGIN SELECT RAISE(ABORT,'test'); END;")
        with self.assertRaises(sqlite3.IntegrityError):self.store.revoke(self.owner,generation=5)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM deletion_fences').fetchone()[0],0)
        self.assertEqual(self.store.load(self.owner)['revision'],3)
    def test_different_owner_cannot_read_existing_snapshot(self):
        self.old_snapshot();self.adopted()
        other=str(uuid4());self.store.grant(other)
        self.denied(404,lambda:self.store.load(other))
    def test_legacy_database_size_limit_preserved(self):
        self.store.grant(self.owner)
        self.denied(422,lambda:self.store.save(self.owner,self.cmd(envelope='A'*40)))
        self.denied(422,lambda:self.store.save(self.owner,self.cmd(envelope='A'*1048577)))


    def test_old_revoke_replay_keeps_later_grant_and_snapshot(self):
        self.store.grant(self.owner)
        self.store.revoke(self.owner,generation=1)
        self.assertEqual(self.store.grant(self.owner)['generation'],2)
        self.store.save(self.owner,self.cmd(generation=2))
        self.assertTrue(self.store.revoke(self.owner,generation=1)['active'])
        self.assertEqual(self.store.load(self.owner)['generation'],2)
        self.assertEqual(self.store.db.execute('SELECT generation FROM deletion_fences').fetchone()[0],1)

    def test_future_revoke_rejected_without_writes(self):
        self.store.grant(self.owner)
        self.denied(409,lambda:self.store.revoke(self.owner,generation=2))
        self.assertTrue(self.store.status(self.owner)['active'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM deletion_fences').fetchone()[0],0)

    def test_invalid_generation_rejected(self):
        for value in (True,0,-1,'1',None):
            self.denied(422,lambda value=value:self.store.revoke(self.owner,generation=value))

class ExistingHttpTest(original.BackupHttpTest):
    def setUp(self):
        p=patch.object(original,'SQLiteBackup',SQLiteExisting)
        p.start();self.addCleanup(p.stop)
        p=patch.object(original,'ENVELOPE',ENVELOPE)
        p.start();self.addCleanup(p.stop)
        super().setUp()

    def test_full_http_consent_backup_revoke_and_logout(self):
        p=self.prefix;h=self.headers
        self.assertEqual(self.client.get(p+'/record-backup',headers=h).status_code,403)
        self.assertEqual(self.client.post(p+'/backup-consent',headers=h).status_code,200)
        body={'generation':1,'base_revision':0,'envelope':ENVELOPE}
        self.assertEqual(self.client.put(p+'/record-backup',headers=h,json=body).status_code,200)
        self.assertEqual(self.client.get(p+'/record-backup',headers=h).json()['envelope'],ENVELOPE)
        self.assertEqual(self.client.request('DELETE',p+'/backup-consent',headers=h,json={'generation':1}).status_code,200)
        self.assertEqual(self.client.get(p+'/record-backup',headers=h).status_code,403)
        self.assertEqual(self.client.post(p+'/logout',headers=h).status_code,204)
        self.assertEqual(self.client.post(p+'/backup-consent',headers=h).status_code,401)

    def test_missing_invalid_or_future_generation_cannot_revoke(self):
        p=self.prefix+'/backup-consent';h=self.headers
        self.client.post(p,headers=h)
        for body in (None,{'generation':True},{'generation':0},{'generation':1,'owner':'private-marker'}):
            reply=self.client.request('DELETE',p,headers=h,json=body)
            self.assertEqual(reply.status_code,422)
            self.assertNotIn('private-marker',reply.text)
        self.assertEqual(self.client.request('DELETE',p,headers=h,json={'generation':2}).status_code,409)
        self.assertTrue(self.client.get(p,headers=h).json()['active'])

    def test_old_revoke_replay_preserves_new_backup_over_http(self):
        p=self.prefix;h=self.headers
        self.client.post(p+'/backup-consent',headers=h)
        revoke=lambda generation:self.client.request('DELETE',p+'/backup-consent',headers=h,json={'generation':generation})
        self.assertEqual(revoke(1).status_code,200)
        self.assertEqual(self.client.post(p+'/backup-consent',headers=h).json()['generation'],2)
        self.assertEqual(self.client.put(p+'/record-backup',headers=h,json={
            'generation':2,'base_revision':0,'envelope':ENVELOPE}).status_code,200)
        self.assertTrue(revoke(1).json()['active'])
        self.assertEqual(self.client.get(p+'/record-backup',headers=h).json()['generation'],2)

class RuntimeGuardTest(unittest.TestCase):
    def fake(self, *, restricted=True, ready=True):
        class DB:
            autocommit=False
            row_factory=None
            calls=[]
            def __enter__(self):return self
            def __exit__(self,*args):return False
            def execute(self,sql,params=()):
                self.calls.append(sql)
                if 'FROM pg_roles' in sql:
                    value={'expected':True,'restricted':restricted}
                elif 'common_backup_readiness' in sql:
                    value={'version':1,'legacy_writers_stopped':ready,'identity_reviewed':ready}
                else:value=None
                class Result:
                    def fetchone(self):return value
                return Result()
        return DB()
    def test_unready_database_blocked_before_owner_or_advisory_lock(self):
        db=self.fake(ready=False)
        with self.assertRaises(HTTPException) as error:
            with ExistingNeorangBackupStore(lambda:db).transaction(uuid4()):
                self.fail('unready transaction must not yield')
        self.assertEqual(error.exception.status_code,503)
        self.assertFalse(any('pg_advisory' in s or 'set_config' in s for s in db.calls))
    def test_privileged_role_rejected(self):
        db=self.fake(restricted=False)
        with self.assertRaises(HTTPException):
            with ExistingNeorangBackupStore(lambda:db).transaction(uuid4()):
                self.fail('privileged transaction must not yield')
    def test_database_failure_does_not_expose_detail(self):
        import psycopg
        def broken():raise psycopg.OperationalError('private-credential-example')
        with self.assertRaises(HTTPException) as caught:
            with ExistingNeorangBackupStore(broken).transaction(uuid4()):pass
        self.assertEqual(caught.exception.status_code,503)
        self.assertNotIn('private-credential-example',str(caught.exception.detail))
