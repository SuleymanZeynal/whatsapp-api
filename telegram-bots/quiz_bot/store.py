"""
Test botunun bazası (eyni bots.db, ayrıca cədvəllər): fənlər, suallar, PDF mənbələri,
test sessiyaları və istifadəçilərin cavabları.
"""

import hashlib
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
        for column in ("image", "tg_file_id", "instruction", "crop"):
            if column not in columns:
                conn.execute(f"ALTER TABLE quiz_questions ADD COLUMN {column} TEXT")
        # Mövzular (kateqoriyalar): hər fənnin öz mövzuları, sual bir mövzuya aid ola bilər
        conn.execute(
            "CREATE TABLE IF NOT EXISTS quiz_topics (id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL, "
            "name TEXT NOT NULL, position INTEGER DEFAULT 0)"
        )
        if "topic_id" not in columns:
            conn.execute("ALTER TABLE quiz_questions ADD COLUMN topic_id INTEGER")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_quiz_q_topic ON quiz_questions(topic_id)")
        if "topic_id" not in {row[1] for row in conn.execute("PRAGMA table_info(quiz_sessions)")}:
            conn.execute("ALTER TABLE quiz_sessions ADD COLUMN topic_id INTEGER")
        if "pages" not in {row[1] for row in conn.execute("PRAGMA table_info(quiz_sources)")}:
            conn.execute("ALTER TABLE quiz_sources ADD COLUMN pages TEXT")  # "120-150"; boş = bütün PDF
        # Şərtlər kitabxanası: bölmənin ortaq şərti (şəkil) — paneldə istənilən suala əlavə olunur
        conn.execute(
            "CREATE TABLE IF NOT EXISTS quiz_conditions (id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT, "
            "text TEXT, image TEXT, fingerprint TEXT, source_id INTEGER, rect TEXT, created REAL, "
            "UNIQUE (subject, fingerprint))"
        )
        for column in ("cond_id", "edited"):  # edited: şəkil paneldə əl ilə düzəldilib
            if column not in columns:
                conn.execute(f"ALTER TABLE quiz_questions ADD COLUMN {column} INTEGER")
        if "file" not in {row[1] for row in conn.execute("PRAGMA table_info(quiz_sources)")}:
            conn.execute("ALTER TABLE quiz_sources ADD COLUMN file TEXT")  # skan PDF-in surəti — şəkli düzəltmək üçün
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
# Mövzular (kateqoriyalar)
# ---------------------------------------------------------------------------
def topics(subject_key=None) -> list:
    """Mövzular + sual sayları. subject_key verilməsə — bütün fənlərin mövzuları."""
    where, params = ("WHERE t.subject = ?", [subject_key]) if subject_key else ("", [])
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT t.*, COUNT(q.id) AS total,
                   SUM(CASE WHEN q.active = 1 AND q.issues = '[]' THEN 1 ELSE 0 END) AS ready
              FROM quiz_topics t LEFT JOIN quiz_questions q ON q.topic_id = t.id
              {where} GROUP BY t.id ORDER BY t.subject, t.position, t.id
            """,
            params,
        ).fetchall()
    return [dict(r, ready=r["ready"] or 0) for r in rows]


def topic(topic_id):
    if not topic_id:
        return None
    with _connect() as conn:
        r = conn.execute("SELECT * FROM quiz_topics WHERE id = ?", (topic_id,)).fetchone()
    return dict(r) if r else None


def add_topic(subject_key: str, name: str) -> int:
    with _connect() as conn:
        existing = conn.execute("SELECT id FROM quiz_topics WHERE subject = ? AND name = ?", (subject_key, name)).fetchone()
        if existing:
            return existing[0]
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM quiz_topics WHERE subject = ?",
                           (subject_key,)).fetchone()[0]
        return conn.execute("INSERT INTO quiz_topics (subject, name, position) VALUES (?,?,?)",
                            (subject_key, name, pos)).lastrowid


def rename_topic(topic_id: int, name: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE quiz_topics SET name = ? WHERE id = ?", (name, topic_id))


def delete_topic(topic_id: int) -> int:
    """Mövzu silinir, sualları qalır (mövzusuz olur)."""
    with _connect() as conn:
        n = conn.execute("UPDATE quiz_questions SET topic_id = NULL WHERE topic_id = ?", (topic_id,)).rowcount
        conn.execute("DELETE FROM quiz_topics WHERE id = ?", (topic_id,))
    return n


def set_topic(topic_id, *, ids=None, source_id=None, num_from=None, num_to=None) -> int:
    """Suallara mövzu təyin edir: konkret suallar, bütöv PDF və ya PDF-də nömrə aralığı (məs: 1–25)."""
    where, params = [], []
    if ids is not None:
        ids = [int(i) for i in ids] or [0]
        where.append(f"id IN ({','.join('?' for _ in ids)})")
        params += ids
    if source_id is not None:
        where.append("source_id = ?")
        params.append(source_id)
    if num_from is not None:
        where.append("num >= ?")
        params.append(num_from)
    if num_to is not None:
        where.append("num <= ?")
        params.append(num_to)
    if not where:
        return 0
    with _connect() as conn:
        return conn.execute(f"UPDATE quiz_questions SET topic_id = ? WHERE {' AND '.join(where)}",
                            [topic_id or None] + params).rowcount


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
    d["crop"] = json.loads(d.get("crop") or "null")
    return d


def _answer_key(rows):
    """Sualın PDF-dəki yeri: (nömrə, bu nömrənin neçənci dəfə gəldiyi) — bölmələr 1-dən yenidən başlayır."""
    seen, keys = {}, []
    for num in rows:
        seen[num] = seen.get(num, 0) + 1
        keys.append((num, seen[num]))
    return keys


def _take_over(conn, subject_key, filename, pages) -> tuple:
    """
    Eyni fənnə eyni PDF (eyni səhifə aralığı) yenidən yüklənir — köhnə versiya silinir,
    amma paneldə işarələnmiş cavablar yeni suallara köçürülür (sual nömrəsinə görə).
    """
    old = [r[0] for r in conn.execute(
        "SELECT id FROM quiz_sources WHERE subject = ? AND filename = ? AND IFNULL(pages, '') = ?",
        (subject_key, filename, pages or ""))]
    answers = {}
    for sid in old:
        rows = conn.execute("SELECT * FROM quiz_questions WHERE source_id = ? ORDER BY id", (sid,)).fetchall()
        for key, r in zip(_answer_key([r["num"] for r in rows]), rows):
            answers[key] = dict(r)
        # əl ilə düzəldilmiş şəkillər yeni versiyaya keçir — silinmir
        _remove_images([(r["image"],) for r in rows if not r["edited"]])
        conn.execute("DELETE FROM quiz_questions WHERE source_id = ?", (sid,))
        conn.execute("DELETE FROM quiz_sources WHERE id = ?", (sid,))
    return len(old), answers


def _save_pdf(data: bytes) -> str:
    name = hashlib.sha1(data).hexdigest() + ".pdf"
    folder = os.path.join(IMAGES_DIR, "pdf")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        with open(path, "wb") as fh:
            fh.write(data)
    return name


def _remove_unused_pdfs(conn, names) -> None:
    for name in {n for n in names if n}:
        if not conn.execute("SELECT 1 FROM quiz_sources WHERE file = ?", (name,)).fetchone():
            try:
                os.remove(os.path.join(IMAGES_DIR, "pdf", os.path.basename(name)))
            except OSError:
                pass


def save_parsed(subject_key: str, filename: str, result, topic_id=None, pdf: bytes = None) -> dict:
    """
    Parser nəticəsini bazaya yazır. Təkrar suallar (eyni fəndə) buraxılır.
    Eyni fayl (eyni səhifə aralığı) əvvəl yüklənibsə, köhnəsini əvəz edir — işarələnmiş cavablar qalır.
    """
    added = skipped = problems = carried = 0
    problem_list = []  # yalnız əlavə olunan problemli suallar
    now = time.time()
    page_range = getattr(result, "page_range", None)
    pages = f"{page_range[0]}-{page_range[1]}" if page_range else None
    with _connect() as conn:
        old_files = [r[0] for r in conn.execute(
            "SELECT file FROM quiz_sources WHERE subject = ? AND filename = ? AND IFNULL(pages, '') = ?",
            (subject_key, filename, pages or ""))]
        replaced, old_answers = _take_over(conn, subject_key, filename, pages)
        # Skan PDF saxlanılır: paneldə səhv kəsilmiş sualı PDF-in səhifəsindən əl ilə düzəltmək olur
        pdf_name = _save_pdf(pdf) if pdf and getattr(result, "ocr", False) else None
        cur = conn.execute("INSERT INTO quiz_sources (subject, filename, created, pages, file) VALUES (?,?,?,?,?)",
                           (subject_key, filename, now, pages, pdf_name))
        source_id = cur.lastrowid
        keys = _answer_key([q.num for q in result.questions])
        reused = set()
        for q, key in zip(result.questions, keys):
            q_topic = topic_id
            old = old_answers.get(key)
            cond_id = (_ensure_condition(conn, subject_key, q.cond_image, getattr(q, "instruction", None), source_id,
                                         getattr(q, "cond_box", None)) if getattr(q, "cond_image", None) else None)
            if old:  # paneldə işarələnən/düzəldilən cavab PDF-dəkindən üstündür
                correct, correct_text, old_topic = old["correct"], old["correct_text"], old["topic_id"]
                q_topic = topic_id or old_topic
                if q.options and correct is not None and correct < len(q.options):
                    carried += q.correct != correct
                    q.correct = correct
                elif not q.options and correct_text and not q.correct_text:
                    q.correct_text = correct_text
                    carried += 1
            issues = validate(q.text or ("şəkil" if q.image else ""), q.options, q.correct, q.correct_text)
            fingerprint = q.fingerprint()
            image_name = None
            if getattr(q, "image", None):
                image_name = f"{fingerprint}.png"
            crop, tg_file_id, edited = (json.dumps(q.crop) if getattr(q, "crop", None) else None), None, None
            write_image = bool(image_name)
            if old and old["edited"] and old["image"] and q.image:
                # şəkli paneldə əl ilə düzəldilmişdi — o qalır (yeni OCR kəsimi əvəzinə)
                fingerprint, image_name, crop = old["fingerprint"], old["image"], old["crop"]
                cond_id, tg_file_id, edited, write_image = old["cond_id"], old["tg_file_id"], 1, False
                reused.add(image_name)
            try:
                conn.execute(
                    "INSERT INTO quiz_questions (subject, source_id, num, text, passage, options, correct, "
                    "correct_text, fingerprint, issues, active, created, image, instruction, topic_id, crop, "
                    "cond_id, edited, tg_file_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (subject_key, source_id, q.num, q.text, q.passage, json.dumps(q.options, ensure_ascii=False),
                     q.correct, q.correct_text, fingerprint, json.dumps(issues, ensure_ascii=False),
                     1, now, image_name, getattr(q, "instruction", None), q_topic, crop, cond_id, edited, tg_file_id),
                )
            except Exception as exc:  # noqa: BLE001
                if "UNIQUE" not in str(exc):
                    raise
                skipped += 1
                continue
            if write_image:
                os.makedirs(IMAGES_DIR, exist_ok=True)
                with open(os.path.join(IMAGES_DIR, image_name), "wb") as fh:
                    fh.write(q.image)
            added += 1
            if issues:
                problems += 1
                problem_list.append({"num": q.num, "text": q.text[:140], "issues": issues})
        conn.execute("UPDATE quiz_sources SET added = ?, skipped = ?, problems = ? WHERE id = ?",
                     (added, skipped, problems, source_id))
        _remove_unused_pdfs(conn, old_files)
        # köhnə versiyada əl ilə düzəldilmiş, amma yeni versiyada uyğun sualı olmayan şəkillər
        _remove_images([(o["image"],) for o in old_answers.values()
                        if o["edited"] and o["image"] and o["image"] not in reused])
    return {"source_id": source_id, "added": added, "skipped": skipped, "problems": problems,
            "replaced": replaced, "carried": carried, "problem_list": problem_list}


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


def list_questions(subject_key=None, query="", problems_only=False, offset=0, limit=50, oldest_first=False,
                   topic_id=None):
    """topic_id: mövzunun id-si, "none" — mövzusuz suallar, None — hamısı."""
    where, params = [], []
    if subject_key:
        where.append("subject = ?")
        params.append(subject_key)
    if topic_id == "none":
        where.append("topic_id IS NULL")
    elif topic_id:
        where.append("topic_id = ?")
        params.append(int(topic_id))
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
            "SELECT s.*, (SELECT COUNT(*) FROM quiz_questions q WHERE q.source_id = s.id) AS remaining, "
            # bütün sualları eyni mövzudadırsa — o mövzu (0 = mövzusuz), qarışıqdırsa -1
            "(SELECT CASE WHEN COUNT(DISTINCT IFNULL(q.topic_id, 0)) = 1 THEN MAX(IFNULL(q.topic_id, 0)) "
            "ELSE -1 END FROM quiz_questions q WHERE q.source_id = s.id) AS topic_id "
            "FROM quiz_sources s ORDER BY s.id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def delete_source(source_id: int) -> int:
    with _connect() as conn:
        _remove_images(conn.execute("SELECT image FROM quiz_questions WHERE source_id = ?", (source_id,)).fetchall())
        n = conn.execute("DELETE FROM quiz_questions WHERE source_id = ?", (source_id,)).rowcount
        files = [r[0] for r in conn.execute("SELECT file FROM quiz_sources WHERE id = ?", (source_id,))]
        conn.execute("DELETE FROM quiz_sources WHERE id = ?", (source_id,))
        _remove_unused_pdfs(conn, files)
    return n


# ---------------------------------------------------------------------------
# Şərtlər kitabxanası (bölmələrin ortaq şərtləri)
# ---------------------------------------------------------------------------
def _cond_dir() -> str:
    return os.path.join(IMAGES_DIR, "cond")


def _ensure_condition(conn, subject_key, png: bytes, text, source_id, rect) -> int:
    """Eyni şəkilli şərt (eyni fəndə) bir dəfə saxlanılır — PDF təkrar yüklənəndə də."""
    fp = hashlib.sha1(png).hexdigest()
    row = conn.execute("SELECT id FROM quiz_conditions WHERE subject = ? AND fingerprint = ?",
                       (subject_key, fp)).fetchone()
    if row:
        return row[0]
    os.makedirs(_cond_dir(), exist_ok=True)
    name = f"{fp}.png"
    with open(os.path.join(_cond_dir(), name), "wb") as fh:
        fh.write(png)
    return conn.execute(
        "INSERT INTO quiz_conditions (subject, text, image, fingerprint, source_id, rect, created) VALUES (?,?,?,?,?,?,?)",
        (subject_key, (text or "").strip()[:400] or None, name, fp, source_id, json.dumps(rect) if rect else None,
         time.time())).lastrowid


def add_condition(subject_key: str, png: bytes, text=None, source_id=None, rect=None) -> dict:
    with _connect() as conn:
        cid = _ensure_condition(conn, subject_key, png, text, source_id, rect)
    return condition(cid)


def condition(cid):
    if not cid:
        return None
    with _connect() as conn:
        r = conn.execute("SELECT c.*, (SELECT COUNT(*) FROM quiz_questions q WHERE q.cond_id = c.id) AS used "
                         "FROM quiz_conditions c WHERE c.id = ?", (cid,)).fetchone()
    return dict(r) if r else None


def conditions(subject_key=None) -> list:
    where, params = ("WHERE c.subject = ?", [subject_key]) if subject_key else ("", [])
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT c.*, (SELECT COUNT(*) FROM quiz_questions q WHERE q.cond_id = c.id) AS used "
            f"FROM quiz_conditions c {where} ORDER BY c.id DESC", params).fetchall()
    return [dict(r) for r in rows]


def condition_path(c):
    if not c or not c.get("image"):
        return None
    path = os.path.join(_cond_dir(), os.path.basename(c["image"]))
    return path if os.path.isfile(path) else None


def delete_condition(cid: int) -> None:
    """Kitabxanadan silinir; sualların şəkilləri dəyişmir (şərt onlarda artıq var)."""
    c = condition(cid)
    with _connect() as conn:
        conn.execute("UPDATE quiz_questions SET cond_id = NULL WHERE cond_id = ?", (cid,))
        conn.execute("DELETE FROM quiz_conditions WHERE id = ?", (cid,))
    path = condition_path(c)
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Şəkli əl ilə düzəltmək (səhv kəsilmiş sual)
# ---------------------------------------------------------------------------
def source_pdf(source_id):
    """Mənbənin saxlanmış PDF-i (köhnə yükləmələrdə yoxdur)."""
    with _connect() as conn:
        r = conn.execute("SELECT file FROM quiz_sources WHERE id = ?", (source_id,)).fetchone()
    if not r or not r[0]:
        return None
    path = os.path.join(IMAGES_DIR, "pdf", os.path.basename(r[0]))
    return path if os.path.isfile(path) else None


def set_image(qid: int, png: bytes, rects: list, cond_id=None) -> dict:
    """
    Yeni şəkil (əl ilə kəsilmiş, istəyə görə üstündə şərt): köhnə fayl silinir, Telegram keşi sıfırlanır.
    Sual "əl ilə düzəldilib" kimi işarələnir — PDF yenidən yüklənəndə bu şəkil saxlanılır.
    """
    q = question(qid)
    name = f"{q['fingerprint']}_{int(time.time() * 1000)}.png"
    os.makedirs(IMAGES_DIR, exist_ok=True)
    with open(os.path.join(IMAGES_DIR, name), "wb") as fh:
        fh.write(png)
    with _connect() as conn:
        conn.execute("UPDATE quiz_questions SET image = ?, crop = ?, cond_id = ?, edited = 1, tg_file_id = NULL "
                     "WHERE id = ?", (name, json.dumps(rects), cond_id, qid))
        if q.get("image") and not conn.execute("SELECT 1 FROM quiz_questions WHERE image = ?", (q["image"],)).fetchone():
            _remove_images([(q["image"],)])
    return question(qid)


# ---------------------------------------------------------------------------
# Test üçün sual seçimi
# ---------------------------------------------------------------------------
_READY = "q.active = 1 AND q.issues = '[]'"


def pick(user_id: int, subject_key: str, count: int, topic_id=None) -> list:
    """Hazır suallardan seçir: əvvəlcə istifadəçinin görmədikləri, sonra az gördükləri."""
    topic_sql = "AND q.topic_id = ?" if topic_id else ""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT q.id, (SELECT COUNT(*) FROM quiz_answers a WHERE a.user_id = ? AND a.question_id = q.id) AS seen
              FROM quiz_questions q WHERE q.subject = ? AND {_READY} {topic_sql}
            """,
            (user_id, subject_key, *([int(topic_id)] if topic_id else [])),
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


