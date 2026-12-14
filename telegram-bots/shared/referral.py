"""
Referal sistemi və gündəlik limitlər (Video, Music, Avatar, Test botları).

• Hər istifadəçinin gündə pulsuz limiti var (məs: 10 yükləmə / 3 test).
• Dəvət linki: t.me/<bot>?start=ref_<id>. Linklə gələn hər YENİ istifadəçi
  dəvət edənin gündəlik limitini artırır (məs: +5), maksimum bonusa qədər.
• Paneldən istənilən adama: VIP (limitsiz), fərdi maksimum bonus, əl ilə bonus.

Limit paneldə söndürülübsə heç kim məhdudlaşdırılmır, amma dəvətlər yenə sayılır —
sonra yandıranda hər kəsin qazandığı bonus hazır olur.
"""

import json
from datetime import datetime, timedelta, timezone

from shared.db import _connect, _now, get_config, set_config

BOTS = ("video_bot", "music_bot", "avatar_bot", "quiz_bot")
REF_PREFIX = "ref_"

# Standart tənzimləmələr: free — gündəlik pulsuz, per_invite — hər dəvətə bonus,
# max_bonus — dəvətlə qazanıla bilən ən çox bonus (fərdi olaraq dəyişdirilə bilər)
DEFAULTS = {
    "video_bot": {"on": False, "free": 10, "per_invite": 5, "max_bonus": 50},
    "music_bot": {"on": False, "free": 10, "per_invite": 5, "max_bonus": 50},
    "avatar_bot": {"on": False, "free": 10, "per_invite": 5, "max_bonus": 50},
    "quiz_bot": {"on": False, "free": 3, "per_invite": 1, "max_bonus": 10},
}
# Telegram-da (ingiliscə) və paneldə (azərbaycanca) vahidlər
UNIT = {"video_bot": "videos", "music_bot": "songs", "avatar_bot": "downloads", "quiz_bot": "tests"}
UNIT_AZ = {"video_bot": "video", "music_bot": "mahnı", "avatar_bot": "yükləmə", "quiz_bot": "test"}

# Gün Bakı vaxtı ilə (UTC+4, yay saatı yoxdur) gecə 00:00-da yenilənir
_TZ = timezone(timedelta(hours=4))

_ready = False


