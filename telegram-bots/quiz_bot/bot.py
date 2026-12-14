"""
🎓 Magistr Test Botu
--------------------
• 📝 Tam magistr testi — DİM formatı: Məntiq + İnformatika + İngilis dili, taymerlə, nəticə sonda
• 📚 Fənn üzrə test — 10/20/30/50 sual, 🎯 məşq (cavab dərhal) və ya ⏱ imtahan rejimi
• 🔁 Səhvlərim — səhv cavab verdiyin sualları yenidən işlə
• 📊 Nəticələrim — keçmiş testlər, fənlər üzrə faiz

Suallar PDF test banklarından götürülür. PDF-i web paneldən (Testlər) və ya botun özünə
göndərmək olar — botda yalnız adminlər (paneldə təyin olunur) yükləyə bilər.

İşə salmaq:
    export QUIZ_BOT_TOKEN="BotFather-dan alınan token"
    python -m quiz_bot.bot
"""

import asyncio
import html
import io
import logging
import math
import os
import random
import re
import time

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    InputMediaPhoto,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from shared import referral
from shared.db import get_config, log_error, make_error_handler, make_logger, report_error, run_bot
from shared.outgoing import build_application
from quiz_bot import parser, review, store

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
# httpx hər sorğunun URL-ini yazır, URL-də isə bot token-i var — loga düşməsin
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("quiz_bot")

BOT_NAME = "quiz_bot"
LETTERS = store.LETTERS
TICK_SECONDS = 20
MAX_PDF_BYTES = 20 * 1024 * 1024    # Telegram botları bundan böyük faylı yükləyə bilmir
COUNT_OPTIONS = (10, 20, 30, 50)
MSG_LIMIT = 3900

B_FULL = "📝 Tam magistr testi"
B_SUBJECT = "📚 Fənn üzrə test"
B_MISTAKES = "🔁 Səhvlərim"
B_STATS = "📊 Nəticələrim"
B_HELP = "ℹ️ Kömək"
MAIN_KB = ReplyKeyboardMarkup([[B_FULL], [B_SUBJECT, B_MISTAKES], [B_STATS, B_HELP]],
                              resize_keyboard=True, is_persistent=True)

# Variantlar qarışdırılır; amma "A və B", "hamısı" kimi variantlar varsa sıra saxlanılır
_POSITIONAL = re.compile(
    r"\b[A-E]\s*(?:və|,|and|və ya|or)\s*[A-E]\b|hamısı|heç biri|all of the above|none of the above|both",
    re.I,
)


def _token():
    """Token-i əvvəlcə env dəyişənindən, sonra web panel bazasından götürür."""
    return os.environ.get("QUIZ_BOT_TOKEN") or get_config("quiz_bot_token")


def is_admin(user_id: int) -> bool:
    env = {int(x) for x in re.findall(r"\d+", os.environ.get("QUIZ_ADMINS", ""))}
    return user_id in env or user_id in store.admins()


# ---------------------------------------------------------------------------
# Köməkçilər
# ---------------------------------------------------------------------------
esc = html.escape


def subjects_map() -> dict:
    return {s["key"]: s for s in store.subjects()}


