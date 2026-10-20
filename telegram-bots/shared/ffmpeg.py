"""
FFmpeg-i tapmaq üçün köməkçi.
Music bot mp3-ə çevirmək üçün, video bot isə bəzi formatları birləşdirmək üçün istifadə edir.
"""

import os
import shutil

from shared.db import get_config

_NAMES = ("ffmpeg.exe", "ffmpeg")


def resolve(path: str):
    """Verilmiş yolda ffmpeg varsa yt-dlp üçün yararlı yolu qaytarır, yoxdursa None."""
    path = (path or "").strip().strip('"')
    if not path:
        return None
    if os.path.isfile(path):
        return path
    for folder in (path, os.path.join(path, "bin")):
        if any(os.path.isfile(os.path.join(folder, name)) for name in _NAMES):
            return folder
    return None


def ffmpeg_location():
    """
    FFmpeg-in yolunu qaytarır, tapılmasa None.
    Əvvəlcə FFMPEG_LOCATION env, sonra paneldə yazılan yol, sonra sistem PATH yoxlanılır.
    """
    custom = os.environ.get("FFMPEG_LOCATION") or get_config("ffmpeg_location")
    return resolve(custom) or shutil.which("ffmpeg")
