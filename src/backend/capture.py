"""Bound a potentially stuck camera driver to a capture-only process."""
import multiprocessing as mp
import os
from time import monotonic

import cv2
import numpy as np

from .store import now

FRAME_INTERVAL = 0.2
STALE_SECONDS = 5
WIDTH, HEIGHT = 1280, 720


def capture_frames(kind, source, pixels, metadata, stop):
    # Native capture errors can include a private RTSP URL.
    if kind == "rtsp":
        with open(os.devnull, "wb") as null:
            os.dup2(null.fileno(), 2)
    camera = cv2.VideoCapture()
    try:
        if kind == "rtsp":
            camera.open(source, cv2.CAP_FFMPEG, [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 4000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 4000,
            ])
        else:
            if os.name == "nt":
                camera.open(source, cv2.CAP_DSHOW)
            if not camera.isOpened():
                camera.open(source)
                if camera.isOpened():
                    camera.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
                    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)
        if not camera.isOpened():
            raise SystemExit(2)
        base, slot = monotonic(), -1
        while not stop.is_set():
            ok, frame = camera.read()
            captured = monotonic()
            observed = now()
            if not ok or frame is None or not frame.size:
                raise SystemExit(3)
            next_slot = int((captured - base) / FRAME_INTERVAL)
            if next_slot == slot:
                continue
            slot = next_slot
            height, width = frame.shape[:2]
            scale = min(1, WIDTH / width, HEIGHT / height)
            if scale < 1:
                frame = cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))))
            with metadata.get_lock():
                np.frombuffer(pixels, dtype=np.uint8, count=frame.size)[:] = frame.ravel()
                metadata[:] = (*frame.shape[:2], round(captured * 1_000_000), observed)
    except (OSError, cv2.error):
        raise SystemExit(4) from None
    finally:
        camera.release()


class CameraReader:
    def __init__(self, kind, source, *, target=capture_frames):
        context = mp.get_context("spawn")
        self.pixels = context.RawArray("B", WIDTH * HEIGHT * 3)
        self.metadata = context.Array("q", 4)
        self.stop = context.Event()
        self.process = context.Process(target=target, args=(kind, source, self.pixels, self.metadata, self.stop),
                                       daemon=True)
        self.last = 0

    def __enter__(self):
        self.process.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.process.join(0.3)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join()
        self.process.close()

    def read(self):
        lock = self.metadata.get_lock()
        if not lock.acquire(timeout=0.05):
            return None
        try:
            height, width, stamp, observed = self.metadata[:]
            if stamp == self.last:
                return None
            self.last = stamp
            pixels = np.frombuffer(self.pixels, dtype=np.uint8, count=height * width * 3)
            return stamp / 1_000_000, observed, pixels.copy().reshape((height, width, 3))
        finally:
            lock.release()

    @property
    def failure_reason(self):
        code = self.process.exitcode
        if code is None:
            return "fresh frame deadline exceeded"
        return {2: "device could not be opened", 3: "device returned no frame",
                4: "capture driver error"}.get(code, f"capture worker exited ({code})")

    @property
    def active(self):
        return self.process.is_alive()
