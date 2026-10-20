"""
Bütün botlara gələn mesajları qeyd edən sadə SQLite bazası.
3 bot + web panel eyni bazanı paylaşır.
"""

import os
import sqlite3
from datetime import datetime, timezone

from shared.utils import URL_REGEX, detect_platform, extract_url

# Baza faylının yeri (layihə kökündə bots.db). BOTS_DB ilə dəyişilə bilər.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("BOTS_DB") or os.path.join(_PROJECT_ROOT, "bots.db")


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
        kind, platform = _classify(text)
        with _connect() as conn:
            conn.execute(
                "INSERT INTO events "
                "(ts, bot, user_id, username, first_name, chat_id, kind, text, platform) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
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
                await message.reply_text("🚫 Siz bu botda bloklanmısınız.")
            except Exception:  # noqa: BLE001
                pass
            raise ApplicationHandlerStop  # sonrakı handler-lər işləməsin

    return _logger
