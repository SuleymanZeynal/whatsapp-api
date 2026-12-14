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

from telegram import InputMediaPhoto, InputMediaVideo, Update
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
        "🖼️ Salam! Mən profil şəkli və story botuyam.\n\n"
        "📸 Profil şəkli (Full HD):\n"
        "• TikTok və ya Instagram profil linkini göndər, və ya\n"
        "• /tiktok istifadeci_adi\n"
        "• /insta istifadeci_adi\n\n"
        "📖 Instagram story-ləri (anonim):\n"
        "• /story istifadeci_adi və ya story linkini göndər\n"
        "Hesab sahibi story-yə baxdığını görməyəcək. 🕶\n\n"
        f"💡 İstənilən söhbətdə: @{context.bot.username} ig ad  ·  @{context.bot.username} tt ad"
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
            quality = "adi keyfiyyət (Full HD üçün paneldə Instagram sessiyası lazımdır)"
        return fetch_image(pic["url"]), quality, pic["expired"]
    raise ValueError("Naməlum platforma.")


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
        f"⏳ {platform.capitalize()} profilindən HD şəkil yüklənir..."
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
        caption = f"✅ @{username} — profil şəkli ({platform}) · {quality}"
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
            "\n\nİstifadəçi adını və ya linki yoxla."
            if "tapılmadı" in message or "not found" in message.lower() else ""
        )
        await status.edit_text(f"❌ Alınmadı: {_user_message(exc, message)[:250]}{hint}")


def _user_message(exc: Exception, full: str) -> str:
    """
    İstifadəçiyə göstəriləcək mətn. Instagram bloku / sessiya problemi admin işidir:
    istifadəçi qısa mesaj görür, səbəb və həll yolu isə paneldə (Xətalar) yazılır.
    """
    if isinstance(exc, instagram.InstagramBlocked) and exc.kind == "limit":
        return f"Instagram hazırda çox yüklüdür. Təxminən {exc.minutes} dəqiqə sonra yenidən cəhd et."
    if isinstance(exc, (instagram.InstagramBlocked, instagram.LoginRequired)):
        return "Instagram hazırda bu sorğunu qəbul etmir. Bir az sonra yenidən cəhd et."
    return full


def _ago(when: datetime) -> str:
    """Story nə vaxt paylaşılıb: "3 saat əvvəl"."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    minutes = max(int((now - when).total_seconds() // 60), 1)
    return f"{minutes} dəq əvvəl" if minutes < 60 else f"{minutes // 60} saat əvvəl"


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
    status = await update.message.reply_text(f"⏳ @{username} story-ləri yoxlanılır...")
    try:
        profile, items = await run_blocking(instagram.stories, username)
        if not items:
            referral.refund("avatar_bot", uid)
            await status.edit_text(f"📭 @{profile.username} son 24 saatda story paylaşmayıb.")
            return

        await status.edit_text(f"📥 {len(items)} story tapıldı, yüklənir...")
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_VIDEO
        )
        files = await run_blocking(_download_stories, items)
        if not files:
            referral.refund("avatar_bot", uid)
            await status.edit_text("❌ Story-ləri yükləmək alınmadı.")
            return

        header = f"📖 @{profile.username} — {len(files)} story · 🕶 anonim baxış"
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
        await status.edit_text(f"❌ Story-lər alınmadı: {_user_message(exc, message)[:200]}")


async def cmd_story(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("İstifadə: /story istifadeci_adi")
        return
    await _send_stories(update, context, context.args[0].lstrip("@"))


async def cmd_tiktok(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("İstifadə: /tiktok istifadeci_adi")
        return
    await _send_avatar(update, context, "tiktok", context.args[0].lstrip("@"))


async def cmd_insta(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("İstifadə: /insta istifadeci_adi")
        return
    await _send_avatar(update, context, "instagram", context.args[0].lstrip("@"))


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    platform, username = parse_username(update.message.text)
    if not platform or not username:
        await update.message.reply_text(
            "🤔 Platformanı tanıya bilmədim.\n"
            "TikTok/Instagram profil linkini göndər, və ya\n"
            "/tiktok ad  ·  /insta ad  ·  /story ad  komandasını yaz."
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
    return inline.Target(_avatar_key(platform, username), f"🖼️ @{username} — {label} profil şəkli",
                         f"{label}: @{username}", data=(platform, username), max_age_hours=AVATAR_CACHE_HOURS)


async def inline_produce(context, user_id: int, target):
    platform, username = target.data
    image_bytes, quality, _expired = await run_blocking(_get_avatar, platform, username)
    bio = io.BytesIO(image_bytes)
    bio.name = f"{username}_{platform}_hd.jpg"
    caption = f"✅ @{username} — profil şəkli ({platform}) · {quality}"
    sent = await context.bot.send_document(user_id, bio, filename=bio.name, caption=caption,
                                           disable_notification=True)
    return "document", inline.file_id_of(sent, "document"), caption, (user_id, sent.message_id)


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
    app.add_handler(MessageHandler(filters.ALL, make_logger("avatar_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("tiktok", cmd_tiktok))
    app.add_handler(CommandHandler("insta", cmd_insta))
    app.add_handler(CommandHandler("story", cmd_story))
    app.add_handler(CommandHandler(["referal", "referral", "dost"], referral.cmd_referal))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    inline.setup(app, "avatar_bot", parse=inline_target, produce=inline_produce,
                 hint="Yaz: @bot ig istifadeci_adi və ya tt istifadeci_adi", loading="⏳ Profil şəkli yüklənir")
    app.add_error_handler(make_error_handler("avatar_bot"))
    logger.info("🖼️ Avatar bot işə düşdü.")
    run_bot(app, "avatar_bot")


if __name__ == "__main__":
    main()
