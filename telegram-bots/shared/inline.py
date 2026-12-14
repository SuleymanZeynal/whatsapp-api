"""
Inline rejim (Video, Music, Avatar botları) və file_id keşi.

İstifadə: istənilən söhbətdə "@bot_adi <link>" yaz → nəticəni seç → mesaj "⏳ Yüklənir..."
kimi göndərilir, bot faylı hazırlayıb həmin mesajı videoya / mp3-ə / şəklə çevirir.

Telegram inline mesaja yeni fayl yükləməyə icazə vermir — yalnız file_id ilə. Ona görə fayl
əvvəlcə istifadəçinin bot ilə şəxsi söhbətinə göndərilir (file_id alınır), inline mesaj
dəyişdirilir, şəxsi söhbətdəki kopya silinir. Buna görə istifadəçi botu bir dəfə başlatmalıdır.

file_id keşi: eyni link ikinci dəfə istənəndə fayl yenidən yüklənmir — həm inline, həm adi
söhbətdə dərhal göndərilir.

BotFather-da: /setinline (inline rejimi yandır) və /setinlinefeedback → Enabled (100%).
"""

import hashlib
import logging
from datetime import datetime, timedelta, timezone

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InlineQueryResultCachedAudio,
    InlineQueryResultCachedDocument,
    InlineQueryResultCachedMpeg4Gif,
    InlineQueryResultCachedVideo,
    InlineQueryResultsButton,
    InputMediaAnimation,
    InputMediaAudio,
    InputMediaDocument,
    InputMediaVideo,
    InputTextMessageContent,
)
from telegram.error import BadRequest, Forbidden
from telegram.ext import ChosenInlineResultHandler, InlineQueryHandler

from shared import referral
from shared.db import _connect, _now, init_db, is_blocked, report_error

logger = logging.getLogger("inline")

_ready = False


