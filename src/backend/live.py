"""Single-camera laboratory monitoring and its durable detection history."""
import json
import logging
import os
import re
from threading import Event, Lock, Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import cv2

from .evidence import masked_frame
from .analysis import EncounterWindow, model_rules, record, tracked_observations
from .capture import CameraReader, FRAME_INTERVAL, STALE_SECONDS
from .media import Problem
from .notifications import station_recipient
from .overlay import annotate
from .store import ist_time, audit, database, now, uid
from src.station.model import Tracker


def camera_source(camera):
    if camera["kind"] == "usb":
        return int(camera["locator_ref"])
    try:
        url = os.environ.get(camera["locator_ref"], "")
        parsed = urlsplit(url)
        if parsed.scheme in ("rtsp", "rtsps") and parsed.hostname and not any(c.isspace() for c in url):
            return url
    except ValueError:
        pass
    raise Problem("RTSP_SETUP", "Set the camera's RTSP environment variable on the station host.", 422)


def camera_reference(kind, reference):
    if kind == "usb" and re.fullmatch(r"[0-9]{1,2}", reference):
        return str(int(reference))
    if kind == "rtsp" and re.fullmatch(r"WILDLIFE_RTSP_[A-Z0-9_]{1,50}", reference):
        return reference
    raise Problem("CAMERA_SOURCE", "Enter a webcam index or a WILDLIFE_RTSP_ environment variable name.", 422)