def duration(seconds) -> str:
    seconds = max(0, int(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def percent(a, b) -> int:
    return round(100 * a / b) if b else 0


def normalize_open(text) -> str:
    text = str(text or "").replace("I", "ı").replace("İ", "i").lower()
    return re.sub(r"\s+", "", text).replace(",", ".").rstrip(".")


_MULTI = re.compile(r"^\s*\d(?:\s*[,; ]\s*\d)+\s*$")          # "1, 3, 5" — bir neçə seçim
_PAIR = re.compile(r"(\d)\s*[-–—:.)]?\s*([a-eа-е])", re.I)     # "1-c, 2-b" — uyğunluq


def open_kind(correct_text: str) -> str:
    text = correct_text or ""
    if len(_PAIR.findall(text)) >= 2:
        return "pairs"
    if _MULTI.match(text):
        return "multi"
    return "value"


def is_correct(q: dict, answer) -> bool:
    if answer is None:
        return False
    if q["options"]:
        return answer == q["correct"]
    correct = q["correct_text"] or ""
    kind = open_kind(correct)
    if kind == "pairs":  # sıra və ayırıcılar fərq etmir: "1c 2b" = "2-b, 1-c"
        norm = lambda t: {(d, c.lower().translate(str.maketrans("аbсdе", "abcde"))) for d, c in _PAIR.findall(str(t))}
        return norm(answer) == norm(correct)
    if kind == "multi":  # "135" = "1, 3, 5" = "5 3 1"
        return set(re.findall(r"\d", str(answer))) == set(re.findall(r"\d", correct))
    a, b = normalize_open(answer), normalize_open(correct)
    if a == b:
        return True
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9)
    except ValueError:
        return False


def open_hint(q: dict) -> str:
    kind = open_kind(q.get("correct_text"))
    if kind == "pairs":
        return "✍️ <i>Cavabı yaz, məs: 1c 2a 3b</i>"
    if kind == "multi":
        return "✍️ <i>Düzgün nömrələri yaz, məs: 135</i>"
    return "✍️ <i>Cavabı mesaj kimi yaz (rəqəm və ya söz).</i>"


def make_order(q: dict) -> list:
    order = list(range(len(q["options"])))
    # Şəkilli sualda hərflər şəklin içindədir — sıra dəyişdirilə bilməz
    if not q.get("image") and not any(_POSITIONAL.search(o) for o in q["options"]):
        random.shuffle(order)
    return order


def shown_letter(session: dict, pos: int, original_index) -> str:
    order = session["orders"][pos]
    return LETTERS[order.index(original_index)] if original_index in order else "?"


def minutes_for(count: int) -> int:
    """İmtahan vaxtı — tam test (100 sual / 180 dəq) nisbətində."""
    full = sum(s["exam_count"] for s in store.subjects()) or 100
    return max(5, math.ceil(store.exam_minutes() * count / full))


# ---------------------------------------------------------------------------
# Sualın görünüşü
# ---------------------------------------------------------------------------
def question_view(session: dict, qmap: dict = None):
    """(mətn, düymələr) — cari sual, imtahanda bitirmə ekranı və ya məşqdə cavab."""
    total = len(session["qids"])
    pos = session["pos"]
    sid = session["id"]
    exam = session["mode"] == "exam"
    answers = session["answers"]

    if pos >= total:  # imtahan: bütün suallar göstərildi
        done = sum(a is not None for a in answers)
        text = (f"📋 <b>Bütün suallar göstərildi</b>\n\n"
                f"✍️ Cavablandırılıb: {done}/{total}\n⏭ Cavabsız: {total - done}")
        if session["deadline"]:
            text += f"\n⏱ Qalan vaxt: {duration(session['deadline'] - time.time())}"
        rows = []
        if done < total:
            rows.append([InlineKeyboardButton("↩️ Cavabsızlara qayıt", callback_data=f"un:{sid}")])
        rows.append([InlineKeyboardButton("⬅️ Sonuncu suala qayıt", callback_data=f"pv:{sid}")])
        rows.append([InlineKeyboardButton("🏁 Bitir və nəticəni gör", callback_data=f"fy:{sid}")])
        return text, InlineKeyboardMarkup(rows)

    qmap = qmap or store.questions_by_ids([session["qids"][pos]])
    q = qmap.get(session["qids"][pos])
    if q is None:  # sual paneldən silinib
        return ("⚠️ Bu sual silinib. Növbətiyə keç.",
                InlineKeyboardMarkup([[InlineKeyboardButton("⏭ Növbəti", callback_data=f"sk:{sid}")]]))
    subj = subjects_map().get(q["subject"], {})
    head = f"<b>{'⏱' if exam else '🎯'} Sual {pos + 1}/{total}</b> · {subj.get('emoji', '📘')} {esc(subj.get('name', q['subject']))}"
    if exam and session["deadline"]:
        head += f" · ⏳ {duration(session['deadline'] - time.time())}"

    order = session["orders"][pos]
    answer = answers[pos]
    lines = [head, ""]
    if q.get("image") and store.image_path(q):
        # Sual şəkildədir (skan PDF); bölmənin ortaq şərti də şəklin üstündədir (OCR mətni təkrar göstərilmir)
        lines.append("👆 Cavabı seç" if q["options"] else open_hint(q))
    else:
        body = esc(q["text"])
        opts = "\n".join(f"<b>{LETTERS[i]})</b> {esc(q['options'][o])}" for i, o in enumerate(order))
        room = MSG_LIMIT - len(head) - len(body) - len(opts) - 300
        if q.get("passage") and room > 200:
            passage = q["passage"] if len(q["passage"]) <= room else q["passage"][:room] + " …"
            lines += [f"<i>{esc(passage)}</i>", ""]
        lines.append(body)
        lines += ["", opts] if q["options"] else ["", open_hint(q)]

    rows = []
    if not exam and answer is not None:  # məşq: cavab göstərilir
        ok = is_correct(q, answer)
        if q["options"]:
            right = shown_letter(session, pos, q["correct"])
            if not q.get("image"):
                right += f") {esc(q['options'][q['correct']])}"
            mine = shown_letter(session, pos, answer)
            lines += ["", "✅ <b>Düzdür!</b>" if ok else f"❌ <b>Səhv</b> (sən: {mine})\n✅ Düzgün cavab: <b>{right}</b>"]
        else:
            lines += ["", f"Sənin cavabın: {esc(str(answer))}",
                      "✅ <b>Düzdür!</b>" if ok else f"❌ <b>Səhv.</b> Düzgün cavab: <b>{esc(q['correct_text'])}</b>"]
        last = pos + 1 >= total
        rows.append([InlineKeyboardButton("🏁 Nəticəni gör" if last else "➡️ Növbəti", callback_data=f"nx:{sid}")])
        if not last:
            rows.append([InlineKeyboardButton("⏹ Bitir", callback_data=f"fn:{sid}")])
        return "\n".join(lines), InlineKeyboardMarkup(rows)

    if exam and answer is not None:
        chosen = shown_letter(session, pos, answer) if q["options"] else esc(str(answer))
        lines += ["", f"✔️ Seçdiyin: <b>{chosen}</b> (dəyişmək olar)"]
    if q["options"]:
        rows.append([
            InlineKeyboardButton(f"• {LETTERS[i]} •" if exam and answer == o else LETTERS[i],
                                 callback_data=f"a:{sid}:{pos}:{i}")
            for i, o in enumerate(order)
        ])
    nav = []
    if exam and pos > 0:
        nav.append(InlineKeyboardButton("⬅️", callback_data=f"pv:{sid}"))
    nav.append(InlineKeyboardButton("⏭ Keç", callback_data=f"sk:{sid}"))
    nav.append(InlineKeyboardButton("⏹ Bitir", callback_data=f"fn:{sid}"))
    rows.append(nav)
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def current_image(session: dict):
    """Cari sual şəkillidirsə — sual (dict), yoxsa None."""
    if session["pos"] >= len(session["qids"]):
        return None
    q = store.question(session["qids"][session["pos"]])
    return q if q and q.get("image") and store.image_path(q) else None


def _photo(q: dict):
    return q["tg_file_id"] or open(store.image_path(q), "rb")


def _remember_file_id(q: dict, msg) -> None:
    photos = getattr(msg, "photo", None)
    if photos and not q.get("tg_file_id"):
        store.set_file_id(q["id"], photos[-1].file_id)


async def send_new(bot, session: dict, text=None, markup=None) -> None:
    """Testin cari halını YENİ mesajla göndərir (şəkil və ya mətn)."""
    q = current_image(session) if text is None else None
    if text is None:
        text, markup = question_view(session)
    if q:
        try:
            msg = await bot.send_photo(session["chat_id"], _photo(q), caption=text, parse_mode=ParseMode.HTML,
                                       reply_markup=markup)
        except BadRequest:  # köhnəlmiş file_id — faylı yenidən yüklə
            store.set_file_id(q["id"], None)
            msg = await bot.send_photo(session["chat_id"], open(store.image_path(q), "rb"), caption=text,
                                       parse_mode=ParseMode.HTML, reply_markup=markup)
        _remember_file_id(q, msg)
    else:
        msg = await bot.send_message(session["chat_id"], text, parse_mode=ParseMode.HTML, reply_markup=markup)
    store.update_session(session["id"], message_id=msg.message_id, msg_photo=1 if q else 0)


async def show(bot, session: dict, text=None, markup=None) -> None:
    """
    Testin mesajını yeniləyir (yeni mesaj atmır — söhbət təmiz qalır).
    Şəkil ↔ mətn keçidində Telegram mesajın növünü dəyişə bilmir — köhnəsi silinib yenisi göndərilir.
    """
    note = text is not None
    q = None if note else current_image(session)
    if not note:
        text, markup = question_view(session)
    was_photo = bool(session.get("msg_photo"))
    ids = {"chat_id": session["chat_id"], "message_id": session["message_id"]}
    try:
        if q and was_photo:
            msg = await bot.edit_message_media(
                InputMediaPhoto(_photo(q), caption=text, parse_mode=ParseMode.HTML), reply_markup=markup, **ids)
            _remember_file_id(q, msg)
            return
        if was_photo and note:
            await bot.edit_message_caption(caption=text, parse_mode=ParseMode.HTML, reply_markup=markup, **ids)
            return
        if not q and not was_photo:
            await bot.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup, **ids)
            return
    except BadRequest as exc:
        if "not modified" in str(exc).lower():
            return
    # növ dəyişdi və ya köhnə mesaj tapılmadı
    try:
        await bot.delete_message(**ids)
    except Exception:  # noqa: BLE001
        pass
    await send_new(bot, session, text if note else None, markup if note else None)


