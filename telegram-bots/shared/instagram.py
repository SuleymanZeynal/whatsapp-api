"""
Instagram sessiyası — Full HD profil şəkli və story üçün lazımdır.

Instagram HD (1080×1080) profil şəklini və story-ləri yalnız daxil olmuş hesaba göstərir.
Hesab web paneldə qoşulur (Tənzimləmələr → Instagram hesabı):
    • istifadəçi adı + şifrə ilə (lazım olsa 2 addımlı təsdiq kodu) — şifrə saxlanmır,
      yalnız giriş sessiyası (cookie-lər) bazada saxlanılır;
    • və ya brauzerdən kopyalanan `sessionid` ilə.
INSTA_SESSIONID env ilə də vermək olar.
"""

import json
import os
import secrets
import threading
import time
from urllib.parse import quote, unquote

import instaloader

from shared.db import get_config, set_config
from shared.utils import clean_error

_lock = threading.RLock()
_cache = {"key": None, "loader": None}

# 2 addımlı təsdiq gözləyən girişlər: token -> (loader, yaradılma vaxtı)
_pending: dict = {}
_PENDING_TTL = 300


def session_id():
    """Panelə yazılmış və ya env ilə verilmiş sessionid (yoxdursa None)."""
    return (os.environ.get("INSTA_SESSIONID") or get_config("instagram_sessionid") or "").strip() or None


def saved_session():
    """Şifrə ilə girişdən sonra saxlanılmış cookie-lər (yoxdursa None)."""
    raw = get_config("instagram_session")
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("sessionid") else None


def _new_loader() -> instaloader.Instaloader:
    return instaloader.Instaloader(
        quiet=True,
        download_pictures=False,
        download_videos=False,
        save_metadata=False,
        compress_json=False,
    )


def _login_with_sessionid(loader: instaloader.Instaloader, sessionid: str):
    """sessionid cookie-si ilə daxil olur. Uğurlu olsa Instagram istifadəçi adını qaytarır."""
    raw = unquote(sessionid.strip().strip('"'))
    user_id = raw.split(":", 1)[0]
    loader.load_session("", {
        "sessionid": quote(raw, safe=""),
        "ds_user_id": user_id if user_id.isdigit() else "",
        # CSRF token-i Instagram yalnız cookie ilə başlığın eyni olmasını yoxlayır
        "csrftoken": secrets.token_hex(16),
    })
    if user_id.isdigit():
        loader.context.user_id = int(user_id)
    username = loader.test_login()
    if username:
        loader.context.username = username
    return username


def _login_with_saved(loader: instaloader.Instaloader, data: dict):
    """Saxlanılmış cookie-lərlə daxil olur. Uğurlu olsa istifadəçi adını qaytarır."""
    data = dict(data)
    data.setdefault("csrftoken", secrets.token_hex(16))
    loader.load_session(get_config("instagram_username") or "", data)
    if str(data.get("ds_user_id", "")).isdigit():
        loader.context.user_id = int(data["ds_user_id"])
    username = loader.test_login()
    if username:
        loader.context.username = username
    return username


def check_session(sessionid: str):
    """sessionid-ni yoxlayır: etibarlıdırsa Instagram istifadəçi adını, deyilsə None qaytarır."""
    with _lock:
        return _login_with_sessionid(_new_loader(), sessionid)


def get_loader() -> instaloader.Instaloader:
    """
    Daxil olmuş (mümkünsə) Instaloader qaytarır. Sessiya dəyişməyibsə əvvəlkini
    yenidən istifadə edir ki, Instagram-a hər dəfə yenidən daxil olunmasın.
    """
    env_sid = (os.environ.get("INSTA_SESSIONID") or "").strip() or None
    saved = None if env_sid else saved_session()
    sid = env_sid or (None if saved else session_id())
    env_user = os.environ.get("INSTA_USER")
    env_file = os.environ.get("INSTA_SESSIONFILE")
    if saved:
        key = "saved:" + saved["sessionid"]
    elif sid:
        key = "sid:" + sid
    else:
        key = f"file:{env_user}:{env_file}" if env_user and env_file else None

    with _lock:
        if _cache["loader"] is not None and _cache["key"] == key:
            return _cache["loader"]

        loader = _new_loader()
        if saved:
            if not _login_with_saved(loader, saved):
                raise LoginExpired()
        elif sid:
            if not _login_with_sessionid(loader, sid):
                raise LoginExpired()
        elif env_user and env_file and os.path.exists(env_file):
            loader.load_session_from_file(env_user, env_file)

        _cache.update(key=key, loader=loader)
        return loader


