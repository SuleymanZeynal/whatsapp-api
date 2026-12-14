"""
Botların istifadəçiləri: kim nə vaxt ilk dəfə başladıb, neçə dəfə /start yazıb, son nə vaxt
istifadə edib, botu bloklayıbmı (Telegram bunu my_chat_member yeniləməsi ilə xəbər verir).

Bütün botlarda run_bot() bu izləyicini avtomatik qoşur — botların öz kodu dəyişmir.
"""

from shared.db import _connect, _now, get_config, init_db, set_config

_ready = False


def init() -> None:
    global _ready
    if _ready:
        return
    init_db()
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS bot_users (
                bot         TEXT NOT NULL,
                user_id     INTEGER NOT NULL,
                username    TEXT,
                first_name  TEXT,
                last_name   TEXT,
                language    TEXT,
                is_premium  INTEGER,
                first_seen  TEXT,               -- ilk dəfə başladıb / yazıb
                last_seen   TEXT,               -- son istifadə (mesaj və ya düymə)
                starts      INTEGER DEFAULT 0,  -- /start sayı (ilk + yenidən başlatmalar)
                messages    INTEGER DEFAULT 0,
                actions     INTEGER DEFAULT 0,  -- düymə basmaları
                status      TEXT DEFAULT 'active',  -- active | blocked (botu bloklayıb) | deleted (hesab silinib)
                status_ts   TEXT,
                blocks      INTEGER DEFAULT 0,  -- neçə dəfə bloklayıb
                PRIMARY KEY (bot, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_bot_users_seen ON bot_users(last_seen);
            CREATE TABLE IF NOT EXISTS bot_user_log (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                bot     TEXT,
                user_id INTEGER,
                ts      TEXT,
                event   TEXT                    -- first_start | start | block | unblock | deleted
            );
            CREATE INDEX IF NOT EXISTS idx_bot_user_log ON bot_user_log(bot, user_id);
            """
        )
    if not get_config("bot_users_backfilled"):
        _backfill()
        set_config("bot_users_backfilled", "1")
    _ready = True


def _backfill() -> None:
    """Köhnə mesajlardan (events) istifadəçi siyahısını bir dəfəlik qurur."""
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO bot_users (bot, user_id, username, first_name, first_seen, last_seen,
                                             starts, messages, status)
            SELECT g.bot, g.chat_id, e.username, e.first_name, g.first_seen, g.last_seen,
                   g.starts, g.messages, 'active'
              FROM (SELECT bot, chat_id, MIN(ts) AS first_seen, MAX(ts) AS last_seen, MAX(id) AS last_id,
                           COUNT(*) AS messages, SUM(text LIKE '/start%') AS starts
                      FROM events WHERE chat_id > 0 GROUP BY bot, chat_id) g
              JOIN events e ON e.id = g.last_id
            """
        )
        has_unreachable = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'broadcast_unreachable'").fetchone()
        if has_unreachable:  # toplu mesajda 403 alınanlar — botu bloklayıb
            conn.execute(
                """
                UPDATE bot_users SET status = 'blocked', blocks = 1,
                       status_ts = (SELECT u.ts FROM broadcast_unreachable u
                                     WHERE u.bot = bot_users.bot AND u.chat_id = bot_users.user_id)
                 WHERE EXISTS (SELECT 1 FROM broadcast_unreachable u
                                WHERE u.bot = bot_users.bot AND u.chat_id = bot_users.user_id
                                  AND u.ts >= bot_users.last_seen)
                """
            )


def _log(conn, bot, user_id, event, ts) -> None:
    conn.execute("INSERT INTO bot_user_log (bot, user_id, ts, event) VALUES (?,?,?,?)", (bot, user_id, ts, event))


def touch(bot: str, user, *, message: bool = False, start: bool = False, action: bool = False) -> bool:
    """İstifadəçi bota yazdı və ya düymə basdı. -> True, əgər bu botda tamamilə yeni istifadəçidirsə."""
    init()
    now = _now()
    with _connect() as conn:
        row = conn.execute("SELECT status, starts, messages, actions FROM bot_users WHERE bot = ? AND user_id = ?",
                           (bot, user.id)).fetchone()
        is_new = row is None or not (row["starts"] or row["messages"] or row["actions"])
        if row and row["status"] != "active":  # yazırsa, bloku açıb
            _log(conn, bot, user.id, "unblock", now)
        if start:
            _log(conn, bot, user.id, "start" if row and row["starts"] else "first_start", now)
        conn.execute(
            """
            INSERT INTO bot_users (bot, user_id, username, first_name, last_name, language, is_premium,
                                   first_seen, last_seen, starts, messages, actions, status, status_ts)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'active', ?)
            ON CONFLICT(bot, user_id) DO UPDATE SET
                username = excluded.username, first_name = excluded.first_name,
                last_name = excluded.last_name,
                language = COALESCE(excluded.language, bot_users.language),
                is_premium = excluded.is_premium,
                last_seen = excluded.last_seen,
                starts = bot_users.starts + excluded.starts,
                messages = bot_users.messages + excluded.messages,
                actions = bot_users.actions + excluded.actions,
                status_ts = CASE WHEN bot_users.status = 'active' THEN bot_users.status_ts ELSE excluded.last_seen END,
                status = 'active'
            """,
            (bot, user.id, getattr(user, "username", None), getattr(user, "first_name", None),
             getattr(user, "last_name", None), getattr(user, "language_code", None),
             1 if getattr(user, "is_premium", False) else 0, now, now,
             int(start), int(message), int(action), now),
        )
    return is_new


def set_status(bot: str, user_id: int, status: str, user=None) -> None:
    """
    status: blocked (botu bloklayıb), active (bloku açıb), deleted (hesab silinib).
    Mənbə: Telegram-ın my_chat_member yeniləməsi və ya mesaj göndərərkən 403 xətası.
    """
    init()
    now = _now()
    with _connect() as conn:
        row = conn.execute("SELECT status FROM bot_users WHERE bot = ? AND user_id = ?", (bot, user_id)).fetchone()
        if row and row["status"] == status:
            return
        event = {"blocked": "block", "active": "unblock", "deleted": "deleted"}[status]
        if row or status == "active" or user is not None:
            _log(conn, bot, user_id, event, now)
        if row:
            conn.execute(
                "UPDATE bot_users SET status = ?, status_ts = ?, blocks = blocks + ? WHERE bot = ? AND user_id = ?",
                (status, now, int(status == "blocked"), bot, user_id))
        elif user is not None:
            conn.execute(
                "INSERT INTO bot_users (bot, user_id, username, first_name, last_name, language, is_premium, "
                "first_seen, last_seen, status, status_ts, blocks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (bot, user_id, getattr(user, "username", None), getattr(user, "first_name", None),
                 getattr(user, "last_name", None), getattr(user, "language_code", None),
                 1 if getattr(user, "is_premium", False) else 0, now, now, status, now, int(status == "blocked")))


