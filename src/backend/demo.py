"""Explicit laboratory fixtures. Only locally generated clip digests select a script."""
import subprocess

import cv2
import numpy as np

from .store import audit, digest, now

CASES = ("positive", "negative")
TAXON = "fixture-deer"
LABEL = "Deer (fixture)"
BOX = (0.40, 0.34, 0.64, 0.66)
ZONE = "[[0,0],[1,0],[1,1],[0,1]]"
# The fixture includes a marked calibration patch in this region. Keep it out of evidence.
MASKS = "[[[0,0],[0.14,0],[0.14,0.16],[0,0.16]]]"


def build_clips(home):
    directory = home / "fixtures"
    directory.mkdir(mode=0o700, exist_ok=True)
    clips = {}
    for case in CASES:
        path = directory / f"{case}.mp4"
        # Regenerate from trusted instructions; never bless arbitrary files from disk.
        frame = np.full((360, 640, 3), (44, 45, 34), dtype=np.uint8)
        for x in range(0, 640, 32):
            cv2.line(frame, (x, 0), (x, 359), (51, 61, 50), 1)
        for y in range(0, 360, 32):
            cv2.line(frame, (0, y), (639, y), (51, 61, 50), 1)
        cv2.rectangle(frame, (0, 0), (85, 54), (130, 160, 190), -1)
        if case == "positive":
            cv2.ellipse(frame, (333, 180), (70, 54), 0, 0, 360, (105, 168, 153), -1)
        cv2.putText(frame, f"SYNTHETIC / {case.upper()}", (25, 325),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.68, (213, 223, 211), 1, cv2.LINE_AA)
        temp = path.with_suffix(".new.mp4")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo",
                        "-pix_fmt", "bgr24", "-s", "640x360", "-framerate", "5", "-i", "pipe:0",
                        "-vf", "tpad=stop_mode=clone:stop_duration=3", "-frames:v", "15",
                        "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(temp)],
                       input=frame.tobytes(), check=True, timeout=20)
        temp.replace(path)
        clips[digest(path)] = case
    return clips


def seed(db, admin, model_hash, simulated):
    db.execute("INSERT OR IGNORE INTO taxon VALUES(?,?,'wildlife')", (TAXON, LABEL))
    db.execute("INSERT OR IGNORE INTO model VALUES(?,?,?,?,?,?)",
               (model_hash, "Scripted track v1", model_hash, "synthetic", "local fixtures", "demo.py"))
    db.execute("INSERT OR IGNORE INTO model_class VALUES(?,0,?,?)", (model_hash, LABEL, TAXON))
    if not db.execute("SELECT 1 FROM policy WHERE id='demo-v1'").fetchone():
        db.execute("INSERT INTO policy VALUES('demo-v1',1,1,?,'Synthetic upload demonstration',NULL,'draft')", (admin,))
        db.execute("INSERT INTO rule VALUES('demo-v1',?,'wildlife','high',0.8,0)", (TAXON,))
        db.execute("UPDATE policy SET state='active',effective_ms=? WHERE id='demo-v1'", (now(),))
        audit(db, admin, "demo_policy_activated", "policy", "demo-v1", "lab only")
    if simulated and not db.execute("SELECT 1 FROM recipient").fetchone():
        db.execute("INSERT INTO recipient VALUES('local-sink',?,1,1,1,1,1,NULL)", (admin,))
        audit(db, admin, "simulator_bound", "account", admin, "local only")


def observations(case, slot):
    if case == "positive" and 2 <= slot <= 12:
        return [("fixture-track-1", 0, 0.94, BOX)]
    return []
