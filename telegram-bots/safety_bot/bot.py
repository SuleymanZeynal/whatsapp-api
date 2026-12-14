"""
🛡 "Evə çatdım" — təhlükəsizlik botu
-----------------------------------
• Yola çıxanda vaxt seçirsən (məs: 25 dəq) və canlı lokasiyanı paylaşırsan
• Vaxtında "✅ Çatdım" basmasan və ya uzun müddət tərpənməsən, bot əvvəl səndən soruşur,
  cavab olmasa kontaktlarına (ailə, dost) son lokasiyanla birlikdə xəbər verir
• 🆘 SOS — dərhal həyəcan
• 🤫 Gizli SOS sözü — bot adi cavab verir, amma kontaktlara gizlicə həyəcan göndərir
• Ev ünvanı təyin edilibsə, evə çatanda səfər özü bitir
• Həyəcan zamanı kontaktlar keçilən yolu xəritədə görür (🟢 başlanğıc → 🔴 son yer)

Kontaktlar dəvət linki ilə qoşulur (Telegram botu yalnız onu başlatmış adama yaza bilir).

İşə salmaq:
    export SAFETY_BOT_TOKEN="BotFather-dan alınan token"
    python -m safety_bot.bot
"""

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from shared.db import get_config, log_error, make_error_handler, make_logger, run_bot
from shared.outgoing import build_application, private_outgoing
from safety_bot import route_map, store

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
# httpx hər sorğunun URL-ini yazır, URL-də isə bot token-i var — loga düşməsin
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("safety_bot")

BOT_NAME = "safety_bot"
TICK_SECONDS = 15            # vaxtı keçmiş səfərləri yoxlama tezliyi
STILL_SECONDS = 15 * 60      # bu qədər tərpənməsə soruşulur
STILL_RADIUS_M = 60          # bundan az yerdəyişmə "tərpənmir" sayılır
HOME_ARRIVE_M = 150          # evə bu qədər yaxınlaşanda səfər özü bitir
HOME_LEAVE_M = 300           # evdən bu qədər uzaqlaşandan sonra "evə çatma" yoxlanılır
FORWARD_EVERY = 120          # həyəcan zamanı kontaktlara yeni lokasiya göndərmə tezliyi
MAP_EVERY = 600              # həyəcan zamanı yenilənmiş marşrut xəritəsi göndərmə tezliyi
ROUTE_MAPS = os.environ.get("SAFETY_ROUTE_MAP", "1") != "0"
ROUTE_LABEL = "🗺 Marşrut xəritəsi (məxfi — panelə yazılmır)"
EXTEND_MINUTES = 10
MAX_MINUTES = 12 * 60
GRACE_OPTIONS = (3, 5, 10, 15)
# Azərbaycan vaxtı (UTC+4, yay/qış vaxtı yoxdur)
TZ = timezone(timedelta(hours=float(os.environ.get("SAFETY_TZ_OFFSET", "4"))))
EMERGENCY = "112"

B_GO = "🚶 I'm heading out"
B_SOS = "🆘 SOS"
B_CONTACTS = "👥 Contacts"
B_SETTINGS = "⚙️ Settings"
B_ARRIVED = "✅ I've arrived"
B_EXTEND = f"⏱ +{EXTEND_MINUTES} min"
B_CANCEL = "❌ Cancel"
B_LOCATION = "📍 Send my location"
B_OK = "✅ I'm OK"
B_BACK = "↩️ Back"
# Köhnə (azərbaycanca) klaviaturası hələ ekranda qalan istifadəçilər üçün
LEGACY_BUTTONS = {
    "🚶 Yola çıxıram": B_GO, "👥 Kontaktlar": B_CONTACTS, "⚙️ Tənzimləmələr": B_SETTINGS,
    "✅ Çatdım": B_ARRIVED, f"⏱ +{EXTEND_MINUTES} dəq": B_EXTEND, "❌ Ləğv et": B_CANCEL,
    "✅ Mən yaxşıyam": B_OK, "↩️ Geri": B_BACK,
}
BUTTONS = {B_GO, B_SOS, B_CONTACTS, B_SETTINGS, B_ARRIVED, B_EXTEND, B_CANCEL, B_LOCATION, B_OK, B_BACK,
           *LEGACY_BUTTONS}

MAIN_KB = ReplyKeyboardMarkup([[B_GO, B_SOS], [B_CONTACTS, B_SETTINGS]], resize_keyboard=True, is_persistent=True)
TRIP_KB = ReplyKeyboardMarkup(
    [[B_ARRIVED, B_EXTEND], [KeyboardButton(B_LOCATION, request_location=True)], [B_SOS, B_CANCEL]],
    resize_keyboard=True, is_persistent=True,
)
ALARM_KB = ReplyKeyboardMarkup(
    [[KeyboardButton(B_LOCATION, request_location=True)], [B_OK]], resize_keyboard=True, is_persistent=True
)
HOME_KB = ReplyKeyboardMarkup(
    [[KeyboardButton("📍 Send my current location", request_location=True)], [B_BACK]], resize_keyboard=True
)

