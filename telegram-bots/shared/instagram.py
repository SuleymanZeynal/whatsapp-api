"""
Instagram sessiyası — Full HD profil şəkli və story üçün lazımdır.

Instagram HD (1080×1080) profil şəklini və story-ləri yalnız daxil olmuş hesaba göstərir.
Ona görə bot bir Instagram hesabının `sessionid` cookie-si ilə işləyir (şifrə lazım deyil).
Sessiya web paneldə (Tənzimləmələr → Instagram) və ya INSTA_SESSIONID env ilə verilir.
"""

import os
import secrets
import threading
from urllib.parse import quote, unquote

import instaloader

from shared.db import get_config

_lock = threading.RLock()
_cache = {"key": None, "loader": None}


def session_id():
    """Panelə yazılmış və ya env ilə verilmiş sessionid (yoxdursa None)."""
    return (os.environ.get("INSTA_SESSIONID") or get_config("instagram_sessionid") or "").strip() or None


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


def check_session(sessionid: str):
    """sessionid-ni yoxlayır: etibarlıdırsa Instagram istifadəçi adını, deyilsə None qaytarır."""
    with _lock:
        return _login_with_sessionid(_new_loader(), sessionid)


def get_loader() -> instaloader.Instaloader:
    """
    Daxil olmuş (mümkünsə) Instaloader qaytarır. Sessiya dəyişməyibsə əvvəlkini
    yenidən istifadə edir ki, Instagram-a hər dəfə yenidən daxil olunmasın.
    """
    sid = session_id()
    env_user = os.environ.get("INSTA_USER")
    env_file = os.environ.get("INSTA_SESSIONFILE")
    key = sid or (f"file:{env_user}:{env_file}" if env_user and env_file else None)

    with _lock:
        if _cache["loader"] is not None and _cache["key"] == key:
            return _cache["loader"]

        loader = _new_loader()
        if sid:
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


class LoginRequired(Exception):
    """Bu əməliyyat üçün Instagram sessiyası lazımdır."""

    def __str__(self):
        return (
            "Instagram login required: web paneldə Tənzimləmələr → Instagram "
            "bölməsinə sessionid əlavə et."
        )


class LoginExpired(LoginRequired):
    """Sessiya etibarsızdır və ya vaxtı bitib."""

    def __str__(self):
        return (
            "Instagram sessiyası etibarsızdır və ya vaxtı bitib (login required). "
            "Tənzimləmələrdə yeni sessionid əlavə et."
        )


def _profile(loader, username: str) -> instaloader.Profile:
    try:
        return instaloader.Profile.from_username(loader.context, username.lstrip("@"))
    except instaloader.ProfileNotExistsException as exc:
        raise ValueError(f"@{username} adlı Instagram hesabı tapılmadı.") from exc
    except instaloader.LoginRequiredException as exc:
        forget_session()
        raise LoginExpired() from exc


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
        return {"url": profile.profile_pic_url, "width": None, "height": None,
                "hd": False, "expired": expired}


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