class LiveMonitor:
    def __init__(self, app, *, reader=CameraReader, tracker=Tracker):
        self.app = app
        self.home = app.config["HOME"]
        self.reader = reader
        self.tracker = tracker
        self.control = Lock()
        self.stop_event = Event()
        self.worker = None
        self.run_id = None
        # The worker replaces this tuple atomically. Preview and status share one frame.
        self.latest = ("idle", None, None)

    def start(self, camera_id, actor, *, private_photo_reviewed=False):
        with self.control:
            self.require_idle()
            config = self.app.config
            if not config.get("REAL_MODEL"):
                raise Problem("MODEL_UNAVAILABLE", "Start the station with a model and laboratory policy.", 503)
            run_id, started = uid(), now()
            with database(self.home) as db:
                camera = db.execute("SELECT * FROM camera WHERE id=? AND enabled=1", (camera_id,)).fetchone()
                if camera is None:
                    raise Problem("CAMERA_UNAVAILABLE", "Select an enabled camera.", 404)
                source = camera_source(camera)
                db.execute(
                    "INSERT INTO run(id,site_id,camera_id,requested_by,model_id,policy_id,mode,source_name,"
                    "source_location,zone_json,masks_json,settings_json,state,created_ms,started_ms) "
                    "VALUES(?,1,?,?,?,?,'lab',?,?,?,?,?,'running',?,?)",
                    (run_id, camera_id, actor, config["MODEL"], config["LAB_POLICY"], camera["name"],
                     camera["location"], camera["zone_json"], camera["masks_json"],
                     json.dumps(dict(sample_hz=5, window=10, votes=6, photo_evidence=True,
                                     private_photo_reviewed=private_photo_reviewed, tracker="ByteTrack",
                                     camera_kind=camera["kind"])),
                     started, started))
                run = db.execute("SELECT * FROM run WHERE id=?", (run_id,)).fetchone()
                audit(db, actor, "live_started", "run", run_id, "accepted")
            self.run_id = run_id
            self.latest = ("connecting", None, None)
            self.stop_event.clear()
            self.worker = Thread(target=self.run, args=(run, camera["kind"], source), daemon=True)
            self.worker.start()
            return run_id

    def require_idle(self):
        if self.worker is not None and self.worker.is_alive():
            raise Problem("CAMERA_BUSY", "Stop the current camera session first.", 409)

    def check(self, camera):
        with self.control:
            self.require_idle()
            with self.reader(camera["kind"], camera_source(camera)) as reader:
                deadline = monotonic() + STALE_SECONDS
                while monotonic() < deadline and reader.active:
                    if reader.read() is not None:
                        return
                    sleep(0.05)
                reason = reader.failure_reason
                logging.getLogger(__name__).warning("Connection test failed for %s camera: %s", camera["kind"], reason)
            raise Problem("CAMERA_UNREACHABLE", "No camera frame arrived. Check the source and host permissions.", 503)

    def stop(self, actor=None, run_id=None):
        with self.control:
            if run_id is not None and run_id != self.run_id:
                raise Problem("CAMERA_SESSION", "Reload the page to see the current camera session.", 409)
            if self.worker is None or not self.worker.is_alive():
                return
            self.stop_event.set()
            if actor is not None:
                with database(self.home) as db:
                    audit(db, actor, "live_stop_requested", "run", self.run_id, "accepted")
            return self.worker

    def status(self):
        state, observed, preview = self.latest
        if state == "live" and now() - observed >= STALE_SECONDS * 1000:
            state, preview = "stale", None
        if self.stop_event.is_set() and state in ("connecting", "live", "stale", "reconnecting"):
            state, preview = "stopping", None
        return self.run_id, state, observed, preview

    def run(self, run, kind, source):
        state, reason = "stopped", None
        try:
            self.monitor(run, kind, source)
        except Exception as error:
            logging.getLogger(__name__).error("Live camera run %s failed (%s)", run["id"], type(error).__name__)
            state, reason = "failed", "Camera processing failed. Check model and local storage."
        finally:
            self.latest = (state, self.latest[1], None)
            with database(self.home) as db:
                db.execute("UPDATE run SET state=?,ended_ms=?,failure_code=? WHERE id=?",
                           (state, now(), reason, run["id"]))

    def monitor(self, run, kind, source):
        config = self.app.config
        detector = config["DETECTOR"]
        indices = {name: index for index, name in enumerate(detector.names)}
        masks = json.loads(run["masks_json"])
        with database(self.home) as db:
            rules = model_rules(db, run)
        levels = {r["name"]: r["level"] for r in rules.values()}
        anchor = monotonic()
        generation, retry = 0, 1
        while not self.stop_event.is_set():
            generation += 1
            tracker = self.tracker()
            window = EncounterWindow(run, rules, include_low=True)
            last = monotonic()
            last_slot = -1
            with self.reader(kind, source) as reader:
                while not self.stop_event.is_set() and monotonic() - last < STALE_SECONDS:
                    sample = reader.read()
                    if sample is None:
                        if not reader.active:
                            break
                        self.stop_event.wait(0.05)
                        continue
                    captured, observed, frame = sample
                    if monotonic() - captured >= STALE_SECONDS:
                        break
                    if last_slot >= 0 and captured - last >= STALE_SECONDS:
                        break
                    last = captured
                    pts = max(0, round((captured - anchor) * 1000))
                    slot = pts // round(FRAME_INTERVAL * 1000)
                    if slot <= last_slot:
                        continue
                    last_slot = slot
                    image = masked_frame(frame, masks)
                    with config["DETECTOR_LOCK"]:
                        predicted = detector.predict(image)
                    if self.stop_event.is_set():
                        break
                    if monotonic() - captured >= STALE_SECONDS:
                        break
                    height, width = image.shape[:2]
                    animals = tracker.update(predicted, width, height)
                    observations = tracked_observations(animals, indices, f"{generation}/")
                    with database(self.home) as db:
                        for first, observation, rule in window.advance(slot, pts, observations):
                            recipient_id = station_recipient(self.app, db)
                            record(db, self.home, run, image, pts, first, observation, rule, observed=observed,
                                   notify=recipient_id is not None, recipient_id=recipient_id,
                                   regional_notify=config.get("REGIONAL_INCIDENT_ALERTS", False),
                                   regional_test_only=config.get("REGIONAL_TEST_ONLY", False))
                        db.execute("UPDATE run SET last_offset_ms=? WHERE id=?", (pts, run["id"]))
                        db.execute("UPDATE camera SET last_frame_ms=? WHERE id=?", (observed, run["camera_id"]))
                    preview = annotate(image, animals, levels, threshold=0.65, track_prefix=f"{generation}/")
                    timestamp = ist_time(observed, "%H:%M:%S %Z")
                    cv2.putText(preview, timestamp, (8, height - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                                (255, 255, 255), 1, cv2.LINE_AA)
                    preview = masked_frame(preview, masks)
                    ok, jpeg = cv2.imencode(".jpg", preview)
                    if not ok:
                        raise RuntimeError("Live preview JPEG encoding failed")
                    self.latest = ("live", observed, jpeg.tobytes())
                    retry = 1
                if self.stop_event.is_set():
                    return
                reason = getattr(reader, "failure_reason", "camera disconnected")
                logging.getLogger(__name__).warning("Run %s (%s): %s. Reconnecting in %ss",
                                                    run["id"], kind, reason, retry)
            self.latest = ("reconnecting", self.latest[1], None)
            self.stop_event.wait(retry)
            retry = min(30, retry * 2)
