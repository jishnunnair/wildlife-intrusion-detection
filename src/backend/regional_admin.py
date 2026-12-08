"""Administrator-only management of the regional Telegram extension."""
import sqlite3

from flask import abort, g, render_template, request, url_for

from .dashboard import dashboard
from .feedback import saved
from .media import Problem
from .regional import (SELECTABLE_REGIONS, BROADCAST_AGE, ELIGIBLE, PREVIEW_AGE, add_audience,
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
    SELECT r.*,d.name AS district_name,d.active AS district_active,o.state_id,s.name AS state_name,
           (SELECT count(*) FROM subscription x JOIN subscriber s ON s.id=x.subscriber_id
            WHERE x.region_id=r.id AND s.consent_ms IS NOT NULL AND s.enabled=1 AND s.blocked=0) AS subscribers,
           (SELECT count(*) FROM camera_region x WHERE x.region_id=r.id) AS cameras
    FROM region r JOIN district d ON d.id=r.district_id
    LEFT JOIN official_district o ON o.id=d.official_id LEFT JOIN indian_state s ON s.id=o.state_id
    ORDER BY s.name,d.name,r.name,r.id
"""
CAMERAS = """
    SELECT c.*,r.id AS region_id,r.name AS region_name,
           d.id AS district_id,o.state_id,d.name AS district_name,json_array_length(c.masks_json)>0 AS masked
    FROM camera c LEFT JOIN camera_region cr ON c.id=cr.camera_id
    LEFT JOIN region r ON r.id=cr.region_id LEFT JOIN district d ON d.id=r.district_id
    LEFT JOIN official_district o ON o.id=d.official_id ORDER BY c.name,c.id
"""


def reject(status, message):
    raise Problem("REGIONAL_FORM", message, status)


def form_id(key):
    raw = request.form.get(key, "")
    if not (raw.isascii() and raw.isdecimal() and len(raw) <= 8 and int(raw) > 0):
        reject(422, f"Select a valid {key}.")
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
    active = checked("active")
    if section == "districts":
        current = require_row(db, "SELECT * FROM district WHERE id=?", (target,)) if target else None
        if current and current["official_id"] is not None:
            db.execute("UPDATE district SET active=? WHERE id=?", (active, target))
        else:
            official = db.execute("SELECT id,name FROM official_district WHERE id=? AND state_id=?",
                                  (form_id("district"), form_id("state"))).fetchone()
            if not official:
                reject(422, "Choose a district in the selected state.")
            values = (official["id"], official["name"], active)
            if current:
                db.execute("UPDATE district SET official_id=?,name=?,active=? WHERE id=?", (*values, target))
            else:
                target = db.execute("INSERT INTO district(official_id,name,active) VALUES(?,?,?)", values).lastrowid
    elif target:
        require_row(db, "SELECT id FROM region WHERE id=?", (target,))
        db.execute("UPDATE region SET name=?,active=?,notifications=? WHERE id=?",
                   (label(), active, checked("notifications"), target))
    else:
        district = form_id("district")
        if not db.execute("SELECT 1 FROM district d JOIN official_district o ON o.id=d.official_id "
                          "WHERE d.id=? AND d.active AND o.state_id=?", (district, form_id("state"))).fetchone():
            reject(422, "Choose an active district in the selected state.")
        target = db.execute("INSERT INTO region(name,active,notifications,district_id) VALUES(?,?,?,?)",
                            (label(), active, checked("notifications"), district)).lastrowid
    return str(target)


LOCATION_TABLES = {"districts": "district", "regions": "region"}


def deletion_target(db, section, target):
    table = LOCATION_TABLES[section]
    return require_row(db, f"SELECT id,name FROM {table} WHERE id=?", (target,))


def delete_scope(db, section, target):
    row = deletion_target(db, section, target)
    if request.form.get("confirm_id") != str(row["id"]):
        reject(422, "Review and confirm this location before deleting it.")
    table = LOCATION_TABLES[section]
    try:
        db.execute(f"DELETE FROM {table} WHERE id=?", (target,))
    except sqlite3.IntegrityError:
        if section == "districts":
            reject(409, "This district is in use. Remove its regions or deactivate the district.")
        reject(409, "This region is linked to station records. Deactivate it to keep its history.")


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
        active = {str(row["id"]) for row in db.execute(SELECTABLE_REGIONS + " AND r.notifications=1")}
        if not targets or not targets <= active:
            reject(422, "Select at least one region with notifications enabled.")
    else:
        reject(422, "Choose the broadcast audience.")
    at = now()
    target = uid()
    db.execute("INSERT INTO regional_message(id,author_id,caption,created_ms,expires_ms) VALUES(?,?,?,?,?)",
               (target, g.user["id"], "DEMO · WildGuard AI regional broadcast\n" + body, at, at + PREVIEW_AGE))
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
    def regional_admin(section, form_error=None):
        if g.user["role"] != "admin":
            abort(403)
        if section not in PAGES:
            abort(404)
        if section == "overview":
            return dashboard()
        if section == "live" and app.config.get("REAL_MODEL"):
            return app.view_functions["live_page"]()
        page = min(100_000, max(1, request.args.get("page", 1, type=int)))
        offset = (page - 1) * PAGE_SIZE
        context = {}
        with database(home) as db:
            if section in ("districts", "regions", "cameras"):
                context["states"] = db.execute("SELECT * FROM indian_state ORDER BY name").fetchall()
                context["districts"] = db.execute("""
                    SELECT d.*,o.state_id,s.name AS state_name FROM district d
                    LEFT JOIN official_district o ON o.id=d.official_id LEFT JOIN indian_state s ON s.id=o.state_id
                    ORDER BY s.name,d.name,d.id
                """).fetchall()
            if section == "districts":
                context["catalog"] = db.execute("SELECT * FROM official_district ORDER BY name,id").fetchall()
            if section in ("districts", "regions") and "delete_id" in request.args:
                context["deleting"] = deletion_target(db, section, request.args["delete_id"])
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
                    SELECT q.id AS delivery_id,q.subscriber_id,coalesce(q.status,'No eligible recipients') AS status,
                           q.detail,q.telegram_message_id,q.due_ms,m.incident_id,m.id AS message_id,
                           m.confirmed_ms,(SELECT count(*) FROM regional_attempt a WHERE a.delivery_id=q.id) AS attempts
                    FROM regional_message m LEFT JOIN regional_delivery q ON m.id=q.message_id
                    WHERE m.confirmed_ms IS NOT NULL
                    UNION ALL
                    SELECT q.id,'Private chat',q.status,q.detail,q.telegram_message_id,q.next_attempt_ms,
                           q.incident_id,NULL,i.created_ms,(SELECT count(*) FROM attempt a WHERE a.delivery_id=q.id)
                    FROM delivery q JOIN incident i ON i.id=q.incident_id
                    ORDER BY confirmed_ms DESC,delivery_id DESC,message_id DESC LIMIT ? OFFSET ?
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
                target = request.args.get("preview")
                if form_error and request.form.get("action") == "confirm":
                    target = request.form.get("id")
                if target:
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
                               page_size=PAGE_SIZE, form_error=form_error, submitted=request.form if form_error else {}, **context)

    @app.post("/admin/<section>")
    def regional_change(section):
        if g.user["role"] != "admin":
            abort(403)
        target = request.form.get("id", "")
        action = request.form.get("action", "save")
        creating = not target
        redirect_args = {}
        try:
            with database(home) as db:
                db.execute("BEGIN IMMEDIATE")
                if section in ("districts", "regions") and action == "save":
                    target = save_scope(db, section, target)
                elif section in ("districts", "regions") and action == "delete":
                    delete_scope(db, section, target)
                elif section == "cameras" and action in ("save", "unassign"):
                    require_row(db, "SELECT id FROM camera WHERE id=?", (target,))
                    if action == "unassign":
                        db.execute("DELETE FROM camera_region WHERE camera_id=?", (target,))
                    else:
                        region = form_id("region")
                        if not db.execute(SELECTABLE_REGIONS + " AND r.id=? AND d.id=? AND s.id=?",
                                          (region, form_id("district"), form_id("state"))).fetchone():
                            reject(422, "Choose an active region in the selected district and state.")
                        db.execute("INSERT INTO camera_region VALUES(?,?) ON CONFLICT(camera_id) DO UPDATE "
                                   "SET region_id=excluded.region_id", (target, region))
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
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
                if section == "districts":
                    reject(409, "This district is already configured. Edit its existing entry.")
                if section == "regions":
                    reject(409, "A region with this name already exists in the district. Choose another name.")
            raise
        if section in LOCATION_TABLES:
            noun = LOCATION_TABLES[section].capitalize()
            verb = "deleted" if action == "delete" else ("added" if creating else "updated")
            message = f"{noun} {verb}."
        else:
            message = {
                "save": "Camera assignment saved." if section == "cameras" else "Notification settings saved.",
                "unassign": "Camera assignment removed.", "status": "Registration status updated.",
                "remove": "Region subscription removed.", "test_recipient": "Private test authorization saved.",
                "preview": "Broadcast preview ready.", "confirm": "Broadcast queued.",
            }[action]
        return saved(url_for("regional_admin", section=section, **redirect_args), message)
