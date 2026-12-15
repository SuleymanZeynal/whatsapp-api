"""
📊 Web Panel — botları izləmək və idarə etmək üçün.

Xüsusiyyətlər:
    • İlk açılışda giriş şifrəsi təyin edilir (bazada hash kimi saxlanılır)
    • Statistika, 14 günlük qrafik, canlı fəaliyyət cədvəli, filtr və axtarış
    • İstifadəçiləri bloklama
    • Botlarda baş verən xətalar və xəbərdarlıqlar ("Xətalar" səhifəsi)
    • Söhbətlər: istifadəçi ilə botun bütün yazışması, göndərilən video/mp3/şəkillər
    • Bot token-lərini saxlamaq və botları başlat/dayandır

İşə salmaq:
    python -m web.app
    # Brauzerdə aç: http://localhost:8080 — ilk dəfə şifrə təyin etməyini istəyəcək

Şifrəni unutmusan?
    python -m web.app --reset-password
    # Növbəti açılışda yeni şifrə təyin edə bilərsən
"""

import io
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import quote

import requests

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
    send_file,
)
from werkzeug.security import check_password_hash, generate_password_hash

from shared.db import (
    DB_PATH,
    block_user,
    blocked_ids,
    clear_errors,
    get_config,
    init_db,
    log_error,
    log_outgoing,
    set_config,
    unblock_user,
)
from shared import instagram, members, referral
from shared.ffmpeg import ffmpeg_location, resolve
from shared.utils import clean_error
from shared.ytdlp import js_runtimes
from web import broadcast
from web.userapp import bp as userapp_bp
from quiz_bot import parser as quiz_parser
from quiz_bot import store as quiz_store

PORT = int(os.environ.get("PANEL_PORT", "8080"))

# İstəyə bağlı: şifrəni env ilə vermək olar, onda ilk quraşdırma səhifəsi göstərilmir
ENV_PASSWORD = os.environ.get("PANEL_PASSWORD")
PASSWORD_KEY = "panel_password_hash"
MIN_PASSWORD_LEN = 6

# İstəyə bağlı ikinci qapı: HTTP Basic — panelin öz girişindən əvvəl brauzerin giriş pəncərəsi.
# Serverdə /etc/telegram-bots.env faylında saxlanılır (deploy/install-ubuntu.sh soruşur).
BASIC_USER = os.environ.get("PANEL_BASIC_USER", "")
BASIC_PASSWORD = os.environ.get("PANEL_BASIC_PASSWORD", "")
BASIC_MAX_FAILS = 10          # bir IP-dən bu qədər səhv cəhd ...
BASIC_LOCK_SECONDS = 600      # ... sonra 10 dəqiqə blok
_basic_fails: dict = {}       # ip -> [səhv cəhdlərin vaxtları]

# Telegram botları istifadəçiyə ən çox 50 MB fayl göndərə bilir — bu, yalnız Söhbətlərdən göndərişə aiddir
TELEGRAM_UPLOAD_LIMIT = 50 * 1024 * 1024
TELEGRAM_TOO_LARGE = "Fayl çox böyükdür — Telegram botu istifadəçiyə 50 MB-a qədər fayl göndərə bilir."
PANEL_MAX_UPLOAD_MB = int(os.environ.get("PANEL_MAX_UPLOAD_MB", "1024"))

TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{20,}$")

BOTS = [
    {
        "key": "video_bot",
        "label": "Video",
        "icon": "video",
        "desc": "YouTube, TikTok (logosuz), Instagram və 1000+ saytdan video",
        "env": ("VIDEO_BOT_TOKEN", "BOT_TOKEN"),
    },
    {
        "key": "avatar_bot",
        "label": "Avatar",
        "icon": "avatar",
        "desc": "TikTok və Instagram profil şəkilləri HD formatda",
        "env": ("AVATAR_BOT_TOKEN",),
    },
    {
        "key": "music_bot",
        "label": "Music",
        "icon": "music",
        "desc": "YouTube → MP3, tək mahnı və bütün pleylist",
        "env": ("MUSIC_BOT_TOKEN",),
    },
    {
        "key": "safety_bot",
        "label": "Safety",
        "icon": "shield",
        "cls": "safety",
        "desc": "«Evə çatdım»: yola çıxanı izləyir, çatmasa yaxınlarına xəbər verir",
        "env": ("SAFETY_BOT_TOKEN",),
    },
    {
        "key": "quiz_bot",
        "label": "Test",
        "icon": "quiz",
        "cls": "quiz",
        "desc": "Magistr testləri: PDF test banklarından Məntiq, İnformatika, İngilis dili",
        "env": ("QUIZ_BOT_TOKEN",),
    },
]
BOT_KEYS = [b["key"] for b in BOTS]

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Paneldən başladılan bot proseslərini saxlayır
_PROCS: dict = {}


# ---------------------------------------------------------------------------
# Flask qurulumu
# ---------------------------------------------------------------------------
def _secret_key() -> str:
    """Sessiya açarı bazada saxlanılır ki, panel yenidən başlayanda giriş itməsin."""
    key = os.environ.get("PANEL_SECRET") or get_config("panel_secret")
    if not key:
        key = secrets.token_hex(32)
        set_config("panel_secret", key)
    return key


init_db()

app = Flask(__name__)
app.secret_key = _secret_key()
app.register_blueprint(userapp_bp)  # /app — istifadəçi tətbiqi (Android APK bunu açır)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
    # Paneldə yüklənən faylların ümumi limiti (məs: böyük PDF test bankları).
    # İstifadəçiyə Telegram ilə göndərilən fayl üçün 50 MB limiti ayrıca yoxlanılır (TELEGRAM_UPLOAD_LIMIT).
    MAX_CONTENT_LENGTH=PANEL_MAX_UPLOAD_MB * 1024 * 1024,
)


@app.errorhandler(413)
def _too_large(_error):
    if request.path.startswith("/api/chats/"):
        return jsonify({"ok": False, "error": TELEGRAM_TOO_LARGE}), 413
    return jsonify({"ok": False, "error": f"Fayl çox böyükdür — panelə ən çox {PANEL_MAX_UPLOAD_MB} MB yükləmək olar "
                                          "(PANEL_MAX_UPLOAD_MB ilə artırmaq olar)."}), 413


# ---------------------------------------------------------------------------
# Şifrə
# ---------------------------------------------------------------------------
def needs_setup() -> bool:
    """Şifrə hələ təyin edilməyibsə True (ilk açılış)."""
    return not ENV_PASSWORD and not get_config(PASSWORD_KEY)


def check_password(password: str) -> bool:
    if ENV_PASSWORD:
        return secrets.compare_digest(password.encode(), ENV_PASSWORD.encode())
    stored = get_config(PASSWORD_KEY)
    return bool(stored) and check_password_hash(stored, password)


def _validate_new_password(password: str, confirm: str):
    if len(password) < MIN_PASSWORD_LEN:
        return f"Şifrə ən azı {MIN_PASSWORD_LEN} simvol olmalıdır."
    if password != confirm:
        return "Şifrələr uyğun gəlmir."
    return None


def _log_in() -> None:
    session.clear()
    session.permanent = True
    session["logged_in"] = True


def _basic_ok(auth) -> bool:
    if not auth or auth.type != "basic" or auth.username is None or auth.password is None:
        return False
    user_ok = secrets.compare_digest(auth.username.encode(), BASIC_USER.encode())
    pass_ok = secrets.compare_digest(auth.password.encode(), BASIC_PASSWORD.encode())
    return user_ok and pass_ok


@app.before_request
def _basic_auth():
    """HTTP Basic: panelə (admin girişindən də əvvəl). İstifadəçi tətbiqi (/app) açıq qalır."""
    if not (BASIC_USER and BASIC_PASSWORD):
        return None
    if request.blueprint == "userapp" or request.path.startswith("/static/app/"):
        return None
    ip = request.remote_addr or "?"
    now = time.time()
    fails = [t for t in _basic_fails.get(ip, []) if now - t < BASIC_LOCK_SECONDS]
    if len(fails) >= BASIC_MAX_FAILS:
        _basic_fails[ip] = fails
        return Response("Çox səhv cəhd — bir az sonra yenidən yoxla.", 429,
                        {"Retry-After": str(int(BASIC_LOCK_SECONDS - (now - fails[0])) + 1)})
    if _basic_ok(request.authorization):
        _basic_fails.pop(ip, None)
        return None
    if request.authorization:  # yanlış ad/şifrə (başlıqsız ilk sorğu sayılmır)
        fails.append(now)
    if fails:
        _basic_fails[ip] = fails
    return Response("Giriş tələb olunur.", 401,
                    {"WWW-Authenticate": 'Basic realm="BotPanel", charset="UTF-8"'})