def init() -> None:
    global _ready
    if _ready:
        return
    from shared import members

    members.init()  # bot_users cədvəli (dəvət edən yoxlanılır, panel siyahısı)
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS referrals (
                bot         TEXT NOT NULL,
                user_id     INTEGER NOT NULL,     -- dəvət olunan (yeni istifadəçi)
                referrer_id INTEGER NOT NULL,     -- dəvət edən
                ts          TEXT,
                PRIMARY KEY (bot, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_referrals_ref ON referrals(bot, referrer_id);
            CREATE TABLE IF NOT EXISTS ref_overrides (
                bot         TEXT NOT NULL,
                user_id     INTEGER NOT NULL,
                vip         INTEGER DEFAULT 0,    -- limitsiz
                bonus_cap   INTEGER,              -- fərdi maksimum bonus (NULL — ümumi)
                bonus_extra INTEGER DEFAULT 0,    -- admin əl ilə verdiyi bonus
                note        TEXT,
                ts          TEXT,
                PRIMARY KEY (bot, user_id)
            );
            CREATE TABLE IF NOT EXISTS usage_daily (
                bot     TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                day     TEXT NOT NULL,
                used    INTEGER DEFAULT 0,
                PRIMARY KEY (bot, user_id, day)
            );
            """
        )
    _ready = True


def today() -> str:
    return datetime.now(_TZ).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Tənzimləmələr
# ---------------------------------------------------------------------------
def _int(value, default, lo=0, hi=100000):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def settings() -> dict:
    try:
        saved = json.loads(get_config("referral_settings") or "{}")
    except ValueError:
        saved = {}
    out = {}
    for bot, d in DEFAULTS.items():
        s = saved.get(bot) or {}
        out[bot] = {
            "on": bool(s.get("on", d["on"])),
            "free": _int(s.get("free"), d["free"]),
            "per_invite": _int(s.get("per_invite"), d["per_invite"]),
            "max_bonus": _int(s.get("max_bonus"), d["max_bonus"]),
        }
    return out


def save_settings(bot: str, **values) -> dict:
    if bot not in DEFAULTS:
        raise ValueError("Naməlum bot")
    all_s = settings()
    cur = all_s[bot]
    if "on" in values:
        cur["on"] = bool(values["on"])
    for key in ("free", "per_invite", "max_bonus"):
        if values.get(key) is not None:
            cur[key] = _int(values[key], cur[key])
    set_config("referral_settings", json.dumps(all_s))
    return cur


# ---------------------------------------------------------------------------
# Dəvətlər
# ---------------------------------------------------------------------------
def parse_payload(text: str):
    """"/start ref_123" -> 123 (yoxdursa None)."""
    parts = (text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[0].split("@")[0] == "/start":
        return None
    payload = parts[1].strip()
    if not payload.startswith(REF_PREFIX):
        return None
    try:
        rid = int(payload[len(REF_PREFIX):])
    except ValueError:
        return None
    return rid if rid > 0 else None


def record(bot: str, user_id: int, referrer_id: int) -> bool:
    """
    Yeni istifadəçini dəvət edənə yazır. Yalnız: özünü dəvət etmir, dəvət edən bu botun
    istifadəçisidir və bu adam əvvəl başqası tərəfindən dəvət olunmayıb.
    """
    if bot not in DEFAULTS or not referrer_id or referrer_id == user_id:
        return False
    init()
    with _connect() as conn:
        known = conn.execute("SELECT 1 FROM bot_users WHERE bot = ? AND user_id = ?",
                             (bot, referrer_id)).fetchone()
        if not known:
            return False
        cur = conn.execute(
            "INSERT OR IGNORE INTO referrals (bot, user_id, referrer_id, ts) VALUES (?,?,?,?)",
            (bot, user_id, referrer_id, _now()))
        return cur.rowcount == 1


def invites(bot: str, user_id: int) -> int:
    init()
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM referrals WHERE bot = ? AND referrer_id = ?",
                            (bot, user_id)).fetchone()[0]


def link(bot_username: str, user_id: int) -> str:
    return f"https://t.me/{bot_username}?start={REF_PREFIX}{user_id}"


# ---------------------------------------------------------------------------
# Limit
# ---------------------------------------------------------------------------
def _override(conn, bot, user_id) -> dict:
    row = conn.execute("SELECT * FROM ref_overrides WHERE bot = ? AND user_id = ?", (bot, user_id)).fetchone()
    return dict(row) if row else {"vip": 0, "bonus_cap": None, "bonus_extra": 0, "note": None}


def _compute(s: dict, ov: dict, n_invites: int) -> dict:
    cap = ov["bonus_cap"] if ov.get("bonus_cap") is not None else s["max_bonus"]
    earned = n_invites * s["per_invite"]
    bonus = min(earned + (ov.get("bonus_extra") or 0), cap)
    vip = bool(ov.get("vip"))
    return {
        "vip": vip, "cap": cap, "earned": earned, "extra": ov.get("bonus_extra") or 0,
        "bonus": bonus, "limit": None if vip else s["free"] + bonus,
        "custom_cap": ov.get("bonus_cap"), "note": ov.get("note"),
    }


def status(bot: str, user_id: int) -> dict:
    """İstifadəçinin bugünkü vəziyyəti: limit (None — limitsiz), istifadə, qalan, dəvətlər."""
    init()
    s = settings()[bot]
    with _connect() as conn:
        ov = _override(conn, bot, user_id)
        n = conn.execute("SELECT COUNT(*) FROM referrals WHERE bot = ? AND referrer_id = ?",
                         (bot, user_id)).fetchone()[0]
        row = conn.execute("SELECT used FROM usage_daily WHERE bot = ? AND user_id = ? AND day = ?",
                           (bot, user_id, today())).fetchone()
    info = _compute(s, ov, n)
    used = row[0] if row else 0
    limited = s["on"] and info["limit"] is not None
    info.update({
        "on": s["on"], "invites": n, "used": used, "free": s["free"], "per_invite": s["per_invite"],
        "remaining": max(0, info["limit"] - used) if limited else None,
    })
    if not limited:
        info["limit"] = None
    return info


def try_use(bot: str, user_id: int, amount: int = 1, exempt: bool = False) -> bool:
    """
    Limit varsa 1 istifadə yazır (atomar). Limit bitibsə False. Uğursuz yükləmədə refund() çağır —
    istifadəçi alınmayan yükləmə üçün limit itirmir. exempt — məs: test botunun adminləri.
    """
    if bot not in DEFAULTS:
        return True
    init()
    day = today()
    s = settings()[bot]
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # eyni anda bir neçə link — limit aşılmasın
        if s["on"] and not exempt:
            ov = _override(conn, bot, user_id)
            n = conn.execute("SELECT COUNT(*) FROM referrals WHERE bot = ? AND referrer_id = ?",
                             (bot, user_id)).fetchone()[0]
            limit = _compute(s, ov, n)["limit"]
            if limit is not None:
                row = conn.execute("SELECT used FROM usage_daily WHERE bot = ? AND user_id = ? AND day = ?",
                                   (bot, user_id, day)).fetchone()
                if (row[0] if row else 0) + amount > limit:
                    return False
        conn.execute(
            "INSERT INTO usage_daily (bot, user_id, day, used) VALUES (?,?,?,?) "
            "ON CONFLICT(bot, user_id, day) DO UPDATE SET used = used + excluded.used",
            (bot, user_id, day, amount))
    return True


def refund(bot: str, user_id: int, amount: int = 1) -> None:
    init()
    with _connect() as conn:
        conn.execute("UPDATE usage_daily SET used = MAX(0, used - ?) WHERE bot = ? AND user_id = ? AND day = ?",
                     (amount, bot, user_id, today()))


# ---------------------------------------------------------------------------
# Bot mətnləri
# ---------------------------------------------------------------------------
def limit_text(bot: str, user_id: int, bot_username: str) -> str:
    st = status(bot, user_id)
    unit = UNIT.get(bot, "uses")
    if st["limit"] is None:  # limit elə bu an söndürülüb / VIP verilib
        return "Try again — your limit has been updated."
    lines = [f"⛔ You've reached today's limit ({min(st['used'], st['limit'])}/{st['limit']} {unit}). "
             "It resets at 00:00 (Baku time)."]
    if st["bonus"] < st["cap"] and st["per_invite"]:
        lines.append(f"\n🎁 Invite your friends — each new friend raises your daily limit by +{st['per_invite']}:\n"
                     f"{link(bot_username, user_id)}")
    return "\n".join(lines)


def referral_text(bot: str, user_id: int, bot_username: str) -> str:
    st = status(bot, user_id)
    unit = UNIT.get(bot, "uses")
    lines = ["🎁 <b>Invite your friends</b>\n", "Your link:", f"<code>{link(bot_username, user_id)}</code>\n",
             f"👥 Friends invited: <b>{st['invites']}</b>"]
    if st["vip"]:
        lines.append("⭐ You're a VIP — no limits.")
    elif not st["on"]:
        lines.append("✅ There's no daily limit right now — use it as much as you like.")
    else:
        lines.append(f"📊 Your daily limit: <b>{st['limit']}</b> {unit} "
                     f"({st['free']} free + {st['bonus']} bonus)")
        lines.append(f"📅 Left today: <b>{st['remaining']}</b>")
        if st["bonus"] < st["cap"] and st["per_invite"]:
            lines.append(f"\nEach new friend: +{st['per_invite']} {unit}/day (up to +{st['cap']}).")
        else:
            lines.append("\n🏆 You've reached the maximum bonus!")
    return "\n".join(lines)


def welcome_line(bot: str) -> str:
    """/start mesajına əlavə: limit yandırılıbsa, referal haqqında bir sətir."""
    s = settings().get(bot)
    if not s or not s["on"]:
        return ""
    return (f"\n\n📊 {s['free']} free {UNIT.get(bot, 'uses')} per day. "
            f"🎁 /referral — invite friends to raise your limit.")


# ---------------------------------------------------------------------------
# Panel üçün
# ---------------------------------------------------------------------------
_SORTS = {
    "invites": "invites DESC, u.last_seen DESC",
    "used": "used DESC, u.last_seen DESC",
    "last": "u.last_seen DESC",
    "vip": "COALESCE(o.vip, 0) DESC, invites DESC",
}


def panel_list(bot=None, q="", sort="invites", only="", offset=0, limit=100) -> dict:
    init()
    where, params = ["u.bot IN ({})".format(",".join("?" for _ in BOTS))], list(BOTS)
    if bot in DEFAULTS:
        where.append("u.bot = ?")
        params.append(bot)
    if q:
        q = q.strip().lstrip("@")
        where.append("(u.first_name LIKE ? OR u.last_name LIKE ? OR u.username LIKE ? OR CAST(u.user_id AS TEXT) = ?)")
        params += [f"%{q}%", f"%{q}%", f"%{q}%", q]
    if only == "special":
        where.append("(o.vip = 1 OR o.bonus_cap IS NOT NULL OR COALESCE(o.bonus_extra, 0) != 0)")
    elif only == "inviters":
        where.append("invites > 0")
    sql = " WHERE " + " AND ".join(where)
    base = """
        SELECT u.bot, u.user_id, u.username, u.first_name, u.last_name, u.last_seen, u.status,
               (SELECT COUNT(*) FROM referrals r WHERE r.bot = u.bot AND r.referrer_id = u.user_id) AS invites,
               (SELECT referrer_id FROM referrals r WHERE r.bot = u.bot AND r.user_id = u.user_id) AS invited_by,
               COALESCE((SELECT used FROM usage_daily d WHERE d.bot = u.bot AND d.user_id = u.user_id
                          AND d.day = ?), 0) AS used,
               o.vip, o.bonus_cap, o.bonus_extra, o.note
          FROM bot_users u
          LEFT JOIN ref_overrides o ON o.bot = u.bot AND o.user_id = u.user_id
    """
    day = today()
    with _connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM ({base} {sql})", [day] + params).fetchone()[0]
        rows = conn.execute(f"{base} {sql} ORDER BY {_SORTS.get(sort, _SORTS['invites'])}, u.user_id "
                            "LIMIT ? OFFSET ?", [day] + params + [limit, offset]).fetchall()
    all_s = settings()
    items = []
    for r in rows:
        r = dict(r)
        s = all_s[r["bot"]]
        ov = {"vip": r["vip"] or 0, "bonus_cap": r["bonus_cap"], "bonus_extra": r["bonus_extra"] or 0,
              "note": r["note"]}
        info = _compute(s, ov, r["invites"])
        r.update(info)
        r["on"] = s["on"]
        items.append(r)
    return {"total": total, "items": items}


def summary() -> dict:
    init()
    day = today()
    with _connect() as conn:
        per_bot = {}
        for bot in BOTS:
            per_bot[bot] = {
                "invites": conn.execute("SELECT COUNT(*) FROM referrals WHERE bot = ?", (bot,)).fetchone()[0],
                "inviters": conn.execute("SELECT COUNT(DISTINCT referrer_id) FROM referrals WHERE bot = ?",
                                         (bot,)).fetchone()[0],
                "vip": conn.execute("SELECT COUNT(*) FROM ref_overrides WHERE bot = ? AND vip = 1",
                                    (bot,)).fetchone()[0],
                "used_today": conn.execute("SELECT COALESCE(SUM(used), 0) FROM usage_daily WHERE bot = ? AND day = ?",
                                           (bot, day)).fetchone()[0],
            }
    return {"settings": settings(), "per_bot": per_bot, "day": day}


def set_override(bot: str, user_id: int, *, vip=None, bonus_cap="keep", bonus_extra=None, note=None) -> dict:
    """Panel: VIP, fərdi maksimum bonus (None — ümumi), əl ilə bonus."""
    if bot not in DEFAULTS:
        raise ValueError("Naməlum bot")
    init()
    with _connect() as conn:
        ov = _override(conn, bot, user_id)
        if vip is not None:
            ov["vip"] = 1 if vip else 0
        if bonus_cap != "keep":
            ov["bonus_cap"] = None if bonus_cap is None else _int(bonus_cap, 0)
        if bonus_extra is not None:
            ov["bonus_extra"] = _int(bonus_extra, 0, lo=-100000)
        if note is not None:
            ov["note"] = note.strip()[:200] or None
        if not ov["vip"] and ov["bonus_cap"] is None and not ov["bonus_extra"] and not ov.get("note"):
            conn.execute("DELETE FROM ref_overrides WHERE bot = ? AND user_id = ?", (bot, user_id))
        else:
            conn.execute(
                "INSERT INTO ref_overrides (bot, user_id, vip, bonus_cap, bonus_extra, note, ts) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(bot, user_id) DO UPDATE SET vip = excluded.vip, "
                "bonus_cap = excluded.bonus_cap, bonus_extra = excluded.bonus_extra, note = excluded.note, "
                "ts = excluded.ts",
                (bot, user_id, ov["vip"], ov["bonus_cap"], ov["bonus_extra"], ov.get("note"), _now()))
    return status(bot, user_id)


def give_max(bot: str, user_id: int) -> dict:
    """"Maksimum bonus ver": əl ilə bonusu elə qoyur ki, bonus fərdi/ümumi maksimuma çatsın."""
    st = status(bot, user_id)
    return set_override(bot, user_id, bonus_extra=max(0, st["cap"] - st["earned"]))


def reset_today(bot: str, user_id: int) -> dict:
    init()
    with _connect() as conn:
        conn.execute("DELETE FROM usage_daily WHERE bot = ? AND user_id = ? AND day = ?", (bot, user_id, today()))
    return status(bot, user_id)


def invited_list(bot: str, user_id: int) -> list:
    """Bu adamın dəvət etdikləri (panel)."""
    init()
    with _connect() as conn:
        rows = conn.execute(
            """SELECT r.user_id, r.ts, u.first_name, u.last_name, u.username, u.status
                 FROM referrals r LEFT JOIN bot_users u ON u.bot = r.bot AND u.user_id = r.user_id
                WHERE r.bot = ? AND r.referrer_id = ? ORDER BY r.ts DESC LIMIT 200""", (bot, user_id)).fetchall()
    return [dict(r) for r in rows]


async def notify_referrer(bot_api, bot: str, referrer_id: int, new_user) -> None:
    """Dəvət edənə xəbər: dostu qoşuldu, limiti artdı."""
    st = status(bot, referrer_id)
    name = (getattr(new_user, "first_name", None) or "A friend").strip()[:40]
    unit = UNIT.get(bot, "uses")
    text = f"🎉 {name} joined with your invite link! (Total invites: {st['invites']})"
    prev = min(max(0, st["earned"] - st["per_invite"]) + st["extra"], st["cap"])
    if st["vip"]:
        pass
    elif st["bonus"] <= prev:
        text += "\n🏆 You're already at the maximum bonus."
    elif st["on"]:
        text += f"\n📊 Your daily limit went up by +{st['bonus'] - prev} — now: {st['limit']} {unit}."
    else:
        text += f"\n🎁 Your bonus: +{st['bonus']} {unit}/day."
    await bot_api.send_message(referrer_id, text)


# ---------------------------------------------------------------------------
# Botlarda istifadə
# ---------------------------------------------------------------------------
async def cmd_referal(update, context) -> None:  # noqa: ANN001
    """/referal komandası — bütün botlarda eyni."""
    from telegram.constants import ParseMode

    bot = getattr(context.bot, "bot_name", None)
    await update.effective_message.reply_text(
        referral_text(bot, update.effective_user.id, context.bot.username),
        parse_mode=ParseMode.HTML, disable_web_page_preview=True)


async def gate(update, context, amount: int = 1, exempt: bool = False) -> bool:
    """
    Yükləmədən əvvəl: limit varsa 1 istifadə yazır və True qaytarır; bitibsə istifadəçiyə
    dəvət linki ilə mesaj göndərir və False qaytarır. Yükləmə alınmasa — refund().
    """
    bot = getattr(context.bot, "bot_name", None)
    uid = update.effective_user.id
    if try_use(bot, uid, amount, exempt=exempt):
        return True
    await update.effective_message.reply_text(limit_text(bot, uid, context.bot.username),
                                              disable_web_page_preview=True)
    return False
