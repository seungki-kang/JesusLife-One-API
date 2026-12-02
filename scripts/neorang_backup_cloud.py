"""Explicit loopback DEV backup entrypoint; never migrates or provisions roles."""
import argparse
from getpass import getpass
import os
import ssl
from uuid import UUID

from dotenv import dotenv_values
import psycopg

from app.core.common_mobile_auth import CommonMobileAuthStore
from app.modules.neorang_narang.postgres_cloud_backup import PostgresNeorangBackupStore
from scripts import neorang_common_cloud as auth
from scripts.common_auth_cloud import connector


def backup_connector(config, password):
    if not config.enabled or not password:
        raise ValueError('Explicit backup development credentials required')
    def connect():
        if any(k.upper().startswith('PG') for k in os.environ):
            raise ValueError('PostgreSQL environment must be isolated')
        return psycopg.connect(
            host=config.pooler_host, port=5432, dbname='postgres',
            user='jl_nn_backup_runtime.' + config.project_ref, password=password,
            sslmode='verify-full', sslrootcert=str(config.certificate), connect_timeout=5,
            application_name='jesuslife_nn_backup_dev', prepare_threshold=None,
            options='-c timezone=UTC -c statement_timeout=5000 -c lock_timeout=5000',
        )
    return connect


def probe_backup(store):
    with store.transaction(UUID(int=0)) as db:
        rows = db.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='jl_nn_backup' AND c.relname IN ('consents','snapshots') "
            "ORDER BY c.relname"
        ).fetchall()
        if rows != [
            {'relname': name, 'relrowsecurity': True, 'relforcerowsecurity': True}
            for name in ('consents', 'snapshots')
        ]:
            raise ValueError('Backup schema RLS unavailable')
        # Empty-owner query checks SELECT privileges only; not isolation proof.
        db.execute('SELECT generation,active FROM jl_nn_backup.consents WHERE owner_id=%s',
                   (str(UUID(int=0)),)).fetchall()
        db.execute('SELECT revision FROM jl_nn_backup.snapshots WHERE owner_id=%s',
                   (str(UUID(int=0)),)).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('probe', 'serve'))
    args = parser.parse_args()
    stage = 'SETTINGS'
    try:
        config = auth.validate_settings(dotenv_values(auth.SETTINGS, interpolate=False))
        if not config.enabled:
            raise ValueError('Development authentication disabled')
        ssl.create_default_context(cafile=str(config.certificate))
        stage = 'COMMON_AUTH'
        core = CommonMobileAuthStore(config.encryption_key, config.hmac_key,
            connector=connector(config, getpass('jl_core_auth_runtime password (hidden): ')),
            app_id=auth.APP_ID)
        auth.probe(core, config)
        stage = 'BACKUP'
        backup = PostgresNeorangBackupStore(backup_connector(
            config, getpass('jl_nn_backup_runtime password (hidden): ')))
        probe_backup(backup)
        print('PASS: DEV authentication and backup readiness; no record uploaded; not an RLS isolation audit')
        if args.action == 'serve':
            stage = 'SERVE'
            import uvicorn
            uvicorn.run(auth.create_app(config, core, backup_store=backup),
                        host='127.0.0.1', port=8000, access_log=False,
                        proxy_headers=False, log_level='critical')
    except KeyboardInterrupt:
        print('STOPPED: Neorang backup verification')
    except Exception:
        print('BLOCKED: stage=' + stage + '; details suppressed; no MySQL fallback')
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
