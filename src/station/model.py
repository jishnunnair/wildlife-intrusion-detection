"""Inference for a local, hash-pinned YOLOv8 detection ONNX export."""
import ast
import hashlib
import json
import re
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class Animal:
    species: str
    score: float
    box: tuple  # normalized xyxy in the source frame
    track: int | None = None


def varint(stream):
    value = 0
    for shift in range(0, 70, 7):
        byte = stream.read(1)
        if not byte:
            break
        value |= (byte[0] & 127) << shift
        if byte[0] < 128:
            return value
    raise ValueError("Invalid ONNX field length.")


def strings(stream, end, wanted, limit):
    """Read only selected length-delimited protobuf fields. Skip the model graph."""
    while stream.tell() < end:
        tag = varint(stream)
        field, wire = tag >> 3, tag & 7
        if wire == 0:
            varint(stream)
            continue
        if wire == 2:
            length = varint(stream)
        elif wire in (1, 5):
            length = 8 if wire == 1 else 4
        else:
            raise ValueError("Unsupported ONNX field encoding.")
        if stream.tell() + length > end:
            raise ValueError("Incomplete ONNX file.")
        if wire == 2 and field in wanted:
            if length > limit:
                raise ValueError("Oversized ONNX metadata.")
            yield field, stream.read(length)
        else:
            stream.seek(length, 1)


def embedded_names(stream, size):
    props = {}
    for _, data in strings(stream, size, {14}, 256_000):
        entry = dict(strings(BytesIO(data), len(data), {1, 2}, 256_000))
        if 1 in entry and 2 in entry:
            props[entry[1].decode()] = entry[2].decode()
    if props.get("task") != "detect" or "names" not in props:
        raise ValueError("Select an Ultralytics detection ONNX export with its class metadata.")
    mapping = ast.literal_eval(props["names"])
    if not isinstance(mapping, dict) or set(mapping) != set(range(len(mapping))):
        raise ValueError("The ONNX class IDs must be consecutive from zero.")
    return [mapping[i] for i in range(len(mapping))]


class Detector:
    def __init__(self, manifest):
        source = Path(manifest).resolve(strict=True)
        if source.stat().st_size > 256_000:
            raise ValueError("Model manifest is too large.")
        info = json.loads(source.read_text(encoding="utf-8-sig"))
        name, expected, self.names, self.size = (info[k] for k in ("weights", "sha256", "names", "imgsz"))
        if (not isinstance(name, str) or Path(name).name != name or Path(name).suffix.lower() != ".onnx"
                or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("Select a manifest with a sibling ONNX file and SHA-256.")
        if (not isinstance(self.names, list) or not 0 < len(self.names) <= 1000
                or not all(isinstance(s, str) and 0 < len(s.strip()) <= 80 for s in self.names)
                or len(set(self.names)) != len(self.names)):
            raise ValueError("Supply an ordered list of distinct species names.")
        if type(self.size) is not int or self.size % 32 or not 128 <= self.size <= 1280:
            raise ValueError("Input size must be a multiple of 32 between 128 and 1280.")
        validated = info.get("validated_species", [])
        if (not isinstance(validated, list) or not set(validated) <= set(self.names)
                or (validated and not str(info.get("evaluation_ref", "")).strip())):
            raise ValueError("Validated species require matching classes and an evaluation reference.")
        self.validated = frozenset(validated)
        path = (source.parent / name).resolve(strict=True)
        if path.parent != source.parent or not 0 < path.stat().st_size <= 512 * 1024**2:
            raise ValueError("Select a local ONNX file within the model directory (up to 512 MiB).")
        # Parse the same immutable byte buffer that was hashed and checked.
        data = path.read_bytes()
        self.sha = hashlib.sha256(data).hexdigest()
        if self.sha != expected:
            raise ValueError("Model checksum differs from the approved manifest.")
        if embedded_names(BytesIO(data), len(data)) != self.names:
            raise ValueError("Class names or their order differ between ONNX and manifest.")
        self.net = cv2.dnn.readNetFromONNX(np.frombuffer(data, np.uint8))
        self.predict(np.full((self.size, self.size, 3), 114, dtype=np.uint8))

    def predict(self, frame):
        h, w = frame.shape[:2]
        scale = min(self.size / h, self.size / w)
        rw, rh = max(1, round(w * scale)), max(1, round(h * scale))
        left, top = (self.size - rw) // 2, (self.size - rh) // 2
        padded = np.full((self.size, self.size, 3), 114, dtype=np.uint8)
        padded[top:top+rh, left:left+rw] = cv2.resize(frame, (rw, rh))
        self.net.setInput(cv2.dnn.blobFromImage(padded, 1/255, swapRB=True))
        result = self.net.forward()
        if result.ndim != 3 or result.shape[:2] != (1, len(self.names) + 4):
            raise ValueError("Expected a batch-one YOLOv8 detection export without embedded NMS.")
        rows = result[0].T
        scores = rows[:, 4:]
        if not np.isfinite(rows).all() or scores.min() < 0 or scores.max() > 1:
            raise ValueError("Invalid coordinates or confidence in model output.")
        classes = scores.argmax(axis=1)
        confidence = scores[np.arange(len(rows)), classes]
        keep = np.nonzero(confidence >= 0.10)[0]
        if not len(keep):
            return []
        xywh = rows[keep, :4].copy()
        xywh[:, :2] -= xywh[:, 2:] / 2
        selected = cv2.dnn.NMSBoxesBatched(xywh.tolist(), confidence[keep].tolist(),
                                           classes[keep].tolist(), 0.099, 0.45, top_k=3000)
        animals = []
        for i in np.asarray(selected, dtype=int).ravel()[:300]:
            x, y, bw, bh = xywh[i]
            box = tuple(np.clip([(x-left)/rw, (y-top)/rh, (x+bw-left)/rw, (y+bh-top)/rh], 0, 1))
            if box[0] < box[2] and box[1] < box[3]:
                row = keep[i]
                animals.append(Animal(self.names[classes[row]], float(confidence[row]), box))
        return animals


class Tracker:
    """One ByteTrack instance per source run, never used for still images."""
    def __init__(self):
        from supervision import ByteTrack, Detections
        self.tracker = ByteTrack(frame_rate=5, lost_track_buffer=30)
        self.detections = Detections

    def update(self, animals, width, height):
        boxes = np.asarray([a.box for a in animals], dtype=np.float32).reshape(-1, 4)
        current = self.detections(
            xyxy=boxes * np.array([width, height, width, height], dtype=np.float32),
            confidence=np.array([a.score for a in animals], dtype=np.float32),
            class_id=np.zeros(len(animals), dtype=int),
            data={"row": np.arange(len(animals))})
        tracked = self.tracker.update_with_detections(current)
        result = list(animals)
        for i, track in zip(tracked.data.get("row", []), tracked.tracker_id):
            result[i] = replace(animals[i], track=int(track))
        return result
