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

B_GO = "🚶 Yola çıxıram"
B_SOS = "🆘 SOS"
B_CONTACTS = "👥 Kontaktlar"
B_SETTINGS = "⚙️ Tənzimləmələr"
B_ARRIVED = "✅ Çatdım"
B_EXTEND = f"⏱ +{EXTEND_MINUTES} dəq"
B_CANCEL = "❌ Ləğv et"
B_LOCATION = "📍 Lokasiyamı göndər"
B_OK = "✅ Mən yaxşıyam"
B_BACK = "↩️ Geri"
BUTTONS = {B_GO, B_SOS, B_CONTACTS, B_SETTINGS, B_ARRIVED, B_EXTEND, B_CANCEL, B_LOCATION, B_OK, B_BACK}

MAIN_KB = ReplyKeyboardMarkup([[B_GO, B_SOS], [B_CONTACTS, B_SETTINGS]], resize_keyboard=True, is_persistent=True)
TRIP_KB = ReplyKeyboardMarkup(
    [[B_ARRIVED, B_EXTEND], [KeyboardButton(B_LOCATION, request_location=True)], [B_SOS, B_CANCEL]],
    resize_keyboard=True, is_persistent=True,
)
ALARM_KB = ReplyKeyboardMarkup(
    [[KeyboardButton(B_LOCATION, request_location=True)], [B_OK]], resize_keyboard=True, is_persistent=True
)
HOME_KB = ReplyKeyboardMarkup(
    [[KeyboardButton("📍 Hazırkı yerimi göndər", request_location=True)], [B_BACK]], resize_keyboard=True
)

