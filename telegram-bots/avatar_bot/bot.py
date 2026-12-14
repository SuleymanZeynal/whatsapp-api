"""
🖼️ Profil Şəkli və Story Bot
-----------------------------
• TikTok və Instagram profil şəkillərini ən yüksək keyfiyyətdə yükləyir
  (Instagram üçün Full HD 1080×1080 — paneldə Instagram sessiyası lazımdır)
• Instagram story-lərinə anonim baxış: story-lər "baxıldı" kimi işarələnmir

İstifadə:
    • Profil və ya story linkini göndər, və ya
    • /tiktok <ad>  ·  /insta <ad>  ·  /story <ad>

İşə salmaq:
    export AVATAR_BOT_TOKEN="BotFather-dan alınan token"
    python -m avatar_bot.bot
"""

import io
import logging
import os
import re
from datetime import datetime, timezone

from telegram import BotCommand, InputMediaPhoto, InputMediaVideo, Update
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
from shared import instagram
from shared.utils import MAX_FILE_SIZE, run_blocking
from avatar_bot.extractors import fetch_image, parse_username, tiktok_avatar

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
# httpx hər sorğunun URL-ini yazır, URL-də isə bot token-i var — loga düşməsin
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("avatar_bot")

def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return os.environ.get("AVATAR_BOT_TOKEN") or get_config("avatar_bot_token")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🖼️ Hi! I'm a profile picture and story bot.\n\n"
        "📸 Profile picture (Full HD):\n"
        "• Send a TikTok or Instagram profile link, or\n"
        "• /tiktok username\n"
        "• /insta username\n\n"
        "📖 Instagram stories (anonymous):\n"
        "• /story username or send a story link\n"
        "The account owner won't see that you viewed the story. 🕶\n\n"
        f"💡 In any chat: @{context.bot.username} ig name  ·  @{context.bot.username} tt name"
        + referral.welcome_line("avatar_bot")
    )


def _get_avatar(platform: str, username: str):
    """Avatarı tapıb yükləyir. -> (şəkil baytları, keyfiyyət izahı, sessiya_bitib) (sinxron)"""
    if platform == "tiktok":
        return fetch_image(tiktok_avatar(username)), "HD", False
    if platform == "instagram":
        pic = instagram.profile_picture(username)
        if pic["hd"]:
            size = f"{pic['width']}×{pic['height']}" if pic["width"] else "1080×1080"
            quality = f"Full HD {size}"
        else:
            quality = "standard quality"
        return fetch_image(pic["url"]), quality, pic["expired"]
    raise ValueError("Unknown platform.")


AVATAR_CACHE_HOURS = 24  # profil şəkli dəyişə bilər — keş bir gün


def _avatar_key(platform: str, username: str) -> str:
    return f"{platform}:{username.lower()}"


async def _send_avatar(update, context, platform: str, username: str) -> None:
    if not await referral.gate(update, context):
        return
    uid = update.effective_user.id
    cached = inline.cache_get("avatar_bot", _avatar_key(platform, username), AVATAR_CACHE_HOURS)
    if cached and cached["kind"] == "document":
        try:
            await update.message.reply_document(cached["file_id"], caption=cached["title"])
            return
        except Exception:  # noqa: BLE001
            inline.cache_drop("avatar_bot", _avatar_key(platform, username))
    status = await update.message.reply_text(
        f"⏳ Downloading the HD picture from the {platform.capitalize()} profile..."
    )
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_PHOTO
    )
    try:
        image_bytes, quality, expired = await run_blocking(_get_avatar, platform, username)
        if expired:
            log_error(
                "avatar_bot",
                "Instagram sessiyasının vaxtı bitib — profil şəkli adi keyfiyyətdə göndərildi.",
                level="warning",
                user=update.effective_user,
                context=f"instagram avatarı (@{username})",
            )
        bio = io.BytesIO(image_bytes)
        bio.name = f"{username}_{platform}_hd.jpg"

        # Document kimi göndəririk ki, Telegram sıxışdırıb keyfiyyəti aşağı salmasın
        caption = f"✅ @{username} — profile picture ({platform}) · {quality}"
        sent = await update.message.reply_document(
            document=bio,
            filename=bio.name,
            caption=caption,
        )
        if platform == "tiktok" or (not expired and "Full HD" in quality):
            inline.cache_put("avatar_bot", _avatar_key(platform, username), "document",
                             inline.file_id_of(sent, "document"), caption)
        await status.delete()
    except Exception as exc:  # noqa: BLE001
        if is_upload_timeout(exc):
            await report_upload_timeout("avatar_bot", update, status, f"{platform} avatarı (@{username})")
            return
        referral.refund("avatar_bot", uid)
        logger.exception("Avatar xətası")
        message = report_error("avatar_bot", update, f"{platform} avatarı (@{username})", exc)
        hint = (
            "\n\nCheck the username or the link."
            if "not found" in message.lower() or "doesn't exist" in message.lower() else ""
        )
        await status.edit_text(f"❌ Failed: {_user_message(exc, message)[:250]}{hint}")


