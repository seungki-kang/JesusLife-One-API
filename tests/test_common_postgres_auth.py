"""Candidate common broker tests. Real DB cases require a disposable harness."""
import hmac
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.postgres_common_auth import PostgresCommonAuthStore
from app.core.auth0_poc import VerifiedAccess, PocTokenPolicy
from app.core.core_store import utc

ADMIN_CONNECT = None
RUNTIME_CONNECT = None
NOW = 1_800_000_000
CLIENT = 'synthetic-common-app'
CALLBACK = 'http://127.0.0.1:8000/api/v1/auth/callback/web'
ISSUER = 'https://synthetic-common.auth0.com/'


class CommonAuthConstructionTest(unittest.TestCase):
    def test_explicit_connector_and_registered_app_required(self):
        for app, connector in [('untrusted', lambda: None), ('churchos', None)]:
            with self.assertRaises(ValueError):
                PostgresCommonAuthStore(b'a' * 32, b'b' * 32,
                                        connector=connector, app_id=app)
        with self.assertRaises(TypeError):
            PostgresCommonAuthStore(b'a' * 32, b'b' * 32, app_id='churchos')

    def test_failure_does_not_fall_back_or_expose_connection_details(self):
        def fail():
            raise psycopg.OperationalError('synthetic-secret-must-not-escape')
        store = PostgresCommonAuthStore(b'a' * 32, b'b' * 32,
                                        connector=fail, app_id='churchos')
        with patch('app.core.core_store.connect_core') as legacy, \
                patch('app.core.core_store.dotenv_values', side_effect=AssertionError('Legacy settings accessed')), \
                patch('pymysql.connect', side_effect=AssertionError('MySQL accessed')) as mysql:
            with self.assertRaises(HTTPException) as error:
                with store.transaction():
                    self.fail('Failed DB connector yielded a connection')
        legacy.assert_not_called()
        mysql.assert_not_called()
        self.assertEqual(error.exception.status_code, 503)
        self.assertNotIn('synthetic-secret', str(error.exception))
        self.assertIsNone(error.exception.__context__)


class CommonAuthPostgresTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ADMIN_CONNECT is None or RUNTIME_CONNECT is None:
            raise unittest.SkipTest('Disposable common auth PostgreSQL harness required')

    def setUp(self):
        self.key, self.hmac_key = secrets.token_bytes(32), secrets.token_bytes(32)
        self.store = self.make_store('churchos')

    def make_store(self, app):
        return PostgresCommonAuthStore(self.key, self.hmac_key,
                                        connector=RUNTIME_CONNECT, app_id=app)

    def start(self, store=None, client=CLIENT, redirect=CALLBACK):
        store = store or self.store
        state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        store.begin_login(state=state, browser=browser, nonce=secrets.token_urlsafe(32),
                          verifier=secrets.token_urlsafe(32), client_id=client,
                          redirect_uri=redirect, now=NOW)
        return state, browser

    def finish(self, state, browser, subject, store=None):
        store = store or self.store
        raw = secrets.token_urlsafe(32)
        # Deliberately synthetic verified-contract input; signature validation is
        # exercised separately by the actual callback protocol fixture below.
        token = VerifiedAccess(ISSUER, subject, CLIENT,
            hmac.digest(self.hmac_key, raw.encode(), 'sha256'), NOW + 600, frozenset())
        result = store.complete_login(state=state, browser=browser, token=token,
                                      raw_token=raw, now=NOW)
        return (*result, token)

    def login(self, subject=None, store=None):
        store = store or self.store
        state, browser = self.start(store)
        store.claim_login(state=state, browser=browser, now=NOW)
        return self.finish(state, browser, subject or str(uuid4()), store)

    def test_existing_identity_keeps_account_uuid(self):
        subject, account = str(uuid4()), str(uuid4())
        with ADMIN_CONNECT() as db:
            db.execute('INSERT INTO jl_core_auth.accounts(account_id,created_at) VALUES (%s,%s)',
                       (account, utc(NOW)))
            db.execute('INSERT INTO jl_core_auth.external_identities VALUES (%s,%s,%s,%s)',
                       (ISSUER.encode(), subject.encode(), account, utc(NOW)))
        _, _, result, _ = self.login(subject)
        self.assertEqual(str(result), account)

    def test_same_identity_two_apps_common_account_isolated_sessions(self):
        subject = str(uuid4())
        a_cookie, _, account_a, token_a = self.login(subject)
        bible = self.make_store('jl_bible')
        b_cookie, _, account_b, _ = self.login(subject, bible)
        self.assertEqual(account_a, account_b)
        self.assertNotEqual(a_cookie, b_cookie)
        self.assertIsNone(bible.lookup(token_a.fingerprint))
        with self.assertRaises(HTTPException):
            bible.cookie_token(a_cookie, now=NOW)

    def test_app_context_cannot_claim_another_apps_state(self):
        state, browser = self.start()
        with self.assertRaises(HTTPException):
            self.make_store('jl_bible').claim_login(state=state, browser=browser, now=NOW)
        self.store.claim_login(state=state, browser=browser, now=NOW)

    def test_wrong_browser_and_expired_or_replayed_state_rejected(self):
        state, browser = self.start()
        for candidate, now in [(str(uuid4()), NOW), (browser, NOW + 301)]:
            with self.assertRaises(HTTPException):
                self.store.claim_login(state=state, browser=candidate, now=now)
        self.store.claim_login(state=state, browser=browser, now=NOW)
        with self.assertRaises(HTTPException):
            self.store.claim_login(state=state, browser=browser, now=NOW)

    def test_unregistered_client_and_callback_rejected(self):
        for client, redirect in [('unknown-client', CALLBACK), (CLIENT, CALLBACK + '/untrusted')]:
            with self.assertRaises(HTTPException) as error:
                self.start(client=client, redirect=redirect)
            self.assertEqual(error.exception.status_code, 503)

    def test_logout_revokes_only_its_session(self):
        subject = str(uuid4())
        cookie, csrf, account, token = self.login(subject)
        bible = self.make_store('jl_bible')
        _, _, other_account, other_token = self.login(subject, bible)
        self.assertEqual(account, other_account)
        self.store.logout(cookie, csrf, now=NOW)
        self.assertTrue(self.store.lookup(token.fingerprint).revoked)
        self.assertFalse(bible.lookup(other_token.fingerprint).revoked)
        with self.assertRaises(HTTPException):
            self.store.cookie_token(cookie, now=NOW)

    def test_pending_deletion_rejects_login_and_invalidates_existing_binding(self):
        subject = str(uuid4())
        _, _, account, token = self.login(subject)
        with ADMIN_CONNECT() as db:
            db.execute("UPDATE jl_core_auth.accounts SET status='deletion_pending', "
                       'security_version=security_version+1 WHERE account_id=%s', (str(account),))
        self.assertFalse(self.store.lookup(token.fingerprint).account_active)
        with self.assertRaises(HTTPException):
            self.login(subject)

    def test_no_app_context_means_no_sessions_and_writes_rejected(self):
        self.login()
        with RUNTIME_CONNECT() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM jl_core_auth.app_sessions').fetchone(), (0,))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute("INSERT INTO jl_core_auth.product_consents "
                           '(account_id,product,purpose,policy_version,generation,granted_at) '
                           'VALUES (%s,%s,%s,%s,1,%s)',
                           (str(uuid4()), b'churchos', b'test', b'v1', utc(NOW)))

    def test_no_elevated_runtime_and_no_schema_or_identity_mutation(self):
        with RUNTIME_CONNECT() as db:
            self.assertEqual(db.execute('SELECT rolsuper,rolbypassrls FROM pg_roles '
                                       'WHERE rolname=current_user').fetchone(), (False, False))
            self.assertEqual(db.execute("SELECT has_schema_privilege(current_user, 'jl_core_auth', 'CREATE'), "
                "has_table_privilege(current_user, 'jl_core_auth.accounts', 'DELETE'), "
                "has_column_privilege(current_user, 'jl_core_auth.accounts', 'status', 'UPDATE'), "
                "has_table_privilege(current_user, 'jl_core_auth.external_identities', 'UPDATE')").fetchone(),
                (False, False, False, False))

    def test_cross_app_completion_override_denied_before_db(self):
        with self.assertRaises(HTTPException):
            self.store.complete_login(app_id='jl_bible')

    def test_administrator_and_autocommit_connectors_rejected(self):
        def autocommit():
            db = RUNTIME_CONNECT()
            db.autocommit = True
            return db
        for connector in (ADMIN_CONNECT, autocommit):
            store = PostgresCommonAuthStore(self.key, self.hmac_key,
                                            connector=connector, app_id='churchos')
            with self.assertRaises(HTTPException) as error:
                self.start(store)
            self.assertEqual(error.exception.status_code, 503)

    def test_failed_handoff_rolls_back_account_session_and_token(self):
        state, browser = self.start()
        self.store.claim_login(state=state, browser=browser, now=NOW)
        subject, raw = str(uuid4()), secrets.token_urlsafe(32)
        token = VerifiedAccess(ISSUER, subject, CLIENT,
            hmac.digest(self.hmac_key, raw.encode(), 'sha256'), NOW + 600, frozenset())
        def reject(*args):
            raise HTTPException(401, 'Synthetic handoff rejected')
        with self.assertRaises(HTTPException):
            self.store.complete_login(state=state, browser=browser, token=token,
                raw_token=raw, now=NOW, handoff=reject)
        with ADMIN_CONNECT() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM jl_core_auth.external_identities '
                'WHERE provider_subject=%s', (subject.encode(),)).fetchone(), (0,))
            self.assertEqual(db.execute('SELECT count(*) FROM jl_core_auth.session_access_tokens '
                'WHERE fingerprint=%s', (token.fingerprint,)).fetchone(), (0,))
        self.finish(state, browser, subject)

    def test_concurrent_same_identity_keeps_one_account(self):
        subject, barrier = str(uuid4()), Barrier(2)
        prepared = [self.start() for _ in range(2)]
        for state, browser in prepared:
            self.store.claim_login(state=state, browser=browser, now=NOW)
        def complete(pair):
            barrier.wait(timeout=5)
            return self.finish(*pair, subject)[2]
        with ThreadPoolExecutor(max_workers=2) as pool:
            accounts = list(pool.map(complete, prepared))
        self.assertEqual(accounts[0], accounts[1])
        with ADMIN_CONNECT() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM jl_core_auth.external_identities '
                'WHERE provider_subject=%s', (subject.encode(),)).fetchone(), (1,))

    def test_missing_app_context_is_not_retained_on_reused_transaction(self):
        # set_config(..., true) expires at transaction end even before a pool is
        # introduced. A new transaction on the same connection has no app access.
        self.login()
        with RUNTIME_CONNECT() as db:
            with db.transaction():
                db.execute("SELECT set_config('jesuslife.auth_app_id', 'churchos', true)")
                self.assertGreater(db.execute('SELECT count(*) FROM jl_core_auth.app_sessions').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM jl_core_auth.app_sessions').fetchone(), (0,))

    def test_postgres_consent_upsert_is_not_backup_permission(self):
        nn = self.make_store('neorang_narang')
        _, _, account, token = self.login(store=nn)
        self.assertFalse(nn.lookup(token.fingerprint).consent_active)
        nn.grant_consent(account, now=NOW)
        nn.grant_consent(account, now=NOW)
        self.assertTrue(nn.lookup(token.fingerprint).consent_active)
        with nn.transaction() as db:
            self.assertEqual(db.execute('SELECT generation FROM product_consents WHERE account_id=%s',
                                        (str(account),)).fetchone(), {'generation': 2})
        with self.assertRaises(HTTPException):
            self.store.grant_consent(account, now=NOW)

    def test_real_callback_path_signed_fixture_and_stable_relogin(self):
        from app.auth0_pc import PcRuntime, create_app, ORIGIN
        from tools.chgo_server.mock_oidc import LocalOIDC
        config = SimpleNamespace(policy=PocTokenPolicy(ISSUER,
            'urn:jesuslife:synthetic-api', frozenset({CLIENT})),
            hmac_key=self.hmac_key, client_secret=secrets.token_urlsafe(32))
        provider = LocalOIDC(config)
        runtime = PcRuntime(config, store=self.store, provider=provider.provider, clock=lambda: NOW)
        app = create_app(runtime)
        subject = 'callback-' + str(uuid4())
        def login(client, wrong_nonce=False):
            start = client.get('/auth/poc/login', follow_redirects=False)
            self.assertEqual(start.status_code, 303)
            self.assertTrue(parse_qs(urlsplit(start.headers['location']).query)['code_challenge'])
            code, state = provider.issue(start.headers['location'], subject, wrong_nonce=wrong_nonce)
            response = client.get('/api/v1/auth/callback/web',
                params={'code': code, 'state': state}, follow_redirects=False)
            return response, code, state
        with TestClient(app, base_url=ORIGIN) as client:
            response, code, state = login(client)
            self.assertEqual(response.status_code, 303)
            me = client.get('/api/v1/me')
            self.assertEqual(me.status_code, 200)
            account = me.json()['sub']
            self.assertEqual(client.get('/api/v1/auth/callback/web',
                params={'code': code, 'state': state}, follow_redirects=False).status_code, 401)
            headers = {'Origin': ORIGIN, 'X-CSRF-Token': client.cookies.get('jl_pc_csrf')}
            self.assertEqual(client.post('/api/v1/auth/logout', headers=headers).status_code, 204)
            self.assertEqual(client.get('/api/v1/me').status_code, 401)
            response, _, _ = login(client)
            self.assertEqual(response.status_code, 303)
            self.assertEqual(client.get('/api/v1/me').json()['sub'], account)
        with TestClient(app, base_url=ORIGIN) as client:
            response, _, _ = login(client, wrong_nonce=True)
            self.assertEqual(response.status_code, 401)
            self.assertIsNone(client.cookies.get('jl_pc_session'))
