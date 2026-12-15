"""
yt-dlp üçün ortaq tənzimləmələr.

YouTube videolarını qorumaq üçün JavaScript "tapmacası" istifadə edir. yt-dlp bunu yalnız
JavaScript mühiti (Deno, Node.js, Bun və ya QuickJS) olanda həll edə bilir — yoxdursa bəzi
formatlar görünmür və "Requested format is not available" xətası çıxır.
yt-dlp özü yalnız Deno-nu axtarır; biz quraşdırılmış istənilən mühiti ona veririk.
"""

import json
import logging
import os
import shutil
import threading
import time

# yt-dlp-dəki ad -> icra faylının adı
_RUNTIMES = (("deno", "deno"), ("node", "node"), ("bun", "bun"), ("quickjs", "qjs"))

DENO_INSTALL_HINT = "Windows: winget install DenoLand.Deno (sonra terminalı bağlayıb aç)"


def js_runtimes() -> dict:
    """Kompüterdə tapılan JavaScript mühitləri, yt-dlp-nin `js_runtimes` formatında."""
    found = {}
    for name, executable in _RUNTIMES:
        path = shutil.which(executable)
        if path:
            found[name] = {"path": path}
    return found


class _YtLogger:
    """yt-dlp xəbərdarlıqlarını (məs: JS tapmacası həll olunmadı) server loquna yazır."""
    _log = logging.getLogger("yt-dlp")

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        self._log.warning(msg)

    def error(self, msg):
        self._log.error(msg)


def timing_hooks(stats: dict) -> dict:
    """
    yt-dlp parametrləri: yükləmənin mərhələlərini ölçür (stats-a yazılır).
    stats: start, dl_start, dl_end, bytes, pp_start, pp_end — time.monotonic() ilə.
    """
    stats.setdefault("start", time.monotonic())

    def progress(d):
        now = time.monotonic()
        stats.setdefault("dl_start", now)
        if d.get("status") == "finished":
            stats["dl_end"] = now
            stats["bytes"] = stats.get("bytes", 0) + (d.get("total_bytes") or d.get("downloaded_bytes") or 0)

    def postprocess(d):
        if d.get("status") == "started":
            stats.setdefault("pp_start", time.monotonic())
        elif d.get("status") == "finished":
            stats["pp_end"] = time.monotonic()

    return {"progress_hooks": [progress], "postprocessor_hooks": [postprocess]}


def timing_text(stats: dict) -> str:
    """'hazırlıq 3.1 san · yükləmə 30.2 san (4.1 MB, 139 KB/s) · mp3 4.0 san'"""
    parts = []
    start, dl_start, dl_end = stats.get("start"), stats.get("dl_start"), stats.get("dl_end")
    if start and dl_start:
        parts.append(f"hazırlıq (link + YouTube yoxlaması) {dl_start - start:.1f} san")
    if dl_start and dl_end:
        secs = max(dl_end - dl_start, 0.01)
        size = stats.get("bytes", 0)
        parts.append(f"yükləmə {secs:.1f} san ({size / 1048576:.1f} MB, {size / 1024 / secs:.0f} KB/s)")
    if stats.get("pp_start") and stats.get("pp_end"):
        parts.append(f"çevirmə {stats['pp_end'] - stats['pp_start']:.1f} san")
    return " · ".join(parts) or "ölçülmədi"


def apply_js_runtimes(opts: dict) -> dict:
    """
    yt-dlp-nin ortaq parametrləri: tapılan JavaScript mühitləri və (paneldə yüklənibsə) YouTube cookies.
    Bütün yükləyicilər (Video, Music bot, /app) bunu çağırır.
    """
    runtimes = js_runtimes()
    if runtimes:
        opts["js_runtimes"] = runtimes
    # YouTube tez-tez videonu çoxlu kiçik hissə (HLS/DASH) kimi verir — 4 hissəni eyni anda yüklə
    opts.setdefault("concurrent_fragment_downloads", 4)
    # Xəbərdarlıqları gizlətmə — server loquna yaz (yavaşlığın səbəbi çox vaxt orada görünür)
    opts["no_warnings"] = False
    opts.setdefault("logger", _YtLogger())
    cookies = cookies_file()
    if cookies and "cookiefile" not in opts:
        opts["cookiefile"] = cookies
    return opts


