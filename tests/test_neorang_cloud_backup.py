"""Offline HTTP/auth and SQLite dialect store rehearsal; not PostgreSQL/RLS proof."""
import base64
from contextlib import contextmanager
from dataclasses import replace
import sqlite3
from uuid import uuid4
import unittest

from fastapi import HTTPException
from app.modules.neorang_narang.cloud_backup import BackupUpdate, backup_router
from app.modules.neorang_narang.postgres_cloud_backup import PostgresNeorangBackupStore
from app.core.common_mobile_auth import install_common_mobile
from tests import test_mobile_app_session_boundary as boundary

ENVELOPE = base64.urlsafe_b64encode(b'x' * 40).decode().rstrip('=')


class Rows:
    def __init__(self, cursor): self.cursor = cursor
    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None
    def fetchall(self): return [dict(r) for r in self.cursor.fetchall()]


class SQLiteBackup(PostgresNeorangBackupStore):
    def __init__(self):
        self.db = sqlite3.connect(':memory:', check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          PRAGMA foreign_keys=ON;
          CREATE TABLE consents(owner_id TEXT PRIMARY KEY,generation INTEGER DEFAULT 0,
            active BOOLEAN DEFAULT false,UNIQUE(owner_id,generation));
          CREATE TABLE snapshots(owner_id TEXT PRIMARY KEY,generation INTEGER,
            revision INTEGER,envelope TEXT,
            FOREIGN KEY(owner_id,generation) REFERENCES consents(owner_id,generation));
        ''')
    @contextmanager
    def transaction(self, owner):
        raw = self.db
        class DB:
            def execute(self, sql, params=()):
                return Rows(raw.execute(sql.replace('jl_nn_backup.', '').replace('%s','?')
                    .replace(' FOR UPDATE',''), params))
        try:
            yield DB()
            raw.commit()
        except BaseException:
            raw.rollback()
            raise


class BackupStoreTest(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteBackup()
        self.addCleanup(self.store.db.close)
        self.owner = uuid4()

    def command(self, revision=0, generation=1, envelope=ENVELOPE):
        return BackupUpdate(generation=generation, base_revision=revision, envelope=envelope)

    def test_explicit_consent_and_absent_backup(self):
        self.assertFalse(self.store.status(self.owner)['active'])
        with self.assertRaises(HTTPException) as error: self.store.load(self.owner)
        self.assertEqual(error.exception.status_code,403)
        self.assertEqual(self.store.grant(self.owner)['generation'],1)
        self.assertEqual(self.store.grant(self.owner)['generation'],1)
        with self.assertRaises(HTTPException) as error: self.store.load(self.owner)
        self.assertEqual(error.exception.status_code,404)

    def test_exact_retry_and_revision_fence(self):
        self.store.grant(self.owner)
        self.assertEqual(self.store.save(self.owner,self.command())['revision'],1)
        self.assertEqual(self.store.save(self.owner,self.command())['revision'],1)
        other=base64.urlsafe_b64encode(b'y'*40).decode().rstrip('=')
        with self.assertRaises(HTTPException) as error:
            self.store.save(self.owner,self.command(envelope=other))
        self.assertEqual(error.exception.status_code,409)
        self.assertEqual(self.store.save(self.owner,self.command(1,envelope=other))['revision'],2)
        self.assertEqual(self.store.load(self.owner)['envelope'],other)

    def test_revoke_deletes_and_fences_old_generation(self):
        self.store.grant(self.owner)
        self.store.save(self.owner,self.command())
        self.assertFalse(self.store.revoke(self.owner)['active'])
        self.assertEqual(self.store.grant(self.owner)['generation'],2)
        with self.assertRaises(HTTPException) as error:
            self.store.save(self.owner,self.command())
        self.assertEqual(error.exception.status_code,409)
        with self.assertRaises(HTTPException) as error:self.store.load(self.owner)
        self.assertEqual(error.exception.status_code,404)

    def test_distinct_owner_cannot_read_or_replace(self):
        self.store.grant(self.owner);self.store.save(self.owner,self.command())
        other=uuid4();self.store.grant(other)
        with self.assertRaises(HTTPException) as error:self.store.load(other)
        self.assertEqual(error.exception.status_code,404)
        self.store.save(other,self.command())
        self.assertEqual(self.store.load(self.owner)['revision'],1)


class BackupHttpTest(unittest.TestCase):
    def setUp(self):
        fixture = boundary.MobileAppSessionBoundaryTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.store = SQLiteBackup()
        self.addCleanup(self.store.db.close)
        # Rebuild actual registration with opt-in factory using fixture runtime.
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.core.common_mobile_auth import MobileRegistration
        from types import SimpleNamespace
        from tests.test_mobile_app_session_boundary import MemoryStore,NOW
        from app.core.auth0_poc import PocTokenPolicy
        record=fixture.records[fixture.credentials['neorang_narang']]
        token=record['token']
        runtime=SimpleNamespace(store=MemoryStore('neorang_narang',fixture.records),
            now=lambda:NOW,provider=SimpleNamespace(verify_access=lambda raw,**_:fixture.records[raw]['token']),
            config=SimpleNamespace(policy=PocTokenPolicy(token.issuer,'urn:synthetic-api',
                frozenset({token.client_id}))))
        app=FastAPI()
        install_common_mobile(app,[MobileRegistration('neorang_narang',token.client_id,runtime,True,
            lambda owner:backup_router(owner,self.store))])
        self.client=TestClient(app);self.addCleanup(self.client.close)
        self.prefix='/api/v1/mobile/neorang-narang'
        self.headers=fixture.headers('neorang_narang')

    def test_authentication_and_foreign_app_denied(self):
        for headers in ({}, self.fixture.headers('life_diary')):
            for method,path in (('GET','/record-backup'),('POST','/backup-consent')):
                self.assertEqual(self.client.request(method,self.prefix+path,headers=headers).status_code,401)

    def test_full_http_consent_backup_revoke_and_logout(self):
        p=self.prefix;h=self.headers
        self.assertEqual(self.client.get(p+'/record-backup',headers=h).status_code,403)
        self.assertEqual(self.client.post(p+'/backup-consent',headers=h).status_code,200)
        body={'generation':1,'base_revision':0,'envelope':ENVELOPE}
        self.assertEqual(self.client.put(p+'/record-backup',headers=h,json=body).status_code,200)
        reply=self.client.get(p+'/record-backup',headers=h)
        self.assertEqual(reply.json()['envelope'],ENVELOPE)
        self.assertEqual(reply.headers['cache-control'],'no-store')
        self.assertEqual(self.client.delete(p+'/backup-consent',headers=h).status_code,200)
        self.assertEqual(self.client.get(p+'/record-backup',headers=h).status_code,403)
        self.assertEqual(self.client.post(p+'/logout',headers=h).status_code,204)
        self.assertEqual(self.client.post(p+'/backup-consent',headers=h).status_code,401)

    def test_invalid_payload_no_sensitive_echo(self):
        self.client.post(self.prefix+'/backup-consent',headers=self.headers)
        for body in (
            {'generation':True,'base_revision':0,'envelope':ENVELOPE},
            {'generation':1,'base_revision':0,'envelope':ENVELOPE,'owner':'private-input'},
            {'generation':1,'base_revision':0,'envelope':'B'*39},
        ):
            reply=self.client.put(self.prefix+'/record-backup',headers=self.headers,json=body)
            self.assertEqual(reply.status_code,422)
            self.assertNotIn('private-input',reply.text)

    def test_default_authentication_has_no_backup_route(self):
        self.assertEqual(self.fixture.client.get(self.prefix+'/record-backup',
            headers=self.headers).status_code,404)
