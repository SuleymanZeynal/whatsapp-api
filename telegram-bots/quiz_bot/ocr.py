"""
Skan edilmiş (şəkil) PDF-lərdən sualları ŞƏKİL kimi kəsir.

Belə PDF-lərdə mətn yoxdur, məntiq suallarında isə simvollar, kəsrlər, cədvəllər var —
onları mətnə çevirmək sualı korlayır. Ona görə hər sual səhifədən olduğu kimi kəsilir
və istifadəçiyə şəkil kimi göstərilir. OCR (Tesseract) yalnız quruluşu tapmaq üçündür:
sual nömrələri, "A) ... E)" variant sətirləri, sütunlar.

Tələblər:
    pip install pypdfium2 pytesseract
    Tesseract proqramı:
        Windows:  winget install UB-Mannheim.TesseractOCR
                  (Azərbaycan dili üçün aze.traineddata faylını tessdata qovluğuna əlavə et)
        Ubuntu:   sudo apt install tesseract-ocr tesseract-ocr-aze
"""

import io
import os
import re
import shutil
from dataclasses import dataclass, field

DPI = 200
SCALE = DPI / 72
LETTERS = "ABCDE"

# OCR-un tez-tez qarışdırdığı simvollar (kiril və oxşar hərflər)
_LETTER_MAP = str.maketrans({"А": "A", "В": "B", "С": "C", "Д": "D", "О": "D", "Е": "E", "Ы": "D", "(": "C"})
_DIGIT_MAP = str.maketrans({"З": "3", "з": "3", "S": "5", "s": "5", "О": "0", "O": "0", "o": "0",
                            "I": "1", "l": "1", "|": "1", "B": "8", "b": "6"})
_OPTION_LINE = re.compile(r"^\s*(?:[A-EАВСДЕОЫ]|\()\s?[)\]}]")
_OPTION_MARK = re.compile(r"(?:^|(?<=\s)|(?<=\)))((?:[A-EАВСДЕОЫ])|\()\s?[)\]}]")
_NUMBER_LINE = re.compile(r"^[\s\"“'‘]*([0-9ЗзSsОOoIl|Bb]{1,3})\s*[.,:·]")
_TITLE = re.compile(r"^[^a-zəöüğçşı]*$")  # yalnız böyük hərflər/rəqəmlər — başlıq
# Bölmə təlimatı (məs: "Aşağıdakı testlərdə ... seçin", "Read the text and answer ...")
_INSTRUCTION = re.compile(r"aşağıdakı|testlərdə|tapşırıq|qanunauyğunluğu|read\b|answer|questions|choose|seçin", re.I)


@dataclass
class Line:
    page: int
    col: int
    x: int
    y: int
    bottom: int
    text: str

    @property
    def is_option(self) -> bool:
        return bool(_OPTION_LINE.match(self.text))

    def number(self):
        m = _NUMBER_LINE.match(self.text)
        if not m:
            return None
        digits = m.group(1).translate(_DIGIT_MAP)
        return int(digits) if digits.isdigit() else None


@dataclass
class ImageQuestion:
    num: int
    text: str = ""
    options: list = field(default_factory=list)   # OCR mətni (paneldə axtarış üçün)
    option_count: int = 5
    instruction: str = None
    parts: list = field(default_factory=list)      # [(page, x0, y0, x1, y1)]
    image: bytes = None
    issues: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Tesseract
# ---------------------------------------------------------------------------
_WINDOWS_PATHS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def tesseract_cmd(configured: str = None):
    """Tesseract proqramının yolu: panel tənzimləməsi -> env -> PATH -> Windows standart yeri."""
    for candidate in (configured, os.environ.get("TESSERACT_CMD")):
        if candidate:
            if os.path.isdir(candidate):
                candidate = os.path.join(candidate, "tesseract.exe" if os.name == "nt" else "tesseract")
            if os.path.isfile(candidate):
                return candidate
    found = shutil.which("tesseract")
    if found:
        return found
    return next((p for p in _WINDOWS_PATHS if os.path.isfile(p)), None)


