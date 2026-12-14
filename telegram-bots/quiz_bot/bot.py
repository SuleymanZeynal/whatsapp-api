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

B_FULL = "📝 Full master's exam"
B_SUBJECT = "📚 Test by subject"
B_MISTAKES = "🔁 My mistakes"
B_STATS = "📊 My results"
B_HELP = "ℹ️ Help"
# Köhnə (azərbaycanca) klaviaturası hələ ekranda qalan istifadəçilər üçün
LEGACY_BUTTONS = {"📝 Tam magistr testi": B_FULL, "📚 Fənn üzrə test": B_SUBJECT, "🔁 Səhvlərim": B_MISTAKES,
                  "📊 Nəticələrim": B_STATS, "ℹ️ Kömək": B_HELP}
# Telegram-da fənn adları ingiliscə (paneldə və bazada azərbaycanca qalır)
SUBJECT_EN = {"mentiq": "Logic", "informatika": "Computer Science", "ingilis": "English"}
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


def _en(s):
    return dict(s, name=SUBJECT_EN.get(s["key"], s["name"])) if s else s


def subjects() -> list:
    return [_en(s) for s in store.subjects()]


def subject(key):
    return _en(store.subject(key))


def subjects_map() -> dict:
    return {s["key"]: s for s in subjects()}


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
        return "✍️ <i>Type your answer, e.g. 1c 2a 3b</i>"
    if kind == "multi":
        return "✍️ <i>Type the correct numbers, e.g. 135</i>"
    return "✍️ <i>Type your answer as a message (a number or a word).</i>"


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
    full = sum(s["exam_count"] for s in subjects()) or 100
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
        text = (f"📋 <b>You've seen all the questions</b>\n\n"
                f"✍️ Answered: {done}/{total}\n⏭ Unanswered: {total - done}")
        if session["deadline"]:
            text += f"\n⏱ Time left: {duration(session['deadline'] - time.time())}"
        rows = []
        if done < total:
            rows.append([InlineKeyboardButton("↩️ Back to unanswered", callback_data=f"un:{sid}")])
        rows.append([InlineKeyboardButton("⬅️ Back to the last question", callback_data=f"pv:{sid}")])
        rows.append([InlineKeyboardButton("🏁 Finish and see results", callback_data=f"fy:{sid}")])
        return text, InlineKeyboardMarkup(rows)

    qmap = qmap or store.questions_by_ids([session["qids"][pos]])
    q = qmap.get(session["qids"][pos])
    if q is None:  # sual paneldən silinib
        return ("⚠️ This question was deleted. Move on to the next one.",
                InlineKeyboardMarkup([[InlineKeyboardButton("⏭ Next", callback_data=f"sk:{sid}")]]))
    subj = subjects_map().get(q["subject"], {})
    head = f"<b>{'⏱' if exam else '🎯'} Question {pos + 1}/{total}</b> · {subj.get('emoji', '📘')} {esc(subj.get('name', q['subject']))}"
    if exam and session["deadline"]:
        head += f" · ⏳ {duration(session['deadline'] - time.time())}"

    order = session["orders"][pos]
    answer = answers[pos]
    lines = [head, ""]
    if q.get("image") and store.image_path(q):
        # Sual şəkildədir (skan PDF); bölmənin ortaq şərti də şəklin üstündədir (OCR mətni təkrar göstərilmir)
        lines.append("👆 Choose your answer" if q["options"] else open_hint(q))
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
            lines += ["", "✅ <b>Correct!</b>" if ok else f"❌ <b>Wrong</b> (you: {mine})\n✅ Correct answer: <b>{right}</b>"]
        else:
            lines += ["", f"Your answer: {esc(str(answer))}",
                      "✅ <b>Correct!</b>" if ok else f"❌ <b>Wrong.</b> Correct answer: <b>{esc(q['correct_text'])}</b>"]
        last = pos + 1 >= total
        rows.append([InlineKeyboardButton("🏁 See results" if last else "➡️ Next", callback_data=f"nx:{sid}")])
        if not last:
            rows.append([InlineKeyboardButton("⏹ Finish", callback_data=f"fn:{sid}")])
        return "\n".join(lines), InlineKeyboardMarkup(rows)

    if exam and answer is not None:
        chosen = shown_letter(session, pos, answer) if q["options"] else esc(str(answer))
        lines += ["", f"✔️ Your choice: <b>{chosen}</b> (you can change it)"]
    if q["options"]:
        rows.append([
            InlineKeyboardButton(f"• {LETTERS[i]} •" if exam and answer == o else LETTERS[i],
                                 callback_data=f"a:{sid}:{pos}:{i}")
            for i, o in enumerate(order)
        ])
    nav = []
    if exam and pos > 0:
        nav.append(InlineKeyboardButton("⬅️", callback_data=f"pv:{sid}"))
    nav.append(InlineKeyboardButton("⏭ Skip", callback_data=f"sk:{sid}"))
    nav.append(InlineKeyboardButton("⏹ Finish", callback_data=f"fn:{sid}"))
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
    title = {"full": "📝 Full master's exam", "mistakes": "🔁 Mistakes review"}.get(
        session["kind"], f"📚 {esc(subjects.get(session['subject'], {}).get('name', 'Subject'))} test")
    topic = store.topic(session.get("topic_id"))
    if topic and session["kind"] == "subject":
        title += f" · 🗂 {esc(topic['name'])}"
    lines = [
        "⏱ <b>Time's up!</b>" if reason == "time" else "🏁 <b>Test finished!</b>",
        f"{title} · {'⏱ exam' if session['mode'] == 'exam' else '🎯 practice'}",
        "",
        f"✅ Correct: <b>{correct}</b>   ❌ Wrong: <b>{wrong}</b>   ⏭ Blank: <b>{blank}</b>",
        f"📈 Score: <b>{correct}/{total} ({pct}%)</b>",
    ]
    if len(per) > 1 or session["kind"] == "full":
        lines.append("━━━━━━━━━━━━")
        order = [k for k in subjects if k in per] + [k for k in per if k not in subjects]
        for key in order:
            ok, n = per[key]
            s = subjects.get(key, {})
            lines.append(f"{s.get('emoji', '📘')} {esc(s.get('name', key))}: {ok}/{n} ({percent(ok, n)}%)")
        lines.append("━━━━━━━━━━━━")
    lines.append(f"⏱ Time spent: {duration(time.time() - session['started'])}")
    lines.append("")
    lines.append("🏆 Excellent result!" if pct >= 85 else "👍 Good, keep going!" if pct >= 60
                 else "💪 Review your mistakes — you'll do better next time!")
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
    note = "⏱ Time's up — the test was finished automatically." if reason == "time" else "🏁 Test finished."
    await show(bot, session, note, None)

    wrong = sum(1 for q, a in zip(session["qids"], session["answers"]) if q in qmap and not is_correct(qmap[q], a))
    rows = []
    if wrong:
        rows.append([InlineKeyboardButton("🔍 Review mistakes", callback_data=f"rv:{session['id']}")])
        rows.append([InlineKeyboardButton("🔁 Practise mistakes", callback_data="mk")])
    rows.append([InlineKeyboardButton("📝 New test", callback_data="new")])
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
    title = {"full": "Full master's exam", "mistakes": "Mistakes review"}.get(
        session["kind"], f"{subjects.get(session['subject'], {}).get('name', 'Subject')} test")
    topic = store.topic(session.get("topic_id"))
    return f"{title} · {topic['name']}" if topic and session["kind"] == "subject" else title


