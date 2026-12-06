"""Run from the repository root with python -m src.backend --demo."""
import argparse
import getpass
import logging
import os
import re
from contextlib import nullcontext
from pathlib import Path
import sqlite3
import subprocess
import threading

from werkzeug.security import check_password_hash

from .analysis import process_next
from .app import create_app
from .media import check_tools
from .notifications import TelegramSender, dispatch_next
from .regional import dispatch_regional, recover_deliveries
from .regional_bot import RegionalBot
from .store import audit, create_account, database, exclusive_service, initialize, now, purge_media, uid


def bootstrap(home):
    with database(home) as db:
        if db.execute("SELECT 1 FROM account LIMIT 1").fetchone():
            return
        print("Create the named administrator for this local store.")
        username = input("Account name: ").strip()
        password = getpass.getpass("Password (at least 12 characters): ")
        if password != getpass.getpass("Repeat password: "):
            raise ValueError("The passwords differ. Run the command again.")
        create_account(db, username, password, "admin")


def authenticate_admin(db):
    admin = db.execute("SELECT * FROM account WHERE username=? AND enabled=1 AND role='admin'",
                       (input("Administrator account: ").strip(),)).fetchone()
    password = getpass.getpass("Administrator password: ")
    if not admin or not check_password_hash(admin["password_hash"], password):
        raise ValueError("Administrator sign-in failed.")
    return admin["id"]


def add_user(home, role):
    with database(home) as db:
        admin = authenticate_admin(db)
        name = input(f"New {role} account name: ").strip()
        password = getpass.getpass("New password (at least 12 characters): ")
        if password != getpass.getpass("Repeat new password: "):
            raise ValueError("The passwords differ.")
        if db.execute("SELECT 1 FROM account WHERE username=?", (name,)).fetchone():
            raise ValueError("That account name is already in use.")
        create_account(db, name, password, role, actor=admin)


def bind_private_chat(home, chat_id=None):
    with database(home) as db:
        if chat_id is None:
            bound = db.execute("SELECT 1 FROM recipient WHERE enabled=1").fetchone()
        else:
            bound = db.execute("SELECT 1 FROM recipient p JOIN account a ON a.id=p.account_id "
                               "WHERE p.private_chat_id=? AND p.telegram_user_id=? AND p.enabled=1 "
                               "AND a.enabled=1 AND a.role IN ('operator','admin')", (chat_id, chat_id)).fetchone()
        if bound:
            return
        print("Bind a verified private chat for laboratory alerts. The recipient must have started the bot.")
        admin = authenticate_admin(db)
        username = input("Local operator/admin account for the recipient: ").strip()
        account = db.execute("SELECT id FROM account WHERE username=? AND enabled=1 AND role IN ('operator','admin')",
                             (username,)).fetchone()
        user = int(getpass.getpass("Verified numeric Telegram sender ID: "))
        chat = chat_id if chat_id is not None else int(getpass.getpass("Verified numeric private chat ID: "))
        if not account or not 0 < user == chat <= 2**52:
            raise ValueError("An enabled operator/admin and matching positive private IDs are required.")
        if chat_id is None:
            db.execute("INSERT INTO recipient VALUES(?,?,?,?,1,1,1,NULL) ON CONFLICT(account_id) DO UPDATE SET "
                       "telegram_user_id=excluded.telegram_user_id,private_chat_id=excluded.private_chat_id,enabled=1",
                       (uid(), account["id"], user, chat))
        else:
            binding = db.execute("SELECT id,account_id,telegram_user_id,private_chat_id FROM recipient "
                                 "WHERE account_id=? OR private_chat_id=? OR telegram_user_id=?",
                                 (account["id"], chat, user)).fetchall()
            if binding and (len(binding) != 1 or
                            tuple(binding[0])[1:] != (account["id"], user, chat)):
                raise ValueError("This account or chat already has a different private binding.")
            db.execute("INSERT INTO recipient VALUES(?,?,?,?,1,1,1,NULL) ON CONFLICT(account_id) "
                       "DO UPDATE SET enabled=1", (uid(), account["id"], user, chat))
        audit(db, admin, "private_recipient_bound", "account", account["id"], "local commissioning")


def recover(home):
    with database(home) as db:
        # A partial decision may already have been dispatched. Leave it visible for reconciliation.
        db.execute("UPDATE upload SET expires_ms=?+(SELECT upload_hours*3600000 FROM site) "
                   "WHERE id IN (SELECT upload_id FROM run WHERE state='running')", (now(),))
        db.execute("UPDATE run SET state='failed',ended_ms=?,failure_code=? WHERE state='running'",
                   (now(), "Interrupted during processing. Review any saved incidents before submitting again."))
        db.execute("UPDATE attempt SET finished_ms=?,result='uncertain' WHERE finished_ms IS NULL", (now(),))
        db.execute("UPDATE delivery SET status='uncertain',lease_until_ms=NULL,detail='Interrupted send; check chat' "
                   "WHERE status='leased'")
        recover_deliveries(db, now(), interrupted=True)
        originals = {r[0] for r in db.execute("SELECT object_key FROM upload WHERE object_key IS NOT NULL")}
        evidence = {r[0] for r in db.execute("SELECT object_key FROM evidence WHERE object_key IS NOT NULL")}
    # Only service-owned filenames in this dedicated private store are managed.
    for folder, known in (("uploads", originals
                          | {Path(k).stem + ".view.mp4" for k in originals}
                          | {Path(k).stem + ".tracks.json" for k in originals}),
                          ("evidence", evidence), ("staging", set())):
        for path in (home / folder).iterdir():
            if path.is_file() and len(path.name.split(".")[0]) == 24 and path.name not in known:
                path.unlink(missing_ok=True)
    purge_media(home)