def _user_message(exc: Exception, full: str) -> str:
    """
    İstifadəçiyə göstəriləcək mətn. Instagram bloku / sessiya problemi admin işidir:
    istifadəçi qısa mesaj görür, səbəb və həll yolu isə paneldə (Xətalar) yazılır.
    """
    if isinstance(exc, instagram.InstagramBlocked) and exc.kind == "limit":
        return f"Instagram is very busy right now. Try again in about {exc.minutes} minutes."
    if isinstance(exc, (instagram.InstagramBlocked, instagram.LoginRequired)):
        return "Instagram isn't accepting this request right now. Try again a bit later."
    return full


def _ago(when: datetime) -> str:
    """Story nə vaxt paylaşılıb: "3 saat əvvəl"."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    minutes = max(int((now - when).total_seconds() // 60), 1)
    return f"{minutes} min ago" if minutes < 60 else f"{minutes // 60} h ago"


def _download_stories(items):
    """Story fayllarını yükləyir. -> [(baytlar, is_video, date)] (sinxron)"""
    files = []
    for item in items:
        try:
            data = fetch_image(item["url"])
        except Exception:  # noqa: BLE001 — bir story alınmasa, qalanları göndər
            continue
        if len(data) <= MAX_FILE_SIZE:
            files.append((data, item["is_video"], item["date"]))
    return files


async def _send_stories(update, context, username: str) -> None:
    if not await referral.gate(update, context):
        return
    uid = update.effective_user.id
    status = await update.message.reply_text(f"⏳ Checking @{username}'s stories...")
    try:
        profile, items = await run_blocking(instagram.stories, username)
        if not items:
            referral.refund("avatar_bot", uid)
            await status.edit_text(f"📭 @{profile.username} hasn't posted any stories in the last 24 hours.")
            return

        await status.edit_text(f"📥 Found {len(items)} stories, downloading...")
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VIDEO
        )
        files = await run_blocking(_download_stories, items)
        if not files:
            referral.refund("avatar_bot", uid)
            await status.edit_text("❌ Couldn't download the stories.")
            return

        header = f"📖 @{profile.username} — {len(files)} stories · 🕶 viewed anonymously"
        media = []
        for i, (data, is_video, date) in enumerate(files):
            caption = f"{header}\n🕒 {_ago(date)}" if i == 0 else f"🕒 {_ago(date)}"
            if is_video:
                media.append(InputMediaVideo(data, caption=caption, supports_streaming=True))
            else:
                media.append(InputMediaPhoto(data, caption=caption))

        # Telegram bir albomda ən çox 10 fayl qəbul edir
        try:
            for start_idx in range(0, len(media), 10):
                await update.message.reply_media_group(media=media[start_idx:start_idx + 10])
        except Exception:  # noqa: BLE001 — albom alınmasa, bir-bir göndər
            logger.warning("Albom göndərilmədi, story-lər bir-bir göndərilir", exc_info=True)
            for data, is_video, date in files:
                if is_video:
                    await update.message.reply_video(data, caption=f"🕒 {_ago(date)}", supports_streaming=True)
                else:
                    await update.message.reply_photo(data, caption=f"🕒 {_ago(date)}")
        await status.delete()
    except Exception as exc:  # noqa: BLE001
        if is_upload_timeout(exc):
            await report_upload_timeout("avatar_bot", update, status, f"instagram story (@{username})")
            return
        referral.refund("avatar_bot", uid)
        logger.exception("Story xətası")
        message = report_error("avatar_bot", update, f"instagram story (@{username})", exc)
        await status.edit_text(f"❌ Couldn't get the stories: {_user_message(exc, message)[:200]}")


async def cmd_story(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /story username")
        return
    await _send_stories(update, context, context.args[0].lstrip("@"))


async def cmd_tiktok(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /tiktok username")
        return
    await _send_avatar(update, context, "tiktok", context.args[0].lstrip("@"))


async def cmd_insta(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /insta username")
        return
    await _send_avatar(update, context, "instagram", context.args[0].lstrip("@"))


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    platform, username = parse_username(update.message.text)
    if not platform or not username:
        await update.message.reply_text(
            "🤔 I couldn't recognise the platform.\n"
            "Send a TikTok/Instagram profile link, or use\n"
            "/tiktok name  ·  /insta name  ·  /story name"
        )
        return
    if platform == "instagram_story":
        await _send_stories(update, context, username)
        return
    await _send_avatar(update, context, platform, username)


# ---------------------------------------------------------------------------
# Inline rejim: "@bot ig ad", "@bot tt ad" və ya profil linki (story-lər inline-da yoxdur)
# ---------------------------------------------------------------------------
_INLINE_PREFIX = {"tt": "tiktok", "tiktok": "tiktok", "ig": "instagram", "insta": "instagram",
                  "instagram": "instagram"}
_NAME_RE = re.compile(r"^@?([A-Za-z0-9._]{1,30})$")


def inline_target(query: str):
    query = (query or "").strip()
    platform, username = parse_username(query)
    if not platform:
        parts = query.split()
        if len(parts) == 2 and parts[0].lower().lstrip("/") in _INLINE_PREFIX and _NAME_RE.match(parts[1]):
            platform, username = _INLINE_PREFIX[parts[0].lower().lstrip("/")], _NAME_RE.match(parts[1]).group(1)
    if platform not in ("tiktok", "instagram") or not username or not _NAME_RE.match(username):
        return None
    username = username.lstrip("@")
    label = "TikTok" if platform == "tiktok" else "Instagram"
    return inline.Target(_avatar_key(platform, username), f"🖼️ @{username} — {label} profile picture",
                         f"{label}: @{username}", data=(platform, username), max_age_hours=AVATAR_CACHE_HOURS)


async def inline_produce(context, user_id: int, target):
    platform, username = target.data
    image_bytes, quality, _expired = await run_blocking(_get_avatar, platform, username)
    bio = io.BytesIO(image_bytes)
    bio.name = f"{username}_{platform}_hd.jpg"
    caption = f"✅ @{username} — profile picture ({platform}) · {quality}"
    sent = await context.bot.send_document(user_id, bio, filename=bio.name, caption=caption,
                                           disable_notification=True)
    return "document", inline.file_id_of(sent, "document"), caption, (user_id, sent.message_id)


async def post_init(app) -> None:
    # Telegram-dakı "/" menyusu
    await app.bot.set_my_commands([BotCommand("insta", "📸 Instagram profile picture"), BotCommand("tiktok", "📸 TikTok profile picture"),
        BotCommand("story", "📖 Instagram stories (anonymous)"), BotCommand("start", "ℹ️ How to use"),
        BotCommand("referral", "🎁 Invite friends, raise your limit")])


def main() -> None:
    token = _token()
    if not token:
        log_error("avatar_bot", "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Avatar bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export AVATAR_BOT_TOKEN=\"...\""
        )

    # Göndərilən mesajlar da qeyd olunur (paneldə Söhbətlər)
    app = build_application(token, "avatar_bot")
    app.post_init = post_init
    app.add_handler(MessageHandler(filters.ALL, make_logger("avatar_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("tiktok", cmd_tiktok))
    app.add_handler(CommandHandler("insta", cmd_insta))
    app.add_handler(CommandHandler("story", cmd_story))
    app.add_handler(CommandHandler(["referal", "referral", "dost"], referral.cmd_referal))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    inline.setup(app, "avatar_bot", parse=inline_target, produce=inline_produce,
                 hint="Type: @bot ig username or tt username", loading="⏳ Downloading the profile picture",
                 user_error=lambda exc: _user_message(exc, None))
    app.add_error_handler(make_error_handler("avatar_bot"))
    logger.info("🖼️ Avatar bot işə düşdü.")
    run_bot(app, "avatar_bot")


if __name__ == "__main__":
    main()
