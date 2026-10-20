"""
🖼️ Profil Şəkli Yükləyici Bot
------------------------------
TikTok və Instagram profil şəkillərini HD formatda yükləyir.

İstifadə:
    • Profil linkini göndər, və ya
    • /tiktok <ad>  /  /insta <ad>  komandasını yaz

İşə salmaq:
    export AVATAR_BOT_TOKEN="BotFather-dan alınan token"
    python -m avatar_bot.bot
"""

import io
import logging
import os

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
from shared.utils import run_blocking
from avatar_bot.extractors import (
    fetch_image,
    instagram_avatar,
    parse_username,
    tiktok_avatar,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("avatar_bot")

def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return os.environ.get("AVATAR_BOT_TOKEN") or get_config("avatar_bot_token")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🖼️ Salam! Mən profil şəkli yükləyici botam.\n\n"
        "HD profil şəkli almaq üçün:\n"
        "• TikTok və ya Instagram profil linkini göndər, və ya\n"
        "• /tiktok istifadeci_adi\n"
        "• /insta istifadeci_adi\n\n"
        "Şəkli ən yüksək keyfiyyətdə göndərəcəyəm. ✨"
    )


def _get_avatar(platform: str, username: str) -> bytes:
    """Platformaya görə avatar linkini tapıb şəkli yükləyir. (sinxron)"""
    if platform == "tiktok":
        url = tiktok_avatar(username)
    elif platform == "instagram":
        url = instagram_avatar(username)
    else:
        raise ValueError("Naməlum platforma.")
    return fetch_image(url)


async def _send_avatar(update, context, platform: str, username: str) -> None:
    status = await update.message.reply_text(
        f"⏳ {platform.capitalize()} profilindən HD şəkil yüklənir..."
    )
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action=ChatAction.UPLOAD_PHOTO
    )
    try:
        image_bytes = await run_blocking(_get_avatar, platform, username)
        bio = io.BytesIO(image_bytes)
        bio.name = f"{username}_{platform}_hd.jpg"

        # Document kimi göndəririk ki, Telegram sıxışdırıb keyfiyyəti aşağı salmasın
        await update.message.reply_document(
            document=bio,
            filename=bio.name,
            caption=f"✅ @{username} — HD profil şəkli ({platform})",
        )
        await status.delete()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Avatar xətası")
        message = report_error("avatar_bot", update, f"{platform} avatarı (@{username})", exc)
        await status.edit_text(
            f"❌ Alınmadı: {message[:200]}\n\n"
            "İstifadəçi adını və ya linki yoxla. Profil açıq (public) olmalıdır."
        )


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
            "/tiktok ad  ·  /insta ad  komandasını yaz."
        )
        return
    await _send_avatar(update, context, platform, username)


def main() -> None:
    token = _token()
    if not token:
        log_error("avatar_bot", "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Avatar bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export AVATAR_BOT_TOKEN=\"...\""
        )

    app = Application.builder().token(token).build()
    app.add_handler(MessageHandler(filters.ALL, make_logger("avatar_bot")), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("tiktok", cmd_tiktok))
    app.add_handler(CommandHandler("insta", cmd_insta))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_error_handler(make_error_handler("avatar_bot"))
    logger.info("🖼️ Avatar bot işə düşdü.")
    run_bot(app, "avatar_bot")


if __name__ == "__main__":
    main()