HELP_TEXT = (
    "🛡 How I work:\n\n"
    f"1️⃣ {B_CONTACTS} — add family or friends (they need to open the invite link)\n"
    f"2️⃣ {B_GO} — choose how long it will take you and share your live location\n"
    f"3️⃣ When you get there, tap «{B_ARRIVED}»\n\n"
    "⏰ If you don't arrive on time, I ask you first. If you don't answer, I alert your contacts "
    "with your last location.\n"
    "🧍 I also check on you if you stay in one place for a long time.\n"
    "🆘 SOS — alerts your contacts immediately.\n"
    "🤫 Secret SOS word — call for help silently, even when someone is looking at your phone "
    f"({B_SETTINGS}).\n"
    "🏠 If you set your home, the trip ends automatically when you get home.\n\n"
    f"⚠️ This bot is not an emergency service. If you are in real danger, call {EMERGENCY}."
)


def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return os.environ.get("SAFETY_BOT_TOKEN") or get_config("safety_bot_token")


# ---------------------------------------------------------------------------
# Köməkçilər
# ---------------------------------------------------------------------------
def hm(ts) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%H:%M")


def ago(ts) -> str:
    sec = max(0, time.time() - ts)
    if sec < 60:
        return "just now"
    if sec < 3600:
        return f"{int(sec // 60)} min ago"
    return f"{int(sec // 3600)} h ago"


def az_lower(text: str) -> str:
    """Azərbaycan dilinə uyğun kiçik hərf: I -> ı, İ -> i (adi lower() "ALDIM"-ı "aldim" edir)."""
    return (text or "").replace("I", "ı").replace("İ", "i").lower()


def normalize(text: str) -> str:
    return " ".join(az_lower(text).split()).strip(".!?,;: ")


