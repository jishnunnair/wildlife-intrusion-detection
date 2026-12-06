import json

def capture(pts, animals, levels, threshold=0.50):
    return {
        "time_ms": int(pts),
        "animals": [
            {
                "species": a.species,
                "score": float(a.score),
                "box": [float(v) for v in a.box],
                "track": int(a.track) if a.track is not None else None,
                "level": levels.get(a.species, "unclassified")
            }
            for a in animals
            if a.score >= threshold
        ]
    }

def save_timeline(source, frames):
    target = source.with_suffix(".tracks.json")
    temporary = target.with_suffix(".part")

    try:
        temporary.write_text(
            json.dumps({"sample_hz": 5, "frames": frames}),
            encoding="utf-8"
        )
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)

    return target