def forget_session() -> None:
    """Keşi sıfırlayır (məs: sessiya vaxtı bitəndə və ya dəyişəndə)."""
    with _lock:
        _cache.update(key=None, loader=None)


# ---------------------------------------------------------------------------
# Şifrə ilə giriş (web paneldən)
# ---------------------------------------------------------------------------
def _store(loader: instaloader.Instaloader) -> str:
    """Uğurlu girişdən sonra sessiyanı (şifrəni yox!) bazaya yazır."""
    set_config("instagram_session", json.dumps(loader.save_session()))
    set_config("instagram_username", loader.context.username or "")
    set_config("instagram_sessionid", "")  # köhnə üsulu əvəz edir
    forget_session()
    return loader.context.username


def _cleanup_pending() -> None:
    now = time.time()
    for token, (_loader, created) in list(_pending.items()):
        if now - created > _PENDING_TTL:
            _pending.pop(token, None)


def login_with_password(username: str, password: str):
    """
    İstifadəçi adı və şifrə ilə daxil olur.
    -> ("ok", instagram_adı)  və ya  ("2fa", token) — təsdiq kodu lazımdır.
    """
    loader = _new_loader()
    try:
        loader.login(username.strip().lstrip("@"), password)
    except instaloader.TwoFactorAuthRequiredException:
        with _lock:
            _cleanup_pending()
            token = secrets.token_urlsafe(16)
            _pending[token] = (loader, time.time())
        return "2fa", token
    return "ok", _store(loader)


def finish_two_factor(token: str, code: str) -> str:
    """2 addımlı təsdiqi kodla tamamlayır. -> instagram_adı"""
    with _lock:
        _cleanup_pending()
        item = _pending.pop(token, None)
    if not item:
        raise ValueError("Təsdiq vaxtı bitib — yenidən daxil ol.")
    loader = item[0]
    try:
        loader.two_factor_login(code.strip().replace(" ", ""))
    except instaloader.BadCredentialsException:
        with _lock:
            _pending[token] = item  # kodu yenidən yazmağa imkan ver
        raise
    return _store(loader)


def login_error_message(exc: Exception) -> str:
    """Instagram giriş xətalarını başa düşülən mətnə çevirir."""
    text = clean_error(exc)
    low = text.lower()
    if "checkpoint" in low or "challenge" in low:
        return ("Instagram təhlükəsizlik yoxlaması istədi. Telefonda Instagram tətbiqini aç, "
                "\"Bu mən idim\" təsdiqlə, sonra yenidən cəhd et.")
    if "2fa" in low:
        return "Təsdiq kodu yanlışdır və ya vaxtı keçib."
    if "does not exist" in low:
        return "Bu Instagram istifadəçi adı tapılmadı."
    if isinstance(exc, instaloader.BadCredentialsException) or "password" in low:
        return "İstifadəçi adı və ya şifrə yanlışdır."
    if "wait" in low or "too many" in low or "429" in low:
        return "Instagram çox cəhd olduğu üçün müvəqqəti blokladı. Bir neçə dəqiqə gözlə."
    if isinstance(exc, (instaloader.ConnectionException, OSError)):
        return "Instagram-a qoşulmaq alınmadı. İnternet bağlantısını yoxla."
    return text


class LoginRequired(Exception):
    """Bu əməliyyat üçün Instagram sessiyası lazımdır."""

    def __str__(self):
        return (
            "Instagram login required: web paneldə Tənzimləmələr → Instagram hesabı "
            "bölməsində hesabı qoş."
        )


class LoginExpired(LoginRequired):
    """Sessiya etibarsızdır və ya vaxtı bitib."""

    def __str__(self):
        return (
            "Instagram sessiyası etibarsızdır və ya vaxtı bitib (login required). "
            "Tənzimləmələr → Instagram hesabı bölməsində yenidən daxil ol."
        )


class InstagramBlocked(Exception):
    """Instagram sorğunu giriş səhifəsinə yönləndirdi (302) və ya müvəqqəti blokladı."""

    def __init__(self, logged_in: bool):
        super().__init__()
        self.logged_in = logged_in

    def __str__(self):
        if self.logged_in:
            return ("Instagram sorğunu məhdudlaşdırdı (302 / rate limit). Bir neçə dəqiqə gözlə; "
                    "təkrarlanırsa Tənzimləmələr → Instagram hesabı bölməsində yenidən daxil ol.")
        return ("Instagram anonim sorğunu giriş səhifəsinə yönləndirdi (302 / login required). "
                "Tənzimləmələr → Instagram hesabı bölməsində hesabı qoş.")


