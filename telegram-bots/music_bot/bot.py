"""
🎵 YouTube → MP3 Yükləyici Bot
------------------------------
• Tək video/mahnı linki  -> mp3 göndərir
• Pleylist linki         -> pleylistdəki mahnıları BİR-BİR yükləyib göndərir

Qeyd: mp3-ə çevirmək üçün FFmpeg lazımdır. FFmpeg tapılmasa mahnı orijinal
m4a formatında göndərilir (Telegram onu da oxuyur).
    Windows:        winget install Gyan.FFmpeg
    Ubuntu/Debian:  sudo apt install ffmpeg
    Mac (brew):     brew install ffmpeg

İşə salmaq:
    export MUSIC_BOT_TOKEN="BotFather-dan alınan token"
    python -m music_bot.bot
"""

import logging
import os
import re
import tempfile
import time
import uuid
from urllib.parse import parse_qs, urlparse

import yt_dlp
from telegram import BotCommand, Update
from telegram.constants import ChatAction
from telegram.ext import (
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from shared import inline, referral
from shared.outgoing import build_application, is_upload_timeout, report_upload_timeout
from shared.db import (
    get_config,
    log_error,
    make_error_handler,
    make_logger,
    report_error,
    run_bot,
)
from shared.ffmpeg import ffmpeg_location
from shared.ytdlp import DENO_INSTALL_HINT, apply_js_runtimes, explain, js_runtimes, timing_hooks, timing_text
from shared.utils import MAX_FILE_SIZE, extract_url, human_size, run_blocking

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
# httpx hər sorğunun URL-ini yazır, URL-də isə bot token-i var — loga düşməsin
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("music_bot")

def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return os.environ.get("MUSIC_BOT_TOKEN") or get_config("music_bot_token")


# Pleylistdən maksimum neçə mahnı yüklənsin (sui-istifadənin qarşısını alır)
MAX_PLAYLIST_ITEMS = int(os.environ.get("MAX_PLAYLIST_ITEMS", "30"))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🎵 Hi! I'm a YouTube → MP3 downloader bot.\n\n"
        "• Send a song/video link → you'll get an mp3\n"
        "• Send a playlist link → I'll send all the songs one by one\n\n"
        f"(Up to {MAX_PLAYLIST_ITEMS} songs from a playlist.)\n\n"
        f"💡 In any chat: @{context.bot.username} <link> — the mp3 is sent right there."
        + referral.welcome_line("music_bot")
    )


_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}


