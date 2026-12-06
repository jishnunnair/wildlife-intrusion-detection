"""Register provisional laboratory threat rules."""
import json
from pathlib import Path
from .store import database, now


def register_policy(home, detector, actor, path):
    config = json.loads(Path(path).read_text(encoding="utf-8-sig"))

    external_alerts = config["external_alerts"]
    if type(external_alerts) is not bool:
        raise ValueError("Set external_alerts to true or false in the laboratory policy.")


    levels = {}
    for level in ("critical", "high", "medium"):
        for name in config[level]:
            if name not in detector.names or name in levels:
                raise ValueError("Invalid species classification")
            levels[name] = level

    excluded = set(config["excluded_from_alerts"])
    threshold = float(config["min_score"])

    if not 0.1 <= threshold <= 1:
        raise ValueError("Invalid confidence threshold")

    policy_id = "wildlife62-lab-v1"

    with database(home) as db:
        if db.execute("SELECT 1 FROM policy WHERE id=?", (policy_id,)).fetchone():
            return policy_id, external_alerts

        version = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM policy WHERE site_id=1"
        ).fetchone()[0]

        db.execute(
            "INSERT INTO policy VALUES(?,1,?,?,?,NULL,'draft')",
            (policy_id, version, actor, "Provisional laboratory testing only")
        )

        for name in detector.names:
            if name in excluded:
                continue

            taxon = "wildlife62-" + name.replace(" ", "-")
            level = levels.get(name, "low")

            db.execute(
                "INSERT INTO rule VALUES(?,?,'wildlife',?,?,0)",
                (policy_id, taxon, level, threshold)
            )

    return policy_id, external_alerts
