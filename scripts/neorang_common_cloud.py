"""Opt-in Neorang Narang development login against common Supabase PostgreSQL."""
import argparse
import base64
from dataclasses import replace
from getpass import getpass
import json
import secrets
import ssl
import time
from types import SimpleNamespace

from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from psycopg import sql
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.auth0_provider import Auth0Provider
from app.core.common_mobile_auth import CommonMobileAuthStore, MobileRegistration, PROFILES, install_common_mobile
from scripts.common_auth_cloud import connector
from scripts.common_auth_cloud_settings import (
    ROOT, SETTINGS as COMMON_SETTINGS, ENABLED, CALLBACK, validate,
)

DIRECTORY = ROOT / '.env.neorang-common-cloud'
SETTINGS = DIRECTORY / 'settings.env'
APP_ID = 'neorang_narang'
MOBILE_CALLBACK = PROFILES[APP_ID][1]


def validate_settings(values):
    if (values.get('APP_ID') != APP_ID
            or values.get('AUTH0_APPLICATION') != 'jl-neorang-narang-dev'
            or values.get('AUTH0_CALLBACK_URL') != MOBILE_CALLBACK
            or not values.get('LIFE_DIARY_CLIENT_ID')
            or values.get('AUTH0_CLIENT_ID') == values.get('LIFE_DIARY_CLIENT_ID')
            or not values.get('BROKER_BROWSER_CLIENT_ID')
            or values.get('AUTH0_CLIENT_ID') == values.get('BROKER_BROWSER_CLIENT_ID')):
        raise ValueError('Dedicated Neorang Narang registration required')
    # Reuse the common endpoint/key validation. Only the two already checked,
    # server-owned app/callback values are normalized for that browser validator.
    config = validate(values | {'APP_ID':'churchos','AUTH0_CALLBACK_URL':CALLBACK})
    if any(c.isspace() for c in next(iter(config.policy.client_ids))):
        raise ValueError('Invalid dedicated client registration')
    return replace(config, app_id=APP_ID)


def write_new(path, content):
    from scripts.local_mysql import protect  # ACL utility; no MySQL operation
    DIRECTORY.mkdir(exist_ok=True)
    protect(DIRECTORY)
    with path.open('x', encoding='utf-8') as output:
        protect(path)
        output.write(content)


def prepare():
    common = dotenv_values(COMMON_SETTINGS, interpolate=False)
    validate(common)
    from scripts.life_diary_common_cloud import SETTINGS as LD_SETTINGS, validate_settings as validate_ld
    diary = dotenv_values(LD_SETTINGS, interpolate=False)
    validate_ld(diary)
    if any(diary.get(k) != common.get(k) for k in ('AUTH0_ISSUER','PROJECT_REF','POOLER_HOST')):
        raise ValueError('Common and Life Diary development endpoints differ')
    values = {ENABLED:'0', 'APP_ID':APP_ID, 'AUTH0_APPLICATION':'jl-neorang-narang-dev',
        'AUTH0_CALLBACK_URL':MOBILE_CALLBACK, 'AUTH0_CLIENT_ID':'', 'AUTH0_CLIENT_SECRET':'',
        'BROKER_BROWSER_CLIENT_ID':common['AUTH0_CLIENT_ID'],
        'LIFE_DIARY_CLIENT_ID':diary['AUTH0_CLIENT_ID'],
        'COMMON_TOKEN_HMAC_KEY':base64.b64encode(secrets.token_bytes(32)).decode(),
        'COMMON_TOKEN_ENCRYPTION_KEY':base64.b64encode(secrets.token_bytes(32)).decode()}
    for key in ('AUTH0_ISSUER','AUTH0_AUDIENCE','PROJECT_NAME','POOLER_HOST','PROJECT_REF','SSLROOTCERT'):
        values[key] = common[key]
    write_new(SETTINGS, ''.join(k+'='+json.dumps(v, ensure_ascii=False)+'\n' for k,v in values.items()))


def build_plan(config):
    """Add a binding to the already provisioned mobile schema; never recreate it."""
    if config.app_id != APP_ID:
        raise ValueError('Dedicated Neorang Narang configuration required')
    client_id = next(iter(config.policy.client_ids))
    binding = sql.SQL("""
DO $binding$ BEGIN
 IF EXISTS (SELECT 1 FROM jl_core_auth.app_bindings
            WHERE app_id={app} AND (client_id<>{client} OR redirect_uri<>{callback})) THEN
  RAISE EXCEPTION 'Existing Neorang binding differs; manual review required'; END IF;
 IF EXISTS (SELECT 1 FROM jl_core_auth.app_bindings
            WHERE client_id={client} AND app_id<>{app}) THEN
  RAISE EXCEPTION 'Dedicated client is already bound to another app'; END IF;
 INSERT INTO jl_core_auth.app_bindings (app_id,client_id,redirect_uri)
  VALUES ({app},{client},{callback}) ON CONFLICT DO NOTHING;
 IF (SELECT count(*) FROM jl_core_auth.app_bindings
     WHERE app_id={app} AND client_id={client} AND redirect_uri={callback})<>1 THEN
  RAISE EXCEPTION 'Neorang binding verification failed'; END IF;
END $binding$;
""").format(app=sql.Literal(APP_ID.encode()),client=sql.Literal(client_id.encode()),
              callback=sql.Literal(MOBILE_CALLBACK.encode())).as_string()
    return """BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='10s';
DO $guard$ BEGIN
 IF current_user<>'postgres' OR NOT EXISTS
  (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolbypassrls)
  OR NOT pg_has_role(current_user,'jl_migration_owner','MEMBER') THEN
  RAISE EXCEPTION 'Verified development administrator required'; END IF;
END $guard$;
SET LOCAL ROLE jl_migration_owner;
LOCK TABLE jl_core_auth.app_bindings IN SHARE ROW EXCLUSIVE MODE;
DO $ready$ BEGIN
 IF to_regclass('jl_core_auth.common_mobile_schema_version') IS NULL
    OR to_regclass('jl_core_auth.mobile_logins') IS NULL THEN
  RAISE EXCEPTION 'Provisioned common mobile schema required'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='jl_core_auth'
       AND c.relname IN ('mobile_logins','common_mobile_schema_version')
       AND c.relrowsecurity AND c.relforcerowsecurity)<>2 THEN
  RAISE EXCEPTION 'Common mobile forced RLS required'; END IF;
END $ready$;
""" + binding + """
RESET ROLE;
COMMIT;
SELECT 'NEORANG_COMMON_BINDING_READY' AS result;
"""


