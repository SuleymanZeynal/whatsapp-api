"""
🎵 YouTube → MP3 Yükləyici Bot
------------------------------
• Tək video/mahnı linki  -> mp3 göndərir
• Pleylist linki         -> pleylistdəki mahnıları BİR-BİR yükləyib göndərir

Qeyd: mp3-ə çevirmək üçün sistemdə FFmpeg quraşdırılmalıdır.
    Ubuntu/Debian:  sudo apt install ffmpeg
    Mac (brew):     brew install ffmpeg

İşə salmaq:
    export MUSIC_BOT_TOKEN="BotFather-dan alınan token"
    python -m music_bot.bot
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

from shared.db import get_config, make_logger
from shared.utils import MAX_FILE_SIZE, extract_url, human_size, run_blocking

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("music_bot")

def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return os.environ.get("MUSIC_BOT_TOKEN") or get_config("music_bot_token")


# Pleylistdən maksimum neçə mahnı yüklənsin (sui-istifadənin qarşısını alır)
MAX_PLAYLIST_ITEMS = int(os.environ.get("MAX_PLAYLIST_ITEMS", "30"))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🎵 Salam! Mən YouTube → MP3 yükləyici botam.\n\n"
        "• Bir mahnı/video linki göndər → mp3 alacaqsan\n"
        "• Pleylist linki göndər → bütün mahnıları bir-bir göndərəcəyəm\n\n"
        f"(Pleylistdən maksimum {MAX_PLAYLIST_ITEMS} mahnı.)"
    )


def list_playlist_entries(url: str):
    """
    Linki yoxlayır. Pleylistdirsə mahnıların siyahısını,
    tək videodursa tək elementli siyahı qaytarır.
    Hər element: (video_url, başlıq)
    """
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    entries = info.get("entries")
    if entries:  # pleylist
        result = []
        for e in entries:
            if not e:
                continue
            vid = e.get("id")
            link = e.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else None)
            if link:
                result.append((link, e.get("title") or "Audio"))
        return result[:MAX_PLAYLIST_ITEMS]

    # tək video
    return [(url, info.get("title") or "Audio")]


def download_mp3(video_url: str, out_dir: str):
    """Videonu mp3-ə çevirib yükləyir. -> (fayl_yolu, başlıq, ifaçı)"""
    out_tmpl = os.path.join(out_dir, f"{uuid.uuid4().hex}.%(ext)s")
    opts = {
        "format": "bestaudio/best",
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(video_url, download=True)
        base = os.path.splitext(ydl.prepare_filename(info))[0]
        mp3_path = base + ".mp3"
        title = info.get("title") or "Audio"
        performer = info.get("uploader") or info.get("channel") or ""
        return mp3_path, title, performer


async def _send_one(update, context, video_url: str, idx: int, total: int) -> bool:
    """Bir mahnını yükləyib göndərir. Uğurlu olduqda True qaytarır."""
    prefix = f"[{idx}/{total}] " if total > 1 else ""
    status = await update.message.reply_text(f"{prefix}⏳ Yüklənir...")
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VOICE
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            mp3_path, title, performer = await run_blocking(download_mp3, video_url, tmp_dir)

            if not os.path.exists(mp3_path):
                await status.edit_text(f"{prefix}❌ Mahnı yüklənə bilmədi.")
                return False

            size = os.path.getsize(mp3_path)
            if size > MAX_FILE_SIZE:
                await status.edit_text(
                    f"{prefix}⚠️ Fayl çox böyükdür ({human_size(size)}), 50 MB limitini aşır."
                )
                return False

            with open(mp3_path, "rb") as audio_file:
                await update.message.reply_audio(
                    audio=audio_file,
                    title=title,
                    performer=performer,
                    caption=f"🎵 {title}",
                )
            await status.delete()
            return True
        except Exception as exc:  # noqa: BLE001
            logger.exception("MP3 xətası")
            await status.edit_text(f"{prefix}❌ Xəta: {str(exc)[:150]}")
            return False


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    url = extract_url(update.message.text)
    if not url:
        await update.message.reply_text("🤔 Bu link kimi görünmür. YouTube linki göndər.")
        return

    try:
        entries = await run_blocking(list_playlist_entries, url)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Pleylist oxuma xətası")
        await update.message.reply_text(f"❌ Linki oxuya bilmədim: {str(exc)[:150]}")
        return

    if not entries:
        await update.message.reply_text("❌ Heç bir mahnı tapılmadı.")
        return

    total = len(entries)
    if total > 1:
        await update.message.reply_text(
            f"📋 Pleylist tapıldı — {total} mahnı. Bir-bir göndərirəm..."
        )

    sent = 0
    for idx, (video_url, _title) in enumerate(entries, start=1):
        ok = await _send_one(update, context, video_url, idx, total)
        sent += 1 if ok else 0

    if total > 1:
        await update.message.reply_text(f"✅ Bitdi! {sent}/{total} mahnı göndərildi.")


def main() -> None:
    token = _token()
    if not token:
        raise RuntimeError(
            "Music bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export MUSIC_BOT_TOKEN=\"...\""
        )

    app = Application.builder().token(token).build()
    app.add_handler(MessageHandler(filters.ALL, make_logger("music_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))
    logger.info("🎵 Music bot işə düşdü.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
