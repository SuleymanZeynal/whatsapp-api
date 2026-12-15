"""
📱 İstifadəçi tətbiqi (/app) — botların istifadəçi tərəfi, tətbiq kimi (Android APK bunu açır).

• 🎬 Video — YouTube, TikTok (logosuz), Instagram və 1000+ sayt (1080p-yə qədər)
• 🎵 Musiqi — YouTube → MP3, pleylist də olur
• 🖼️ Avatar — TikTok / Instagram profil şəkli (HD), Instagram story-ləri

Yükləmə serverdə gedir (botlarla eyni kod), hazır fayl telefona yüklənir. Fayllar 30 dəqiqə saxlanılır.
Admin girişi lazım deyil; sui-istifadəyə qarşı: eyni anda bir yükləmə, saatda limit, yalnız ictimai linklər.
"""

import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
from urllib.parse import urlparse

from flask import Blueprint, Response, jsonify, make_response, redirect, render_template, request, send_file, url_for

from shared.db import _connect, _now, get_config, log_error
from shared.utils import clean_error, detect_platform, extract_url, human_size

bp = Blueprint("userapp", __name__, url_prefix="/app")

JOB_TTL = 30 * 60                                                   # hazır fayllar nə qədər saxlanılır
MAX_FILE = int(os.environ.get("APP_MAX_FILE_MB", "500")) * 1024 * 1024
MAX_PLAYLIST = int(os.environ.get("APP_MAX_PLAYLIST", "30"))
PER_HOUR = int(os.environ.get("APP_JOBS_PER_HOUR", "40"))          # bir istifadəçi saatda neçə yükləmə
_PARALLEL = threading.BoundedSemaphore(int(os.environ.get("APP_MAX_PARALLEL", "3")))  # serverdə eyni anda
APP_NAME = os.environ.get("APP_NAME", "Yüklə")
APK_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "apk", "Yukle.apk")

_jobs: dict = {}
_lock = threading.Lock()
_history: dict = {}   # müştəri -> son bir saatdakı yükləmələrin vaxtları
_ID = re.compile(r"^[a-f0-9]{24}$")


def enabled() -> bool:
    return get_config("user_app_enabled", "1") != "0"


# ---------------------------------------------------------------------------
# Köməkçilər
# ---------------------------------------------------------------------------
def _client() -> str:
    """Brauzer/telefon üçün daimi anonim ID (kuki), yoxdursa IP."""
    return request.cookies.get("aid") or request.headers.get("X-Forwarded-For", request.remote_addr or "?")


def _with_client_cookie(resp):
    if not _ID.match(request.cookies.get("aid", "")):
        resp.set_cookie("aid", secrets.token_hex(12), max_age=365 * 86400, httponly=True, samesite="Lax")
    return resp


def _log(kind: str, text: str) -> None:
    """Paneldə (İcmal) görünsün: bot sütununda "App"."""
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO events (ts, bot, user_id, username, first_name, chat_id, kind, text, platform) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (_now(), "web_app", None, None, f"App · {kind}", None, "link", text[:500], detect_platform(text)),
            )
    except Exception:  # noqa: BLE001 — qeyd heç vaxt yükləməyə mane olmasın
        pass


