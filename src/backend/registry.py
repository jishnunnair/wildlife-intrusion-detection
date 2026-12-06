"""Register the trained wildlife model for local laboratory inference."""
from pathlib import Path

from src.station.model import Detector
from .store import ROOT, database, digest


def register_model(home, manifest):
    manifest = Path(manifest).resolve()
    detector = Detector(manifest)

    dataset = ROOT / "outputs/training/wildlife62-full/manifest.json"

    domestic = {
        "dog", "cow", "bull", "goat",
        "sheep", "horse", "camel"
    }

    with database(home) as db:
        db.execute(
            "INSERT OR IGNORE INTO model VALUES(?,?,?,?,?,?)",
            (
                detector.sha,
                f"Wildlife YOLOv8 · {len(detector.names)} classes",
                detector.sha,
                digest(dataset),
                "outputs/runs/wildlife62-final-test" if manifest.parent.name == "wildlife62-export" else "",
                str(manifest)
            )
        )

        for index, name in enumerate(detector.names):
            category = (
                "human" if name == "human"
                else "domestic" if name in domestic
                else "wildlife"
            )

            taxon = "wildlife62-" + name.replace(" ", "-")

            db.execute(
                "INSERT OR IGNORE INTO taxon VALUES(?,?,?)",
                (taxon, name, category)
            )

            db.execute(
                "INSERT OR IGNORE INTO model_class VALUES(?,?,?,?)",
                (detector.sha, index, name, taxon)
            )

    return detector