# ---------------------------------------------------------------------------
# Testin başlanması və bitməsi
# ---------------------------------------------------------------------------
async def start_session(bot, chat_id, user_id, mode, kind, subject_key, qids, minutes=None, topic_id=None) -> None:
    # Gündəlik test limiti (referal ilə artır); adminlər limitsizdir
    if not referral.try_use(BOT_NAME, user_id, exempt=is_admin(user_id)):
        await bot.send_message(chat_id, referral.limit_text(BOT_NAME, user_id, bot.username),
                               disable_web_page_preview=True, reply_markup=MAIN_KB)
        return
    qmap = store.questions_by_ids(qids)
    qids = [q for q in qids if q in qmap]
    orders = [make_order(qmap[q]) for q in qids]
    session = store.create_session(user_id, mode, kind, subject_key, qids, orders,
                                   minutes if mode == "exam" else None, topic_id)
    session = store.update_session(session["id"], chat_id=chat_id)
    await send_new(bot, session)


def result_text(session: dict, qmap: dict, reason: str = None) -> str:
    subjects = subjects_map()
    total = len(session["qids"])
    correct = wrong = 0
    per = {}
    for qid, ans in zip(session["qids"], session["answers"]):
        q = qmap.get(qid)
        if not q:
            continue
        stat = per.setdefault(q["subject"], [0, 0])
        stat[1] += 1
        if ans is None:
            continue
        if is_correct(q, ans):
            correct += 1
            stat[0] += 1
        else:
            wrong += 1
    blank = total - correct - wrong
    pct = percent(correct, total)
    title = {"full": "📝 Tam magistr testi", "mistakes": "🔁 Səhvlər üzrə təkrar"}.get(
        session["kind"], f"📚 {esc(subjects.get(session['subject'], {}).get('name', 'Fənn'))} testi")
    topic = store.topic(session.get("topic_id"))
    if topic and session["kind"] == "subject":
        title += f" · 🗂 {esc(topic['name'])}"
    lines = [
        "⏱ <b>Vaxt bitdi!</b>" if reason == "time" else "🏁 <b>Test bitdi!</b>",
        f"{title} · {'⏱ imtahan' if session['mode'] == 'exam' else '🎯 məşq'}",
        "",
        f"✅ Düz: <b>{correct}</b>   ❌ Səhv: <b>{wrong}</b>   ⏭ Boş: <b>{blank}</b>",
        f"📈 Nəticə: <b>{correct}/{total} ({pct}%)</b>",
    ]
    if len(per) > 1 or session["kind"] == "full":
        lines.append("━━━━━━━━━━━━")
        order = [k for k in subjects if k in per] + [k for k in per if k not in subjects]
        for key in order:
            ok, n = per[key]
            s = subjects.get(key, {})
            lines.append(f"{s.get('emoji', '📘')} {esc(s.get('name', key))}: {ok}/{n} ({percent(ok, n)}%)")
        lines.append("━━━━━━━━━━━━")
    lines.append(f"⏱ Sərf olunan vaxt: {duration(time.time() - session['started'])}")
    lines.append("")
    lines.append("🏆 Əla nəticə!" if pct >= 85 else "👍 Yaxşıdır, davam et!" if pct >= 60
                 else "💪 Səhvlərini təkrar et — növbəti dəfə daha yaxşı olacaq!")
    return "\n".join(lines)