# ---------------------------------------------------------------------------
# file_id keşi
# ---------------------------------------------------------------------------
def _init() -> None:
    global _ready
    if _ready:
        return
    init_db()
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS file_cache (
                bot     TEXT NOT NULL,
                key     TEXT NOT NULL,      -- link və ya "tiktok:ad"
                kind    TEXT NOT NULL,      -- video | audio | document
                file_id TEXT NOT NULL,
                title   TEXT,
                ts      TEXT,
                PRIMARY KEY (bot, key)
            )
            """
        )
    _ready = True


def cache_key(text: str) -> str:
    return (text or "").strip()[:500]


def cache_get(bot: str, key: str, max_age_hours=None):
    """-> {kind, file_id, title} və ya None."""
    _init()
    with _connect() as conn:
        row = conn.execute("SELECT kind, file_id, title, ts FROM file_cache WHERE bot = ? AND key = ?",
                           (bot, cache_key(key))).fetchone()
    if not row:
        return None
    if max_age_hours is not None:
        try:
            when = datetime.fromisoformat(row["ts"])
        except (TypeError, ValueError):
            return None
        if datetime.now(timezone.utc) - when > timedelta(hours=max_age_hours):
            return None
    return {"kind": row["kind"], "file_id": row["file_id"], "title": row["title"]}


def cache_put(bot: str, key: str, kind: str, file_id: str, title: str = None) -> None:
    if not file_id:
        return
    _init()
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO file_cache (bot, key, kind, file_id, title, ts) VALUES (?,?,?,?,?,?)",
                     (bot, cache_key(key), kind, file_id, title, _now()))


def cache_drop(bot: str, key: str) -> None:
    _init()
    with _connect() as conn:
        conn.execute("DELETE FROM file_cache WHERE bot = ? AND key = ?", (bot, cache_key(key)))


def file_id_of(message, kind: str):
    """Göndərilmiş mesajdan file_id."""
    obj = getattr(message, kind, None) if message else None
    return getattr(obj, "file_id", None)


def sent_media(message):
    """Göndərilmiş mesajdakı fayl: (kind, file_id). Telegram bəzən videonu animasiya/sənəd kimi saxlayır."""
    for kind in ("video", "audio", "animation", "document"):
        fid = file_id_of(message, kind)
        if fid:
            return kind, fid
    return None, None


def _started(bot: str, user_id: int) -> bool:
    from shared import members

    members.init()
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM bot_users WHERE bot = ? AND user_id = ? AND status = 'active'",
                            (bot, user_id)).fetchone() is not None


# ---------------------------------------------------------------------------
# Inline handler-lər
# ---------------------------------------------------------------------------
class Target:
    """Inline sorğudan anlaşılan iş: key — keş açarı, title/description — nəticə kartında."""

    def __init__(self, key: str, title: str, description: str, data=None, max_age_hours=None):
        self.key = key
        self.title = title
        self.description = description
        self.data = data
        self.max_age_hours = max_age_hours


def _rid(prefix: str, key: str) -> str:
    return prefix + hashlib.sha1(key.encode("utf-8")).hexdigest()[:40]


def _cached_result(rid: str, cached: dict, target: Target):
    caption = cached.get("title") or ""
    if cached["kind"] == "video":
        return InlineQueryResultCachedVideo(rid, cached["file_id"], title=target.title,
                                            description=caption or target.description, caption=caption[:1000] or None)
    if cached["kind"] == "audio":
        return InlineQueryResultCachedAudio(rid, cached["file_id"])
    if cached["kind"] == "animation":
        return InlineQueryResultCachedMpeg4Gif(rid, cached["file_id"], title=target.title,
                                               caption=caption[:1000] or None)
    return InlineQueryResultCachedDocument(rid, title=target.title, document_file_id=cached["file_id"],
                                           description=caption or target.description, caption=caption[:1000] or None)


def setup(app, bot_name: str, *, parse, produce, hint: str, loading: str, user_error=None) -> None:
    """
    parse(query) -> Target | None.
    produce(context, user_id, target) -> (kind, file_id, caption, (chat_id, message_id)): faylı
        hazırlayıb istifadəçinin şəxsi söhbətinə göndərir və file_id qaytarır; sonuncu element —
        inline mesaj dəyişdiriləndən sonra silinəcək şəxsi kopya.
    hint — boş sorğuda göstərilən düymə mətni; loading — "⏳ Downloading the video" kimi.
    user_error(exc) -> istifadəçiyə göstəriləcək mətn və ya None (məs: Instagram bloku).
    """

    async def on_query(update, context):  # noqa: ANN001
        q = update.inline_query
        uid = q.from_user.id
        username = context.bot.username
        if is_blocked(uid):
            await q.answer([], cache_time=60, is_personal=True)
            return
        target = parse(q.query or "")
        if not target:
            await q.answer([], cache_time=5, is_personal=True,
                           button=InlineQueryResultsButton(text=hint, start_parameter="inline"))
            return
        if not _started(bot_name, uid):
            await q.answer([], cache_time=5, is_personal=True,
                           button=InlineQueryResultsButton(text="▶️ Start the bot first (one time)",
                                                           start_parameter="inline"))
            return
        st = referral.status(bot_name, uid)
        if st["remaining"] == 0:
            await q.answer([InlineQueryResultArticle(
                _rid("x", target.key), title="⛔ You've reached today's limit",
                description="Invite friends to raise your limit. Tap to send your invite link",
                input_message_content=InputTextMessageContent(
                    f"🎁 @{username} — video, music and picture downloader. Join: "
                    f"{referral.link(username, uid)}"),
            )], cache_time=5, is_personal=True)
            return
        cached = cache_get(bot_name, target.key, target.max_age_hours)
        if cached:
            result = _cached_result(_rid("c", target.key), cached, target)
        else:
            result = InlineQueryResultArticle(
                _rid("d", target.key), title=target.title, description=target.description,
                input_message_content=InputTextMessageContent(f"{loading}...\n{target.description}"[:4000],
                                                              disable_web_page_preview=True),
                # Düymə olmasa Telegram inline_message_id vermir — mesajı sonra dəyişə bilmərik
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(f"⏳ @{username}",
                                                                         url=f"https://t.me/{username}")]]),
            )
        await q.answer([result], cache_time=5, is_personal=True)

    async def _edit_text(context, imid, text, button=None):
        try:
            await context.bot.edit_message_text(
                text[:4000], inline_message_id=imid, disable_web_page_preview=True,
                reply_markup=InlineKeyboardMarkup([[button]]) if button else None)
        except Exception:  # noqa: BLE001
            pass

    async def on_chosen(update, context):  # noqa: ANN001
        res = update.chosen_inline_result
        uid = res.from_user.id
        rid = res.result_id or ""
        if rid.startswith("x"):
            return
        target = parse(res.query or "")
        if not target:
            return
        if rid.startswith("c"):  # keşdən dərhal göndərildi — yalnız say
            referral.try_use(bot_name, uid)
            return
        imid = res.inline_message_id
        if not imid:
            return
        username = context.bot.username
        if not referral.try_use(bot_name, uid):
            await _edit_text(context, imid, referral.limit_text(bot_name, uid, username))
            return
        start_btn = InlineKeyboardButton("▶️ Start the bot", url=f"https://t.me/{username}?start=inline")
        private = None
        try:
            try:
                await context.bot.send_chat_action(uid, "typing")
            except Forbidden:
                referral.refund(bot_name, uid)
                await _edit_text(context, imid, f"🤖 Start @{username} first (one time), "
                                                "then try again.", start_btn)
                return
            cached = cache_get(bot_name, target.key, target.max_age_hours)
            if cached:
                kind, file_id, caption = cached["kind"], cached["file_id"], cached.get("title")
            else:
                kind, file_id, caption, private = await produce(context, uid, target)
                cache_put(bot_name, target.key, kind, file_id, caption)
            if not file_id:
                raise ValueError("Telegram didn't accept the file.")
            media_cls = {"video": InputMediaVideo, "audio": InputMediaAudio,
                         "animation": InputMediaAnimation}.get(kind, InputMediaDocument)
            kwargs = {"supports_streaming": True} if kind == "video" else {}
            try:
                await context.bot.edit_message_media(
                    media_cls(file_id, caption=(caption or "")[:1000] or None, **kwargs), inline_message_id=imid)
            except BadRequest as exc:
                if "not modified" in str(exc).lower():
                    return
                # Bəzi müştərilər mətni mediaya çevirməyə icazə vermir — fayl botdakı söhbətdə qalır
                logger.warning("Inline mesaj mediaya çevrilmədi: %s", exc)
                private = None
                await _edit_text(context, imid, f"✅ Ready — the file was sent in the @{username} chat.",
                                 InlineKeyboardButton("📥 Open", url=f"https://t.me/{username}"))
                return
            if private:
                try:
                    await context.bot.delete_message(*private)
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            referral.refund(bot_name, uid)
            logger.exception("Inline xətası")
            message = report_error(bot_name, update, f"Inline: {res.query}", exc)
            nice = (user_error(exc) if user_error else None) or _nice(bot_name, exc, message)
            await _edit_text(context, imid, f"❌ {nice[:300]}")

    app.add_handler(InlineQueryHandler(on_query))
    app.add_handler(ChosenInlineResultHandler(on_chosen))


def _nice(bot_name: str, exc: Exception, message: str) -> str:
    from shared.ytdlp import explain

    nice = explain(bot_name, message)
    if nice:
        return nice
    msg = getattr(exc, "user_message", None)
    return msg or f"Failed: {message}"

