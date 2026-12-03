-- Initial single-site SQLite schema. Apply once to a new database.
-- Use UTC Unix milliseconds for times, opaque application IDs for resources,
-- and normalized coordinates in the original displayed orientation.
PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

CREATE TABLE account (
    id TEXT PRIMARY KEY NOT NULL,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('viewer','operator','admin')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    created_ms INTEGER NOT NULL
);
CREATE TABLE session (
    token_hash TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL REFERENCES account(id),
    expires_ms INTEGER NOT NULL,
    revoked_ms INTEGER
);
CREATE TABLE site (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    time_zone TEXT NOT NULL,
    evidence_days INTEGER NOT NULL DEFAULT 7 CHECK (evidence_days > 0),
    upload_hours INTEGER NOT NULL DEFAULT 24 CHECK (upload_hours > 0),
    metadata_days INTEGER NOT NULL DEFAULT 90 CHECK (metadata_days > 0)
);
CREATE TABLE taxon (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL CHECK (category IN
        ('wildlife','domestic','human','vehicle','other','unknown')),
    UNIQUE (id, category)
);
CREATE TABLE model (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE CHECK (length(sha256) = 64),
    dataset_manifest_hash TEXT NOT NULL,
    evaluation_ref TEXT NOT NULL,
    artifact_key TEXT NOT NULL
);
CREATE TABLE model_class (
    model_id TEXT NOT NULL REFERENCES model(id),
    class_index INTEGER NOT NULL CHECK (class_index >= 0),
    raw_label TEXT NOT NULL,
    taxon_id TEXT NOT NULL REFERENCES taxon(id),
    PRIMARY KEY (model_id, class_index)
);
CREATE TABLE policy (
    id TEXT PRIMARY KEY NOT NULL,
    site_id INTEGER NOT NULL REFERENCES site(id),
    version INTEGER NOT NULL CHECK (version > 0),
    approved_by TEXT REFERENCES account(id),
    basis TEXT NOT NULL,
    effective_ms INTEGER,
    state TEXT NOT NULL CHECK (state IN ('draft','active','retired')),
    CHECK (state = 'draft' OR (approved_by IS NOT NULL AND effective_ms IS NOT NULL)),
    UNIQUE (site_id, version)
);
CREATE UNIQUE INDEX one_active_policy ON policy(site_id) WHERE state = 'active';
CREATE TABLE rule (
    policy_id TEXT NOT NULL REFERENCES policy(id),
    taxon_id TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'wildlife' CHECK (category = 'wildlife'),
    level TEXT NOT NULL CHECK (level IN ('critical','high','medium','low')),
    min_score REAL NOT NULL CHECK (min_score BETWEEN 0 AND 1),
    field_enabled INTEGER NOT NULL DEFAULT 0 CHECK (field_enabled IN (0,1)),
    PRIMARY KEY (policy_id, taxon_id),
    FOREIGN KEY (taxon_id, category) REFERENCES taxon(id, category)
);
CREATE TABLE camera (
    id TEXT PRIMARY KEY NOT NULL,
    site_id INTEGER NOT NULL REFERENCES site(id),
    name TEXT NOT NULL,
    location TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('usb','rtsp')),
    locator_ref TEXT NOT NULL, -- index or secret-store reference, never a password
    zone_json TEXT NOT NULL CHECK (json_valid(zone_json)),
    masks_json TEXT NOT NULL CHECK (json_valid(masks_json)),
    enabled INTEGER NOT NULL CHECK (enabled IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1,
    last_frame_ms INTEGER
);
-- Activated rule sets stay reproducible. Retiring an active policy preserves its rules.
CREATE TRIGGER rule_draft_insert BEFORE INSERT ON rule
WHEN (SELECT state FROM policy WHERE id = NEW.policy_id) <> 'draft'
BEGIN SELECT RAISE(ABORT, 'Rules require a draft policy'); END;
CREATE TRIGGER rule_draft_update BEFORE UPDATE ON rule
WHEN (SELECT state FROM policy WHERE id = OLD.policy_id) <> 'draft'
  OR (SELECT state FROM policy WHERE id = NEW.policy_id) <> 'draft'