async def finish(bot, session: dict, reason: str = None) -> None:
    session = store.get_session(session["id"])
    if session["finished"]:
        return
    qmap = store.questions_by_ids(session["qids"])
    correct = sum(is_correct(qmap[q], a) for q, a in zip(session["qids"], session["answers"]) if q in qmap)
    store.update_session(session["id"], finished=time.time(), correct=correct)
    if session["mode"] == "exam":  # məşqdə cavablar dərhal yazılır
        for qid, ans in zip(session["qids"], session["answers"]):
            if ans is not None and qid in qmap:
                store.record_answer(session["user_id"], qid, is_correct(qmap[qid], ans))
    note = "⏱ Vaxt bitdi — test avtomatik bitirildi." if reason == "time" else "🏁 Test bitdi."
    await show(bot, session, note, None)

    wrong = sum(1 for q, a in zip(session["qids"], session["answers"]) if q in qmap and not is_correct(qmap[q], a))
    rows = []
    if wrong:
        rows.append([InlineKeyboardButton("🔍 Səhvlərə bax", callback_data=f"rv:{session['id']}")])
        rows.append([InlineKeyboardButton("🔁 Səhvləri təkrar et", callback_data="mk")])
    rows.append([InlineKeyboardButton("📝 Yeni test", callback_data="new")])
    await bot.send_message(session["chat_id"], result_text(session, qmap, reason), parse_mode=ParseMode.HTML,
                           reply_markup=InlineKeyboardMarkup(rows))


def review_items(session: dict, qmap: dict = None) -> list:
    """Səhv və cavabsız suallar — icmal kartları üçün (sual, sənin cavabın, düzgün cavab)."""
    qmap = qmap or store.questions_by_ids(session["qids"])
    subjects = subjects_map()
    items = []
    for pos, (qid, ans) in enumerate(zip(session["qids"], session["answers"])):
        q = qmap.get(qid)
        if not q or is_correct(q, ans):
            continue
        item = {"pos": pos, "num": pos + 1, "status": "blank" if ans is None else "wrong",
                "subject": subjects.get(q["subject"], {}).get("name") if session["kind"] == "full" else None,
                "instruction": q.get("instruction"), "passage": q.get("passage"), "text": q["text"]}
        if q.get("image"):
            path = store.image_path(q)
            item["image"] = open(path, "rb").read() if path else None
        if q["options"]:
            order = session["orders"][pos] if pos < len(session["orders"]) else list(range(len(q["options"])))
            item["options"] = [(shown_letter(session, pos, o), q["options"][o]) for o in order]
            item["mine"] = shown_letter(session, pos, ans) if ans is not None else None
            item["right"] = shown_letter(session, pos, q["correct"])
            if item.get("image"):  # hərflər şəklin içindədir
                item["options"] = []
        else:
            item["mine"] = str(ans) if ans is not None else None
            item["right"] = q["correct_text"] or "—"
        items.append(item)
    return items


def review_title(session: dict) -> str:
    subjects = subjects_map()
    title = {"full": "Tam magistr testi", "mistakes": "Səhvlər üzrə təkrar"}.get(
        session["kind"], f"{subjects.get(session['subject'], {}).get('name', 'Fənn')} testi")
    topic = store.topic(session.get("topic_id"))
    return f"{title} · {topic['name']}" if topic and session["kind"] == "subject" else title


async def send_review(bot, chat_id: int, session: dict) -> None:
    """
    Səhv və cavabsız suallar: PDF (hər sual PDF-dəki kimi şəkil, sənin cavabın qırmızı, düzgün yaşıl)
    + Telegram-da bir-bir baxmaq üçün düymə.
    """
    items = review_items(session)
    if not items:
        await bot.send_message(chat_id, "🎉 Səhvin yoxdur!")
        return
    wrong = sum(i["status"] == "wrong" for i in items)
    blank = len(items) - wrong
    title = review_title(session)
    when = time.strftime("%d.%m.%Y", time.localtime(session.get("finished") or time.time()))
    data = await asyncio.to_thread(
        review.pdf, items, f"Səhvlərim: {title}",
        f"{when} · səhv: {wrong} · boş: {blank} · nəticə: {session.get('correct') or 0}/{len(session['qids'])}")
    await bot.send_document(
        chat_id, InputFile(io.BytesIO(data), filename=f"sehvler_{session['id']}.pdf"),
        caption=f"🔍 <b>Səhv və boş suallar ({len(items)})</b>\n"
                f"Hər sual kitabdakı kimi: <b>qırmızı</b> — sənin cavabın, <b>yaşıl</b> — düzgün cavab.",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👁 Telegram-da bir-bir bax",
                                                                 callback_data=f"rw:{session['id']}:0:n")]]),
    )


async def show_review_card(update: Update, session: dict, index: int, new: bool) -> None:
    """Səhvləri bir-bir: eyni mesaj ◀️ ▶️ ilə dəyişir."""
    query = update.callback_query
    items = review_items(session)
    if not items:
        await query.answer("Səhv yoxdur 🎉")
        return
    index %= len(items)
    item = items[index]
    png = await asyncio.to_thread(review.card_png, item)
    caption = (f"{'❌' if item['status'] == 'wrong' else '⏭'} <b>Sual {item['num']}</b> · {index + 1}/{len(items)}\n"
               f"Sənin cavabın: {esc(item['mine'] or '—')} · ✅ Düzgün: <b>{esc(item['right'])}</b>")
    sid = session["id"]
    nav = [InlineKeyboardButton("◀️", callback_data=f"rw:{sid}:{index - 1}"),
           InlineKeyboardButton(f"{index + 1}/{len(items)}", callback_data="noop"),
           InlineKeyboardButton("▶️", callback_data=f"rw:{sid}:{index + 1}")]
    markup = InlineKeyboardMarkup([nav] if len(items) > 1 else [])
    await query.answer()
    if new:
        await update.effective_chat.send_photo(InputFile(io.BytesIO(png), filename="sual.png"), caption=caption,
                                               parse_mode=ParseMode.HTML, reply_markup=markup)
        return
    try:
        await query.edit_message_media(
            InputMediaPhoto(InputFile(io.BytesIO(png), filename="sual.png"), caption=caption, parse_mode=ParseMode.HTML),
            reply_markup=markup)
    except BadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