def status(configured: str = None) -> dict:
    """Panel üçün: OCR hazırdırmı, hansı dillər var."""
    info = {"ok": False, "cmd": None, "languages": [], "libs": True, "error": None}
    try:
        import pypdfium2  # noqa: F401
        import pytesseract
    except ImportError:
        info["libs"] = False
        info["error"] = "pip install pypdfium2 pytesseract"
        return info
    cmd = tesseract_cmd(configured)
    if not cmd:
        info["error"] = "Tesseract proqramı tapılmadı"
        return info
    pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        info["languages"] = sorted(pytesseract.get_languages(config=""))
        info["version"] = str(pytesseract.get_tesseract_version())
    except Exception as exc:  # noqa: BLE001
        info["error"] = str(exc)
        return info
    info["cmd"] = cmd
    info["ok"] = "eng" in info["languages"] or "aze" in info["languages"]
    return info


def _lang(languages) -> str:
    wanted = [lang for lang in ("aze", "eng") if lang in languages]
    return "+".join(wanted) or "eng"


# ---------------------------------------------------------------------------
# Səhifə: sütunlar və sətirlər
# ---------------------------------------------------------------------------
def render_pages(data: bytes):
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        for i in range(len(pdf)):
            yield i, len(pdf), pdf[i].render(scale=SCALE).to_pil().convert("L")
    finally:
        pdf.close()


