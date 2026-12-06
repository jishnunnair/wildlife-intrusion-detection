"""Bounded admission and decoding of local MP4 files."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import cv2

LIMIT = 250 * 1024 * 1024
MAX_SECONDS = 600
MAX_PIXELS = 1920 * 1080
MOV_INPUT = ["-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0"]
DECODE_LIMITS = ["-threads", "2", "-max_pixels", str(MAX_PIXELS)]


def privacy_masks(raw):
    """Validate normalized polygons before pinning them into a run."""
    from src.station.policy import polygon

    try:
        masks = json.loads(raw or "[]")
    except RecursionError:
        raise ValueError("Privacy polygons must contain coordinate pairs.") from None
    if not isinstance(masks, list) or len(masks) > 16:
        raise ValueError("Supply up to 16 privacy polygons.")
    return json.dumps([polygon(mask).tolist() for mask in masks])


class Problem(Exception):
    def __init__(self, code, message, status):
        super().__init__(message)
        self.code = code
        self.status = status


def check_tools():
    if any(not shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        raise RuntimeError("Install FFmpeg with ffprobe on PATH and restart the app.")


def validate(path: Path, name: str):
    if path.stat().st_size == 0:
        raise Problem("EMPTY", "The file is empty. Select an H.264 MP4 with video frames.", 422)
    with path.open("rb") as stream:
        header = stream.read(12)
    brands = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V "}
    if Path(name).suffix.lower() != ".mp4" or header[4:8] != b"ftyp" or header[8:12] not in brands:
        raise Problem("VIDEO_FORMAT", "Choose an MP4 file encoded with H.264.", 415)
    try:
        probe = subprocess.run(["ffprobe", "-v", "error", *MOV_INPUT, *DECODE_LIMITS,
                                "-show_entries", "stream=codec_type,codec_name,width,height,duration:"
                                "stream_disposition=attached_pic:format=duration", "-of", "json", str(path)],
                               capture_output=True, check=True, timeout=12)
        meta = json.loads(probe.stdout)
        videos = [s for s in meta["streams"] if s["codec_type"] == "video"]
        if not videos:
            raise Problem("VIDEO_DAMAGED", "No video frames were found. Export a complete H.264 MP4.", 422)
        if len(videos) != 1 or videos[0]["codec_name"] != "h264" or videos[0]["disposition"]["attached_pic"]:
            raise Problem("VIDEO_CODEC", "Select an MP4 with one H.264 video stream.", 415)
        stream = videos[0]
        short, long = sorted((int(stream["width"]), int(stream["height"])))
        if not short or short > 1080 or long > 1920:
            raise Problem("VIDEO_SIZE", "Resize the video to at most 1920 × 1080 (landscape or portrait).", 422)
        duration = float(stream["duration"])
        total = float(meta["format"]["duration"])
        if not all(math.isfinite(d) and 0 < d <= MAX_SECONDS for d in (total, duration)):
            raise Problem("VIDEO_DURATION", "Select a clip lasting at most 10 minutes.", 422)
        # Decode the entire video before admitting it. No external data references or audio decoding.
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output", "-err_detect", "explode",
                        *MOV_INPUT, *DECODE_LIMITS, "-i", str(path), "-map", "0:v:0", "-an",
                        "-fps_mode", "passthrough", "-f", "null", "-"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=True)
        return max(1, round(duration * 1000))
    except subprocess.TimeoutExpired as error:
        raise Problem("DECODE_TIMEOUT", "Validation timed out. Try a shorter or smaller H.264 MP4.", 422) from error
    except (subprocess.CalledProcessError, KeyError, ValueError, TypeError) as error:
        raise Problem("VIDEO_DAMAGED", "The video could not be decoded. Export a complete H.264 MP4.", 422) from error


def samples(path):
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    last_pts = last_slot = -1
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            pts = round(cap.get(cv2.CAP_PROP_POS_MSEC))
            if pts < 0 or pts <= last_pts:
                raise ValueError("Video presentation timestamps are missing or out of order.")
            last_pts = pts
            slot = pts // 200
            if slot != last_slot:
                yield slot, pts, frame
                last_slot = slot
        if last_slot < 0:
            raise ValueError("No video frames could be decoded.")
    finally:
        cap.release()
