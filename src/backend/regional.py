"""Regional message audiences and durable delivery for the laboratory station."""

from .evidence import telegram_image
from .store import ist_time, clock_time, database, now, uid

ALERT_AGE = 300_000
RECORDING_AGE = 3_600_000
BROADCAST_AGE = 3_600_000
PREVIEW_AGE = 600_000

ACTIVE_REGIONS = """
    SELECT r.id,r.name,r.district_id,d.name AS district_name,s.id AS state_id,s.name AS state_name
      FROM region r JOIN district d ON d.id=r.district_id
      LEFT JOIN official_district o ON o.id=d.official_id LEFT JOIN indian_state s ON s.id=o.state_id
     WHERE r.active=1 AND d.active=1
"""
SELECTABLE_REGIONS = ACTIVE_REGIONS + " AND s.id IS NOT NULL"

# Eligibility is evaluated per message, including the live camera's current assignment.
ELIGIBLE = """
    s.consent_ms IS NOT NULL AND s.enabled=1 AND s.paused=0 AND s.blocked=0
    AND (m.test_only=0 OR s.test_recipient=1)
    AND (
        (m.incident_id IS NULL AND NOT EXISTS (
            SELECT 1 FROM regional_target WHERE message_id=m.id
        ))
        OR EXISTS (
            SELECT 1 FROM regional_target t JOIN region r ON r.id=t.region_id
            JOIN district d ON d.id=r.district_id
            JOIN subscription sub ON sub.region_id=r.id AND sub.subscriber_id=s.id
            WHERE t.message_id=m.id AND r.active=1 AND d.active=1 AND r.notifications=1
            AND (m.incident_id IS NULL OR EXISTS (
                SELECT 1 FROM incident i JOIN detection det ON det.id=i.detection_id
                JOIN run src ON src.id=det.run_id
                LEFT JOIN camera c ON c.id=src.camera_id
                LEFT JOIN camera_region cr ON cr.camera_id=c.id
                WHERE i.id=m.incident_id
                  AND ((src.upload_id IS NOT NULL AND src.upload_region_id=r.id
                        AND src.upload_test_only=m.test_only)
                       OR (c.enabled=1 AND cr.region_id=r.id))
            ))
        )
    )
"""


def cancel_ineligible(db, subscriber_id=None):
    db.execute(f"""
        UPDATE regional_delivery AS q
        SET status=CASE WHEN status='leased' THEN status ELSE 'suppressed' END,
            retries_cancelled=1, detail='Audience permission changed'
        WHERE q.status IN ('pending','retry','leased') AND (? IS NULL OR q.subscriber_id=?) AND NOT EXISTS (
            SELECT 1 FROM regional_message m JOIN subscriber s ON s.id=q.subscriber_id
            WHERE m.id=q.message_id AND ({ELIGIBLE})
        )
    """, (subscriber_id, subscriber_id))


def add_audience(db, message_id, at, *, exclude_chat=None):
    db.execute(f"""
        INSERT INTO regional_delivery(message_id,subscriber_id,due_ms)
        SELECT m.id,s.id,? FROM regional_message m CROSS JOIN subscriber s
        WHERE m.id=? AND s.chat_id IS NOT ? AND ({ELIGIBLE})
        ON CONFLICT(message_id,subscriber_id) DO NOTHING
    """, (at, message_id, exclude_chat))