# ---------------------------------------------------------------------------
# Menyular
# ---------------------------------------------------------------------------
async def guard_active(update: Update) -> bool:
    """Yarımçıq test varsa, davam etməyi təklif edir. True — yeni test başlamasın."""
    session = store.active_session(update.effective_user.id)
    if not session:
        return False
    pos = min(session["pos"] + 1, len(session["qids"]))
    await update.effective_message.reply_text(
        f"⏸ Yarımçıq testin var (sual {pos}/{len(session['qids'])}). Əvvəlcə onu davam etdir və ya bitir.",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("▶️ Davam et", callback_data=f"res:{session['id']}"),
            InlineKeyboardButton("🏁 Bitir", callback_data=f"fy:{session['id']}"),
        ]]),
    )
    return True


def bank_summary() -> str:
    parts = [f"{s['emoji']} {s['name']}: {s['ready']}" for s in store.subjects() if s["ready"]]
    return ("📚 Bazada: " + " · ".join(parts)) if parts else "📚 Bazada hələ sual yoxdur."


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = esc(update.effective_user.first_name or "")
    await update.message.reply_text(
        f"🎓 Salam, {name}! Mən magistratura imtahanına hazırlıq botuyam.\n\n"
        f"{B_FULL} — əsl imtahan kimi: Məntiq, İnformatika, İngilis dili, taymerlə\n"
        f"{B_SUBJECT} — istədiyin fəndən 10–50 sual, məşq və ya imtahan rejimində\n"
        f"{B_MISTAKES} — səhv etdiyin sualları yenidən işlə\n"
        f"{B_STATS} — irəliləyişin\n\n{bank_summary()}" + referral.welcome_line(BOT_NAME),
        reply_markup=MAIN_KB,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "ℹ️ <b>Necə işləyir</b>\n\n"
        "⏱ <b>İmtahan rejimi</b> — cavablar sonda göstərilir, sualı keçib sonra qayıda və cavabı dəyişə "
        "bilərsən. Vaxt bitəndə test özü bitir.\n"
        "🎯 <b>Məşq rejimi</b> — hər cavabdan sonra düz/səhv və düzgün cavab dərhal görünür.\n"
        "✍️ Açıq tipli suallarda cavabı mesaj kimi yaz.\n"
        "🔀 Variantların yeri hər testdə qarışdırılır — əzbər yox, bilik lazımdır 🙂\n\n"
        "Əmrlər: /test — tam test · /fenn — fənn üzrə · /sehvler · /netice · /stop — testi bitir · "
        "/referal — dost dəvət et, gündəlik test limitin artsın"
    )
    if is_admin(update.effective_user.id):
        text += ("\n\n👑 <b>Admin:</b> test bankı PDF-ini bu söhbətə göndər — fənni seçəcəksən, "
                 "suallar avtomatik çıxarılıb bazaya əlavə olunacaq. Problemli sualları paneldə (Testlər) düzəlt.")
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=MAIN_KB)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"🆔 Sənin Telegram ID-n: <code>{update.effective_user.id}</code>\n"
        "Admin olmaq üçün bu rəqəmi paneldə Testlər → Adminlər bölməsinə yaz.",
        parse_mode=ParseMode.HTML,
    )


async def cmd_full(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await guard_active(update):
        return
    lines, total = [], 0
    for s in store.subjects():
        if not s["exam_count"]:
            continue
        n = min(s["exam_count"], s["ready"])
        total += n
        short = f" (bazada cəmi {s['ready']})" if s["ready"] < s["exam_count"] else ""
        lines.append(f"{s['emoji']} {esc(s['name'])} — {n} sual{short}")
    if not total:
        await update.effective_message.reply_text("Hələ sual yüklənməyib. Admin test bankını əlavə edəndən sonra yoxla.")
        return
    await update.effective_message.reply_text(
        "📝 <b>Tam magistr testi</b>\n\n" + "\n".join(lines) +
        f"\n━━━━━━━━━━━━\nCəmi <b>{total} sual</b> · ⏱ <b>{minutes_for(total)} dəqiqə</b>\n\n"
        "Cavablar və nəticə sonda göstərilir. Sualı keçib sonra qayıda bilərsən. Uğurlar! 🍀",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("▶️ Başla", callback_data="full")]]),
    )


async def cmd_subject(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await guard_active(update):
        return
    rows = [[InlineKeyboardButton(f"{s['emoji']} {s['name']} ({s['ready']} sual)", callback_data=f"s:{s['key']}")]
            for s in store.subjects() if s["ready"]]
    if not rows:
        await update.effective_message.reply_text("Hələ sual yüklənməyib.")
        return
    await update.effective_message.reply_text("📚 Fənni seç:", reply_markup=InlineKeyboardMarkup(rows))


async def cmd_mistakes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await guard_active(update):
        return
    uid = update.effective_user.id
    ids = store.mistakes(uid)
    if not ids:
        await update.effective_message.reply_text("🎉 Təkrar ediləcək səhvin yoxdur! Yeni test işlə.", reply_markup=MAIN_KB)
        return
    await start_session(context.bot, update.effective_chat.id, uid, "practice", "mistakes", None, ids)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    stats = store.user_stats(update.effective_user.id)
    sessions = stats["sessions"]
    if not sessions and not stats["per_subject"]:
        await update.message.reply_text("Hələ test işləməmisən. 📝 Başlayaq?", reply_markup=MAIN_KB)
        return
    subjects = subjects_map()
    lines = ["📊 <b>Nəticələrin</b>", ""]
    if sessions:
        pcts = [percent(s["correct"] or 0, s["total"]) for s in sessions]
        lines.append(f"📝 Test sayı: <b>{len(sessions)}</b> · orta: <b>{round(sum(pcts) / len(pcts))}%</b> · "
                     f"ən yaxşı: <b>{max(pcts)}%</b>")
    if stats["per_subject"]:
        lines += ["", "<b>Fənlər üzrə (bütün cavablar):</b>"]
        for row in stats["per_subject"]:
            s = subjects.get(row["subject"], {})
            lines.append(f"{s.get('emoji', '📘')} {esc(s.get('name', row['subject']))}: "
                         f"{row['correct']}/{row['answered']} ({percent(row['correct'], row['answered'])}%)")
    if sessions:
        lines += ["", "<b>Son testlər:</b>"]
        for s in sessions[:5]:
            title = {"full": "Tam test", "mistakes": "Səhvlər"}.get(
                s["kind"], subjects.get(s["subject"], {}).get("name", "Fənn"))
            lines.append(f"• {esc(title)}: {s['correct']}/{s['total']} ({percent(s['correct'] or 0, s['total'])}%)")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=MAIN_KB)


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    session = store.active_session(update.effective_user.id)
    if not session:
        await update.message.reply_text("Aktiv test yoxdur.", reply_markup=MAIN_KB)
        return
    await finish(context.bot, session)


