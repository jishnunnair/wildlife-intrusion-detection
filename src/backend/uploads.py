import json
import shutil
import threading
import unicodedata
from pathlib import PureWindowsPath

import cv2
import numpy as np
import subprocess

from . import demo, media
from .evidence import polygon
from .media import Problem
from .regional import SELECTABLE_REGIONS
from .store import database, digest, now, uid

admission = threading.BoundedSemaphore(1)


def make_playback(source, target, masks):
    """Burn the pinned masks into a silent copy; the original never has a web route."""
    cap = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)
    try:
        ok, frame = cap.read()
        if not ok:
            raise Problem("VIDEO_DAMAGED", "OpenCV could not read the video.", 422)
    finally:
        cap.release()
    height, width = frame.shape[:2]
    overlay = np.zeros((height, width, 4), dtype=np.uint8)
    for vertices in masks:
        cv2.fillPoly(overlay, [polygon(vertices, width, height)], (0, 0, 0, 255))
    ok, png = cv2.imencode(".png", overlay)
    if not ok:
        raise Problem("PLAYBACK", "Unable to prepare private playback. Try again.", 503)
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *media.MOV_INPUT,
                        *media.DECODE_LIMITS, "-i", str(source), "-f", "image2pipe", "-i", "pipe:0",
                        "-filter_complex", "[0:v:0][1:v:0]overlay[v]", "-map", "[v]", "-an", "-map_metadata", "-1",
                        "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
                        "-movflags", "+faststart", "-f", "mp4", str(target)], input=png.tobytes(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=True)
    except subprocess.SubprocessError as error:
        raise Problem("PLAYBACK", "Unable to prepare privacy-filtered playback. Check FFmpeg and disk space.", 503) from error


def upload_scope(district, region, raw_masks):
    scoped = bool(district or region)
    if scoped and not all(value and value.isascii() and value.isdecimal() and 0 < len(value) <= 8
                          for value in (district, region)):
        raise Problem("UPLOAD_REGION", "Select both the district and its region.", 422)
    try:
        masks = media.privacy_masks(raw_masks)
    except (ValueError, TypeError, OverflowError):
        raise Problem("UPLOAD_MASKS", "Invalid privacy area. Clear the selection and draw it again.", 422) from None
    return (int(district), int(region), masks) if scoped else (None, None, masks)


def selected_region(db, district_id, region_id, state_id):
    scope = db.execute(SELECTABLE_REGIONS + " AND r.id=? AND d.id=? AND r.notifications=1"
                       " AND (? IS NULL OR s.id=?)", (region_id, district_id, state_id, state_id)).fetchone()
    if scope is None:
        raise Problem("UPLOAD_REGION", "Select an active region with notifications enabled in this district.", 422)
    return scope


