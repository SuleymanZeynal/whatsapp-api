"""
PDF test bankından sualları çıxarır.

Dəstəklənən formatlar (Azərbaycanda yayılmış test bankları):
    12. Sualın mətni ...              12) ...  və ya  Sual 12. ...
    A) variant      A. variant        a) variant
    A) 5   B) 6   C) 7   D) 8   E) 9  (variantlar bir sətirdə)

Düzgün cavab bu yollarla tapılır (hansı varsa):
    • PDF-in sonunda cavab açarı:  "Cavablar"  1-A 2-C 3) B ...  (və ya rəqəmlər bir sətirdə, hərflər altında)
    • sualın altında:  "Cavab: C"  /  "Düzgün cavab: C"  /  "Answer: C"
    • düzgün variantın yanında işarə:  *A) ...   A)* ...   +B) ...   ✓C) ...
    • yükləyərkən "düzgün cavab həmişə A-dır" seçilibsə — birinci variant
Variantı olmayan, amma "Cavab: 42" yazılmış sual — açıq tipli sual sayılır.
"Read the text and answer questions 5-8" kimi oxu mətnləri həmin suallara əlavə olunur.

Skan edilmiş (şəkil) PDF-lərdə mətn yoxdur — onlar OCR ilə oxunur (quiz_bot/ocr.py):
hər sual səhifədən ŞƏKİL kimi kəsilir, istifadəçi onu olduğu kimi görür.
"""

import hashlib
import io
import re
from dataclasses import dataclass, field

LETTERS = "ABCDE"
MARKS = "*+√✓✔"

_QUESTION_START = re.compile(r"^[ \t]*(?:Sual[ \t]*)?(\d{1,4})[ \t]*[.)][ \t]*(?=\S)", re.M | re.I)
_ANSWER_LINE = re.compile(
    r"(?:^|\n)[ \t]*(?:düzgün[ \t]+cavab|doğru[ \t]+cavab|cavab|answer|correct[ \t]+answer)[ \t]*[:\-–][ \t]*(.+)",
    re.I,
)
_KEY_HEADING = re.compile(
    r"^[ \t]*(?:düzgün[ \t]+cavablar|doğru[ \t]+cavablar|cavablar|cavab[ \t]+açarı|açar|answer[ \t]*key|answers|keys?)"
    r"[ \t]*:?[ \t]*$",
    re.I | re.M,
)
_KEY_PAIR = re.compile(r"(\d{1,4})[ \t]*[-–.):][ \t]*([A-Ea-e])\b|(\d{1,4})[ \t]+([A-Ea-e])\b")
_RANGE = re.compile(r"(\d{1,4})[ \t]*[-–][ \t]*(\d{1,4})")
_FOOTER = re.compile(r"^\s*\d+\s*$|(?i:səhifə|page)|\d+\s*/\s*\d+|^\s*[A-ZƏÖÜĞÇŞİ ]{4,}\s*$")
_PASSAGE_HINT = re.compile(r"\b(read|text|passage|mətn|oxuyun|oxu)\b", re.I)


@dataclass
class Question:
    num: int
    text: str
    options: list = field(default_factory=list)
    correct: int = None          # variantın indeksi (0 = A)
    correct_text: str = None     # açıq tipli sualın cavabı
    passage: str = None          # oxu mətni (varsa)
    issues: list = field(default_factory=list)
    image: bytes = None          # skan PDF: sual səhifədən kəsilmiş şəkil kimi
    instruction: str = None      # skan PDF: bölmənin təlimatı (məs: "Qanunauyğunluğu müəyyən edin...")
    crop: list = None            # skan PDF: şəklin PDF-dəki yeri [(page, x0, y0, x1, y1)]
    cond_image: bytes = None     # skan PDF: bölmənin ortaq şərtinin şəkli (şərtlər kitabxanasına düşür)
    cond_box: list = None        # şərtin PDF-dəki yeri (page, x0, y0, x1, y1)

    @property
    def is_open(self) -> bool:
        return not self.options

    @property
    def ready(self) -> bool:
        """Testdə istifadə oluna bilərmi (mətni və düzgün cavabı var)."""
        if not self.text:
            return False
        if self.is_open:
            return bool(self.correct_text)
        return len(self.options) >= 2 and self.correct is not None and self.correct < len(self.options)

    def fingerprint(self) -> str:
        """Təkrar sualları tanımaq üçün (boşluq və hərf ölçüsündən asılı deyil)."""
        if self.image:
            return hashlib.sha1(self.image).hexdigest()
        norm = " ".join((self.text + "|" + "|".join(self.options)).casefold().split())
        return hashlib.sha1(norm.encode()).hexdigest()