async def send_review(bot, chat_id: int, session: dict) -> None:
    """
    Səhv və cavabsız suallar: PDF (hər sual PDF-dəki kimi şəkil, sənin cavabın qırmızı, düzgün yaşıl)
    + Telegram-da bir-bir baxmaq üçün düymə.
    """
    items = review_items(session)
    if not items:
        await bot.send_message(chat_id, "🎉 No mistakes!")
        return
    wrong = sum(i["status"] == "wrong" for i in items)
    blank = len(items) - wrong
    title = review_title(session)
    when = time.strftime("%d.%m.%Y", time.localtime(session.get("finished") or time.time()))
    data = await asyncio.to_thread(
        review.pdf, items, f"My mistakes: {title}",
        f"{when} · wrong: {wrong} · blank: {blank} · score: {session.get('correct') or 0}/{len(session['qids'])}")
    await bot.send_document(
        chat_id, InputFile(io.BytesIO(data), filename=f"mistakes_{session['id']}.pdf"),
        caption=f"🔍 <b>Wrong and blank questions ({len(items)})</b>\n"
                f"Each question as in the book: <b>red</b> — your answer, <b>green</b> — the correct answer.",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👁 Go through them in Telegram",
                                                                 callback_data=f"rw:{session['id']}:0:n")]]),
    )