# ---------------------------------------------------------------------------
# Mətn: menyu düymələri və açıq tipli cavablar
# ---------------------------------------------------------------------------
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()
    routes = {B_FULL: cmd_full, B_SUBJECT: cmd_subject, B_MISTAKES: cmd_mistakes, B_STATS: cmd_stats, B_HELP: cmd_help}
    if text in routes:
        await routes[text](update, context)
        return

    session = store.active_session(update.effective_user.id)
    if session and session["pos"] < len(session["qids"]):
        q = store.question(session["qids"][session["pos"]])
        if q and not q["options"]:
            await answer(context.bot, session, text)
            try:  # söhbət təmiz qalsın — cavab test mesajında görünür
                await update.message.delete()
            except Exception:  # noqa: BLE001
                pass
            return
        await update.message.reply_text("👆 Cavabı testin altındakı düymələrlə seç.")
        return
    await update.message.reply_text("Aşağıdakı menyudan seç 👇", reply_markup=MAIN_KB)


async def answer(bot, session: dict, value) -> None:
    """Cari suala cavab (variantın orijinal indeksi və ya açıq cavab mətni)."""
    pos = session["pos"]
    answers = list(session["answers"])
    if session["mode"] == "practice":
        if answers[pos] is not None:
            return
        answers[pos] = value
        q = store.question(session["qids"][pos])
        if q:
            store.record_answer(session["user_id"], q["id"], is_correct(q, value))
        session = store.update_session(session["id"], answers=answers)
    else:
        answers[pos] = value
        session = store.update_session(session["id"], answers=answers, pos=pos + 1)
    await show(bot, session)


# ---------------------------------------------------------------------------
# Inline düymələr
# ---------------------------------------------------------------------------
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    uid = query.from_user.id
    bot = context.bot
    parts = (query.data or "").split(":")
    action = parts[0]

    # --- yeni test seçimi ---
    if action in ("full", "new", "mk") or action in ("s", "t", "n", "m"):
        await query.answer()
        if action == "new":
            await bot.send_message(query.message.chat_id, "Hansı testi işləyək? 👇", reply_markup=MAIN_KB)
            return
        if store.active_session(uid):
            await guard_active(update)
            return
        if action == "mk":
            ids = store.mistakes(uid)
            if not ids:
                await bot.send_message(query.message.chat_id, "🎉 Təkrar ediləcək səhvin yoxdur!")
                return
            await start_session(bot, query.message.chat_id, uid, "practice", "mistakes", None, ids)
            return
        if action == "full":
            qids = []
            for s in store.subjects():
                if s["exam_count"]:
                    qids += store.pick(uid, s["key"], s["exam_count"])
            if not qids:
                await bot.send_message(query.message.chat_id, "Hələ sual yoxdur.")
                return
            await query.edit_message_reply_markup(None)
            await start_session(bot, query.message.chat_id, uid, "exam", "full", None, qids, minutes_for(len(qids)))
            return
        subj = store.subject(parts[1])
        if not subj or not subj["ready"]:
            await bot.send_message(query.message.chat_id, "Bu fəndə hazır sual yoxdur.")
            return
        # Mövzu (kateqoriya): s -> (mövzular) -> t:fənn:mövzu -> n:fənn:say:mövzu -> m:fənn:say:rejim:mövzu
        at = {"t": 2, "n": 3, "m": 4}.get(action)
        topic_id = int(parts[at]) if at is not None and len(parts) > at and parts[at].isdigit() else 0
        topic = next((t for t in store.topics(subj["key"]) if t["id"] == topic_id), None) if topic_id else None
        if topic_id and not (topic and topic["ready"]):
            await bot.send_message(query.message.chat_id, "Bu mövzuda hazır sual yoxdur.")
            return
        ready = topic["ready"] if topic else subj["ready"]
        title = f"{subj['emoji']} {esc(subj['name'])}" + (f" · 🗂 {esc(topic['name'])}" if topic else "")
        if action == "s":
            with_questions = [t for t in store.topics(subj["key"]) if t["ready"]]
            if with_questions:
                rows = [[InlineKeyboardButton(f"📚 Bütün mövzular ({subj['ready']})", callback_data=f"t:{subj['key']}:0")]]
                rows += [[InlineKeyboardButton(f"🗂 {t['name']} ({t['ready']})", callback_data=f"t:{subj['key']}:{t['id']}")]
                         for t in with_questions]
                await query.edit_message_text(f"{title} — mövzunu seç:", parse_mode=ParseMode.HTML,
                                              reply_markup=InlineKeyboardMarkup(rows))
                return
            action = "t"
        if action == "t":
            counts = [c for c in COUNT_OPTIONS if c < ready]
            rows = [[InlineKeyboardButton(f"{c} sual", callback_data=f"n:{subj['key']}:{c}:{topic_id}") for c in counts[:4]]]
            rows.append([InlineKeyboardButton(f"Hamısı ({ready})" if ready <= 200 else "200 sual",
                                              callback_data=f"n:{subj['key']}:{min(ready, 200)}:{topic_id}")])
            await query.edit_message_text(f"{title} — neçə sual?", parse_mode=ParseMode.HTML,
                                          reply_markup=InlineKeyboardMarkup([r for r in rows if r]))
        elif action == "n":
            count = int(parts[2])
            await query.edit_message_text(
                f"{title} · {count} sual — rejimi seç:", parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🎯 Məşq — cavab dərhal görünür",
                                          callback_data=f"m:{subj['key']}:{count}:p:{topic_id}")],
                    [InlineKeyboardButton(f"⏱ İmtahan — {minutes_for(count)} dəq, nəticə sonda",
                                          callback_data=f"m:{subj['key']}:{count}:e:{topic_id}")],
                ]),
            )
        else:
            count, mode = int(parts[2]), "exam" if parts[3] == "e" else "practice"
            await query.edit_message_reply_markup(None)
            qids = store.pick(uid, subj["key"], count, topic_id)
            await start_session(bot, query.message.chat_id, uid, mode, "subject", subj["key"], qids,
                                minutes_for(len(qids)), topic_id)
        return

    # --- admin: PDF yükləmə ---
    if action in ("up", "ua"):
        await query.answer()
        await handle_upload_choice(update, context, parts)
        return

    # --- testin özü ---
    if len(parts) < 2 or not parts[1].isdigit():
        await query.answer()
        return
    session = store.get_session(int(parts[1]))
    if not session or session["user_id"] != uid:
        await query.answer("Bu test sənin deyil.", show_alert=True)
        return
    if action == "rv":
        await query.answer("📄 PDF hazırlanır…")
        await send_review(bot, query.message.chat_id, session)
        return
    if action == "rw":
        await show_review_card(update, session, int(parts[2]), new=parts[3:4] == ["n"])
        return
    if session["finished"]:
        await query.answer("Bu test artıq bitib.")
        return
    if session["deadline"] and time.time() >= session["deadline"]:
        await query.answer("⏱ Vaxt bitdi!")
        await finish(bot, session, "time")
        return
    await query.answer()
    total = len(session["qids"])
    pos = session["pos"]

    if action == "a":
        if int(parts[2]) != pos:  # köhnə mesajın düyməsi
            await show(bot, session)
            return
        order = session["orders"][pos]
        idx = int(parts[3])
        if 0 <= idx < len(order):
            await answer(bot, session, order[idx])
    elif action == "nx":
        if pos + 1 >= total:
            await finish(bot, session)
        else:
            await show(bot, store.update_session(session["id"], pos=pos + 1))
    elif action == "sk":
        if session["mode"] == "practice" and pos + 1 >= total:
            await finish(bot, session)
        else:
            await show(bot, store.update_session(session["id"], pos=min(pos + 1, total)))
    elif action == "pv":
        await show(bot, store.update_session(session["id"], pos=max(0, min(pos, total) - 1)))
    elif action == "un":
        blank = [i for i, a in enumerate(session["answers"]) if a is None]
        await show(bot, store.update_session(session["id"], pos=blank[0] if blank else total))
    elif action == "res":  # yarımçıq testə qayıdış — sual yeni mesajla (köhnəsi yuxarıda qala bilər)
        await send_new(bot, store.update_session(session["id"], chat_id=query.message.chat_id))
    elif action == "fn":
        if session["mode"] == "practice":
            await finish(bot, session)
            return
        blank = sum(a is None for a in session["answers"])
        await show(bot, session,
                   f"🏁 <b>Testi bitirmək istəyirsən?</b>\n\n⏭ Cavabsız: {blank}/{total}",
                   InlineKeyboardMarkup([[InlineKeyboardButton("🏁 Bəli, bitir", callback_data=f"fy:{session['id']}"),
                                          InlineKeyboardButton("↩️ Davam et", callback_data=f"bk:{session['id']}")]]))
    elif action == "bk":
        await show(bot, session)
    elif action == "fy":
        await finish(bot, session)


