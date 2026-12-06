-- Additive migration from the original single-recipient schema.
BEGIN IMMEDIATE;
CREATE TABLE district (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
);
CREATE TABLE region (
    id INTEGER PRIMARY KEY,
    district_id INTEGER NOT NULL REFERENCES district(id),
    name TEXT NOT NULL COLLATE NOCASE,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    notifications INTEGER NOT NULL DEFAULT 1 CHECK(notifications IN (0,1)),
    UNIQUE(district_id,name)
);
CREATE TABLE camera_region (
    camera_id TEXT PRIMARY KEY NOT NULL REFERENCES camera(id),
    region_id INTEGER NOT NULL REFERENCES region(id)
);
CREATE INDEX camera_region_region ON camera_region(region_id);
CREATE TABLE subscriber (
    id TEXT PRIMARY KEY NOT NULL,
    chat_id INTEGER NOT NULL UNIQUE CHECK(chat_id BETWEEN 1 AND 4503599627370496),
    consent_ms INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0,1)),
    blocked INTEGER NOT NULL DEFAULT 0 CHECK(blocked IN (0,1)),
    next_send_ms INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE subscription (
    subscriber_id TEXT NOT NULL REFERENCES subscriber(id),
    region_id INTEGER NOT NULL REFERENCES region(id),
    PRIMARY KEY(subscriber_id,region_id)
);
CREATE INDEX subscription_region ON subscription(region_id,subscriber_id);
CREATE TABLE regional_settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    alerts INTEGER NOT NULL DEFAULT 0 CHECK(alerts IN (0,1)),
    broadcasts INTEGER NOT NULL DEFAULT 0 CHECK(broadcasts IN (0,1)),
    bot_fingerprint TEXT,
    update_offset INTEGER NOT NULL DEFAULT 0,
    offset_updated_ms INTEGER NOT NULL DEFAULT 0,
    next_send_ms INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE regional_message (
    id TEXT PRIMARY KEY NOT NULL,
    incident_id TEXT UNIQUE REFERENCES incident(id),
    author_id TEXT REFERENCES account(id),
    caption TEXT NOT NULL,
    created_ms INTEGER NOT NULL,
    expires_ms INTEGER NOT NULL,
    confirmed_ms INTEGER,
    CHECK((incident_id IS NULL) <> (author_id IS NULL))
);
CREATE TABLE regional_target (
    message_id TEXT NOT NULL REFERENCES regional_message(id),
    region_id INTEGER NOT NULL REFERENCES region(id),
    PRIMARY KEY(message_id,region_id)
);
CREATE TABLE regional_delivery (
    id INTEGER PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES regional_message(id),
    subscriber_id TEXT NOT NULL REFERENCES subscriber(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN
        ('pending','retry','leased','accepted','failed','expired','suppressed','uncertain')),
    due_ms INTEGER NOT NULL,
    lease_until_ms INTEGER,
    retries_cancelled INTEGER NOT NULL DEFAULT 0 CHECK(retries_cancelled IN (0,1)),
    telegram_message_id INTEGER,
    detail TEXT,
    UNIQUE(message_id,subscriber_id)
);
CREATE INDEX regional_delivery_queue ON regional_delivery(status,due_ms);
CREATE INDEX regional_delivery_subscriber ON regional_delivery(subscriber_id,status);
CREATE TABLE regional_attempt (
    delivery_id INTEGER NOT NULL REFERENCES regional_delivery(id),
    sequence_no INTEGER NOT NULL,
    started_ms INTEGER NOT NULL,
    finished_ms INTEGER,
    outcome TEXT,
    api_code INTEGER,
    PRIMARY KEY(delivery_id,sequence_no)
);
INSERT INTO regional_settings(id) VALUES(1);
INSERT INTO district(id,name) VALUES(1,'Pathanamthitta');
INSERT INTO region(district_id,name,active,notifications) VALUES
    (1,'Malayalappuzha',1,1), (1,'Cheenkalthadam',1,1), (1,'Mannar Colony',0,0);
PRAGMA user_version = 2;
COMMIT;