@app.before_request
def _require_setup():
    """Şifrə təyin edilməyibsə hər şeyi quraşdırma səhifəsinə yönləndir."""
    if request.endpoint in ("static", "setup") or request.blueprint == "userapp":  # istifadəçi tətbiqi açıqdır
        return None
    if needs_setup():
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Əvvəlcə panel şifrəsini təyin et."}), 401
        return redirect(url_for("setup"))
    return None


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Giriş tələb olunur."}), 401
            return redirect(url_for("login"))
        return fn(*args, **kwargs)

    return wrapper


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if not needs_setup():
        return redirect(url_for("login"))
    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        error = _validate_new_password(password, request.form.get("confirm", ""))
        if not error:
            set_config(PASSWORD_KEY, generate_password_hash(password))
            _log_in()
            # Növbəti addım: token-ləri əlavə etmək
            return redirect(url_for("settings"))
    return render_template("auth.html", mode="setup", error=error, min_len=MIN_PASSWORD_LEN)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("logged_in"):
        return redirect(url_for("dashboard"))
    error = None
    if request.method == "POST":
        if check_password(request.form.get("password", "")):
            _log_in()
            return redirect(url_for("dashboard"))
        time.sleep(1)  # təxmin etmə hücumlarını yavaşlat
        error = "Şifrə yanlışdır."
    return render_template("auth.html", mode="login", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/api/password", methods=["POST"])
@login_required
def api_password():
    if ENV_PASSWORD:
        return jsonify({"ok": False, "error": "Şifrə PANEL_PASSWORD mühit dəyişəni ilə idarə olunur."}), 400
    if not check_password(request.form.get("current", "")):
        time.sleep(1)
        return jsonify({"ok": False, "error": "Hazırkı şifrə yanlışdır."}), 400
    new = request.form.get("new", "")
    error = _validate_new_password(new, request.form.get("confirm", ""))
    if error:
        return jsonify({"ok": False, "error": error}), 400
    set_config(PASSWORD_KEY, generate_password_hash(new))
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Botların idarəsi
# ---------------------------------------------------------------------------
def _bot(name: str):
    return next((b for b in BOTS if b["key"] == name), None)


def bot_token(name: str):
    """Botun token-i (env və ya panel bazası), yoxdursa None."""
    bot = _bot(name)
    if not bot:
        return None
    for env in bot["env"]:
        if os.environ.get(env):
            return os.environ[env]
    return get_config(f"{name}_token")


def token_source(name: str):
    """Token haradan gəlir: 'env', 'panel' və ya None."""
    bot = _bot(name)
    if not bot:
        return None
    if any(os.environ.get(env) for env in bot["env"]):
        return "env"
    if get_config(f"{name}_token"):
        return "panel"
    return None


def bot_running(name: str) -> bool:
    proc = _PROCS.get(name)
    return bool(proc and proc.poll() is None)


def start_bot(name: str) -> None:
    if bot_running(name):
        return
    _PROCS[name] = subprocess.Popen(
        [sys.executable, "-m", f"{name}.bot"], cwd=_PROJECT_ROOT
    )


# Paneldən başladılan botlar yadda saxlanılır: panel yenidən başlayanda (məs: server reboot) özü açır
_AUTOSTART_KEY = "bots_autostart"


def _autostart_set(name: str, on: bool) -> None:
    names = [n for n in (get_config(_AUTOSTART_KEY, "") or "").split(",") if n in BOT_KEYS and n != name]
    if on:
        names.append(name)
    set_config(_AUTOSTART_KEY, ",".join(names))


def autostart_bots() -> list:
    """Əvvəl işləyən botları başladır (tokeni olanları). -> başladılanların adları."""
    started = []
    for name in (get_config(_AUTOSTART_KEY, "") or "").split(","):
        if name in BOT_KEYS and token_source(name) and not bot_running(name):
            start_bot(name)
            started.append(name)
    return started


def stop_bot(name: str) -> None:
    proc = _PROCS.get(name)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# ---------------------------------------------------------------------------
# Səhifələr
# ---------------------------------------------------------------------------
@app.route("/")
@login_required
def dashboard():
    return render_template("dashboard.html", active="dashboard")


@app.route("/chats")
@login_required
def chats():
    return render_template("chats.html", active="chats")


@app.route("/errors")
@login_required
def errors():
    return render_template("errors.html", active="errors")


@app.route("/users")
@login_required
def users_page():
    return render_template("users.html", active="users", bots=BOTS)


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="milliseconds")


def _users_query(limit: int):
    bot = request.args.get("bot") or None
    return members.query(
        bot if bot in BOT_KEYS else None,
        request.args.get("status") or None,
        (request.args.get("q") or "").strip(),
        request.args.get("sort") or "last",
        offset=max(0, request.args.get("offset", 0, type=int) or 0),
        limit=limit,
        panel_blocked=frozenset(blocked_ids()),
        days_ago=_ago(30),
    )


@app.route("/api/users")
@login_required
def api_users():
    bot = request.args.get("bot") or None
    data = _users_query(min(200, request.args.get("limit", 100, type=int) or 100))
    data["summary"] = members.summary(bot if bot in BOT_KEYS else None, _ago(7), _ago(30))
    data["summary"]["panel_blocked"] = len(blocked_ids())
    return jsonify(data)


@app.route("/api/users/<int:user_id>")
@login_required
def api_user_detail(user_id):
    data = members.detail(user_id)
    data["panel_blocked"] = user_id in blocked_ids()
    if any(r["bot"] == "quiz_bot" for r in data["bots"]):
        data["quiz"] = _quiz().user_sessions_summary(user_id)
    return jsonify(data)


@app.route("/api/users.csv")
@login_required
def api_users_csv():
    import csv

    labels = {b["key"]: b["label"] for b in BOTS}
    status = {"active": "aktiv", "blocked": "botu bloklayıb", "deleted": "hesab silinib"}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Ad", "Soyad", "Username", "Bot", "Status", "Status vaxtı", "İlk başlama",
                     "Son istifadə", "/start sayı", "Mesaj", "Düymə", "Blok sayı", "Dil", "Premium"])
    for u in _users_query(100000)["items"]:
        writer.writerow([u["user_id"], u["first_name"] or "", u["last_name"] or "",
                         f"@{u['username']}" if u["username"] else "", labels.get(u["bot"], u["bot"]),
                         status.get(u["status"], u["status"]), (u["status_ts"] or "")[:19].replace("T", " "),
                         (u["first_seen"] or "")[:19].replace("T", " "), (u["last_seen"] or "")[:19].replace("T", " "),
                         u["starts"], u["messages"], u["actions"], u["blocks"], u["language"] or "",
                         "bəli" if u["is_premium"] else ""])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",  # BOM — Excel Azərbaycan hərflərini düz açsın
                    headers={"Content-Disposition": "attachment; filename=istifadeciler.csv"})


# ---------------------------------------------------------------------------
# Referal və gündəlik limitlər
# ---------------------------------------------------------------------------
@app.route("/referral")
@login_required
def referral_page():
    bots = [b for b in BOTS if b["key"] in referral.BOTS]
    return render_template("referral.html", active="referral", bots=bots, units=referral.UNIT_AZ)


@app.route("/api/referral")
@login_required
def api_referral():
    return jsonify(referral.summary())


@app.route("/api/referral/settings", methods=["POST"])
@login_required
def api_referral_settings():
    bot = request.form.get("bot", "")
    if bot not in referral.BOTS:
        return jsonify(ok=False, error="Naməlum bot"), 400
    values = {k: request.form.get(k) for k in ("free", "per_invite", "max_bonus") if request.form.get(k) not in (None, "")}
    if "on" in request.form:
        values["on"] = request.form.get("on") == "1"
    return jsonify(ok=True, settings=referral.save_settings(bot, **values))


@app.route("/api/referral/users")
@login_required
def api_referral_users():
    bot = request.args.get("bot") or None
    data = referral.panel_list(
        bot if bot in referral.BOTS else None,
        (request.args.get("q") or "").strip(),
        request.args.get("sort") or "invites",
        request.args.get("only") or "",
        offset=max(0, request.args.get("offset", 0, type=int) or 0),
        limit=min(200, request.args.get("limit", 100, type=int) or 100),
    )
    return jsonify(data)


@app.route("/api/referral/user/<bot>/<int:user_id>")
@login_required
def api_referral_user(bot, user_id):
    if bot not in referral.BOTS:
        return jsonify(ok=False, error="Naməlum bot"), 400
    return jsonify(status=referral.status(bot, user_id), invited=referral.invited_list(bot, user_id))