def parse_minutes(text: str):
    """'25', '25 min', '1 hour', '1.5 h' (həm də '25 dəq', '1 saat') -> dəqiqə (tanınmasa None)."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(d(?:ə|e)q\w*|min\w*|saat|hours?|hrs?|s|h)?\s*", az_lower(text))
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    if m.group(2) in ("saat", "s", "h", "hour", "hours", "hr", "hrs"):
        value *= 60
    minutes = round(value)
    return minutes if 1 <= minutes <= MAX_MINUTES else None


def keyboard_for(trip):
    if trip and not trip["silent"]:
        return ALARM_KB if trip["status"] == "alarm" else TRIP_KB
    return MAIN_KB


def visible_trip(user_id: int):
    """İstifadəçinin gördüyü səfər. Gizli SOS-dan sonrakı həyəcan ona göstərilmir."""
    trip = store.active_trip(user_id)
    return trip if trip and not trip["silent"] else None


def name_of(user_id: int) -> str:
    return store.display_name(store.get_user(user_id))


def contact_buttons(owner_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🗺 Route and last location", callback_data=f"c:where:{owner_id}")],
        [InlineKeyboardButton("✅ I reached them, they're safe", callback_data=f"c:safe:{owner_id}")],
    ])


async def notify_contacts(bot, owner_id: int, text: str, *, location=None, buttons=None,
                          quiet=False, skip=None):
    """Bütün kontaktlara yazır. (çatdırılanlar, çatdırılmayanlar) adlarını qaytarır."""
    delivered, failed = [], []
    for contact in store.contacts(owner_id):
        cid = contact["user_id"]
        if cid == skip:
            continue
        try:
            await bot.send_message(cid, text, reply_markup=buttons, disable_notification=quiet)
            if location:
                await bot.send_location(cid, *location, disable_notification=True)
            delivered.append(store.display_name(contact))
        except Exception as exc:  # noqa: BLE001 — bir kontakt alınmasa digərlərinə yazmağa davam
            failed.append(store.display_name(contact))
            logger.warning("Kontakta yazmaq alınmadı (%s): %s", cid, exc)
    return delivered, failed


# Xəritə çəkmək bir neçə saniyə çəkir — fonda göndərilir ki, digər mesajlar gecikməsin
_background: set = set()


def spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def wait_background() -> None:
    while _background:
        await asyncio.gather(*list(_background), return_exceptions=True)


def route_caption(trip: dict, pts: list) -> str:
    name = name_of(trip["user_id"])
    seen = trip.get("last_loc_at") or pts[-1]["ts"]
    if len(pts) == 1:
        return f"🗺 {name} — last location\n🔴 {hm(seen)} ({ago(seen)})"
    km = store.route_length_m(pts) / 1000
    return (f"🗺 {name} — route travelled\n"
            f"🟢 Start: {hm(pts[0]['ts'])}\n"
            f"🔴 Last location: {hm(seen)} ({ago(seen)})\n"
            f"📏 {km:.1f} km")


async def send_route(bot, trip: dict, targets=None, quiet=False) -> bool:
    """Keçilən yolun xəritəsini kontaktlara (və ya `targets`-ə) göndərir. Alınmasa False."""
    pts = store.points(trip["id"])
    if not ROUTE_MAPS or not pts:
        return False
    try:
        image = await asyncio.to_thread(route_map.render, [(p["lat"], p["lon"]) for p in pts])
    except Exception:  # noqa: BLE001 — xəritə olmasa da lokasiya artıq göndərilib
        logger.exception("Marşrut xəritəsi çəkilmədi")
        image = None
    if image is None:
        log_error(BOT_NAME, "Marşrut xəritəsi çəkilmədi — xəritə serveri cavab vermədi. "
                            "Kontaktlara yalnız lokasiya göndərildi.",
                  level="warning", context="Marşrut xəritəsi")
        return False
    caption = route_caption(trip, pts)
    if targets is None:
        targets = [c["user_id"] for c in store.contacts(trip["user_id"])]
    photo = image
    with private_outgoing(ROUTE_LABEL):  # xəritə yeri göstərir — panelə yazılmasın
        for cid in targets:
            try:
                sent = await bot.send_photo(cid, photo, caption=caption, disable_notification=quiet)
                photo = sent.photo[-1].file_id  # digər kontaktlara yenidən yükləmədən
            except Exception as exc:  # noqa: BLE001
                logger.warning("Xəritəni göndərmək alınmadı (%s): %s", cid, exc)
    store.update_trip(trip["id"], last_map=time.time())
    return True


async def tell_user(bot, user_id: int, text: str, **kwargs) -> None:
    try:
        await bot.send_message(user_id, text, **kwargs)
    except Exception as exc:  # noqa: BLE001 — istifadəçi botu bloklaya bilər; həyəcan yenə də işləməlidir
        logger.warning("İstifadəçiyə yazmaq alınmadı (%s): %s", user_id, exc)


# ---------------------------------------------------------------------------
# Səfər məntiqi
# ---------------------------------------------------------------------------
async def begin_trip(bot, user_id: int, minutes: int) -> None:
    old = store.active_trip(user_id)
    if old:  # gizli SOS-dan qalmış həyəcan — yeni səfərlə bağlanır, kontaktlar xəbərdar olur
        store.end_trip(old["id"])
        if old["silent"]:
            await notify_contacts(
                bot, user_id,
                f"ℹ️ {name_of(user_id)} started a new trip in the bot. Please make sure you have "
                "reached them after the secret SOS.",
            )
    trip = store.start_trip(user_id, minutes)
    prof = store.get_user(user_id)
    if prof.get("notify_trip"):
        await notify_contacts(
            bot, user_id,
            f"🚶 {name_of(user_id)} is heading out. Expected arrival: {hm(trip['deadline'])}. "
            "I'll let you know when they arrive.",
            quiet=True,
        )
    home = "\n🏠 The trip will end automatically when you get home." if prof.get("home_lat") is not None else ""
    await tell_user(
        bot, user_id,
        f"✅ Trip started!\n⏰ Arrive by: {hm(trip['deadline'])} ({minutes} min){home}\n\n"
        "📍 Now share your live location:\n"
        "📎 → Location → «Share My Live Location» (1 hour or 8 hours).\n"
        "It's optional, but if something happens your loved ones will know where to look for you.\n\n"
        f"When you get there, tap «{B_ARRIVED}».",
        reply_markup=TRIP_KB,
    )


async def warn(bot, trip: dict, reason: str) -> None:
    """Vaxt bitdi və ya tərpənmir — əvvəlcə istifadəçinin özündən soruşulur."""
    store.update_trip(trip["id"], status="warned", warned_at=time.time(), reason=reason)
    grace = store.get_user(trip["user_id"]).get("grace_min") or 5
    tail = f"\n\nIf you don't answer within {grace} minutes, I'll alert your contacts."
    if reason == "still":
        minutes = int((time.time() - trip["moved_at"]) // 60)
        text = (f"🤔 You haven't moved for {minutes} minutes (or your live location stopped). "
                "Is everything OK?" + tail)
        rows = [[InlineKeyboardButton("👍 I'm fine, carrying on", callback_data="fine")]]
    else:
        text = f"⏰ Your arrival time ({hm(trip['deadline'])}) has passed. Is everything OK?" + tail
        rows = [[InlineKeyboardButton(f"⏱ I need {EXTEND_MINUTES} more minutes", callback_data="ext")]]
    rows.insert(0, [InlineKeyboardButton(B_ARRIVED, callback_data="fin")])
    rows.append([InlineKeyboardButton("🆘 I need help", callback_data="sos")])
    await tell_user(bot, trip["user_id"], text, reply_markup=InlineKeyboardMarkup(rows))


def _alert_text(name: str, trip: dict, reason: str) -> str:
    if reason == "sos":
        head = f"🆘 {name} pressed the SOS button — they may need help!"
    elif reason == "duress":
        head = (f"🚨 {name} sent a SECRET SOS signal!\n\n"
                "They may be in a situation where they can't talk openly. Think before calling — "
                "texting may be safer.")
    elif reason == "still":
        minutes = int((time.time() - trip["moved_at"]) // 60)
        head = (f"🚨 {name} hasn't moved for {minutes} minutes and isn't responding!\n\n"
                f"🚶 Set off at: {hm(trip['started'])}")
    else:
        head = (f"🚨 {name} didn't arrive on time and isn't responding!\n\n"
                f"🚶 Set off at: {hm(trip['started'])}\n⏰ Was due at: {hm(trip['deadline'])}")
    if trip.get("last_lat") is not None:
        place = f"📍 Last location: {ago(trip['last_loc_at'])} (below)"
        if ROUTE_MAPS and len(store.points(trip["id"])) > 1:
            place += "\n🗺 A map of the route is being sent too."
    else:
        place = "📍 Location unknown — they didn't share it. I'll send it as soon as it arrives."
    return f"{head}\n\n{place}\n\nIf there is danger, call {EMERGENCY}."


async def raise_alarm(bot, user_id: int, reason: str, trip=None, silent=False) -> None:
    """Kontaktlara həyəcan göndərir."""
    now = time.time()
    trip = trip or store.active_trip(user_id)
    fields = dict(status="alarm", reason=reason, alarm_at=now, silent=int(silent), last_forward=now)
    if trip:
        trip = store.update_trip(trip["id"], **fields)
    else:
        trip = store.start_trip(user_id, 0, **fields)
    location = (trip["last_lat"], trip["last_lon"]) if trip["last_lat"] is not None else None
    delivered, failed = await notify_contacts(
        bot, user_id, _alert_text(name_of(user_id), trip, reason),
        location=location, buttons=contact_buttons(user_id),
    )
    if failed or not delivered:  # panelin "Xətalar" səhifəsində görünsün
        log_error(
            BOT_NAME,
            f"Həyəcan ({reason}) {len(failed)} kontakta çatmadı"
            + (f", {len(delivered)} kontakta çatdı" if delivered else " — heç kimə çatdırılmadı"),
            level="warning" if delivered else "error",
            user=SimpleNamespace(id=user_id, username=name_of(user_id)),
            context="Həyəcan siqnalı",
        )
    if delivered:
        spawn(send_route(bot, trip))
    if silent:
        return
    if delivered:
        text = f"🚨 I alerted your contacts: {', '.join(delivered)}."
    else:
        text = "⚠️ I couldn't alert any of your contacts!"
        if not failed:
            text += f" You have no contacts ({B_CONTACTS})."
    if failed:
        text += f"\n⚠️ Not delivered: {', '.join(failed)} (blocked or deleted the bot)."
    text += (f"\n\nIf you are in danger, call {EMERGENCY} right now.\n"
             f"📍 Send your location so they can find you. If you're OK, tap «{B_OK}».")
    await tell_user(bot, user_id, text, reply_markup=ALARM_KB)


async def resolve_alarm(bot, trip: dict, by_contact=None, keep_going=False) -> None:
    """Həyəcanı dayandırır və kontaktlara xəbər verir."""
    owner = trip["user_id"]
    name = name_of(owner)
    if keep_going:
        now = time.time()
        store.update_trip(trip["id"], status="active", reason=None, alarm_at=None, warned_at=None,
                          deadline=now + EXTEND_MINUTES * 60, moved_at=now)
        text = f"✅ {name} responded — they're fine and carrying on."
    else:
        store.end_trip(trip["id"])
        text = (f"✅ {name_of(by_contact)} reached {name} — they're safe."
                if by_contact else f"✅ {name} is safe — they confirmed it themselves.")
    await notify_contacts(bot, owner, text, skip=by_contact)
    if by_contact and not trip["silent"]:
        await tell_user(bot, owner, f"✅ {name_of(by_contact)} stopped the alert.", reply_markup=MAIN_KB)


async def finish(bot, user_id: int, how: str = "arrived") -> None:
    trip = visible_trip(user_id)
    if not trip:
        await tell_user(bot, user_id, "You have no active trip right now.", reply_markup=MAIN_KB)
        return
    if trip["status"] == "alarm":
        await resolve_alarm(bot, trip)
        await tell_user(bot, user_id, "✅ Thank goodness! I told your contacts you're OK.", reply_markup=MAIN_KB)
        return
    store.end_trip(trip["id"], "cancelled" if how == "cancel" else "done")
    notify = store.get_user(user_id).get("notify_trip")
    if how == "cancel":
        if notify:
            await notify_contacts(bot, user_id, f"ℹ️ {name_of(user_id)} cancelled the trip.", quiet=True)
        await tell_user(bot, user_id, "Trip cancelled.", reply_markup=MAIN_KB)
        return
    where = " home" if how == "home" else ""
    if notify:
        await notify_contacts(bot, user_id, f"✅ {name_of(user_id)} arrived{where} safely ({hm(time.time())}).",
                              quiet=True)
    text = ("🏠 You're home — the trip ended automatically. ✅" if how == "home"
            else "✅ Well done, you arrived safely! Trip ended.")
    if trip["live"]:
        text += "\nYou can stop sharing your live location now."
    await tell_user(bot, user_id, text, reply_markup=MAIN_KB)


async def extend(bot, user_id: int) -> None:
    trip = visible_trip(user_id)
    if not trip:
        await tell_user(bot, user_id, "You have no active trip right now.", reply_markup=MAIN_KB)
        return
    if trip["status"] == "alarm":
        await resolve_alarm(bot, trip, keep_going=True)
    else:
        now = time.time()
        store.update_trip(trip["id"], status="active", warned_at=None, moved_at=now,
                          deadline=max(trip["deadline"], now) + EXTEND_MINUTES * 60)
    trip = store.get_trip(trip["id"])
    await tell_user(bot, user_id, f"⏱ Time extended. New arrival time: {hm(trip['deadline'])}",
                    reply_markup=TRIP_KB)


async def sos(bot, user_id: int) -> None:
    trip = store.active_trip(user_id)
    if trip and trip["status"] == "alarm" and not trip["silent"] and time.time() - trip["alarm_at"] < 30:
        await tell_user(bot, user_id, "🆘 Your contacts have already been alerted. Send your location.",
                        reply_markup=ALARM_KB)
        return
    await raise_alarm(bot, user_id, "sos", trip=trip)


async def duress(bot, user_id: int) -> None:
    """Gizli SOS sözü: istifadəçiyə adi cavab, kontaktlara həyəcan."""
    await tell_user(bot, user_id, "✅ OK, noted.", reply_markup=MAIN_KB)
    await raise_alarm(bot, user_id, "duress", silent=True)


# ---------------------------------------------------------------------------
# Komandalar və düymələr
# ---------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    store.touch_user(user)
    payload = context.args[0] if context.args else ""
    if payload.startswith("c_"):
        await show_invite(update, payload[2:])
        return
    await update.message.reply_text(
        f"🛡 Hi, {user.first_name}! I'm the «Home Safe» bot.\n"
        "When you're heading home at night, taking a taxi or travelling alone, I keep an eye on you "
        "so your loved ones can relax.\n\n" + HELP_TEXT,
        reply_markup=keyboard_for(visible_trip(user.id)),
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, reply_markup=keyboard_for(visible_trip(update.effective_user.id)))


async def cmd_go(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    trip = visible_trip(uid)
    if trip:
        state = "🚨 Alert is active" if trip["status"] == "alarm" else f"⏰ Arrive by: {hm(trip['deadline'])}"
        await update.message.reply_text(f"You already have an active trip.\n{state}", reply_markup=keyboard_for(trip))
        return
    warning = ""
    if not store.contacts(uid):
        warning = (f"⚠️ You don't have any contacts yet — there's nobody for me to alert if something happens. "
                   f"Add someone in «{B_CONTACTS}» first.\n\n")
    options = (10, 15, 20, 30, 45, 60, 90, 120)
    rows = [[InlineKeyboardButton(f"{m} min", callback_data=f"go:{m}") for m in options[i:i + 4]]
            for i in (0, 4)]
    context.user_data["await"] = "minutes"
    await update.message.reply_text(
        warning + "⏰ How long will it take you to get there?\nPick one or type the minutes (e.g. 25 or 1.5 hours).",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def cmd_arrived(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await finish(context.bot, update.effective_user.id)


async def cmd_sos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await sos(context.bot, update.effective_user.id)


# ---- kontaktlar ----
def contacts_view(user_id: int):
    mine = store.contacts(user_id)
    guarding = store.protecting(user_id)
    lines = [f"👥 Your safety contacts ({len(mine)}/{store.MAX_CONTACTS}):"]
    lines += [f"{i}. {store.display_name(c)}" for i, c in enumerate(mine, 1)] or ["Nobody yet."]
    lines.append("\nWhen something is wrong (you don't arrive on time, you press SOS) I alert these people "
                 "with your last location. Contacts can only see you during an alert.")
    if guarding:
        lines.append("\n🛡 You are a contact for: " + ", ".join(store.display_name(g) for g in guarding))
    rows = [[InlineKeyboardButton(f"❌ Remove {store.display_name(c)}", callback_data=f"rm:{c['user_id']}")]
            for c in mine]
    if len(mine) < store.MAX_CONTACTS:
        rows.append([InlineKeyboardButton("➕ Add a contact", callback_data="inv")])
    rows += [[InlineKeyboardButton(f"🚪 Stop being {store.display_name(g)}'s contact",
                                   callback_data=f"leave:{g['user_id']}")] for g in guarding]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def cmd_contacts(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text, markup = contacts_view(update.effective_user.id)
    await update.message.reply_text(text, reply_markup=markup)


async def show_invite(update: Update, code: str) -> None:
    me = update.effective_user
    owner = store.invite_owner(code)
    kb = keyboard_for(visible_trip(me.id))
    if owner is None:
        await update.message.reply_text(
            "❌ This invite link is invalid or has expired. Ask your friend for a new one.", reply_markup=kb)
    elif owner == me.id:
        await update.message.reply_text(
            "This is your own invite link 🙂 Send it to the person you want as a contact.", reply_markup=kb)
    elif store.is_contact(owner, me.id):
        await update.message.reply_text(f"You are already {name_of(owner)}'s contact ✅", reply_markup=kb)
    else:
        name = name_of(owner)
        await update.message.reply_text(
            f"🛡 {name} wants to add you as a safety contact.\n\n"
            f"What this means: if {name} sets off and doesn't arrive on time, doesn't respond or presses SOS, "
            "I'll alert you with their last location. At other times you can't see where they are.\n\n"
            "Do you accept?",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ I accept", callback_data=f"iy:{code}"),
                InlineKeyboardButton("❌ No", callback_data=f"in:{code}"),
            ]]),
        )


# ---- tənzimləmələr ----
def settings_view(user_id: int):
    prof = store.get_user(user_id)
    home = prof.get("home_lat") is not None
    word = bool(prof.get("duress_word"))
    notify = bool(prof.get("notify_trip"))
    grace = prof.get("grace_min") or 5
    text = (
        "⚙️ Settings\n\n"
        f"🏠 Home: {'✅ set' if home else '— not set'}\n"
        "The trip ends automatically when you get home.\n\n"
        f"🤫 Secret SOS word: {'✅ set' if word else '— not set'}\n"
        "If you're in danger and send this word to the bot, it replies normally («✅ OK, noted»), "
        "but secretly alerts your contacts. The person next to you won't notice a thing.\n\n"
        f"🔔 Notify contacts when I set off and arrive: {'on' if notify else 'off'}\n"
        f"⏳ Wait for your reply after time is up: {grace} min"
    )
    rows = [
        [InlineKeyboardButton("🏠 Update home" if home else "🏠 Set home", callback_data="s:home")]
        + ([InlineKeyboardButton("🗑 Remove home", callback_data="s:homedel")] if home else []),
        [InlineKeyboardButton("🤫 Change word" if word else "🤫 Set secret word", callback_data="s:word")]
        + ([InlineKeyboardButton("🗑 Remove word", callback_data="s:worddel")] if word else []),
        [InlineKeyboardButton(f"🔔 Notifications: {'on' if notify else 'off'}", callback_data="s:notify")],
        [InlineKeyboardButton(f"⏳ Wait time: {grace} min", callback_data="s:grace")],
    ]
    return text, InlineKeyboardMarkup(rows)


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text, markup = settings_view(update.effective_user.id)
    await update.message.reply_text(text, reply_markup=markup)


async def save_duress_word(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text
    word = normalize(raw)
    kb = keyboard_for(visible_trip(update.effective_user.id))
    if len(word) < 3 or len(word) > 40 or raw.strip() in BUTTONS or word.startswith("/"):
        await update.message.reply_text("The word must be 3–40 characters and can't be a button name. Try again:")
        context.user_data["await"] = "word"
        return
    store.update_user(update.effective_user.id, duress_word=word)
    try:  # telefona baxan kimsə sözü görməsin
        await update.message.delete()
    except Exception:  # noqa: BLE001
        pass
    await update.message.reply_text(
        "✅ Secret word saved (I deleted your message). Don't tell anyone.\n"
        "If you're ever in danger, just send this word to the bot.",
        reply_markup=kb,
    )


# ---- mətn və lokasiya ----
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    store.touch_user(user)
    text = update.message.text.strip()
    word = store.get_user(user.id).get("duress_word")
    if word and normalize(text) == word:
        context.user_data.pop("await", None)
        await duress(context.bot, user.id)
        return

    routes = {
        B_GO: cmd_go, B_SOS: cmd_sos, B_CONTACTS: cmd_contacts, B_SETTINGS: cmd_settings,
        B_ARRIVED: cmd_arrived, B_OK: cmd_arrived,
    }
    waiting = context.user_data.pop("await", None)
    text = LEGACY_BUTTONS.get(text, text)
    if text in routes:
        await routes[text](update, context)
    elif text == B_EXTEND:
        await extend(context.bot, user.id)
    elif text == B_CANCEL:
        await finish(context.bot, user.id, "cancel")
    elif text == B_BACK:
        await update.message.reply_text("OK.", reply_markup=keyboard_for(visible_trip(user.id)))
    elif waiting == "word":
        await save_duress_word(update, context)
    elif waiting == "minutes" and parse_minutes(text):
        await begin_trip(context.bot, user.id, parse_minutes(text))
    elif waiting == "minutes":
        context.user_data["await"] = "minutes"
        await update.message.reply_text(f"Type the minutes as a number (1–{MAX_MINUTES}), e.g. 25")
    else:
        await update.message.reply_text(
            "Use the buttons below 👇 (/help — how it works)",
            reply_markup=keyboard_for(visible_trip(user.id)),
        )


async def on_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Lokasiya həm adi mesajla, həm də canlı lokasiya yeniləməsi (redaktə) kimi gəlir."""
    msg = update.effective_message
    loc = msg.location
    user = update.effective_user
    uid = user.id
    bot = context.bot
    is_update = update.edited_message is not None
    if not is_update:
        store.touch_user(user)

    if not is_update and context.user_data.get("await") == "home":
        context.user_data.pop("await")
        store.update_user(uid, home_lat=loc.latitude, home_lon=loc.longitude)
        await tell_user(bot, uid, "🏠 Home saved. During a trip, the trip will end automatically when you get home.",
                        reply_markup=keyboard_for(visible_trip(uid)))
        return

    trip = store.active_trip(uid)
    if not trip:
        if not is_update:
            await tell_user(bot, uid, f"📍 Location received, but you have no active trip. Tap «{B_GO}».",
                            reply_markup=MAIN_KB)
        return

    now = time.time()
    first = trip["last_loc_at"] is None
    store.add_point(trip["id"], loc.latitude, loc.longitude)
    fields = {"last_lat": loc.latitude, "last_lon": loc.longitude, "last_loc_at": now}
    if loc.live_period:
        fields["live"] = 1
    if trip["anchor_lat"] is None or store.distance_m(
            trip["anchor_lat"], trip["anchor_lon"], loc.latitude, loc.longitude) > STILL_RADIUS_M:
        fields.update(anchor_lat=loc.latitude, anchor_lon=loc.longitude, moved_at=now)

    prof = store.get_user(uid)
    if prof.get("home_lat") is not None and trip["status"] in ("active", "warned") and not trip["silent"]:
        dist = store.distance_m(prof["home_lat"], prof["home_lon"], loc.latitude, loc.longitude)
        if dist > HOME_LEAVE_M:
            fields["left_home"] = 1
        elif dist <= HOME_ARRIVE_M and trip["left_home"]:
            store.update_trip(trip["id"], **fields)
            await finish(bot, uid, "home")
            return
    trip = store.update_trip(trip["id"], **fields)

    # Həyəcanda: özü göndərdiyi lokasiya dərhal, canlı yeniləmələr 2 dəqiqədə bir kontaktlara gedir
    if trip["status"] == "alarm" and (first or not is_update or now - (trip["last_forward"] or 0) >= FORWARD_EVERY):
        store.update_trip(trip["id"], last_forward=now)
        await notify_contacts(bot, uid, f"📍 {name_of(uid)} — new location ({hm(now)}):",
                              location=(loc.latitude, loc.longitude), quiet=not first)
        if now - (trip["last_map"] or trip["alarm_at"] or now) >= MAP_EVERY:
            store.update_trip(trip["id"], last_map=now)  # təkrar başlamasın deyə dərhal
            spawn(send_route(bot, trip, quiet=True))

    if is_update:
        return
    if trip["silent"]:
        await tell_user(bot, uid, "📍 Location received.", reply_markup=MAIN_KB)
    elif trip["status"] == "alarm":
        await tell_user(bot, uid, "📍 Location sent to your contacts.", reply_markup=ALARM_KB)
    elif first and loc.live_period:
        await tell_user(bot, uid, "📍 Live location received — tracking is on ✅", reply_markup=TRIP_KB)
    elif first:
        await tell_user(bot, uid, "📍 Location received. This is a one-off location — sharing your live location "
                                  "(📎 → Location → Live) is more reliable.", reply_markup=TRIP_KB)
    else:
        await tell_user(bot, uid, "📍 Location updated.", reply_markup=TRIP_KB)


