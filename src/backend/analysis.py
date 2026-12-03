"""The upload worker processes one durable job at a time."""
import hashlib
import json
import logging

import cv2
import numpy as np

from . import demo, media
from .notifications import entitled
from .store import DAY, clock_time, database, digest, now, uid


def polygon(vertices, width, height):
    return np.rint(np.array(vertices) * (width - 1, height - 1)).astype(np.int32)


def masked_frame(frame, masks):
    image = frame.copy()
    height, width = image.shape[:2]
    for vertices in masks:
        cv2.fillPoly(image, [polygon(vertices, width, height)], (0, 0, 0))
    return image


def record(db, home, run, frame, pts, first_pts, observation, rule):
    track, _, score, box = observation
    key = f"{run['id']}/{track}/{rule['taxon_id']}"
    if db.execute("SELECT 1 FROM incident WHERE decision_key=?", (key,)).fetchone():
        return
    incident, detection, evidence = uid(), uid(), uid()
    created = now()
    db.execute("INSERT INTO detection VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (detection, run["id"], track, rule["taxon_id"], rule["name"], score, *box,
                first_pts, pts, None, created, rule["level"], "6 of 10 qualifying source-time slots"))
    db.execute("INSERT INTO incident(id,detection_id,decision_key,level,score,confirmed_offset_ms,created_ms) "
               "VALUES(?,?,?,?,?,?,?)", (incident, detection, key, rule["level"], score, pts, created))
    image = frame.copy()
    h, w = image.shape[:2]
    p1, p2 = polygon([box[:2], box[2:]], w, h)
    cv2.rectangle(image, p1, p2, (145, 221, 203), 2)
    label = f"{rule['name']}  {score:.0%}  {rule['level'].upper()}  {clock_time(pts)}"
    cv2.putText(image, label, (16, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (230, 245, 235), 1, cv2.LINE_AA)
    image = masked_frame(image, json.loads(run["masks_json"]))
    path = home / "evidence" / f"{evidence}.jpg"
    temp = path.with_suffix(".part")
    try:
        ok, jpeg = cv2.imencode(".jpg", image)
        if not ok:
            raise OSError("JPEG encoding failed")
        temp.write_bytes(jpeg.tobytes())
        temp.replace(path)
        state, object_key, sha, detail = "ready", path.name, hashlib.sha256(jpeg).hexdigest(), None
    except (OSError, cv2.error):
        state, object_key, sha, detail = "unavailable", None, None, "The evidence image could not be saved."
    finally:
        temp.unlink(missing_ok=True)
    days = db.execute("SELECT evidence_days FROM site WHERE id=1").fetchone()[0]
    db.execute("INSERT INTO evidence VALUES(?,?,'photo',?,?,?,?,?)",
               (evidence, incident, object_key, sha, state, detail, created + days * DAY))
    if rule["level"] in ("high", "critical"):
        for recipient in db.execute("SELECT p.*,a.role,a.enabled AS active FROM recipient p "
                                    "JOIN account a ON a.id=p.account_id"):
            allowed = entitled(recipient, rule["level"], created)
            db.execute("INSERT INTO delivery(id,incident_id,recipient_id,status,next_attempt_ms,detail) "
                       "VALUES(?,?,?,?,?,?)", (uid(), incident, recipient["id"],
                       "pending" if allowed else "suppressed", created,
                       None if allowed else "Recipient ineligible at confirmation."))


def process_next(app):
    home = app.config["HOME"]
    with database(home) as db:
        db.execute("BEGIN IMMEDIATE")
        run = db.execute("SELECT r.*,u.object_key,u.sha256 FROM run r JOIN upload u ON u.id=r.upload_id "
                         "WHERE r.state='queued' ORDER BY r.created_ms,r.id LIMIT 1").fetchone()
        if run is None:
            return False
        db.execute("UPDATE run SET state='running',started_ms=? WHERE id=?", (now(), run["id"]))
    state, reason = "completed", None
    try:
        path = home / "uploads" / run["object_key"]
        if (not app.config["DEMO"] or run["model_id"] != app.config["MODEL"] or
                digest(path) != run["sha256"] or run["sha256"] not in app.config["CLIPS"]):
            raise ValueError("Pinned fixture or model unavailable. Submit a new job after checking setup.")
        case = app.config["CLIPS"][run["sha256"]]
        zone = np.array(json.loads(run["zone_json"]), dtype=np.float32)
        votes, confirmed = {}, set()
        with database(home) as db:
            rules = {r["class_index"]: r for r in db.execute(
                "SELECT c.class_index,t.name,p.* FROM model_class c JOIN taxon t ON t.id=c.taxon_id "
                "JOIN rule p ON p.taxon_id=t.id WHERE c.model_id=? AND p.policy_id=? AND t.category='wildlife'",
                (run["model_id"], run["policy_id"]))}
        for slot, pts, frame in media.samples(path):
            with database(home) as db:
                for obs in demo.observations(case, slot):
                    track, index, score, (x1, _, x2, y2) = obs
                    rule = rules.get(index)
                    if not rule or score < rule["min_score"] or track in confirmed:
                        continue
                    if cv2.pointPolygonTest(zone, ((x1 + x2) / 2, y2), False) < 0:
                        continue
                    window = votes.setdefault((track, index), {})
                    window[slot] = pts
                    for old in list(window):
                        if old <= slot - 10:
                            del window[old]
                    if len(window) >= 6 and rule["level"] != "low":
                        record(db, home, run, frame, pts, min(window.values()), obs, rule)
                        confirmed.add(track)
                db.execute("UPDATE run SET last_offset_ms=? WHERE id=?", (pts, run["id"]))
    except (OSError, ValueError, cv2.error) as error:
        state = "failed"
        reason = str(error) if type(error) is ValueError else "The private video could not be read."
    except Exception:
        logging.getLogger(__name__).exception("Upload processing failed for run %s", run["id"])
        state, reason = "failed", "Processing failed. Check local storage and submit a new job."
    with database(home) as db:
        finished = now()
        db.execute("UPDATE run SET state=?,failure_code=?,ended_ms=? WHERE id=?", (state, reason, finished, run["id"]))
        db.execute("UPDATE upload SET expires_ms=?+(SELECT upload_hours*3600000 FROM site) WHERE id=?",
                   (finished, run["upload_id"]))
    return True