async def show_review_card(update: Update, session: dict, index: int, new: bool) -> None:
    """Səhvləri bir-bir: eyni mesaj ◀️ ▶️ ilə dəyişir."""
    query = update.callback_query
    items = review_items(session)
    if not items:
        await query.answer("No mistakes 🎉")
        return
    index %= len(items)
    item = items[index]
    png = await asyncio.to_thread(review.card_png, item)
    caption = (f"{'❌' if item['status'] == 'wrong' else '⏭'} <b>Question {item['num']}</b> · {index + 1}/{len(items)}\n"
               f"Your answer: {esc(item['mine'] or '—')} · ✅ Correct: <b>{esc(item['right'])}</b>")
    sid = session["id"]
    nav = [InlineKeyboardButton("◀️", callback_data=f"rw:{sid}:{index - 1}"),
           InlineKeyboardButton(f"{index + 1}/{len(items)}", callback_data="noop"),
           InlineKeyboardButton("▶️", callback_data=f"rw:{sid}:{index + 1}")]
    markup = InlineKeyboardMarkup([nav] if len(items) > 1 else [])
    await query.answer()
    if new:
        await update.effective_chat.send_photo(InputFile(io.BytesIO(png), filename="question.png"), caption=caption,
                                               parse_mode=ParseMode.HTML, reply_markup=markup)
        return
    try:
        await query.edit_message_media(
            InputMediaPhoto(InputFile(io.BytesIO(png), filename="question.png"), caption=caption, parse_mode=ParseMode.HTML),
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
        f"⏸ You have an unfinished test (question {pos}/{len(session['qids'])}). Continue or finish it first.",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("▶️ Continue", callback_data=f"res:{session['id']}"),
            InlineKeyboardButton("🏁 Finish", callback_data=f"fy:{session['id']}"),
        ]]),
    )
    return True


def bank_summary() -> str:
    parts = [f"{s['emoji']} {s['name']}: {s['ready']}" for s in subjects() if s["ready"]]
    return ("📚 Question bank: " + " · ".join(parts)) if parts else "📚 There are no questions in the bank yet."


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = esc(update.effective_user.first_name or "")
    await update.message.reply_text(
        f"🎓 Hi, {name}! I'm a bot for preparing for the master's entrance exam.\n\n"
        f"{B_FULL} — just like the real exam: Logic, Computer Science, English, with a timer\n"
        f"{B_SUBJECT} — 10–50 questions from any subject, in practice or exam mode\n"
        f"{B_MISTAKES} — redo the questions you got wrong\n"
        f"{B_STATS} — your progress\n\n{bank_summary()}" + referral.welcome_line(BOT_NAME),
        reply_markup=MAIN_KB,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "ℹ️ <b>How it works</b>\n\n"
        "⏱ <b>Exam mode</b> — answers are shown at the end; you can skip a question, come back later and change "
        "your answer. The test ends automatically when time runs out.\n"
        "🎯 <b>Practice mode</b> — after each answer you immediately see whether it was right and the correct answer.\n"
        "✍️ For open questions, type your answer as a message.\n"
        "🔀 The answer options are shuffled in every test — you need knowledge, not memorisation 🙂\n\n"
        "Commands: /test — full exam · /subject — by subject · /mistakes · /results · /stop — finish the test · "
        "/referral — invite friends to raise your daily test limit"
    )
    if is_admin(update.effective_user.id):
        text += ("\n\n👑 <b>Admin:</b> send a question bank PDF to this chat — you'll choose the subject and "
                 "the questions will be extracted and added automatically. Fix problem questions in the panel (Testlər).")
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=MAIN_KB)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"🆔 Your Telegram ID: <code>{update.effective_user.id}</code>\n"
        "To become an admin, add this number in the panel under Testlər → Adminlər.",
        parse_mode=ParseMode.HTML,
    )


