"""
TikTok və Instagram profil şəkillərini HD formatda tapan funksiyalar.
"""

import json
import re
from urllib.parse import urlparse

import requests

# Normal brauzer kimi görünmək üçün başlıqlar
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def parse_username(text: str):
    """
    İstifadəçinin göndərdiyi mətndən (link və ya @ad) platforma və
    istifadəçi adını çıxarır. -> (platform, username) və ya (None, None)
    """
    text = text.strip()

    # Tam link verilibsə
    if text.startswith("http"):
        parsed = urlparse(text)
        host = parsed.netloc.lower()
        parts = [p for p in parsed.path.split("/") if p]
        if "tiktok" in host:
            for p in parts:
                if p.startswith("@"):
                    return "tiktok", p[1:]
            if parts:
                return "tiktok", parts[0].lstrip("@")
        if "instagram" in host and parts:
            return "instagram", parts[0]
        return None, None

    # Sadəcə @ad verilibsə — platforma bəlli deyil
    return None, None


def tiktok_avatar(username: str) -> str:
    """TikTok profilinin HD avatar şəklinin linkini qaytarır."""
    username = username.lstrip("@")
    url = f"https://www.tiktok.com/@{username}"
    resp = requests.get(url, headers=_HEADERS, timeout=25)
    resp.raise_for_status()

    match = re.search(
        r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
        resp.text,
        re.S,
    )
    if not match:
        raise ValueError("TikTok profili tapılmadı (səhifə strukturu dəyişmiş ola bilər).")

    data = json.loads(match.group(1))
    try:
        user = data["__DEFAULT_SCOPE__"]["webapp.user-detail"]["userInfo"]["user"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Bu TikTok istifadəçisi tapılmadı.") from exc

    # avatarLarger = ən böyük (HD) versiya
    avatar = user.get("avatarLarger") or user.get("avatarMedium") or user.get("avatarThumb")
    if not avatar:
        raise ValueError("Avatar linki tapılmadı.")
    return avatar


def instagram_avatar(username: str) -> str:
    """Instagram profilinin HD avatar şəklinin linkini qaytarır."""
    import instaloader  # yalnız lazım olanda import et

    username = username.lstrip("@")
    loader = instaloader.Instaloader(quiet=True, download_pictures=False)

    # Şəxsi/giriş tələb edən profillər üçün: INSTA_USER mühit dəyişəni ilə login
    import os

    insta_user = os.environ.get("INSTA_USER")
    insta_session = os.environ.get("INSTA_SESSIONFILE")
    if insta_user and insta_session and os.path.exists(insta_session):
        loader.load_session_from_file(insta_user, insta_session)

    profile = instaloader.Profile.from_username(loader.context, username)
    # profile_pic_url = tam ölçülü (HD) şəkil
    return profile.profile_pic_url


def fetch_image(url: str) -> bytes:
    """Şəkil linkini yükləyib bayt kimi qaytarır."""
    resp = requests.get(url, headers=_HEADERS, timeout=25)
    resp.raise_for_status()
    return resp.content