def status_from_error(description: str):
    """Telegram xəta mətnindən: botu bloklayıb / hesab silinib."""
    desc = (description or "").lower()
    if "deactivated" in desc:
        return "deleted"
    if "blocked by the user" in desc:
        return "blocked"
    return None


def track(bot: str, update) -> "dict | None":
    """Hər Telegram yeniləməsi üçün (yalnız şəxsi söhbətlər). Dəvətlə yeni gələn olsa {referrer, user} qaytarır."""
    chat = getattr(update, "effective_chat", None)
    user = getattr(update, "effective_user", None)
    if not user or not chat or chat.type != "private" or getattr(user, "is_bot", False):
        return
    member = getattr(update, "my_chat_member", None)
    if member:
        new = member.new_chat_member.status
        if new in ("kicked", "left"):
            set_status(bot, user.id, "blocked", user)
        elif new == "member":
            set_status(bot, user.id, "active", user)
        return
    message = getattr(update, "message", None)
    if message:
        text = message.text or ""
        is_start = text.split("@")[0].split(" ")[0] == "/start"
        is_new = touch(bot, user, message=True, start=is_start)
        if is_start and is_new:  # dəvət linki ilə gələn yeni istifadəçi
            from shared import referral

            referrer = referral.parse_payload(text)
            if referrer and referral.record(bot, user.id, referrer):
                return {"referrer": referrer, "user": user}
    elif getattr(update, "callback_query", None):
        touch(bot, user, action=True)
    elif getattr(update, "edited_message", None):  # məs: canlı lokasiya yenilənir
        touch(bot, user)


def make_tracker(bot_name: str):
    """Application-a qoşulan handler (TypeHandler(Update, ...), ən əvvəlki qrup)."""

    async def _tracker(update, context):  # noqa: ANN001
        try:
            joined = track(bot_name, update)
        except Exception:  # noqa: BLE001 — izləmə heç vaxt botu dayandırmamalıdır
            return
        if joined:
            try:
                from shared import referral

                await referral.notify_referrer(context.bot, bot_name, joined["referrer"], joined["user"])
            except Exception:  # noqa: BLE001 — dəvət edən botu bloklayıb və s.
                pass

    return _tracker


# ---------------------------------------------------------------------------
# Panel üçün
# ---------------------------------------------------------------------------
_SORTS = {
    "last": "u.last_seen DESC",
    "first": "u.first_seen DESC",
    "oldest": "u.first_seen ASC",
    "messages": "u.messages + u.actions DESC",
    "starts": "u.starts DESC",
    "blocked": "u.status_ts DESC",
}


