-- Schema 17 -> 16 (SPEC-183). Run only after stopping application writes and verifying a schema-17 backup.
-- shoes.nickname comes back empty: schema-16 code reads and writes it, and rebuilds the audit triggers with it
-- when it starts. The nicknames schema 17 removed are only in older database snapshots and JSON backups;
-- every other column and row stays intact.
BEGIN IMMEDIATE;
CREATE TEMP TABLE schema_seventeen_rollback_guard (version TEXT NOT NULL CHECK (version = '17'));
INSERT INTO schema_seventeen_rollback_guard VALUES ((SELECT value FROM schema_metadata WHERE key = 'schema_version'));
ALTER TABLE shoes ADD COLUMN nickname VARCHAR(80) NOT NULL DEFAULT '';
UPDATE schema_metadata SET value = '16' WHERE key = 'schema_version';
DROP TABLE schema_seventeen_rollback_guard;
COMMIT;
