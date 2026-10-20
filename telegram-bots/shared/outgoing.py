"""
Botun istifadəçiyə göndərdiyi hər şeyi (mətn, video, mp3, şəkil, story) bazaya yazır.

python-telegram-bot-da bütün Telegram sorğuları Bot._post()-dan keçir. Onu bir yerdə
tutmaq kifayətdir — botların reply_text / reply_video və s. kodunu dəyişmək lazım deyil.
Fayllar diskdə saxlanmır: yalnız Telegram-ın file_id-si yazılır, panel faylı lazım olanda
Telegram-dan özü gətirir.
"""

from telegram.ext import Application, ExtBot

from shared.db import log_outgoing, mark_outgoing_deleted

_SEND = {
    "sendMessage", "sendPhoto", "sendVideo", "sendAudio", "sendDocument", "sendVoice",
    "sendAnimation", "sendVideoNote", "sendSticker", "sendMediaGroup",
}
_EDIT = {"editMessageText", "editMessageCaption", "editMessageMedia"}


class LoggingBot(ExtBot):
    """Göndərilən, redaktə və silinən mesajları qeyd edən bot."""

    bot_name = "bot"

    async def _post(self, endpoint, data=None, **kwargs):
        result = await super()._post(endpoint, data, **kwargs)
        try:
            if endpoint in _SEND or endpoint in _EDIT:
                for msg in result if isinstance(result, list) else [result]:
                    if isinstance(msg, dict):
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
    return Application.builder().bot(bot_class(token=token)).build()
