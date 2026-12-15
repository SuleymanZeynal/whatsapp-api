"""
yt-dlp üçün ortaq tənzimləmələr.

YouTube videolarını qorumaq üçün JavaScript "tapmacası" istifadə edir. yt-dlp bunu yalnız
JavaScript mühiti (Deno, Node.js, Bun və ya QuickJS) olanda həll edə bilir — yoxdursa bəzi
formatlar görünmür və "Requested format is not available" xətası çıxır.
yt-dlp özü yalnız Deno-nu axtarır; biz quraşdırılmış istənilən mühiti ona veririk.
"""

import os
import shutil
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
            "updated": os.path.getmtime(path)}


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
