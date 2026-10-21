"""
"Evə çatdım" botunun məlumatları (eyni bots.db faylında, ayrıca cədvəllər).

Səfərlər bazada saxlanır — bot yenidən başlasa da aktiv səfərlər və həyəcanlar itmir.
Koordinatlar yalnız səfər davam edərkən saxlanır, səfər bitən kimi silinir.
"""

import math
import secrets
import time

from shared.db import _connect, init_db

MAX_CONTACTS = 5
INVITE_TTL = 24 * 3600
POINT_STEP_M = 15        # marşrut üçün nöqtə bu qədər yerdəyişmədən sonra yazılır
MAX_POINTS = 3000        # çox olsa seyrəldilir (hər ikincisi silinir)

# Aktiv səfər statusları: active -> (vaxt bitdi / tərpənmir) warned -> alarm
ACTIVE = ("active", "warned", "alarm")


def init() -> None:
    init_db()
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS safety_users (
                user_id     INTEGER PRIMARY KEY,
                first_name  TEXT,
                username    TEXT,
                home_lat    REAL,
                home_lon    REAL,
                duress_word TEXT,               -- gizli SOS sözü (kiçik hərflə)
                notify_trip INTEGER DEFAULT 0,  -- yola çıxanda / çatanda kontaktlara yaz
                grace_min   INTEGER DEFAULT 5   -- vaxt bitəndən sonra cavab gözləmə müddəti
            );
            CREATE TABLE IF NOT EXISTS safety_contacts (
                owner_id   INTEGER NOT NULL,    -- qorunan adam
                contact_id INTEGER NOT NULL,    -- ona xəbər veriləcək adam
                created    REAL,
                PRIMARY KEY (owner_id, contact_id)
            );
            CREATE TABLE IF NOT EXISTS safety_invites (
                code     TEXT PRIMARY KEY,
                owner_id INTEGER NOT NULL,
                created  REAL
            );
            CREATE TABLE IF NOT EXISTS safety_trips (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      INTEGER NOT NULL,
                status       TEXT NOT NULL,     -- active | warned | alarm | done | cancelled
                reason       TEXT,              -- timeout | still | sos | duress
                silent       INTEGER DEFAULT 0, -- gizli SOS: istifadəçiyə heç nə göstərilmir
                started      REAL,
                deadline     REAL,
                warned_at    REAL,
                alarm_at     REAL,
                ended        REAL,
                last_lat     REAL,
                last_lon     REAL,
                last_loc_at  REAL,
                live         INTEGER DEFAULT 0,
                anchor_lat   REAL,              -- tərpənməni ölçmək üçün son "yer"
                anchor_lon   REAL,
                moved_at     REAL,
                left_home    INTEGER DEFAULT 0,
                last_forward REAL,              -- həyəcanda kontaktlara son lokasiya göndərişi
                last_map     REAL               -- həyəcanda kontaktlara son marşrut xəritəsi
            );
            CREATE INDEX IF NOT EXISTS idx_safety_trips_status ON safety_trips(status);
            -- Səfərdə keçilən yol (yalnız səfər davam edərkən saxlanır)
            CREATE TABLE IF NOT EXISTS safety_points (
                trip_id INTEGER NOT NULL,
                ts      REAL,
                lat     REAL,
                lon     REAL
            );
            CREATE INDEX IF NOT EXISTS idx_safety_points_trip ON safety_points(trip_id);
            """
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(safety_trips)")}
        if "last_map" not in columns:
            conn.execute("ALTER TABLE safety_trips ADD COLUMN last_map REAL")
        # Bitmiş səfərlərdən qalmış nöqtələr (məs: bot səfər bitəndə çökübsə)
        conn.execute(
            f"DELETE FROM safety_points WHERE trip_id NOT IN "
            f"(SELECT id FROM safety_trips WHERE status IN {ACTIVE})"
        )


# ---------------------------------------------------------------------------
# İstifadəçilər
# ---------------------------------------------------------------------------
def touch_user(user) -> None:
    """Telegram istifadəçisinin adını yeniləyir (kontaktlara ad ilə yazmaq üçün)."""
    with _connect() as conn:
        conn.execute(
            "INSERT INTO safety_users (user_id, first_name, username) VALUES (?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET first_name = excluded.first_name, username = excluded.username",
            (user.id, user.first_name, user.username),
        )


def get_user(user_id: int) -> dict:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM safety_users WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else {"user_id": user_id, "grace_min": 5, "notify_trip": 0}


def update_user(user_id: int, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO safety_users (user_id) VALUES (?)", (user_id,))
        conn.execute(f"UPDATE safety_users SET {cols} WHERE user_id = ?", (*fields.values(), user_id))


def display_name(user: dict) -> str:
    return user.get("first_name") or (f"@{user['username']}" if user.get("username") else f"ID {user['user_id']}")


# ---------------------------------------------------------------------------
# Kontaktlar və dəvətlər
# ---------------------------------------------------------------------------
def contacts(owner_id: int) -> list:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT u.* FROM safety_contacts c LEFT JOIN safety_users u ON u.user_id = c.contact_id "
            "WHERE c.owner_id = ? ORDER BY c.created",
            (owner_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def protecting(contact_id: int) -> list:
    """Bu adamı kontakt kimi əlavə edənlər."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT u.* FROM safety_contacts c LEFT JOIN safety_users u ON u.user_id = c.owner_id "
            "WHERE c.contact_id = ? ORDER BY c.created",
            (contact_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def is_contact(owner_id: int, contact_id: int) -> bool:
    with _connect() as conn:
        return conn.execute(
            "SELECT 1 FROM safety_contacts WHERE owner_id = ? AND contact_id = ?", (owner_id, contact_id)
        ).fetchone() is not None


def add_contact(owner_id: int, contact_id: int) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO safety_contacts (owner_id, contact_id, created) VALUES (?,?,?)",
            (owner_id, contact_id, time.time()),
        )


