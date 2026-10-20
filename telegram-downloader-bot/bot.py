"""
Telegram Video Yükləyici Bot
----------------------------
YouTube, TikTok, Instagram, Twitter/X və 1000+ saytdan video yükləyir.
yt-dlp kitabxanası istifadə edir.

İşə salmaq üçün:
    1. pip install -r requirements.txt
    2. BOT_TOKEN mühit dəyişənini (environment variable) ver
       (BotFather-dan alınan token)
    3. python bot.py
"""

import logging
import os
import re
import tempfile
import uuid
from urllib.parse import urlparse

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import yt_dlp

# ---------------------------------------------------------------------------
# Loglama (konsolda nə baş verdiyini görmək üçün)
# ---------------------------------------------------------------------------
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# BotFather-dan aldığın token. Təhlükəsizlik üçün kodun içinə yox,
# mühit dəyişəni (environment variable) kimi verilir.
BOT_TOKEN = os.environ.get("BOT_TOKEN")

# Telegram botları 50 MB-dan böyük fayl göndərə bilmir.
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# Linki tanımaq üçün sadə yoxlama (http/https ilə başlayan mətn)
URL_REGEX = re.compile(r"https?://\S+")

# İstəyə bağlı: Instagram-ın şəxsi/qapalı məzmunu üçün cookies faylı.
# Brauzerdən ixrac edilmiş cookies.txt faylının yolunu bu dəyişənə ver.
COOKIES_FILE = os.environ.get("COOKIES_FILE")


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


# ---------------------------------------------------------------------------
# Komandalar
# ---------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/start komandasına cavab."""
    await update.message.reply_text(
        "👋 Salam! Mən video yükləyici botam.\n\n"
        "Sadəcə mənə bir video linki göndər:\n"
        "• YouTube\n"
        "• TikTok (logosuz / watermark-siz ✨)\n"
        "• Instagram (reels, post, video)\n"
        "• Twitter / X\n"
        "• və 1000+ başqa sayt\n\n"
        "Mən videonu yükləyib sənə göndərəcəyəm. 🎬"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/help komandasına cavab."""
    await update.message.reply_text(
        "ℹ️ Necə istifadə edilir:\n\n"
        "1. İstədiyin videonun linkini kopyala\n"
        "2. Linki mənə göndər\n"
        "3. Bir az gözlə — yüklənmiş videonu geri alacaqsan\n\n"
        "⚠️ Qeyd: Telegram limitinə görə video 50 MB-dan kiçik olmalıdır."
    )


# ---------------------------------------------------------------------------
# Video yükləmə məntiqi
# ---------------------------------------------------------------------------
def download_video(url: str, out_dir: str) -> str:
    """
    Verilmiş linkdən videonu yükləyir və fayl yolunu qaytarır.
    yt-dlp ilə işləyir. (Sinxron funksiyadır, ayrı thread-də çağırılır.)
    TikTok-u logosuz (watermark-siz), Instagram-ı isə birbaşa yükləyir.
    """
    # Hər yükləmə üçün unikal fayl adı
    out_tmpl = os.path.join(out_dir, f"{uuid.uuid4().hex}.%(ext)s")
    platform = detect_platform(url)

    ydl_opts = {
        # 50 MB-dan kiçik mp4 seçməyə çalışır
        "format": "best[filesize<50M]/best[ext=mp4]/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,       # pleylist yox, tək video
        "quiet": True,
        "no_warnings": True,
        "merge_output_format": "mp4",
    }

    if platform == "tiktok":
        # TikTok-u LOGOSUZ yüklə: format_note-da "watermark" olan formatları
        # istisna edirik; tapılmasa adi ən yaxşı formata keçir.
        ydl_opts["format"] = (
            "best[format_note!*=watermark][ext=mp4]/"
            "best[format_note!*=watermark]/"
            "best[ext=mp4]/best"
        )
    elif platform == "instagram":
        # Instagram reels/post üçün ən yaxşı mp4
        ydl_opts["format"] = "best[ext=mp4]/best"

    # Instagram-ın şəxsi məzmunu üçün cookies (verilibsə)
    if COOKIES_FILE and os.path.exists(COOKIES_FILE):
        ydl_opts["cookiefile"] = COOKIES_FILE

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        # merge olunubsa uzantı dəyişə bilər -> real faylı tap
        if not os.path.exists(filename):
            base = os.path.splitext(filename)[0]
            for ext in (".mp4", ".mkv", ".webm"):
                if os.path.exists(base + ext):
                    filename = base + ext
                    break
        return filename


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """İstifadəçi link göndərəndə işə düşür."""
    message_text = update.message.text or ""
    match = URL_REGEX.search(message_text)

    if not match:
        await update.message.reply_text(
            "🤔 Bu link kimi görünmür. Zəhmət olmasa düzgün bir video linki göndər."
        )
        return

    url = match.group(0)
    status = await update.message.reply_text("⏳ Yüklənir... bir az gözlə.")

    # "fayl göndərilir" animasiyası
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VIDEO
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            # Yükləmə bloklayıcı əməliyyatdır -> ayrı thread-də çağırırıq
            import asyncio

            loop = asyncio.get_running_loop()
            file_path = await loop.run_in_executor(
                None, download_video, url, tmp_dir
            )

            if not file_path or not os.path.exists(file_path):
                await status.edit_text("❌ Video tapılmadı və ya yüklənə bilmədi.")
                return

            size = os.path.getsize(file_path)
            if size > MAX_FILE_SIZE:
                await status.edit_text(
                    "⚠️ Video çox böyükdür (50 MB-dan çox), Telegram vasitəsilə göndərə bilmirəm."
                )
                return

            await status.edit_text("📤 Göndərilir...")
            with open(file_path, "rb") as video_file:
                await update.message.reply_video(
                    video=video_file,
                    caption="✅ Buyur, videon hazırdır!",
                    supports_streaming=True,
                )
            await status.delete()

        except Exception as exc:  # noqa: BLE001
            logger.exception("Yükləmə xətası")
            await status.edit_text(
                f"❌ Xəta baş verdi:\n{str(exc)[:200]}\n\n"
                "Başqa bir link yoxla və ya sonra təkrar cəhd et."
            )


# ---------------------------------------------------------------------------
# Botu işə sal
# ---------------------------------------------------------------------------
def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN tapılmadı! Əvvəlcə environment variable olaraq ver:\n"
            "  export BOT_TOKEN=\"sənin_tokenin\""
        )

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link)
    )

    logger.info("Bot işə düşdü. Dayandırmaq üçün Ctrl+C bas.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
