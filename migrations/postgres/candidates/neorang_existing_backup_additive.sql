-- REVIEW ONLY: ADDITIVE migration for the existing 003 UUID/bytea schema.
-- No existing rows, ownership, policies or role grants are removed/rewritten.
-- Existing writers must be stopped before applying and remain stopped.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='15s';
DO $guard$
DECLARE actual text[];
BEGIN
 IF to_regnamespace('jl_nn_backup') IS NULL THEN
  RAISE EXCEPTION 'Existing 003 schema required'; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='jl_nn_backup_runtime')
 OR to_regclass('jl_nn_backup.common_consents') IS NOT NULL
 OR to_regclass('jl_nn_backup.common_backup_readiness') IS NOT NULL THEN
  RAISE EXCEPTION 'Candidate objects already exist; review required'; END IF;
 SELECT array_agg(c.relname||'.'||a.attname||':'||format_type(a.atttypid,a.atttypmod) ORDER BY c.relname,a.attnum)
 INTO actual FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
 WHERE n.nspname='jl_nn_backup' AND c.relname IN ('snapshots','deletion_fences');
 IF actual IS DISTINCT FROM ARRAY['deletion_fences.account_id:uuid','deletion_fences.generation:bigint',
 'snapshots.account_id:uuid','snapshots.generation:bigint','snapshots.revision:bigint','snapshots.envelope:bytea'] THEN
  RAISE EXCEPTION 'Existing layout differs'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='jl_nn_backup' AND c.relname IN ('snapshots','deletion_fences')
 AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity)<>2 THEN
  RAISE EXCEPTION 'Existing FORCE RLS required'; END IF;
 IF (SELECT count(*) FROM pg_constraint WHERE contype='p' AND
 ((conrelid='jl_nn_backup.snapshots'::regclass AND pg_get_constraintdef(oid)='PRIMARY KEY (account_id, generation)') OR
 (conrelid='jl_nn_backup.deletion_fences'::regclass AND pg_get_constraintdef(oid)='PRIMARY KEY (account_id)')))<>2 THEN
  RAISE EXCEPTION 'Existing keys differ'; END IF;
END
$guard$;
SET LOCAL ROLE jl_migration_owner;
LOCK TABLE jl_nn_backup.deletion_fences, jl_nn_backup.snapshots IN ACCESS EXCLUSIVE MODE;
RESET ROLE;
CREATE ROLE jl_nn_backup_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
 NOINHERIT NOREPLICATION NOBYPASSRLS;
-- Original migration owner owns additional objects, matching existing product schema.
SET LOCAL ROLE jl_migration_owner;
CREATE TABLE jl_nn_backup.common_consents (
 account_id UUID PRIMARY KEY,
 generation BIGINT NOT NULL DEFAULT 0 CHECK(generation>=0),
 active BOOLEAN NOT NULL DEFAULT false,
 deletion_through BIGINT NOT NULL DEFAULT 0 CHECK(deletion_through>=0),
 CHECK(NOT active OR generation>deletion_through)
);
CREATE TABLE jl_nn_backup.common_backup_readiness (
 singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK(singleton),
 version INTEGER NOT NULL CHECK(version=1),
 legacy_writers_stopped BOOLEAN NOT NULL DEFAULT false,
 identity_reviewed BOOLEAN NOT NULL DEFAULT false
);
INSERT INTO jl_nn_backup.common_backup_readiness(singleton,version) VALUES(true,1);
REVOKE ALL ON jl_nn_backup.common_consents,jl_nn_backup.common_backup_readiness FROM PUBLIC;
ALTER TABLE jl_nn_backup.common_consents ENABLE ROW LEVEL SECURITY;
ALTER TABLE jl_nn_backup.common_consents FORCE ROW LEVEL SECURITY;
CREATE POLICY common_owner_consent ON jl_nn_backup.common_consents TO jl_nn_backup_runtime
 USING(account_id::text=current_setting('jesuslife.account_id',true))
 WITH CHECK(account_id::text=current_setting('jesuslife.account_id',true));
ALTER TABLE jl_nn_backup.common_backup_readiness ENABLE ROW LEVEL SECURITY;
ALTER TABLE jl_nn_backup.common_backup_readiness FORCE ROW LEVEL SECURITY;
CREATE POLICY common_backup_readiness_read ON jl_nn_backup.common_backup_readiness
 FOR SELECT TO jl_nn_backup_runtime USING(true);
-- Additional policies for ONLY the new role; original roles/policies are untouched.
CREATE POLICY common_owner_snapshot ON jl_nn_backup.snapshots TO jl_nn_backup_runtime
 USING(account_id::text=current_setting('jesuslife.account_id',true))
 WITH CHECK(account_id::text=current_setting('jesuslife.account_id',true));
CREATE POLICY common_owner_fence ON jl_nn_backup.deletion_fences TO jl_nn_backup_runtime
 USING(account_id::text=current_setting('jesuslife.account_id',true))
 WITH CHECK(account_id::text=current_setting('jesuslife.account_id',true));
GRANT USAGE ON SCHEMA jl_nn_backup TO jl_nn_backup_runtime;
GRANT SELECT ON jl_nn_backup.common_backup_readiness TO jl_nn_backup_runtime;
GRANT SELECT ON jl_nn_backup.common_consents TO jl_nn_backup_runtime;
GRANT INSERT(account_id) ON jl_nn_backup.common_consents TO jl_nn_backup_runtime;
GRANT UPDATE(generation,active,deletion_through) ON jl_nn_backup.common_consents TO jl_nn_backup_runtime;
GRANT SELECT,INSERT,DELETE ON jl_nn_backup.snapshots TO jl_nn_backup_runtime;
GRANT UPDATE(revision,envelope) ON jl_nn_backup.snapshots TO jl_nn_backup_runtime;
GRANT SELECT,INSERT ON jl_nn_backup.deletion_fences TO jl_nn_backup_runtime;
GRANT UPDATE(generation) ON jl_nn_backup.deletion_fences TO jl_nn_backup_runtime;
RESET ROLE;
COMMIT;
-- Remains NOLOGIN and readiness=false. NO activation/password/adoption SQL here.