# ---- inline düymələr ----
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user
    uid = user.id
    bot = context.bot
    data = query.data or ""
    store.touch_user(user)
    action, _, arg = data.partition(":")
    await query.answer()

    async def edit(view):
        text, markup = view
        try:
            await query.edit_message_text(text, reply_markup=markup)
        except Exception:  # noqa: BLE001 — "message is not modified"
            pass

    async def drop_buttons():
        try:
            await query.edit_message_reply_markup(None)
        except Exception:  # noqa: BLE001
            pass

    if action == "go":
        context.user_data.pop("await", None)
        await drop_buttons()
        if visible_trip(uid):
            await tell_user(bot, uid, "You already have an active trip.", reply_markup=TRIP_KB)
        else:
            await begin_trip(bot, uid, int(arg))
    elif action in ("fin", "ext", "sos", "fine"):
        await drop_buttons()
        if action == "fin":
            await finish(bot, uid)
        elif action == "ext":
            await extend(bot, uid)
        elif action == "sos":
            await sos(bot, uid)
        else:
            trip = visible_trip(uid)
            if trip and trip["status"] == "warned":
                store.update_trip(trip["id"], status="active", warned_at=None, moved_at=time.time())
            await tell_user(bot, uid, "👍 OK, I'll keep watching.", reply_markup=keyboard_for(visible_trip(uid)))

    # kontaktlar
    elif action == "inv":
        if len(store.contacts(uid)) >= store.MAX_CONTACTS:
            await tell_user(bot, uid, f"You can have at most {store.MAX_CONTACTS} contacts.")
            return
        link = f"https://t.me/{bot.username}?start=c_{store.create_invite(uid)}"
        share_text = ("Hi! I'd like to add you as my safety contact in the «Home Safe» bot — "
                      "if something happens to me on the way, the bot will let you know. Open the link and tap «I accept» 🙏")
        await tell_user(
            bot, uid,
            "Send this link to a family member or friend. Once they open it and tap «I accept», "
            f"they become your contact.\n\n🔗 {link}\n\n⏳ The link is valid for 24 hours and works once.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                "📤 Send to a friend", url=f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}")]]),
            disable_web_page_preview=True,
        )
    elif action in ("iy", "in"):
        owner = store.invite_owner(arg)
        await drop_buttons()
        if owner is None:
            await tell_user(bot, uid, "❌ This invite has expired. Ask your friend for a new link.")
            return
        store.drop_invite(arg)
        me = store.display_name(store.get_user(uid))
        if action == "in":
            await tell_user(bot, uid, "OK, invite declined.", reply_markup=MAIN_KB)
            await tell_user(bot, owner, f"ℹ️ {me} declined your contact invite.")
            return
        if len(store.contacts(owner)) >= store.MAX_CONTACTS:
            await tell_user(bot, uid, f"❌ {name_of(owner)} already has {store.MAX_CONTACTS} contacts.")
            return
        if owner != uid:
            store.add_contact(owner, uid)
        await tell_user(
            bot, uid,
            f"✅ You are now {name_of(owner)}'s safety contact. If anything happens to them, I'll message you right away.\n\n"
            "You can use this bot too 👇",
            reply_markup=keyboard_for(visible_trip(uid)),
        )
        await tell_user(bot, owner, f"✅ {me} is now your safety contact.")
    elif action == "rm":
        contact = int(arg)
        if store.is_contact(uid, contact):
            store.remove_contact(uid, contact)
            await tell_user(bot, contact, f"ℹ️ {name_of(uid)} removed you from their safety contacts.")
        await edit(contacts_view(uid))
    elif action == "leave":
        owner = int(arg)
        if store.is_contact(owner, uid):
            store.remove_contact(owner, uid)
            await tell_user(bot, owner, f"ℹ️ {name_of(uid)} is no longer your safety contact.")
        await edit(contacts_view(uid))

    # kontaktın həyəcan düymələri
    elif action == "c":
        kind, _, owner_s = arg.partition(":")
        owner = int(owner_s)
        if not store.is_contact(owner, uid):
            await tell_user(bot, uid, "You are no longer this person's contact.")
            return
        trip = store.active_trip(owner)
        if not trip or trip["status"] != "alarm":
            await drop_buttons()
            await tell_user(bot, uid, f"ℹ️ There is no active alert for {name_of(owner)} right now.")
        elif kind == "where":
            if trip["last_lat"] is None:
                await tell_user(bot, uid, "📍 Location not known yet — I'll send it as soon as it arrives.")
            else:
                await tell_user(bot, uid, f"📍 {name_of(owner)} — last location ({ago(trip['last_loc_at'])}):")
                await send_route(bot, trip, targets=[uid])
                await bot.send_location(uid, trip["last_lat"], trip["last_lon"])
        elif kind == "safe":
            await drop_buttons()
            await resolve_alarm(bot, trip, by_contact=uid)
            await tell_user(bot, uid, "✅ Alert stopped — I let the other contacts know too.")

    # tənzimləmələr
    elif action == "s":
        if arg == "home":
            context.user_data["await"] = "home"
            await tell_user(
                bot, uid,
                "🏠 Send your home location:\n• If you're at home — tap «📍 Send my current location» below\n"
                "• If you're not — 📎 → Location, pick your home on the map and send it",
                reply_markup=HOME_KB,
            )
            return
        if arg == "word":
            context.user_data["await"] = "word"
            await tell_user(
                bot, uid,
                "🤫 Type your secret SOS word (I'll delete your message right away).\n\n"
                "Pick something you wouldn't normally send to the bot but that looks natural, e.g. «bought bread» "
                "or «battery dying».",
            )
            return
        if arg == "homedel":
            store.update_user(uid, home_lat=None, home_lon=None)
        elif arg == "worddel":
            store.update_user(uid, duress_word=None)
        elif arg == "notify":
            store.update_user(uid, notify_trip=0 if store.get_user(uid).get("notify_trip") else 1)
        elif arg == "grace":
            current = store.get_user(uid).get("grace_min") or 5
            following = [g for g in GRACE_OPTIONS if g > current]
            store.update_user(uid, grace_min=following[0] if following else GRACE_OPTIONS[0])
        await edit(settings_view(uid))