def layout(img):
    """(sütunların x aralıqları, məzmunun y aralığı). Ortadakı şaquli xətt varsa — iki sütun."""
    import numpy as np

    a = np.asarray(img)
    h, w = a.shape
    dark = a < 140
    lo, hi = int(w * 0.35), int(w * 0.65)
    colsum = dark[:, lo:hi].sum(axis=0)
    x = int(colsum.argmax()) + lo
    if colsum.max() > 0.5 * h:  # şaquli ayırıcı xətt
        ys = np.where(dark[:, x])[0]
        top, bottom = int(ys.min()), int(ys.max())
        return [(0, x - 6), (x + 6, w)], (top, bottom)
    # Ayırıcı yoxdur: ortadakı zolaqdan mətn keçmirsə — iki sütun, yoxsa bir
    top, bottom = int(h * 0.01), int(h * 0.99)
    rows = dark[top:bottom]
    inked_rows = rows.any(axis=1)
    center = rows[:, int(w * 0.48): int(w * 0.52)].any(axis=1)
    left_ink = rows[:, : int(w * 0.45)].any()
    right_ink = rows[:, int(w * 0.55):].any()
    crossing = center.sum() / max(1, inked_rows.sum())
    two = left_ink and right_ink and crossing < 0.03
    return ([(0, w // 2), (w // 2, w)] if two else [(0, w)]), (top, bottom)


def ocr_lines(img, page_no: int, columns, bounds, lang: str):
    import pytesseract

    top, bottom = bounds
    lines = []
    for ci, (x0, x1) in enumerate(columns):
        crop = img.crop((x0, top, x1, bottom))
        d = pytesseract.image_to_data(crop, lang=lang, config="--psm 4", output_type=pytesseract.Output.DICT)
        grouped = {}
        for i, word in enumerate(d["text"]):
            if not word.strip():
                continue
            key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            grouped.setdefault(key, []).append(i)
        for idx in grouped.values():
            idx.sort(key=lambda i: d["left"][i])
            lines.append(Line(
                page=page_no, col=ci,
                x=x0 + min(d["left"][i] for i in idx),
                y=top + min(d["top"][i] for i in idx),
                bottom=top + max(d["top"][i] + d["height"][i] for i in idx),
                text=" ".join(d["text"][i] for i in idx),
            ))
    lines.sort(key=lambda ln: (ln.col, ln.y))
    return lines


# ---------------------------------------------------------------------------
# Sualların tapılması
# ---------------------------------------------------------------------------
def _option_letters(text: str) -> set:
    return {m.translate(_LETTER_MAP) for m in _OPTION_MARK.findall(text)}


def _split_options(text: str) -> list:
    """'A) bit B) bayt C) kilobayt' -> ['bit', 'bayt', 'kilobayt'] (təxmini, yalnız axtarış üçün)."""
    parts = re.split(r"(?:^|\s)(?:[A-EАВСДЕОЫ]|\()\s?[)\]}]\s*", " " + text)
    return [p.strip() for p in parts[1:] if p.strip()]


def _max_letter(option_lines) -> int:
    letters = set()
    for ln in option_lines:
        letters |= _option_letters(ln.text)
    return max((LETTERS.index(x) for x in letters if x in LETTERS), default=-1)


def segment(lines, column_boxes):
    """
    Sətirləri suallara bölür. Qayda: sual nömrə sətri ilə başlayır, variant sətirləri (A) ... E))
    ilə bitir. Nömrə OCR-da səhv oxunsa, variantlardan əvvəlki sətirlər sual sayılır.
    Sütunun yuxarısında nömrəsiz davam (mətn və ya variantlar) — əvvəlki sualın davamıdır.
    """
    questions = []
    current = None
    state = {"instruction": None, "last_num": 0, "section_start": 0, "section_has_options": False}

    def close():
        nonlocal current
        if current:
            questions.append(current)
            state["section_has_options"] |= bool(current["options"])
        current = None

    def start(first, preamble):
        nonlocal current
        notes = [ln.text for ln in preamble if len(ln.text) > 25 and not _TITLE.match(ln.text)]
        if notes and _INSTRUCTION.search(" ".join(notes)):
            state["instruction"] = " ".join(notes)[:400]
        num = first.number()
        if num is None or not 0 < num < 2000:
            num = state["last_num"] + 1
        if num == 1 and state["section_has_options"]:  # yeni bölmə
            state["section_start"] = len(questions)
            state["section_has_options"] = False
            if not (notes and _INSTRUCTION.search(" ".join(notes))):
                state["instruction"] = None
        state["last_num"] = num
        current = {"num": num, "lines": [first], "options": [], "instruction": state["instruction"]}

    def continues(prev, key) -> bool:
        """Əvvəlki sual əvvəlki sütunda yarımçıq qalıbmı (variantları yoxdur və ya E-yə çatmayıb)."""
        last = prev["lines"][-1]
        return (last.page, last.col) != key and _max_letter(prev["options"]) < 4

    by_column = {}
    for ln in lines:
        by_column.setdefault((ln.page, ln.col), []).append(ln)

    for key in sorted(by_column):
        col_lines = by_column[key]
        xs = sorted(ln.x for ln in col_lines if ln.is_option)
        margin = xs[len(xs) // 10] if xs else min(ln.x for ln in col_lines)
        close()  # sual sütun sonunda bağlanır; davamı varsa aşağıda yenidən açılır
        pending = []
        for ln in col_lines:
            num = ln.number() if ln.x <= margin + 40 and not ln.is_option else None
            if current is not None:
                if ln.is_option:
                    current["options"].append(ln)
                    current["lines"].append(ln)
                    continue
                prev = current["lines"][-1]
                tight = ln.y - prev.bottom < 0.6 * max(1, ln.bottom - ln.y)  # arada boş sətir yoxdur
                if current["options"] and num is None and (_max_letter(current["options"]) < 4 or tight):
                    current["lines"].append(ln)  # uzun variantın ikinci sətri
                    current["options"].append(ln)
                    continue
                if num == 1 and not current["options"] and not state["section_has_options"]:
                    # Bölmənin əvvəlindəki "1. ... 2. ..." təlimat sətirləri idi, sual deyil
                    del questions[state["section_start"]:]
                    current = None
                elif current["options"] or (num is not None and num == current["num"] + 1):
                    close()  # variantlar bitdi və ya variantsız sualdan sonra növbəti nömrə
                else:
                    current["lines"].append(ln)
                    continue
            if num is not None:
                start(ln, pending)
                pending = []
            elif ln.is_option:
                if questions and not pending and continues(questions[-1], key) or (
                        questions and pending and not questions[-1]["options"] and continues(questions[-1], key)):
                    current = questions.pop()  # əvvəlki sütundan davam
                    current["lines"] += pending + [ln]
                    current["options"].append(ln)
                elif pending:
                    # nömrə oxunmadı: başlıqları at, qalanı sualdır
                    body = pending
                    while len(body) > 1 and (_TITLE.match(body[0].text) or body[1].y - body[0].bottom > 90):
                        body = body[1:]
                    start(body[0], pending[: pending.index(body[0])])
                    current["lines"] += body[1:] + [ln]
                    current["options"].append(ln)
                pending = []
            else:
                pending.append(ln)
        close()
    return [_build(q) for q in questions]


def _build(q) -> ImageQuestion:
    lines = q["lines"]
    parts = {}
    for ln in lines:
        box = parts.setdefault((ln.page, ln.col), [ln.y, ln.bottom])
        box[0] = min(box[0], ln.y)
        box[1] = max(box[1], ln.bottom)
    letters = set()
    for ln in q["options"]:
        letters |= _option_letters(ln.text)
    marks = sum(len(_OPTION_MARK.findall(ln.text)) for ln in lines)
    if not letters and marks >= 2:  # variant sətri OCR-da tanınmadı, amma işarələr var
        letters = {"A", "B"}
    opt_text = " ".join(ln.text for ln in q["options"])
    body = [ln.text for ln in q["lines"] if ln not in q["options"]]
    text = " ".join(body)
    text = re.sub(r"^[\s\"“'‘]*[0-9ЗзSsОOoIl|Bb]{1,3}\s*[.,:·]\s*", "", text, count=1)
    iq = ImageQuestion(num=q["num"], text=text.strip(), instruction=q.get("instruction"))
    if letters:
        iq.option_count = 5  # DİM testlərində həmişə A–E; fərqlidirsə paneldə dəyişilir
        iq.options = _split_options(opt_text)[: iq.option_count]
        if len(iq.options) != iq.option_count:  # OCR variantları tam bölə bilmədi — hərflərlə əvəz et
            iq.options = list(LETTERS[: iq.option_count])
    else:
        iq.option_count = 0  # açıq tipli sual (məs: "1, 3, 5" və ya "1-c, 2-b")
    ordered = sorted(parts.items())
    iq.parts = [(page, col, y0, y1, i < len(ordered) - 1, i > 0) for i, ((page, col), (y0, y1)) in enumerate(ordered)]
    return iq


class PageStore:
    """
    Səhifə şəkilləri yaddaşda sıxılmış (PNG) saxlanılır: 200 səhifəlik kitab ~800 MB yox, ~40 MB tutur.
    Kəsmə zamanı lazım olan səhifə açılır; son iki səhifə açıq qalır (suallar ardıcıl gedir).
    """

    def __init__(self):
        self._packed = {}
        self._open = {}

    def __setitem__(self, page_no, img):
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        self._packed[page_no] = buf.getvalue()

    def __getitem__(self, page_no):
        from PIL import Image

        if page_no not in self._open:
            if len(self._open) >= 2:
                self._open.pop(next(iter(self._open)))
            self._open[page_no] = Image.open(io.BytesIO(self._packed[page_no])).convert("L")
        return self._open[page_no]

    def __len__(self):
        return len(self._packed)


def crop_question(pages, q: ImageQuestion, column_boxes: dict, bounds: dict) -> bytes:
    """Sualın hissələrini kəsib (lazım olsa üst-üstə) PNG kimi qaytarır."""
    from PIL import Image

    crops = []
    for page, col, y0, y1, to_bottom, from_top in q.parts:
        img = pages[page]
        x0, x1 = column_boxes[page][col]
        top, bottom = bounds[page]
        y0, y1 = y0 - 14, y1 + 16
        if to_bottom:  # sual növbəti sütunda davam edir — şəkil/diaqram kəsilməsin, amma altbilgi xəttinə qədər
            y1 = _rule_after(img, x0, x1, y1 - 16, bottom) - 6
        if from_top:  # davam hissəsi — başlıq xəttindən sonra
            y0 = _rule_before(img, x0, x1, top, y0 + 14) + 6
        if to_bottom or from_top:  # başlıq/altbilgi zolağındakı loqo, sayt adı, səhifə nömrəsi düşməsin
            y0, y1 = _drop_margins(img, x0, x1, max(0, y0), min(img.height, y1), to_bottom, from_top)
        pad_x = 8
        crop = img.crop((max(0, x0 + pad_x), max(0, y0), min(img.width, x1 - pad_x), min(img.height, y1)))
        if len(q.parts) > 1:  # birləşmə yerində boş zolaq qalmasın
            crop = _trim_vertical(crop)
        crops.append(crop)
    gap = 28 if len(crops) > 1 else 0
    width = max(c.width for c in crops)
    height = sum(c.height for c in crops) + gap * (len(crops) - 1)
    out = Image.new("L", (width, height), 255)
    y = 0
    for c in crops:
        out.paste(c, (0, y))
        y += c.height + gap
    out = _trim(out)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _long_rows(img, x0, x1, y0, y1):
    """Sütun enində uzanan üfüqi xətlərin (başlıq/altbilgi xətti) sətirləri."""
    import numpy as np

    if y1 <= y0:
        return []
    a = np.asarray(img.crop((x0, y0, x1, y1))) < 200  # xətlər çox vaxt boz olur
    return [y0 + int(i) for i in np.where(a.sum(axis=1) > 0.5 * (x1 - x0))[0]]


def _drop_margins(img, x0, x1, y0, y1, cut_bottom: bool, cut_top: bool, zone: float = 0.08):
    """
    Sütundakı mürəkkəb "bloklarını" tapır; səhifənin yuxarı/aşağı 8%-də başlayan (və ya bitən)
    blokları — başlıq və altbilgi — kəsir. Sualın öz diaqramı bu zolaqdan yuxarıda başlayır, qalır.
    """
    import numpy as np

    if y1 - y0 < 10:
        return y0, y1
    ink = (np.asarray(img.crop((x0 + 8, y0, x1 - 8, y1))) < 200).any(axis=1)
    rows = np.where(ink)[0]
    if not len(rows):
        return y0, y1
    blocks, start, prev = [], rows[0], rows[0]
    for r in rows[1:]:
        if r - prev > 12:
            blocks.append((y0 + start, y0 + prev))
            start = r
        prev = r
    blocks.append((y0 + start, y0 + prev))
    h = img.height
    if cut_bottom:
        while len(blocks) > 1 and blocks[-1][0] > h * (1 - zone):
            blocks.pop()
        y1 = min(y1, blocks[-1][1] + 10)
    if cut_top:
        while len(blocks) > 1 and blocks[0][1] < h * zone:
            blocks.pop(0)
        y0 = max(y0, blocks[0][0] - 10)
    return y0, y1


def _rule_after(img, x0, x1, y_from, y_limit) -> int:
    rows = _long_rows(img, x0, x1, y_from, y_limit)
    return rows[0] if rows else y_limit


def _rule_before(img, x0, x1, y_limit, y_to) -> int:
    rows = _long_rows(img, x0, x1, y_limit, y_to)
    return rows[-1] if rows else y_limit


def _trim_vertical(img, pad: int = 6):
    from PIL import ImageOps

    box = ImageOps.invert(img).point(lambda p: 255 if p > 40 else 0).getbbox()
    if not box:
        return img
    return img.crop((0, max(0, box[1] - pad), img.width, min(img.height, box[3] + pad)))


def _trim(img, pad: int = 14):
    """Ağ kənarları kəsir, hər tərəfdə bir az boşluq saxlayır."""
    from PIL import Image, ImageOps

    box = ImageOps.invert(img).point(lambda p: 255 if p > 40 else 0).getbbox()
    if not box:
        return img
    x0, y0, x1, y1 = box
    cropped = img.crop((max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad)))
    out = Image.new("L", (cropped.width, cropped.height), 255)
    out.paste(cropped, (0, 0))
    return out


# ---------------------------------------------------------------------------
# Əsas funksiya
# ---------------------------------------------------------------------------
def extract(data: bytes, tesseract: str = None, progress=None):
    """
    Skan PDF -> [ImageQuestion]. progress(page, pages) — irəliləyiş üçün (istəyə bağlı).
    """
    import pytesseract

    info = status(tesseract)
    if not info["ok"]:
        raise RuntimeError(f"OCR hazır deyil: {info['error'] or 'dil faylı yoxdur'}")
    pytesseract.pytesseract.tesseract_cmd = info["cmd"]
    lang = _lang(info["languages"])

    pages, boxes, bounds_by_page, lines = PageStore(), {}, {}, []
    for page_no, total, img in render_pages(data):
        columns, bounds = layout(img)
        pages[page_no] = img
        boxes[page_no] = columns
        bounds_by_page[page_no] = bounds
        lines += ocr_lines(img, page_no, columns, bounds, lang)
        if progress:
            progress(page_no + 1, total)
    questions = segment(lines, boxes)
    for q in questions:
        q.image = crop_question(pages, q, boxes, bounds_by_page)
    return questions, len(pages)