def serve(app, port, bot=None):
    stopped = threading.Event()

    def loop(action):
        last_sweep = now()
        while not stopped.is_set():
            try:
                if action is process_next and now() - last_sweep >= 3600_000:
                    purge_media(app.config["HOME"])
                    last_sweep = now()
                if action(app):
                    continue
            except (OSError, sqlite3.Error):
                logging.exception("Local worker could not access its store")
            stopped.wait(0.2 if action is dispatch_regional else 0.35)

    actions = [process_next, dispatch_next]
    if bot:
        bot.prepare()
        app.config["REGIONAL_POLL_READY"] = bot.ready
        app.extensions["regional_bot"] = bot
        actions.append(dispatch_regional)
    threads = [threading.Thread(target=loop, args=(action,), daemon=True) for action in actions]
    poller = threading.Thread(target=bot.poll, args=(stopped,), daemon=True) if bot else None
    if poller:
        poller.start()
    for thread in threads:
        thread.start()
    try:
        app.run(host="127.0.0.1", port=port, threaded=True, debug=False, use_reloader=False)
    finally:
        stopped.set()
        if camera := app.extensions.get("live_monitor"):
            worker = camera.stop()
            if worker is not None:
                worker.join()
        for thread in threads:
            thread.join(timeout=2)
        if poller:
            poller.join(timeout=34)


def main():
    parser = argparse.ArgumentParser(description="Wildlife Intrusion Detection local console")
    parser.add_argument("--demo", action="store_true", help="enable labeled synthetic fixtures")
    parser.add_argument("--telegram", action="store_true", help="configure laboratory Telegram delivery to a verified private chat")
    parser.add_argument("--regional-telegram", action="store_true", help="start private regional Telegram enrollment")
    parser.add_argument("--regional-test-only", action="store_true",
                        help="send regional incident alerts only to administrator-authorized test recipients")
    parser.add_argument("--allow-regional-broadcasts", action="store_true",
                        help="permit an administrator to enable approved lab broadcasts")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--add-user", choices=["operator", "viewer"], help="provision a named account and exit")
    parser.add_argument("--state-dir", type=Path, help="private parent directory for local stores")
    parser.add_argument("--model", type=Path, help="Local ONNX model manifest")
    parser.add_argument("--policy", type=Path, help="Laboratory threat configuration")
    args = parser.parse_args()
    if args.model and args.demo:
        parser.error("Select either the real model or demo mode.")
    if bool(args.model) != bool(args.policy):
        parser.error("Supply both --model and --policy.")
    if args.telegram and not (args.demo or args.model):
        parser.error("Telegram requires --demo or a station model and policy.")
    if args.regional_telegram and args.demo:
        parser.error("Regional Telegram requires the named-account station.")
    if args.regional_test_only and (not args.regional_telegram or args.telegram or args.allow_regional_broadcasts):
        parser.error("Private regional testing requires --regional-telegram without legacy Telegram or broadcasts.")
    if args.allow_regional_broadcasts and not args.regional_telegram:
        parser.error("Lab broadcasts require --regional-telegram.")
    os.umask(0o077)
    host_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "WildlifeIntrusion"
    root = args.state_dir or host_root
    profile = ("demo-telegram" if args.telegram else "demo-open") if args.demo else "station"
    home = root.resolve() / profile
    sender, chat_id, regional_sender, bot = None, None, None, None
    bot_lock = nullcontext()
    try:
        check_tools()
        if args.telegram or args.regional_telegram:
            token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
                parser.error("Configure a valid TELEGRAM_BOT_TOKEN privately before enabling Telegram.")
        if args.regional_telegram:
            regional_sender = TelegramSender(token)
            bot = RegionalBot(home, token)
            bot_lock = exclusive_service(host_root / "polling" / bot.fingerprint)
        if args.telegram:
            sender = TelegramSender(token)
            if args.model:
                chat = os.environ.get("WILDLIFE_TELEGRAM_CHAT_ID", "").strip()
                if not re.fullmatch(r"[0-9]{1,16}", chat) or not 0 < int(chat) <= 2**52:
                    parser.error("Configure WILDLIFE_TELEGRAM_CHAT_ID as the verified positive private chat ID.")
                chat_id = int(chat)
        with bot_lock, exclusive_service(home):
            initialize(home)
            if profile == "demo-open" and args.add_user:
                parser.error("The local demo opens directly. Named accounts belong to the station or Telegram profile.")
            if profile != "demo-open":
                bootstrap(home)
            if args.add_user:
                add_user(home, args.add_user)
                return
            app = create_app(
                home,
                demo_mode=args.demo,
                sender=sender,
                model_manifest=args.model,
                policy_path=args.policy,
                telegram_chat_id=chat_id,
                regional_sender=regional_sender,
                allow_regional_broadcasts=args.allow_regional_broadcasts,
                regional_test_only=args.regional_test_only
            )
            if args.telegram:
                bind_private_chat(home, chat_id)
            recover(home)
            serve(app, args.port, bot)
    except (RuntimeError, ValueError, EOFError) as error:
        parser.exit(2, f"{error}\n")
    except subprocess.SubprocessError:
        parser.exit(2, "Could not prepare demo clips. Check FFmpeg with libx264 and private storage.\n")


if __name__ == "__main__":
    main()