# ---------------------------------------------------------------------------
# Admin: PDF-dən sual yükləmə
# ---------------------------------------------------------------------------
async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    doc = update.message.document
    is_pdf = (doc.mime_type == "application/pdf") or (doc.file_name or "").lower().endswith(".pdf")
    if not is_pdf:
        await update.message.reply_text("Yalnız PDF test bankları qəbul olunur.")
        return
    if not is_admin(update.effective_user.id):
        await update.message.reply_text(
            "📄 Test PDF-lərini yalnız admin yükləyə bilər.\n(Adminsənsə: /id yaz və ID-ni paneldə Testlər bölməsinə əlavə et.)")
        return
    if doc.file_size and doc.file_size > MAX_PDF_BYTES:
        await update.message.reply_text("❌ Telegram botları 20 MB-dan böyük faylı yükləyə bilmir. Bu PDF-i web paneldən yüklə.")
        return
    # Səhifə aralığı PDF-in altyazısında: "120-150" — yalnız bu səhifələr oxunur
    m = re.search(r"\d+\s*[-–—]\s*\d*", update.message.caption or "")
    pages = re.sub(r"\s", "", m.group(0)) if m else None
    context.user_data["pdf"] = {"file_id": doc.file_id, "name": doc.file_name or "test.pdf", "pages": pages}
    rows = [[InlineKeyboardButton(f"{s['emoji']} {s['name']}", callback_data=f"up:{s['key']}")] for s in store.subjects()]
    where = f"səhifə {pages}" if pages else "bütün səhifələr (aralıq üçün PDF-in altına «120-150» yaz)"
    await update.message.reply_text(f"📄 «{doc.file_name}» · {where}\n\nHansı fənnə aiddir?",
                                    reply_markup=InlineKeyboardMarkup(rows))


