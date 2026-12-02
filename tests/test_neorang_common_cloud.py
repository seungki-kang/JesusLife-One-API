"""Offline configuration/HTTP composition checks; no live DB or Auth0 calls."""
import base64
from contextlib import redirect_stdout
from dataclasses import replace
import datetime as dt
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from app.core.common_mobile_auth import CommonMobileAuthStore
from scripts import neorang_common_cloud as cli
from scripts import life_diary_common_cloud as ld
from scripts.common_auth_cloud_settings import ENABLED, CALLBACK, AUDIENCE


class NeorangCloudTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cert = self.root / 'ca.crt'
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'synthetic-local')])
        now = dt.datetime.now(dt.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - dt.timedelta(days=1))
                .not_valid_after(now + dt.timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=True,path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        self.cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        self.values = {ENABLED:'0','APP_ID':cli.APP_ID,
            'AUTH0_APPLICATION':'jl-neorang-narang-dev', 'AUTH0_CALLBACK_URL':cli.MOBILE_CALLBACK,
            'AUTH0_CLIENT_ID':'synthetic-neorang', 'AUTH0_CLIENT_SECRET':'synthetic-private',
            'BROKER_BROWSER_CLIENT_ID':'synthetic-browser', 'LIFE_DIARY_CLIENT_ID':'synthetic-diary',
            'AUTH0_ISSUER':'https://synthetic.auth0.com/', 'AUTH0_AUDIENCE':AUDIENCE,
            'PROJECT_NAME':'jesuslife-api-dev', 'PROJECT_REF':'a'*20,
            'POOLER_HOST':'aws-0-ap-northeast-2.pooler.supabase.com',
            'SSLROOTCERT':str(self.cert),
            'COMMON_TOKEN_HMAC_KEY':base64.b64encode(b'h'*32).decode(),
            'COMMON_TOKEN_ENCRYPTION_KEY':base64.b64encode(b'e'*32).decode()}

    def test_dedicated_binding_rejects_other_apps_and_shared_clients(self):
        self.assertEqual(cli.validate_settings(self.values).app_id,'neorang_narang')
        for change in ({'APP_ID':'life_diary'}, {'AUTH0_APPLICATION':'jl-life-diary-dev'},
                       {'AUTH0_CLIENT_ID':'synthetic-diary'}, {'AUTH0_CLIENT_ID':'synthetic-browser'},
                       {'LIFE_DIARY_CLIENT_ID':''}, {'AUTH0_CALLBACK_URL':ld.MOBILE_CALLBACK},
                       {'AUTH0_CLIENT_ID':'bad client'}, {'CORE_DB_HOST':'localhost'}):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                cli.validate_settings(self.values | change)

    def source_profiles(self):
        common = self.values | {'APP_ID':'churchos', 'AUTH0_CLIENT_ID':'synthetic-browser',
            'AUTH0_CALLBACK_URL':CALLBACK, 'AUTH0_CLIENT_SECRET':'browser-private'}
        diary = common | {'APP_ID':'life_diary','AUTH0_APPLICATION':'jl-life-diary-dev',
            'AUTH0_CLIENT_ID':'synthetic-diary','BROKER_BROWSER_CLIENT_ID':'synthetic-browser',
            'AUTH0_CALLBACK_URL':ld.MOBILE_CALLBACK, 'AUTH0_CLIENT_SECRET':'diary-private'}
        paths = [self.root/'common.env',self.root/'diary.env']
        for path, data in zip(paths,(common,diary)):
            path.write_text(''.join(k+'='+json.dumps(v)+'\n' for k,v in data.items()),encoding='utf-8')
        return paths

    def synthetic_profile_reader(self, common, diary):
        # The offline runner deliberately disables dotenv globally. Only these
        # two explicit temporary synthetic fixtures may be read by this test.
        allowed = {common, diary}
        def read(path, *, interpolate):
            self.assertFalse(interpolate)
            self.assertIn(path, allowed)
            return {key: json.loads(value) for key, value in (
                line.split('=', 1)
                for line in path.read_text(encoding='utf-8').splitlines() if line
            )}
        return read

    def test_prepare_is_disabled_fresh_keys_and_no_copied_secret(self):
        common,diary = self.source_profiles()
        target_dir = self.root/'target'
        target = target_dir/'settings.env'
        before = (common.read_bytes(),diary.read_bytes())
        with patch.object(cli,'COMMON_SETTINGS',common),patch.object(ld,'SETTINGS',diary), \
                patch.object(cli,'DIRECTORY',target_dir),patch.object(cli,'SETTINGS',target), \
                patch.object(cli,'dotenv_values',side_effect=self.synthetic_profile_reader(common,diary)) as reads, \
                patch('pymysql.connect') as mysql:
            cli.prepare()
            result = {key: json.loads(value) for key, value in (
                line.split('=', 1)
                for line in target.read_text(encoding='utf-8').splitlines() if line
            )}
            self.assertEqual([call.args[0] for call in reads.call_args_list], [common, diary])
            self.assertEqual(result[ENABLED],'0')
            self.assertEqual(result['AUTH0_CLIENT_SECRET'],'')
            self.assertEqual(result['AUTH0_CLIENT_ID'],'')
            self.assertEqual(result['LIFE_DIARY_CLIENT_ID'],'synthetic-diary')
            for value in ('browser-private','diary-private',self.values['COMMON_TOKEN_HMAC_KEY'],
                          self.values['COMMON_TOKEN_ENCRYPTION_KEY']):
                self.assertNotIn(value,target.read_text())
            preserved = target.read_bytes()
            with self.assertRaises(FileExistsError): cli.prepare()
            self.assertEqual(target.read_bytes(),preserved)
            mysql.assert_not_called()
        self.assertEqual((common.read_bytes(),diary.read_bytes()),before)

    def test_prepare_refuses_different_cloud_endpoints(self):
        common,diary = self.source_profiles()
        diary.write_text(diary.read_text().replace('synthetic.auth0.com','other.auth0.com'))
        with patch.object(cli,'COMMON_SETTINGS',common),patch.object(ld,'SETTINGS',diary), \
                patch.object(cli,'dotenv_values',side_effect=self.synthetic_profile_reader(common,diary)) as reads, \
                patch.object(cli,'write_new') as write:
            with self.assertRaises(ValueError): cli.prepare()
            write.assert_not_called()
            self.assertEqual([call.args[0] for call in reads.call_args_list], [common, diary])

    def test_disabled_profile_does_not_request_password_or_connector(self):
        for action in ('probe','serve'):
            with patch('sys.argv',['nn',action]), \
                    patch.object(cli,'dotenv_values',return_value=self.values), \
                    patch.object(cli,'getpass') as password,patch.object(cli,'connector') as connect, \
                    redirect_stdout(StringIO()):
                with self.assertRaises(SystemExit) as result: cli.main()
                self.assertEqual(result.exception.code,2)
                password.assert_not_called()
                connect.assert_not_called()

    def test_missing_secret_is_reported_as_name_only(self):
        with patch('sys.argv',['nn','check']), \
                patch.object(cli,'dotenv_values',return_value=self.values|{'AUTH0_CLIENT_SECRET':''}), \
                redirect_stdout(StringIO()) as output:
            with self.assertRaises(SystemExit): cli.main()
        self.assertIn('AUTH0_CLIENT_SECRET',output.getvalue())
        self.assertNotIn('synthetic-private',output.getvalue())

    def test_plan_is_binding_only_preserves_accounts_and_existing_schema(self):
        plan = cli.build_plan(cli.validate_settings(self.values))
        for forbidden in ('CREATE TABLE','CREATE ROLE','ALTER ROLE','DROP TABLE','TRUNCATE',
                          'INSERT INTO jl_core_auth.accounts','UPDATE jl_core_auth.app_bindings',
                          'GRANT ','DELETE FROM'):
            self.assertNotIn(forbidden,plan)
        for required in ('BEGIN;','COMMIT;','LOCK TABLE jl_core_auth.app_bindings',
                         'Existing Neorang binding differs','Dedicated client is already bound',
                         'relforcerowsecurity','NEORANG_COMMON_BINDING_READY'):
            self.assertIn(required,plan)
        self.assertNotIn('synthetic-private',plan)
        with self.assertRaises(ValueError):
            cli.build_plan(replace(cli.validate_settings(self.values),app_id='life_diary'))

    def test_neorang_only_routes_no_connection_for_health_and_unauthenticated(self):
        config = cli.validate_settings(self.values|{ENABLED:'1'})
        def no_connection():
            self.fail('Unexpected DB connection')
        store = CommonMobileAuthStore(config.encryption_key,config.hmac_key,
                                      connector=no_connection,app_id=cli.APP_ID)
        app = cli.create_app(config,store,provider=object())
        with TestClient(app,base_url='http://127.0.0.1:8000') as client, \
                patch('pymysql.connect') as mysql:
            response = client.get('/health')
            self.assertEqual(response.json()['app_id'],cli.APP_ID)
            self.assertEqual(response.headers['cache-control'],'no-store')
            for path in ('/api/v1/mobile/life-diary/session','/api/v1/mobile/status',
                         '/api/v1/mobile/neorang-narang/sync','/auth/poc/login',
                         '/api/v1/mobile/jl-bible/session'):
                self.assertEqual(client.get(path).status_code,404)
            self.assertEqual(client.get('/api/v1/mobile/neorang-narang/session').status_code,401)
            mysql.assert_not_called()

    def test_wrong_app_cannot_start_login(self):
        config = cli.validate_settings(self.values|{ENABLED:'1'})
        def no_connection(): self.fail('Binding rejected before DB')
        store = CommonMobileAuthStore(config.encryption_key,config.hmac_key,
                                      connector=no_connection,app_id=cli.APP_ID)
        with TestClient(cli.create_app(config,store,provider=object())) as client:
            result = client.post('/api/v1/mobile/neorang-narang/login-transactions',json={
                'app_id':'life_diary','client_id':'synthetic-neorang',
                'return_uri':'jesuslife-poc://auth/complete/android','challenge':'a'*43})
            self.assertEqual(result.status_code,401)

    def test_factory_refuses_disabled_or_wrong_store_binding(self):
        config = cli.validate_settings(self.values)
        store = CommonMobileAuthStore(config.encryption_key,config.hmac_key,
                                      connector=lambda:None,app_id='life_diary')
        with self.assertRaises(ValueError): cli.create_app(config,store,provider=object())
        with self.assertRaises(ValueError):
            cli.create_app(replace(config,enabled=True),store,provider=object())


if __name__ == '__main__':
    unittest.main()