HELP_TEXT = (
    "🛡 Necə işləyirəm:\n\n"
    f"1️⃣ {B_CONTACTS} — ailəni və ya dostlarını əlavə et (onlar dəvət linkini açmalıdır)\n"
    f"2️⃣ {B_GO} — nə qədər vaxta çatacağını seç və canlı lokasiyanı paylaş\n"
    f"3️⃣ Çatanda «{B_ARRIVED}» bas\n\n"
    "⏰ Vaxtında çatmasan, əvvəl səndən soruşuram. Cavab verməsən, kontaktlarına "
    "son lokasiyanla birlikdə xəbər verirəm.\n"
    "🧍 Uzun müddət eyni yerdə dayansan da soruşuram.\n"
    "🆘 SOS — kontaktlarına dərhal xəbər.\n"
    "🤫 Gizli SOS sözü — kimsə telefonuna baxanda belə gizlicə kömək çağır "
    f"({B_SETTINGS}).\n"
    "🏠 Evini təyin etsən, evə çatanda səfər özü bitir.\n\n"
    f"⚠️ Bu bot təcili yardım xidməti deyil. Real təhlükədə {EMERGENCY}-yə zəng et."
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
        return "indicə"
    if sec < 3600:
        return f"{int(sec // 60)} dəq əvvəl"
    return f"{int(sec // 3600)} saat əvvəl"


def az_lower(text: str) -> str:
    """Azərbaycan dilinə uyğun kiçik hərf: I -> ı, İ -> i (adi lower() "ALDIM"-ı "aldim" edir)."""
    return (text or "").replace("I", "ı").replace("İ", "i").lower()


def normalize(text: str) -> str:
    return " ".join(az_lower(text).split()).strip(".!?,;: ")


def parse_minutes(text: str):
    """'25', '25 dəq', '1 saat', '1.5 saat' -> dəqiqə (tanınmasa None)."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(d(?:ə|e)q\w*|min\w*|saat|s|h)?\s*", az_lower(text))
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    if m.group(2) in ("saat", "s", "h"):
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
        [InlineKeyboardButton("🗺 Yol və son lokasiya", callback_data=f"c:where:{owner_id}")],
        [InlineKeyboardButton("✅ Əlaqə saxladım, təhlükəsizdir", callback_data=f"c:safe:{owner_id}")],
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
        return f"🗺 {name} — son yeri\n🔴 {hm(seen)} ({ago(seen)})"
    km = store.route_length_m(pts) / 1000
    return (f"🗺 {name} — keçdiyi yol\n"
            f"🟢 Başlanğıc: {hm(pts[0]['ts'])}\n"
            f"🔴 Son yer: {hm(seen)} ({ago(seen)})\n"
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
                f"ℹ️ {name_of(user_id)} botda yeni səfərə başladı. Gizli SOS-dan sonra onunla "
                "əlaqə saxladığınıza əmin olun.",
            )
    trip = store.start_trip(user_id, minutes)
    prof = store.get_user(user_id)
    if prof.get("notify_trip"):
        await notify_contacts(
            bot, user_id,
            f"🚶 {name_of(user_id)} yola çıxdı. Təxmini çatma vaxtı: {hm(trip['deadline'])}. "
            "Çatanda xəbər verəcəyəm.",
            quiet=True,
        )
    home = "\n🏠 Evə çatanda səfər özü bitəcək." if prof.get("home_lat") is not None else ""
    await tell_user(
        bot, user_id,
        f"✅ Səfər başladı!\n⏰ Çatma vaxtı: {hm(trip['deadline'])} ({minutes} dəq){home}\n\n"
        "📍 İndi canlı lokasiyanı paylaş:\n"
        "📎 → Lokasiya → «Canlı lokasiyanı paylaş» (1 saat və ya 8 saat).\n"
        "Bu məcburi deyil, amma təhlükə olsa yaxınların səni harada axtaracağını bilsin.\n\n"
        f"Çatanda «{B_ARRIVED}» bas.",
        reply_markup=TRIP_KB,
    )


async def warn(bot, trip: dict, reason: str) -> None:
    """Vaxt bitdi və ya tərpənmir — əvvəlcə istifadəçinin özündən soruşulur."""
    store.update_trip(trip["id"], status="warned", warned_at=time.time(), reason=reason)
    grace = store.get_user(trip["user_id"]).get("grace_min") or 5
    tail = f"\n\n{grace} dəqiqə ərzində cavab verməsən, kontaktlarına xəbər verəcəyəm."
    if reason == "still":
        minutes = int((time.time() - trip["moved_at"]) // 60)
        text = (f"🤔 {minutes} dəqiqədir yerindən tərpənmirsən (və ya canlı lokasiya dayanıb). "
                "Hər şey qaydasındadır?" + tail)
        rows = [[InlineKeyboardButton("👍 Yaxşıyam, davam edirəm", callback_data="fine")]]
    else:
        text = f"⏰ Çatma vaxtın ({hm(trip['deadline'])}) keçdi. Hər şey qaydasındadır?" + tail
        rows = [[InlineKeyboardButton(f"⏱ Daha {EXTEND_MINUTES} dəqiqə lazımdır", callback_data="ext")]]
    rows.insert(0, [InlineKeyboardButton(B_ARRIVED, callback_data="fin")])
    rows.append([InlineKeyboardButton("🆘 Kömək lazımdır", callback_data="sos")])
    await tell_user(bot, trip["user_id"], text, reply_markup=InlineKeyboardMarkup(rows))


def _alert_text(name: str, trip: dict, reason: str) -> str:
    if reason == "sos":
        head = f"🆘 {name} SOS düyməsini basdı — köməyə ehtiyacı ola bilər!"
    elif reason == "duress":
        head = (f"🚨 {name} GİZLİ SOS siqnalı göndərdi!\n\n"
                "O, açıq danışa bilməyəcəyi vəziyyətdə ola bilər. Zəng etməzdən əvvəl düşün — "
                "bəlkə yazmaq daha təhlükəsizdir.")
    elif reason == "still":
        minutes = int((time.time() - trip["moved_at"]) // 60)
        head = (f"🚨 {name} {minutes} dəqiqədir yerindən tərpənmir və cavab vermir!\n\n"
                f"🚶 Yola çıxıb: {hm(trip['started'])}")
    else:
        head = (f"🚨 {name} vaxtında çatmadı və cavab vermir!\n\n"
                f"🚶 Yola çıxıb: {hm(trip['started'])}\n⏰ Çatmalı idi: {hm(trip['deadline'])}")
    if trip.get("last_lat") is not None:
        place = f"📍 Son lokasiya: {ago(trip['last_loc_at'])} (aşağıda)"
        if ROUTE_MAPS and len(store.points(trip["id"])) > 1:
            place += "\n🗺 Keçdiyi yolun xəritəsi də göndərilir."
    else:
        place = "📍 Lokasiya məlum deyil — paylaşmayıb. Gələn kimi göndərəcəyəm."
    return f"{head}\n\n{place}\n\nTəhlükə varsa {EMERGENCY}-yə zəng et."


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
        text = f"🚨 Kontaktlarına xəbər verdim: {', '.join(delivered)}."
    else:
        text = "⚠️ Heç bir kontakta xəbər verə bilmədim!"
        if not failed:
            text += f" Kontaktın yoxdur ({B_CONTACTS})."
    if failed:
        text += f"\n⚠️ Çatmadı: {', '.join(failed)} (botu bloklayıb və ya silib)."
    text += (f"\n\nTəhlükədəsənsə dərhal {EMERGENCY}-yə zəng et.\n"
             f"📍 Lokasiyanı göndər ki, səni tapsınlar. Yaxşısansa «{B_OK}» bas.")
    await tell_user(bot, user_id, text, reply_markup=ALARM_KB)


async def resolve_alarm(bot, trip: dict, by_contact=None, keep_going=False) -> None:
    """Həyəcanı dayandırır və kontaktlara xəbər verir."""
    owner = trip["user_id"]
    name = name_of(owner)
    if keep_going:
        now = time.time()
        store.update_trip(trip["id"], status="active", reason=None, alarm_at=None, warned_at=None,
                          deadline=now + EXTEND_MINUTES * 60, moved_at=now)
        text = f"✅ {name} cavab verdi — yaxşıdır, yola davam edir."
    else:
        store.end_trip(trip["id"])
        text = (f"✅ {name_of(by_contact)} {name} ilə əlaqə saxladı — təhlükəsizdir."
                if by_contact else f"✅ {name} təhlükəsizdir — özü təsdiqlədi.")
    await notify_contacts(bot, owner, text, skip=by_contact)
    if by_contact and not trip["silent"]:
        await tell_user(bot, owner, f"✅ {name_of(by_contact)} həyəcanı dayandırdı.", reply_markup=MAIN_KB)


async def finish(bot, user_id: int, how: str = "arrived") -> None:
    trip = visible_trip(user_id)
    if not trip:
        await tell_user(bot, user_id, "Hazırda aktiv səfər yoxdur.", reply_markup=MAIN_KB)
        return
    if trip["status"] == "alarm":
        await resolve_alarm(bot, trip)
        await tell_user(bot, user_id, "✅ Çox şükür! Kontaktlarına yaxşı olduğunu yazdım.", reply_markup=MAIN_KB)
        return
    store.end_trip(trip["id"], "cancelled" if how == "cancel" else "done")
    notify = store.get_user(user_id).get("notify_trip")
    if how == "cancel":
        if notify:
            await notify_contacts(bot, user_id, f"ℹ️ {name_of(user_id)} səfəri ləğv etdi.", quiet=True)
        await tell_user(bot, user_id, "Səfər ləğv edildi.", reply_markup=MAIN_KB)
        return
    where = "evə " if how == "home" else ""
    if notify:
        await notify_contacts(bot, user_id, f"✅ {name_of(user_id)} təhlükəsiz {where}çatdı ({hm(time.time())}).",
                              quiet=True)
    text = ("🏠 Evə çatdın — səfər avtomatik bitdi. ✅" if how == "home"
            else "✅ Afərin, təhlükəsiz çatdın! Səfər bitdi.")
    if trip["live"]:
        text += "\nCanlı lokasiya paylaşımını dayandıra bilərsən."
    await tell_user(bot, user_id, text, reply_markup=MAIN_KB)


async def extend(bot, user_id: int) -> None:
    trip = visible_trip(user_id)
    if not trip:
        await tell_user(bot, user_id, "Hazırda aktiv səfər yoxdur.", reply_markup=MAIN_KB)
        return
    if trip["status"] == "alarm":
        await resolve_alarm(bot, trip, keep_going=True)
    else:
        now = time.time()
        store.update_trip(trip["id"], status="active", warned_at=None, moved_at=now,
                          deadline=max(trip["deadline"], now) + EXTEND_MINUTES * 60)
    trip = store.get_trip(trip["id"])
    await tell_user(bot, user_id, f"⏱ Vaxt uzadıldı. Yeni çatma vaxtı: {hm(trip['deadline'])}",
                    reply_markup=TRIP_KB)


async def sos(bot, user_id: int) -> None:
    trip = store.active_trip(user_id)
    if trip and trip["status"] == "alarm" and not trip["silent"] and time.time() - trip["alarm_at"] < 30:
        await tell_user(bot, user_id, "🆘 Kontaktlarına artıq xəbər verilib. Lokasiyanı göndər.",
                        reply_markup=ALARM_KB)
        return
    await raise_alarm(bot, user_id, "sos", trip=trip)


async def duress(bot, user_id: int) -> None:
    """Gizli SOS sözü: istifadəçiyə adi cavab, kontaktlara həyəcan."""
    await tell_user(bot, user_id, "✅ Yaxşı, qeyd etdim.", reply_markup=MAIN_KB)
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
        f"🛡 Salam, {user.first_name}! Mən «Evə çatdım» botuyam.\n"
        "Gecə evə qayıdanda, taksiyə minəndə və ya tək yola çıxanda yaxınların "
        "rahat olsun deyə səni izləyirəm.\n\n" + HELP_TEXT,
        reply_markup=keyboard_for(visible_trip(user.id)),
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, reply_markup=keyboard_for(visible_trip(update.effective_user.id)))


async def cmd_go(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    trip = visible_trip(uid)
    if trip:
        state = "🚨 Həyəcan aktivdir" if trip["status"] == "alarm" else f"⏰ Çatma vaxtı: {hm(trip['deadline'])}"
        await update.message.reply_text(f"Artıq aktiv səfərin var.\n{state}", reply_markup=keyboard_for(trip))
        return
    warning = ""
    if not store.contacts(uid):
        warning = (f"⚠️ Hələ heç bir kontaktın yoxdur — təhlükə olsa xəbər verəcəyim adam yoxdur. "
                   f"Əvvəlcə «{B_CONTACTS}» bölməsindən əlavə et.\n\n")
    options = (10, 15, 20, 30, 45, 60, 90, 120)
    rows = [[InlineKeyboardButton(f"{m} dəq", callback_data=f"go:{m}") for m in options[i:i + 4]]
            for i in (0, 4)]
    context.user_data["await"] = "minutes"
    await update.message.reply_text(
        warning + "⏰ Nə qədər vaxta çatacaqsan?\nSeç və ya dəqiqəni yaz (məs: 25 və ya 1.5 saat).",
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
    lines = [f"👥 Təhlükəsizlik kontaktların ({len(mine)}/{store.MAX_CONTACTS}):"]
    lines += [f"{i}. {store.display_name(c)}" for i, c in enumerate(mine, 1)] or ["Hələ heç kim yoxdur."]
    lines.append("\nTəhlükə olanda (vaxtında çatmasan, SOS bassan) bu adamlara son lokasiyanla "
                 "birlikdə xəbər verirəm. Kontaktlar səni yalnız həyəcan zamanı görə bilir.")
    if guarding:
        lines.append("\n🛡 Sən bu adamların kontaktısan: " + ", ".join(store.display_name(g) for g in guarding))
    rows = [[InlineKeyboardButton(f"❌ {store.display_name(c)} — sil", callback_data=f"rm:{c['user_id']}")]
            for c in mine]
    if len(mine) < store.MAX_CONTACTS:
        rows.append([InlineKeyboardButton("➕ Kontakt əlavə et", callback_data="inv")])
    rows += [[InlineKeyboardButton(f"🚪 {store.display_name(g)} — kontaktlıqdan çıx",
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
            "❌ Bu dəvət linki etibarsızdır və ya vaxtı bitib. Dostundan yeni link istə.", reply_markup=kb)
    elif owner == me.id:
        await update.message.reply_text(
            "Bu sənin öz dəvət linkindir 🙂 Onu kontakt etmək istədiyin adama göndər.", reply_markup=kb)
    elif store.is_contact(owner, me.id):
        await update.message.reply_text(f"Sən artıq {name_of(owner)}-in kontaktısan ✅", reply_markup=kb)
    else:
        name = name_of(owner)
        await update.message.reply_text(
            f"🛡 {name} səni təhlükəsizlik kontaktı kimi əlavə etmək istəyir.\n\n"
            f"Bu nə deməkdir: {name} yola çıxıb vaxtında çatmasa, cavab verməsə və ya SOS bassa, "
            "sənə son lokasiyası ilə birlikdə xəbər verəcəyəm. Başqa vaxt onun harada olduğunu görmürsən.\n\n"
            "Qəbul edirsən?",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Qəbul edirəm", callback_data=f"iy:{code}"),
                InlineKeyboardButton("❌ Yox", callback_data=f"in:{code}"),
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
        "⚙️ Tənzimləmələr\n\n"
        f"🏠 Ev: {'✅ təyin edilib' if home else '— yoxdur'}\n"
        "Evə çatanda səfər özü bitir.\n\n"
        f"🤫 Gizli SOS sözü: {'✅ təyin edilib' if word else '— yoxdur'}\n"
        "Təhlükədə olanda bu sözü bota yazsan, bot adi cavab verir («✅ Yaxşı, qeyd etdim»), "
        "amma kontaktlarına gizlicə həyəcan göndərir. Yanındakı adam heç nə başa düşmür.\n\n"
        f"🔔 Yola çıxanda və çatanda kontaktlara yaz: {'açıq' if notify else 'bağlı'}\n"
        f"⏳ Vaxt bitəndən sonra cavab gözləmə: {grace} dəq"
    )
    rows = [
        [InlineKeyboardButton("🏠 Evi yenilə" if home else "🏠 Evi təyin et", callback_data="s:home")]
        + ([InlineKeyboardButton("🗑 Evi sil", callback_data="s:homedel")] if home else []),
        [InlineKeyboardButton("🤫 Sözü dəyiş" if word else "🤫 Gizli söz təyin et", callback_data="s:word")]
        + ([InlineKeyboardButton("🗑 Sözü sil", callback_data="s:worddel")] if word else []),
        [InlineKeyboardButton(f"🔔 Bildiriş: {'açıq' if notify else 'bağlı'}", callback_data="s:notify")],
        [InlineKeyboardButton(f"⏳ Gözləmə: {grace} dəq", callback_data="s:grace")],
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
        await update.message.reply_text("Söz 3–40 simvol olmalıdır və düymə adı ola bilməz. Yenidən yaz:")
        context.user_data["await"] = "word"
        return
    store.update_user(update.effective_user.id, duress_word=word)
    try:  # telefona baxan kimsə sözü görməsin
        await update.message.delete()
    except Exception:  # noqa: BLE001
        pass
    await update.message.reply_text(
        "✅ Gizli söz yadda saxlandı (mesajını sildim). Onu heç kimə demə.\n"
        "Təhlükədə olanda sadəcə bu sözü bota yaz.",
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
    if text in routes:
        await routes[text](update, context)
    elif text == B_EXTEND:
        await extend(context.bot, user.id)
    elif text == B_CANCEL:
        await finish(context.bot, user.id, "cancel")
    elif text == B_BACK:
        await update.message.reply_text("Yaxşı.", reply_markup=keyboard_for(visible_trip(user.id)))
    elif waiting == "word":
        await save_duress_word(update, context)
    elif waiting == "minutes" and parse_minutes(text):
        await begin_trip(context.bot, user.id, parse_minutes(text))
    elif waiting == "minutes":
        context.user_data["await"] = "minutes"
        await update.message.reply_text(f"Dəqiqəni rəqəmlə yaz (1–{MAX_MINUTES}), məs: 25")
    else:
        await update.message.reply_text(
            "Aşağıdakı düymələrdən istifadə et 👇 (/komek — necə işləyir)",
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
        await tell_user(bot, uid, "🏠 Ev yadda saxlandı. Səfər zamanı evə çatanda səfər özü bitəcək.",
                        reply_markup=keyboard_for(visible_trip(uid)))
        return

    trip = store.active_trip(uid)
    if not trip:
        if not is_update:
            await tell_user(bot, uid, f"📍 Lokasiya alındı, amma aktiv səfər yoxdur. «{B_GO}» bas.",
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
        await notify_contacts(bot, uid, f"📍 {name_of(uid)} — yeni lokasiya ({hm(now)}):",
                              location=(loc.latitude, loc.longitude), quiet=not first)
        if now - (trip["last_map"] or trip["alarm_at"] or now) >= MAP_EVERY:
            store.update_trip(trip["id"], last_map=now)  # təkrar başlamasın deyə dərhal
            spawn(send_route(bot, trip, quiet=True))

    if is_update:
        return
    if trip["silent"]:
        await tell_user(bot, uid, "📍 Lokasiya alındı.", reply_markup=MAIN_KB)
    elif trip["status"] == "alarm":
        await tell_user(bot, uid, "📍 Lokasiya kontaktlarına göndərildi.", reply_markup=ALARM_KB)
    elif first and loc.live_period:
        await tell_user(bot, uid, "📍 Canlı lokasiya alındı — izləmə aktivdir ✅", reply_markup=TRIP_KB)
    elif first:
        await tell_user(bot, uid, "📍 Lokasiya alındı. Bu bir dəfəlikdir — canlı lokasiya paylaşsan "
                                  "(📎 → Lokasiya → Canlı) daha etibarlı olar.", reply_markup=TRIP_KB)
    else:
        await tell_user(bot, uid, "📍 Lokasiya yeniləndi.", reply_markup=TRIP_KB)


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
            await tell_user(bot, uid, "Artıq aktiv səfərin var.", reply_markup=TRIP_KB)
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
            await tell_user(bot, uid, "👍 Yaxşı, izləməyə davam edirəm.", reply_markup=keyboard_for(visible_trip(uid)))

    # kontaktlar
    elif action == "inv":
        if len(store.contacts(uid)) >= store.MAX_CONTACTS:
            await tell_user(bot, uid, f"Ən çox {store.MAX_CONTACTS} kontakt ola bilər.")
            return
        link = f"https://t.me/{bot.username}?start=c_{store.create_invite(uid)}"
        share_text = ("Salam! Səni «Evə çatdım» botunda təhlükəsizlik kontaktım kimi əlavə etmək istəyirəm — "
                      "yolda başıma bir şey gəlsə, bot sənə xəbər verəcək. Linki aç və «Qəbul edirəm» bas 🙏")
        await tell_user(
            bot, uid,
            "Bu linki ailənə və ya dostuna göndər. O, linki açıb «Qəbul edirəm» basandan sonra "
            f"sənin kontaktın olacaq.\n\n🔗 {link}\n\n⏳ Link 24 saat etibarlıdır və bir dəfə istifadə olunur.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                "📤 Dostuna göndər", url=f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}")]]),
            disable_web_page_preview=True,
        )
    elif action in ("iy", "in"):
        owner = store.invite_owner(arg)
        await drop_buttons()
        if owner is None:
            await tell_user(bot, uid, "❌ Bu dəvətin vaxtı bitib. Dostundan yeni link istə.")
            return
        store.drop_invite(arg)
        me = store.display_name(store.get_user(uid))
        if action == "in":
            await tell_user(bot, uid, "Yaxşı, dəvət rədd edildi.", reply_markup=MAIN_KB)
            await tell_user(bot, owner, f"ℹ️ {me} kontakt dəvətini qəbul etmədi.")
            return
        if len(store.contacts(owner)) >= store.MAX_CONTACTS:
            await tell_user(bot, uid, f"❌ {name_of(owner)}-in artıq {store.MAX_CONTACTS} kontaktı var.")
            return
        if owner != uid:
            store.add_contact(owner, uid)
        await tell_user(
            bot, uid,
            f"✅ İndi sən {name_of(owner)}-in təhlükəsizlik kontaktısan. Ona bir şey olsa, sənə dərhal yazacağam.\n\n"
            "Sən də bu botdan istifadə edə bilərsən 👇",
            reply_markup=keyboard_for(visible_trip(uid)),
        )
        await tell_user(bot, owner, f"✅ {me} sənin təhlükəsizlik kontaktın oldu.")
    elif action == "rm":
        contact = int(arg)
        if store.is_contact(uid, contact):
            store.remove_contact(uid, contact)
            await tell_user(bot, contact, f"ℹ️ {name_of(uid)} səni təhlükəsizlik kontaktlarından çıxardı.")
        await edit(contacts_view(uid))
    elif action == "leave":
        owner = int(arg)
        if store.is_contact(owner, uid):
            store.remove_contact(owner, uid)
            await tell_user(bot, owner, f"ℹ️ {name_of(uid)} sənin təhlükəsizlik kontaktlarından çıxdı.")
        await edit(contacts_view(uid))

    # kontaktın həyəcan düymələri
    elif action == "c":
        kind, _, owner_s = arg.partition(":")
        owner = int(owner_s)
        if not store.is_contact(owner, uid):
            await tell_user(bot, uid, "Sən artıq bu adamın kontaktı deyilsən.")
            return
        trip = store.active_trip(owner)
        if not trip or trip["status"] != "alarm":
            await drop_buttons()
            await tell_user(bot, uid, f"ℹ️ Hazırda {name_of(owner)} üçün aktiv həyəcan yoxdur.")
        elif kind == "where":
            if trip["last_lat"] is None:
                await tell_user(bot, uid, "📍 Lokasiya hələ məlum deyil — gələn kimi göndərəcəyəm.")
            else:
                await tell_user(bot, uid, f"📍 {name_of(owner)} — son lokasiya ({ago(trip['last_loc_at'])}):")
                await send_route(bot, trip, targets=[uid])
                await bot.send_location(uid, trip["last_lat"], trip["last_lon"])
        elif kind == "safe":
            await drop_buttons()
            await resolve_alarm(bot, trip, by_contact=uid)
            await tell_user(bot, uid, "✅ Həyəcan dayandırıldı, digər kontaktlara da xəbər verdim.")

    # tənzimləmələr
    elif action == "s":
        if arg == "home":
            context.user_data["await"] = "home"
            await tell_user(
                bot, uid,
                "🏠 Evinin lokasiyasını göndər:\n• Evdəsənsə — aşağıdakı «📍 Hazırkı yerimi göndər» düyməsini bas\n"
                "• Evdə deyilsənsə — 📎 → Lokasiya, xəritədə evini seç və göndər",
                reply_markup=HOME_KB,
            )
            return
        if arg == "word":
            context.user_data["await"] = "word"
            await tell_user(
                bot, uid,
                "🤫 Gizli SOS sözünü yaz (mesajını dərhal siləcəyəm).\n\n"
                "Adi danışıqda bota yazmayacağın, amma təbii görünən söz seç. Məs: «çörək aldım» "
                "və ya «batareya bitir».",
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
        BotCommand("yol", "🚶 Yola çıxıram"),
        BotCommand("catdim", "✅ Çatdım"),
        BotCommand("sos", "🆘 Təcili kömək"),
        BotCommand("kontaktlar", "👥 Kontaktlar"),
        BotCommand("ayarlar", "⚙️ Tənzimləmələr"),
        BotCommand("komek", "ℹ️ Necə işləyir"),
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
    app.add_handler(CommandHandler(["komek", "help"], cmd_help))
    app.add_handler(CommandHandler("yol", cmd_go))
    app.add_handler(CommandHandler("catdim", cmd_arrived))
    app.add_handler(CommandHandler("sos", cmd_sos))
    app.add_handler(CommandHandler("kontaktlar", cmd_contacts))
    app.add_handler(CommandHandler("ayarlar", cmd_settings))
    # Canlı lokasiya yeniləmələri "redaktə edilmiş mesaj" kimi gəlir — ikisi də tutulur
    app.add_handler(MessageHandler(filters.LOCATION, on_location))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_error_handler(make_error_handler(BOT_NAME))
    logger.info("🛡 Safety bot işə düşdü.")
    run_bot(app, BOT_NAME)


if __name__ == "__main__":
    main()