@dataclass
class ParseResult:
    questions: list
    pages: int = 0
    chars: int = 0
    key_found: int = 0
    warnings: list = field(default_factory=list)
    ocr: bool = False
    page_range: tuple = None  # (ilk, son) — 1-dən sayılır; None = bütün PDF

    @property
    def scanned(self) -> bool:
        return self.pages > 0 and self.chars < 40 * self.pages


# ---------------------------------------------------------------------------
# Mətnin çıxarılması və təmizlənməsi
# ---------------------------------------------------------------------------
def page_count(data: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(data)).pages)


def parse_page_range(spec, total: int):
    """
    "120-150", "120–150", "120", "120-" (sona qədər), "-30" (əvvəldən) -> (120, 150).
    Boş -> None (bütün PDF). Səhv olarsa ValueError (mesaj istifadəçi üçündür).
    """
    spec = (spec or "").strip().replace("–", "-").replace("—", "-").replace(" ", "")
    if not spec:
        return None
    m = re.fullmatch(r"(\d*)-?(\d*)", spec)
    if not m or not (m.group(1) or m.group(2)):
        raise ValueError("Səhifə aralığını belə yaz: 120-150")
    first = int(m.group(1)) if m.group(1) else 1
    last = int(m.group(2)) if m.group(2) else (first if "-" not in spec else total)
    if first > total:
        raise ValueError(f"PDF-də cəmi {total} səhifə var — {first}-ci səhifə yoxdur.")
    if first < 1 or last < first:
        raise ValueError(f"Səhifə aralığı səhvdir: {first}-{last}")
    last = min(last, total)
    if (first, last) == (1, total):
        return None
    return first, last


def _indices(page_range, total: int) -> range:
    return range(page_range[0] - 1, page_range[1]) if page_range else range(total)


