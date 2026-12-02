-- RETIRED: standalone owner_id/text layout conflicts with existing UUID/bytea backups.
-- Do not apply to Supabase or reuse prior standalone rehearsal as compatibility proof.
DO $retired$ BEGIN
 RAISE EXCEPTION 'Retired standalone backup candidate; review neorang_existing_backup_additive.sql instead';
END $retired$;