@app.route("/api/referral/user/<bot>/<int:user_id>", methods=["POST"])
@login_required
def api_referral_user_save(bot, user_id):
    if bot not in referral.BOTS:
        return jsonify(ok=False, error="Naməlum bot"), 400
    action = request.form.get("action") or "save"
    targets = referral.BOTS if request.form.get("all_bots") == "1" else (bot,)
    for b in targets:
        if action == "max":
            referral.give_max(b, user_id)
        elif action == "reset_today":
            referral.reset_today(b, user_id)
        elif action == "clear":
            referral.set_override(b, user_id, vip=False, bonus_cap=None, bonus_extra=0, note="")
        else:
            cap = request.form.get("bonus_cap", "keep")
            if cap != "keep":
                cap = None if cap.strip() == "" else cap
            extra = request.form.get("bonus_extra")
            referral.set_override(
                b, user_id,
                vip=(request.form.get("vip") == "1") if "vip" in request.form else None,
                bonus_cap=cap,
                bonus_extra=extra if extra not in (None, "") else None,
                note=request.form.get("note"),
            )
    return jsonify(ok=True, status=referral.status(bot, user_id))


@app.route("/broadcast")
@login_required
def broadcast_page():
    return render_template("broadcast.html", active="broadcast", bots=BOTS)


@app.route("/quiz")
@login_required
def quiz():
    return render_template("quiz.html", active="quiz")


@app.route("/quiz/results")
@login_required
def quiz_results_page():
    return render_template("quiz_results.html", active="results")


@app.route("/settings")
@login_required
def settings():
    return render_template(
        "settings.html",
        active="settings",
        bots=BOTS,
        env_password=bool(ENV_PASSWORD),
        min_len=MIN_PASSWORD_LEN,
    )


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


@app.route("/api/events")
@login_required
def api_events():
    bot = request.args.get("bot", "")
    kind = request.args.get("kind", "")
    q = request.args.get("q", "").strip()
    limit = min(max(request.args.get("limit", 50, type=int), 1), 1000)

    where, params = [], []
    if bot:
        where.append("bot = ?")
        params.append(bot)
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if q:
        where.append("(text LIKE ? OR username LIKE ? OR first_name LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like]
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    today = datetime.now(timezone.utc).date()
    first_day = today - timedelta(days=13)

    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM events {where_sql} ORDER BY id DESC LIMIT ?", params + [limit]
        ).fetchall()
        events = [dict(r) for r in rows]
        matched = conn.execute(f"SELECT COUNT(*) FROM events {where_sql}", params).fetchone()[0]

        stats = {
            "total": conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "today": conn.execute(
                "SELECT COUNT(*) FROM events WHERE substr(ts,1,10) = ?", (today.isoformat(),)
            ).fetchone()[0],
            "users": conn.execute("SELECT COUNT(DISTINCT user_id) FROM events").fetchone()[0],
        }
        for key in BOT_KEYS:
            stats[key] = conn.execute(
                "SELECT COUNT(*) FROM events WHERE bot = ?", (key,)
            ).fetchone()[0]

        counts = {
            r["day"]: r["c"]
            for r in conn.execute(
                "SELECT substr(ts,1,10) AS day, COUNT(*) AS c FROM events "
                "WHERE substr(ts,1,10) >= ? GROUP BY day",
                (first_day.isoformat(),),
            )
        }

    # Son 14 gün — mesaj olmayan günlər də 0 kimi göstərilir
    daily = []
    for i in range(14):
        day = (first_day + timedelta(days=i)).isoformat()
        daily.append({"day": day, "count": counts.get(day, 0)})

    blocked = blocked_ids()
    stats["blocked"] = len(blocked)
    for e in events:
        e["blocked"] = e.get("user_id") in blocked

    return jsonify({"events": events, "matched": matched, "stats": stats, "daily": daily})


@app.route("/api/block", methods=["POST"])
@login_required
def api_block():
    uid = request.form.get("user_id", type=int)
    if uid is None:
        return jsonify({"ok": False, "error": "user_id yoxdur"}), 400
    block_user(uid, request.form.get("username") or None)
    return jsonify({"ok": True})


@app.route("/api/unblock", methods=["POST"])
@login_required
def api_unblock():
    uid = request.form.get("user_id", type=int)
    if uid is None:
        return jsonify({"ok": False, "error": "user_id yoxdur"}), 400
    unblock_user(uid)
    return jsonify({"ok": True})


@app.route("/api/settings", methods=["POST"])
@login_required
def api_settings():
    """Panelə daxil edilən token-ləri bazaya saxlayır (boş sahələr dəyişmir)."""
    saved = []
    for key in BOT_KEYS:
        value = (request.form.get(key) or "").strip()
        if not value:
            continue
        if not TOKEN_RE.match(value):
            return jsonify({"ok": False, "error": "Token formatı səhvdir."}), 400
        set_config(f"{key}_token", value)
        saved.append(key)
    return jsonify({"ok": True, "saved": saved})


@app.route("/api/bot/<action>", methods=["POST"])
@login_required
def api_bot(action):
    name = request.form.get("name")
    if name not in BOT_KEYS:
        return jsonify({"ok": False, "error": "Naməlum bot"}), 400
    if action in ("start", "restart") and not token_source(name):
        return jsonify({"ok": False, "error": "Əvvəlcə token əlavə et"}), 400
    if action == "start":
        start_bot(name)
    elif action == "stop":
        stop_bot(name)
    elif action == "restart":
        stop_bot(name)
        start_bot(name)
    else:
        return jsonify({"ok": False, "error": "Naməlum əməliyyat"}), 400
    _autostart_set(name, action != "stop")
    return jsonify({"ok": True, "running": bot_running(name)})


@app.route("/api/bots")
@login_required
def api_bots():
    """Hər botun vəziyyəti: token var mı, haradan gəlir, işləyir mi."""
    result = {}
    for key in BOT_KEYS:
        token = get_config(f"{key}_token") or ""
        source = token_source(key)
        result[key] = {
            "running": bot_running(key),
            "token_set": source is not None,
            "source": source,
            "token_hint": ("…" + token[-4:]) if token and source == "panel" else "",
        }
    return jsonify(result)


@app.route("/api/errors")
@login_required
def api_errors():
    bot = request.args.get("bot", "")
    level = request.args.get("level", "")
    limit = min(max(request.args.get("limit", 50, type=int), 1), 1000)

    where, params = [], []
    if bot:
        where.append("bot = ?")
        params.append(bot)
    if level:
        where.append("level = ?")
        params.append(level)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM errors {where_sql} ORDER BY id DESC LIMIT ?", params + [limit]
        ).fetchall()
        matched = conn.execute(f"SELECT COUNT(*) FROM errors {where_sql}", params).fetchone()[0]
    return jsonify({"errors": [dict(r) for r in rows], "matched": matched})


@app.route("/api/errors/summary")
@login_required
def api_errors_summary():
    """Menyudakı nişan üçün: `since` id-dən sonra neçə yeni xəta var."""
    since = request.args.get("since", 0, type=int)
    with _db() as conn:
        latest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM errors").fetchone()[0]
        new = conn.execute("SELECT COUNT(*) FROM errors WHERE id > ?", (since,)).fetchone()[0]
    return jsonify({"latest": latest, "new": new})


@app.route("/api/errors/clear", methods=["POST"])
@login_required
def api_errors_clear():
    clear_errors()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Söhbətlər: gələn + göndərilən mesajlar, media
# ---------------------------------------------------------------------------
@app.route("/api/chats")
@login_required
def api_chats():
    """Söhbət siyahısı: hər bot + istifadəçi üçün son mesaj və saylar."""
    bot = request.args.get("bot", "")
    q = request.args.get("q", "").strip().lower().lstrip("@")
    bot_sql, params = ("AND bot = ?", [bot, bot]) if bot in BOT_KEYS else ("", [])

    with _db() as conn:
        rows = conn.execute(
            f"""
            WITH msgs AS (
                SELECT bot, chat_id, ts, text, 'text' AS kind, 'in' AS dir
                  FROM events WHERE chat_id IS NOT NULL {bot_sql}
                UNION ALL
                SELECT bot, chat_id, ts, text, kind,
                       CASE WHEN by_admin = 1 THEN 'admin' ELSE 'out' END AS dir
                  FROM outgoing WHERE deleted = 0 {bot_sql}
            ), ranked AS (
                SELECT *,
                       ROW_NUMBER() OVER w_desc AS rn,
                       COUNT(*) OVER w AS total,
                       SUM(dir = 'in') OVER w AS n_in,
                       SUM(kind != 'text') OVER w AS n_media
                  FROM msgs
                WINDOW w AS (PARTITION BY bot, chat_id),
                       w_desc AS (PARTITION BY bot, chat_id ORDER BY ts DESC)
            )
            SELECT bot, chat_id, ts, text, kind, dir, total, n_in, n_media
              FROM ranked WHERE rn = 1 ORDER BY ts DESC LIMIT 500
            """,
            params,
        ).fetchall()
        users = {
            (r["bot"], r["chat_id"]): dict(r)
            for r in conn.execute(
                "SELECT bot, chat_id, user_id, username, first_name FROM events "
                "WHERE id IN (SELECT MAX(id) FROM events GROUP BY bot, chat_id)"
            )
        }

    blocked = blocked_ids()
    result = []
    for r in rows:
        u = users.get((r["bot"], r["chat_id"]), {})
        item = dict(r, username=u.get("username"), first_name=u.get("first_name"),
                    user_id=u.get("user_id") or r["chat_id"])
        item["blocked"] = item["user_id"] in blocked
        if q and not any(q in str(v or "").lower() for v in (item["username"], item["first_name"], r["chat_id"])):
            continue
        result.append(item)
    return jsonify({"chats": result[:300]})


