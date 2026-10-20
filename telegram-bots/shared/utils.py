"""
Ortaq köməkçi funksiyalar — hər 3 bot bunları istifadə edir.
"""

import asyncio
import re
from urllib.parse import urlparse

# Telegram botları 50 MB-dan böyük fayl göndərə bilmir.
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# http/https ilə başlayan linki tapmaq üçün
URL_REGEX = re.compile(r"https?://\S+")


def extract_url(text: str):
    """Mətnin içindən ilk linki tapıb qaytarır (tapılmasa None)."""
    if not text:
        return None
    match = URL_REGEX.search(text)
    return match.group(0) if match else None


def detect_platform(url: str) -> str:
    """Linkin hansı platformaya aid olduğunu təyin edir."""
    host = (urlparse(url).netloc or "").lower()
    if "tiktok" in host:
        return "tiktok"
    if "instagram" in host:
        return "instagram"
    if "youtube" in host or "youtu.be" in host:
        return "youtube"
    return "other"


def human_size(num_bytes: int) -> str:
    """Bayt sayını oxunaqlı formata çevirir (MB, KB)."""
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"


async def run_blocking(func, *args):
    """
    Bloklayıcı (sinxron) funksiyanı ayrı thread-də işlədir ki,
    bot digər istifadəçilərə cavab verməyi dayandırmasın.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, func, *args)


# Terminal rəng kodları (məs: "\x1b[0;31m"), Telegram-da "[0;31m" kimi görünür
_ANSI_RE = re.compile(r"\x1b?\[\d+(?:;\d+)*m")


def strip_ansi(text: str) -> str:
    """Terminal rəng kodlarını silir."""
    return _ANSI_RE.sub("", text or "")


def clean_error(exc) -> str:
    """Xəta mətnini rəng kodlarından və "ERROR:" prefiksindən təmizləyir."""
    text = strip_ansi(str(exc)).strip()
    text = re.sub(r"^ERROR:\s*", "", text)
    # yt-dlp-nin "please report this issue on ..." əlavəsi istifadəçiyə lazım deyil
    text = re.sub(r";?\s*please report this issue on .*$", "", text, flags=re.I | re.S).strip()
    return text or exc.__class__.__name__