def accept(app, actor, key, file, *, state=None, district=None, region=None, raw_masks=None, masks_reviewed=False,
           private_photo_reviewed=False):
    if not key or len(key) > 128 or not key.isascii() or not key.isprintable():
        raise Problem("REQUEST_KEY", "Supply a request key of up to 128 printable characters.", 400)
    if not file or not file.filename:
        raise Problem("NO_FILE", "Choose an H.264 MP4 to analyze.", 400)
    # Only the display label comes from the client. Storage always uses an opaque ID.
    supplied = PureWindowsPath(file.filename).name
    name = "".join(c for c in supplied if not unicodedata.category(c).startswith("C")).strip()
    if len(name) > 150:
        name = name[:140] + name[-10:]
    is_demo = app.config["DEMO"]
    if is_demo and (state or district or region):
        raise Problem("UPLOAD_REGION", "Regional uploads require the named-account station.", 422)
    district_id, region_id, upload_masks = upload_scope(district, region, raw_masks)
    if state and (not state.isascii() or not state.isdecimal() or len(state) > 8 or not region_id):
        raise Problem("UPLOAD_REGION", "Select a valid state, district and region.", 422)
    state_id = int(state) if state else None
    if not is_demo and json.loads(upload_masks) and not masks_reviewed:
        raise Problem("MASK_REVIEW", "Review the masked recording before sharing its image, or clear the masks.", 422)
    test_only = bool(region_id is not None and app.config.get("REGIONAL_TEST_ONLY"))
    home = app.config["HOME"]
    if not admission.acquire(blocking=False):
        raise Problem("ADMISSION_BUSY", "Another clip is being validated. Retry in a moment.", 429)
    upload, run = uid(), uid()
    staging = home / "staging" / upload
    playback = staging.with_suffix(".view")
    original = home / "uploads" / (upload + ".mp4")
    view = original.with_suffix(".view.mp4")
    committed = False
    try:
        if shutil.disk_usage(home).free < 3 * media.LIMIT:
            raise Problem("DISK_SPACE", "Free at least 750 MiB of local storage and retry.", 503)
        with staging.open("xb") as out:
            size = 0
            while chunk := file.stream.read(1024 * 1024):
                size += len(chunk)
                if size > media.LIMIT:
                    raise Problem("FILE_SIZE", "Choose a video of 250 MiB or less.", 413)
                out.write(chunk)
        sha = digest(staging)
        with database(home) as db:
            if private_photo_reviewed:
                private_route = test_only or (region_id is None and app.config.get("STATION_TELEGRAM"))
                admin = db.execute("SELECT 1 FROM account WHERE id=? AND enabled=1 AND role='admin'", (actor,)).fetchone()
                if not admin or is_demo or not private_route:
                    raise Problem("PHOTO_REVIEW", "Photo approval requires an administrator and a private test destination.", 403)
            previous = db.execute("""
                SELECT r.id,u.sha256,r.upload_region_id,r.masks_json,r.upload_test_only,r.settings_json
                FROM upload u JOIN run r ON r.upload_id=u.id
                WHERE u.owner_id=? AND u.request_key=?
            """, (actor, key)).fetchone()
            if previous:
                pinned = json.loads(previous["settings_json"])
                pinned_state = pinned.get("upload_state_id")
                if state_id is not None and pinned_state is None:
                    # Pre-migration runs pinned the district, which uniquely determines the state.
                    legacy = db.execute("SELECT o.state_id FROM district d JOIN official_district o "
                                        "ON o.id=d.official_id WHERE d.id=?", (pinned.get("upload_district_id"),)).fetchone()
                    pinned_state = legacy[0] if legacy else None
                same_scope = (
                    (state_id is None or state_id == pinned_state)
                    and previous["upload_region_id"] == region_id
                    and json.loads(previous["settings_json"]).get("upload_district_id") == district_id
                    and (is_demo or json.loads(previous["masks_json"]) == json.loads(upload_masks))
                    and bool(json.loads(previous["settings_json"]).get("private_photo_reviewed")) == private_photo_reviewed
                    and previous["upload_test_only"] == test_only
                )
                if previous["sha256"] != sha or not same_scope:
                    raise Problem("KEY_CONFLICT", "Start a new upload to change the file or alert settings.", 409)
                return previous["id"]
        duration = media.validate(staging, name)
        if not app.config["DEMO"] and not app.config.get("REAL_MODEL"):
            raise Problem("MODEL_UNAVAILABLE", "Inference is unavailable until validated weights and a class map are installed.", 503)
        if app.config["DEMO"] and sha not in app.config["CLIPS"]:
            raise Problem("FIXTURE_ONLY", "Demo mode accepts the two sample clips below. Download one and try again.", 422)
        with database(home) as db:
            count = db.execute("SELECT count(*) FROM run WHERE requested_by=? AND state IN ('queued','running')",
                               (actor,)).fetchone()[0]
            if region_id is not None:
                selected_region(db, district_id, region_id, state_id)
            if count >= 3:
                raise Problem("JOB_LIMIT", "Wait for one of your three active jobs to finish.", 429)
        policy_id = "demo-v1" if is_demo else app.config["LAB_POLICY"]
        zone = demo.ZONE
        masks = demo.MASKS if is_demo else upload_masks
        location = "Demo enclosure" if is_demo else "Laboratory upload"

        settings = {"sample_hz": 5, "window": 10, "votes": 6}

        if not is_demo:
            settings.update(photo_evidence=True, private_photo_reviewed=private_photo_reviewed)

        if is_demo:
            settings["fixture"] = app.config["CLIPS"][sha]

        if region_id is not None:
            settings["upload_district_id"] = district_id
        make_playback(staging, playback, json.loads(masks))
        with database(home) as db:
            db.execute("BEGIN IMMEDIATE")
            if region_id is not None:
                scope = selected_region(db, district_id, region_id, state_id)
                settings["upload_state_id"] = scope["state_id"]
                location = f"{scope['state_name']} / {scope['district_name']} / {scope['name']}"
            created = now()
            staging.replace(original)
            playback.replace(view)
            db.execute("INSERT INTO upload VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                       (upload, actor, key, name, original.name, sha, size, duration, created))
            db.execute(
                "INSERT INTO run(id,site_id,upload_id,requested_by,model_id,policy_id,mode,source_name,"
                "source_location,zone_json,masks_json,settings_json,state,created_ms,upload_region_id,upload_test_only) "
                "VALUES(?,1,?,?,?,?,'lab',?,?,?,?,?,'queued',?,?,?)",
                (run, upload, actor, app.config["MODEL"], policy_id, name,
                 location, zone, masks, json.dumps(settings), created, region_id, test_only)
            )
        committed = True
        return run
    finally:
        try:
            staging.unlink(missing_ok=True)
            playback.unlink(missing_ok=True)
            if not committed:
                original.unlink(missing_ok=True)
                view.unlink(missing_ok=True)
        finally:
            admission.release()