@app.route("/api/chats/<bot>/<int:chat_id>")
@login_required
def api_chat(bot, chat_id):
    """Bir söhbətin bütün mesajları (gələn və göndərilən) vaxt sırası ilə."""
    if bot not in BOT_KEYS:
        return jsonify({"ok": False, "error": "Naməlum bot"}), 404
    show_deleted = request.args.get("deleted") == "1"
    limit = 300
    with _db() as conn:
        incoming = conn.execute(
            "SELECT id, ts, text, kind, platform FROM events WHERE bot = ? AND chat_id = ? "
            "ORDER BY ts DESC LIMIT ?", (bot, chat_id, limit),
        ).fetchall()
        outgoing = conn.execute(
            "SELECT * FROM outgoing WHERE bot = ? AND chat_id = ? "
            + ("" if show_deleted else "AND deleted = 0 ")
            + "ORDER BY ts DESC LIMIT ?", (bot, chat_id, limit),
        ).fetchall()
        hidden = conn.execute(
            "SELECT COUNT(*) FROM outgoing WHERE bot = ? AND chat_id = ? AND deleted = 1",
            (bot, chat_id),
        ).fetchone()[0]
        user = conn.execute(
            "SELECT user_id, username, first_name FROM events WHERE bot = ? AND chat_id = ? "
            "ORDER BY id DESC LIMIT 1", (bot, chat_id),
        ).fetchone()

    items = [dict(r, dir="in", in_kind=r["kind"], kind="text") for r in incoming]
    items += [dict(r, dir="out") for r in outgoing]
    items.sort(key=lambda m: (m["ts"], m["dir"] == "out", m["id"]))
    user = dict(user) if user else {"user_id": chat_id, "username": None, "first_name": None}
    user["blocked"] = (user["user_id"] or chat_id) in blocked_ids()
    return jsonify({
        "bot": bot,
        "chat_id": chat_id,
        "user": user,
        "messages": items[-limit:],
        "hidden_deleted": hidden,
    })


_TG_ERRORS = {
    "bot was blocked by the user": "İstifadəçi botu bloklayıb — mesaj çatdırıla bilməz.",
    "chat not found": "Bu istifadəçi ilə söhbət tapılmadı (botu hələ başlatmayıb).",
    "user is deactivated": "İstifadəçinin Telegram hesabı silinib.",
    "message is too long": "Mesaj çox uzundur.",
    "too many requests": "Telegram çox sorğu səbəbindən gözləməyi tələb edir — bir az sonra yenidən cəhd et.",
    "wrong file identifier": "Fayl Telegram tərəfindən qəbul edilmədi.",
    "request entity too large": TELEGRAM_TOO_LARGE,
}


_send_method = broadcast.send_method


@app.route("/api/chats/<bot>/<int:chat_id>/send", methods=["POST"])
@login_required
def api_chat_send(bot, chat_id):
    """Admin paneldən istifadəçiyə botun adından mesaj və ya fayl göndərir."""
    if bot not in BOT_KEYS:
        return jsonify({"ok": False, "error": "Naməlum bot"}), 404
    token = bot_token(bot)
    if not token:
        return jsonify({"ok": False, "error": "Bu bot üçün token yoxdur — Tənzimləmələrdə əlavə et."}), 400

    if (request.content_length or 0) > TELEGRAM_UPLOAD_LIMIT + 1024 * 1024:  # forma sahələri üçün bir az ehtiyat
        return jsonify({"ok": False, "error": TELEGRAM_TOO_LARGE}), 413
    text = (request.form.get("text") or "").strip()
    upload = request.files.get("file")
    if upload and not upload.filename:
        upload = None
    if not text and not upload:
        return jsonify({"ok": False, "error": "Mesaj boşdur."}), 400

    api_url = f"https://api.telegram.org/bot{token}"
    try:
        if upload:
            if len(text) > 1024:
                return jsonify({"ok": False, "error": "Fayl altındakı yazı 1024 simvoldan uzun ola bilməz."}), 400
            upload.stream.seek(0, os.SEEK_END)
            size = upload.stream.tell()
            upload.stream.seek(0)
            if size > TELEGRAM_UPLOAD_LIMIT:
                return jsonify({"ok": False, "error": TELEGRAM_TOO_LARGE}), 413
            method, field = _send_method(upload.mimetype or "", size)
            data = {"chat_id": chat_id}
            if text:
                data["caption"] = text
            if method == "sendVideo":
                data["supports_streaming"] = "true"
            resp = requests.post(
                f"{api_url}/{method}",
                data=data,
                files={field: (upload.filename, upload.stream, upload.mimetype or "application/octet-stream")},
                timeout=(15, 300),
            )
        else:
            if len(text) > 4096:
                return jsonify({"ok": False, "error": "Mesaj 4096 simvoldan uzun ola bilməz."}), 400
            resp = requests.post(f"{api_url}/sendMessage", data={"chat_id": chat_id, "text": text}, timeout=30)
        result = resp.json()
    except Exception:  # noqa: BLE001 — xəta mətnində token ola bilər, göstərmirik
        return jsonify({"ok": False, "error": "Telegram-a qoşulmaq alınmadı."}), 502

    if not result.get("ok"):
        desc = str(result.get("description", ""))
        status = members.status_from_error(desc)
        if status:
            members.set_status(bot, chat_id, status)
        friendly = next((msg for key, msg in _TG_ERRORS.items() if key in desc.lower()), None)
        return jsonify({"ok": False, "error": friendly or f"Telegram: {desc}"}), 400

    log_outgoing(bot, result["result"], by_admin=True)
    return jsonify({"ok": True, "message_id": result["result"].get("message_id")})


_TG_FILE_LIMIT = 20 * 1024 * 1024  # Telegram bot API faylları 20 MB-a qədər verir
_file_paths: dict = {}  # (bot, file_id) -> (file_path, vaxt)


def _telegram_file_path(bot: str, token: str, file_id: str):
    """file_id -> Telegram serverindəki fayl yolu (1 saat keşlənir)."""
    cached = _file_paths.get((bot, file_id))
    if cached and time.time() - cached[1] < 3000:
        return cached[0], None
    try:
        data = requests.get(
            f"https://api.telegram.org/bot{token}/getFile", params={"file_id": file_id}, timeout=20
        ).json()
    except Exception:  # noqa: BLE001 — xəta mətnində token ola bilər, göstərmirik
        return None, "Telegram-a qoşulmaq alınmadı."
    if not data.get("ok"):
        desc = str(data.get("description", ""))
        if "too big" in desc.lower():
            return None, "too_big"
        return None, desc or "Fayl tapılmadı."
    path = data["result"]["file_path"]
    _file_paths[(bot, file_id)] = (path, time.time())
    return path, None