async def cmd_full(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await guard_active(update):
        return
    lines, total = [], 0
    for s in subjects():
        if not s["exam_count"]:
            continue
        n = min(s["exam_count"], s["ready"])
        total += n
        short = f" (only {s['ready']} in the bank)" if s["ready"] < s["exam_count"] else ""
        lines.append(f"{s['emoji']} {esc(s['name'])} — {n} questions{short}")
    if not total:
        await update.effective_message.reply_text("No questions have been uploaded yet. Check back after the admin adds a question bank.")
        return
    await update.effective_message.reply_text(
        "📝 <b>Full master's exam</b>\n\n" + "\n".join(lines) +
        f"\n━━━━━━━━━━━━\nTotal <b>{total} questions</b> · ⏱ <b>{minutes_for(total)} minutes</b>\n\n"
        "Answers and your score are shown at the end. You can skip a question and come back to it. Good luck! 🍀",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("▶️ Start", callback_data="full")]]),
    )


async def cmd_subject(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await guard_active(update):
        return
    rows = [[InlineKeyboardButton(f"{s['emoji']} {s['name']} ({s['ready']} questions)", callback_data=f"s:{s['key']}")]
            for s in subjects() if s["ready"]]
    if not rows:
        await update.effective_message.reply_text("No questions have been uploaded yet.")
        return
    await update.effective_message.reply_text("📚 Choose a subject:", reply_markup=InlineKeyboardMarkup(rows))


async def cmd_mistakes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await guard_active(update):
        return
    uid = update.effective_user.id
    ids = store.mistakes(uid)
    if not ids:
        await update.effective_message.reply_text("🎉 You have no mistakes to review! Take a new test.", reply_markup=MAIN_KB)
        return
    await start_session(context.bot, update.effective_chat.id, uid, "practice", "mistakes", None, ids)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    stats = store.user_stats(update.effective_user.id)
    sessions = stats["sessions"]
    if not sessions and not stats["per_subject"]:
        await update.message.reply_text("You haven't taken any tests yet. 📝 Shall we start?", reply_markup=MAIN_KB)
        return
    subjects = subjects_map()
    lines = ["📊 <b>Your results</b>", ""]
    if sessions:
        pcts = [percent(s["correct"] or 0, s["total"]) for s in sessions]
        lines.append(f"📝 Tests taken: <b>{len(sessions)}</b> · average: <b>{round(sum(pcts) / len(pcts))}%</b> · "
                     f"best: <b>{max(pcts)}%</b>")
    if stats["per_subject"]:
        lines += ["", "<b>By subject (all answers):</b>"]
        for row in stats["per_subject"]:
            s = subjects.get(row["subject"], {})
            lines.append(f"{s.get('emoji', '📘')} {esc(s.get('name', row['subject']))}: "
                         f"{row['correct']}/{row['answered']} ({percent(row['correct'], row['answered'])}%)")
    if sessions:
        lines += ["", "<b>Recent tests:</b>"]
        for s in sessions[:5]:
            title = {"full": "Full exam", "mistakes": "Mistakes"}.get(
                s["kind"], subjects.get(s["subject"], {}).get("name", "Subject"))
            lines.append(f"• {esc(title)}: {s['correct']}/{s['total']} ({percent(s['correct'] or 0, s['total'])}%)")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=MAIN_KB)


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    session = store.active_session(update.effective_user.id)
    if not session:
        await update.message.reply_text("You have no active test.", reply_markup=MAIN_KB)
        return
    await finish(context.bot, session)


