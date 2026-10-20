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
        if getattr(update, "message", None):
            log_message(bot_name, update.message)

    return _logger
