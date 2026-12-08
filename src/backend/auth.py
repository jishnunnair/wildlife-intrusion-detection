import hashlib
import hmac
import secrets
import threading
from collections import deque

from flask import g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .feedback import saved
from .media import Problem
from .store import database, now


def token_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def install(app):
    home = app.config["HOME"]
    failures = {}
    lock = threading.Lock()
    dummy = generate_password_hash(secrets.token_urlsafe(32))

    @app.before_request
    def identity():
        g.user = None
        time = now()
        if app.config["OPEN_DEMO"]:
            if request.remote_addr not in ("127.0.0.1", "::1"):
                raise Problem("LOCAL_ONLY", "Open the demo on this computer.", 403)
            g.user = {"id": "local-demo", "role": "operator", "username": "Local demo"}
            if request.endpoint in ("login", "logout"):
                return redirect(url_for("index"), 303)
        elif "token" in session:
            with database(home) as db:
                hashed = token_hash(session["token"])
                g.user = db.execute("SELECT a.id,a.username,a.role FROM session s JOIN account a ON a.id=s.account_id "
                                    "WHERE s.token_hash=? AND s.revoked_ms IS NULL AND s.expires_ms>? AND a.enabled=1",
                                    (hashed, time)).fetchone()
                if g.user:
                    expiry = min(session["started"] + 8 * 3600_000, time + 30 * 60_000)
                    db.execute("UPDATE session SET expires_ms=? WHERE token_hash=?", (expiry, hashed))
                else:
                    session.clear()
        if request.endpoint not in ("login", "static") and not g.user:
            if request.path.startswith("/api/") or request.method == "POST":
                raise Problem("AUTH_REQUIRED", "Sign in to continue.", 401)
            if request.method == "GET" and request.endpoint in (
                    "incident", "job", "regional_admin", "live_page", "telegram_settings", "dashboard"):
                session["return_to"] = request.path
            return redirect(url_for("login"), 303)
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            value = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
            if not hmac.compare_digest(value.encode(), session["csrf"].encode()):
                raise Problem("CSRF", "The form expired. Reload the page and try again.", 403)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("login.html")
        name = request.form.get("username", "").strip()[:64]
        password = request.form.get("password", "")
        keys = (("ip", request.remote_addr), ("user", name.casefold()))
        at = now()
        with lock:
            for k in list(failures):
                while failures[k] and failures[k][0] <= at - 300_000:
                    failures[k].popleft()
                if not failures[k]:
                    del failures[k]
            if any(len(failures.get(k, ())) >= 5 for k in keys):
                raise Problem("LOGIN_LIMIT", "Too many sign-in attempts. Try again in five minutes.", 429)
            for k in keys:
                failures.setdefault(k, deque()).append(at)
        with database(home) as db:
            user = db.execute("SELECT * FROM account WHERE username=? AND enabled=1", (name,)).fetchone()
            password_ok = check_password_hash(user["password_hash"] if user else dummy, password[:256])
            if not user or not password_ok or len(password) > 256:
                raise Problem("INVALID_LOGIN", "The account name or password was incorrect.", 401)
            token = secrets.token_urlsafe(32)
            if session.get("token"):
                db.execute("UPDATE session SET revoked_ms=? WHERE token_hash=?", (at, token_hash(session["token"])))
            target = session.get("return_to", url_for("dashboard"))
            session.clear()
            session.update(token=token, csrf=secrets.token_urlsafe(32), started=at)
            db.execute("INSERT INTO session VALUES(?,?,?,NULL)", (token_hash(token), user["id"], at + 1800_000))
        with lock:
            failures.pop(keys[1], None)
            # Successful logins do not consume the per-source failure budget.
            if at in failures.get(keys[0], ()):
                failures[keys[0]].remove(at)
        return saved(target, "Signed in to the station.")

    @app.post("/logout")
    def logout():
        with database(home) as db:
            db.execute("UPDATE session SET revoked_ms=? WHERE token_hash=?", (now(), token_hash(session["token"])))
        session.clear()
        return saved(url_for("login"), "Signed out of the station.")