# ---------------------------------------------------------------------------
# Mətn: menyu düymələri və açıq tipli cavablar
# ---------------------------------------------------------------------------
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()
    text = LEGACY_BUTTONS.get(text, text)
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
        await update.message.reply_text("👆 Choose your answer with the buttons under the question.")
        return
    await update.message.reply_text("Choose from the menu below 👇", reply_markup=MAIN_KB)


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
            await bot.send_message(query.message.chat_id, "Which test shall we take? 👇", reply_markup=MAIN_KB)
            return
        if store.active_session(uid):
            await guard_active(update)
            return
        if action == "mk":
            ids = store.mistakes(uid)
            if not ids:
                await bot.send_message(query.message.chat_id, "🎉 You have no mistakes to review!")
                return
            await start_session(bot, query.message.chat_id, uid, "practice", "mistakes", None, ids)
            return
        if action == "full":
            qids = []
            for s in subjects():
                if s["exam_count"]:
                    qids += store.pick(uid, s["key"], s["exam_count"])
            if not qids:
                await bot.send_message(query.message.chat_id, "There are no questions yet.")
                return
            await query.edit_message_reply_markup(None)
            await start_session(bot, query.message.chat_id, uid, "exam", "full", None, qids, minutes_for(len(qids)))
            return
        subj = subject(parts[1])
        if not subj or not subj["ready"]:
            await bot.send_message(query.message.chat_id, "This subject has no ready questions.")
            return
        # Mövzu (kateqoriya): s -> (mövzular) -> t:fənn:mövzu -> n:fənn:say:mövzu -> m:fənn:say:rejim:mövzu
        at = {"t": 2, "n": 3, "m": 4}.get(action)
        topic_id = int(parts[at]) if at is not None and len(parts) > at and parts[at].isdigit() else 0
        topic = next((t for t in store.topics(subj["key"]) if t["id"] == topic_id), None) if topic_id else None
        if topic_id and not (topic and topic["ready"]):
            await bot.send_message(query.message.chat_id, "This topic has no ready questions.")
            return
        ready = topic["ready"] if topic else subj["ready"]
        title = f"{subj['emoji']} {esc(subj['name'])}" + (f" · 🗂 {esc(topic['name'])}" if topic else "")
        if action == "s":
            with_questions = [t for t in store.topics(subj["key"]) if t["ready"]]
            if with_questions:
                rows = [[InlineKeyboardButton(f"📚 All topics ({subj['ready']})", callback_data=f"t:{subj['key']}:0")]]
                rows += [[InlineKeyboardButton(f"🗂 {t['name']} ({t['ready']})", callback_data=f"t:{subj['key']}:{t['id']}")]
                         for t in with_questions]
                await query.edit_message_text(f"{title} — choose a topic:", parse_mode=ParseMode.HTML,
                                              reply_markup=InlineKeyboardMarkup(rows))
                return
            action = "t"
        if action == "t":
            counts = [c for c in COUNT_OPTIONS if c < ready]
            rows = [[InlineKeyboardButton(f"{c} questions", callback_data=f"n:{subj['key']}:{c}:{topic_id}") for c in counts[:4]]]
            rows.append([InlineKeyboardButton(f"All ({ready})" if ready <= 200 else "200 questions",
                                              callback_data=f"n:{subj['key']}:{min(ready, 200)}:{topic_id}")])
            await query.edit_message_text(f"{title} — how many questions?", parse_mode=ParseMode.HTML,
                                          reply_markup=InlineKeyboardMarkup([r for r in rows if r]))
        elif action == "n":
            count = int(parts[2])
            await query.edit_message_text(
                f"{title} · {count} questions — choose a mode:", parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🎯 Practice — see answers right away",
                                          callback_data=f"m:{subj['key']}:{count}:p:{topic_id}")],
                    [InlineKeyboardButton(f"⏱ Exam — {minutes_for(count)} min, score at the end",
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
        await query.answer("This test isn't yours.", show_alert=True)
        return
    if action == "rv":
        await query.answer("📄 Preparing the PDF…")
        await send_review(bot, query.message.chat_id, session)
        return
    if action == "rw":
        await show_review_card(update, session, int(parts[2]), new=parts[3:4] == ["n"])
        return
    if session["finished"]:
        await query.answer("This test has already finished.")
        return
    if session["deadline"] and time.time() >= session["deadline"]:
        await query.answer("⏱ Time's up!")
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
                   f"🏁 <b>Do you want to finish the test?</b>\n\n⏭ Unanswered: {blank}/{total}",
                   InlineKeyboardMarkup([[InlineKeyboardButton("🏁 Yes, finish", callback_data=f"fy:{session['id']}"),
                                          InlineKeyboardButton("↩️ Continue", callback_data=f"bk:{session['id']}")]]))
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
        await update.message.reply_text("Only PDF question banks are accepted.")
        return
    if not is_admin(update.effective_user.id):
        await update.message.reply_text(
            "📄 Only an admin can upload test PDFs.\n(If you are the admin: type /id and add the ID in the panel under Testlər.)")
        return
    if doc.file_size and doc.file_size > MAX_PDF_BYTES:
        await update.message.reply_text("❌ Telegram bots can't download files larger than 20 MB. Upload this PDF from the web panel.")
        return
    # Səhifə aralığı PDF-in altyazısında: "120-150" — yalnız bu səhifələr oxunur
    m = re.search(r"\d+\s*[-–—]\s*\d*", update.message.caption or "")
    pages = re.sub(r"\s", "", m.group(0)) if m else None
    context.user_data["pdf"] = {"file_id": doc.file_id, "name": doc.file_name or "test.pdf", "pages": pages}
    rows = [[InlineKeyboardButton(f"{s['emoji']} {s['name']}", callback_data=f"up:{s['key']}")] for s in subjects()]
    where = f"pages {pages}" if pages else "all pages (for a range, add «120-150» as the PDF caption)"
    await update.message.reply_text(f"📄 «{doc.file_name}» · {where}\n\nWhich subject is it?",
                                    reply_markup=InlineKeyboardMarkup(rows))


async def handle_upload_choice(update: Update, context: ContextTypes.DEFAULT_TYPE, parts: list) -> None:
    query = update.callback_query
    if not is_admin(query.from_user.id):
        return
    pdf = context.user_data.get("pdf")
    if not pdf:
        await query.edit_message_text("Send the PDF again.")
        return
    subj = subject(parts[1])
    if not subj:
        return
    if parts[0] == "up":
        await query.edit_message_text(
            f"📄 «{pdf['name']}» → {subj['emoji']} {subj['name']}\n\nHow are the correct answers marked in the PDF?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔎 Detect automatically (answer key, «Cavab: C», * mark)",
                                      callback_data=f"ua:{subj['key']}:auto")],
                [InlineKeyboardButton("🅰️ The correct answer is always option A", callback_data=f"ua:{subj['key']}:a")],
            ]),
        )
        return
    context.user_data.pop("pdf", None)
    await query.edit_message_text(f"⏳ Reading «{pdf['name']}» and extracting questions...")
    loop = asyncio.get_running_loop()
    last = {"t": 0.0}

    def progress(page, pages):  # OCR ayrı axında işləyir — mesajı 5 saniyədə bir yenilə
        if time.time() - last["t"] >= 5 or page == pages:
            last["t"] = time.time()
            asyncio.run_coroutine_threadsafe(_safe_edit(
                query, f"🔎 «{pdf['name']}» is a scanned PDF — reading it with OCR: page {page}/{pages}..."), loop)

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
        await query.edit_message_text(f"❌ Couldn't read the PDF: {message[:300]}")
        return
    await query.edit_message_text(upload_report(pdf["name"], subj, result, data))


