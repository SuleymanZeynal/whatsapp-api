"""
Test botunun bazası (eyni bots.db, ayrıca cədvəllər): fənlər, suallar, PDF mənbələri,
test sessiyaları və istifadəçilərin cavabları.
"""

import json
import os
import random
import re
import time

from shared.db import _PROJECT_ROOT, _connect, get_config, init_db, set_config

# Skan PDF-lərdən kəsilmiş sual şəkilləri (bazada yalnız fayl adı saxlanılır)
IMAGES_DIR = os.environ.get("QUIZ_IMAGES_DIR") or os.path.join(_PROJECT_ROOT, "quiz_images")

DEFAULT_SUBJECTS = [
    # açar, ad, emoji, tam testdə sual sayı (DİM magistratura formatı)
    ("mentiq", "Məntiq", "🧠", 50),
    ("informatika", "İnformatika", "💻", 25),
    ("ingilis", "İngilis dili", "🇬🇧", 25),
]
DEFAULT_EXAM_MINUTES = 180
LETTERS = "ABCDE"


def init() -> None:
    init_db()
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS quiz_subjects (
                key        TEXT PRIMARY KEY,
                name       TEXT NOT NULL,
                emoji      TEXT,
                exam_count INTEGER DEFAULT 25,   -- tam testdə bu fəndən neçə sual
                position   INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS quiz_sources (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                subject   TEXT,
                filename  TEXT,
                created   REAL,
                added     INTEGER,
                skipped   INTEGER,
                problems  INTEGER
            );
            CREATE TABLE IF NOT EXISTS quiz_questions (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                subject      TEXT NOT NULL,
                source_id    INTEGER,
                num          INTEGER,
                text         TEXT,
                passage      TEXT,
                options      TEXT,               -- JSON siyahı; boşdursa açıq tipli sual
                correct      INTEGER,            -- düzgün variantın indeksi (0 = A)
                correct_text TEXT,               -- açıq tipli sualın cavabı
                fingerprint  TEXT,
                issues       TEXT,               -- JSON: problemlər (cavab yoxdur və s.)
                active       INTEGER DEFAULT 1,
                created      REAL,
                UNIQUE (subject, fingerprint)
            );
            CREATE INDEX IF NOT EXISTS idx_quiz_q_subject ON quiz_questions(subject, active);
            CREATE TABLE IF NOT EXISTS quiz_sessions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                mode       TEXT,                 -- exam | practice
                kind       TEXT,                 -- full | subject | mistakes
                subject    TEXT,
                qids       TEXT,                 -- JSON
                orders     TEXT,                 -- JSON: hər sual üçün variantların qarışdırılmış sırası
                answers    TEXT,                 -- JSON: seçilmiş variantın ORİJİNAL indeksi / açıq cavab mətni
                pos        INTEGER DEFAULT 0,
                started    REAL,
                deadline   REAL,
                finished   REAL,
                correct    INTEGER,
                total      INTEGER,
                chat_id    INTEGER,
                message_id INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_quiz_sessions_user ON quiz_sessions(user_id, finished);
            CREATE TABLE IF NOT EXISTS quiz_answers (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER,
                question_id INTEGER,
                correct     INTEGER,
                ts          REAL
            );
            CREATE INDEX IF NOT EXISTS idx_quiz_answers_user ON quiz_answers(user_id, question_id);
            """
        )
        # Sonradan əlavə olunan sütunlar: şəkilli suallar (skan PDF)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(quiz_questions)")}
        for column in ("image", "tg_file_id", "instruction"):
            if column not in columns:
                conn.execute(f"ALTER TABLE quiz_questions ADD COLUMN {column} TEXT")
        if "msg_photo" not in {row[1] for row in conn.execute("PRAGMA table_info(quiz_sessions)")}:
            conn.execute("ALTER TABLE quiz_sessions ADD COLUMN msg_photo INTEGER DEFAULT 0")
        if not conn.execute("SELECT 1 FROM quiz_subjects LIMIT 1").fetchone():
            conn.executemany(
                "INSERT INTO quiz_subjects (key, name, emoji, exam_count, position) VALUES (?,?,?,?,?)",
                [(k, n, e, c, i) for i, (k, n, e, c) in enumerate(DEFAULT_SUBJECTS)],
            )


# ---------------------------------------------------------------------------
# Tənzimləmələr
# ---------------------------------------------------------------------------
def exam_minutes() -> int:
    try:
        return max(1, int(get_config("quiz_exam_minutes") or DEFAULT_EXAM_MINUTES))
    except ValueError:
        return DEFAULT_EXAM_MINUTES


def admins() -> set:
    raw = get_config("quiz_admins") or ""
    return {int(x) for x in re.findall(r"\d+", raw)}


def save_settings(minutes=None, admin_ids=None) -> None:
    if minutes is not None:
        set_config("quiz_exam_minutes", str(int(minutes)))
    if admin_ids is not None:
        set_config("quiz_admins", ",".join(str(i) for i in admin_ids))


# ---------------------------------------------------------------------------
# Fənlər
# ---------------------------------------------------------------------------
def subjects() -> list:
    """Fənlər + sual sayları (ready = testdə istifadə oluna bilən)."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT s.*,
                   COUNT(q.id) AS total,
                   SUM(CASE WHEN q.active = 1 AND q.issues = '[]' THEN 1 ELSE 0 END) AS ready,
                   SUM(CASE WHEN q.issues != '[]' THEN 1 ELSE 0 END) AS problems
              FROM quiz_subjects s LEFT JOIN quiz_questions q ON q.subject = s.key
             GROUP BY s.key ORDER BY s.position, s.name
            """
        ).fetchall()
    return [dict(r, ready=r["ready"] or 0, problems=r["problems"] or 0) for r in rows]


def subject(key: str):
    return next((s for s in subjects() if s["key"] == key), None)


def update_subject(key: str, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute(f"UPDATE quiz_subjects SET {cols} WHERE key = ?", (*fields.values(), key))


def add_subject(name: str, emoji: str = "📘", exam_count: int = 0) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.casefold().translate(str.maketrans("əöüğçşı", "eougcsi"))).strip("_") or "fenn"
    key, n = base, 2
    with _connect() as conn:
        while conn.execute("SELECT 1 FROM quiz_subjects WHERE key = ?", (key,)).fetchone():
            key, n = f"{base}_{n}", n + 1
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM quiz_subjects").fetchone()[0]
        conn.execute("INSERT INTO quiz_subjects (key, name, emoji, exam_count, position) VALUES (?,?,?,?,?)",
                     (key, name, emoji, exam_count, pos))
    return key


# ---------------------------------------------------------------------------
# Suallar
# ---------------------------------------------------------------------------
def validate(text, options, correct, correct_text) -> list:
    """Sualın problemləri (boş siyahı = testdə istifadə oluna bilər)."""
    issues = []
    if not (text or "").strip():
        issues.append("sualın mətni boşdur")
    if options:
        if len(options) < 2:
            issues.append("ən az 2 variant lazımdır")
        if any(not (o or "").strip() for o in options):
            issues.append("boş variant")
        if correct is None or not 0 <= correct < len(options):
            issues.append("düzgün cavab tapılmadı")
    elif not (correct_text or "").strip():
        issues.append("açıq tipli — cavab yazılmayıb")
    return issues


def _row(r) -> dict:
    d = dict(r)
    d["options"] = json.loads(d["options"] or "[]")
    d["issues"] = json.loads(d["issues"] or "[]")
    return d


def save_parsed(subject_key: str, filename: str, result) -> dict:
    """Parser nəticəsini bazaya yazır. Təkrar suallar (eyni fəndə) buraxılır."""
    added = skipped = problems = 0
    problem_list = []  # yalnız əlavə olunan problemli suallar
    now = time.time()
    with _connect() as conn:
        cur = conn.execute("INSERT INTO quiz_sources (subject, filename, created) VALUES (?,?,?)",
                           (subject_key, filename, now))
        source_id = cur.lastrowid
        for q in result.questions:
            issues = validate(q.text or ("şəkil" if q.image else ""), q.options, q.correct, q.correct_text)
            fingerprint = q.fingerprint()
            image_name = None
            if getattr(q, "image", None):
                image_name = f"{fingerprint}.png"
            try:
                conn.execute(
                    "INSERT INTO quiz_questions (subject, source_id, num, text, passage, options, correct, "
                    "correct_text, fingerprint, issues, active, created, image, instruction) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (subject_key, source_id, q.num, q.text, q.passage, json.dumps(q.options, ensure_ascii=False),
                     q.correct, q.correct_text, fingerprint, json.dumps(issues, ensure_ascii=False),
                     1, now, image_name, getattr(q, "instruction", None)),
                )
            except Exception as exc:  # noqa: BLE001
                if "UNIQUE" not in str(exc):
                    raise
                skipped += 1
                continue
            if image_name:
                os.makedirs(IMAGES_DIR, exist_ok=True)
                with open(os.path.join(IMAGES_DIR, image_name), "wb") as fh:
                    fh.write(q.image)
            added += 1
            if issues:
                problems += 1
                problem_list.append({"num": q.num, "text": q.text[:140], "issues": issues})
        conn.execute("UPDATE quiz_sources SET added = ?, skipped = ?, problems = ? WHERE id = ?",
                     (added, skipped, problems, source_id))
    return {"source_id": source_id, "added": added, "skipped": skipped, "problems": problems,
            "problem_list": problem_list}


def question(qid: int):
    with _connect() as conn:
        r = conn.execute("SELECT * FROM quiz_questions WHERE id = ?", (qid,)).fetchone()
    return _row(r) if r else None


def questions_by_ids(ids) -> dict:
    if not ids:
        return {}
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM quiz_questions WHERE id IN ({','.join('?' for _ in ids)})", list(ids)
        ).fetchall()
    return {r["id"]: _row(r) for r in rows}


def list_questions(subject_key=None, query="", problems_only=False, offset=0, limit=50, oldest_first=False):
    where, params = [], []
    if subject_key:
        where.append("subject = ?")
        params.append(subject_key)
    if query:
        where.append("(text LIKE ? OR options LIKE ? OR passage LIKE ?)")
        params += [f"%{query}%"] * 3
    if problems_only:
        where.append("(issues != '[]' OR active = 0)")
    sql = " WHERE " + " AND ".join(where) if where else ""
    with _connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM quiz_questions{sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM quiz_questions{sql} ORDER BY id {'ASC' if oldest_first else 'DESC'} LIMIT ? OFFSET ?",
            params + [limit, offset]
        ).fetchall()
    return total, [_row(r) for r in rows]


def update_question(qid: int, **fields) -> dict:
    current = question(qid)
    if not current:
        return None
    merged = {**current, **fields}
    if "options" in fields:
        fields["options"] = json.dumps(fields["options"], ensure_ascii=False)
    fields["issues"] = json.dumps(
        validate(merged["text"] or ("şəkil" if merged.get("image") else ""), merged["options"],
                 merged["correct"], merged["correct_text"]),
        ensure_ascii=False,
    )
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute(f"UPDATE quiz_questions SET {cols} WHERE id = ?", (*fields.values(), qid))
    return question(qid)


def image_path(q: dict):
    """Sual şəklinin diskdəki yolu (yoxdursa None)."""
    if not q or not q.get("image"):
        return None
    path = os.path.join(IMAGES_DIR, os.path.basename(q["image"]))
    return path if os.path.isfile(path) else None


def set_file_id(qid: int, file_id: str) -> None:
    """Telegram-a bir dəfə yüklənmiş şəklin file_id-si — növbəti dəfə yenidən yüklənmir."""
    with _connect() as conn:
        conn.execute("UPDATE quiz_questions SET tg_file_id = ? WHERE id = ?", (file_id, qid))


def _remove_images(rows) -> None:
    for (name,) in rows:
        if name:
            try:
                os.remove(os.path.join(IMAGES_DIR, os.path.basename(name)))
            except OSError:
                pass


def delete_question(qid: int) -> None:
    with _connect() as conn:
        _remove_images(conn.execute("SELECT image FROM quiz_questions WHERE id = ?", (qid,)).fetchall())
        conn.execute("DELETE FROM quiz_questions WHERE id = ?", (qid,))


def sources() -> list:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM quiz_questions q WHERE q.source_id = s.id) AS remaining "
            "FROM quiz_sources s ORDER BY s.id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def delete_source(source_id: int) -> int:
    with _connect() as conn:
        _remove_images(conn.execute("SELECT image FROM quiz_questions WHERE source_id = ?", (source_id,)).fetchall())
        n = conn.execute("DELETE FROM quiz_questions WHERE source_id = ?", (source_id,)).rowcount
        conn.execute("DELETE FROM quiz_sources WHERE id = ?", (source_id,))
    return n


# ---------------------------------------------------------------------------
# Test üçün sual seçimi
# ---------------------------------------------------------------------------
_READY = "q.active = 1 AND q.issues = '[]'"


def pick(user_id: int, subject_key: str, count: int) -> list:
    """Hazır suallardan seçir: əvvəlcə istifadəçinin görmədikləri, sonra az gördükləri."""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT q.id, (SELECT COUNT(*) FROM quiz_answers a WHERE a.user_id = ? AND a.question_id = q.id) AS seen
              FROM quiz_questions q WHERE q.subject = ? AND {_READY}
            """,
            (user_id, subject_key),
        ).fetchall()
    rows = [(r["seen"], random.random(), r["id"]) for r in rows]
    rows.sort()
    return [qid for _, _, qid in rows[:count]]