def probe(store, config):
    with store.transaction() as db, db.cursor() as cursor:
        store.ready(cursor)
        if db.execute('SELECT identity_copy_verified FROM jl_core_auth.development_readiness '
                      'WHERE id=1').fetchone() != {'identity_copy_verified':True}:
            raise ValueError('Common identity copy readiness missing')
        row = db.execute('SELECT count(*) AS total FROM jl_core_auth.app_bindings '
            'WHERE app_id=%s AND client_id=%s AND redirect_uri=%s',
            (APP_ID.encode(),next(iter(config.policy.client_ids)).encode(),MOBILE_CALLBACK.encode())).fetchone()
        if row != {'total':1}:
            raise ValueError('Dedicated Neorang Narang binding missing')
        row = db.execute("SELECT count(*) AS total, bool_and(c.relrowsecurity AND c.relforcerowsecurity) AS forced "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='jl_core_auth' AND c.relname IN "
            "('mobile_logins','common_mobile_schema_version')").fetchone()
        if row != {'total':2,'forced':True}:
            raise ValueError('Common mobile RLS unavailable')


def create_app(config, store, *, provider=None, clock=time.time, backup_store=None):
    if not config.enabled or config.app_id != APP_ID or not isinstance(store, CommonMobileAuthStore):
        raise ValueError('Explicit enabled common Neorang Narang runtime required')
    runtime = SimpleNamespace(config=config,store=store,provider=provider or Auth0Provider(config),
                              now=lambda:int(clock()))
    app = FastAPI(title='Neorang Narang common cloud development authentication',
                  docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','testserver'])

    @app.middleware('http')
    async def protect(request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            response = JSONResponse({'detail':'Common mobile authentication unavailable'},status_code=503)
        response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
            'X-Content-Type-Options':'nosniff',
            'Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
        return response

    @app.get('/health')
    def health():
        return {'status':'ok','app_id':APP_ID,'authentication_store':'COMMON_POSTGRES','development_only':True}

    factory = None
    if backup_store is not None:
        from app.modules.neorang_narang.cloud_backup import backup_router
        factory = lambda owner: backup_router(owner, backup_store)
    install_common_mobile(app,(MobileRegistration(
        APP_ID,next(iter(config.policy.client_ids)),runtime,True, factory),))
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','check','build-plan','probe','serve'))
    args = parser.parse_args()
    stage = 'SETTINGS'
    try:
        if args.action == 'prepare':
            prepare()
            print('PASS: protected Neorang Narang common cloud settings prepared; disabled; no DB connection')
            return
        values = dotenv_values(SETTINGS,interpolate=False)
        missing = [key for key in ('AUTH0_CLIENT_ID','AUTH0_CLIENT_SECRET') if not values.get(key)]
        if missing:
            print('NOT_READY: missing setting names: '+','.join(missing))
            raise SystemExit(1)
        config = validate_settings(values)
        ssl.create_default_context(cafile=str(config.certificate))
        if args.action == 'check':
            print('PASS: dedicated Neorang Narang settings/CA format; enabled='+str(config.enabled)+'; no DB connection')
            return
        if args.action == 'build-plan':
            stage = 'PLAN_BUILD'
            content = build_plan(config)
            stage = 'PLAN_WRITE'
            write_new(DIRECTORY / 'provision-neorang-binding.sql', content)
            print('PASS: protected provision-neorang-binding.sql prepared; NOT_EXECUTED')
            return
        if not config.enabled:
            print('BLOCKED: NEORANG_COMMON_CLOUD_DISABLED; no password requested or DB connection')
            raise SystemExit(2)
        stage = 'PASSWORD'
        password = getpass('jl_core_auth_runtime password (hidden): ')
        store = CommonMobileAuthStore(config.encryption_key,config.hmac_key,
                                       connector=connector(config,password),app_id=APP_ID)
        stage = 'COMMON_MOBILE_READINESS'
        probe(store,config)
        print('PASS: common PostgreSQL Neorang Narang role/schema/app binding/RLS checks')
        if args.action == 'serve':
            stage = 'SERVER_START'
            import uvicorn
            uvicorn.run(create_app(config,store),host='127.0.0.1',port=8000,
                        access_log=False,proxy_headers=False,log_level='critical')
    except FileExistsError:
        print('NOT_CHANGED: protected output already exists; never overwritten')
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print('STOPPED: Neorang Narang common cloud verification')
    except Exception:
        print('BLOCKED: stage='+stage+'; details suppressed; no MySQL fallback')
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
