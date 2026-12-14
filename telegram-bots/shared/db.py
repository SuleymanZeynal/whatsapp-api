"""
Bütün botlara gələn mesajları qeyd edən sadə SQLite bazası.
Bütün botlar + web panel eyni bazanı paylaşır.
"""

import os
import sqlite3
import traceback
from datetime import datetime, timezone

from shared.utils import URL_REGEX, clean_error, detect_platform, extract_url, strip_ansi

# Baza faylının yeri (layihə kökündə bots.db). BOTS_DB ilə dəyişilə bilər.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("BOTS_DB") or os.path.join(_PROJECT_ROOT, "bots.db")


def _now() -> str:
    """UTC vaxt, millisaniyə ilə (sual və cavab eyni saniyədə olsa da sıra düzgün qalsın)."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    # WAL rejimi — çox proses eyni anda yaza bilsin
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    """Baza və cədvəli yaradır (yoxdursa)."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                ts         TEXT    NOT NULL,
                bot        TEXT    NOT NULL,
                user_id    INTEGER,
                username   TEXT,
                first_name TEXT,
                chat_id    INTEGER,
                kind       TEXT,              -- command | link | message
                text       TEXT,
                platform   TEXT               -- link üçün: youtube/tiktok/instagram...
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_bot ON events(bot)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS blocked_users (
                user_id  INTEGER PRIMARY KEY,
                username TEXT,
                ts       TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS config (
                key   TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS outgoing (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                ts            TEXT NOT NULL,
                bot           TEXT NOT NULL,
                chat_id       INTEGER,
                message_id    INTEGER,
                kind          TEXT,          -- text | photo | video | audio | document | voice | animation ...
                text          TEXT,          -- mətn və ya media altındakı yazı
                file_id       TEXT,
                file_name     TEXT,
                mime          TEXT,
                file_size     INTEGER,
                width         INTEGER,
                height        INTEGER,
                duration      INTEGER,
                thumb_file_id TEXT,
                title         TEXT,
                deleted       INTEGER DEFAULT 0,  -- bot sonra sildi (məs: "⏳ Yüklənir..." statusu)
                edited_ts     TEXT,
                pending       INTEGER DEFAULT 0,  -- göndərildi, amma Telegram vaxtında təsdiq etmədi
                by_admin      INTEGER DEFAULT 0,  -- web paneldən admin göndərib
                UNIQUE (bot, chat_id, message_id)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_outgoing_chat ON outgoing(bot, chat_id, ts)")
        # Köhnə bazalara sonradan əlavə olunan sütunlar
        columns = {row[1] for row in conn.execute("PRAGMA table_info(outgoing)")}
        for column in ("pending", "by_admin"):
            if column not in columns:
                conn.execute(f"ALTER TABLE outgoing ADD COLUMN {column} INTEGER DEFAULT 0")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS errors (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                ts       TEXT NOT NULL,
                bot      TEXT,
                level    TEXT,              -- error | warning
                user_id  INTEGER,
                username TEXT,
                context  TEXT,              -- harada / hansı mesajda baş verdi
                message  TEXT,
                detail   TEXT               -- texniki detal (traceback)
            )
            """
        )


def set_config(key: str, value: str) -> None:
    """Tənzimləmə dəyərini saxlayır (məs: bot token-i)."""
    init_db()
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO config (key, value) VALUES (?, ?)", (key, value)
        )


def get_config(key: str, default=None):
    """Tənzimləmə dəyərini qaytarır (yoxdursa default)."""
    try:
        with _connect() as conn:
            row = conn.execute(
                "SELECT value FROM config WHERE key = ?", (key,)
            ).fetchone()
            return row[0] if row and row[0] else default
    except Exception:  # noqa: BLE001
        return default


def block_user(user_id: int, username: str = None) -> None:
    """İstifadəçini bloklayır (bütün botlarda)."""
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO blocked_users (user_id, username, ts) VALUES (?,?,?)",
            (user_id, username, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )


def unblock_user(user_id: int) -> None:
    """İstifadəçinin blokunu açır."""
    with _connect() as conn:
        conn.execute("DELETE FROM blocked_users WHERE user_id = ?", (user_id,))


def is_blocked(user_id: int) -> bool:
    """İstifadəçi bloklanıbmı?"""
    if user_id is None:
        return False
    try:
        with _connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM blocked_users WHERE user_id = ?", (user_id,)
            ).fetchone()
            return row is not None
    except Exception:  # noqa: BLE001
        return False


def blocked_ids() -> set:
    """Bütün bloklanmış istifadəçi ID-lərini qaytarır."""
    try:
        with _connect() as conn:
            rows = conn.execute("SELECT user_id FROM blocked_users").fetchall()
            return {r[0] for r in rows}
    except Exception:  # noqa: BLE001
        return set()


def _classify(text: str):
    """Mesajın növünü və (varsa) platformasını təyin edir."""
    text = text or ""
    if text.startswith("/"):
        return "command", None
    url = extract_url(text)
    if url:
        return "link", detect_platform(url)
    if URL_REGEX.search(text):
        return "link", None
    return "message", None


def log_message(bot_name: str, message) -> None:
    """
    Telegram mesajını bazaya yazır. `message` — python-telegram-bot Message obyekti.
    Xəta baş versə botu dayandırmır (sakitcə ötürür).
    """
    try:
        user = getattr(message, "from_user", None)
        text = getattr(message, "text", "") or ""
        location = getattr(message, "location", None)
        if not text and location:  # koordinatlar panelə yazılmır (məxfilik)
            text = "📍 Canlı lokasiya" if getattr(location, "live_period", None) else "📍 Lokasiya"
        kind, platform = _classify(text)
        with _connect() as conn:
            conn.execute(
                "INSERT INTO events "
                "(ts, bot, user_id, username, first_name, chat_id, kind, text, platform) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    _now(),
                    bot_name,
                    getattr(user, "id", None),
                    getattr(user, "username", None),
                    getattr(user, "first_name", None),
                    getattr(message, "chat_id", None),
                    kind,
                    text,
                    platform,
                ),
            )
    except Exception:  # noqa: BLE001 — loglama heç vaxt botu çökdürməməlidir
        pass


def make_logger(bot_name: str):
    """
    Hər bota əlavə ediləcək handler funksiyası qaytarır.
    Bütün gələn mesajları (mətn, komanda, link) qeyd edir.
    """
    init_db()

    async def _logger(update, context):  # noqa: ANN001
        from telegram.ext import ApplicationHandlerStop

        message = getattr(update, "message", None)
        if not message:
            return
        log_message(bot_name, message)

        # Bloklanmış istifadəçini dayandır: mesaj qeyd olundu, amma bot cavab verməsin
        user = getattr(message, "from_user", None)
        uid = getattr(user, "id", None)
        if uid is not None and is_blocked(uid):
            try:
                await message.reply_text("🚫 You have been blocked from this bot.")
            except Exception:  # noqa: BLE001
                pass
            raise ApplicationHandlerStop  # sonrakı handler-lər işləməsin

    return _logger


# ---------------------------------------------------------------------------
# Xətalar (web paneldə "Xətalar" səhifəsində görünür)
# ---------------------------------------------------------------------------
def log_error(bot_name, message, *, level="error", user=None, context=None, detail=None):
    """Xətanı və ya xəbərdarlığı bazaya yazır. Heç vaxt özü xəta atmır."""
    try:
        init_db()  # bot hələ cədvəlləri yaratmamış ola bilər (məs: token yoxdur)
        with _connect() as conn:
            conn.execute(
                "INSERT INTO errors (ts, bot, level, user_id, username, context, message, detail) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    bot_name,
                    level,
                    getattr(user, "id", None),
                    getattr(user, "username", None) or getattr(user, "first_name", None),
                    context,
                    message,
                    strip_ansi(detail) or None,
                ),
            )
    except Exception:  # noqa: BLE001
        pass


def report_error(bot_name, update, where, exc) -> str:
    """
    Bot daxilində tutulan xətanı bazaya yazır və istifadəçiyə göstəriləcək
    təmiz (rəng kodsuz) mətni qaytarır.
    """
    message = clean_error(exc)
    user = getattr(update, "effective_user", None)
    text = getattr(getattr(update, "effective_message", None), "text", None)
    log_error(
        bot_name,
        message,
        user=user,
        context=f"{where}: {text}" if text else where,
        detail="".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
    )
    return message


def make_error_handler(bot_name: str):
    """Tutulmayan bütün xətaları bazaya yazan handler (app.add_error_handler üçün)."""

    async def _on_error(update, context):  # noqa: ANN001
        report_error(bot_name, update, "Gözlənilməz xəta", context.error)

    return _on_error


def run_bot(app, bot_name: str) -> None:
    """Botu işə salır; bot çökərsə (məs: səhv token) səbəbi panelə yazılır."""
    from telegram import Update
    from telegram.ext import TypeHandler

    from shared.members import make_tracker

    # İstifadəçi siyahısı (panel → İstifadəçilər): hər yeniləmə, o cümlədən "botu blokladı"
    app.add_handler(TypeHandler(Update, make_tracker(bot_name)), group=-10)
    try:
        app.run_polling(allowed_updates=Update.ALL_TYPES)  # my_chat_member (blok) da gəlsin
    except Exception as exc:  # noqa: BLE001
        log_error(
            bot_name,
            f"Bot dayandı: {clean_error(exc)}",
            context="Bot işə salınır",
            detail=traceback.format_exc(),
        )
        raise


def clear_errors() -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM errors")


# ---------------------------------------------------------------------------
# Botun göndərdiyi mesajlar (web paneldə "Söhbətlər")
# ---------------------------------------------------------------------------
_MEDIA_KINDS = ("photo", "video", "audio", "document", "voice", "animation", "video_note", "sticker")


def _media_fields(msg: dict) -> dict:
    """Telegram Message JSON-undan media məlumatını çıxarır."""
    for kind in _MEDIA_KINDS:
        media = msg.get(kind)
        if not media:
            continue
        if kind == "photo":  # ölçülər siyahısı — ən böyüyü sonuncudur
            media = media[-1]
        thumb = media.get("thumbnail") or media.get("thumb") or {}
        return {
            "kind": kind,
            "file_id": media.get("file_id"),
            "file_name": media.get("file_name"),
            "mime": media.get("mime_type") or ("image/jpeg" if kind == "photo" else None),
            "file_size": media.get("file_size"),
            "width": media.get("width"),
            "height": media.get("height"),
            "duration": media.get("duration"),
            "thumb_file_id": thumb.get("file_id"),
            "title": " — ".join(x for x in (media.get("performer"), media.get("title")) if x) or None,
        }
    return {"kind": "text"}


def log_outgoing(bot_name: str, msg: dict, edited: bool = False, by_admin: bool = False) -> None:
    """Botun göndərdiyi (və ya redaktə etdiyi) mesajı yazır. Heç vaxt xəta atmır."""
    try:
        chat_id = (msg.get("chat") or {}).get("id")
        message_id = msg.get("message_id")
        if chat_id is None or message_id is None:
            return
        row = {
            "ts": _now(),
            "bot": bot_name,
            "chat_id": chat_id,
            "message_id": message_id,
            "text": msg.get("text") or msg.get("caption") or ("📍 Lokasiya" if msg.get("location") else None),
            "edited_ts": _now() if edited else None,
            "by_admin": 1 if by_admin else None,  # None: redaktədə əvvəlki dəyər qalsın
            **_media_fields(msg),
        }
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        # Redaktədə: mətn yenilənir, media məlumatı (yoxdursa) əvvəlki kimi qalır
        updates = ", ".join(
            f"{c} = COALESCE(excluded.{c}, outgoing.{c})"
            for c in row if c not in ("ts", "bot", "chat_id", "message_id", "kind")
        )
        with _connect() as conn:
            conn.execute(
                f"INSERT INTO outgoing ({cols}) VALUES ({marks}) "
                f"ON CONFLICT(bot, chat_id, message_id) DO UPDATE SET {updates}, "
                f"kind = CASE WHEN excluded.kind = 'text' THEN outgoing.kind ELSE excluded.kind END",
                list(row.values()),
            )
    except Exception:  # noqa: BLE001
        pass


def mark_outgoing_deleted(bot_name: str, chat_id, message_ids) -> None:
    try:
        with _connect() as conn:
            conn.executemany(
                "UPDATE outgoing SET deleted = 1 WHERE bot = ? AND chat_id = ? AND message_id = ?",
                [(bot_name, chat_id, mid) for mid in message_ids],
            )
    except Exception:  # noqa: BLE001
        pass


def log_outgoing_unconfirmed(bot_name: str, chat_id, kind: str, text) -> None:
    """
    Fayl Telegram-a göndərildi, amma cavab vaxtında gəlmədi (timeout). Telegram faylı
    adətən yenə də çatdırır — panel bunu "təsdiqlənmədi" qeydi ilə göstərir.
    """
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO outgoing (ts, bot, chat_id, message_id, kind, text, pending) "
                "VALUES (?,?,?,?,?,?,1)",
                (_now(), bot_name, chat_id, None, kind, text),
            )
    except Exception:  # noqa: BLE001
        pass
