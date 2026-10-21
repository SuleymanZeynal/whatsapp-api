"""
Toplu mesaj: seçilmiş botların bütün istifadəçilərinə mesaj (mətn, fayl, link düyməsi).

• Alıcılar — botlara yazmış istifadəçilər (events cədvəli), paneldə bloklananlar çıxılır
• Eyni adam bir neçə botdan istifadə edirsə, mesajı hər botdan alır (istəyə görə: yalnız bir dəfə)
• Botu bloklamış / hesabı silinmiş istifadəçilər yadda saxlanılır — yenidən yazana qədər onlara göndərilmir
• Telegram limitinə görə saniyədə ~25 mesaj; "Too Many Requests" gələndə gözləyib təkrar edir
• Fonda işləyir, irəliləyiş bazada saxlanılır, istənilən vaxt dayandırmaq olar
"""

import io
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from shared import members
from shared.db import _connect, blocked_ids, init_db, log_outgoing

SEND_DELAY = 0.04            # ~25 mesaj/saniyə (Telegram: bütün çatlara ~30/san)
MAX_RETRIES = 5
NAME_PLACEHOLDER = "{ad}"
_FILE_FIELDS = ("photo", "video", "animation", "audio", "document")
_cancel: set = set()
_lock = threading.Lock()


def send_method(mime: str, size: int):
    """Faylın növünə görə Telegram metodu və sahəsi: şəkil, video, audio və ya sənəd."""
    if mime.startswith("image/") and mime != "image/gif" and size <= 10 * 1024 * 1024:
        return "sendPhoto", "photo"
    if mime == "image/gif":
        return "sendAnimation", "animation"
    if mime.startswith("video/"):
        return "sendVideo", "video"
    if mime.startswith("audio/"):
        return "sendAudio", "audio"
    return "sendDocument", "document"


