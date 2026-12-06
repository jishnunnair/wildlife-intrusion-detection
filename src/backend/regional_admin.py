"""Administrator-only management of the regional Telegram extension."""
import sqlite3

from flask import abort, g, redirect, render_template, request, url_for

from .media import Problem
from .regional import (ACTIVE_REGIONS, BROADCAST_AGE, ELIGIBLE, PREVIEW_AGE, add_audience,
                       cancel_ineligible)
from .store import audit, database, now, uid

PAGES = {
    "overview": "Overview",
    "districts": "District Management",
    "regions": "Region Management",
    "cameras": "Camera Management",
    "users": "User Management",
    "live": "Live Monitoring",
    "detections": "Detection History",
    "alerts": "Alert History",
    "broadcasts": "Broadcast Centre",
    "settings": "Settings",
}
PAGE_SIZE = 30

REGIONS = """
    SELECT r.*,d.name AS district_name,d.active AS district_active,
           (SELECT count(*) FROM subscription x JOIN subscriber s ON s.id=x.subscriber_id
            WHERE x.region_id=r.id AND s.consent_ms IS NOT NULL AND s.enabled=1 AND s.blocked=0) AS subscribers,
           (SELECT count(*) FROM camera_region x WHERE x.region_id=r.id) AS cameras
    FROM region r JOIN district d ON d.id=r.district_id ORDER BY d.name,r.name,r.id
"""
CAMERAS = """
    SELECT c.id,c.name,c.enabled,c.kind,c.last_frame_ms,r.id AS region_id,r.name AS region_name,
           d.name AS district_name,json_array_length(c.masks_json)>0 AS masked
    FROM camera c LEFT JOIN camera_region cr ON c.id=cr.camera_id
    LEFT JOIN region r ON r.id=cr.region_id LEFT JOIN district d ON d.id=r.district_id ORDER BY c.name,c.id
"""


def reject(status, message):
    raise Problem("REGIONAL_FORM", message, status)


def form_id(key):
    raw = request.form.get(key, "")
    if not (raw.isascii() and raw.isdecimal() and len(raw) <= 8 and int(raw) > 0):
        reject(422, "Select a valid district or region.")
    return int(raw)


def label():
    value = request.form.get("name", "").strip()
    if not 1 <= len(value) <= 80 or not value.isprintable():
        reject(422, "Enter a name of up to 80 characters.")
    return value


def checked(key):
    return int(request.form.get(key) == "1")


def require_row(db, sql, params):
    row = db.execute(sql, params).fetchone()
    if row is None:
        abort(404)
    return row


def save_scope(db, section, target):
    values = (label(), checked("active"))
    if section == "districts":
        if target:
            require_row(db, "SELECT id FROM district WHERE id=?", (target,))
            db.execute("UPDATE district SET name=?,active=? WHERE id=?", (*values, target))
        else:
            target = db.execute("INSERT INTO district(name,active) VALUES(?,?)", values).lastrowid
    elif target:
        # Keep the parent stable so an existing subscription keeps its geographical meaning.
        require_row(db, "SELECT id FROM region WHERE id=?", (target,))
        db.execute("UPDATE region SET name=?,active=?,notifications=? WHERE id=?",
                   (*values, checked("notifications"), target))
    else:
        target = db.execute("INSERT INTO region(name,active,notifications,district_id) VALUES(?,?,?,?)",
                            (*values, checked("notifications"), form_id("district"))).lastrowid
    return str(target)


def change_user(db, target, action):
    require_row(db, "SELECT id FROM subscriber WHERE id=?", (target,))
    if action == "status":
        db.execute("UPDATE subscriber SET enabled=? WHERE id=?", (checked("enabled"), target))
    elif action == "test_recipient":
        db.execute("UPDATE subscriber SET test_recipient=? WHERE id=?", (checked("test_recipient"), target))
    elif action == "remove":
        db.execute("DELETE FROM subscription WHERE subscriber_id=? AND region_id=?", (target, form_id("region")))
    else:
        abort(422)


def save_settings(app, db):
    alerts, broadcasts = checked("alerts"), checked("broadcasts")
    if alerts and not app.config.get("REGIONAL_INCIDENT_ALERTS"):
        reject(409, "Start the station with regional Telegram and a lab policy allowing external alerts.")
    if broadcasts and not app.config.get("REGIONAL_BROADCASTS"):
        reject(409, "The host has not enabled lab broadcasts.")
    db.execute("UPDATE regional_settings SET alerts=?,broadcasts=? WHERE id=1", (alerts, broadcasts))
    db.execute("""
        UPDATE regional_delivery
        SET status=CASE WHEN status='leased' THEN status ELSE 'suppressed' END,
            retries_cancelled=1,detail='Notifications disabled by administrator'
        WHERE status IN ('pending','retry','leased') AND message_id IN (
            SELECT id FROM regional_message WHERE confirmed_ms IS NOT NULL
            AND ((incident_id IS NOT NULL AND NOT ?) OR (incident_id IS NULL AND NOT ?))
        )
    """, (alerts, broadcasts))