def create_session(user_id, mode, kind, subject_key, qids, orders, minutes=None, topic_id=None) -> dict:
    now = time.time()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO quiz_sessions (user_id, mode, kind, subject, qids, orders, answers, pos, started, deadline, "
            "total, topic_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, mode, kind, subject_key, json.dumps(qids), json.dumps(orders),
             json.dumps([None] * len(qids)), 0, now, now + minutes * 60 if minutes else None, len(qids),
             topic_id or None),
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


# ---------------------------------------------------------------------------
# Panel: nəticələr
# ---------------------------------------------------------------------------
def results(subject_key=None, kind=None, mode=None, user_ids=None, offset=0, limit=50) -> tuple:
    """Bitmiş testlər (ən yenisi birinci). subject_key="full" — tam magistr testləri."""
    where, params = ["finished IS NOT NULL", "total > 0"], []
    if subject_key == "full":
        where.append("kind = 'full'")
    elif subject_key == "mistakes":
        where.append("kind = 'mistakes'")
    elif subject_key:
        where.append("subject = ?")
        params.append(subject_key)
    if mode in ("exam", "practice"):
        where.append("mode = ?")
        params.append(mode)
    if user_ids is not None:
        ids = [int(i) for i in user_ids] or [0]
        where.append(f"user_id IN ({','.join('?' for _ in ids)})")
        params += ids
    sql = " WHERE " + " AND ".join(where)
    with _connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM quiz_sessions{sql}", params).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM quiz_sessions{sql} ORDER BY finished DESC LIMIT ? OFFSET ?",
                            params + [limit, offset]).fetchall()
    out = []
    for r in rows:
        s = _session(r)
        answered = sum(a is not None for a in s["answers"])
        out.append({k: s[k] for k in ("id", "user_id", "mode", "kind", "subject", "topic_id", "started",
                                       "finished", "total", "correct")}
                   | {"answered": answered, "wrong": answered - (s["correct"] or 0),
                      "blank": s["total"] - answered, "seconds": (s["finished"] or 0) - (s["started"] or 0)})
    return total, out