def enqueue_incident(db, run, incident, created, observed, rule, score, *,
                     exclude_chat=None, test_only=False, clip_offset=None):
    if rule["level"] not in ("high", "critical") or run["mode"] != "lab":
        return
    if not db.execute("SELECT alerts FROM regional_settings WHERE id=1").fetchone()[0]:
        return

    if run["upload_id"] is not None:
        if clip_offset is None or run["upload_test_only"] != test_only:
            return
        region = db.execute(ACTIVE_REGIONS + " AND r.notifications=1 AND r.id=?",
                            (run["upload_region_id"],)).fetchone()
        source = "DEMO / RECORDED FOOTAGE"
        name = " ".join(run["source_name"].split())[:100]
        timing = f"Recording {name} · Clip time {clock_time(clip_offset)} · Analyzed {ist_time(created)}"
        guidance = "Recorded exercise only."
        max_age = RECORDING_AGE
    else:
        if observed is None:
            return
        region = db.execute(f"""
            SELECT scope.* FROM ({ACTIVE_REGIONS} AND r.notifications=1) scope
            JOIN camera_region cr ON cr.region_id=scope.id JOIN camera c ON c.id=cr.camera_id
            WHERE c.id=? AND c.enabled=1
        """, (run["camera_id"],)).fetchone()
        source = "DEMO"
        timing = f"Camera {run['source_name']} · Observed {ist_time(observed)}"
        guidance = "Keep your distance. Do not approach the animal. Follow local wildlife officials' guidance."
        max_age = ALERT_AGE
    if region is None:
        return
    if test_only:
        source += " · PRIVATE TEST"
    caption = (
        f"{source} · {rule['level'].upper()} wildlife alert\n"
        f"{' '.join(rule['name'].split())[:100]} · Confidence {score:.1%}\n"
        f"{region['district_name']} / {region['name']}\n"
        f"{timing}\n{guidance}\n"
        f"Incident {incident} · WildGuard AI laboratory prototype"
    )
    message_id = uid()
    inserted = db.execute("""
        INSERT INTO regional_message(id,incident_id,caption,created_ms,expires_ms,confirmed_ms,test_only)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(incident_id) DO NOTHING
    """, (message_id, incident, caption, created, created + max_age, created, test_only)).rowcount
    if inserted:
        db.execute("INSERT INTO regional_target VALUES(?,?)", (message_id, region["id"]))
        add_audience(db, message_id, created, exclude_chat=exclude_chat)


def recover_deliveries(db, at, *, interrupted=False):
    db.execute("""
        UPDATE regional_attempt SET finished_ms=?,outcome='uncertain'
        WHERE finished_ms IS NULL AND delivery_id IN (
            SELECT id FROM regional_delivery WHERE status='leased' AND (lease_until_ms<=? OR ?)
        )
    """, (at, at, interrupted))
    db.execute("""
        UPDATE regional_delivery SET status='uncertain',lease_until_ms=NULL,detail='Interrupted send; check chat'
        WHERE status='leased' AND (lease_until_ms<=? OR ?)
    """, (at, interrupted))
    db.execute("""
        UPDATE regional_delivery SET status='expired',detail='Message freshness window elapsed'
        WHERE status IN ('pending','retry') AND message_id IN (
            SELECT id FROM regional_message WHERE expires_ms<=?
        )
    """, (at,))