BEGIN SELECT RAISE(ABORT, 'Published rules are immutable'); END;
CREATE TRIGGER rule_draft_delete BEFORE DELETE ON rule
WHEN (SELECT state FROM policy WHERE id = OLD.policy_id) <> 'draft'
BEGIN SELECT RAISE(ABORT, 'Published rules are immutable'); END;
CREATE TRIGGER policy_frozen BEFORE UPDATE ON policy
WHEN OLD.state <> 'draft' AND NOT (
    OLD.state = 'active' AND NEW.state = 'retired' AND NEW.id = OLD.id
    AND NEW.site_id = OLD.site_id AND NEW.version = OLD.version
    AND NEW.approved_by IS OLD.approved_by AND NEW.basis = OLD.basis
    AND NEW.effective_ms IS OLD.effective_ms
)
BEGIN SELECT RAISE(ABORT, 'Create a new draft to change a published policy'); END;
CREATE TABLE upload (
    id TEXT PRIMARY KEY NOT NULL,
    owner_id TEXT NOT NULL REFERENCES account(id),
    request_key TEXT NOT NULL,
    original_name TEXT NOT NULL,
    object_key TEXT UNIQUE,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    duration_ms INTEGER CHECK (duration_ms > 0),
    created_ms INTEGER NOT NULL,
    expires_ms INTEGER,
    UNIQUE (owner_id, request_key)
);
CREATE TABLE run (
    id TEXT PRIMARY KEY NOT NULL,
    site_id INTEGER NOT NULL REFERENCES site(id),
    camera_id TEXT REFERENCES camera(id),
    upload_id TEXT UNIQUE REFERENCES upload(id),
    requested_by TEXT NOT NULL REFERENCES account(id),
    model_id TEXT NOT NULL REFERENCES model(id),
    policy_id TEXT REFERENCES policy(id), -- NULL means observation only
    mode TEXT NOT NULL CHECK (mode IN ('lab','field','evaluation')),
    source_name TEXT NOT NULL,
    source_location TEXT NOT NULL,
    zone_json TEXT NOT NULL CHECK (json_valid(zone_json)),
    masks_json TEXT NOT NULL CHECK (json_valid(masks_json)),
    settings_json TEXT NOT NULL CHECK (json_valid(settings_json)),
    state TEXT NOT NULL CHECK (state IN ('queued','running','completed','failed','stopped')),
    created_ms INTEGER NOT NULL,
    started_ms INTEGER,
    ended_ms INTEGER,
    lease_until_ms INTEGER,
    lease_owner TEXT,
    last_offset_ms INTEGER CHECK (last_offset_ms >= 0),
    failure_code TEXT,
    CHECK ((camera_id IS NULL) <> (upload_id IS NULL))
);
CREATE UNIQUE INDEX one_live_run ON run(camera_id) WHERE state IN ('queued','running');
CREATE INDEX run_queue ON run(state, created_ms);
-- One UTC minute per live run or analysis-clock minute per upload run.
-- Store measured coverage to exclude disconnects and pauses from rate denominators.
CREATE TABLE run_activity (
    run_id TEXT NOT NULL REFERENCES run(id),
    bucket_ms INTEGER NOT NULL,
    covered_ms INTEGER NOT NULL CHECK (covered_ms >= 0),
    sampled_frames INTEGER NOT NULL CHECK (sampled_frames >= 0),
    missed_slots INTEGER NOT NULL CHECK (missed_slots >= 0),
    PRIMARY KEY (run_id, bucket_ms)
);
CREATE TABLE detection (
    id TEXT PRIMARY KEY NOT NULL,
    run_id TEXT NOT NULL REFERENCES run(id),
    track_key TEXT NOT NULL,
    taxon_id TEXT REFERENCES taxon(id),
    raw_label TEXT NOT NULL,
    score REAL NOT NULL CHECK (score BETWEEN 0 AND 1),
    x1 REAL NOT NULL CHECK (x1 >= 0),
    y1 REAL NOT NULL CHECK (y1 >= 0),
    x2 REAL NOT NULL CHECK (x2 <= 1 AND x2 > x1),
    y2 REAL NOT NULL CHECK (y2 <= 1 AND y2 > y1),
    first_offset_ms INTEGER NOT NULL CHECK (first_offset_ms >= 0),
    last_offset_ms INTEGER NOT NULL CHECK (last_offset_ms >= first_offset_ms),
    observed_ms INTEGER, -- known wall time for webcam, nullable for a recording
    recorded_ms INTEGER NOT NULL,
    level TEXT CHECK (level IN ('critical','high','medium','low')),
    reason TEXT NOT NULL,
    UNIQUE (run_id, track_key)
);
CREATE INDEX detection_history ON detection(recorded_ms, id);
CREATE INDEX detection_species ON detection(taxon_id, recorded_ms);
CREATE TABLE incident (
    id TEXT PRIMARY KEY NOT NULL,
    detection_id TEXT NOT NULL UNIQUE REFERENCES detection(id),
    decision_key TEXT NOT NULL UNIQUE,
    level TEXT NOT NULL CHECK (level IN ('critical','high','medium')),
    score REAL NOT NULL CHECK (score BETWEEN 0 AND 1),
    confirmed_offset_ms INTEGER NOT NULL CHECK (confirmed_offset_ms >= 0),
    created_ms INTEGER NOT NULL,
    review_state TEXT NOT NULL DEFAULT 'open' CHECK
        (review_state IN ('open','acknowledged','confirmed','false_positive','inconclusive')),
    revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE evidence (
    id TEXT PRIMARY KEY NOT NULL,
    incident_id TEXT NOT NULL REFERENCES incident(id),
    kind TEXT NOT NULL CHECK (kind IN ('photo','clip')),
    object_key TEXT UNIQUE,
    sha256 TEXT,
    state TEXT NOT NULL CHECK (state IN ('ready','unavailable','expired')),
    detail TEXT,
    expires_ms INTEGER NOT NULL,
    CHECK (state <> 'ready' OR (object_key IS NOT NULL AND sha256 IS NOT NULL))
);
CREATE TABLE recipient (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL UNIQUE REFERENCES account(id),
    telegram_user_id INTEGER NOT NULL UNIQUE,
    private_chat_id INTEGER NOT NULL UNIQUE,
    enabled INTEGER NOT NULL CHECK (enabled IN (0,1)),
    push_high INTEGER NOT NULL CHECK (push_high IN (0,1)),
    push_critical INTEGER NOT NULL CHECK (push_critical IN (0,1)),
    mute_until_ms INTEGER
);
CREATE TABLE delivery (
    id TEXT PRIMARY KEY NOT NULL,
    incident_id TEXT NOT NULL REFERENCES incident(id),
    recipient_id TEXT NOT NULL REFERENCES recipient(id),
    status TEXT NOT NULL CHECK (status IN
        ('pending','leased','retry','accepted','failed','uncertain','suppressed','expired')),
    next_attempt_ms INTEGER NOT NULL,
    lease_until_ms INTEGER,
    lease_owner TEXT,
    telegram_message_id INTEGER,
    detail TEXT,
    UNIQUE (incident_id, recipient_id),
    CHECK (status <> 'accepted' OR telegram_message_id IS NOT NULL)
);
CREATE INDEX delivery_queue ON delivery(status, next_attempt_ms);
CREATE TRIGGER eligible_delivery BEFORE INSERT ON delivery
WHEN NOT EXISTS (
    SELECT 1 FROM incident i
    JOIN detection d ON d.id = i.detection_id
    JOIN run r ON r.id = d.run_id
    JOIN rule p ON p.policy_id = r.policy_id AND p.taxon_id = d.taxon_id
    WHERE i.id = NEW.incident_id AND i.level IN ('high','critical')
      AND p.level = i.level AND i.score >= p.min_score
      AND (r.mode = 'lab' OR (r.mode = 'field' AND p.field_enabled = 1))
)
BEGIN SELECT RAISE(ABORT, 'Incident is ineligible for Telegram'); END;
CREATE TABLE attempt (
    id INTEGER PRIMARY KEY,
    delivery_id TEXT NOT NULL REFERENCES delivery(id),
    sequence_no INTEGER NOT NULL CHECK (sequence_no > 0),
    started_ms INTEGER NOT NULL,
    finished_ms INTEGER,
    result TEXT,
    api_code INTEGER,
    UNIQUE (delivery_id, sequence_no)
);
CREATE TABLE bot_cursor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_update_id INTEGER NOT NULL
);
CREATE TABLE review (
    id TEXT PRIMARY KEY NOT NULL,
    incident_id TEXT NOT NULL REFERENCES incident(id),
    actor_id TEXT NOT NULL REFERENCES account(id),
    outcome TEXT NOT NULL CHECK (outcome IN
        ('acknowledged','confirmed','false_positive','inconclusive')),
    note TEXT NOT NULL CHECK (length(trim(note)) > 0),
    created_ms INTEGER NOT NULL
);
CREATE TABLE audit (
    id INTEGER PRIMARY KEY,
    actor_id TEXT REFERENCES account(id),
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_ms INTEGER NOT NULL
);
CREATE INDEX audit_time ON audit(created_ms);
CREATE INDEX incident_queue ON incident(review_state, level, created_ms);
PRAGMA user_version = 1;
COMMIT;
