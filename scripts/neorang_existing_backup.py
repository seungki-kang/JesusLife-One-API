"""Existing-layout opt-in DEV entrypoint; no migration/adoption or role provisioning."""
import argparse
from getpass import getpass
import ssl
from uuid import UUID

from dotenv import dotenv_values

from app.core.common_mobile_auth import CommonMobileAuthStore
from app.modules.neorang_narang.existing_backup_store import ExistingNeorangBackupStore
from scripts.neorang_backup_cloud import backup_connector
from scripts import neorang_common_cloud as auth
from scripts.common_auth_cloud import connector


def probe_backup(store):
    with store.transaction(UUID(int=0)) as db:
        rows = db.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='jl_nn_backup' AND c.relname IN "
            "('common_consents','snapshots','deletion_fences','common_backup_readiness') "
            "ORDER BY c.relname"
        ).fetchall()
        names = ('common_backup_readiness', 'common_consents', 'deletion_fences', 'snapshots')
        if rows != [{'relname': n, 'relrowsecurity': True, 'relforcerowsecurity': True} for n in names]:
            raise ValueError('Existing backup FORCE RLS unavailable')
        # Typed empty query checks expected layout/SELECT only, not isolation proof.
        db.execute('SELECT account_id,generation,revision,envelope FROM jl_nn_backup.snapshots '
                   'WHERE account_id=%s', (str(UUID(int=0)),)).fetchall()
        db.execute('SELECT account_id,generation,active,deletion_through '
                   'FROM jl_nn_backup.common_consents WHERE account_id=%s',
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
        backup = ExistingNeorangBackupStore(backup_connector(
            config, getpass('jl_nn_backup_runtime password (hidden): ')))
        probe_backup(backup)
        print('PASS: existing-layout DEV auth/backup readiness; no legacy adoption or record upload; not an RLS isolation audit')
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
