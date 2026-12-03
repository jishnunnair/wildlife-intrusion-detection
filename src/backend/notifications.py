"""One durable, independently dispatched intent per incident and private recipient."""
from datetime import datetime, timezone

import requests

from .store import DAY, clock_time, database, now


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
            if result.ok and payload.get("ok"):
                return "accepted", int(payload["result"]["message_id"]), "Telegram API accepted", result.status_code, None
            code = payload.get("error_code", result.status_code)
            if code == 429:
                seconds = max(1, int(payload.get("parameters", {}).get("retry_after", 60)))
                return "retry", None, "Telegram rate limit", code, seconds
            if code in (400, 401, 403):
                return "failed", None, "Telegram rejected the request", code, None
            return "uncertain", None, "Acceptance could not be confirmed", code, None
        except requests.ConnectTimeout:
            return "retry", None, "Connection timed out before sending", None, 2
        except (requests.RequestException, KeyError, TypeError, ValueError):
            return "uncertain", None, "Acceptance could not be confirmed", None, None


def dispatch_next(app):
    home = app.config["HOME"]
    at = now()
    with database(home) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE attempt SET finished_ms=?,result='uncertain' WHERE finished_ms IS NULL AND "
                   "delivery_id IN (SELECT id FROM delivery WHERE status='leased' AND lease_until_ms<=?)", (at, at))
        db.execute("UPDATE delivery SET status='uncertain',lease_until_ms=NULL,detail='Send lease elapsed; check chat' "
                   "WHERE status='leased' AND lease_until_ms<=?", (at,))
        row = db.execute("""
            SELECT q.id AS delivery_id, q.recipient_id, i.id AS incident_id, i.level,i.score,i.created_ms,
                   i.confirmed_offset_ms,d.raw_label,d.id AS detection_id,r.source_name,r.source_location,
                   u.duration_ms,e.object_key,e.expires_ms,e.state AS evidence_state,p.*,a.role,a.enabled AS active
            FROM delivery q JOIN incident i ON i.id=q.incident_id JOIN detection d ON d.id=i.detection_id
            JOIN run r ON r.id=d.run_id JOIN upload u ON u.id=r.upload_id
            JOIN evidence e ON e.incident_id=i.id AND e.kind='photo' JOIN recipient p ON p.id=q.recipient_id
            JOIN account a ON a.id=p.account_id
            WHERE q.status IN ('pending','retry') AND q.next_attempt_ms<=?
            AND NOT EXISTS (SELECT 1 FROM delivery delayed JOIN attempt t ON t.delivery_id=delayed.id
                            WHERE delayed.recipient_id=q.recipient_id AND t.api_code=429
                            AND delayed.status='retry' AND delayed.next_attempt_ms>?)
            ORDER BY (i.level='critical') DESC,i.created_ms,q.id LIMIT 1""", (at, at)).fetchone()
        if row is None:
            return False
        did = row["delivery_id"]
        if at >= row["created_ms"] + DAY or not entitled(row, row["level"], at):
            status = "expired" if at >= row["created_ms"] + DAY else "suppressed"
            db.execute("UPDATE delivery SET status=?,detail=? WHERE id=?", (status, "Age or recipient check", did))
            return True
        seq = db.execute("SELECT count(*)+1 FROM attempt WHERE delivery_id=?", (did,)).fetchone()[0]
        attempt = db.execute("INSERT INTO attempt(delivery_id,sequence_no,started_ms) VALUES(?,?,?)",
                             (did, seq, at)).lastrowid
        db.execute("UPDATE delivery SET status='leased',lease_until_ms=? WHERE id=?", (at + 60_000, did))
    analyzed = datetime.fromtimestamp(row["created_ms"] / 1000, timezone.utc).isoformat(timespec="seconds")
    caption = (f"DEMO · {row['level'].upper()} · Uploaded video\n{row['raw_label']} · score {row['score']:.0%}\n"
               f"{row['source_name']} · {row['source_location']}\nClip time {clock_time(row['confirmed_offset_ms'])}"
               f" of {clock_time(row['duration_ms'])}\nAnalyzed {analyzed}\nDetection {row['detection_id']}\n"
               f"Incident {row['incident_id']} · Open in the local console. Human review pending.")
    photo = None
    if row["evidence_state"] == "ready" and row["expires_ms"] > at:
        try:
            photo = (home / "evidence" / row["object_key"]).read_bytes()
        except OSError:
            pass
    if photo is None:
        caption += "\nEvidence image unavailable."
    sender = app.config["SENDER"]
    status, mid, detail, code, delay = sender.send(row["private_chat_id"], caption, photo, attempt)
    if status == "retry" and seq >= 6:
        status, detail = "failed", "Retry limit reached"
    due = now() + (max(delay or 0, 2 ** seq) * 1000 if status == "retry" else 0)
    with database(home) as db:
        db.execute("UPDATE delivery SET status=?,telegram_message_id=?,detail=?,next_attempt_ms=?,"
                   "lease_until_ms=NULL WHERE id=?", (status, mid, detail, due, did))
        db.execute("UPDATE attempt SET finished_ms=?,result=?,api_code=? WHERE id=?", (now(), status, code, attempt))
        if code == 403:
            db.execute("UPDATE recipient SET enabled=0 WHERE id=?", (row["recipient_id"],))
    return True
