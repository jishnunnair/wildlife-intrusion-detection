BEGIN IMMEDIATE;
ALTER TABLE run ADD COLUMN upload_region_id INTEGER REFERENCES region(id)
    CHECK(upload_region_id IS NULL OR upload_id IS NOT NULL);
ALTER TABLE run ADD COLUMN upload_test_only INTEGER NOT NULL DEFAULT 0
    CHECK(upload_test_only IN (0,1) AND (upload_test_only=0 OR upload_region_id IS NOT NULL));
ALTER TABLE subscriber ADD COLUMN test_recipient INTEGER NOT NULL DEFAULT 0 CHECK(test_recipient IN (0,1));
ALTER TABLE regional_message ADD COLUMN test_only INTEGER NOT NULL DEFAULT 0
    CHECK(test_only IN (0,1) AND (test_only=0 OR incident_id IS NOT NULL));
PRAGMA user_version = 3;
COMMIT;
