"""Actual HTTP route guards with synthetic in-memory sessions; not JWT/DB tests."""
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.auth0_poc import AppSession, VerifiedAccess, PocTokenPolicy, denied
from app.core.common_mobile_auth import CommonMobileAuthStore, MobileRegistration, PROFILES, install_common_mobile

APPS=('life_diary','neorang_narang')
NOW=1_800_000_000
ACCOUNT=UUID('11111111-1111-4111-8111-111111111111')


class MemoryStore(CommonMobileAuthStore):
    # Deliberately expose either synthetic row to the router: HTTP must still
    # reject a foreign app credential independently of PostgreSQL filtering.
    def __init__(self, app_id, records):
        self._app_id=app_id
        self.records=records

    def cookie_token(self, credential, *, now):
        if credential not in self.records: raise denied()
        record=self.records[credential]
        return credential,dict(record['row'])

    def lookup(self, fingerprint):
        return next((r['session'] for r in self.records.values()
                     if r['token'].fingerprint==fingerprint),None)

    @contextmanager
    def transaction(self):
        store=self
        class DB:
            def execute(self, sql, params):
                if not sql.startswith('UPDATE app_sessions SET revoked_at='):
                    raise AssertionError('Unexpected synthetic write')
                _,sid,app=params
                for record in store.records.values():
                    if record['row']['session_id']==sid and record['row']['app_id']==app:
                        record['session']=replace(record['session'],revoked=True,
                                                  version=record['session'].version+1)
        yield DB()


class MobileAppSessionBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.credentials={'life_diary':'l'*43,'neorang_narang':'n'*43}
        self.records={}
        app=FastAPI()
        registrations=[]
        for number,app_id in enumerate(APPS,2):
            client_id='synthetic-'+app_id
            session=AppSession(UUID(f'{number:08d}-1111-4111-8111-111111111111'),ACCOUNT,
                'https://synthetic.auth0.com/','synthetic-person',client_id,NOW+300,consent_active=False)
            token=VerifiedAccess(session.issuer,session.subject,client_id,bytes([number])*32,
                                 NOW+300,frozenset({'openid'}))
            credential=self.credentials[app_id]
            self.records[credential]={'row':{'app_id':app_id.encode(),'client_id':client_id.encode(),
                'session_id':str(session.session_id)},'session':session,'token':token}
            def verify(raw, *, now):
                return self.records[raw]['token']
            runtime=SimpleNamespace(store=MemoryStore(app_id,self.records),now=lambda:NOW,
                provider=SimpleNamespace(verify_access=verify),
                config=SimpleNamespace(policy=PocTokenPolicy(session.issuer,'urn:synthetic-api',frozenset({client_id}))))
            registrations.append(MobileRegistration(app_id,client_id,runtime,True))
        install_common_mobile(app,registrations)
        self.client=TestClient(app)
        self.addCleanup(self.client.close)

    def headers(self, app_id):
        return {'Authorization':'Bearer '+self.credentials[app_id]}

    def session(self, target, credential_app):
        return self.client.get(PROFILES[target][0]+'/session',headers=self.headers(credential_app))

    def logout(self, target, credential_app):
        return self.client.post(PROFILES[target][0]+'/logout',headers=self.headers(credential_app))

    def test_own_sessions_resolve_same_common_identity_without_consent(self):
        for app in APPS:
            response=self.session(app,app)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json(),{'sub':str(ACCOUNT),'app_id':app})

    def test_foreign_session_denied_in_both_directions(self):
        for target,other in (APPS,APPS[::-1]):
            self.assertEqual(self.session(target,other).status_code,401)

    def test_foreign_logout_denied_and_both_sessions_preserved(self):
        for target,other in (APPS,APPS[::-1]):
            self.assertEqual(self.logout(target,other).status_code,401)
        for app in APPS: self.assertEqual(self.session(app,app).status_code,200)

    def test_neorang_logout_does_not_revoke_life_diary(self):
        self.assertEqual(self.logout('neorang_narang','neorang_narang').status_code,204)
        self.assertEqual(self.session('neorang_narang','neorang_narang').status_code,401)
        self.assertEqual(self.session('life_diary','life_diary').status_code,200)

    def test_query_and_header_cannot_override_foreign_app_binding(self):
        response=self.client.get(PROFILES['life_diary'][0]+'/session?app_id=neorang_narang',
            headers=self.headers('neorang_narang')|{'X-App-Id':'neorang_narang'})
        self.assertEqual(response.status_code,401)

    def test_wrong_client_binding_denied_even_with_matching_app(self):
        self.records[self.credentials['neorang_narang']]['row']['client_id']=b'synthetic-life_diary'
        self.assertEqual(self.session('neorang_narang','neorang_narang').status_code,401)

    def test_unauthenticated_and_bible_routes_not_enabled(self):
        self.assertEqual(self.client.get(PROFILES['life_diary'][0]+'/session').status_code,401)
        self.assertEqual(self.client.get('/api/v1/mobile/jl-bible/session').status_code,404)
        self.assertEqual(self.client.post('/api/v1/mobile/life-diary/backup').status_code,404)