def remove_contact(owner_id: int, contact_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM safety_contacts WHERE owner_id = ? AND contact_id = ?", (owner_id, contact_id))


def create_invite(owner_id: int) -> str:
    code = secrets.token_urlsafe(9)
    with _connect() as conn:
        conn.execute("DELETE FROM safety_invites WHERE created < ?", (time.time() - INVITE_TTL,))
        conn.execute("INSERT INTO safety_invites (code, owner_id, created) VALUES (?,?,?)", (code, owner_id, time.time()))
    return code


def invite_owner(code: str):
    """Dəvətin sahibi (vaxtı keçibsə və ya yoxdursa None)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT owner_id FROM safety_invites WHERE code = ? AND created >= ?",
            (code, time.time() - INVITE_TTL),
        ).fetchone()
    return row[0] if row else None


def drop_invite(code: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM safety_invites WHERE code = ?", (code,))


# ---------------------------------------------------------------------------
# Səfərlər
# ---------------------------------------------------------------------------
def active_trip(user_id: int):
    with _connect() as conn:
        row = conn.execute(
            f"SELECT * FROM safety_trips WHERE user_id = ? AND status IN {ACTIVE} ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def active_trips() -> list:
    with _connect() as conn:
        rows = conn.execute(f"SELECT * FROM safety_trips WHERE status IN {ACTIVE}").fetchall()
    return [dict(r) for r in rows]


def start_trip(user_id: int, minutes: int, status: str = "active", **fields) -> dict:
    now = time.time()
    row = {"user_id": user_id, "status": status, "started": now, "deadline": now + minutes * 60, "moved_at": now, **fields}
    cols = ", ".join(row)
    with _connect() as conn:
        cur = conn.execute(f"INSERT INTO safety_trips ({cols}) VALUES ({', '.join('?' for _ in row)})", list(row.values()))
        trip_id = cur.lastrowid
    return get_trip(trip_id)


def get_trip(trip_id: int) -> dict:
    with _connect() as conn:
        return dict(conn.execute("SELECT * FROM safety_trips WHERE id = ?", (trip_id,)).fetchone())


def update_trip(trip_id: int, **fields) -> dict:
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute(f"UPDATE safety_trips SET {cols} WHERE id = ?", (*fields.values(), trip_id))
    return get_trip(trip_id)


def end_trip(trip_id: int, status: str = "done") -> None:
    """Səfəri bitirir, koordinatları və keçilən yolu silir (məxfilik)."""
    update_trip(
        trip_id, status=status, ended=time.time(),
        last_lat=None, last_lon=None, anchor_lat=None, anchor_lon=None,
    )
    with _connect() as conn:
        conn.execute("DELETE FROM safety_points WHERE trip_id = ?", (trip_id,))


def add_point(trip_id: int, lat: float, lon: float) -> None:
    """Marşruta nöqtə əlavə edir (əvvəlkindən ən az POINT_STEP_M uzaqdırsa)."""
    with _connect() as conn:
        last = conn.execute(
            "SELECT lat, lon FROM safety_points WHERE trip_id = ? ORDER BY rowid DESC LIMIT 1", (trip_id,)
        ).fetchone()
        if last and distance_m(last[0], last[1], lat, lon) < POINT_STEP_M:
            return
        conn.execute("INSERT INTO safety_points (trip_id, ts, lat, lon) VALUES (?,?,?,?)",
                     (trip_id, time.time(), lat, lon))
        count = conn.execute("SELECT COUNT(*) FROM safety_points WHERE trip_id = ?", (trip_id,)).fetchone()[0]
        if count > MAX_POINTS:  # başlanğıc və son nöqtə qalır, aradakılar seyrəlir
            conn.execute(
                "DELETE FROM safety_points WHERE trip_id = ? AND rowid % 2 = 0 AND rowid NOT IN "
                "(SELECT MIN(rowid) FROM safety_points WHERE trip_id = ? UNION "
                " SELECT MAX(rowid) FROM safety_points WHERE trip_id = ?)",
                (trip_id, trip_id, trip_id),
            )


def points(trip_id: int) -> list:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT ts, lat, lon FROM safety_points WHERE trip_id = ? ORDER BY rowid", (trip_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def route_length_m(pts) -> float:
    return sum(distance_m(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(pts, pts[1:]))


# ---------------------------------------------------------------------------
def distance_m(lat1, lon1, lat2, lon2) -> float:
    """İki nöqtə arasındakı məsafə (metr)."""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
