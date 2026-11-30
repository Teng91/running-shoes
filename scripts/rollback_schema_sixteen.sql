-- Schema 16 -> 15 (SPEC-155). Run only after stopping application writes and verifying a schema-16 backup.
-- race_results is dropped with its audit events: schema-15 code does not know the table, so it could
-- neither delete an account that still owns rows there (users.id is a foreign key) nor recover them.
-- The pre-deploy snapshot and v7 JSON backups keep the finished races; every other row stays intact,
-- and the current race goal is untouched.
BEGIN IMMEDIATE;
CREATE TEMP TABLE schema_sixteen_rollback_guard (version TEXT NOT NULL CHECK (version = '16'));
INSERT INTO schema_sixteen_rollback_guard VALUES ((SELECT value FROM schema_metadata WHERE key = 'schema_version'));
DELETE FROM audit_events WHERE entity = 'race_results';
DROP TABLE IF EXISTS race_results;
UPDATE schema_metadata SET value = '15' WHERE key = 'schema_version';
DROP TABLE schema_sixteen_rollback_guard;
COMMIT;