def results_summary() -> dict:
    week = time.time() - 7 * 86400
    with _connect() as conn:
        r = conn.execute(
            "SELECT COUNT(*) AS tests, COUNT(DISTINCT user_id) AS users, "
            "AVG(100.0 * correct / total) AS avg, SUM(finished >= ?) AS week, "
            "SUM(kind = 'full') AS full_tests, AVG(CASE WHEN kind = 'full' THEN 100.0 * correct / total END) AS full_avg "
            "FROM quiz_sessions WHERE finished IS NOT NULL AND total > 0", (week,)).fetchone()
        per_subject = [dict(x) for x in conn.execute(
            """SELECT q.subject, COUNT(*) AS answered, SUM(a.correct) AS correct
                 FROM quiz_answers a JOIN quiz_questions q ON q.id = a.question_id GROUP BY q.subject""")]
    return {"tests": r["tests"] or 0, "users": r["users"] or 0, "avg": round(r["avg"] or 0, 1),
            "week": r["week"] or 0, "full_tests": r["full_tests"] or 0, "full_avg": round(r["full_avg"] or 0, 1),
            "per_subject": per_subject}


def leaderboard(limit: int = 100) -> list:
    """İstifadəçilər üzrə: test sayı, orta/ən yaxşı nəticə, cavab dəqiqliyi."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT s.user_id, COUNT(*) AS tests, AVG(100.0 * s.correct / s.total) AS avg,
                   MAX(100.0 * s.correct / s.total) AS best, MAX(s.finished) AS last,
                   SUM(s.kind = 'full') AS full_tests,
                   MAX(CASE WHEN s.kind = 'full' THEN 100.0 * s.correct / s.total END) AS full_best,
                   (SELECT COUNT(*) FROM quiz_answers a WHERE a.user_id = s.user_id) AS answered,
                   (SELECT SUM(a.correct) FROM quiz_answers a WHERE a.user_id = s.user_id) AS right_answers
              FROM quiz_sessions s WHERE s.finished IS NOT NULL AND s.total > 0
             GROUP BY s.user_id ORDER BY last DESC LIMIT ?
            """, (limit,)).fetchall()
    return [dict(r, avg=round(r["avg"] or 0, 1), best=round(r["best"] or 0),
                 full_best=None if r["full_best"] is None else round(r["full_best"])) for r in rows]