# ---------------------------------------------------------------------------
# YouTube cookies — bulud serverlərindən YouTube tez-tez "bot olmadığını təsdiqlə" istəyir.
# Həll (yt-dlp-nin öz tövsiyəsi): YouTube hesabının cookies faylı. Panel → Tənzimləmələr-dən yüklənir.
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COOKIES_PATH = (os.environ.get("YOUTUBE_COOKIES_FILE") or os.environ.get("COOKIES_FILE")
                or os.path.join(_PROJECT_ROOT, "secrets", "youtube_cookies.txt"))
_BOT_CHECK = ("confirm you’re not a bot", "confirm you're not a bot", "sign in to confirm")
_last_hint = {"t": 0.0}


def cookies_file():
    return COOKIES_PATH if os.path.isfile(COOKIES_PATH) else None


def is_bot_check(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in _BOT_CHECK)


def explain(bot_name: str, error_text: str, lang: str = "en"):
    """
    YouTube-un bot yoxlaması — istifadəçiyə aydın mesaj, adminə isə paneldə (Xətalar) həll yolu.
    Başqa xətalar üçün None. lang: "en" — Telegram botları, "az" — istifadəçi tətbiqi (/app).
    """
    if not is_bot_check(error_text):
        return None
    if time.time() - _last_hint["t"] > 3600:  # adminə saatda bir xatırlatma
        _last_hint["t"] = time.time()
        from shared.db import log_error

        log_error(bot_name, "YouTube bu serverdən yükləməni bot yoxlaması ilə dayandırır — "
                  + ("YouTube cookies faylının vaxtı bitib, yenisini yüklə." if cookies_file()
                     else "YouTube hesabının cookies faylını yüklə.")
                  + " Panel → Tənzimləmələr → YouTube cookies.", level="warning", context="YouTube bot yoxlaması")
    if lang == "az":
        return "YouTube hazırda bu serverdən yükləməyə icazə vermir (bot yoxlaması). Bir az sonra yenidən cəhd et."
    return "YouTube is currently not allowing downloads from this server (bot check). Please try again a bit later."


# ---------------------------------------------------------------------------
# Cookies-i təzə saxlamaq: bot boş qalanda da vaxtaşırı YouTube-u cookies ilə açırıq.
# YouTube cavabda yeni cookie-lər göndərir, yt-dlp çıxanda onları fayla yazır (cookiefile).
# Sessiya bağlanıbsa YouTube LOGIN_INFO-nu silir — yt-dlp də elə bunu yoxlayır; adminə xəbər veririk.
# ---------------------------------------------------------------------------
KEEPALIVE_URL = "https://www.youtube.com/"
KEEPALIVE_HOURS = float(os.environ.get("YOUTUBE_COOKIES_REFRESH_HOURS") or 6)
_REFRESH_KEY = "youtube_cookies_refresh"
_refresh_lock = threading.Lock()


def _logged_in(jar) -> bool:
    names = {c.name for c in jar if c.domain.endswith("youtube.com")}
    return "LOGIN_INFO" in names and bool(names & {"SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID"})