def broadcasts_enabled(app, db):
    return app.config.get("REGIONAL_BROADCASTS") and db.execute(
        "SELECT broadcasts FROM regional_settings WHERE id=1"
    ).fetchone()[0]


def make_preview(db):
    body = request.form.get("message", "").strip()
    if not body or len(body) > 3000:
        reject(422, "Enter a message between 1 and 3000 characters.")
    targets = set(request.form.getlist("region"))
    audience = request.form.get("audience")
    if audience == "all":
        if targets:
            reject(422, "Choose either all consenting registered users or specific regions.")
    elif audience == "regions":
        active = {str(row["id"]) for row in db.execute(ACTIVE_REGIONS + " AND r.notifications=1")}
        if not targets or not targets <= active:
            reject(422, "Select at least one region with notifications enabled.")
    else:
        reject(422, "Choose the broadcast audience.")
    at = now()
    target = uid()
    db.execute("INSERT INTO regional_message(id,author_id,caption,created_ms,expires_ms) VALUES(?,?,?,?,?)",
               (target, g.user["id"], "DEMO · Wildlife alert network\n" + body, at, at + PREVIEW_AGE))
    db.executemany("INSERT INTO regional_target VALUES(?,?)", [(target, region) for region in sorted(targets)])
    add_audience(db, target, at)
    return target


def confirm_broadcast(app, db, target):
    if not broadcasts_enabled(app, db):
        reject(409, "Lab broadcasts are disabled.")
    at = now()
    require_row(db, "SELECT id FROM regional_message WHERE id=? AND author_id=? AND expires_ms>?",
                (target, g.user["id"], at))
    cancel_ineligible(db)
    if not db.execute("SELECT 1 FROM regional_delivery WHERE message_id=? AND status='pending' LIMIT 1",
                      (target,)).fetchone():
        already_confirmed = db.execute("SELECT confirmed_ms FROM regional_message WHERE id=?", (target,)).fetchone()[0]
        if not already_confirmed:
            reject(409, "No eligible registered users remain in this preview.")
    db.execute("UPDATE regional_message SET confirmed_ms=?,expires_ms=? WHERE id=? AND confirmed_ms IS NULL",
               (at, at + BROADCAST_AGE, target))


