"""
🎬 Video Yükləyici Bot
----------------------
YouTube, TikTok (logosuz), Instagram, Twitter/X və 1000+ saytdan video yükləyir.

İşə salmaq:
    export VIDEO_BOT_TOKEN="BotFather-dan alınan token"
    python -m video_bot.bot
"""

import logging
import os
import tempfile
import uuid

import yt_dlp
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from shared.db import (
    get_config,
    log_error,
    make_error_handler,
    make_logger,
    report_error,
    run_bot,
)
from shared.ffmpeg import ffmpeg_location
from shared.utils import (
    MAX_FILE_SIZE,
    detect_platform,
    extract_url,
    human_size,
    run_blocking,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("video_bot")

COOKIES_FILE = os.environ.get("COOKIES_FILE")


def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return (
        os.environ.get("VIDEO_BOT_TOKEN")
        or os.environ.get("BOT_TOKEN")
        or get_config("video_bot_token")
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🎬 Salam! Mən video yükləyici botam.\n\n"
        "Mənə bir video linki göndər:\n"
        "• YouTube\n"
        "• TikTok (logosuz ✨)\n"
        "• Instagram\n"
        "• Twitter / X və 1000+ sayt\n\n"
        "Videonu yükləyib sənə göndərəcəyəm."
    )


def download_video(url: str, out_dir: str) -> str:
    """Linkdən videonu yükləyir, fayl yolunu qaytarır. (sinxron)"""
    out_tmpl = os.path.join(out_dir, f"{uuid.uuid4().hex}.%(ext)s")
    platform = detect_platform(url)

    ydl_opts = {
        "format": "best[filesize<50M]/best[ext=mp4]/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "merge_output_format": "mp4",
    }
    ffmpeg = ffmpeg_location()
    if ffmpeg:
        ydl_opts["ffmpeg_location"] = ffmpeg

    if platform == "tiktok":
        # Logosuz (watermark-siz) format seçimi
        ydl_opts["format"] = (
            "best[format_note!*=watermark][ext=mp4]/"
            "best[format_note!*=watermark]/"
            "best[ext=mp4]/best"
        )
    elif platform == "instagram":
        ydl_opts["format"] = "best[ext=mp4]/best"

    if COOKIES_FILE and os.path.exists(COOKIES_FILE):
        ydl_opts["cookiefile"] = COOKIES_FILE

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        if not os.path.exists(filename):
            base = os.path.splitext(filename)[0]
            for ext in (".mp4", ".mkv", ".webm"):
                if os.path.exists(base + ext):
                    filename = base + ext
                    break
        return filename


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    url = extract_url(update.message.text)
    if not url:
        await update.message.reply_text("🤔 Bu link kimi görünmür. Düzgün video linki göndər.")
        return

    status = await update.message.reply_text("⏳ Yüklənir...")
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VIDEO
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            file_path = await run_blocking(download_video, url, tmp_dir)

            if not file_path or not os.path.exists(file_path):
                await status.edit_text("❌ Video tapılmadı və ya yüklənə bilmədi.")
                return

            size = os.path.getsize(file_path)
            if size > MAX_FILE_SIZE:
                await status.edit_text(
                    f"⚠️ Video çox böyükdür ({human_size(size)}), 50 MB limitini aşır."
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
            message = report_error("video_bot", update, "Video yüklənir", exc)
            await status.edit_text(f"❌ Xəta: {message[:200]}")


def main() -> None:
    token = _token()
    if not token:
        log_error("video_bot", "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Video bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export VIDEO_BOT_TOKEN=\"...\""
        )

    app = Application.builder().token(token).build()
    # Web panel üçün bütün mesajları qeyd et (əsas məntiqdən əvvəl işləyir)
    app.add_handler(MessageHandler(filters.ALL, make_logger("video_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))
    app.add_error_handler(make_error_handler("video_bot"))
    logger.info("🎬 Video bot işə düşdü.")
    run_bot(app, "video_bot")


if __name__ == "__main__":
    main()
