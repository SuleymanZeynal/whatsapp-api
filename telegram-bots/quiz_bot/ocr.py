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
_INSTRUCTION = re.compile(
    r"aşağıdakı|testlərdə|tapşırıq|qanunauyğunluğu|seçin|tapın|müəyyən\s*edin|göstərin|hesablayın|tamamlayın|"
    r"fərqli olan|analoji|məntiqi əlaqə|uyğun (?:olan )?variant|verilmiş|"
    r"read\b|answer|questions|choose|find|complete|select", re.I)
# Sualın öz şərti var (məs: "61. Qanunauyğunluğu müəyyən edin və ... seçin") — ortaq şərt artıq ona aid deyil
_OWN_TASK = re.compile(r"müəyyən\s*edin|seçin|tapın|cavablandırın|hesablayın|göstərin", re.I)
# "97 – 99 – cu suallarda ...", "89-91. Cədvəldə ..." — bir neçə suala aid ortaq şərtin başlanğıcı
_RANGE_START = re.compile(r"^\s*\d{1,3}\s*[-–—]\s*\d{1,3}\s*(?:[-–—]?\s*c[uüiı]\b|[.,]|\s+sual|\s+question)", re.I)
_RANGE = re.compile(r"(\d{1,3})\s*[-–—]\s*(\d{1,3})")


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
    parts: list = field(default_factory=list)      # segment()-in hissələri (səhifə, sütun, y aralığı...)
    rects: list = field(default_factory=list)      # şəkildəki son düzbucaqlılar [(page, x0, y0, x1, y1)] — paneldə düzəltmək üçün
    instr_rect: tuple = None                       # ortaq şərtin yeri (page, col, y0, y1) — şəklin üstünə qoyulur
    instr_box: tuple = None                        # şərtin kəsilən düzbucaqlısı (page, x0, y0, x1, y1)
    instr_image: bytes = None                      # şərtin şəkli (PNG) — şərtlər kitabxanası üçün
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
def render_page(data: bytes, index: int):
    """Bir səhifə (0-dan sayılır) OCR-dakı ölçüdə — paneldə şəkli düzəltmək üçün."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        if not 0 <= index < len(pdf):
            raise IndexError(f"səhifə {index + 1} yoxdur")
        return pdf[index].render(scale=SCALE).to_pil().convert("L"), len(pdf)
    finally:
        pdf.close()


def render_pages(data: bytes, page_range=None):
    """(səhifə indeksi, oxunacaq səhifə sayı, şəkil). page_range: (ilk, son), 1-dən sayılır."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        first, last = page_range or (1, len(pdf))
        for i in range(first - 1, min(last, len(pdf))):
            yield i, min(last, len(pdf)) - first + 1, pdf[i].render(scale=SCALE).to_pil().convert("L")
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
        col_lines = []
        for idx in grouped.values():
            idx.sort(key=lambda i: d["left"][i])
            col_lines.append(Line(
                page=page_no, col=ci,
                x=x0 + min(d["left"][i] for i in idx),
                y=top + min(d["top"][i] for i in idx),
                bottom=top + max(d["top"][i] + d["height"][i] for i in idx),
                text=" ".join(d["text"][i] for i in idx),
            ))
        col_lines = _merge_rows(col_lines)
        lines += col_lines + _sparse_lines(img, page_no, ci, x0, x1, top, bottom, col_lines, lang)
    lines.sort(key=lambda ln: (ln.col, ln.y))
    return lines


def _merge_rows(lines):
    """
    Tesseract bəzən bir sətri iki parçaya bölür (məs: "66. ... işarəsi" və sağdakı "“?”").
    Eyni hündürlükdə, oxşar ölçülü parçalar bir sətir olur — yoxsa sağ parça əvvəlki suala yapışır.
    """
    out = []
    for ln in sorted(lines, key=lambda l: (l.y, l.x)):
        if out:
            p = out[-1]
            hp, hl = p.bottom - p.y, ln.bottom - ln.y
            overlap = min(p.bottom, ln.bottom) - max(p.y, ln.y)
            if overlap >= 0.5 * min(hp, hl) and max(hp, hl) <= 2 * max(1, min(hp, hl)):
                a, b = (p, ln) if p.x <= ln.x else (ln, p)
                out[-1] = Line(page=p.page, col=p.col, x=a.x, y=min(p.y, ln.y), bottom=max(p.bottom, ln.bottom),
                               text=f"{a.text} {b.text}")
                continue
        out.append(ln)
    return out