@app.route("/media/<bot>/<path:file_id>")
@login_required
def media(bot, file_id):
    """Botun göndərdiyi faylı Telegram-dan gətirib brauzerə ötürür (token gizli qalır)."""
    if bot not in BOT_KEYS:
        return jsonify({"ok": False, "error": "Naməlum bot"}), 404
    with _db() as conn:
        row = conn.execute(
            "SELECT kind, mime, file_name, file_id = ? AS is_main FROM outgoing "
            "WHERE bot = ? AND (file_id = ? OR thumb_file_id = ?) LIMIT 1",
            (file_id, bot, file_id, file_id),
        ).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "Fayl tapılmadı"}), 404
    token = bot_token(bot)
    if not token:
        return jsonify({"ok": False, "error": "Bot token-i yoxdur"}), 404

    path, error = _telegram_file_path(bot, token, file_id)
    if error == "too_big":
        return jsonify({"ok": False, "error": "Telegram 20 MB-dan böyük faylları panelə vermir."}), 413
    if error:
        return jsonify({"ok": False, "error": error}), 502

    headers = {"Range": request.headers["Range"]} if "Range" in request.headers else {}
    try:
        upstream = requests.get(
            f"https://api.telegram.org/file/bot{token}/{path}", headers=headers, stream=True, timeout=(10, 60)
        )
    except Exception:  # noqa: BLE001
        return jsonify({"ok": False, "error": "Telegram-a qoşulmaq alınmadı."}), 502

    if row["is_main"]:
        mime = row["mime"] or {"photo": "image/jpeg", "sticker": "image/webp"}.get(row["kind"])
    else:
        mime = "image/jpeg"  # video / audio örtüyü
    out_headers = {
        "Content-Type": mime or upstream.headers.get("Content-Type", "application/octet-stream"),
        "Cache-Control": "private, max-age=3600",
        "Accept-Ranges": upstream.headers.get("Accept-Ranges", "bytes"),
    }
    for h in ("Content-Length", "Content-Range"):
        if h in upstream.headers:
            out_headers[h] = upstream.headers[h]
    if request.args.get("dl") == "1":
        name = row["file_name"] or os.path.basename(path)
        out_headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    def body():
        try:
            yield from upstream.iter_content(64 * 1024)
        finally:
            upstream.close()

    return Response(body(), status=upstream.status_code, headers=out_headers)


@app.route("/api/system")
@login_required
def api_system():
    return jsonify({
        "ffmpeg": ffmpeg_location(),
        "ffmpeg_custom": get_config("ffmpeg_location") or "",
        "js_runtimes": {name: info["path"] for name, info in js_runtimes().items()},
    })


@app.route("/api/ffmpeg", methods=["POST"])
@login_required
def api_ffmpeg():
    """FFmpeg yolunu saxlayır. Boş göndərilsə sistem PATH-də axtarılır."""
    location = (request.form.get("location") or "").strip().strip('"')
    if location and not resolve(location):
        return jsonify({"ok": False, "error": "Bu yolda ffmpeg tapılmadı."}), 400
    set_config("ffmpeg_location", location)
    return jsonify({"ok": True, "ffmpeg": ffmpeg_location()})


@app.route("/api/instagram")
@login_required
def api_instagram():
    """Instagram sessiyasının vəziyyəti (Full HD profil şəkli və story üçün)."""
    if os.environ.get("INSTA_SESSIONID"):
        return jsonify({"connected": True, "source": "env", "method": "env", "username": ""})
    if instagram.saved_session():
        method = "password"
    elif get_config("instagram_sessionid"):
        method = "sessionid"
    else:
        method = None
    return jsonify({
        "connected": method is not None,
        "source": "panel" if method else None,
        "method": method,
        "username": get_config("instagram_username") or "",
        "browser_tls": instagram.BROWSER_TLS,
    })


@app.route("/api/instagram/login", methods=["POST"])
@login_required
def api_instagram_login():
    """İstifadəçi adı + şifrə ilə giriş. Şifrə heç yerdə saxlanmır."""
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    if not username or not password:
        return jsonify({"ok": False, "error": "İstifadəçi adı və şifrəni yaz."}), 400
    try:
        status, value = instagram.login_with_password(username, password)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": instagram.login_error_message(exc)}), 400
    if status == "2fa":
        return jsonify({"ok": True, "need_2fa": True, "token": value})
    return jsonify({"ok": True, "username": value})


@app.route("/api/instagram/2fa", methods=["POST"])
@login_required
def api_instagram_2fa():
    token = request.form.get("token") or ""
    code = (request.form.get("code") or "").strip()
    if not code:
        return jsonify({"ok": False, "error": "Təsdiq kodunu yaz."}), 400
    try:
        username = instagram.finish_two_factor(token, code)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc), "expired": True}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": instagram.login_error_message(exc)}), 400
    return jsonify({"ok": True, "username": username})


@app.route("/api/instagram", methods=["POST"])
@login_required
def api_instagram_save():
    sessionid = (request.form.get("sessionid") or "").strip().strip('"')
    if not sessionid:
        return jsonify({"ok": False, "error": "sessionid boşdur."}), 400
    username, reason = instagram.check_session_detailed(sessionid)
    if not username:
        return jsonify({"ok": False, "error": reason}), 400
    set_config("instagram_session", "")  # şifrə ilə girişi əvəz edir
    set_config("instagram_sessionid", sessionid)
    set_config("instagram_username", username)
    instagram.forget_session()
    return jsonify({"ok": True, "username": username})


@app.route("/api/instagram/disconnect", methods=["POST"])
@login_required
def api_instagram_disconnect():
    set_config("instagram_session", "")
    set_config("instagram_sessionid", "")
    set_config("instagram_username", "")
    instagram.forget_session()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Testlər (quiz_bot): PDF test bankları, suallar, imtahan quruluşu
# ---------------------------------------------------------------------------
_quiz_ready = False


def _quiz():
    global _quiz_ready
    if not _quiz_ready:
        quiz_store.init()
        _quiz_ready = True
    return quiz_store


@app.route("/api/quiz/summary")
@login_required
def api_quiz_summary():
    store = _quiz()
    return jsonify({
        "subjects": store.subjects(),
        "minutes": store.exam_minutes(),
        "admins": sorted(store.admins()),
        "stats": store.panel_stats(),
        "sources": store.sources(),
        "topics": store.topics(),
    })


# ---- Test nəticələri ----
def _quiz_logic():
    from quiz_bot import bot as quiz_bot_logic  # is_correct, səhvlərin icmalı — botla eyni qaydalar

    _quiz()
    return quiz_bot_logic


def _with_names(items):
    found = members.names("quiz_bot", [i["user_id"] for i in items])
    for it in items:
        it["user"] = found.get(it["user_id"]) or {}
    return items


@app.route("/api/quiz/results")
@login_required
def api_quiz_results():
    store = _quiz()
    q = (request.args.get("q") or "").strip()
    user_ids = None
    if request.args.get("user", type=int):
        user_ids = [request.args.get("user", type=int)]
    elif q:
        user_ids = members.search_ids("quiz_bot", q)
    total, items = store.results(request.args.get("subject") or None, None, request.args.get("mode") or None,
                                 user_ids, offset=max(0, request.args.get("offset", 0, type=int) or 0),
                                 limit=min(100, request.args.get("limit", 50, type=int) or 50))
    topics = {t["id"]: t["name"] for t in store.topics()}
    for it in items:
        it["topic"] = topics.get(it["topic_id"])
    return jsonify({"total": total, "items": _with_names(items), "summary": store.results_summary(),
                    "subjects": store.subjects()})


@app.route("/api/quiz/results/<int:sid>")
@login_required
def api_quiz_result_detail(sid):
    store = _quiz()
    logic = _quiz_logic()
    session = store.get_session(sid)
    if not session or not session["finished"]:
        return jsonify({"ok": False, "error": "Test tapılmadı."}), 404
    qmap = store.questions_by_ids(session["qids"])
    subjects = {s["key"]: s for s in store.subjects()}
    rows = []
    for pos, (qid, ans) in enumerate(zip(session["qids"], session["answers"])):
        q = qmap.get(qid)
        if not q:
            rows.append({"num": pos + 1, "deleted": True})
            continue
        order = session["orders"][pos] if pos < len(session["orders"]) else list(range(len(q["options"])))
        row = {"num": pos + 1, "id": qid, "subject": subjects.get(q["subject"], {}).get("name", q["subject"]),
               "image": bool(q.get("image")), "image_name": q.get("image"), "text": q["text"], "pdf_num": q["num"],
               "status": "blank" if ans is None else ("correct" if logic.is_correct(q, ans) else "wrong")}
        if q["options"]:
            row["options"] = [] if q.get("image") else [
                {"letter": logic.shown_letter(session, pos, o), "text": q["options"][o],
                 "right": o == q["correct"], "mine": o == ans} for o in order]
            row["mine"] = logic.shown_letter(session, pos, ans) if ans is not None else None
            row["right"] = logic.shown_letter(session, pos, q["correct"]) if q["correct"] is not None else "—"
        else:
            row["mine"] = None if ans is None else str(ans)
            row["right"] = q["correct_text"] or "—"
        rows.append(row)
    info = _with_names([{k: session[k] for k in ("id", "user_id", "mode", "kind", "subject", "started", "finished",
                                                  "total", "correct")}])[0]
    info["title"] = logic.review_title(session)
    return jsonify({"ok": True, "session": info, "questions": rows})


