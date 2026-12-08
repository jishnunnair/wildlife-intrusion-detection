"""Flask entry points shared by the HTML console and the upload API."""
import secrets
import tempfile
from pathlib import Path
from threading import Lock

from flask import (Flask, Request, abort, g, jsonify, make_response, render_template, request,
                   send_file, url_for)
from werkzeug.exceptions import HTTPException

from . import auth, demo, media
from .dashboard import dashboard
from .feedback import enhanced_form, public_job_failure, saved
from .notifications import LocalSender, StationTelegram, install_settings
from .regional import SELECTABLE_REGIONS
from .regional_admin import install_admin
from .store import ist_time, ROOT, audit, clock_time, database, digest, initialize, now, uid
from .uploads import accept

RUN = """SELECT r.id,r.state,r.source_name,r.source_location,r.last_offset_ms,r.failure_code,
                r.created_ms,r.ended_ms,u.duration_ms,u.id AS upload_id,
                (SELECT count(*) FROM incident i JOIN detection d ON d.id=i.detection_id
                 WHERE d.run_id=r.id) AS incident_count FROM run r JOIN upload u ON u.id=r.upload_id"""
CASE = """SELECT i.*,d.raw_label,d.track_key,d.observed_ms,r.source_name,r.source_location,r.id AS run_id,
                 r.policy_id,r.model_id,u.id AS upload_id,u.duration_ms,u.expires_ms AS upload_expiry,
                 e.id AS evidence_id,e.state AS evidence_state,e.detail,e.expires_ms AS evidence_expiry,
                 e.object_key AS photo_key,u.object_key AS source_key
          FROM incident i JOIN detection d ON d.id=i.detection_id JOIN run r ON r.id=d.run_id
          LEFT JOIN upload u ON u.id=r.upload_id JOIN evidence e ON e.incident_id=i.id"""


