"""The upload worker processes one durable job at a time."""
import hashlib
import json
import logging
from datetime import datetime, timezone

import cv2
import numpy as np

from . import demo, media, timeline
from .notifications import entitled, station_recipient
from .regional import enqueue_incident
from .store import DAY, clock_time, database, digest, now, uid


def polygon(vertices, width, height):
    return np.rint(np.array(vertices) * (width - 1, height - 1)).astype(np.int32)


def masked_frame(frame, masks):
    image = frame.copy()
    height, width = image.shape[:2]
    for vertices in masks:
        cv2.fillPoly(image, [polygon(vertices, width, height)], (0, 0, 0))
    return image


def record(db, home, run, frame, pts, first_pts, observation, rule, *, observed=None, notify=False,
           recipient_id=None, regional_notify=False, regional_test_only=False):
    track, _, score, box = observation
    key = f"{run['id']}/{track}/{rule['taxon_id']}"
    if db.execute("SELECT 1 FROM detection WHERE run_id=? AND track_key=?", (run["id"], track)).fetchone():
        return
    incident, detection, evidence = uid(), uid(), uid()
    created = now()
    db.execute("INSERT INTO detection VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (detection, run["id"], track, rule["taxon_id"], rule["name"], score, *box,
                first_pts, pts, observed, created, rule["level"], "6 of 10 qualifying source-time slots"))
    if rule["level"] == "low":
        return
    db.execute("INSERT INTO incident(id,detection_id,decision_key,level,score,confirmed_offset_ms,created_ms) "
               "VALUES(?,?,?,?,?,?,?)", (incident, detection, key, rule["level"], score, pts, created))
    diagram = bool(run["upload_id"] and json.loads(run["settings_json"]).get("diagram_evidence"))
    image = np.zeros_like(frame) if diagram else frame.copy()
    h, w = image.shape[:2]
    p1, p2 = polygon([box[:2], box[2:]], w, h)
    cv2.rectangle(image, p1, p2, (145, 221, 203), 2)
    instant = (clock_time(pts) if observed is None else
               datetime.fromtimestamp(observed / 1000, timezone.utc).strftime("%H:%M:%S UTC"))
    label = f"{rule['name']}  {score:.0%}  {rule['level'].upper()}  {instant}"
    cv2.putText(image, label, (16, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (230, 245, 235), 1, cv2.LINE_AA)
    image = masked_frame(image, json.loads(run["masks_json"]))
    if diagram:
        cv2.putText(image, "Detection diagram - footage withheld", (12, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (230, 245, 235), 1, cv2.LINE_AA)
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
    legacy_chat = None
    if notify and rule["level"] in ("high", "critical"):
        for recipient in db.execute("SELECT p.*,a.role,a.enabled AS active FROM recipient p "
                                    "JOIN account a ON a.id=p.account_id WHERE (? IS NULL OR p.id=?)",
                                    (recipient_id, recipient_id)):
            allowed = entitled(recipient, rule["level"], created)
            db.execute("INSERT INTO delivery(id,incident_id,recipient_id,status,next_attempt_ms,detail) "
                       "VALUES(?,?,?,?,?,?)", (uid(), incident, recipient["id"],
                       "pending" if allowed else "suppressed", created,
                       None if allowed else "Recipient ineligible at confirmation."))
            if allowed:
                legacy_chat = recipient["private_chat_id"]
    if regional_notify:
        enqueue_incident(db, run, incident, created, observed, rule, score, exclude_chat=legacy_chat,
                         test_only=regional_test_only, clip_offset=pts)


def model_rules(db, run):
    return {r["class_index"]: r for r in db.execute(
        "SELECT c.class_index,t.name,p.* FROM model_class c JOIN taxon t ON t.id=c.taxon_id "
        "JOIN rule p ON p.taxon_id=t.id WHERE c.model_id=? AND p.policy_id=? AND t.category='wildlife'",
        (run["model_id"], run["policy_id"]))}


def tracked_observations(animals, indices, prefix=""):
    return [(f"{prefix}{a.track}", indices[a.species], float(a.score), tuple(float(v) for v in a.box))
            for a in animals if a.track is not None]


class EncounterWindow:
    def __init__(self, run, rules, *, include_low=False):
        self.zone = np.array(json.loads(run["zone_json"]), dtype=np.float32)
        self.rules = rules
        self.include_low = include_low
        self.votes = {}
        self.confirmed = set()

    def advance(self, slot, pts, observations):
        # Prune inactive tracks too, including after skipped slots.
        for key, window in list(self.votes.items()):
            while window and next(iter(window)) <= slot - 10:
                del window[next(iter(window))]
            if not window:
                del self.votes[key]
        for obs in observations:
            track, index, score, (x1, _, x2, y2) = obs
            rule = self.rules.get(index)
            if not rule or score < rule["min_score"] or track in self.confirmed:
                continue
            if cv2.pointPolygonTest(self.zone, ((x1 + x2) / 2, y2), False) < 0:
                continue
            window = self.votes.setdefault((track, index), {})
            window[slot] = pts
            if len(window) >= 6 and (self.include_low or rule["level"] != "low"):
                self.confirmed.add(track)
                yield min(window.values()), obs, rule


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
        if run["model_id"] != app.config["MODEL"] or digest(path) != run["sha256"]:
            raise ValueError("Model or video integrity check failed.")

        is_demo = app.config["DEMO"]

        if is_demo:
            if run["sha256"] not in app.config["CLIPS"]:
                raise ValueError("Unknown demonstration clip.")
            case = app.config["CLIPS"][run["sha256"]]
        elif app.config.get("REAL_MODEL"):
            from src.station.model import Tracker
            detector = app.config["DETECTOR"]
            tracker = Tracker()
            indices = {name: i for i, name in enumerate(detector.names)}
        else:
            raise ValueError("Inference model unavailable.")

        with database(home) as db:
            rules = model_rules(db, run)
        encounters = EncounterWindow(run, rules)
        scoped = run["upload_region_id"] is not None
        masked = bool(json.loads(run["masks_json"]))
        frames = []
        levels = {r["name"]: r["level"] for r in rules.values()}

        for slot, pts, frame in media.samples(path):
            if is_demo:
                observations = demo.observations(case, slot)
            else:
                height, width = frame.shape[:2]
                with app.config["DETECTOR_LOCK"]:
                    predicted = detector.predict(frame)
                animals = tracker.update(predicted, width, height)
                if not masked:
                    frames.append(timeline.capture(pts, animals, levels))

                observations = tracked_observations(animals, indices)

            with database(home) as db:
                for first, obs, rule in encounters.advance(slot, pts, observations):
                    recipient_id = None if scoped else station_recipient(app, db)
                    record(db, home, run, frame, pts, first, obs, rule,
                           notify=is_demo or recipient_id is not None, recipient_id=recipient_id,
                           regional_notify=scoped and app.config.get("REGIONAL_INCIDENT_ALERTS", False),
                           regional_test_only=app.config.get("REGIONAL_TEST_ONLY", False))
                db.execute("UPDATE run SET last_offset_ms=? WHERE id=?", (pts, run["id"]))
        if not is_demo and frames:
            timeline.save_timeline(path, frames)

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
