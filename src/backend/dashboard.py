"""Read-only station overview, using the same store as the monitoring workflows."""
from datetime import datetime, timedelta

from flask import current_app, g, render_template

from .store import DAY, IST, database, ist_time, now


def dashboard():
    app = current_app
    at = now()
    today = datetime.fromtimestamp(at / 1000, IST).replace(hour=0, minute=0, second=0, microsecond=0)
    start = int((today - timedelta(days=6)).timestamp() * 1000)
    with database(app.config["HOME"]) as db:
        db.execute("BEGIN")
        totals = db.execute("""
            SELECT (SELECT count(*) FROM detection) AS detections,
                   (SELECT count(*) FROM incident) AS incidents,
                   (SELECT count(*) FROM upload) AS uploads,
                   (SELECT count(*) FROM camera WHERE enabled=1) AS cameras
        """).fetchone()
        activity = dict(db.execute("""
            SELECT (recorded_ms - ?) / ? AS day, count(*) FROM detection
            WHERE recorded_ms BETWEEN ? AND ? GROUP BY day
        """, (start, DAY, start, at)))
        levels = dict(db.execute("SELECT level,count(*) FROM incident GROUP BY level"))
        recent = db.execute("""
            SELECT i.id,i.created_ms,i.level,d.raw_label,r.source_name FROM incident i
            JOIN detection d ON d.id=i.detection_id JOIN run r ON r.id=d.run_id
            ORDER BY i.created_ms DESC,i.id DESC LIMIT 6
        """).fetchall()
        regional = outcomes = None
        if g.user["role"] == "admin":
            regional = db.execute("""
                SELECT (SELECT count(*) FROM district WHERE active=1) AS districts,
                       (SELECT count(*) FROM region r JOIN district d ON d.id=r.district_id
                        WHERE r.active AND d.active) AS regions,
                       (SELECT count(*) FROM camera_region) AS cameras,
                       (SELECT count(*) FROM subscriber) AS subscribers
            """).fetchone()
            outcomes = db.execute("""
                SELECT q.status,count(*) AS total FROM regional_delivery q
                JOIN regional_message m ON m.id=q.message_id WHERE m.confirmed_ms IS NOT NULL
                GROUP BY q.status ORDER BY q.status
            """).fetchall()
    days = [(ist_time(start + n * DAY, "%d %b"), activity.get(n, 0)) for n in range(7)]
    monitor = app.extensions.get("live_monitor")
    bot = app.extensions.get("regional_bot")
    return render_template("dashboard.html", totals=totals, days=days, recent=recent, levels=levels,
                           regional=regional, outcomes=outcomes, camera_state=monitor.status()[1] if monitor else None,
                           polling=bot.status if bot else None, updated=ist_time(at))
