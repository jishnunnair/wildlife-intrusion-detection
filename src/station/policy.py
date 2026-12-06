"""Immutable site rules and per-run, distinct-sample encounter confirmation."""
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np


FULL = [[0, 0], [1, 0], [1, 1], [0, 1]]


def polygon(points):
    coords = np.asarray(points, dtype=np.float32)
    if (coords.ndim != 2 or coords.shape[1] != 2 or not 3 <= len(coords) <= 64
            or not np.isfinite(coords).all() or coords.min() < 0 or coords.max() > 1
            or cv2.contourArea(coords) <= 1e-7):
        raise ValueError("Zones and privacy masks require normalized polygons with nonzero area.")
    return coords


@dataclass
class Policy:
    site: str = "Local station"
    version: str = "monitor-only"
    rules: dict = field(default_factory=dict)
    zone: np.ndarray = field(default_factory=lambda: polygon(FULL))
    masks: tuple = ()
    sha: str = ""
    approver: str = ""

    @classmethod
    def load(cls, path, names):
        if path is None:
            return cls()
        path = Path(path)
        if path.stat().st_size > 128_000:
            raise ValueError("Site policy is too large.")
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        for key in ("site", "version", "approved_by", "basis"):
            if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key]) > 200:
                raise ValueError(f"The policy needs a valid {key}.")
        rules = {}
        for name, rule in data["rules"].items():
            if name not in names or rule.get("category") != "wildlife":
                raise ValueError(f"Unmapped or ineligible wildlife rule: {name}.")
            level, threshold = rule["level"], rule["min_score"]
            if (level not in ("low", "medium", "high", "critical") or type(threshold) not in (int, float)
                    or not math.isfinite(threshold) or not 0.1 <= threshold <= 1):
                raise ValueError(f"Invalid level or score threshold for {name}.")
            rules[name] = (level, threshold)
        masks = tuple(polygon(p) for p in data.get("masks", []))
        return cls(data["site"], data["version"], rules, polygon(data["zone"]), masks,
                   hashlib.sha256(raw).hexdigest(), data["approved_by"])


class Encounters:
    def __init__(self, policy):
        self.policy = policy
        self.windows = {}
        self.confirmed = set()
        self.previous = -1

    def advance(self, slot, animals):
        if slot < self.previous:
            raise ValueError("Source sampling time moved backwards.")
        if slot == self.previous:
            return []
        self.previous = slot
        self.windows = {key: [s for s in slots if s > slot-10] for key, slots in self.windows.items()
                        if slots[-1] > slot-10}
        eligible = {}
        for animal in animals:
            rule = self.policy.rules.get(animal.species)
            if animal.track is None or animal.track in self.confirmed or not rule:
                continue
            level, threshold = rule
            x1, _, x2, y2 = map(float, animal.box)
            if (level in ("high", "critical") and animal.score >= threshold
                    and cv2.pointPolygonTest(self.policy.zone, ((x1+x2)/2, y2), False) >= 0):
                key = (animal.track, animal.species)
                if key not in eligible or animal.score > eligible[key].score:
                    eligible[key] = animal
        events = []
        for key, animal in eligible.items():
            window = self.windows.setdefault(key, [])
            window.append(slot)
            if len(window) >= 6 and animal.track not in self.confirmed:
                self.confirmed.add(animal.track)
                events.append(animal)
        return events
