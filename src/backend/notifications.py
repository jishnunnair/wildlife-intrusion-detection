"""One durable, independently dispatched intent per incident and private recipient."""
import hashlib
from threading import Lock

from flask import abort, g, render_template, request, url_for

import requests

from .evidence import telegram_image
from .feedback import enhanced_form, saved
from .media import Problem
from .store import ist_time, DAY, audit, clock_time, database, now


def entitled(row, level, at):
    return (row["active"] and row["enabled"] and row["role"] in ("operator", "admin")
            and row["private_chat_id"] > 0 and row["private_chat_id"] == row["telegram_user_id"]
            and row[f"push_{level}"] and (row["mute_until_ms"] or 0) <= at)


class LocalSender:
    def send(self, chat, caption, photo, attempt):
        return "accepted", attempt, "Simulated locally", None, None


class TelegramSender:
    def __init__(self, token):
        self.token = token

    def send(self, chat, caption, photo, attempt):
        method = "sendPhoto" if photo else "sendMessage"
        data = {"chat_id": chat, "caption" if photo else "text": caption}
        files = {"photo": ("evidence.jpg", photo, "image/jpeg")} if photo else None
        try:
            result = requests.post(f"https://api.telegram.org/bot{self.token}/{method}", data=data,
                                   files=files, timeout=(4, 12), allow_redirects=False)
            payload = result.json()
            if not isinstance(payload, dict):
                return "uncertain", None, "Unexpected Telegram response", result.status_code, None
            if 200 <= result.status_code < 300 and payload.get("ok"):
                message_id = payload["result"]["message_id"]
                if type(message_id) is int and 0 < message_id < 2**63:
                    return "accepted", message_id, "Telegram API accepted", result.status_code, None
                return "uncertain", None, "Telegram response had no usable message ID", result.status_code, None
            code = payload.get("error_code", result.status_code)
            if type(code) is not int:
                code = result.status_code
            if code == 429:
                parameters = payload.get("parameters")
                seconds = parameters.get("retry_after") if isinstance(parameters, dict) else None
                # Bound the stored delay while still respecting Telegram's requested wait:
                # values beyond the maximum alert age always expire before sending.
                seconds = min(seconds, DAY // 1000) if type(seconds) is int and seconds > 0 else 60
                return "retry", None, "Telegram rate limit", code, seconds
            if code in (400, 401, 403):
                detail = {400: "Telegram rejected the request", 401: "Telegram rejected the bot token",
                          403: "Telegram denied access to the private chat"}[code]
                return "failed", None, detail, code, None
            return "uncertain", None, "Acceptance could not be confirmed", code, None
        except requests.ConnectTimeout:
            return "retry", None, "Connection timed out before sending", None, 2
        except (requests.RequestException, KeyError, TypeError, ValueError):
            return "uncertain", None, "Acceptance could not be confirmed", None, None


class StationTelegram:
    """One configured private recipient and a persisted commissioning result."""
    def __init__(self, sender, chat_id):
        self.sender = sender
        self.chat_id = chat_id
        self.fingerprint = hashlib.sha256(sender.token.encode()).hexdigest()
        self.test_lock = Lock()
        self.test_after_ms = 0

    def recipient(self, db):
        return db.execute(
            "SELECT p.*,a.role,a.enabled AS active,a.username FROM recipient p "
            "JOIN account a ON a.id=p.account_id WHERE p.private_chat_id=?", (self.chat_id,)
        ).fetchone()

    def commissioned_recipient(self, db):
        row = self.recipient(db)
        if row is not None:
            test = db.execute(
                "SELECT 1 FROM telegram_commissioning WHERE recipient_id=? AND token_fingerprint=?",
                (row["id"], self.fingerprint)
            ).fetchone()
            if test:
                return row["id"]
        return None


def station_recipient(app, db):
    telegram = app.config.get("STATION_TELEGRAM")
    return telegram.commissioned_recipient(db) if telegram else None


def install_settings(app):
    home = app.config["HOME"]
    telegram = app.config.get("STATION_TELEGRAM")

    @app.route("/settings/telegram", methods=["GET", "POST"])
    def telegram_settings():
        if g.user["role"] != "admin":
            abort(403)
        result = None
        http_status = 200
        with database(home) as db:
            recipient = telegram.recipient(db) if telegram else None
        if request.method == "POST":
            if not telegram or not recipient or not any(
                    entitled(recipient, level, now()) for level in ("high", "critical")):
                raise Problem("TELEGRAM_SETUP", "Configure an eligible private recipient before testing.", 409)
            if not telegram.test_lock.acquire(blocking=False):
                raise Problem("TEST_BUSY", "A Telegram setup test is already running.", 409)
            try:
                if now() < telegram.test_after_ms:
                    raise Problem("TEST_LIMIT", "Wait for the Telegram test cooldown before trying again.", 429)
                with database(home) as db:
                    if telegram.commissioned_recipient(db):
                        raise Problem("TEST_COMPLETE", "This private recipient has already passed the setup test.", 409)
                status, mid, detail, code, delay = telegram.sender.send(
                    telegram.chat_id, "WildGuard AI · Telegram setup test. "
                    "This message contains no incident data.", None, 0
                )
                with database(home) as db:
                    if status == "accepted":
                        db.execute("INSERT INTO telegram_commissioning VALUES(?,?,?,?) "
                                   "ON CONFLICT(recipient_id) DO UPDATE SET token_fingerprint=excluded.token_fingerprint,"
                                   "accepted_ms=excluded.accepted_ms,message_id=excluded.message_id",
                                   (recipient["id"], telegram.fingerprint, now(), mid))
                    elif code in (401, 403):
                        db.execute("DELETE FROM telegram_commissioning WHERE recipient_id=? AND token_fingerprint=?",
                                   (recipient["id"], telegram.fingerprint))
                    audit(db, g.user["id"], "telegram_setup_test", "recipient", recipient["id"], detail)
                result = f"{detail}. Message ID {mid}." if status == "accepted" else detail + "."
                if status == "accepted":
                    return saved(url_for("telegram_settings"), result)
                http_status = 503 if status == "retry" else 502
                if delay:
                    telegram.test_after_ms = now() + delay * 1000
                    result += f" Wait at least {delay} seconds before testing again."
                if enhanced_form():
                    raise Problem("TELEGRAM_TEST", result, http_status)
            finally:
                telegram.test_lock.release()
        with database(home) as db:
            commissioned = station_recipient(app, db)
            test = db.execute(
                "SELECT accepted_ms,message_id FROM telegram_commissioning "
                "WHERE recipient_id=? AND token_fingerprint=?", (recipient["id"], telegram.fingerprint)
            ).fetchone() if recipient else None
        eligible = bool(recipient and any(entitled(recipient, level, now()) for level in ("high", "critical")))
        return render_template("telegram.html", configured=bool(telegram), ready=eligible and commissioned,
                               test=test, can_test=eligible and not commissioned, result=result, recipient=recipient), http_status


def alert_caption(row):
    def single_line(value):
        return " ".join(value.split())[:100]

    if row["upload_id"] is not None:
        kind = "Uploaded video"
        timing = (f"Clip time {clock_time(row['confirmed_offset_ms'])} of {clock_time(row['duration_ms'])}"
                  f"\nAnalyzed {ist_time(row['created_ms'])}")
    else:
        kind = {"usb": "Live webcam", "rtsp": "Live RTSP camera"}.get(row["camera_kind"], "Live camera")
        timing = f"Observed {ist_time(row['observed_ms'] or row['created_ms'])}"
    prefix = "DEMO / RECORDED FOOTAGE · " if row["upload_id"] is not None else (
        "DEMO · " if row["mode"] == "lab" else ""
    )
    level = row["level"].upper()
    if level == "CRITICAL":
        level += " · Verify now"
    return (f"{prefix}{level} · {kind}\n{single_line(row['raw_label'])} · Confidence {row['score']:.1%}\n"
            f"{single_line(row['source_name'])} · {single_line(row['source_location'])}\n{timing}\n"
            f"Incident {row['incident_id']} · Open in WildGuard AI. Human review pending.")


def dispatch_next(app):
    home = app.config["HOME"]
    at = now()
    with database(home) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE attempt SET finished_ms=?,result='uncertain' WHERE finished_ms IS NULL AND "
                   "delivery_id IN (SELECT id FROM delivery WHERE status='leased' AND lease_until_ms<=?)", (at, at))
        db.execute("UPDATE delivery SET status='uncertain',lease_until_ms=NULL,detail='Send lease elapsed; check chat' "
                   "WHERE status='leased' AND lease_until_ms<=?", (at,))
        db.execute("""
            UPDATE delivery SET status='expired',detail='Alert freshness window elapsed'
            WHERE status IN ('pending','retry') AND EXISTS (
                SELECT 1 FROM incident i JOIN detection d ON d.id=i.detection_id JOIN run r ON r.id=d.run_id
                WHERE i.id=delivery.incident_id AND i.created_ms <= CASE WHEN r.upload_id IS NULL THEN ? ELSE ? END
            )""", (at - 5 * 60_000, at - DAY))
        recipient_id = station_recipient(app, db)
        if not app.config["DEMO"] and recipient_id is None:
            return False
        row = db.execute("""
            SELECT q.id AS delivery_id, q.recipient_id, i.id AS incident_id, i.level,i.score,i.created_ms,
                   i.confirmed_offset_ms,d.raw_label,d.observed_ms,r.source_name,r.source_location,r.mode,
                   r.upload_id,json_extract(r.settings_json,'$.camera_kind') AS camera_kind,
                   u.duration_ms,e.object_key,e.expires_ms,(json_array_length(r.masks_json)>0 OR
                   (r.upload_id IS NOT NULL AND json_extract(r.settings_json,'$.diagram_evidence')=1)) AS masked,
                   d.x1,d.y1,d.x2,d.y2,
                   json_extract(r.settings_json,'$.photo_evidence') AS photo_evidence,
                   json_extract(r.settings_json,'$.private_photo_reviewed') AS private_photo_reviewed,
                   e.state AS evidence_state,p.*,a.role,a.enabled AS active
            FROM delivery q JOIN incident i ON i.id=q.incident_id JOIN detection d ON d.id=i.detection_id
            JOIN run r ON r.id=d.run_id LEFT JOIN upload u ON u.id=r.upload_id
            LEFT JOIN evidence e ON e.incident_id=i.id AND e.kind='photo' JOIN recipient p ON p.id=q.recipient_id
            JOIN account a ON a.id=p.account_id
            WHERE q.status IN ('pending','retry') AND q.next_attempt_ms<=?
            AND (? IS NULL OR q.recipient_id=?)
            AND i.level IN ('high','critical') AND r.mode IN ('lab','field')
            AND NOT EXISTS (SELECT 1 FROM delivery delayed JOIN attempt t ON t.delivery_id=delayed.id
                            WHERE delayed.recipient_id=q.recipient_id AND t.api_code=429
                            AND delayed.next_attempt_ms>?)
            ORDER BY (i.level='critical') DESC,i.created_ms,q.id LIMIT 1""",
                         (at, recipient_id, recipient_id, at)).fetchone()
        if row is None:
            return False
        did = row["delivery_id"]
        if not entitled(row, row["level"], at):
            db.execute("UPDATE delivery SET status='suppressed',detail='Recipient no longer eligible' WHERE id=?", (did,))
            return True
        seq = db.execute("SELECT count(*)+1 FROM attempt WHERE delivery_id=?", (did,)).fetchone()[0]
        attempt = db.execute("INSERT INTO attempt(delivery_id,sequence_no,started_ms) VALUES(?,?,?)",
                             (did, seq, at)).lastrowid
        db.execute("UPDATE delivery SET status='leased',lease_until_ms=? WHERE id=?", (at + 60_000, did))
    caption = alert_caption(row)
    photo = None
    if row["expires_ms"] and row["expires_ms"] > at:
        photo = telegram_image(home, row, private_review=recipient_id is not None,
                               demo=app.config["DEMO"])
    if photo is None and not app.config["DEMO"]:
        detail = "Masked evidence unavailable" if row["masked"] else "Source privacy masks are required"
        with database(home) as db:
            db.execute("UPDATE attempt SET finished_ms=?,result='failed' WHERE id=?", (now(), attempt))
            db.execute("UPDATE delivery SET status='failed',detail=?,lease_until_ms=NULL WHERE id=?", (detail, did))
        return True
    if photo is None:
        caption += "\nEvidence image unavailable."
    sender = app.config["SENDER"]
    status, mid, detail, code, delay = sender.send(row["private_chat_id"], caption, photo, attempt)
    if status == "retry" and seq >= 6:
        status, detail = "failed", "Retry limit reached"
    due = now() + (max(delay or 0, 2 ** seq) * 1000 if status == "retry" or code == 429 else 0)
    with database(home) as db:
        updated = db.execute("UPDATE attempt SET finished_ms=?,result=?,api_code=? WHERE id=? AND finished_ms IS NULL",
                             (now(), status, code, attempt)).rowcount
        if not updated:
            return True
        db.execute("UPDATE delivery SET status=?,telegram_message_id=?,detail=?,next_attempt_ms=?,"
                   "lease_until_ms=NULL WHERE id=?", (status, mid, detail, due, did))
        if code in (401, 403) and (telegram := app.config.get("STATION_TELEGRAM")):
            db.execute("DELETE FROM telegram_commissioning WHERE recipient_id=? AND token_fingerprint=?",
                       (row["recipient_id"], telegram.fingerprint))
        if code == 403:
            db.execute("UPDATE recipient SET enabled=0 WHERE id=?", (row["recipient_id"],))
    return True