@app.route("/api/quiz/results/<int:sid>/review.pdf")
@login_required
def api_quiz_result_pdf(sid):
    store = _quiz()
    logic = _quiz_logic()
    session = store.get_session(sid)
    if not session or not session["finished"]:
        return jsonify({"ok": False, "error": "Test tapılmadı."}), 404
    from quiz_bot import review

    items = logic.review_items(session)
    if not items:
        return jsonify({"ok": False, "error": "Bu testdə səhv yoxdur."}), 404
    name = members.names("quiz_bot", [session["user_id"]]).get(session["user_id"], {})
    who = " ".join(filter(None, [name.get("first_name"), name.get("last_name")])) or f"ID {session['user_id']}"
    when = datetime.fromtimestamp(session["finished"]).strftime("%d.%m.%Y %H:%M")
    data = review.pdf(items, f"Səhvlər: {logic.review_title(session)}",
                      f"{who} · {when} · nəticə: {session['correct'] or 0}/{session['total']}")
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=sehvler_{sid}.pdf"})


@app.route("/api/quiz/leaderboard")
@login_required
def api_quiz_leaderboard():
    return jsonify({"items": _with_names(_quiz().leaderboard(200))})


@app.route("/api/quiz/hardest")
@login_required
def api_quiz_hardest():
    items = _quiz().hardest(request.args.get("subject") or None, max(1, request.args.get("min", 3, type=int) or 3))
    return jsonify({"items": items})


# ---- Səhv kəsilmiş sualın şəklini əl ilə düzəltmək ----
_PAGE_CACHE = None  # OrderedDict: (pdf, səhifə) -> (şəkil, PNG, səhifə sayı)


def _pdf_page(path: str, index: int):
    """(şəkil, PNG, səhifə sayı) — son açılan bir neçə səhifə yaddaşda qalır."""
    global _PAGE_CACHE
    from collections import OrderedDict

    from quiz_bot import ocr

    if _PAGE_CACHE is None:
        _PAGE_CACHE = OrderedDict()
    key = (path, index)
    if key not in _PAGE_CACHE:
        with open(path, "rb") as fh:
            img, count = ocr.render_page(fh.read(), index)
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=3)
        _PAGE_CACHE[key] = (img, buf.getvalue(), count)
        while len(_PAGE_CACHE) > 6:
            _PAGE_CACHE.popitem(last=False)
    _PAGE_CACHE.move_to_end(key)
    return _PAGE_CACHE[key]


def _crop_target(qid):
    store = _quiz()
    q = store.question(qid)
    if not q or not q.get("image"):
        return None, None, "Bu sual şəkilli deyil."
    path = store.source_pdf(q["source_id"])
    if not path:
        return q, None, ("Bu PDF köhnə versiyada yüklənib — şəkli düzəltmək üçün PDF-i yenidən yüklə "
                         "(işarələdiyin cavablar saxlanılır).")
    return q, path, None


@app.route("/api/quiz/questions/<int:qid>/crop")
@login_required
def api_quiz_crop_info(qid):
    q, path, error = _crop_target(qid)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    rects = q.get("crop") or []
    page = rects[0][0] if rects else 0
    img, _png, count = _pdf_page(path, page)
    return jsonify({"ok": True, "source_id": q["source_id"], "pages": count, "rects": rects,
                    "width": img.width, "height": img.height, "num": q["num"], "subject": q["subject"],
                    "condition": _cond_json(_quiz().condition(q.get("cond_id")))})