async def handle_upload_choice(update: Update, context: ContextTypes.DEFAULT_TYPE, parts: list) -> None:
    query = update.callback_query
    if not is_admin(query.from_user.id):
        return
    pdf = context.user_data.get("pdf")
    if not pdf:
        await query.edit_message_text("PDF-i yenidən göndər.")
        return
    subj = store.subject(parts[1])
    if not subj:
        return
    if parts[0] == "up":
        await query.edit_message_text(
            f"📄 «{pdf['name']}» → {subj['emoji']} {subj['name']}\n\nDüzgün cavablar PDF-də necə göstərilib?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔎 Avtomatik tap (cavab açarı, «Cavab: C», * işarəsi)",
                                      callback_data=f"ua:{subj['key']}:auto")],
                [InlineKeyboardButton("🅰️ Düzgün cavab həmişə A variantıdır", callback_data=f"ua:{subj['key']}:a")],
            ]),
        )
        return
    context.user_data.pop("pdf", None)
    await query.edit_message_text(f"⏳ «{pdf['name']}» oxunur, suallar çıxarılır...")
    loop = asyncio.get_running_loop()
    last = {"t": 0.0}

    def progress(page, pages):  # OCR ayrı axında işləyir — mesajı 5 saniyədə bir yenilə
        if time.time() - last["t"] >= 5 or page == pages:
            last["t"] = time.time()
            asyncio.run_coroutine_threadsafe(_safe_edit(
                query, f"🔎 «{pdf['name']}» skan PDF-dir — OCR ilə oxunur: səhifə {page}/{pages}..."), loop)

    try:
        file = await context.bot.get_file(pdf["file_id"])
        data = bytes(await file.download_as_bytearray())
        try:
            page_range = parser.parse_page_range(pdf.get("pages"), parser.page_count(data))
        except ValueError as exc:
            await query.edit_message_text(f"❌ {exc}")
            return
        result = await asyncio.to_thread(parser.parse_pdf, data, parts[2] == "a", "auto",
                                         get_config("tesseract_cmd"), progress, page_range)
    except Exception as exc:  # noqa: BLE001
        message = report_error(BOT_NAME, update, f"PDF yükləmə ({pdf['name']})", exc)
        await query.edit_message_text(f"❌ PDF oxunmadı: {message[:300]}")
        return
    await query.edit_message_text(upload_report(pdf["name"], subj, result, data))


async def _safe_edit(query, text: str) -> None:
    try:
        await query.edit_message_text(text)
    except Exception:  # noqa: BLE001 — irəliləyiş mesajı vacib deyil
        pass


def upload_report(filename: str, subj: dict, result, data: bytes = None) -> str:
    if not result.questions:
        return f"❌ «{filename}»: sual tapılmadı.\n" + "\n".join(f"⚠️ {w}" for w in result.warnings)
    stats = store.save_parsed(subj["key"], filename, result, pdf=data)
    lines = [
        f"✅ «{filename}» → {subj['emoji']} {subj['name']}",
        f"📄 Səhifə: {'{}-{}'.format(*result.page_range) if result.page_range else result.pages}"
        f" · tapılan sual: {len(result.questions)}"
        + (" · 📷 şəkil kimi (OCR)" if result.ocr else ""),
        f"➕ Əlavə olundu: {stats['added']}",
    ]
    if stats["replaced"]:
        lines.append("🔁 Köhnə versiya əvəz olundu" + (f" · işarələnmiş cavablar saxlanıldı: {stats['carried']}"
                                                       if stats["carried"] else ""))
    if stats["skipped"]:
        lines.append(f"♻️ Təkrar (artıq bazada var): {stats['skipped']}")
    if stats["problems"] and result.ocr:
        lines.append(f"✍️ Cavabı işarələnməli: {stats['problems']} — panel → Testlər → ⚡ Cavabları işarələ")
    elif stats["problems"]:
        lines.append(f"⚠️ Problemli: {stats['problems']} — testə düşmür, paneldə (Testlər) düzəlt")
        if not result.ocr:
            lines += [f"  • {p['num']}: {', '.join(p['issues'])}" for p in stats["problem_list"][:10]]
    lines += [f"⚠️ {w}" for w in result.warnings]
    lines.append(f"\n{bank_summary()}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Fon: vaxtı bitən imtahanlar
# ---------------------------------------------------------------------------
async def check_deadlines(bot) -> None:
    for session in store.expired_sessions():
        try:
            await finish(bot, session, "time")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Test bitirilərkən xəta")
            log_error(BOT_NAME, f"Vaxtı bitən test bağlanmadı: {exc}", context=f"Sessiya #{session['id']}")
            store.update_session(session["id"], finished=time.time())


async def _ticker(app) -> None:
    while True:
        await check_deadlines(app.bot)
        await asyncio.sleep(TICK_SECONDS)


async def post_init(app) -> None:
    await app.bot.set_my_commands([
        BotCommand("test", "📝 Tam magistr testi"),
        BotCommand("fenn", "📚 Fənn üzrə test"),
        BotCommand("sehvler", "🔁 Səhvlərim"),
        BotCommand("netice", "📊 Nəticələrim"),
        BotCommand("stop", "⏹ Aktiv testi bitir"),
        BotCommand("komek", "ℹ️ Kömək"),
    ])
    app.bot_data["ticker"] = asyncio.create_task(_ticker(app))


async def post_shutdown(app) -> None:
    task = app.bot_data.get("ticker")
    if task:
        task.cancel()


def main() -> None:
    token = _token()
    if not token:
        log_error(BOT_NAME, "Token tapılmadı — Tənzimləmələrdə əlavə et.", context="Bot işə salınır")
        raise RuntimeError(
            "Quiz bot token-i tapılmadı! Web paneldən (Tənzimləmələr) əlavə et "
            "və ya export QUIZ_BOT_TOKEN=\"...\""
        )
    store.init()
    app = build_application(token, BOT_NAME)
    app.post_init = post_init
    app.post_shutdown = post_shutdown
    app.add_handler(MessageHandler(filters.ALL, make_logger(BOT_NAME)), group=-1)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler(["komek", "help"], cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("test", cmd_full))
    app.add_handler(CommandHandler("fenn", cmd_subject))
    app.add_handler(CommandHandler("sehvler", cmd_mistakes))
    app.add_handler(CommandHandler("netice", cmd_stats))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler(["referal", "referral", "dost"], referral.cmd_referal))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_error_handler(make_error_handler(BOT_NAME))
    logger.info("🎓 Quiz bot işə düşdü.")
    run_bot(app, BOT_NAME)


if __name__ == "__main__":
    main()