def _uncovered_bands(img, x0, x1, top, bottom, lines, min_height: int = 14):
    """Sütunda mürəkkəb olan, amma OCR-un heç bir sətir tapmadığı zolaqlar (cədvəl, çərçivəli variantlar)."""
    import numpy as np

    if bottom - top < 10:
        return []
    ink = (np.asarray(img.crop((x0 + 8, top, x1 - 8, bottom))) < 160).any(axis=1)
    for ln in lines:
        ink[max(0, ln.y - top - 6): max(0, ln.bottom - top + 6)] = False
    bands, start, last = [], None, None
    for i, has in enumerate(ink):
        if has:
            if start is None:
                start = i
            elif i - last > 20:
                bands.append((start, last))
                start = i
            last = i
    if start is not None:
        bands.append((start, last))
    return [(top + a, top + b) for a, b in bands if b - a >= min_height]


def _sparse_lines(img, page_no, ci, x0, x1, top, bottom, found, lang):
    """
    İkinci keçid (--psm 11, "seyrək mətn"): əsas keçid cədvəllərin yanındakı "A)", "B)" hərflərini və
    bəzən sual nömrəsini (məs: cədvəldən əvvəlki "36.") görmür. Yalnız heç bir sətir tapılmayan mürəkkəb
    zolaqlarında axtarılır və yalnız variant / sual nömrəsi sətirləri götürülür — qalan "zibil" yox.
    """
    import pytesseract

    bands = _uncovered_bands(img, x0, x1, top, bottom, found)
    if not bands:
        return []
    out = []
    # Qısa zolaq — bir sətir mətn (çox vaxt cədvəldən əvvəlki "36."): tək sətir kimi oxu
    for a, b in bands:
        if b - a > 60:
            continue
        d = pytesseract.image_to_data(img.crop((x0, a - 6, x1, b + 6)), lang=lang, config="--psm 7",
                                      output_type=pytesseract.Output.DICT)
        idx = [i for i, w in enumerate(d["text"]) if w.strip() and float(d["conf"][i]) >= 30]
        if idx:
            ln = Line(page=page_no, col=ci, x=x0 + min(d["left"][i] for i in idx), y=a, bottom=b,
                      text=" ".join(d["text"][i] for i in idx))
            if ln.is_option or (ln.number() is not None and len(d["text"][idx[0]]) <= 4):
                out.append(ln)
    bands = [(a, b) for a, b in bands if b - a > 60]
    if not bands:
        return out
    y0, y1 = max(top, bands[0][0] - 12), min(bottom, bands[-1][1] + 12)
    d = pytesseract.image_to_data(img.crop((x0, y0, x1, y1)), lang=lang, config="--psm 11",
                                  output_type=pytesseract.Output.DICT)
    words = []
    for i, word in enumerate(d["text"]):
        if not word.strip() or float(d["conf"][i]) < 30:
            continue
        wy0, wy1 = y0 + d["top"][i], y0 + d["top"][i] + d["height"][i]
        centre = (wy0 + wy1) / 2
        if any(a - 6 <= centre <= b + 6 for a, b in bands):
            words.append((wy0, wy1, x0 + d["left"][i], word))
    words.sort()
    rows = []
    for w in words:  # eyni hündürlükdəki sözlər — bir sətir
        if rows and w[0] < (rows[-1][0][0] + rows[-1][0][1]) / 2 < w[1]:
            rows[-1].append(w)
        else:
            rows.append([w])
    for row in rows:
        row.sort(key=lambda w: w[2])
        ln = Line(page=page_no, col=ci, x=row[0][2], y=min(w[0] for w in row), bottom=max(w[1] for w in row),
                  text=" ".join(w[3] for w in row))
        if ln.is_option or (ln.number() is not None and len(row[0][3]) <= 4):
            out.append(ln)
    return out


# ---------------------------------------------------------------------------
# Sualların tapılması
# ---------------------------------------------------------------------------
def _option_letters(text: str) -> set:
    return {m.translate(_LETTER_MAP) for m in _OPTION_MARK.findall(text)}


def _split_options(text: str) -> list:
    """'A) bit B) bayt C) kilobayt' -> ['bit', 'bayt', 'kilobayt'] (təxmini, yalnız axtarış üçün)."""
    parts = re.split(r"(?:^|\s)(?:[A-EАВСДЕОЫ]|\()\s?[)\]}]\s*", " " + text)
    return [p.strip() for p in parts[1:] if p.strip()]