def install_admin(app):
    home = app.config["HOME"]

    @app.route("/admin", defaults={"section": "overview"})
    @app.route("/admin/<section>")
    def regional_admin(section):
        if g.user["role"] != "admin":
            abort(403)
        if section not in PAGES:
            abort(404)
        page = min(100_000, max(1, request.args.get("page", 1, type=int)))
        offset = (page - 1) * PAGE_SIZE
        context = {}
        with database(home) as db:
            if section == "overview":
                context["totals"] = db.execute("""
                    SELECT (SELECT count(*) FROM district WHERE active=1) AS districts,
                           (SELECT count(*) FROM region r JOIN district d ON d.id=r.district_id
                            WHERE r.active=1 AND d.active=1) AS regions,
                           (SELECT count(*) FROM camera_region) AS cameras,
                           (SELECT count(*) FROM subscriber) AS subscribers
                """).fetchone()
                context["outcomes"] = db.execute("""
                    SELECT q.status,count(*) AS total FROM regional_delivery q JOIN regional_message m ON m.id=q.message_id
                    WHERE m.confirmed_ms IS NOT NULL GROUP BY q.status ORDER BY q.status
                """).fetchall()
            if section in ("districts", "regions"):
                context["districts"] = db.execute("SELECT * FROM district ORDER BY name,id").fetchall()
            if section in ("regions", "cameras", "broadcasts"):
                context["regions"] = db.execute(REGIONS).fetchall()
            if section in ("cameras", "live"):
                context["cameras"] = db.execute(CAMERAS).fetchall()
                monitor = app.extensions.get("live_monitor")
                context["monitor_state"] = monitor.status()[1] if monitor else "Unavailable"
            if section == "users":
                context["rows"] = db.execute("SELECT * FROM subscriber ORDER BY id LIMIT ? OFFSET ?",
                                             (PAGE_SIZE + 1, offset)).fetchall()
                context["subscriptions"] = {
                    row["id"]: db.execute("""
                        SELECT r.id,r.name,d.name AS district_name FROM subscription x
                        JOIN region r ON r.id=x.region_id JOIN district d ON d.id=r.district_id
                        WHERE x.subscriber_id=? ORDER BY d.name,r.name
                    """, (row["id"],)).fetchall() for row in context["rows"][:PAGE_SIZE]
                }
            if section == "detections":
                context["rows"] = db.execute("""
                    SELECT d.raw_label,d.score,d.level,d.observed_ms,d.recorded_ms,r.source_name,i.id AS incident_id
                    FROM detection d JOIN run r ON r.id=d.run_id LEFT JOIN incident i ON i.detection_id=d.id
                    ORDER BY d.recorded_ms DESC,d.id DESC LIMIT ? OFFSET ?
                """, (PAGE_SIZE + 1, offset)).fetchall()
            if section == "alerts":
                context["rows"] = db.execute("""
                    SELECT q.id,q.subscriber_id,coalesce(q.status,'No eligible recipients') AS status,
                           q.detail,q.telegram_message_id,q.due_ms,m.incident_id,m.id AS message_id,
                           m.confirmed_ms,(SELECT count(*) FROM regional_attempt a WHERE a.delivery_id=q.id) AS attempts
                    FROM regional_message m LEFT JOIN regional_delivery q ON m.id=q.message_id
                    WHERE m.confirmed_ms IS NOT NULL ORDER BY m.confirmed_ms DESC,q.id DESC LIMIT ? OFFSET ?
                """, (PAGE_SIZE + 1, offset)).fetchall()
            if section == "settings":
                context["settings"] = db.execute("SELECT alerts,broadcasts FROM regional_settings WHERE id=1").fetchone()
                context["readiness"] = db.execute("""
                    SELECT r.name, d.name AS district, count(DISTINCT s.id) AS recipients,
                           (SELECT count(*) FROM camera_region cr JOIN camera c ON c.id=cr.camera_id
                            WHERE cr.region_id=r.id AND c.enabled AND json_array_length(c.masks_json)>0) AS cameras
                    FROM region r JOIN district d ON d.id=r.district_id
                    LEFT JOIN subscription sub ON sub.region_id=r.id
                    LEFT JOIN subscriber s ON s.id=sub.subscriber_id AND s.consent_ms IS NOT NULL
                        AND s.enabled AND NOT s.paused AND NOT s.blocked AND (NOT ? OR s.test_recipient)
                    WHERE r.active AND d.active AND r.notifications
                    GROUP BY r.id ORDER BY d.name,r.name
                """, (app.config.get("REGIONAL_TEST_ONLY", False),)).fetchall()
                context["bot"] = app.extensions.get("regional_bot")
                context["test_recipients"] = db.execute("""
                    SELECT count(*) FROM subscriber s WHERE s.test_recipient=1 AND s.consent_ms IS NOT NULL
                    AND s.enabled=1 AND s.paused=0 AND s.blocked=0 AND EXISTS (
                        SELECT 1 FROM subscription sub JOIN region r ON r.id=sub.region_id
                        JOIN district d ON d.id=r.district_id WHERE sub.subscriber_id=s.id
                        AND r.active=1 AND d.active=1 AND r.notifications=1
                    )
                """).fetchone()[0]
            if section == "broadcasts":
                context["broadcasts_enabled"] = broadcasts_enabled(app, db)
                if target := request.args.get("preview"):
                    context["draft"] = require_row(db, """
                        SELECT m.*,(SELECT count(*) FROM regional_delivery q JOIN subscriber s ON s.id=q.subscriber_id
                            WHERE q.message_id=m.id AND q.status='pending' AND (""" + ELIGIBLE + """)) AS audience
                        FROM regional_message m WHERE m.id=? AND m.author_id=? AND m.expires_ms>?
                    """, (target, g.user["id"], now()))
                    context["targets"] = db.execute("""
                        SELECT d.name AS district,r.name FROM regional_target t JOIN region r ON r.id=t.region_id
                        JOIN district d ON d.id=r.district_id WHERE t.message_id=? ORDER BY d.name,r.name
                    """, (target,)).fetchall()
        return render_template("regional_admin.html", pages=PAGES, section=section, page=page,
                               page_size=PAGE_SIZE, **context)

    @app.post("/admin/<section>")
    def regional_change(section):
        if g.user["role"] != "admin":
            abort(403)
        target = request.form.get("id", "")
        action = request.form.get("action", "save")
        redirect_args = {}
        try:
            with database(home) as db:
                db.execute("BEGIN IMMEDIATE")
                if section in ("districts", "regions") and action == "save":
                    target = save_scope(db, section, target)
                elif section == "cameras" and action == "save":
                    require_row(db, "SELECT id FROM camera WHERE id=?", (target,))
                    if request.form.get("region"):
                        region = form_id("region")
                        require_row(db, ACTIVE_REGIONS + " AND r.id=?", (region,))
                        db.execute("INSERT INTO camera_region VALUES(?,?) ON CONFLICT(camera_id) DO UPDATE "
                                   "SET region_id=excluded.region_id", (target, region))
                    else:
                        db.execute("DELETE FROM camera_region WHERE camera_id=?", (target,))
                elif section == "users":
                    change_user(db, target, action)
                elif section == "settings" and action == "save":
                    save_settings(app, db)
                elif section == "broadcasts" and action == "preview":
                    target = make_preview(db)
                    redirect_args["preview"] = target
                elif section == "broadcasts" and action == "confirm":
                    confirm_broadcast(app, db, target)
                    redirect_args["preview"] = target
                else:
                    abort(404)
                if section in ("districts", "regions", "cameras", "users"):
                    cancel_ineligible(db, target if section == "users" else None)
                audit(db, g.user["id"], f"regional_{action}", section, target or "1", "saved")
        except sqlite3.IntegrityError:
            reject(409, "This name or assignment conflicts with an existing record.")
        return redirect(url_for("regional_admin", section=section, **redirect_args), 303)
