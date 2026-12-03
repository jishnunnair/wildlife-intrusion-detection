"""Local media decoding and evidence of shared captures for the intake report."""
import hashlib
import json
import math
import struct
import subprocess
import warnings
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, features

from src.backend.media import MOV_INPUT
from src.backend.store import digest


IMAGE_EXTENSIONS = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
_IMAGE_FORMATS = ("BMP", "GIF", "JPEG", "PNG", "TIFF", "WEBP")
_VIDEO_DEMUXERS = {
    ".mp4": "mov", ".m4v": "mov", ".mov": "mov", ".avi": "avi",
    ".mkv": "matroska", ".webm": "matroska", ".mpg": "mpeg", ".mpeg": "mpeg",
    ".ts": "mpegts", ".m2ts": "mpegts", ".wmv": "asf",
}
VIDEO_EXTENSIONS = set(_VIDEO_DEMUXERS)
_MAX_VIDEO_PIXELS = 64 * 1024 * 1024


def _pixel_evidence(image, record):
    # Expand palettes and transparency for comparisons across common lossless encodings.
    # Keep higher precision and less common color models in their native representation.
    common = image.mode in {"1", "L", "LA", "P", "PA", "RGB", "RGBA"}
    mode = "RGBA" if common else image.mode
    pixel_hash = hashlib.sha256(f"{image.size} {mode} ".encode("ascii"))
    for top in range(0, image.height, 128):
        strip = image.crop((0, top, image.width, min(top + 128, image.height)))
        if common:
            strip = strip.convert(mode)
        pixel_hash.update(strip.tobytes())
    record["pixel_sha256"] = pixel_hash.hexdigest()
    if common:
        small = np.asarray(image.resize((9, 8), Image.Resampling.BOX).convert("L"))
        differences = small[:, 1:] > small[:, :-1]
        if np.ptp(small) >= 24 and 4 <= differences.sum() <= 60:
            record["dhash"] = np.packbits(differences).tobytes().hex()


def _image(path, record):
    codec = {".jpg": "jpg", ".jpeg": "jpg", ".png": "zlib", ".webp": "webp"}.get(path.suffix.lower())
    if codec and not features.check(codec):
        record.update(status="unchecked", reason=f"Pillow lacks the {codec} decoder.")
        return
    try:
        with warnings.catch_warnings(), path.open("rb") as source:
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source, formats=_IMAGE_FORMATS) as header:
                record["format"] = header.format
                if getattr(header, "n_frames", 1) > 1:
                    record.update(status="unchecked", reason="Multi-frame image requires separate frame annotations.")
                    return
                header.verify()
                # Pillow checks PNG data CRCs up to the start of the IEND CRC.
                if header.format == "PNG" and source.read(4) != b"\xaeB\x60\x82":
                    raise ValueError("PNG has no complete end chunk.")
            source.seek(0)
            with Image.open(source, formats=_IMAGE_FORMATS) as image:
                width, height = image.size
                if image.format == "TIFF":
                    # Pillow displays oriented TIFFs. The metadata below describes stored geometry.
                    width, height = map(int, (image.tag_v2[256], image.tag_v2[257]))
                orientation = image.getexif().get(274)
                if orientation is not None:
                    record["exif_orientation"] = orientation if type(orientation) is int else "invalid"
                image.load()
                _pixel_evidence(image, record)
                record.update(status="decoded", width=width, height=height)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, NotImplementedError, OverflowError) as error:
        record.update(status="unchecked", reason=str(error))
    except OSError as error:
        detail = str(error)
        unavailable = any(word in detail.lower() for word in ("not available", "unsupported", "not implemented"))
        record.update(status="unchecked" if error.errno or unavailable else "corrupt", reason=detail)
    except (SyntaxError, struct.error, EOFError, IndexError, KeyError, TypeError) as error:
        record.update(status="corrupt", reason=f"Invalid image structure: {error}")


def _run(command, timeout):
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=True).stdout


