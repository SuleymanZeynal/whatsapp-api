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
import time
import uuid

import yt_dlp
from yt_dlp.networking.impersonate import ImpersonateTarget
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
from shared.utils import (
    MAX_FILE_SIZE,
    clean_error,
    detect_platform,
    extract_url,
    human_size,
    run_blocking,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
# httpx hər sorğunun URL-ini yazır, URL-də isə bot token-i var — loga düşməsin
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("video_bot")


# TikTok bot qorumasını tez-tez dəyişir: bəzən yt-dlp-nin seçdiyi brauzer
# "barmaq izini" bloklayır ("Unexpected response from webpage request").
# Belə olanda başqa brauzer kimi yenidən cəhd edirik (yt-dlp issue #17604).
_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIKTOK_ATTEMPTS = [
    {},  # yt-dlp-nin öz seçimi
    {"impersonate": "chrome-131", "user_agent": _DESKTOP_UA},
    {"impersonate": "safari-18.4"},
    {"impersonate": "firefox-135"},
]
# YouTube və digər saytlar çox vaxt video və səsi AYRI verir — FFmpeg ilə birləşdiririk.
# Telegram üçün: ≤720p, H.264 + AAC (hər cihazda oynayır), 50 MB-dan kiçik.
# Ölçü bəzən dəqiq (filesize), bəzən təxmini (filesize_approx) olur — ikisi də yoxlanılır;
# "<?" — ölçü bilinmirsə filtr keçir. Sığan ən yaxşı keyfiyyət seçilir (720p sığmasa 480p...).
_FIT_VIDEO = "[filesize<?38M][filesize_approx<?38M]"
_FIT_AUDIO = "[filesize<?10M][filesize_approx<?10M]"
_FIT_SINGLE = "[filesize<?48M][filesize_approx<?48M]"
_MERGED_FORMAT = f"bv*{_FIT_VIDEO}+ba{_FIT_AUDIO}/bv*{_FIT_VIDEO}+ba/b{_FIT_SINGLE}/bv*+ba/b"
_SINGLE_FORMAT = f"b{_FIT_SINGLE}/b"  # FFmpeg yoxdursa — yalnız hazır (səsli) fayl
_FORMAT_SORT = ["res:720", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"]

# İstifadəçi tətbiqi (/app): Telegram-ın 50 MB limiti yoxdur — 1080p-yə qədər
_APP_FORMAT = "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b"
_APP_FORMAT_SORT = ["res:1080", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"]

_RETRYABLE = ("unexpected response", "unable to extract", "blocked", "http error 403", "captcha", "challenge")


def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return (
        os.environ.get("VIDEO_BOT_TOKEN")
        or os.environ.get("BOT_TOKEN")
        or get_config("video_bot_token")
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🎬 Hi! I'm a video downloader bot.\n\n"
        "Send me a video link:\n"
        "• YouTube\n"
        "• TikTok (no watermark ✨)\n"
        "• Instagram\n"
        "• Twitter / X and 1000+ other sites\n\n"
        "I'll download the video and send it to you.\n\n"
        f"💡 In any chat: @{context.bot.username} <link> — the video is sent right there."
        + referral.welcome_line("video_bot")
    )


def download_video(url: str, out_dir: str, meta: dict = None, for_app: bool = False, stats: dict = None) -> str:
    """
    Linkdən videonu yükləyir, fayl yolunu qaytarır. (sinxron)
    meta — verilsə, videonun adı (title) bura yazılır. for_app — tətbiq üçün (50 MB limiti yoxdur, 1080p).
    """
    out_tmpl = os.path.join(out_dir, f"{uuid.uuid4().hex}.%(ext)s")
    platform = detect_platform(url)

    ffmpeg = ffmpeg_location()
    if for_app:
        fmt, sort = (_APP_FORMAT if ffmpeg else "b[height<=1080]/b"), _APP_FORMAT_SORT
    else:
        fmt, sort = (_MERGED_FORMAT if ffmpeg else _SINGLE_FORMAT), _FORMAT_SORT
    ydl_opts = apply_js_runtimes({
        "format": fmt,
        "format_sort": sort,
        "outtmpl": out_tmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "merge_output_format": "mp4",
    })
    if ffmpeg:
        ydl_opts["ffmpeg_location"] = ffmpeg
    if stats is not None:
        ydl_opts.update(timing_hooks(stats))

    if platform == "tiktok":
        # Logosuz (watermark-siz) format seçimi
        ydl_opts["format"] = (
            "best[format_note!*=watermark][ext=mp4]/"
            "best[format_note!*=watermark]/"
            "best[ext=mp4]/best"
        )
    elif platform == "instagram":
        ydl_opts["format"] = "b[ext=mp4]/b" + ("/bv*+ba" if ffmpeg else "")

    if meta is not None:
        ydl_opts["_meta"] = meta
    if platform != "tiktok":
        return _download(url, ydl_opts)

    last_error = None
    for attempt in TIKTOK_ATTEMPTS:
        opts = dict(ydl_opts)
        if attempt.get("impersonate"):
            opts["impersonate"] = ImpersonateTarget.from_str(attempt["impersonate"])
        if attempt.get("user_agent"):
            opts["http_headers"] = {"User-Agent": attempt["user_agent"]}
        try:
            return _download(url, opts)
        except Exception as exc:  # noqa: BLE001
            text = str(exc).lower()
            if "impersonate target" in text and "not available" in text:
                continue  # bu brauzer quraşdırılmış curl_cffi-də yoxdur — növbətisi
            if not any(word in text for word in _RETRYABLE):
                raise  # məs: video silinib — başqa brauzer kömək etməz
            logger.warning(
                "TikTok cəhdi alınmadı (%s): %s", attempt.get("impersonate", "standart"), clean_error(exc)
            )
            last_error = exc
    raise last_error


def _download(url: str, ydl_opts: dict) -> str:
    try:
        return _run_ytdlp(url, ydl_opts)
    except yt_dlp.utils.DownloadError as exc:
        if "requested format is not available" not in str(exc).lower():
            raise
        # Seçdiyimiz formatlar yoxdur — yt-dlp özü ən uyğununu seçsin
        logger.warning("Format tapılmadı, yt-dlp-nin standart seçimi ilə yenidən: %s", clean_error(exc))
        fallback = {k: v for k, v in ydl_opts.items() if k not in ("format", "format_sort")}
        return _run_ytdlp(url, fallback)


def _run_ytdlp(url: str, ydl_opts: dict) -> str:
    ydl_opts = dict(ydl_opts)
    meta = ydl_opts.pop("_meta", None)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if meta is not None:
            meta["title"] = info.get("title")
            meta["uploader"] = info.get("uploader") or info.get("channel")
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
        await update.message.reply_text("🤔 That doesn't look like a link. Send a valid video link.")
        return

    if not await referral.gate(update, context):
        return
    uid = update.effective_user.id

    # Bu link əvvəl yüklənibsə — Telegram-dakı faylı dərhal göndər
    cached = inline.cache_get("video_bot", url)
    if cached and cached["kind"] in ("video", "animation", "document"):
        try:
            send = {"video": update.message.reply_video, "animation": update.message.reply_animation,
                    "document": update.message.reply_document}[cached["kind"]]
            await send(cached["file_id"], caption="✅ Here's your video!")
            return
        except Exception:  # noqa: BLE001 — file_id köhnəlib, yenidən yüklə
            inline.cache_drop("video_bot", url)

    status = await update.message.reply_text("⏳ Downloading...")
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VIDEO
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        try:
            stats = {}
            file_path = await run_blocking(download_video, url, tmp_dir, None, False, stats)
            downloaded = time.monotonic()

            if not file_path or not os.path.exists(file_path):
                referral.refund("video_bot", uid)
                await status.edit_text("❌ The video wasn't found or couldn't be downloaded.")
                return

            size = os.path.getsize(file_path)
            if size > MAX_FILE_SIZE:
                referral.refund("video_bot", uid)
                await status.edit_text(
                    f"⚠️ The video is too large ({human_size(size)}) — it exceeds the 50 MB limit."
                )
                return

            await status.edit_text("📤 Sending...")
            with open(file_path, "rb") as video_file:
                sent = await update.message.reply_video(
                    video=video_file,
                    caption="✅ Here's your video!",
                    supports_streaming=True,
                )
            inline.cache_put("video_bot", url, *inline.sent_media(sent))
            logger.info("Video: cəmi %.1f san = %s · Telegram-a göndərmə %.1f san, %s",
                        downloaded - stats.get("start", downloaded), timing_text(stats),
                        time.monotonic() - downloaded, human_size(size))
            await status.delete()
        except Exception as exc:  # noqa: BLE001
            if is_upload_timeout(exc):
                await report_upload_timeout("video_bot", update, status, f"Video göndərilir ({url})")
                return
            referral.refund("video_bot", uid)
            logger.exception("Yükləmə xətası")
            message = report_error("video_bot", update, "Video yüklənir", exc)
            nice = explain("video_bot", message)
            await status.edit_text(f"❌ {nice}" if nice else f"❌ Error: {message[:200]}")


# ---------------------------------------------------------------------------
# Inline rejim: istənilən söhbətdə "@bot <link>"
# ---------------------------------------------------------------------------
def inline_target(query: str):
    url = extract_url(query)
    if not url:
        return None
    return inline.Target(url, "🎬 Send the video", url)


async def inline_produce(context, user_id: int, target):
    meta = {}
    with tempfile.TemporaryDirectory() as tmp_dir:
        file_path = await run_blocking(download_video, target.key, tmp_dir, meta)
        if not file_path or not os.path.exists(file_path):
            raise ValueError("The video wasn't found or couldn't be downloaded.")
        size = os.path.getsize(file_path)
        if size > MAX_FILE_SIZE:
            raise ValueError(f"The video is too large ({human_size(size)}) — it exceeds the 50 MB limit.")
        caption = (meta.get("title") or "")[:200]
        with open(file_path, "rb") as video_file:
            sent = await context.bot.send_video(user_id, video_file, caption=caption or None,
                                                supports_streaming=True, disable_notification=True)
    kind, file_id = inline.sent_media(sent)
    return kind, file_id, caption, (user_id, sent.message_id)


async def post_init(app) -> None:
    # Telegram-dakı "/" menyusu
    await app.bot.set_my_commands([BotCommand("start", "🎬 How to use"), BotCommand("referral", "🎁 Invite friends, raise your limit")])


def main() -> None:
    token = _token()
    if not token:
        log_error("video_bot", "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Video bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export VIDEO_BOT_TOKEN=\"...\""
        )

    if not js_runtimes():
        log_error(
            "video_bot",
            "YouTube üçün JavaScript mühiti (Deno) tapılmadı — bəzi YouTube videoları yüklənməyə bilər "
            f"(\"Requested format is not available\"). {DENO_INSTALL_HINT}",
            level="warning",
            context="Bot işə salınır",
        )

    # Göndərilən mesajlar da qeyd olunur (paneldə Söhbətlər)
    app = build_application(token, "video_bot")
    app.post_init = post_init
    # Web panel üçün bütün mesajları qeyd et (əsas məntiqdən əvvəl işləyir)
    app.add_handler(MessageHandler(filters.ALL, make_logger("video_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler(["referal", "referral", "dost"], referral.cmd_referal))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))
    inline.setup(app, "video_bot", parse=inline_target, produce=inline_produce,
                 hint="Type a video link: @bot https://...", loading="⏳ Downloading the video")
    app.add_error_handler(make_error_handler("video_bot"))
    logger.info("🎬 Video bot işə düşdü.")
    run_bot(app, "video_bot")


if __name__ == "__main__":
    main()
