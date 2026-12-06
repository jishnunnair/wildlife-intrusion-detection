"""Render incident images and select footage eligible for external delivery."""
from datetime import datetime, timezone

import cv2
import numpy as np

from .store import clock_time


def polygon(vertices, width, height):
    return np.rint(np.array(vertices) * (width - 1, height - 1)).astype(np.int32)


def masked_frame(frame, masks):
    image = frame.copy()
    height, width = image.shape[:2]
    for vertices in masks:
        cv2.fillPoly(image, [polygon(vertices, width, height)], (0, 0, 0))
    return image


def annotate_evidence(image, box, name, score, level, pts, observed):
    h, w = image.shape[:2]
    p1, p2 = polygon([box[:2], box[2:]], w, h)
    cv2.rectangle(image, p1, p2, (145, 221, 203), 2)
    instant = (clock_time(pts) if observed is None else
               datetime.fromtimestamp(observed / 1000, timezone.utc).strftime("%H:%M:%S UTC"))
    label = f"{name}  {score:.0%}  {level.upper()}  {instant}"
    cv2.putText(image, label, (16, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (230, 245, 235), 1, cv2.LINE_AA)


def telegram_image(home, row, *, private_review=False, demo=False):
    if row["evidence_state"] != "ready" or not row["object_key"]:
        return None
    path = home / "evidence" / row["object_key"]
    if not path.is_file():
        return None
    if demo or row["masked"] or (private_review and row["private_photo_reviewed"]):
        try:
            return path.read_bytes()
        except OSError:
            return None
    if row["photo_evidence"]:
        # Render exclusively from incident metadata. No source pixels enter this image.
        image = np.zeros((360, 640, 3), dtype=np.uint8)
        box = [row[key] for key in ("x1", "y1", "x2", "y2")]
        annotate_evidence(image, box, row["raw_label"], row["score"], row["level"],
                          row["confirmed_offset_ms"], row["observed_ms"])
        cv2.putText(image, "Detection diagram - footage withheld", (12, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (230, 245, 235), 1, cv2.LINE_AA)
        ok, jpeg = cv2.imencode(".jpg", image)
        if ok:
            return jpeg.tobytes()
    return None