@app.route("/api/quiz/sources/<int:source_id>/page/<int:index>.png")
@login_required
def api_quiz_source_page(source_id, index):
    path = _quiz().source_pdf(source_id)
    if not path:
        return jsonify({"ok": False, "error": "PDF tapılmadı."}), 404
    try:
        _img, png, _count = _pdf_page(path, index)
    except (IndexError, ValueError):
        return jsonify({"ok": False, "error": "Belə səhifə yoxdur."}), 404
    return Response(png, mimetype="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.route("/api/quiz/questions/<int:qid>/crop", methods=["POST"])
@login_required
def api_quiz_crop_save(qid):
    from quiz_bot import ocr

    q, path, error = _crop_target(qid)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    body = request.get_json(silent=True) or {}
    raw = body.get("rects") or []
    cond = None
    if body.get("cond_id"):
        cond = _quiz().condition(int(body["cond_id"]))
        if not cond or cond["subject"] != q["subject"]:
            return jsonify({"ok": False, "error": "Şərt tapılmadı."}), 404
    if not 1 <= len(raw) <= 6:
        return jsonify({"ok": False, "error": "Ən az bir, ən çox 6 hissə seç."}), 400
    pages, rects = {}, []
    try:
        for page, x0, y0, x1, y1 in raw:
            page = int(page)
            img, _png, count = _pdf_page(path, page)
            x0, x1 = sorted((max(0, min(img.width, int(x0))), max(0, min(img.width, int(x1)))))
            y0, y1 = sorted((max(0, min(img.height, int(y0))), max(0, min(img.height, int(y1)))))
            if x1 - x0 < 20 or y1 - y0 < 20:
                return jsonify({"ok": False, "error": "Hissə çox kiçikdir."}), 400
            pages[page] = img
            rects.append([page, x0, y0, x1, y1])
    except (TypeError, ValueError, IndexError):
        return jsonify({"ok": False, "error": "Hissələr səhvdir."}), 400
    head = None
    if cond:
        from PIL import Image

        head = Image.open(_quiz().condition_path(cond)).convert("L")
    png = ocr.crop_rects(pages, rects, head)
    return jsonify({"ok": True, "item": _quiz().set_image(qid, png, rects, cond["id"] if cond else None)})


# ---- YouTube cookies (serverdə "bot olmadığını təsdiqlə" xətası üçün) ----
@app.route("/api/youtube-cookies", methods=["GET", "POST"])
@login_required
def api_youtube_cookies():
    from shared import ytdlp

    if request.method == "POST":
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return jsonify({"ok": False, "error": "cookies.txt faylını seç."}), 400
        raw = upload.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return jsonify({"ok": False, "error": "Fayl çox böyükdür — yalnız youtube.com cookies-ni ixrac et."}), 400
        text = raw.decode("utf-8", errors="replace")
        error = ytdlp.validate_cookies(text)
        if error:
            return jsonify({"ok": False, "error": error}), 400
        ytdlp.save_cookies(text)
        ytdlp.refresh_cookies()  # dərhal yoxla: hesab həqiqətən daxil olub?
    return jsonify({"ok": True, **ytdlp.cookies_status()})


@app.route("/api/youtube-cookies/refresh", methods=["POST"])
@login_required
def api_youtube_cookies_refresh():
    from shared import ytdlp

    ytdlp.refresh_cookies()
    return jsonify({"ok": True, **ytdlp.cookies_status()})


@app.route("/api/youtube-cookies/delete", methods=["POST"])
@login_required
def api_youtube_cookies_delete():
    from shared import ytdlp

    ytdlp.delete_cookies()
    return jsonify({"ok": True, **ytdlp.cookies_status()})


# ---- İstifadəçi tətbiqi (/app, Android APK) ----
@app.route("/api/userapp", methods=["GET", "POST"])
@login_required
def api_userapp():
    from web import userapp

    if request.method == "POST":
        set_config("user_app_enabled", "1" if request.form.get("enabled") == "1" else "0")
    return jsonify({"ok": True, "enabled": userapp.enabled(), "name": userapp.APP_NAME,
                    "apk": os.path.isfile(userapp.APK_PATH), "this_url": request.host_url.rstrip("/"),
                    "lan_urls": userapp.lan_addresses(PORT)})


# ---- Şərtlər kitabxanası ----
def _cond_json(c):
    if not c:
        return None
    return {"id": c["id"], "text": c["text"], "used": c.get("used", 0), "created": c["created"],
            "image_url": f"/api/quiz/conditions/{c['id']}/image?v={c['fingerprint'][:8]}"}


@app.route("/api/quiz/conditions")
@login_required
def api_quiz_conditions():
    return jsonify({"items": [_cond_json(c) for c in _quiz().conditions(request.args.get("subject") or None)]})


@app.route("/api/quiz/conditions/<int:cid>/image")
@login_required
def api_quiz_condition_image(cid):
    path = _quiz().condition_path(_quiz().condition(cid))
    if not path:
        return jsonify({"ok": False, "error": "Şərt tapılmadı."}), 404
    return send_file(path, mimetype="image/png", max_age=86400)


@app.route("/api/quiz/conditions", methods=["POST"])
@login_required
def api_quiz_condition_add():
    """Redaktorda seçilmiş hissə şərt kimi saxlanılır (PDF səhifəsindən kəsilir)."""
    from quiz_bot import ocr

    body = request.get_json(silent=True) or {}
    q, path, error = _crop_target(int(body.get("question_id") or 0))
    if error:
        return jsonify({"ok": False, "error": error}), 400
    try:
        page, x0, y0, x1, y1 = (int(v) for v in body.get("rect"))
        img, _png, _count = _pdf_page(path, page)
    except (TypeError, ValueError, IndexError):
        return jsonify({"ok": False, "error": "Hissə səhvdir."}), 400
    x0, x1 = sorted((max(0, min(img.width, x0)), max(0, min(img.width, x1))))
    y0, y1 = sorted((max(0, min(img.height, y0)), max(0, min(img.height, y1))))
    if x1 - x0 < 20 or y1 - y0 < 20:
        return jsonify({"ok": False, "error": "Hissə çox kiçikdir."}), 400
    png = ocr.png(ocr._trim(img.crop((x0, y0, x1, y1))))
    c = _quiz().add_condition(q["subject"], png, (body.get("text") or "").strip() or None, q["source_id"],
                              [page, x0, y0, x1, y1])
    return jsonify({"ok": True, "item": _cond_json(c)})


@app.route("/api/quiz/conditions/<int:cid>/delete", methods=["POST"])
@login_required
def api_quiz_condition_delete(cid):
    _quiz().delete_condition(cid)
    return jsonify({"ok": True})


# ---- Mövzular (kateqoriyalar) ----
@app.route("/api/quiz/topics", methods=["POST"])
@login_required
def api_quiz_topic_add():
    store = _quiz()
    name = (request.form.get("name") or "").strip()
    subj = store.subject(request.form.get("subject", ""))
    if not subj:
        return jsonify({"ok": False, "error": "Fənni seç."}), 400
    if not 1 <= len(name) <= 60:
        return jsonify({"ok": False, "error": "Mövzunun adı 1–60 simvol olmalıdır."}), 400
    return jsonify({"ok": True, "id": store.add_topic(subj["key"], name)})


@app.route("/api/quiz/topics/<int:topic_id>", methods=["POST"])
@login_required
def api_quiz_topic_rename(topic_id):
    name = (request.form.get("name") or "").strip()
    if not 1 <= len(name) <= 60:
        return jsonify({"ok": False, "error": "Mövzunun adı 1–60 simvol olmalıdır."}), 400
    _quiz().rename_topic(topic_id, name)
    return jsonify({"ok": True})


@app.route("/api/quiz/topics/<int:topic_id>/delete", methods=["POST"])
@login_required
def api_quiz_topic_delete(topic_id):
    return jsonify({"ok": True, "freed": _quiz().delete_topic(topic_id)})


@app.route("/api/quiz/assign-topic", methods=["POST"])
@login_required
def api_quiz_assign_topic():
    """Suallara mövzu: ids=[...] və ya source_id (+ istəyə görə num_from/num_to — PDF-də sual nömrələri)."""
    store = _quiz()
    body = request.get_json(silent=True) or {}
    topic_id = int(body.get("topic_id") or 0) or None
    if topic_id and not store.topic(topic_id):
        return jsonify({"ok": False, "error": "Mövzu tapılmadı."}), 404
    num = lambda k: int(body[k]) if str(body.get(k) or "").strip().isdigit() else None  # noqa: E731
    if body.get("ids") is None and body.get("source_id") is None:
        return jsonify({"ok": False, "error": "Hansı suallar?"}), 400
    n = store.set_topic(topic_id, ids=body.get("ids"), source_id=body.get("source_id"),
                        num_from=num("num_from"), num_to=num("num_to"))
    return jsonify({"ok": True, "updated": n})


@app.route("/api/quiz/settings", methods=["POST"])
@login_required
def api_quiz_settings():
    store = _quiz()
    try:
        minutes = int(request.form.get("minutes") or store.exam_minutes())
    except ValueError:
        return jsonify({"ok": False, "error": "Vaxt rəqəm olmalıdır."}), 400
    if not 5 <= minutes <= 600:
        return jsonify({"ok": False, "error": "Vaxt 5–600 dəqiqə arasında olmalıdır."}), 400
    admin_ids = [int(x) for x in re.findall(r"\d{4,}", request.form.get("admins", ""))]
    for subj in store.subjects():
        raw = request.form.get(f"count_{subj['key']}")
        if raw is not None:
            if not raw.strip().isdigit() or int(raw) > 500:
                return jsonify({"ok": False, "error": f"{subj['name']}: sual sayı 0–500 olmalıdır."}), 400
            store.update_subject(subj["key"], exam_count=int(raw))
    store.save_settings(minutes=minutes, admin_ids=admin_ids)
    return jsonify({"ok": True})


@app.route("/api/quiz/subjects", methods=["POST"])
@login_required
def api_quiz_add_subject():
    name = (request.form.get("name") or "").strip()
    if not 2 <= len(name) <= 40:
        return jsonify({"ok": False, "error": "Fənnin adı 2–40 simvol olmalıdır."}), 400
    emoji = (request.form.get("emoji") or "📘").strip()[:4]
    key = _quiz().add_subject(name, emoji)
    return jsonify({"ok": True, "key": key})


# PDF-in oxunması (xüsusən OCR) uzun çəkə bilər — fonda işləyir, panel irəliləyişi soruşur
_QUIZ_JOBS: dict = {}


def _quiz_job(job_id, data, filename, subj, first_is_correct, ocr_mode, page_range=None, topic_id=None):
    job = _QUIZ_JOBS[job_id]

    def progress(page, pages):
        job.update(page=page, pages=pages)

    try:
        result = quiz_parser.parse_pdf(data, first_is_correct, ocr_mode, get_config("tesseract_cmd"), progress,
                                       page_range)
        if not result.questions:
            job.update(state="error", error=" ".join(result.warnings) or "Sual tapılmadı.")
            return
        stats = _quiz().save_parsed(subj["key"], filename, result, topic_id, pdf=data)
        issues = stats.pop("problem_list")[:50]
        job.update(state="done", result={
            **stats, "pages": result.pages, "found": len(result.questions), "ocr": result.ocr,
            "key_found": result.key_found, "warnings": result.warnings, "issues": issues,
            "page_range": list(page_range) if page_range else None,
        })
    except Exception as exc:  # noqa: BLE001
        log_error("quiz_bot", f"PDF oxunmadı: {clean_error(exc)}", context=f"Panel: {filename}")
        job.update(state="error", error=f"PDF oxunmadı: {clean_error(exc)}")


@app.route("/api/quiz/upload", methods=["POST"])
@login_required
def api_quiz_upload():
    store = _quiz()
    upload = request.files.get("file")
    subj = store.subject(request.form.get("subject", ""))
    if not upload or not upload.filename:
        return jsonify({"ok": False, "error": "PDF faylı seçilməyib."}), 400
    if not subj:
        return jsonify({"ok": False, "error": "Fənni seç."}), 400
    data = upload.read()
    if not data.startswith(b"%PDF"):
        return jsonify({"ok": False, "error": "Bu fayl PDF deyil."}), 400
    # Səhifə aralığı (istəyə bağlı): məs. kitabın yalnız 120–150-ci səhifələri testdir
    first, last = (request.form.get(k, "").strip() for k in ("page_start", "page_end"))
    spec = request.form.get("pages") or (f"{first}-{last}" if first or last else "")
    try:
        page_range = quiz_parser.parse_page_range(spec, quiz_parser.page_count(data)) if spec else None
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001 — zədəli PDF
        return jsonify({"ok": False, "error": f"PDF oxunmadı: {clean_error(exc)}"}), 400
    topic_id = request.form.get("topic", type=int) or None
    if topic_id and (store.topic(topic_id) or {}).get("subject") != subj["key"]:
        return jsonify({"ok": False, "error": "Mövzu bu fənnə aid deyil."}), 400
    for old in [k for k, j in _QUIZ_JOBS.items() if time.time() - j["created"] > 3600]:
        _QUIZ_JOBS.pop(old, None)
    job_id = secrets.token_hex(8)
    _QUIZ_JOBS[job_id] = {"state": "running", "page": 0, "pages": 0, "created": time.time(), "filename": upload.filename}
    ocr_mode = "force" if request.form.get("images") == "1" else "auto"
    threading.Thread(target=_quiz_job, daemon=True,
                     args=(job_id, data, upload.filename, subj, request.form.get("mode") == "a", ocr_mode,
                           page_range, topic_id)).start()
    return jsonify({"ok": True, "job": job_id})


@app.route("/api/quiz/jobs/<job_id>")
@login_required
def api_quiz_job(job_id):
    job = _QUIZ_JOBS.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Yükləmə tapılmadı."}), 404
    return jsonify({"ok": True, **{k: v for k, v in job.items() if k != "created"}})


@app.route("/api/quiz/image/<int:qid>")
@login_required
def api_quiz_image(qid):
    path = _quiz().image_path(_quiz().question(qid))
    if not path:
        return jsonify({"ok": False, "error": "Şəkil tapılmadı."}), 404
    return send_file(path, mimetype="image/png", max_age=3600)


@app.route("/api/quiz/ocr", methods=["GET", "POST"])
@login_required
def api_quiz_ocr():
    from quiz_bot import ocr

    if request.method == "POST":
        path = (request.form.get("path") or "").strip().strip('"')
        exe = os.path.join(path, "tesseract.exe" if os.name == "nt" else "tesseract") if os.path.isdir(path) else path
        if path and not os.path.isfile(exe):
            return jsonify({"ok": False, "error": "Bu yolda tesseract tapılmadı."}), 400
        set_config("tesseract_cmd", path)
    info = ocr.status(get_config("tesseract_cmd"))
    info["configured"] = get_config("tesseract_cmd") or ""
    return jsonify(info | {"ok": True, "ready": info["ok"]})


@app.route("/api/quiz/questions")
@login_required
def api_quiz_questions():
    total, items = _quiz().list_questions(
        request.args.get("subject") or None,
        (request.args.get("q") or "").strip(),
        request.args.get("problems") == "1",
        offset=max(0, int(request.args.get("offset", 0) or 0)),
        limit=min(200, int(request.args.get("limit", 30) or 30)),
        oldest_first=request.args.get("order") != "desc",  # PDF-dəki sıra ilə: birinci sual birinci
        topic_id=request.args.get("topic") or None,
    )
    return jsonify({"total": total, "items": items})


@app.route("/api/quiz/questions/<int:qid>", methods=["POST"])
@login_required
def api_quiz_question_update(qid):
    store = _quiz()
    body = request.get_json(silent=True) or {}
    fields = {}
    if "text" in body:
        fields["text"] = str(body["text"]).strip()
    if "passage" in body:
        fields["passage"] = str(body["passage"] or "").strip() or None
    if "options" in body:
        options = [str(o).strip() for o in body["options"] if str(o).strip()][:5]
        fields["options"] = options
    if "option_count" in body:  # şəkilli sual: variant sayı (hərflər şəklin içindədir)
        count = max(0, min(5, int(body["option_count"])))
        current = store.question(qid) or {}
        texts = (current.get("options") or [])[:count]
        fields["options"] = texts + list("ABCDE"[len(texts):count])
        if count == 0:
            fields["correct"] = None
    if "correct" in body:
        fields["correct"] = None if body["correct"] in (None, "") else int(body["correct"])
    if "correct_text" in body:
        fields["correct_text"] = str(body["correct_text"] or "").strip() or None
    if "active" in body:
        fields["active"] = 1 if body["active"] else 0
    if "topic_id" in body:
        fields["topic_id"] = int(body["topic_id"] or 0) or None
    updated = store.update_question(qid, **fields)
    if not updated:
        return jsonify({"ok": False, "error": "Sual tapılmadı."}), 404
    return jsonify({"ok": True, "item": updated})


@app.route("/api/quiz/questions/<int:qid>/delete", methods=["POST"])
@login_required
def api_quiz_question_delete(qid):
    _quiz().delete_question(qid)
    return jsonify({"ok": True})


@app.route("/api/quiz/sources/<int:source_id>/delete", methods=["POST"])
@login_required
def api_quiz_source_delete(source_id):
    deleted = _quiz().delete_source(source_id)
    return jsonify({"ok": True, "deleted": deleted})


# ---------------------------------------------------------------------------
# Toplu mesaj
# ---------------------------------------------------------------------------
_broadcast_ready = False


def _bc():
    global _broadcast_ready
    if not _broadcast_ready:
        broadcast.init()
        _broadcast_ready = True
    return broadcast


def _audience_args(source):
    bots = [b for b in (source.get("bots") or "").split(",") if b in BOT_KEYS]
    try:
        days = max(0, min(3650, int(source.get("days") or 0)))
    except ValueError:
        days = 0
    return bots, days, source.get("dedupe", "0") == "1"  # standart: hər botdan ayrıca


@app.route("/api/broadcast/audience")
@login_required
def api_broadcast_audience():
    bots, days, dedupe = _audience_args(request.args)
    all_bots = _bc().audience(BOT_KEYS, days, dedupe=False)["per_bot"]
    picked = _bc().audience(bots, days, dedupe)
    return jsonify({
        "ok": True, "total": len(picked["recipients"]), "per_bot": picked["per_bot"],
        "excluded": picked["excluded"], "bots_all": all_bots,
        "tokens": {b: bool(bot_token(b)) for b in BOT_KEYS},
    })


@app.route("/api/broadcast", methods=["POST"])
@login_required
def api_broadcast_send():
    bc = _bc()
    if any(j["status"] == "running" for j in bc.history(5)):
        return jsonify({"ok": False, "error": "Başqa toplu göndəriş hələ davam edir — bitməsini gözlə və ya dayandır."}), 409
    bots, days, dedupe = _audience_args(request.form)
    if not bots:
        return jsonify({"ok": False, "error": "Ən az bir bot seç."}), 400
    missing = [_bot(b)["label"] for b in bots if not bot_token(b)]
    if missing:
        return jsonify({"ok": False, "error": f"Token yoxdur: {', '.join(missing)} — Tənzimləmələrdə əlavə et."}), 400
    text = (request.form.get("text") or "").strip()
    html = request.form.get("html") == "1"
    upload = request.files.get("file")
    if upload and not upload.filename:
        upload = None
    file_bytes = upload.read() if upload else None
    if not text and not file_bytes:
        return jsonify({"ok": False, "error": "Mesaj boşdur — mətn yaz və ya fayl əlavə et."}), 400
    limit = 1024 if file_bytes else 4096
    if len(text) > limit:
        return jsonify({"ok": False, "error": f"Mətn {limit} simvoldan uzun ola bilməz"
                                              + (" (fayl altındakı yazı)." if file_bytes else ".")}), 400
    if file_bytes and len(file_bytes) > TELEGRAM_UPLOAD_LIMIT:
        return jsonify({"ok": False, "error": TELEGRAM_TOO_LARGE}), 413
    button_text = (request.form.get("button_text") or "").strip()
    button_url = (request.form.get("button_url") or "").strip()
    if bool(button_text) != bool(button_url):
        return jsonify({"ok": False, "error": "Düymə üçün həm yazı, həm link lazımdır."}), 400
    if button_url and not re.match(r"^(https?://|tg://)\S+$", button_url):
        return jsonify({"ok": False, "error": "Düymənin linki https:// ilə başlamalıdır."}), 400
    recipients = bc.audience(bots, days, dedupe)["recipients"]
    if not recipients:
        return jsonify({"ok": False, "error": "Seçilmiş botlarda göndəriləcək istifadəçi yoxdur."}), 400
    job_id = bc.create(bots, days, dedupe, text, html, upload.filename if upload else None,
                       button_text or None, button_url or None, len(recipients))
    bc.start(job_id, recipients, {b: bot_token(b) for b in bots}, {
        "text": text, "html": html, "button_text": button_text, "button_url": button_url,
        "file": file_bytes, "file_name": upload.filename if upload else None,
        "mime": (upload.mimetype if upload else None),
    })
    return jsonify({"ok": True, "id": job_id, "total": len(recipients)})


@app.route("/api/broadcasts")
@login_required
def api_broadcasts():
    return jsonify({"ok": True, "items": _bc().history(20)})


@app.route("/api/broadcasts/<int:job_id>/cancel", methods=["POST"])
@login_required
def api_broadcast_cancel(job_id):
    job = _bc().get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Göndəriş tapılmadı."}), 404
    if job["status"] == "running":
        _bc().cancel(job_id)
    return jsonify({"ok": True})


def main() -> None:
    if "--reset-password" in sys.argv:
        set_config(PASSWORD_KEY, "")
        print("✅ Panel şifrəsi silindi. Növbəti açılışda yeni şifrə təyin edə bilərsən.")
        return
    print(f"📊 Web panel: http://localhost:{PORT}")
    from shared import ytdlp
    ytdlp.start_cookie_keepalive()
    started = autostart_bots()
    if started:
        print("🤖 Əvvəl işləyən botlar başladıldı: " + ", ".join(started))
    if needs_setup():
        print("🔐 İlk açılış: brauzerdə paneli aç və giriş şifrəsini təyin et.")
    app.run(host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
