import json
import shutil
import threading
import unicodedata
from pathlib import PureWindowsPath

import cv2
import numpy as np
import subprocess

from . import demo, media
from .analysis import polygon
from .media import Problem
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


def accept(app, actor, key, file):
    if not key or len(key) > 128 or not key.isascii() or not key.isprintable():
        raise Problem("REQUEST_KEY", "Supply a request key of up to 128 printable characters.", 400)
    if not file or not file.filename:
        raise Problem("NO_FILE", "Choose an H.264 MP4 to analyze.", 400)
    # Only the display label comes from the client. Storage always uses an opaque ID.
    supplied = PureWindowsPath(file.filename).name
    name = "".join(c for c in supplied if not unicodedata.category(c).startswith("C")).strip()
    if len(name) > 150:
        name = name[:140] + name[-10:]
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
            previous = db.execute("SELECT r.id,u.sha256 FROM upload u JOIN run r ON r.upload_id=u.id "
                                  "WHERE u.owner_id=? AND u.request_key=?", (actor, key)).fetchone()
            if previous:
                if previous["sha256"] != sha:
                    raise Problem("KEY_CONFLICT", "This request key belongs to different bytes. Start a new upload.", 409)
                return previous["id"]
        duration = media.validate(staging, name)
        if not app.config["DEMO"] and not app.config.get("REAL_MODEL"):
            raise Problem("MODEL_UNAVAILABLE", "Inference is unavailable until validated weights and a class map are installed.", 503)
        if app.config["DEMO"] and sha not in app.config["CLIPS"]:
            raise Problem("FIXTURE_ONLY", "Demo mode accepts the two sample clips below. Download one and try again.", 422)
        with database(home) as db:
            count = db.execute("SELECT count(*) FROM run WHERE requested_by=? AND state IN ('queued','running')",
                               (actor,)).fetchone()[0]
            if count >= 3:
                raise Problem("JOB_LIMIT", "Wait for one of your three active jobs to finish.", 429)
        is_demo = app.config["DEMO"]
        policy_id = "demo-v1" if is_demo else app.config["LAB_POLICY"]
        zone = demo.ZONE
        masks = demo.MASKS if is_demo else "[]"
        location = "Demo enclosure" if is_demo else "Laboratory upload"

        settings = {"sample_hz": 5, "window": 10, "votes": 6}

        if is_demo:
            settings["fixture"] = app.config["CLIPS"][sha]

        make_playback(staging, playback, json.loads(masks))
        with database(home) as db:
            created = now()
            staging.replace(original)
            playback.replace(view)
            db.execute("INSERT INTO upload VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                       (upload, actor, key, name, original.name, sha, size, duration, created))
            db.execute(
                "INSERT INTO run(id,site_id,upload_id,requested_by,model_id,policy_id,mode,source_name,"
                "source_location,zone_json,masks_json,settings_json,state,created_ms) "
                "VALUES(?,1,?,?,?,?,'lab',?,?,?, ?,?,'queued',?)",
                (run, upload, actor, app.config["MODEL"], policy_id, name,
                 location, zone, masks, json.dumps(settings), created)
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