def _is_redirect_or_limit(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(w in text for w in ("302", "redirect", "login", "401", "429", "please wait", "too many"))


def _profile_from_api(loader, username: str) -> instaloader.Profile:
    """
    Profili Instagram-ın JSON API-si ilə tapır (web_profile_info).
    Hesab qoşulubsa həmin sessiya ilə gedir — instaloader-in from_username-i isə profil
    səhifəsini həmişə anonim açır və Instagram onu tez-tez login-ə yönləndirir (302).
    """
    try:
        data = loader.context.get_json("api/v1/users/web_profile_info/", params={"username": username})
    except instaloader.QueryReturnedNotFoundException as exc:
        raise ValueError(f"@{username} adlı Instagram hesabı tapılmadı.") from exc
    user = (data.get("data") or {}).get("user")
    if not user:
        raise ValueError(f"@{username} adlı Instagram hesabı tapılmadı.")
    return instaloader.Profile(loader.context, user)


def _profile(loader, username: str) -> instaloader.Profile:
    username = username.strip().lstrip("@").lower()
    errors = []
    for lookup in (_profile_from_api, lambda ld, u: instaloader.Profile.from_username(ld.context, u)):
        try:
            return lookup(loader, username)
        except (ValueError, instaloader.ProfileNotExistsException) as exc:
            raise ValueError(f"@{username} adlı Instagram hesabı tapılmadı.") from exc
        except instaloader.LoginRequiredException as exc:
            forget_session()
            raise LoginExpired() from exc
        except Exception as exc:  # noqa: BLE001 — növbəti üsulu yoxla
            errors.append(exc)
    if all(_is_redirect_or_limit(e) for e in errors):
        raise InstagramBlocked(loader.context.is_logged_in) from errors[-1]
    raise errors[-1]


def profile_picture(username: str) -> dict:
    """
    Profil şəklinin ən yüksək keyfiyyətli versiyası.
    -> {"url", "width", "height", "hd": True/False, "expired": True/False}
    Sessiya varsa 1080×1080 (Full HD), yoxdursa Instagram yalnız 320×320 verir.
    Sessiyanın vaxtı bitibsə, şəkil yenə də adi keyfiyyətdə qaytarılır ("expired": True).
    """
    with _lock:
        expired = False
        try:
            loader = get_loader()
        except LoginExpired:
            loader, expired = _new_loader(), True
        profile = _profile(loader, username)
        if loader.context.is_logged_in:
            # Instagram 2026-cı ilin mayında HD sahəsinin yerini dəyişdi: əvvəlcə GraphQL
            # profil cavabına, sonra köhnə i.instagram.com API-yə baxırıq
            # (instaloader issue #2697, PR #2776).
            for source in (
                lambda: profile._metadata("hd_profile_pic_url_info"),  # noqa: SLF001
                lambda: profile._iphone_struct["hd_profile_pic_url_info"],  # noqa: SLF001
            ):
                try:
                    info = source()
                except Exception:  # noqa: BLE001 — növbəti mənbəni yoxla
                    continue
                if info and info.get("url"):
                    return {"url": info["url"], "width": info.get("width"),
                            "height": info.get("height"), "hd": True, "expired": False}
        # Adi versiya: JSON cavabında artıq var, əlavə sorğu lazım deyil
        node = getattr(profile, "_node", None) or {}
        url = node.get("profile_pic_url_hd") or profile.profile_pic_url
        return {"url": url, "width": None, "height": None, "hd": False, "expired": expired}


def stories(username: str):
    """
    Hesabın hazırkı (24 saatlıq) story-ləri, köhnədən yeniyə.
    -> (profile, [{"url", "is_video", "date"}])
    Story-lər "baxıldı" kimi işarələnmir — hesab sahibi baxanı görmür.
    """
    with _lock:
        loader = get_loader()
        if not loader.context.is_logged_in:
            raise LoginRequired()
        profile = _profile(loader, username)
        if profile.is_private and not profile.followed_by_viewer:
            raise ValueError(f"@{profile.username} gizli hesabdır — story-lərinə baxmaq olmur.")
        items = []
        try:
            for story in loader.get_stories(userids=[profile.userid]):
                for item in story.get_items():
                    items.append({
                        "url": item.video_url if item.is_video else item.url,
                        "is_video": item.is_video,
                        "date": item.date_utc,
                    })
        except instaloader.LoginRequiredException as exc:
            forget_session()
            raise LoginExpired() from exc
        items.sort(key=lambda i: i["date"])
        return profile, items