def hardest(subject_key=None, min_answers: int = 3, limit: int = 50) -> list:
    """
    Ən çox səhv edilən suallar. Çox vaxt ya sual həqiqətən çətindir, ya da düzgün cavab
    səhv işarələnib — paneldə yoxlamaq üçün.
    """
    where, params = "", [min_answers]
    if subject_key:
        where, params = "AND q.subject = ?", [subject_key, min_answers]
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT q.*, COUNT(a.id) AS answered, SUM(a.correct) AS right_answers,
                   100.0 * SUM(a.correct) / COUNT(a.id) AS rate
              FROM quiz_answers a JOIN quiz_questions q ON q.id = a.question_id
             WHERE 1 = 1 {where}
             GROUP BY q.id HAVING COUNT(a.id) >= ? ORDER BY rate ASC, answered DESC LIMIT ?
            """, params + [limit]).fetchall()
    return [_row(r) | {"rate": round(r["rate"] or 0)} for r in rows]


def user_sessions_summary(user_id: int) -> dict:
    with _connect() as conn:
        r = conn.execute(
            "SELECT COUNT(*) AS tests, AVG(100.0 * correct / total) AS avg, MAX(100.0 * correct / total) AS best "
            "FROM quiz_sessions WHERE user_id = ? AND finished IS NOT NULL AND total > 0", (user_id,)).fetchone()
    return {"tests": r["tests"] or 0, "avg": round(r["avg"] or 0), "best": round(r["best"] or 0)}