# ---------------------------------------------------------------------------
# Fon yoxlaması: vaxtı keçən, tərpənməyən, cavab verməyən səfərlər
# ---------------------------------------------------------------------------
async def check_trips(bot) -> None:
    now = time.time()
    for trip in store.active_trips():
        try:
            if trip["status"] == "active":
                if now >= trip["deadline"]:
                    await warn(bot, trip, "timeout")
                elif trip["live"] and trip["moved_at"] and now - trip["moved_at"] >= STILL_SECONDS:
                    await warn(bot, trip, "still")
            elif trip["status"] == "warned":
                grace = (store.get_user(trip["user_id"]).get("grace_min") or 5) * 60
                if now >= (trip["warned_at"] or now) + grace:
                    await raise_alarm(bot, trip["user_id"], trip["reason"] or "timeout", trip=trip)
        except Exception as exc:  # noqa: BLE001 — bir səfərin xətası digərlərini dayandırmasın
            logger.exception("Səfər yoxlanılarkən xəta")
            log_error(BOT_NAME, f"Səfər yoxlanılarkən xəta: {exc}", context=f"Səfər #{trip['id']}")


async def _ticker(app) -> None:
    while True:
        await check_trips(app.bot)
        await asyncio.sleep(TICK_SECONDS)


async def post_init(app) -> None:
    await app.bot.set_my_commands([
        BotCommand("go", "🚶 I'm heading out"),
        BotCommand("arrived", "✅ I've arrived"),
        BotCommand("sos", "🆘 Emergency help"),
        BotCommand("contacts", "👥 Contacts"),
        BotCommand("settings", "⚙️ Settings"),
        BotCommand("help", "ℹ️ How it works"),
    ])
    app.bot_data["ticker"] = asyncio.create_task(_ticker(app))


