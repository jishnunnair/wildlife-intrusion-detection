"""Private-chat enrollment and a single long-polling Telegram client."""
import hashlib
import logging
import sqlite3
from threading import Event

import requests

from .regional import SELECTABLE_REGIONS, cancel_ineligible
from .store import DAY, database, now, uid

PAGE_SIZE = 8
MENU = ("🏠 Main menu", "menu")


class BotError(Exception):
    def __init__(self, code, delay=0):
        self.code, self.delay = code, delay


class RegionalBot:
    def __init__(self, home, token):
        self.home = home
        self.token = token
        self.fingerprint = hashlib.sha256(token.encode()).hexdigest()
        self.ready = Event()
        self.status = "Connecting to Telegram"

    def call(self, method, **data):
        try:
            response = requests.post(f"https://api.telegram.org/bot{self.token}/{method}", json=data,
                                     timeout=(4, 28 if method == "getUpdates" else 8), allow_redirects=False)
            payload = response.json()
            if response.ok and payload["ok"]:
                return payload.get("result")
            params = payload.get("parameters") or {}
            delay = params.get("retry_after", 0)
            raise BotError(payload.get("error_code", response.status_code),
                           delay if type(delay) is int and delay > 0 else 0)
        except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError):
            raise BotError(0) from None

    def prepare(self):
        with database(self.home) as db:
            changed = db.execute("""
                UPDATE regional_settings SET bot_fingerprint=?,update_offset=0,offset_updated_ms=0,
                    alerts=0,broadcasts=0,next_send_ms=0
                WHERE id=1 AND bot_fingerprint IS NOT ?
            """, (self.fingerprint, self.fingerprint)).rowcount
            if changed:
                db.execute("UPDATE subscriber SET blocked=1,test_recipient=0")
                cancel_ineligible(db)

    def poll(self, stopped):
        delay = 1
        setup = False
        while not stopped.is_set():
            try:
                if not setup:
                    self.call("setMyCommands", commands=[
                        {"command": "start", "description": "Open the WildGuard AI menu"},
                        {"command": "help", "description": "Get help with regions and alerts"},
                    ])
                    self.call("setChatMenuButton", menu_button={"type": "commands"})
                    setup = True
                with database(self.home) as db:
                    # Telegram may choose a random next update ID after a week of inactivity.
                    db.execute("UPDATE regional_settings SET update_offset=0 WHERE id=1 AND update_offset>0 "
                               "AND offset_updated_ms<?", (now() - 6 * DAY,))
                    offset = db.execute("SELECT update_offset FROM regional_settings WHERE id=1").fetchone()[0]
                updates = self.call("getUpdates", offset=offset, timeout=20, limit=25,
                                    allowed_updates=["message", "callback_query"])
                if not isinstance(updates, list):
                    raise BotError(0)
                if updates:
                    self.ready.clear()
                for update in sorted(updates, key=lambda value: value["update_id"]):
                    if stopped.is_set():
                        return
                    self.handle(update)
                if len(updates) < 25:
                    self.ready.set()
                    self.status = "Ready"
                else:
                    self.ready.clear()
                    self.status = "Processing pending Telegram updates"
                delay = 1
            except BotError as error:
                self.ready.clear()
                if error.code == 401:
                    self.status = "Invalid bot token (401)"
                elif error.code == 409:
                    self.status = "Polling conflict (409). Check for another poller or a configured webhook."
                elif error.code:
                    self.status = f"Telegram API error ({error.code}). Retrying."
                else:
                    self.status = "Telegram API unreachable or invalid response. Retrying."
                if error.code in (401, 409):
                    logging.error("Regional Telegram polling stopped. Bot API code %s.", error.code)
                    return
                stopped.wait(max(delay, error.delay))
                delay = min(60, delay * 2)
            except sqlite3.Error:
                self.ready.clear()
                self.status = "Private store unavailable. Retrying."
                logging.error("Regional Telegram polling could not access its store.")
                stopped.wait(delay)
                delay = min(60, delay * 2)

    def handle(self, update):
        update_id = update["update_id"]
        callback = update.get("callback_query")
        message = callback.get("message", {}) if callback else update.get("message", {})
        owner = callback.get("from", {}) if callback else message.get("from", {})
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        text = message.get("text", "")
        command = text.split(maxsplit=1)[0].split("@", 1)[0] if text else ""
        private = (chat.get("type") == "private" and type(chat_id) is int and 0 < chat_id <= 2**52
                   and chat_id == owner.get("id") and not owner.get("is_bot"))
        with database(self.home) as db:
            db.execute("BEGIN IMMEDIATE")
            offset = db.execute("SELECT update_offset FROM regional_settings WHERE id=1").fetchone()[0]
            if update_id < offset:
                return
            reply = None
            if private and (callback or command in ("/start", "/help")):
                action = callback.get("data", "") if callback else ("help" if command == "/help" else "menu")
                if command == "/start" and not callback:
                    db.execute("UPDATE subscriber SET blocked=0 WHERE chat_id=?", (chat_id,))
                if action == "consent":
                    db.execute("INSERT INTO subscriber(id,chat_id) VALUES(?,?) ON CONFLICT(chat_id) DO NOTHING",
                               (uid(), chat_id))
                subscriber = db.execute("SELECT * FROM subscriber WHERE chat_id=?", (chat_id,)).fetchone()
                reply = menu(db, subscriber, action)
            db.execute("UPDATE regional_settings SET update_offset=?,offset_updated_ms=? WHERE id=1",
                       (update_id + 1, now()))
        if not private:
            return
        if callback:
            try:
                self.call("answerCallbackQuery", callback_query_id=callback["id"])
            except BotError as error:
                if error.code != 400:
                    raise
        if reply:
            body, buttons = reply
            body = "WildGuard AI · " + body
            markup = {"inline_keyboard": [
                [{"text": title, "callback_data": action}] for title, action in buttons
            ]}
            if callback:
                try:
                    self.call("editMessageText", chat_id=chat_id, message_id=message["message_id"],
                              text=body, reply_markup=markup)
                    return
                except BotError as error:
                    if error.code == 400:
                        # Old or unchanged messages can be refreshed with /start.
                        return
                    raise
            self.call("sendMessage", chat_id=chat_id, text=body, reply_markup=markup)