def create_app(home, *, demo_mode=False, sender=None, model_manifest=None, policy_path=None,
               telegram_chat_id=None, regional_sender=None, allow_regional_broadcasts=False,
               regional_test_only=False):
    if regional_test_only and (regional_sender is None or sender is not None or allow_regional_broadcasts):
        raise ValueError("Private regional testing requires regional Telegram alone.")
    home = Path(home).resolve()
    initialize(home)

    class PrivateRequest(Request):
        def _get_file_stream(self, *args, **kwargs):
            return tempfile.TemporaryFile(dir=home / "staging")

    app = Flask(__name__, template_folder=str(ROOT / "dashboard/templates"),
                static_folder=str(ROOT / "dashboard/static"))
    app.request_class = PrivateRequest
    app.config.update(HOME=home, DEMO=demo_mode, SENDER=sender or LocalSender(),
                      CLIPS={}, MODEL=None, SECRET_KEY=secrets.token_bytes(32),
                      MAX_CONTENT_LENGTH=media.LIMIT + 64 * 1024, MAX_FORM_PARTS=12,
                      TRUSTED_HOSTS=["localhost", "127.0.0.1"], SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_NAME="wildlife_session")
    app.config["OPEN_DEMO"] = demo_mode and sender is None
    if demo_mode:
        app.config.update(CLIPS=demo.build_clips(home), MODEL=digest(Path(demo.__file__)))
        with database(home) as db:
            admin = db.execute("SELECT id FROM account WHERE role='admin' AND enabled=1 ORDER BY created_ms LIMIT 1").fetchone()
            if app.config["OPEN_DEMO"]:
                db.execute("INSERT OR IGNORE INTO account VALUES('local-demo','Local demo','!','operator',1,?)", (now(),))
                admin = db.execute("SELECT id FROM account WHERE id='local-demo'").fetchone()
            if not admin:
                raise RuntimeError("Create the local administrator before starting demo mode.")
            demo.seed(db, admin["id"], app.config["MODEL"], isinstance(app.config["SENDER"], LocalSender))
    external_alerts = False
    if model_manifest is not None:
        from .registry import register_model
        from .lab_policy import register_policy

        if demo_mode:
            raise ValueError("Choose either the real model or demo mode.")
        if (sender is None) != (telegram_chat_id is None):
            raise ValueError("Station Telegram requires both a bot token and a private chat.")

        with database(home) as db:
            admin = db.execute(
                "SELECT id FROM account WHERE role='admin' AND enabled=1 LIMIT 1"
            ).fetchone()

        if not admin:
            raise RuntimeError("Create a local administrator first.")

        detector = register_model(home, model_manifest)
        policy_id, external_alerts = register_policy(home, detector, admin["id"], policy_path)
        if sender is not None:
            if not external_alerts:
                raise ValueError("The laboratory policy blocks Telegram. Enable external_alerts in your test policy.")
            app.config["STATION_TELEGRAM"] = StationTelegram(sender, telegram_chat_id)

        app.config.update(
            DETECTOR=detector,
            MODEL=detector.sha,
            LAB_POLICY=policy_id,
            REAL_MODEL=True,
            DETECTOR_LOCK=Lock()
        )

    app.config.update(REGIONAL_SENDER=regional_sender,
                      REGIONAL_BROADCASTS=bool(regional_sender and allow_regional_broadcasts),
                      REGIONAL_INCIDENT_ALERTS=bool(regional_sender and model_manifest and external_alerts),
                      REGIONAL_TEST_ONLY=regional_test_only,
                      POLICY_EXTERNAL_ALERTS=external_alerts)
    auth.install(app)
    app.add_url_rule("/dashboard", view_func=dashboard)
    install_admin(app)
    if app.config.get("REAL_MODEL"):
        from .live_routes import install_live
        install_live(app)
        install_settings(app)
    app.jinja_env.filters["cliptime"] = clock_time
    app.jinja_env.filters["isttime"] = ist_time

    @app.context_processor
    def mode():
        return {"demo_mode": demo_mode, "local_sender": isinstance(app.config["SENDER"], LocalSender),
                "now_ms": now()}

    @app.after_request
    def headers(response):
        response.headers.update({"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                                 "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                                 "Content-Security-Policy": "default-src 'self'; object-src 'none'; "
                                 "media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response

    def upload_page(error=None):
        with database(home) as db:
            jobs = db.execute(RUN + " ORDER BY r.created_ms DESC LIMIT 25").fetchall()
            regions = db.execute(SELECTABLE_REGIONS + " AND r.notifications=1 ORDER BY s.name,d.name,r.name").fetchall()
            alerts = db.execute("SELECT alerts FROM regional_settings WHERE id=1").fetchone()[0]
        districts = {row["district_id"]: dict(id=row["district_id"], name=row["district_name"],
                                               state_id=row["state_id"]) for row in regions}
        states = {row["state_id"]: dict(id=row["state_id"], name=row["state_name"]) for row in regions}
        return render_template("uploads.html", jobs=jobs, error=error, key=uid(),
                               states=states.values(), districts=districts.values(), regions=regions, alerts=alerts)

    @app.errorhandler(HTTPException)
    @app.errorhandler(media.Problem)
    def problem(error):
        if isinstance(error, media.Problem):
            code, message, status = error.code, str(error), error.status
        else:
            status, code = error.code, error.name.upper().replace(" ", "_")
            message = "Choose a video of 250 MiB or less." if status == 413 else error.name
            if not request.path.startswith("/api/"):
                message = {403: "Your account does not have permission for this action.",
                           404: "This page or record could not be found.",
                           409: "The station state changed. Refresh the page and check its current status.",
                           405: "Open this page from the station navigation.",
                           500: "The station could not complete the request. Check its current state before retrying."}.get(status, message)
        if request.path.startswith("/api/") or enhanced_form():
            body = jsonify(error=dict(code=code, message=message, request_id=uid()))
        elif (request.endpoint == "regional_change" and isinstance(error, media.Problem)
              and g.get("user") and g.user["role"] == "admin" and code != "CSRF"):
            body = app.view_functions["regional_admin"](request.view_args["section"], form_error=message)
        elif request.endpoint == "upload" and g.get("user") and status < 500 and status != 413:
            body = upload_page(error=message)
        elif request.endpoint == "login" and request.method == "POST" and status != 413:
            body = render_template("login.html", error=message)
        else:
            body = render_template("error.html", error=message)
        response = make_response(body, status)
        if isinstance(error, HTTPException):
            for key, value in error.get_headers():
                if key.lower() != "content-type":
                    response.headers.add(key, value)
        return response

    @app.get("/")
    def index():
        return upload_page()

    @app.post("/api/v1/uploads", endpoint="upload_api")
    @app.post("/uploads")
    def upload():
        if g.user["role"] not in ("operator", "admin"):
            abort(403)
        key = request.headers.get("Idempotency-Key") if request.path.startswith("/api/") else request.form.get("request_key")
        state = request.form.get("state")
        if request.endpoint == "upload" and not state and (
            request.form.get("district") or request.form.get("region")
        ):
            raise media.Problem("UPLOAD_REGION", "Select a state, district and region.", 422)
        run_id = accept(app, g.user["id"], key, request.files.get("file"),
                        state=state, district=request.form.get("district"), region=request.form.get("region"),
                        raw_masks=request.form.get("masks"), masks_reviewed=request.form.get("masks_reviewed") == "1",
                        private_photo_reviewed=request.form.get("private_photo_reviewed") == "1")
        if request.path.startswith("/api/"):
            with database(home) as db:
                row = db.execute("SELECT upload_id,state FROM run WHERE id=?", (run_id,)).fetchone()
            return jsonify(**dict(row), run_id=run_id, status_url=url_for("job_api", run_id=run_id)), 202
        return saved(url_for("job", run_id=run_id), "Recording accepted for analysis.")

    def fetch_job(run_id):
        with database(home) as db:
            row = db.execute(RUN + " WHERE r.id=?", (run_id,)).fetchone()
            if not row:
                abort(404)
            incidents = db.execute(CASE + " WHERE r.id=? ORDER BY i.confirmed_offset_ms", (run_id,)).fetchall()
            job = dict(row)
            if job["failure_code"]:
                job["failure_code"] = public_job_failure(job["failure_code"])
            return job, incidents

    @app.get("/runs/<run_id>")
    def job(run_id):
        row, incidents = fetch_job(run_id)
        return render_template("job.html", job=row, incidents=incidents)

    @app.get("/api/v1/runs/<run_id>")
    def job_api(run_id):
        row, incidents = fetch_job(run_id)
        return jsonify(**dict(row), incidents=[i["id"] for i in incidents])

    @app.get("/incidents/<incident_id>")
    def incident(incident_id):
        with database(home) as db:
            row = db.execute(CASE + " WHERE i.id=?", (incident_id,)).fetchone()
            if not row:
                abort(404)
            deliveries = db.execute(
                "SELECT q.status,q.detail,q.telegram_message_id,q.next_attempt_ms,"
                "(SELECT count(*) FROM attempt WHERE delivery_id=q.id) AS attempts,"
                "(SELECT max(finished_ms) FROM attempt WHERE delivery_id=q.id) AS last_attempt_ms "
                "FROM delivery q WHERE q.incident_id=? ORDER BY q.id", (incident_id,)
            ).fetchall()
            regional = db.execute("""
                SELECT q.status,q.detail,count(*) AS total
                FROM regional_delivery q JOIN regional_message m ON m.id=q.message_id
                WHERE m.incident_id=? GROUP BY q.status,q.detail ORDER BY q.status,q.detail
            """, (incident_id,)).fetchall()
            regional_message = db.execute("SELECT test_only FROM regional_message WHERE incident_id=?",
                                          (incident_id,)).fetchone()
        case = dict(row)
        if case["evidence_state"] == "ready" and not (home / "evidence" / case["photo_key"]).is_file():
            case.update(evidence_state="unavailable", detail="The evidence file is unavailable on this computer.")
        source = home / "uploads" / case["source_key"] if case["source_key"] else None
        playable = source and source.with_suffix(".view.mp4").is_file()
        has_tracks = playable and source.with_suffix(".tracks.json").is_file()
        return render_template("incident.html", incident=case, deliveries=deliveries, playable=playable,
                               regional=regional, regional_message=regional_message, has_tracks=has_tracks)

    @app.get("/fixtures/<case>.mp4")
    def fixture(case):
        if not demo_mode or case not in demo.CASES:
            abort(404)
        return send_file(home / "fixtures" / f"{case}.mp4", as_attachment=True, download_name=f"demo-{case}.mp4")

    def serve_private(kind, resource):
        with database(home) as db:
            row = db.execute(f"SELECT object_key,expires_ms FROM {kind} WHERE id=?", (resource,)).fetchone()
            if not row:
                abort(404)
            expired = row["expires_ms"] is not None and row["expires_ms"] <= now()
            filename = row["object_key"]
            path = None
            if filename:
                if kind == "upload":
                    path = (home / "uploads" / filename).with_suffix(".view.mp4")
                else:
                    path = home / "evidence" / filename
            available = path and path.is_file()
            outcome = "expired" if expired else ("served" if available else "unavailable")
            audit(db, g.user["id"], "media_access", kind, resource, outcome)
        if expired:
            raise media.Problem("EXPIRED", "The media retention period has elapsed.", 410)
        if not available:
            raise media.Problem("UNAVAILABLE", "This media file is unavailable.", 404)
        return send_file(path, mimetype="video/mp4" if kind == "upload" else "image/jpeg",
                         conditional=True, etag=False, max_age=0)

    @app.get("/api/v1/evidence/<resource>")
    def evidence(resource):
        return serve_private("evidence", resource)

    @app.get("/media/uploads/<resource>")
    def video(resource):
        return serve_private("upload", resource)

    @app.get("/api/v1/uploads/<resource>/tracks")
    def video_tracks(resource):
        with database(home) as db:
            row = db.execute(
                "SELECT object_key,expires_ms FROM upload WHERE id=?",
                (resource,)
            ).fetchone()

            if not row:
                abort(404)

            if row["expires_ms"] is not None and row["expires_ms"] <= now():
                abort(410)

            if not row["object_key"]:
                abort(404)

            path = (home / "uploads" / row["object_key"]).with_suffix(".tracks.json")

            if not path.is_file():
                abort(404)

            audit(db, g.user["id"], "media_access", "upload", resource, "tracks_served")

        return send_file(
            path,
            mimetype="application/json",
            etag=False,
            max_age=0
        )

    return app