def mistakes(user_id: int, limit: int = 30) -> list:
    """Son cavabı səhv olan suallar."""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT a.question_id FROM quiz_answers a
              JOIN quiz_questions q ON q.id = a.question_id AND {_READY}
             WHERE a.user_id = ? AND a.id = (SELECT MAX(id) FROM quiz_answers b
                                             WHERE b.user_id = a.user_id AND b.question_id = a.question_id)
               AND a.correct = 0
             ORDER BY a.ts DESC LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    ids = [r[0] for r in rows]
    random.shuffle(ids)
    return ids


def record_answer(user_id: int, qid: int, correct: bool) -> None:
    with _connect() as conn:
        conn.execute("INSERT INTO quiz_answers (user_id, question_id, correct, ts) VALUES (?,?,?,?)",
                     (user_id, qid, int(correct), time.time()))


# ---------------------------------------------------------------------------
# Sessiyalar
# ---------------------------------------------------------------------------
_JSON = ("qids", "orders", "answers")


def _session(r) -> dict:
    d = dict(r)
    for k in _JSON:
        d[k] = json.loads(d[k] or "[]")
    return d


def create_session(user_id, mode, kind, subject_key, qids, orders, minutes=None) -> dict:
    now = time.time()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO quiz_sessions (user_id, mode, kind, subject, qids, orders, answers, pos, started, deadline, total) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, mode, kind, subject_key, json.dumps(qids), json.dumps(orders),
             json.dumps([None] * len(qids)), 0, now, now + minutes * 60 if minutes else None, len(qids)),
        )
        sid = cur.lastrowid
    return get_session(sid)