async def _safe_edit(query, text: str) -> None:
    try:
        await query.edit_message_text(text)
    except Exception:  # noqa: BLE001 — irəliləyiş mesajı vacib deyil
        pass


def upload_report(filename: str, subj: dict, result, data: bytes = None) -> str:
    if not result.questions:
        return f"❌ «{filename}»: no questions found.\n" + "\n".join(f"⚠️ {w}" for w in result.warnings)
    stats = store.save_parsed(subj["key"], filename, result, pdf=data)
    lines = [
        f"✅ «{filename}» → {subj['emoji']} {subj['name']}",
        f"📄 Pages: {'{}-{}'.format(*result.page_range) if result.page_range else result.pages}"
        f" · questions found: {len(result.questions)}"
        + (" · 📷 as images (OCR)" if result.ocr else ""),
        f"➕ Added: {stats['added']}",
    ]
    if stats["replaced"]:
        lines.append("🔁 Replaced the old version" + (f" · marked answers kept: {stats['carried']}"
                                                      if stats["carried"] else ""))
    if stats["skipped"]:
        lines.append(f"♻️ Duplicates (already in the bank): {stats['skipped']}")
    if stats["problems"] and result.ocr:
        lines.append(f"✍️ Answers to mark: {stats['problems']} — panel → Testlər → ⚡ Cavabları işarələ")
    elif stats["problems"]:
        lines.append(f"⚠️ Problems: {stats['problems']} — not used in tests, fix them in the panel (Testlər)")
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
        BotCommand("test", "📝 Full master's exam"),
        BotCommand("subject", "📚 Test by subject"),
        BotCommand("mistakes", "🔁 My mistakes"),
        BotCommand("results", "📊 My results"),
        BotCommand("stop", "⏹ Finish the active test"),
        BotCommand("referral", "🎁 Invite friends, raise your limit"),
        BotCommand("help", "ℹ️ Help"),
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
    # Köhnə azərbaycanca komandalar da işləyir
    app.add_handler(CommandHandler(["help", "komek"], cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("test", cmd_full))
    app.add_handler(CommandHandler(["subject", "fenn"], cmd_subject))
    app.add_handler(CommandHandler(["mistakes", "sehvler"], cmd_mistakes))
    app.add_handler(CommandHandler(["results", "netice"], cmd_stats))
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