def _single_youtube_video(url: str) -> bool:
    """Pleylist olmayan tək YouTube videosu? Onda linki əvvəlcədən yoxlamağa ehtiyac yoxdur."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if host not in _YT_HOSTS or "list" in parse_qs(parsed.query):
        return False
    if host == "youtu.be":
        return len(parsed.path.strip("/")) > 0
    return (parsed.path == "/watch" and "v" in parse_qs(parsed.query)) or parsed.path.startswith("/shorts/")


def list_playlist_entries(url: str):
    """
    Linki yoxlayır. Pleylistdirsə mahnıların siyahısını,
    tək videodursa tək elementli siyahı qaytarır.
    Hər element: (video_url, başlıq) — tək YouTube videosunda başlıq None (yükləmədə bilinir).
    """
    if _single_youtube_video(url):
        # Əvvəllər tək video İKİ dəfə açılırdı (yoxlama + yükləmə) — bu, hər mahnıya bir neçə saniyə əlavə edirdi
        return [(url, None)]
    opts = apply_js_runtimes({"quiet": True, "no_warnings": True, "extract_flat": True})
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


def download_audio(video_url: str, out_dir: str, stats: dict = None):
    """
    Səsi yükləyir. FFmpeg varsa mp3-ə çevirir, yoxdursa orijinal m4a faylını saxlayır.
    stats — verilsə, mərhələlərin vaxtı bura yazılır (timing_text ilə oxunur).
    -> (fayl_yolu, başlıq, ifaçı)
    """
    out_tmpl = os.path.join(out_dir, f"{uuid.uuid4().hex}.%(ext)s")
    ffmpeg = ffmpeg_location()
    opts = apply_js_runtimes({
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
    })
    if stats is not None:
        opts.update(timing_hooks(stats))
    if ffmpeg:
        opts["format"] = "bestaudio/best"
        opts["ffmpeg_location"] = ffmpeg
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
        # LAME-in sürətli rejimi: 192 kbps-də fərq eşidilmir, çevirmə ~1.7 dəfə tez (zəif VPS-də hiss olunur)
        opts["postprocessor_args"] = {"extractaudio": ["-compression_level", "7"]}
    else:
        # Çevirmə mümkün deyil — Telegram-ın birbaşa oxuduğu m4a-nı seç
        opts["format"] = "bestaudio[ext=m4a]/bestaudio"

    try:
        return _run_audio(video_url, opts, ffmpeg)
    except yt_dlp.utils.DownloadError as exc:
        if not ffmpeg or "requested format is not available" not in str(exc).lower():
            raise
        # Ayrıca səs formatı tapılmadı — yt-dlp-nin standart seçimini yükləyib səsini çıxarırıq
        logger.warning("Səs formatı tapılmadı, standart seçimlə yenidən: %s", exc)
        return _run_audio(video_url, {k: v for k, v in opts.items() if k != "format"}, ffmpeg)


def _run_audio(video_url: str, opts: dict, ffmpeg):
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(video_url, download=True)
        path = ydl.prepare_filename(info)
        if ffmpeg:
            path = os.path.splitext(path)[0] + ".mp3"
        title = info.get("title") or "Audio"
        performer = info.get("uploader") or info.get("channel") or ""
        return path, title, performer


def _file_name(title: str, path: str) -> str:
    """Telegram-da görünəcək fayl adı: "Mahnının adı.mp3"."""
    safe = re.sub(r'[\\/:*?"<>|]+', " ", title)
    safe = re.sub(r"\s+", " ", safe).strip()[:80] or "audio"
    return safe + os.path.splitext(path)[1]


async def _send_one(update, context, video_url: str, idx: int, total: int) -> bool:
    """Bir mahnını yükləyib göndərir. Uğurlu olduqda True qaytarır."""
    prefix = f"[{idx}/{total}] " if total > 1 else ""
    uid = update.effective_user.id
    cached = inline.cache_get("music_bot", video_url)
    if cached and cached["kind"] == "audio":
        try:
            await update.message.reply_audio(cached["file_id"], caption=f"🎵 {cached['title'] or ''}".strip())
            return True
        except Exception:  # noqa: BLE001 — file_id köhnəlib, yenidən yüklə
            inline.cache_drop("music_bot", video_url)
    status = await update.message.reply_text(f"{prefix}⏳ Downloading...")
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VOICE
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            stats = {}
            path, title, performer = await run_blocking(download_audio, video_url, tmp_dir, stats)
            downloaded = time.monotonic()

            if not os.path.exists(path):
                referral.refund("music_bot", uid)
                await status.edit_text(f"{prefix}❌ The song couldn't be downloaded.")
                return False

            size = os.path.getsize(path)
            if size > MAX_FILE_SIZE:
                referral.refund("music_bot", uid)
                await status.edit_text(
                    f"{prefix}⚠️ The file is too large ({human_size(size)}) — it exceeds the 50 MB limit."
                )
                return False

            with open(path, "rb") as audio_file:
                sent = await update.message.reply_audio(
                    audio=audio_file,
                    filename=_file_name(title, path),
                    title=title,
                    performer=performer,
                    caption=f"🎵 {title}",
                )
            inline.cache_put("music_bot", video_url, "audio", inline.file_id_of(sent, "audio"), title)
            logger.info("Mahnı: cəmi %.1f san = %s · Telegram-a göndərmə %.1f san, %s",
                        downloaded - stats.get("start", downloaded), timing_text(stats),
                        time.monotonic() - downloaded, human_size(size))
            await status.delete()
            return True
        except Exception as exc:  # noqa: BLE001
            if is_upload_timeout(exc):
                await report_upload_timeout("music_bot", update, status, f"Mahnı göndərilir ({video_url})")
                return True  # Telegram faylı adətən çatdırır
            referral.refund("music_bot", uid)
            logger.exception("MP3 xətası")
            message = report_error("music_bot", update, f"Mahnı yüklənir ({video_url})", exc)
            nice = explain("music_bot", message)
            await status.edit_text(f"{prefix}❌ {nice}" if nice else f"{prefix}❌ Error: {message[:150]}")
            return False


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    url = extract_url(update.message.text)
    if not url:
        await update.message.reply_text("🤔 That doesn't look like a link. Send a YouTube link.")
        return

    try:
        entries = await run_blocking(list_playlist_entries, url)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Pleylist oxuma xətası")
        message = report_error("music_bot", update, "Link oxunur", exc)
        nice = explain("music_bot", message)
        await update.message.reply_text(f"❌ {nice}" if nice else f"❌ I couldn't read the link: {message[:150]}")
        return

    if not entries:
        await update.message.reply_text("❌ No songs found.")
        return

    st = referral.status("music_bot", update.effective_user.id)
    if st["remaining"] == 0:
        await update.message.reply_text(
            referral.limit_text("music_bot", update.effective_user.id, context.bot.username),
            disable_web_page_preview=True)
        return
    if st["remaining"] is not None and st["remaining"] < len(entries):
        await update.message.reply_text(
            f"📊 You have {st['remaining']} songs left for today — sending the first {st['remaining']} "
            "songs of the playlist. For more: /referral")
        entries = entries[:st["remaining"]]

    total = len(entries)
    if total > 1:
        await update.message.reply_text(
            f"📋 Playlist found — {total} songs. Sending them one by one..."
        )

    sent = 0
    for idx, (video_url, _title) in enumerate(entries, start=1):
        if not await referral.gate(update, context):
            break
        ok = await _send_one(update, context, video_url, idx, total)
        sent += 1 if ok else 0

    if total > 1:
        await update.message.reply_text(f"✅ Done! {sent}/{total} songs sent.")


# ---------------------------------------------------------------------------
# Inline rejim: istənilən söhbətdə "@bot <link>" (pleylistdən yalnız ilk mahnı)
# ---------------------------------------------------------------------------
def inline_target(query: str):
    url = extract_url(query)
    if not url:
        return None
    return inline.Target(url, "🎵 Send the MP3", url)


async def inline_produce(context, user_id: int, target):
    entries = await run_blocking(list_playlist_entries, target.key)
    if not entries:
        raise ValueError("No songs found.")
    with tempfile.TemporaryDirectory() as tmp_dir:
        path, title, performer = await run_blocking(download_audio, entries[0][0], tmp_dir)
        if not os.path.exists(path):
            raise ValueError("The song couldn't be downloaded.")
        size = os.path.getsize(path)
        if size > MAX_FILE_SIZE:
            raise ValueError(f"The file is too large ({human_size(size)}) — it exceeds the 50 MB limit.")
        with open(path, "rb") as audio_file:
            sent = await context.bot.send_audio(user_id, audio_file, filename=_file_name(title, path),
                                                title=title, performer=performer, disable_notification=True)
    return "audio", inline.file_id_of(sent, "audio"), title, (user_id, sent.message_id)


async def post_init(app) -> None:
    # Telegram-dakı "/" menyusu
    await app.bot.set_my_commands([BotCommand("start", "🎵 How to use"), BotCommand("referral", "🎁 Invite friends, raise your limit")])


def main() -> None:
    token = _token()
    if not token:
        log_error("music_bot", "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Music bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export MUSIC_BOT_TOKEN=\"...\""
        )

    if not js_runtimes():
        log_error(
            "music_bot",
            "YouTube üçün JavaScript mühiti (Deno) tapılmadı — bəzi mahnılar yüklənməyə bilər "
            f"(\"Requested format is not available\"). {DENO_INSTALL_HINT}",
            level="warning",
            context="Bot işə salınır",
        )

    if not ffmpeg_location():
        log_error(
            "music_bot",
            "FFmpeg tapılmadı — mahnılar mp3 yerinə m4a formatında göndəriləcək.",
            level="warning",
            context="Bot işə salınır",
        )

    # Göndərilən mesajlar da qeyd olunur (paneldə Söhbətlər)
    app = build_application(token, "music_bot")
    app.post_init = post_init
    app.add_handler(MessageHandler(filters.ALL, make_logger("music_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler(["referal", "referral", "dost"], referral.cmd_referal))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))
    inline.setup(app, "music_bot", parse=inline_target, produce=inline_produce,
                 hint="Type a YouTube link: @bot https://...", loading="⏳ Downloading the song")
    app.add_error_handler(make_error_handler("music_bot"))
    logger.info("🎵 Music bot işə düşdü.")
    run_bot(app, "music_bot")


if __name__ == "__main__":
    main()
