"""Authenticated camera controls, preview and recorded detections."""
import json

from flask import Response, abort, g, jsonify, render_template, request, url_for

from .feedback import saved
from .live import LiveMonitor, camera_reference
from .media import Problem, privacy_masks
from .regional import cancel_ineligible
from .store import audit, database, uid
from src.station.policy import FULL, polygon


def camera_regions(form):
    try:
        zone = json.loads(form.get("zone") or "null")
        if zone is not None:
            polygon(zone)
        return json.dumps(FULL if zone is None else zone), privacy_masks(form.get("masks"))
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise Problem("CAMERA_REGION", "Use normalized polygon coordinates or leave the zone blank for full frame.", 422)


def install_live(app):
    monitor = LiveMonitor(app)
    home = app.config["HOME"]
    app.extensions["live_monitor"] = monitor

    def require_role(*roles):
        if g.user["role"] not in roles:
            abort(403)

    @app.get("/live")
    def live_page():
        with database(home) as db:
            cameras = db.execute("SELECT * FROM camera WHERE site_id=1 ORDER BY name,id").fetchall()
            detections = db.execute("""
                SELECT d.raw_label,d.score,d.level,d.observed_ms,d.track_key,r.source_name,
                       r.source_location,i.id AS incident_id
                FROM detection d JOIN run r ON r.id=d.run_id
                LEFT JOIN incident i ON i.detection_id=d.id
                WHERE r.camera_id IS NOT NULL ORDER BY d.recorded_ms DESC,d.id DESC LIMIT 50
            """).fetchall()
        run_id, state, _, _ = monitor.status()
        return render_template("live.html", cameras=cameras, detections=detections, run_id=run_id, state=state)

    @app.post("/live/cameras", defaults={"camera_id": None})
    @app.post("/live/cameras/<camera_id>")
    def live_camera_save(camera_id):
        require_role("admin")
        kind = request.form.get("kind", "")
        name = request.form.get("name", "").strip()
        location = request.form.get("location", "").strip()
        if not all(0 < len(label) <= 80 and label.isprintable() for label in (name, location)):
            raise Problem("CAMERA_LABEL", "Enter a camera name and location of up to 80 characters.", 422)
        ref = camera_reference(kind, request.form.get("reference", ""))
        zone, masks = camera_regions(request.form)
        enabled = int(request.form.get("enabled") == "1")
        with monitor.control, database(home) as db:
            monitor.require_idle()
            db.execute("BEGIN IMMEDIATE")
            matches = db.execute("SELECT id FROM camera WHERE site_id=1 AND name=? COLLATE NOCASE",
                                 (name,)).fetchall()
            # Existing cameras may share a legacy name. Editing their other settings stays possible.
            if matches and camera_id not in {row["id"] for row in matches}:
                raise Problem("CAMERA_NAME", "A camera with this name already exists. Choose another name.", 409)
            values = (name, location, kind, ref, zone, masks, enabled)
            if camera_id is None:
                camera_id = uid()
                db.execute("INSERT INTO camera(id,site_id,name,location,kind,locator_ref,zone_json,masks_json,enabled)"
                           " VALUES(?,1,?,?,?,?,?,?,?)", (camera_id, *values))
            else:
                changed = db.execute("UPDATE camera SET name=?,location=?,kind=?,locator_ref=?,zone_json=?,"
                                     "masks_json=?,enabled=?,revision=revision+1 WHERE id=? AND site_id=1 AND revision=?",
                                     (*values, camera_id, request.form.get("revision"))).rowcount
                if not changed:
                    raise Problem("CAMERA_UPDATED", "Reload the page to edit the current camera configuration.", 409)
            if not enabled:
                cancel_ineligible(db)
            audit(db, g.user["id"], "camera_saved", "camera", camera_id, "enabled" if enabled else "disabled")
        return saved(url_for("regional_admin", section="cameras"), "Camera configuration saved.")

    @app.post("/live/cameras/<camera_id>/test")
    def live_camera_test(camera_id):
        require_role("admin")
        with database(home) as db:
            camera = db.execute("SELECT * FROM camera WHERE id=? AND site_id=1 AND enabled=1", (camera_id,)).fetchone()
        if camera is None:
            raise Problem("CAMERA_UNAVAILABLE", "This camera is missing or disabled. Select an enabled camera.", 404)
        monitor.check(camera)
        return saved(url_for("regional_admin", section="cameras"), "Connection test passed. The camera returned a frame.")

    @app.post("/live/start")
    def live_start():
        require_role("admin", "operator")
        reviewed = request.form.get("private_photo_reviewed") == "1"
        if reviewed:
            require_role("admin")
            if not (app.config.get("REGIONAL_TEST_ONLY") or app.config.get("STATION_TELEGRAM")):
                raise Problem("PHOTO_REVIEW", "Start the station with a private test destination.", 403)
        monitor.start(request.form.get("camera_id"), g.user["id"], private_photo_reviewed=reviewed)
        return saved(url_for("live_page"), "Camera start requested.")

    @app.post("/live/stop")
    def live_stop():
        require_role("admin", "operator")
        monitor.stop(g.user["id"], request.form.get("run_id", ""))
        return saved(url_for("live_page"), "Camera stop requested.")

    @app.get("/api/v1/live/status")
    def live_status():
        run_id, state, observed, preview = monitor.status()
        return jsonify(run_id=run_id, state=state, observed_ms=observed, has_preview=preview is not None)

    @app.get("/api/v1/live/preview")
    def live_preview():
        run_id, _, _, preview = monitor.status()
        if preview is None or request.args.get("run") != run_id:
            return Response(status=204)
        return Response(preview, mimetype="image/jpeg")
