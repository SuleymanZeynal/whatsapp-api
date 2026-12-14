"""
TikTok və Instagram profil şəkillərini HD formatda tapan funksiyalar.
Instagram hissəsi (Full HD şəkil, story) shared/instagram.py-dadır.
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
    platform: "tiktok", "instagram" və ya "instagram_story"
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
            # instagram.com/stories/<ad>/<id> — story linki
            if parts[0] == "stories" and len(parts) > 1:
                return "instagram_story", parts[1]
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
        raise ValueError("TikTok profile not found (the page layout may have changed).")

    data = json.loads(match.group(1))
    try:
        user = data["__DEFAULT_SCOPE__"]["webapp.user-detail"]["userInfo"]["user"]
    except (KeyError, TypeError) as exc:
        raise ValueError("This TikTok user was not found.") from exc

    # avatarLarger = ən böyük (HD) versiya
    avatar = user.get("avatarLarger") or user.get("avatarMedium") or user.get("avatarThumb")
    if not avatar:
        raise ValueError("Profile picture link not found.")
    return avatar


def fetch_image(url: str) -> bytes:
    """Şəkil və ya video linkini yükləyib bayt kimi qaytarır."""
    resp = requests.get(url, headers=_HEADERS, timeout=60)
    resp.raise_for_status()
    return resp.content
