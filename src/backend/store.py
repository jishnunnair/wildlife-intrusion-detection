"""Private local state. All connections use the supplied schema and foreign keys."""
import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[2]
DAY = 86_400_000


def now():
    return time.time_ns() // 1_000_000


def uid():
    return secrets.token_hex(12)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


IST = timezone(timedelta(hours=5, minutes=30), "IST")


def ist_time(ms, fmt="%d %b %Y, %H:%M:%S %Z"):
    return datetime.fromtimestamp(ms / 1000, IST).strftime(fmt)


def clock_time(ms):
    minutes, rest = divmod(int(ms or 0), 60_000)
    return f"{minutes:02d}:{rest // 1000:02d}.{rest % 1000:03d}"


@contextmanager
def database(home):
    db = sqlite3.connect(home / "wildlife.sqlite", timeout=8)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(home):
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    for subdir in ("uploads", "staging", "evidence"):
        (home / subdir).mkdir(mode=0o700, exist_ok=True)
    with database(home) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.executescript((ROOT / "database/schema.sql").read_text(encoding="utf-8"))
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            db.executescript((ROOT / "database/regional.sql").read_text(encoding="utf-8"))
            version = 2
        if version == 2:
            db.executescript((ROOT / "database/regional_uploads.sql").read_text(encoding="utf-8"))
            version = 3
        if version == 3:
            db.execute("PRAGMA foreign_keys=OFF")
            try:
                db.executescript((ROOT / "database/locations.sql").read_text(encoding="utf-8"))
            finally:
                db.rollback()
                db.execute("PRAGMA foreign_keys=ON")
        elif version != 4:
            raise RuntimeError("Unsupported database version.")
        db.execute("""CREATE TABLE IF NOT EXISTS telegram_commissioning (
            recipient_id TEXT PRIMARY KEY NOT NULL REFERENCES recipient(id),
            token_fingerprint TEXT NOT NULL CHECK (length(token_fingerprint) = 64),
            accepted_ms INTEGER NOT NULL,
            message_id INTEGER NOT NULL
        )""")
        db.execute("INSERT OR IGNORE INTO site(id,name,time_zone) VALUES(1,'Local station','UTC')")


def audit(db, actor, action, kind, target, outcome):
    db.execute("INSERT INTO audit(actor_id,action,target_type,target_id,outcome,created_ms) "
               "VALUES(?,?,?,?,?,?)", (actor, action, kind, target, outcome, now()))


def create_account(db, username, password, role, actor=None):
    if not 1 <= len(username.strip()) <= 64 or not 12 <= len(password) <= 256:
        raise ValueError("Choose a name (1–64 characters) and a password (12–256 characters).")
    account = uid()
    db.execute("INSERT INTO account VALUES(?,?,?,?,1,?)",
               (account, username.strip(), generate_password_hash(password, method="scrypt"), role, now()))
    audit(db, actor or account, "local_account_created", "account", account, role)
    return account


@contextmanager
def exclusive_service(home):
    """The demo runs one web process with one processing and one delivery thread."""
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (home / "service.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("Another service is already using this store.") from error
        yield


def purge_media(home):
    with database(home) as db:
        for table, folder in (("upload", "uploads"), ("evidence", "evidence")):
            rows = db.execute(f"SELECT id,object_key FROM {table} WHERE expires_ms<=? "
                              "AND object_key IS NOT NULL", (now(),)).fetchall()
            for row in rows:
                try:
                    if table == "upload":
                        (home / folder / row["object_key"]).with_suffix(".view.mp4").unlink(missing_ok=True)
                        (home / folder / row["object_key"]).with_suffix(".tracks.json").unlink(missing_ok=True)
                    (home / folder / row["object_key"]).unlink(missing_ok=True)
                except PermissionError:  # An open Windows video handle can delay unlink.
                    continue
                fields = "object_key=NULL"
                if table == "evidence":
                    fields += ",state='expired',detail='Evidence retention elapsed.'"
                db.execute(f"UPDATE {table} SET {fields} WHERE id=?", (row["id"],))
                audit(db, None, "media_purged", table, row["id"], "expired")