def refresh_cookies(url: str = None) -> dict:
    """
    YouTube-u cookies ilə bir dəfə açır, yenilənmiş cookie-ləri fayla yazır.
    -> {"t", "ok", "logged_in", "error"} — həm də panel üçün config-də saxlanılır.
    """
    import yt_dlp
    from yt_dlp.networking import Request
    from shared.db import get_config, log_error, set_config
    from shared.utils import clean_error

    path = cookies_file()
    if not path:
        return {"t": time.time(), "ok": False, "logged_in": None, "error": "Cookies yüklənməyib."}
    with _refresh_lock:
        result = {"t": time.time(), "ok": True, "logged_in": None, "error": None}
        try:
            with yt_dlp.YoutubeDL({"cookiefile": path, "quiet": True, "logger": _YtLogger()}) as ydl:
                with ydl.urlopen(Request(url or KEEPALIVE_URL)) as resp:
                    resp.read(3_000_000)
                result["logged_in"] = _logged_in(ydl.cookiejar)
            # ↑ with-dən çıxanda yt-dlp yeni cookie-ləri fayla yazır
        except Exception as exc:  # noqa: BLE001
            result.update(ok=False, error=clean_error(exc)[:300])
        try:
            before = json.loads(get_config(_REFRESH_KEY) or "{}").get("logged_in")
        except ValueError:
            before = None
        set_config(_REFRESH_KEY, json.dumps(result))
        if result["logged_in"] is False and before is not False:
            log_error("youtube", "YouTube cookies-in sessiyası bağlanıb (hesabdan çıxış edilib və ya Google "
                      "sessiyanı yenilədi). Yeni cookies yüklə: Panel → Tənzimləmələr → YouTube cookies.",
                      level="warning", context="YouTube cookies yoxlaması")
        return result


def refresh_info() -> dict:
    from shared.db import get_config
    try:
        return json.loads(get_config(_REFRESH_KEY) or "{}")
    except ValueError:
        return {}


def start_cookie_keepalive() -> None:
    """Fon axını: hər KEEPALIVE_HOURS saatdan bir cookies-i təzələyir (yalnız fayl varsa)."""
    def loop():
        time.sleep(90)  # panel və botlar açılsın
        while True:
            if cookies_file():
                try:
                    refresh_cookies()
                except Exception:  # noqa: BLE001 — fon axını heç vaxt dayanmasın
                    logging.getLogger("yt-dlp").exception("Cookies təzələnmədi")
            time.sleep(max(KEEPALIVE_HOURS, 0.5) * 3600)

    threading.Thread(target=loop, name="yt-cookies-keepalive", daemon=True).start()


def cookies_status() -> dict:
    """Panel üçün: fayl var? neçə YouTube cookie, giriş cookie-lərinin vaxtı nə vaxt bitir."""
    path = cookies_file()
    if not path:
        return {"present": False}
    youtube, expiry = 0, []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 7 or line.startswith("#") and not line.startswith("#HttpOnly_"):
                continue
            if "youtube.com" in parts[0]:
                youtube += 1
                if parts[5] in ("SID", "__Secure-1PSID", "__Secure-3PSID", "LOGIN_INFO") and parts[4].isdigit():
                    if int(parts[4]) > 0:
                        expiry.append(int(parts[4]))
    return {"present": True, "youtube": youtube, "expires": min(expiry) if expiry else None,
            "updated": os.path.getmtime(path), "refresh": refresh_info(), "refresh_hours": KEEPALIVE_HOURS}


def validate_cookies(text: str):
    """Netscape cookies.txt formatı və içində YouTube giriş cookie-ləri. -> xəta mətni və ya None."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    rows = [ln.split("\t") for ln in lines if not ln.startswith("#") or ln.startswith("#HttpOnly_")]
    rows = [r for r in rows if len(r) == 7]
    if not rows:
        return "Bu cookies.txt faylı deyil (Netscape formatı lazımdır — «Get cookies.txt LOCALLY» ilə ixrac et)."
    names = {r[5] for r in rows if "youtube.com" in r[0]}
    if not names:
        return "Faylda youtube.com cookie-ləri yoxdur — YouTube səhifəsində ixrac et."
    if not names & {"SID", "__Secure-1PSID", "__Secure-3PSID", "LOGIN_INFO"}:
        return "Faylda giriş cookie-ləri yoxdur — əvvəlcə YouTube-a hesabla daxil ol, sonra ixrac et."
    return None


def save_cookies(text: str) -> None:
    folder = os.path.dirname(COOKIES_PATH)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd = os.open(COOKIES_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # yalnız bu istifadəçi oxuyur
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    os.chmod(COOKIES_PATH, 0o600)


def delete_cookies() -> None:
    if os.path.isfile(COOKIES_PATH):
        os.remove(COOKIES_PATH)