def page(rows, number, prefix, button):
    buttons = [button(row) for row in rows[:PAGE_SIZE]]
    if number:
        buttons.append(("← Previous page", f"{prefix}{number - 1}"))
    if len(rows) > PAGE_SIZE:
        buttons.append(("Next page →", f"{prefix}{number + 1}"))
    return buttons


def consent_prompt():
    return ("Allow this bot to store your private Telegram chat ID and chosen regions and send you "
            "DEMO alerts and lab broadcasts? You can withdraw consent in Notification Settings.",
            [("I agree", "consent"), MENU])


def menu(db, subscriber, action):
    name, *arguments = action.split(":") if isinstance(action, str) else ("menu",)
    if not all(arg.isascii() and arg.isdecimal() and len(arg) <= 8 for arg in arguments):
        name, arguments = "menu", []
    args = [int(arg) for arg in arguments]
    if name == "help":
        return ("Choose Select Region to add an area. Open My Regions to remove an area. "
                "Use Notification Settings to enable or disable alerts or withdraw consent.", [MENU])
    if name == "about":
        return ("Wildlife Intrusion Detection · Laboratory prototype. DEMO messages request human review.", [MENU])
    if name == "menu":
        return "Wildlife Intrusion Detection", [
            ("📍 Select Region", "states:0"), ("🔔 My Regions", "subs:0"),
            ("⚙️ Notification Settings", "settings"), ("ℹ️ About System", "about"), ("🆘 Help", "help"),
        ]
    if subscriber is None:
        return consent_prompt()
    subscriber_id = subscriber["id"]
    if not subscriber["enabled"]:
        return "This registration is suspended. Contact the project administrator.", [MENU]
    if name == "settings":
        if subscriber["consent_ms"] is None:
            return "Consent is required to receive DEMO alerts and broadcasts.", [("Review consent", "states:0"), MENU]
        pause = ("Enable Alerts", "resume") if subscriber["paused"] else ("Disable Alerts", "pause")
        return (f"Notification settings\nRegistration reference: {subscriber_id}",
                [pause, ("Withdraw consent and remove all regions", "withdraw"), MENU])
    if name == "withdraw" and not args:
        return "Withdraw consent and remove all regions?", [("Confirm withdrawal", "revoke"), ("← Back", "settings")]
    if name == "revoke" and not args:
        db.execute("UPDATE subscriber SET consent_ms=NULL,paused=0,test_recipient=0 WHERE id=?", (subscriber_id,))
        db.execute("DELETE FROM subscription WHERE subscriber_id=?", (subscriber_id,))
        cancel_ineligible(db, subscriber_id)
        return "Consent withdrawn. Your selected regions were removed.", [MENU]
    if name == "consent" and not args:
        db.execute("UPDATE subscriber SET consent_ms=COALESCE(consent_ms,?) WHERE id=?", (now(), subscriber_id))
    elif subscriber["consent_ms"] is None:
        return consent_prompt()
    if name in ("consent", "states") or (name == "districts" and len(args) < 2):
        number = args[0] if name == "states" and len(args) == 1 else 0
        rows = db.execute("SELECT DISTINCT state_id,state_name FROM (" + SELECTABLE_REGIONS +
                          ") ORDER BY state_name LIMIT ? OFFSET ?", (PAGE_SIZE + 1, number * PAGE_SIZE)).fetchall()
        buttons = page(rows, number, "states:", lambda r: (r["state_name"], f"districts:{r['state_id']}:0"))
        return "Select a state or union territory" if rows else "No states on this page.", [*buttons, MENU]
    if name == "districts" and len(args) == 2:
        state, number = args
        rows = db.execute("SELECT DISTINCT district_id,district_name FROM (" + SELECTABLE_REGIONS +
                          ") WHERE state_id=? ORDER BY district_name LIMIT ? OFFSET ?",
                          (state, PAGE_SIZE + 1, number * PAGE_SIZE)).fetchall()
        buttons = page(rows, number, f"districts:{state}:",
                       lambda r: (r["district_name"], f"regions:{r['district_id']}:0"))
        return "Select a district" if rows else "No districts on this page.", [*buttons, ("← States", "states:0"), MENU]
    if name == "regions" and len(args) == 2:
        district_id, number = args
        rows = db.execute(SELECTABLE_REGIONS + " AND r.district_id=? ORDER BY r.name,r.id LIMIT ? OFFSET ?",
                          (district_id, PAGE_SIZE + 1, number * PAGE_SIZE)).fetchall()
        buttons = page(rows, number, f"regions:{district_id}:", lambda r: (r["name"], f"region:{r['id']}"))
        parent = db.execute("SELECT o.state_id FROM district d JOIN official_district o ON o.id=d.official_id "
                            "WHERE d.id=?", (district_id,)).fetchone()
        back = ("← Districts", f"districts:{parent[0]}:0") if parent else ("← States", "states:0")
        return ("Select a region" if rows else "No regions on this page.",
                [*buttons, back, MENU])
    if name in ("region", "join") and len(args) == 1:
        region = db.execute(SELECTABLE_REGIONS + " AND r.id=?", args).fetchone()
        if region is None:
            return "This region is unavailable.", [("← States", "states:0"), MENU]
        back = ("← Regions", f"regions:{region['district_id']}:0")
        label = f"{region['state_name']} / {region['district_name']} / {region['name']}"
        if name == "region":
            return f"Add {label} to My Regions?", [("Confirm region", f"join:{region['id']}"), back, MENU]
        db.execute("INSERT OR IGNORE INTO subscription VALUES(?,?)", (subscriber_id, region["id"]))
        return f"Added {label} to My Regions.", [("🔔 My Regions", "subs:0"), back, MENU]
    if name == "leave" and len(args) == 1:
        db.execute("DELETE FROM subscription WHERE subscriber_id=? AND region_id=?", (subscriber_id, args[0]))
        cancel_ineligible(db, subscriber_id)
        return "Region removed.", [("← My Regions", "subs:0"), MENU]
    if name == "subs":
        number = args[0] if len(args) == 1 else 0
        rows = db.execute("""
            SELECT r.id,r.name,d.name AS district_name,coalesce(s.name,'State unverified') AS state_name FROM subscription sub JOIN region r ON r.id=sub.region_id
            JOIN district d ON d.id=r.district_id LEFT JOIN official_district o ON o.id=d.official_id
            LEFT JOIN indian_state s ON s.id=o.state_id WHERE sub.subscriber_id=? ORDER BY s.name,d.name,r.name,r.id LIMIT ? OFFSET ?
        """, (subscriber_id, PAGE_SIZE + 1, number * PAGE_SIZE)).fetchall()
        buttons = page(rows, number, "subs:", lambda r: (
            f"Remove {r['state_name']} / {r['district_name']} / {r['name']}", f"leave:{r['id']}"
        ))
        return "My Regions" if rows else "No selected regions on this page.", [*buttons, MENU]
    if name in ("pause", "resume") and not args:
        db.execute("UPDATE subscriber SET paused=? WHERE id=?", (name == "pause", subscriber_id))
        cancel_ineligible(db, subscriber_id)
        return ("Alerts disabled." if name == "pause" else "Alerts enabled.",
                [("← Settings", "settings"), MENU])
    return "Open the menu to continue.", [MENU]