def public_url(url: str) -> str:
    """Yalnız ictimai http(s) linkləri — serverin daxili ünvanlarına (localhost, 192.168...) sorğu yoxdur."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Link http:// və ya https:// ilə başlamalıdır.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except socket.gaierror as exc:
        raise ValueError("Bu saytı tapmaq olmadı — linki yoxla.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Bu link qəbul olunmur.")
    return url


def _safe_name(title: str, ext: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "")
    name = re.sub(r"\s+", " ", name).strip()[:80] or "fayl"
    return name + ext


def _cleanup() -> None:
    now = time.time()
    with _lock:
        old = [jid for jid, j in _jobs.items() if now - j["created"] > JOB_TTL and j["state"] != "running"]
        for jid in old:
            shutil.rmtree(_jobs.pop(jid)["dir"], ignore_errors=True)
        for client in list(_history):
            _history[client] = [t for t in _history[client] if now - t < 3600]
            if not _history[client]:
                del _history[client]


# ---------------------------------------------------------------------------
# Yükləmə işləri (fonda)
# ---------------------------------------------------------------------------
def _add_result(job, path, name, kind):
    size = os.path.getsize(path)
    if size > MAX_FILE:
        raise ValueError(f"Fayl çox böyükdür ({human_size(size)}).")
    job["results"].append({"path": path, "name": name, "kind": kind, "size": size})


def _do_video(job, url):
    from video_bot.bot import download_video

    meta = {}
    path = download_video(public_url(url), job["dir"], meta=meta, for_app=True)
    if not path or not os.path.exists(path):
        raise ValueError("Video tapılmadı və ya yüklənə bilmədi.")
    _add_result(job, path, _safe_name(meta.get("title"), os.path.splitext(path)[1] or ".mp4"), "video")


def _do_music(job, url):
    from music_bot.bot import download_audio, list_playlist_entries

    entries = list_playlist_entries(public_url(url))[:MAX_PLAYLIST]
    if not entries:
        raise ValueError("Heç bir mahnı tapılmadı.")
    failed = 0
    for i, (video_url, title) in enumerate(entries, 1):
        name = title or "mahnı"
        job["message"] = f"Yüklənir: {i}/{len(entries)} — {name}" if len(entries) > 1 else f"Yüklənir: {name}"
        try:
            path, title, performer = download_audio(video_url, job["dir"])
            _add_result(job, path, _safe_name(title, os.path.splitext(path)[1]), "audio")
            job["results"][-1]["title"], job["results"][-1]["performer"] = title, performer
        except Exception as exc:  # noqa: BLE001 — pleylistdə biri alınmasa, qalanları davam etsin
            if len(entries) == 1:
                raise
            failed += 1
            log_error("web_app", f"Mahnı yüklənmədi: {clean_error(exc)}", context=f"App · musiqi ({video_url})")
    if failed:
        job["note"] = f"⚠️ {failed} mahnı yüklənmədi."


def _do_avatar(job, platform, username):
    from avatar_bot.bot import _get_avatar

    data, quality, _expired = _get_avatar(platform, username)
    path = os.path.join(job["dir"], f"{username}_{platform}.jpg")
    with open(path, "wb") as fh:
        fh.write(data)
    _add_result(job, path, f"{username}_{platform}_hd.jpg", "image")
    job["note"] = f"✅ @{username} · {quality}"


def _do_story(job, username):
    from avatar_bot.extractors import fetch_image
    from shared import instagram

    profile, items = instagram.stories(username)
    if not items:
        raise ValueError(f"@{profile.username} son 24 saatda story paylaşmayıb.")
    for i, item in enumerate(items, 1):
        job["message"] = f"Story yüklənir: {i}/{len(items)}"
        ext = ".mp4" if item["is_video"] else ".jpg"
        path = os.path.join(job["dir"], f"story_{i}{ext}")
        with open(path, "wb") as fh:
            fh.write(fetch_image(item["url"]))
        _add_result(job, path, f"{profile.username}_story_{i}{ext}", "video" if item["is_video"] else "image")
    job["note"] = f"✅ @{profile.username} · {len(job['results'])} story · 🕶 anonim"


def _run(job, fn, *args):
    job["message"] = "Növbədədir…"
    with _PARALLEL:
        job["message"] = "Yüklənir…"
        try:
            fn(job, *args)
            job["state"] = "done" if job["results"] else "error"
            if not job["results"]:
                job["error"] = job.get("note") or "Heç nə yüklənmədi."
        except Exception as exc:  # noqa: BLE001
            job["state"] = "error"
            job["error"] = _user_error(exc)
            log_error("web_app", clean_error(exc), context=f"App · {job['kind']} ({job['input']})")
        finally:
            job["finished"] = time.time()


def _user_error(exc) -> str:
    from shared import instagram

    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, instagram.InstagramBlocked) and exc.kind == "limit":
        return f"Instagram hazırda çox yüklüdür. Təxminən {exc.minutes} dəqiqə sonra yenidən cəhd et."
    if isinstance(exc, (instagram.InstagramBlocked, instagram.LoginRequired)):
        return "Instagram hazırda bu sorğunu qəbul etmir. Bir az sonra yenidən cəhd et."
    text = clean_error(exc)
    from shared.ytdlp import explain

    nice = explain("web_app", text, lang="az")
    if nice:
        return nice
    low = text.lower()
    if "private" in low or "login" in low:
        return "Bu məzmun gizlidir və ya giriş tələb edir."
    if "unsupported url" in low:
        return "Bu link dəstəklənmir."
    if "not found" in low or "404" in low or "unavailable" in low:
        return "Tapılmadı — link silinib və ya səhvdir."
    return "Yükləmək alınmadı. Linki yoxla və bir az sonra yenidən cəhd et."


def _parse_profile(text: str, platform: str):
    """Avatar üçün: profil linki və ya @ad (platforma seçilib)."""
    from avatar_bot.extractors import parse_username

    text = (text or "").strip()
    if text.startswith("http"):
        found, username = parse_username(text)
        if not found:
            raise ValueError("TikTok və ya Instagram profil linki göndər.")
        return ("instagram" if found == "instagram_story" else found), username, found == "instagram_story"
    username = text.lstrip("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9._]{1,40}", username):
        raise ValueError("İstifadəçi adını düzgün yaz (məs: @ad).")
    if platform not in ("instagram", "tiktok"):
        raise ValueError("Platformanı seç.")
    return platform, username, False


# ---------------------------------------------------------------------------
# Səhifələr
# ---------------------------------------------------------------------------
@bp.route("/")
def home():
    if not enabled():
        return render_template("app_closed.html", app_name=APP_NAME), 503
    return _with_client_cookie(make_response(render_template("app.html", app_name=APP_NAME, ttl=JOB_TTL // 60)))


@bp.route("/share")
def share():
    """Android-da "Paylaş" → tətbiq: link avtomatik açılır."""
    link = extract_url(" ".join(request.args.get(k, "") for k in ("url", "text", "title"))) or ""
    return redirect(url_for("userapp.home", link=link))


@bp.route("/apk")
def apk():
    """Android tətbiqi: telefonda bu ünvanı açıb yükləmək olar."""
    if not os.path.isfile(APK_PATH):
        return jsonify({"ok": False, "error": "APK hələ yığılmayıb."}), 404
    return send_file(APK_PATH, as_attachment=True, download_name=f"{APP_NAME}.apk",
                     mimetype="application/vnd.android.package-archive")


def lan_addresses(port) -> list:
    """Telefonun eyni Wi-Fi-dan qoşulacağı ünvanlar (http://192.168.1.5:8080 kimi)."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # paket getmir — yalnız çıxış interfeysi seçilir
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    ips = [ip for ip in dict.fromkeys(found) if not ip.startswith("127.")]
    return [f"http://{ip}:{port}" for ip in ips]


@bp.route("/manifest.webmanifest")
def manifest():
    data = {
        "name": APP_NAME, "short_name": APP_NAME, "lang": "az",
        "description": "Video, musiqi və profil şəkli yüklə",
        "start_url": "/app/", "scope": "/app/", "display": "standalone",
        "background_color": "#0f1220", "theme_color": "#4f46e5",
        "icons": [{"src": url_for("static", filename=f"app/icon-{n}.png"), "sizes": f"{n}x{n}", "type": "image/png",
                   "purpose": "any maskable"} for n in (192, 512)],
        "share_target": {"action": "/app/share", "method": "GET",
                         "params": {"title": "title", "text": "text", "url": "url"}},
    }
    return Response(json.dumps(data, ensure_ascii=False), mimetype="application/manifest+json")


@bp.route("/sw.js")
def service_worker():
    resp = make_response(render_template("app_sw.js"))
    resp.headers["Content-Type"] = "application/javascript"
    resp.headers["Service-Worker-Allowed"] = "/app/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@bp.route("/api/jobs", methods=["POST"])
def start_job():
    if not enabled():
        return jsonify({"ok": False, "error": "Tətbiq müvəqqəti bağlıdır."}), 503
    _cleanup()
    body = request.get_json(silent=True) or {}
    kind = body.get("kind")
    raw = (body.get("input") or "").strip()[:500]
    client = _client()
    ip = f"ip:{request.remote_addr}"
    with _lock:
        if any(j["client"] == client and j["state"] == "running" for j in _jobs.values()):
            return jsonify({"ok": False, "error": "Əvvəlki yükləmə hələ bitməyib — bir az gözlə."}), 429
        # kuki silinsə də: eyni IP-dən (məs: bir ev Wi-Fi-ı) bir neçə dəfə çox
        if len(_history.get(client, [])) >= PER_HOUR or len(_history.get(ip, [])) >= PER_HOUR * 3:
            return jsonify({"ok": False, "error": "Bir saatda çox yükləmə etdin. Bir az sonra yenidən cəhd et."}), 429
    try:
        if kind in ("video", "music"):
            url = extract_url(raw)
            if not url:
                raise ValueError("Linki yapışdır (məs: https://youtu.be/...).")
            public_url(url)
            args, fn = (url,), (_do_video if kind == "video" else _do_music)
        elif kind == "avatar":
            platform, username, story = _parse_profile(raw, body.get("platform"))
            if body.get("story") or story:
                if platform != "instagram":
                    raise ValueError("Story-lər yalnız Instagram üçündür.")
                kind, args, fn = "story", (username,), _do_story
            else:
                args, fn = (platform, username), _do_avatar
        else:
            raise ValueError("Naməlum əməliyyat.")
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    job_id = secrets.token_hex(12)
    job = {"id": job_id, "kind": kind, "input": raw, "client": client, "state": "running", "message": "",
           "results": [], "error": None, "note": None, "created": time.time(), "finished": None,
           "dir": tempfile.mkdtemp(prefix="app_")}
    with _lock:
        _jobs[job_id] = job
        _history.setdefault(client, []).append(time.time())
        _history.setdefault(ip, []).append(time.time())
    _log({"video": "video", "music": "musiqi", "avatar": "avatar", "story": "story"}[kind], raw)
    threading.Thread(target=_run, args=(job, fn, *args), daemon=True).start()
    return jsonify({"ok": True, "job": job_id})


@bp.route("/api/jobs/<job_id>")
def job_status(job_id):
    job = _jobs.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Bu yükləmənin vaxtı bitib — yenidən yüklə."}), 404
    return jsonify({
        "ok": True, "state": job["state"], "kind": job["kind"], "message": job["message"], "error": job["error"],
        "note": job["note"], "expires_in": max(0, int(JOB_TTL - (time.time() - job["created"]))),
        "results": [{"name": r["name"], "kind": r["kind"], "size": r["size"], "size_text": human_size(r["size"]),
                     "title": r.get("title"), "performer": r.get("performer"),
                     "url": url_for("userapp.file", job_id=job_id, index=i)} for i, r in enumerate(job["results"])],
    })


@bp.route("/files/<job_id>/<int:index>")
def file(job_id, index):
    job = _jobs.get(job_id)
    if not job or not 0 <= index < len(job["results"]):
        return jsonify({"ok": False, "error": "Faylın vaxtı bitib — yenidən yüklə."}), 404
    r = job["results"][index]
    return send_file(r["path"], as_attachment=request.args.get("dl") == "1", download_name=r["name"],
                     conditional=True, max_age=0)