def _bare(line) -> bool:
    """Yalnız variant hərfləri ("D)  E)") — variantların özü aşağıda şəkil/cədvəldir."""
    rest = _OPTION_MARK.sub("", line.text)
    return sum(ch.isalnum() for ch in rest) < 2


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
    state = {"instruction": None, "instr_rect": None, "instr_range": None, "last_num": 0, "section_start": 0,
             "section_has_options": False}

    def close(next_line=None):
        nonlocal current
        if current and current.get("instr_rect") and not state["instr_range"]:
            own = " ".join(ln.text for ln in current["lines"] if ln not in current["options"])
            if _OWN_TASK.search(own):  # ortaq şərtin bölməsi bitib
                if state["instr_rect"] == current["instr_rect"]:
                    state["instruction"] = state["instr_rect"] = None
                current["instr_rect"] = current["instruction"] = None
        if current:
            if next_line is not None:  # növbəti sətir — şəkil aşağı uzadılanda bundan keçməsin
                current["limit"] = (next_line.page, next_line.col, next_line.y)
            questions.append(current)
            state["section_has_options"] |= bool(current["options"])
        current = None

    def start(first, preamble):
        nonlocal current
        note_lines = [ln for ln in preamble if len(ln.text) > 25 and not _TITLE.match(ln.text)]
        if note_lines:  # şərtin bütöv bloku: qısa son sətir də ("sözü tapın.") daxil
            i, j = preamble.index(note_lines[0]), preamble.index(note_lines[-1])
            h = max(ln.bottom - ln.y for ln in note_lines)
            while i > 0 and note_lines[0].y - preamble[i - 1].bottom < 1.2 * h and not _TITLE.match(preamble[i - 1].text):
                i -= 1
            while j < len(preamble) - 1 and preamble[j + 1].y - preamble[j].bottom < 1.2 * h:
                j += 1
            note_lines = preamble[i: j + 1]
        notes = [ln.text for ln in note_lines]
        is_instruction = bool(notes) and bool(_INSTRUCTION.search(" ".join(notes)))
        num = first.number()
        if num is None or not 0 < num < 2000:
            num = state["last_num"] + 1
        if is_instruction:
            # Ortaq şərt (məs: çərçivəli "Fərqli olan sözü tapın."): bölmənin bütün suallarının şəklinin
            # üstünə qoyulur — suallarda ayrıca yazılmayıb
            state["instruction"] = " ".join(notes)[:400]
            state["instr_rect"] = (note_lines[0].page, note_lines[0].col,
                                   min(ln.y for ln in note_lines), max(ln.bottom for ln in note_lines))
            m = _RANGE.search(state["instruction"])  # "5-8-ci suallar", "questions 5-8" — yalnız o suallara
            state["instr_range"] = (int(m.group(1)), int(m.group(2))) if m and int(m.group(1)) <= num <= int(m.group(2)) else None
        if num == 1 and state["section_has_options"]:  # yeni bölmə
            state["section_start"] = len(questions)
            state["section_has_options"] = False
            if not is_instruction:
                state["instruction"] = state["instr_rect"] = state["instr_range"] = None
        if state["instr_range"] and not state["instr_range"][0] <= num <= state["instr_range"][1]:
            state["instruction"] = state["instr_rect"] = state["instr_range"] = None
        state["last_num"] = num
        current = {"num": num, "lines": [first], "options": [], "instruction": state["instruction"],
                   "instr_rect": state["instr_rect"]}

    def continues(prev, key) -> bool:
        """Əvvəlki sual əvvəlki sütunda yarımçıq qalıbmı (variantları yoxdur və ya E-yə çatmayıb)."""
        last = prev["lines"][-1]
        return (last.page, last.col) != key and _max_letter(prev["options"]) < 4

    by_column = {}
    for ln in lines:
        by_column.setdefault((ln.page, ln.col), []).append(ln)

    def typical_gap(q) -> float:
        """Sualın öz sətirləri arasındakı adi boşluq (median)."""
        gaps = sorted(b.y - a.bottom for a, b in zip(q["lines"], q["lines"][1:]) if b.y >= a.bottom)
        return gaps[len(gaps) // 2] if gaps else 0

    for key in sorted(by_column):
        col_lines = by_column[key]
        xs = sorted(ln.x for ln in col_lines if ln.is_option)
        margin = xs[len(xs) // 10] if xs else min(ln.x for ln in col_lines)
        heights = sorted(ln.bottom - ln.y for ln in col_lines)
        line_h = heights[len(heights) // 2]  # adi sətrin hündürlüyü
        close()  # sual sütun sonunda bağlanır; davamı varsa aşağıda yenidən açılır
        pending = []
        started_here = False
        prev_bottom = None
        for ln in col_lines:
            above, prev_bottom = prev_bottom, ln.bottom  # yuxarıdakı sətrin altı — şəkli yuxarı uzatmaq üçün sərhəd
            # Nömrə sətri adi mətn hündürlüyündədir; çox hündür "sətir" cədvəlin xanasıdır (məs: "50.")
            raw = ln.number() if not ln.is_option and ln.bottom - ln.y <= max(45, 2.2 * line_h) else None
            between = current is None or _max_letter(current["options"]) >= 4  # suallar arasıdır
            expected = (current["num"] if current else state["last_num"]) + 1
            # Nömrə adətən sol kənardadır; girintili nömrə (məs: "      35.") yalnız ardıcıllığa uyğundursa
            num = raw if raw is not None and (ln.x <= margin + 40 or (between and raw == expected)) else None
            if _RANGE_START.match(ln.text) and not ln.is_option:
                close(ln)  # əvvəlki sual burada bitir; bu sətir növbəti sualların ortaq şərtidir
                pending.append(ln)
                continue
            if current is not None:
                if ln.is_option:
                    current["options"].append(ln)
                    current["lines"].append(ln)
                    current["bare"] = _bare(ln)
                    continue
                prev = current["lines"][-1]
                h = max(1, ln.bottom - ln.y)
                gap = ln.y - prev.bottom
                # Variantların davamı: uzun variantın ikinci sətri və ya çoxsətirli variant (hərf cədvəli)
                close_by = gap <= max(0.6 * h, 1.6 * typical_gap(current)) or (
                    ln.x > margin + 30 and gap <= 1.5 * h)  # girintili sətir (cədvəlin növbəti sətri)
                if current["options"] and num is None and (_max_letter(current["options"]) < 4 or close_by
                                                           or current.get("bare")):
                    current["lines"].append(ln)
                    current["options"].append(ln)
                    continue
                if num == 1 and not current["options"] and not state["section_has_options"]:
                    # Bölmənin əvvəlindəki "1. ... 2. ..." təlimat sətirləri idi, sual deyil
                    del questions[state["section_start"]:]
                    current = None
                elif current["options"] or (num is not None and num == current["num"] + 1):
                    close(ln)  # variantlar bitdi və ya variantsız sualdan sonra növbəti nömrə
                else:
                    current["lines"].append(ln)
                    continue
            if num is not None:
                # Nömrə sətrinə yapışıq (üst-üstə düşən) sətirlər — kəsrin surəti, üst indeks: sualın özüdür
                glued = []
                while pending and len(glued) < 3 and pending[-1].bottom >= (glued[0].y if glued else ln.y) - 4:
                    glued.insert(0, pending.pop())
                body = [p for p in pending if p.bottom - p.y >= 14]  # başlıqdakı loqo qırıntıları deyil
                if body and not started_here and questions and not questions[-1]["options"] \
                        and continues(questions[-1], key):
                    # Əvvəlki sütundakı sualın variantları bu sütunun başındadır, amma OCR onları
                    # variant kimi tanımadı — yenə də həmin suala aiddir
                    questions[-1]["lines"] += body
                    pending = []
                start(ln, pending)
                current["lines"] += glued
                first = col_lines.index(glued[0] if glued else ln)
                current["above"] = (ln.page, ln.col, col_lines[first - 1].bottom if first else None)
                started_here = True
                pending = []
            elif ln.is_option:
                if questions and not pending and continues(questions[-1], key) or (
                        questions and pending and not questions[-1]["options"] and continues(questions[-1], key)):
                    current = questions.pop()  # əvvəlki sütundan davam
                    current["lines"] += pending + [ln]
                    current["options"].append(ln)
                    current["bare"] = _bare(ln)
                elif pending:
                    # nömrə oxunmadı: başlıqları at, qalanı sualdır
                    body = pending
                    while len(body) > 1 and (_TITLE.match(body[0].text) or body[1].y - body[0].bottom > 90):
                        body = body[1:]
                    start(body[0], pending[: pending.index(body[0])])
                    started_here = True
                    current["lines"] += body[1:] + [ln]
                    current["options"].append(ln)
                    current["bare"] = _bare(ln)
                pending = []
            else:
                pending.append(ln)
        close()
    _fix_numbers(questions)
    return [_build(q) for q in questions]


def _fix_numbers(questions) -> None:
    """
    Səhv oxunmuş nömrələr: "38." -> "50." kimi. Ardıcıllıq 37, 50, 51, 40 — aradakı iki sual
    məhz 38 və 39 olmalıdır (sol və sağ qonşu bunu təsdiqləyir). Bölmə başlanğıcları (1-ə qayıdış) toxunulmur.
    """
    nums = [q["num"] for q in questions]
    i = 1
    while i < len(nums):
        if nums[i] == nums[i - 1] + 1:
            i += 1
            continue
        left = nums[i - 1]
        for j in range(i, min(i + 4, len(nums))):  # ən çox 4 səhv nömrə ardıcıl
            right = nums[j + 1] if j + 1 < len(nums) else None
            if right is not None and right - left - 1 == j - i + 1:
                for k in range(i, j + 1):
                    nums[k] = left + (k - i + 1)
                    questions[k]["num"] = nums[k]
                break
        i += 1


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
    iq = ImageQuestion(num=q["num"], text=text.strip(), instruction=q.get("instruction"), instr_rect=q.get("instr_rect"))
    if letters:
        iq.option_count = 5  # DİM testlərində həmişə A–E; fərqlidirsə paneldə dəyişilir
        iq.options = _split_options(opt_text)[: iq.option_count]
        if len(iq.options) != iq.option_count:  # OCR variantları tam bölə bilmədi — hərflərlə əvəz et
            iq.options = list(LETTERS[: iq.option_count])
    else:
        iq.option_count = 0  # açıq tipli sual (məs: "1, 3, 5" və ya "1-c, 2-b")
    ordered = sorted(parts.items())
    limit, above = q.get("limit"), q.get("above")
    iq.parts = []
    for i, ((page, col), (y0, y1)) in enumerate(ordered):
        last = i == len(ordered) - 1
        lim = limit[2] if last and limit and (limit[0], limit[1]) == (page, col) else None
        up = above[2] if i == 0 and above and above[2] is not None and (above[0], above[1]) == (page, col) else None
        iq.parts.append((page, col, y0, y1, not last, i > 0, lim, up))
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
    """Sualın hissələrini kəsib (lazım olsa üst-üstə) PNG kimi qaytarır; q.rects-ə düzbucaqlıları yazır."""
    rects = []
    for page, col, y0, y1, to_bottom, from_top, limit, up in q.parts:
        img = pages[page]
        x0, x1 = column_boxes[page][col]
        top, bottom = bounds[page]
        if not from_top:
            # Sətrin üstündə qalan hissə (məs: kəsrin surəti "(s+2b)" OCR sətrindən yuxarıdadır)
            y0 = _extend_ink_up(img, x0, x1, y0, (up + 8) if up is not None else top)
        if not to_bottom:
            # Cədvəl/şəkil variantlarının OCR-un "görmədiyi" hissəsi (məs: cədvəlin 2-ci sətri) kəsilməsin:
            # mürəkkəb fasiləsiz davam edirsə, növbəti sətrə qədər aşağı uzat
            # sütunun sonuncu sualı: altbilgi zolağına (loqo, sayt adı, xətt) uzanma
            y1 = max(y1, _extend_ink(img, x0, x1, y1, (limit - 12) if limit else min(bottom, int(img.height * 0.92))))
        ink_end = y1
        y0, y1 = y0 - 14, y1 + 16
        if not to_bottom:  # boşluq zolağına altbilgi/ayırıcı xətt düşməsin
            y1 = min(y1, _rule_after(img, x0, x1, ink_end + 1, y1) - 2)
        if to_bottom:  # sual növbəti sütunda davam edir — şəkil/diaqram kəsilməsin, amma altbilgi xəttinə qədər
            y1 = _rule_after(img, x0, x1, y1 - 16, bottom) - 6
        if from_top:  # davam hissəsi — başlıq xəttindən sonra
            y0 = _rule_before(img, x0, x1, top, y0 + 14) + 6
        if to_bottom or from_top:  # başlıq/altbilgi zolağındakı loqo, sayt adı, səhifə nömrəsi düşməsin
            y0, y1 = _drop_margins(img, x0, x1, max(0, y0), min(img.height, y1), to_bottom, from_top)
        pad_x = 8
        rects.append((page, max(0, x0 + pad_x), max(0, int(y0)), min(img.width, x1 - pad_x), min(img.height, int(y1))))
    head = None
    if q.instr_rect:
        page, col, y0, y1 = q.instr_rect
        img = pages[page]
        x0, x1 = column_boxes[page][col]
        # çərçivəsi ilə birlikdə: yuxarı/aşağıdakı yaxın üfüqi xətlər
        above = _long_rows(img, x0, x1, max(0, y0 - 34), y0)
        below = _long_rows(img, x0, x1, y1, min(img.height, y1 + 34))
        y0 = (above[0] - 4) if above else y0 - 12
        y1 = (below[-1] + 5) if below else y1 + 12
        q.instr_box = (page, x0 + 8, max(0, y0), x1 - 8, min(img.height, y1))
        head = _trim(img.crop(q.instr_box[1:]))
    q.rects = rects  # yalnız sualın öz hissələri; şərt ayrıca (paneldə dəyişmək/silmək olur)
    return crop_rects(pages, rects, head)


def png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def crop_rects(pages, rects, head=None) -> bytes:
    """
    Səhifələrdən düzbucaqlıları kəsib üst-üstə yığır (avtomatik və paneldə əl ilə düzəltmə üçün).
    head — ən üstə qoyulan şəkil (bölmənin ortaq şərti).
    """
    from PIL import Image

    crops = [head.convert("L")] if head is not None else []
    for page, x0, y0, x1, y1 in rects:
        img = pages[page]
        crop = img.crop((max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1)))
        if len(rects) > 1 or head is not None:  # birləşmə yerində boş zolaq qalmasın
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


def _extend_ink(img, x0, x1, y_from, y_limit, max_gap: int = 26) -> int:
    """y_from-dan aşağı: aralarında max_gap-dan böyük boşluq olmayan mürəkkəb sətirlərinin sonu."""
    import numpy as np

    if y_limit - y_from < 4:
        return y_from
    ink = (np.asarray(img.crop((x0 + 8, y_from, x1 - 8, y_limit))) < 180).any(axis=1)
    last, blank = 0, 0
    for i, has in enumerate(ink):
        if has:
            last, blank = i, 0
        else:
            blank += 1
            if blank > max_gap:
                break
    return y_from + last


def _extend_ink_up(img, x0, x1, y_from, y_limit, max_gap: int = 14) -> int:
    """y_from-dan yuxarı: fasiləsiz (max_gap-dan böyük boşluq olmayan) mürəkkəbin ən üst sətri."""
    import numpy as np

    if y_from - y_limit < 4:
        return y_from
    ink = (np.asarray(img.crop((x0 + 8, y_limit, x1 - 8, y_from))) < 180).any(axis=1)[::-1]
    first, blank = 0, 0
    for i, has in enumerate(ink):
        if has:
            first, blank = i, 0
        else:
            blank += 1
            if blank > max_gap:
                break
    return y_from - first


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
def extract(data: bytes, tesseract: str = None, progress=None, page_range=None):
    """
    Skan PDF -> [ImageQuestion]. progress(page, pages) — irəliləyiş üçün (istəyə bağlı).
    page_range: (ilk, son) — yalnız bu səhifələr (1-dən sayılır).
    """
    import pytesseract

    info = status(tesseract)
    if not info["ok"]:
        raise RuntimeError(f"OCR hazır deyil: {info['error'] or 'dil faylı yoxdur'}")
    pytesseract.pytesseract.tesseract_cmd = info["cmd"]
    # Tesseract çox axınlı (OpenMP) işləyəndə, kompüter başqa işlə məşğuldursa bir sütun dəqiqələrlə
    # oxuna bilir. Bir axın — sabit və proqnozlaşdırıla bilən sürət.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    lang = _lang(info["languages"])

    pages, boxes, bounds_by_page, lines = PageStore(), {}, {}, []
    for done, (page_no, total, img) in enumerate(render_pages(data, page_range), 1):
        columns, bounds = layout(img)
        pages[page_no] = img
        boxes[page_no] = columns
        bounds_by_page[page_no] = bounds
        lines += ocr_lines(img, page_no, columns, bounds, lang)
        if progress:
            progress(done, total)
    questions = segment(lines, boxes)
    for q in questions:
        q.image = crop_question(pages, q, boxes, bounds_by_page)
    heads = {}  # bir şərt — bir şəkil (bütün sualları üçün eyni)
    for q in questions:
        if q.instr_box:
            if q.instr_box not in heads:
                heads[q.instr_box] = png(_trim(pages[q.instr_box[0]].crop(q.instr_box[1:])))
            q.instr_image = heads[q.instr_box]
    return questions, len(pages)