async def post_shutdown(app) -> None:
    task = app.bot_data.get("ticker")
    if task:
        task.cancel()
    await wait_background()


def main() -> None:
    token = _token()
    if not token:
        log_error(BOT_NAME, "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Safety bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export SAFETY_BOT_TOKEN=\"...\""
        )
    store.init()

    # Göndərilən mesajlar da qeyd olunur (paneldə Söhbətlər); koordinatlar panelə yazılmır
    app = build_application(token, BOT_NAME)
    app.post_init = post_init
    app.post_shutdown = post_shutdown
    app.add_handler(MessageHandler(filters.ALL, make_logger(BOT_NAME)), group=-1)
    app.add_handler(CommandHandler("start", cmd_start))
    # Köhnə azərbaycanca komandalar da işləyir
    app.add_handler(CommandHandler(["help", "komek"], cmd_help))
    app.add_handler(CommandHandler(["go", "yol"], cmd_go))
    app.add_handler(CommandHandler(["arrived", "catdim"], cmd_arrived))
    app.add_handler(CommandHandler("sos", cmd_sos))
    app.add_handler(CommandHandler(["contacts", "kontaktlar"], cmd_contacts))
    app.add_handler(CommandHandler(["settings", "ayarlar"], cmd_settings))
    # Canlı lokasiya yeniləmələri "redaktə edilmiş mesaj" kimi gəlir — ikisi də tutulur
    app.add_handler(MessageHandler(filters.LOCATION, on_location))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_error_handler(make_error_handler(BOT_NAME))
    logger.info("🛡 Safety bot işə düşdü.")
    run_bot(app, BOT_NAME)


if __name__ == "__main__":
    main()