def extract_text(data: bytes, page_range=None):
    """PDF-in (və ya səhifə aralığının) mətni və oxunan səhifə sayı."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i in _indices(page_range, len(reader.pages)):
        try:
            pages.append(reader.pages[i].extract_text() or "")
        except Exception:  # noqa: BLE001 — zədəli səhifə qalanlara mane olmasın
            pages.append("")
    return "\n".join(pages), len(pages)


_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})


def clean(text: str) -> str:
    text = text.translate(_LIGATURES).replace("\r", "\n").replace(" ", " ").replace("­", "").replace("\t", " ")
    text = re.sub(r"[‐‑‒]", "-", text)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # sətir sonunda bölünmüş sözlər
    text = re.sub(r"[ ]{2,}", "  ", text)                  # iki boşluq qalır — sətirdaxili variantlar üçün işarədir
    text = re.sub(r"\n[ ]+", "\n", text)
    return text.strip()


def _squash(text: str) -> str:
    return " ".join(text.split())


# ---------------------------------------------------------------------------
# Cavab açarı
# ---------------------------------------------------------------------------
def _parse_key_section(section: str) -> dict:
    """{nömrə: [hərf, ...]} — eyni nömrə bir neçə bölmədə ola bilər."""
    key: dict = {}
    pairs = [(int(a or c), (b or d).upper()) for a, b, c, d in _KEY_PAIR.findall(section)]
    if not pairs:
        # Cədvəl: bir sətirdə nömrələr, növbəti sətirdə hərflər
        lines = [ln.split() for ln in section.splitlines() if ln.strip()]
        for nums, lets in zip(lines, lines[1:]):
            if nums and lets and all(n.isdigit() for n in nums) and all(len(x) == 1 and x.upper() in LETTERS for x in lets):
                pairs += [(int(n), x.upper()) for n, x in zip(nums, lets)]
    for num, letter in pairs:
        key.setdefault(num, []).append(letter)
    return key


def split_key(text: str):
    """Mətni (suallar, cavab açarı) hissələrinə ayırır."""
    match = None
    for m in _KEY_HEADING.finditer(text):
        match = m  # ən sonuncu başlıq — açar adətən sondadır
    if not match:
        return text, {}
    key = _parse_key_section(text[match.end():])
    if len(key) < 3:  # başlıq təsadüfi sözdür, açar deyil
        return text, {}
    return text[: match.start()], key


# ---------------------------------------------------------------------------
# Variantlar
# ---------------------------------------------------------------------------
def _find_options(block: str, inline: bool, letters: str):
    """Variant işarələrini ardıcıllıqla (A, sonra B, ...) axtarır."""
    found, pos = [], 0
    for letter in letters:
        before = r"(?:^|(?<=\s))" if inline else r"(?:^)"
        pattern = re.compile(
            before + rf"([{re.escape(MARKS)}][ ]*)?{letter}[ ]*[).][ ]*([{re.escape(MARKS)}])?",
            re.M,
        )
        m = pattern.search(block, pos)
        if not m:
            break
        found.append((m.start(), m.end(), bool(m.group(1) or m.group(2))))
        pos = m.end()
    return found


def split_options(block: str):
    """(sual mətni, [variantlar], işarələnmiş variantın indeksi, qalan mətn)."""
    best = []
    for letters in (LETTERS, LETTERS.lower()):
        for inline in (False, True):
            found = _find_options(block, inline, letters)
            if len(found) > len(best):
                best = found
        if len(best) >= 2:
            break
    if len(best) < 2:
        return block, [], None, ""

    question = block[: best[0][0]]
    options, marked, tail = [], None, ""
    for i, (start, end, is_marked) in enumerate(best):
        if i + 1 < len(best):
            body = block[end: best[i + 1][0]]
        else:
            body = block[end:]
            first, _, rest = body.partition("\n")
            body, tail = first, rest  # son variant — bir sətir; qalanı açar/oxu mətni ola bilər
            # Uzun son variantın ikinci sətri (səhifə nömrəsi / başlıq deyilsə)
            if tail.strip() and "\n" not in tail.strip() and len(tail.strip()) <= 100 and not _FOOTER.search(tail):
                body, tail = f"{first} {tail.strip()}", ""
        body = body.strip()
        if body and body[-1] in MARKS:      # "C) 18 *"
            body, is_marked = body[:-1].rstrip(), True
        if re.search(r"\((?:düzgün|doğru|correct)\)\s*$", body, re.I):
            body, is_marked = re.sub(r"\s*\((?:düzgün|doğru|correct)\)\s*$", "", body, flags=re.I), True
        if is_marked and marked is None:
            marked = i
        options.append(_squash(body))
    return question, options, marked, tail


# ---------------------------------------------------------------------------
# Əsas funksiya
# ---------------------------------------------------------------------------
def _blocks(body: str):
    """Sual bloklarını tapır: nömrələr ardıcıl olmalıdır (sual daxilindəki 1. 2. 3. siyahıları sual sayılmır)."""
    starts = []
    current = None
    for m in _QUESTION_START.finditer(body):
        num = int(m.group(1))
        if current is not None:
            prev_num, prev_start = current
            block_so_far = body[prev_start: m.start()]
            has_options = len(split_options(block_so_far)[1]) >= 2 or bool(_ANSWER_LINE.search(block_so_far))
            if not has_options and num == 1 and len(starts) == 1:
                starts.pop()  # birinci "1." təlimat sətri idi (məs: "1. Testdə 25 sual var")
            elif not has_options or num not in (prev_num + 1, 1):
                continue
        current = (num, m.end())
        starts.append((num, m.start(), m.end()))
    preamble = body[: starts[0][1]] if starts else body
    blocks = []
    for i, (num, start, end) in enumerate(starts):
        stop = starts[i + 1][1] if i + 1 < len(starts) else len(body)
        blocks.append((num, body[end:stop]))
    return preamble, blocks


def _passage_targets(text: str, next_num: int):
    """Oxu mətni hansı suallara aiddir: "questions 5-8" -> 5..8, yoxsa yalnız növbəti sual."""
    m = _RANGE.search(text[:300])
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a <= next_num <= b and b - a <= 15:
            return set(range(a, b + 1))
    return {next_num}


def parse_text(text: str, first_is_correct: bool = False) -> ParseResult:
    text = clean(text)
    body, key = split_key(text)
    preamble, blocks = _blocks(body)
    result = ParseResult(questions=[], key_found=len(key))
    key_used: dict = {}
    passage, passage_for = None, set()

    def take_passage(raw: str, next_num: int):
        nonlocal passage, passage_for
        raw = raw.strip()
        # Kiçik qalıqlar (səhifə nömrəsi, başlıq) oxu mətni deyil
        if len(raw) > 120 and _PASSAGE_HINT.search(raw[:200]):
            passage, passage_for = raw, _passage_targets(raw, next_num)

    if blocks:
        take_passage(preamble, blocks[0][0])

    for idx, (num, block) in enumerate(blocks):
        answer_text = None
        m = _ANSWER_LINE.search(block)
        if m:
            answer_text = m.group(1).strip()
            block = block[: m.start()] + "\n" + block[m.end():]

        q_text, options, marked, tail = split_options(block)
        if not options:  # açıq tipli sual
            q_text, tail = block, ""
        q = Question(num=num, text=_squash(q_text), options=options)

        if passage and num in passage_for:
            q.passage = _squash(passage) if len(passage) < 3500 else _squash(passage[:3500]) + " …"

        # Düzgün cavab
        occurrence = key_used.get(num, 0)
        key_used[num] = occurrence + 1
        key_letters = key.get(num) or []
        key_letter = key_letters[occurrence] if occurrence < len(key_letters) else (key_letters[-1] if key_letters else None)
        if options:
            letter = None
            m_letter = re.match(r"([A-Ea-e])(?:[).]|\s|$)", answer_text or "")
            if m_letter:
                letter = m_letter.group(1).upper()
            elif key_letter:
                letter = key_letter
            if letter and LETTERS.index(letter) < len(options):
                q.correct = LETTERS.index(letter)
            elif marked is not None:
                q.correct = marked
            elif first_is_correct:
                q.correct = 0
            else:
                q.issues.append("düzgün cavab tapılmadı")
            if len(options) < 4:
                q.issues.append(f"cəmi {len(options)} variant")
            if any(not o for o in options):
                q.issues.append("boş variant")
        else:
            if answer_text:
                q.correct_text = answer_text
            else:
                q.issues.append("variant tapılmadı")
        if not q.text:
            q.issues.append("sualın mətni boşdur")

        result.questions.append(q)
        next_num = blocks[idx + 1][0] if idx + 1 < len(blocks) else None
        if tail and next_num is not None:
            take_passage(tail, next_num)

    if key and not any(q.correct is not None for q in result.questions if q.options):
        result.warnings.append("Cavab açarı tapıldı, amma sual nömrələri ilə uyğun gəlmədi.")
    return result


def parse_pdf(data: bytes, first_is_correct: bool = False, ocr_mode: str = "auto",
              tesseract: str = None, progress=None, page_range=None) -> ParseResult:
    """
    ocr_mode: "auto" — mətn yoxdursa (skan PDF) OCR ilə şəkil-suallar; "force" — həmişə şəkil;
    "off" — yalnız mətn.
    page_range: (ilk, son) — yalnız bu səhifələr oxunur (1-dən sayılır, son daxil).
    """
    result = _parse_pdf(data, first_is_correct, ocr_mode, tesseract, progress, page_range)
    result.page_range = page_range
    return result


def _parse_pdf(data, first_is_correct, ocr_mode, tesseract, progress, page_range) -> ParseResult:
    text, pages = extract_text(data, page_range)
    scanned = len(text.strip()) < 40 * max(pages, 1)
    if ocr_mode == "force" or (ocr_mode == "auto" and scanned):
        from quiz_bot import ocr

        info = ocr.status(tesseract)
        if not info["ok"]:
            result = ParseResult(questions=[], pages=pages, chars=len(text.strip()))
            result.warnings.append(
                "Bu PDF skan edilmiş (şəkil) PDF-dir — oxumaq üçün OCR (Tesseract) lazımdır, amma tapılmadı"
                f" ({info['error']}). Panel → Testlər → OCR bölməsində necə quraşdırılacağı yazılıb."
            )
            return result
        found, pages = ocr.extract(data, tesseract, progress, page_range)
        result = ParseResult(questions=[], pages=pages, chars=len(text.strip()), ocr=True)
        for iq in found:
            q = Question(num=iq.num, text=iq.text, options=iq.options, image=iq.image, instruction=iq.instruction,
                         crop=[list(r) for r in iq.rects], cond_image=iq.instr_image,
                         cond_box=list(iq.instr_box) if iq.instr_box else None)
            if q.options and first_is_correct:
                q.correct = 0
            result.questions.append(q)
        if not found:
            result.warnings.append("OCR səhifələrdə sual tapmadı (suallar \"1.\" kimi nömrələnməli, variantlar \"A)\" ilə).")
        return result

    result = parse_text(text, first_is_correct)
    result.pages = pages
    result.chars = len(text.strip())
    if not result.questions:
        result.warnings.append("Sual tapılmadı — PDF-in formatı tanınmadı (suallar \"1.\" və ya \"1)\" ilə başlamalıdır).")
    return result