def _filters(bot=None, status=None, q="", panel_blocked=frozenset(), days_ago=None):
    where, params = [], []
    if bot:
        where.append("u.bot = ?")
        params.append(bot)
    if status in ("active", "blocked", "deleted"):
        where.append("u.status = ?")
        params.append(status)
    elif status == "inactive" and days_ago:  # 30 gündən çoxdur yazmayıb, amma bloklamayıb
        where.append("u.status = 'active' AND u.last_seen < ?")
        params.append(days_ago)
    elif status == "panel":
        ids = sorted(panel_blocked) or [0]
        where.append(f"u.user_id IN ({','.join('?' for _ in ids)})")
        params += ids
    if q:
        q = q.lstrip("@")
        where.append("(u.first_name LIKE ? OR u.last_name LIKE ? OR u.username LIKE ? OR CAST(u.user_id AS TEXT) = ?)")
        params += [f"%{q}%", f"%{q}%", f"%{q}%", q]
    return (" WHERE " + " AND ".join(where)) if where else "", params


def query(bot=None, status=None, q="", sort="last", offset=0, limit=100, panel_blocked=frozenset(),
          days_ago=None) -> dict:
    init()
    sql, params = _filters(bot, status, q, panel_blocked, days_ago)
    with _connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM bot_users u{sql}", params).fetchone()[0]
        rows = conn.execute(
            f"""SELECT u.*, (SELECT COUNT(*) FROM bot_users o WHERE o.user_id = u.user_id) AS bots_count
                  FROM bot_users u{sql} ORDER BY {_SORTS.get(sort, _SORTS['last'])}, u.user_id
                 LIMIT ? OFFSET ?""",
            params + [limit, offset],
        ).fetchall()
    items = [dict(r) for r in rows]
    for it in items:
        it["panel_blocked"] = it["user_id"] in panel_blocked
    return {"total": total, "items": items}


def summary(bot=None, week_ago=None, month_ago=None) -> dict:
    init()
    sql, params = ("WHERE bot = ?", [bot]) if bot else ("", [])
    with _connect() as conn:
        r = conn.execute(
            f"""SELECT COUNT(*) AS total,
                       COUNT(DISTINCT user_id) AS people,
                       SUM(status = 'active') AS active,
                       SUM(status = 'blocked') AS blocked,
                       SUM(status = 'deleted') AS deleted,
                       SUM(first_seen >= ?) AS new_week,
                       SUM(last_seen >= ?) AS active_week,
                       SUM(status = 'active' AND last_seen < ?) AS inactive
                  FROM bot_users {sql}""",
            [week_ago, week_ago, month_ago] + params,
        ).fetchone()
        per_bot = {row["bot"]: {"total": row["n"], "blocked": row["b"]} for row in conn.execute(
            "SELECT bot, COUNT(*) AS n, SUM(status = 'blocked') AS b FROM bot_users GROUP BY bot")}
    return {**{k: (r[k] or 0) for k in r.keys()}, "per_bot": per_bot}


def detail(user_id: int) -> dict:
    """Bir istifadəçinin bütün botlardakı qeydləri və tarixçəsi (başlatma, blok, blok açma)."""
    init()
    with _connect() as conn:
        bots = [dict(r) for r in conn.execute(
            "SELECT * FROM bot_users WHERE user_id = ? ORDER BY first_seen", (user_id,))]
        log = [dict(r) for r in conn.execute(
            "SELECT bot, ts, event FROM bot_user_log WHERE user_id = ? ORDER BY id DESC LIMIT 100", (user_id,))]
    return {"bots": bots, "log": log}


def names(bot: str, user_ids) -> dict:
    """user_id -> {first_name, last_name, username} (paneldə adları göstərmək üçün)."""
    ids = sorted({int(i) for i in user_ids})
    if not ids:
        return {}
    init()
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT user_id, first_name, last_name, username FROM bot_users WHERE bot = ? "
            f"AND user_id IN ({','.join('?' for _ in ids)})", [bot] + ids).fetchall()
    return {r["user_id"]: {"first_name": r["first_name"], "last_name": r["last_name"], "username": r["username"]}
            for r in rows}


def search_ids(bot: str, q: str) -> list:
    """Ad, @username və ya ID ilə axtarış -> user_id-lər."""
    init()
    q = q.strip().lstrip("@")
    with _connect() as conn:
        rows = conn.execute(
            "SELECT user_id FROM bot_users WHERE bot = ? AND (first_name LIKE ? OR last_name LIKE ? OR username LIKE ? "
            "OR CAST(user_id AS TEXT) = ?)", (bot, f"%{q}%", f"%{q}%", f"%{q}%", q)).fetchall()
    return [r[0] for r in rows]