def get_session(sid: int):
    with _connect() as conn:
        r = conn.execute("SELECT * FROM quiz_sessions WHERE id = ?", (sid,)).fetchone()
    return _session(r) if r else None


def active_session(user_id: int):
    with _connect() as conn:
        r = conn.execute(
            "SELECT * FROM quiz_sessions WHERE user_id = ? AND finished IS NULL ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
    return _session(r) if r else None


def update_session(sid: int, **fields) -> dict:
    for k in _JSON:
        if k in fields:
            fields[k] = json.dumps(fields[k], ensure_ascii=False)
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute(f"UPDATE quiz_sessions SET {cols} WHERE id = ?", (*fields.values(), sid))
    return get_session(sid)


def expired_sessions() -> list:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM quiz_sessions WHERE finished IS NULL AND deadline IS NOT NULL AND deadline <= ?",
            (time.time(),),
        ).fetchall()
    return [_session(r) for r in rows]


# ---------------------------------------------------------------------------
# Statistika
# ---------------------------------------------------------------------------
def user_stats(user_id: int) -> dict:
    with _connect() as conn:
        sessions = [dict(r) for r in conn.execute(
            "SELECT * FROM quiz_sessions WHERE user_id = ? AND finished IS NOT NULL AND total > 0 "
            "ORDER BY id DESC", (user_id,)
        )]
        per_subject = [dict(r) for r in conn.execute(
            """
            SELECT q.subject, COUNT(*) AS answered, SUM(a.correct) AS correct
              FROM quiz_answers a JOIN quiz_questions q ON q.id = a.question_id
             WHERE a.user_id = ? GROUP BY q.subject
            """,
            (user_id,),
        )]
    return {"sessions": sessions, "per_subject": per_subject}


def panel_stats() -> dict:
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS tests, COUNT(DISTINCT user_id) AS users, "
            "AVG(CASE WHEN total > 0 THEN 100.0 * correct / total END) AS avg "
            "FROM quiz_sessions WHERE finished IS NOT NULL"
        ).fetchone()
        answers = conn.execute("SELECT COUNT(*) FROM quiz_answers").fetchone()[0]
    return {"tests": row["tests"], "users": row["users"], "avg": round(row["avg"] or 0, 1), "answers": answers}