def init() -> None:
    init_db()
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS broadcasts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                created     TEXT,
                finished    TEXT,
                bots        TEXT,            -- JSON
                days        INTEGER,         -- yalnız son N gündə aktiv olanlar (0 = hamı)
                dedupe      INTEGER,
                text        TEXT,
                html        INTEGER,
                file_name   TEXT,
                button_text TEXT,
                button_url  TEXT,
                total       INTEGER DEFAULT 0,
                sent        INTEGER DEFAULT 0,
                blocked     INTEGER DEFAULT 0,   -- botu bloklayıb / hesabı silinib
                failed      INTEGER DEFAULT 0,
                status      TEXT,                -- running | done | cancelled | error | interrupted
                error       TEXT
            );
            CREATE TABLE IF NOT EXISTS broadcast_unreachable (
                bot     TEXT,
                chat_id INTEGER,
                ts      TEXT,
                reason  TEXT,
                PRIMARY KEY (bot, chat_id)
            );
            """
        )
        # Panel yenidən başladılıbsa, yarımçıq qalan göndərişlər artıq işləmir
        conn.execute("UPDATE broadcasts SET status = 'interrupted', finished = ? WHERE status = 'running'", (_now(),))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# ---------------------------------------------------------------------------
# Alıcılar
# ---------------------------------------------------------------------------
def audience(bots, days: int = 0, dedupe: bool = False) -> dict:
    """{"recipients": [...], "per_bot": {...}, "excluded": {...}}"""
    bots = [b for b in bots if b]
    if not bots:
        return {"recipients": [], "per_bot": {}, "excluded": {"blocked": 0, "unreachable": 0, "duplicates": 0}}
    marks = ",".join("?" for _ in bots)
    params = list(bots)
    since = ""
    if days:
        since = "AND ts >= ?"
        params.append((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds"))
    with _connect() as conn:
        rows = conn.execute(
            f"""
            WITH last AS (
                SELECT bot, chat_id, MAX(ts) AS last_ts, MAX(id) AS last_id
                  FROM events WHERE chat_id > 0 AND bot IN ({marks}) {since}
                 GROUP BY bot, chat_id
            )
            SELECT l.bot, l.chat_id, l.last_ts, e.user_id, e.first_name, e.username,
                   u.ts AS unreachable_ts
              FROM last l
              JOIN events e ON e.id = l.last_id
              LEFT JOIN broadcast_unreachable u ON u.bot = l.bot AND u.chat_id = l.chat_id
            """,
            params,
        ).fetchall()
    blocked = blocked_ids()
    excluded = {"blocked": 0, "unreachable": 0, "duplicates": 0}
    candidates = []
    for r in rows:
        if (r["user_id"] or r["chat_id"]) in blocked:
            excluded["blocked"] += 1
        elif r["unreachable_ts"] and r["unreachable_ts"] >= r["last_ts"]:
            excluded["unreachable"] += 1  # botu bloklayıb və o vaxtdan bəri yazmayıb
        else:
            candidates.append(dict(r))
    if dedupe:
        best = {}
        for r in candidates:
            prev = best.get(r["chat_id"])
            if prev is None or r["last_ts"] > prev["last_ts"]:
                best[r["chat_id"]] = r
        excluded["duplicates"] = len(candidates) - len(best)
        candidates = list(best.values())
    per_bot = {b: 0 for b in bots}
    for r in candidates:
        per_bot[r["bot"]] += 1
    candidates.sort(key=lambda r: (r["bot"], r["chat_id"]))
    return {"recipients": candidates, "per_bot": per_bot, "excluded": excluded}


# ---------------------------------------------------------------------------
# Göndəriş
# ---------------------------------------------------------------------------
def personalize(text: str, first_name) -> str:
    return (text or "").replace(NAME_PLACEHOLDER, first_name or "dost")


def create(bots, days, dedupe, text, html, file_name, button_text, button_url, total) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO broadcasts (created, bots, days, dedupe, text, html, file_name, button_text, button_url, "
            "total, status) VALUES (?,?,?,?,?,?,?,?,?,?, 'running')",
            (_now(), json.dumps(bots), days, int(dedupe), text, int(html), file_name, button_text, button_url, total),
        )
        return cur.lastrowid


def update(job_id: int, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute(f"UPDATE broadcasts SET {cols} WHERE id = ?", (*fields.values(), job_id))


def get(job_id: int):
    with _connect() as conn:
        row = conn.execute("SELECT * FROM broadcasts WHERE id = ?", (job_id,)).fetchone()
    return _row(row) if row else None


def history(limit: int = 20) -> list:
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM broadcasts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


def _row(r) -> dict:
    d = dict(r)
    d["bots"] = json.loads(d["bots"] or "[]")
    return d


def cancel(job_id: int) -> None:
    with _lock:
        _cancel.add(job_id)


def _mark_unreachable(bot: str, chat_id: int, reason: str) -> None:
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO broadcast_unreachable (bot, chat_id, ts, reason) VALUES (?,?,?,?)",
                     (bot, chat_id, _now(), reason))
    status = members.status_from_error(reason)
    if status:  # İstifadəçilər səhifəsində "botu bloklayıb"
        members.set_status(bot, chat_id, status)


def _file_id(result: dict, field: str):
    media = result.get(field)
    if isinstance(media, list):  # şəkil: ölçülər siyahısı
        media = media[-1] if media else None
    return (media or {}).get("file_id")


def run(job_id: int, recipients: list, tokens: dict, payload: dict, sleep=time.sleep) -> None:
    """
    payload: text, html, button_text, button_url, file (bytes|None), file_name, mime.
    Fonda (ayrıca axında) işləyir; nəticələr bazaya yazılır.
    """
    counts = {"sent": 0, "blocked": 0, "failed": 0}
    file_ids = {}  # file_id hər bot üçün ayrıdır — hər botda yalnız bir dəfə yüklənir
    markup = None
    if payload.get("button_text") and payload.get("button_url"):
        markup = json.dumps({"inline_keyboard": [[{"text": payload["button_text"], "url": payload["button_url"]}]]})
    method = field = None
    if payload.get("file"):
        method, field = send_method(payload.get("mime") or "", len(payload["file"]))
    last_error, network_errors, status, error = None, 0, "done", None

    for i, r in enumerate(recipients):
        with _lock:
            if job_id in _cancel:
                _cancel.discard(job_id)
                status = "cancelled"
                break
        bot, chat_id = r["bot"], r["chat_id"]
        text = personalize(payload.get("text"), r.get("first_name"))
        data = {"chat_id": chat_id}
        if payload.get("html"):
            data["parse_mode"] = "HTML"
        if markup:
            data["reply_markup"] = markup
        files = None
        if method:
            endpoint = method
            if text:
                data["caption"] = text
            if file_ids.get(bot):
                data[field] = file_ids[bot]
            else:
                files = {field: (payload.get("file_name") or "fayl", io.BytesIO(payload["file"]),
                                 payload.get("mime") or "application/octet-stream")}
            if method == "sendVideo":
                data["supports_streaming"] = "true"
        else:
            endpoint = "sendMessage"
            data["text"] = text

        outcome = None
        url = f"https://api.telegram.org/bot{tokens[bot]}/{endpoint}"
        for _attempt in range(MAX_RETRIES):
            try:
                resp = requests.post(url, data=data, files=files,
                                     timeout=(15, 300 if files else 60))
                body = resp.json()
                network_errors = 0
            except Exception as exc:  # noqa: BLE001 — şəbəkə xətası (token URL-də olduğu üçün mətni saxlamırıq)
                network_errors += 1
                last_error = f"Telegram-a qoşulmaq alınmadı ({type(exc).__name__})"
                outcome = "failed"
                break
            if body.get("ok"):
                outcome = "sent"
                result = body["result"]
                log_outgoing(bot, result, by_admin=True)  # Söhbətlərdə "Admin" nişanı ilə görünür
                if field and bot not in file_ids:
                    file_ids[bot] = _file_id(result, field)
                break
            desc = (body.get("description") or "").lower()
            code = body.get("error_code")
            if code == 429:
                sleep(int((body.get("parameters") or {}).get("retry_after", 3)) + 1)
                if files:
                    for _f, (name, stream, mime) in files.items():
                        stream.seek(0)
                continue
            if code == 403 or "chat not found" in desc or "deactivated" in desc:
                outcome = "blocked"
                _mark_unreachable(bot, chat_id, body.get("description") or "")
                break
            if "can't parse entities" in desc or "unsupported start tag" in desc:
                status = "error"
                error = ("HTML formatlamasında xəta — teqləri yoxla (məs: <b>qalın</b>, <i>kursiv</i>, "
                         "<a href=\"https://...\">link</a>). Telegram: " + (body.get("description") or ""))
                outcome = "abort"
                break
            if "button_url_invalid" in desc or "wrong http url" in desc:
                status, error, outcome = "error", "Düymənin linki səhvdir (https:// ilə başlamalıdır).", "abort"
                break
            outcome = "failed"
            last_error = body.get("description") or f"Xəta {code}"
            break
        else:
            outcome = "failed"
            last_error = "Telegram çox sorğu səbəbindən gözləməyi tələb etdi"

        if outcome == "abort":
            break
        counts[outcome] += 1
        update(job_id, **counts)
        if network_errors >= 10:
            status, error = "error", "Telegram-a ardıcıl 10 dəfə qoşulmaq alınmadı — internet bağlantısını yoxla."
            break
        if i + 1 < len(recipients):
            sleep(SEND_DELAY)

    if status == "done" and counts["failed"] and not counts["sent"]:
        status, error = "error", last_error
    update(job_id, **counts, status=status, error=error or (last_error if counts["failed"] else None),
           finished=_now())


def start(job_id: int, recipients: list, tokens: dict, payload: dict) -> None:
    threading.Thread(target=run, args=(job_id, recipients, tokens, payload), daemon=True).start()