def _video(path, record):
    demuxer = _VIDEO_DEMUXERS[path.suffix.lower()]
    input_args = MOV_INPUT if demuxer == "mov" else ["-protocol_whitelist", "file", "-f", demuxer]
    decode_limits = ["-threads", "2", "-max_pixels", str(_MAX_VIDEO_PIXELS)]
    metadata = _run(["ffprobe", "-v", "error", *input_args, *decode_limits, "-select_streams", "V:0",
                     "-show_entries", "stream=index,codec_name,width,height,nb_frames,duration:"
                     "stream_side_data=rotation:format=duration",
                     "-of", "json", str(path)], 90)
    try:
        probe = json.loads(metadata)
        streams = probe["streams"]
    except (ValueError, KeyError, TypeError):
        record.update(status="unchecked", reason="ffprobe did not return stream metadata.")
        return
    if not streams:
        raise ValueError("No motion-video stream in file.")
    stream = streams[0]
    try:
        index, width, height = (int(stream[key]) for key in ("index", "width", "height"))
        if min(width, height) < 1 or index < 0:
            raise ValueError("Invalid dimensions or stream index.")
    except (KeyError, TypeError, ValueError):
        record.update(status="unchecked", reason="ffprobe could not establish video dimensions and stream index.")
        return
    if width * height > _MAX_VIDEO_PIXELS:
        record.update(status="unchecked", reason=f"Video exceeds the {_MAX_VIDEO_PIXELS:,} pixels/frame decode limit.")
        return
    # Abort on a bad frame anywhere in the stream, including after a valid opening frame.
    progress = _run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-err_detect", "explode",
                     "-abort_on", "empty_output", *input_args, *decode_limits, "-i", str(path),
                     "-map", f"0:{index}", "-an", "-fps_mode", "passthrough",
                     "-stats_period", "60", "-progress", "pipe:1", "-f", "null", "-"], 900)
    frames = [int(line[6:]) for line in progress.splitlines() if line.startswith("frame=")]
    if not frames or frames[-1] < 1:
        raise ValueError("No video frames decoded.")
    declared = str(stream.get("nb_frames", ""))
    if declared.isdecimal() and frames[-1] < int(declared):
        raise ValueError(f"Decoded {frames[-1]} of {declared} declared frames.")
    record.update(status="decoded", width=width, height=height,
                  frames=frames[-1], codec=stream.get("codec_name"))
    duration = stream.get("duration", probe.get("format", {}).get("duration"))
    try:
        seconds = float(duration)
    except (TypeError, ValueError):
        seconds = 0
    if math.isfinite(seconds) and seconds > 0:
        record["duration_seconds"] = seconds
    for item in stream.get("side_data_list", []):
        if "rotation" in item:
            record["rotation_degrees"] = item["rotation"]


def inspect_media(root: Path, paths: list[str]) -> dict:
    """Inspect the recognized local media paths. Caller supplies the inventory and split metadata."""
    media = {}
    for name in paths:
        path = root / name
        extension = path.suffix.lower()
        if extension not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
            continue
        image = extension in IMAGE_EXTENSIONS
        record = {"kind": "image" if image else "video"}
        media[name] = record
        try:
            record["sha256"] = digest(path)
            if image:
                _image(path, record)
            else:
                _video(path, record)
        except MemoryError:
            record.update(status="unchecked", reason="Insufficient memory for media inspection.")
        except (OSError, subprocess.TimeoutExpired) as error:
            record.update(status="unchecked", reason=str(error))
        except subprocess.CalledProcessError as error:
            detail = error.stderr.strip()[-600:]
            reason = detail.lower()
            unavailable = any(text in reason for text in (
                "no decoder", "unknown decoder", "decoder not found", "not available", "not implemented",
                "unsupported codec", "cannot allocate memory", "exceeds specified max pixel count",
            ))
            unavailable |= "decoder" in reason and ("not found" in reason or "unavailable" in reason)
            record.update(status="unchecked" if unavailable else "corrupt", reason=detail or "Video decode failed.")
        except ValueError as error:
            record.update(status="corrupt", reason=str(error))
    return media


def _splits(paths, media):
    return sorted({media[path].get("split", "unknown") for path in paths} - {"unknown", ""})


def _families(media, evidence):
    """Connect all overlapping exact evidence, including chains through unassigned files."""
    parents = {path: path for path in media}

    def representative(path):
        while parents[path] != path:
            parents[path] = parents[parents[path]]
            path = parents[path]
        return path

    for item in evidence:
        head, *others = item["paths"]
        parent = representative(head)
        for path in others:
            parents[representative(path)] = parent
    groups = {}
    for item in evidence:
        group = groups.setdefault(representative(item["paths"][0]), {"paths": set(), "evidence": []})
        group["paths"].update(item["paths"])
        group["evidence"].append(item)
    for group in groups.values():
        group["paths"] = sorted(group["paths"])
        group["splits"] = _splits(group["paths"], media)
    return sorted(groups.values(), key=lambda group: group["paths"][0])


def find_overlap(media: dict) -> dict:
    """Report confirmed duplicates, linked captures spanning known splits, and visual candidates."""
    matches = {}
    for field in ("sha256", "pixel_sha256", "capture_group", "sequence_group"):
        by_value = defaultdict(list)
        for path, record in media.items():
            value = record.get(field)
            if value and value != "unknown":
                by_value[value].append(path)
        matches[field] = [{"by": field, "value": value, "paths": sorted(paths)}
                          for value, paths in sorted(by_value.items()) if len(paths) > 1]
    exact = matches["sha256"] + matches["pixel_sha256"]
    families = _families(media, exact + matches["capture_group"] + matches["sequence_group"])
    candidates = defaultdict(list)
    for path, record in media.items():
        if record.get("dhash"):
            aspect = round(record["width"] / record["height"], 2)
            candidates[(record["dhash"], aspect)].append(path)
    near_matches = [{"paths": sorted(paths), "splits": _splits(paths, media), "dhash": dhash, "aspect": aspect}
                    for (dhash, aspect), paths in sorted(candidates.items())
                    if len({media[path]["pixel_sha256"] for path in paths}) > 1]
    return {
        "duplicates": _families(media, exact),
        "split_overlaps": [group for group in families if len(group["splits"]) > 1],
        "near_matches": near_matches,
        "unknown_split": sorted(path for path, row in media.items() if row.get("split", "unknown") == "unknown"),
        "unknown_capture_group": sorted(path for path, row in media.items()
                                        if row.get("capture_group", "unknown") == "unknown"
                                        and row.get("sequence_group", "unknown") == "unknown"),
    }
