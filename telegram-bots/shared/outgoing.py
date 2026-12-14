"""
Botun istifadəçiyə göndərdiyi hər şeyi (mətn, video, mp3, şəkil, story) bazaya yazır.

python-telegram-bot-da bütün Telegram sorğuları Bot._post()-dan keçir. Onu bir yerdə
tutmaq kifayətdir — botların reply_text / reply_video və s. kodunu dəyişmək lazım deyil.
Fayllar diskdə saxlanmır: yalnız Telegram-ın file_id-si yazılır, panel faylı lazım olanda
Telegram-dan özü gətirir.
"""

import contextvars
from contextlib import contextmanager

from telegram.error import TimedOut
from telegram.ext import Application, ExtBot
from telegram.request import HTTPXRequest

from shared.db import log_error, log_outgoing, log_outgoing_unconfirmed, mark_outgoing_deleted

# Telegram-a fayl yükləmə vaxtı. python-telegram-bot-un standartı 20 san.-dir —
# 30-50 MB video yavaş internetdə çatmır, Telegram faylı alsa da bot "Timed out" verir.
MEDIA_UPLOAD_TIMEOUT = 300
_KIND_BY_ENDPOINT = {
    "sendPhoto": "photo", "sendVideo": "video", "sendAudio": "audio", "sendDocument": "document",
    "sendVoice": "voice", "sendAnimation": "animation", "sendVideoNote": "video_note",
    "sendSticker": "sticker", "sendMediaGroup": "album",
}
UPLOAD_TIMEOUT_TEXT = (
    "⌛ Uploading to Telegram took longer than expected — the file may arrive shortly. "
    "If it doesn't, send the link again."
)

_SEND = {
    "sendMessage", "sendPhoto", "sendVideo", "sendAudio", "sendDocument", "sendVoice",
    "sendAnimation", "sendVideoNote", "sendSticker", "sendMediaGroup", "sendLocation",
}
_EDIT = {"editMessageText", "editMessageCaption", "editMessageMedia"}

# Məxfi göndərişlər (məs: marşrut xəritəsi) panelə məzmunu ilə yox, yalnız qeydlə yazılır
_PRIVATE_LABEL = contextvars.ContextVar("private_outgoing_label", default=None)


@contextmanager
def private_outgoing(label: str):
    """Bu blokda göndərilən mesajlar paneldə yalnız `label` mətni ilə görünür (media saxlanmır)."""
    token = _PRIVATE_LABEL.set(label)
    try:
        yield
    finally:
        _PRIVATE_LABEL.reset(token)


class LoggingBot(ExtBot):
    """Göndərilən, redaktə və silinən mesajları qeyd edən bot."""

    bot_name = "bot"

    async def _post(self, endpoint, data=None, **kwargs):
        try:
            result = await super()._post(endpoint, data, **kwargs)
        except TimedOut:
            if endpoint in _KIND_BY_ENDPOINT and data:  # fayllar; mətn mesajı belə uzun çəkmir
                media = data.get("media")
                caption = _PRIVATE_LABEL.get() or data.get("caption") or (
                    getattr(media[0], "caption", None) if isinstance(media, list) and media else None
                )
                log_outgoing_unconfirmed(
                    self.bot_name, data.get("chat_id"), _KIND_BY_ENDPOINT[endpoint], caption
                )
            raise
        try:
            private = _PRIVATE_LABEL.get()
            if endpoint in _SEND or endpoint in _EDIT:
                for msg in result if isinstance(result, list) else [result]:
                    if isinstance(msg, dict):
                        if private:
                            msg = {"message_id": msg.get("message_id"), "chat": msg.get("chat"), "text": private}
                        log_outgoing(self.bot_name, msg, edited=endpoint in _EDIT)
            elif endpoint in ("deleteMessage", "deleteMessages") and data:
                ids = data.get("message_ids") or [data.get("message_id")]
                mark_outgoing_deleted(self.bot_name, data.get("chat_id"), ids)
        except Exception:  # noqa: BLE001 — qeyd etmək heç vaxt botu dayandırmamalıdır
            pass
        return result


def build_application(token: str, bot_name: str) -> Application:
    """Göndərilən mesajları qeyd edən botla Application qurur."""
    bot_class = type(f"LoggingBot_{bot_name}", (LoggingBot,), {"bot_name": bot_name})
    request = HTTPXRequest(
        connection_pool_size=8,
        connect_timeout=15,
        read_timeout=60,  # Telegram böyük videonu emal edib cavab verənə qədər
        write_timeout=60,
        pool_timeout=10,
        media_write_timeout=MEDIA_UPLOAD_TIMEOUT,
    )
    bot = bot_class(token=token, request=request, get_updates_request=HTTPXRequest(connection_pool_size=1))
    return Application.builder().bot(bot).build()


def is_upload_timeout(exc: Exception) -> bool:
    return isinstance(exc, TimedOut)


async def report_upload_timeout(bot_name: str, update, status_message, where: str) -> None:
    """
    Fayl göndərilərkən Telegram vaxtında cavab vermədi. Bu, əsl xəta deyil — Telegram faylı
    adətən çatdırır. İstifadəçiyə "❌ Xəta" yox, gözləmə mesajı göstəririk.
    """
    log_error(
        bot_name,
        "Telegram faylın yüklənməsini vaxtında təsdiq etmədi (Timed out). Fayl adətən yenə də çatdırılır.",
        level="warning",
        user=getattr(update, "effective_user", None),
        context=where,
    )
    try:
        await status_message.edit_text(UPLOAD_TIMEOUT_TEXT)
    except Exception:  # noqa: BLE001
        pass