def dispatch_regional(app):
    sender = app.config.get("REGIONAL_SENDER")
    polling_ready = app.config.get("REGIONAL_POLL_READY")
    test_only = app.config.get("REGIONAL_TEST_ONLY", False)
    if sender is None or (polling_ready is not None and not polling_ready.is_set()):
        return False
    home = app.config["HOME"]
    at = now()
    with database(home) as db:
        db.execute("BEGIN IMMEDIATE")
        recover_deliveries(db, at)
        settings = db.execute("SELECT * FROM regional_settings WHERE id=1").fetchone()
        if settings["next_send_ms"] > at:
            return False
        row = db.execute(f"""
            SELECT q.id,q.subscriber_id,s.chat_id,m.caption,m.incident_id,
                   det.raw_label,det.observed_ms,i.score,i.level,i.confirmed_offset_ms,
                   e.state AS evidence_state,e.object_key,e.expires_ms,src.upload_id,(json_array_length(src.masks_json)>0 OR
                   (src.upload_id IS NOT NULL AND json_extract(src.settings_json,'$.diagram_evidence')=1)) AS masked,
                   det.x1,det.y1,det.x2,det.y2,
                   json_extract(src.settings_json,'$.photo_evidence') AS photo_evidence,
                   json_extract(src.settings_json,'$.private_photo_reviewed') AS private_photo_reviewed,
                   ({ELIGIBLE}) AS eligible
            FROM regional_delivery q JOIN regional_message m ON m.id=q.message_id
            JOIN subscriber s ON s.id=q.subscriber_id
            LEFT JOIN evidence e ON e.incident_id=m.incident_id AND e.kind='photo'
            LEFT JOIN incident i ON i.id=m.incident_id
            LEFT JOIN detection det ON det.id=i.detection_id LEFT JOIN run src ON src.id=det.run_id
            WHERE q.status IN ('pending','retry') AND q.due_ms<=? AND s.next_send_ms<=?
              AND m.confirmed_ms IS NOT NULL
              AND ((m.incident_id IS NOT NULL AND m.test_only=? AND ?) OR (m.incident_id IS NULL AND ?))
            ORDER BY CASE i.level WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END,q.id LIMIT 1
        """, (at, at, test_only, settings["alerts"] and app.config.get("REGIONAL_INCIDENT_ALERTS", False),
              settings["broadcasts"] and app.config.get("REGIONAL_BROADCASTS", False) and not test_only)).fetchone()
        if row is None:
            return False
        delivery_id = row["id"]
        if not row["eligible"]:
            db.execute("UPDATE regional_delivery SET status='suppressed',detail='Audience permission changed' WHERE id=?",
                       (delivery_id,))
            return True
        photo = None
        if row["incident_id"] is not None:
            if row["expires_ms"] and row["expires_ms"] > at:
                photo = telegram_image(home, row, private_review=test_only)
            if not photo:
                source = "Recording" if row["upload_id"] else "Camera"
                detail = "Masked evidence unavailable" if row["masked"] else f"{source} privacy masks are required"
                db.execute("UPDATE regional_delivery SET status='failed',detail=? WHERE id=?", (detail, delivery_id))
                return True
        sequence = db.execute("SELECT count(*)+1 FROM regional_attempt WHERE delivery_id=?",
                              (delivery_id,)).fetchone()[0]
        db.execute("INSERT INTO regional_attempt(delivery_id,sequence_no,started_ms) VALUES(?,?,?)",
                   (delivery_id, sequence, at))
        db.execute("UPDATE regional_delivery SET status='leased',lease_until_ms=? WHERE id=?", (at + 60_000, delivery_id))
        # Bound the bot-wide and per-chat delivery rates across restarts.
        db.execute("UPDATE regional_settings SET next_send_ms=? WHERE id=1", (at + 200,))
        db.execute("UPDATE subscriber SET next_send_ms=? WHERE id=?", (at + 1000, row["subscriber_id"]))

    status, message_id, detail, code, delay = sender.send(row["chat_id"], row["caption"], photo, sequence)
    if status == "retry" and sequence >= 6:
        status, detail = "failed", "Retry limit reached"
    finished = now()
    due = finished + max(delay or 0, 2 ** sequence) * 1000 if status == "retry" else finished
    with database(home) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            UPDATE regional_attempt SET finished_ms=?,outcome=?,api_code=?
            WHERE delivery_id=? AND sequence_no=? AND finished_ms IS NULL
        """, (finished, status, code, delivery_id, sequence))
        db.execute("""
            UPDATE regional_delivery
            SET status=CASE WHEN ?='retry' AND retries_cancelled=1 THEN 'suppressed' ELSE ? END,
                detail=CASE WHEN ?='retry' AND retries_cancelled=1 THEN detail ELSE ? END,
                due_ms=?,lease_until_ms=NULL,telegram_message_id=?
            WHERE id=? AND status='leased'
        """, (status, status, status, detail, due, message_id, delivery_id))
        if code == 429:
            db.execute("UPDATE regional_settings SET next_send_ms=max(next_send_ms,?) WHERE id=1",
                       (finished + (delay or 60) * 1000,))
        if code == 401:
            db.execute("UPDATE regional_settings SET alerts=0,broadcasts=0 WHERE id=1")
        if code == 403:
            db.execute("UPDATE subscriber SET blocked=1 WHERE id=?", (row["subscriber_id"],))
            cancel_ineligible(db, row["subscriber_id"])
        elif status == "retry":
            cancel_ineligible(db, row["subscriber_id"])
    return True
