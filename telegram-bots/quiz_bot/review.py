"""
Səhvlərin icmalı: hər səhv/boş sual bir "kart" şəklidir — sualın özü (PDF-dəki şəkil və ya mətn +
variantlar), istifadəçinin cavabı (qırmızı) və düzgün cavab (yaşıl).

• PDF — bütün kartlar A4 səhifələrə yığılır (telefonda da, çapda da oxunaqlı)
• Telegram-da bir-bir baxmaq üçün tək kart (PNG)
"""

import io
import os

A4 = (1240, 1754)          # 150 dpi
MARGIN = 60
CARD_W = A4[0] - 2 * MARGIN
PAD = 28
_FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")

INK = (15, 23, 42)
MUTED = (100, 116, 139)
BORDER = (226, 232, 240)
RED, RED_SOFT = (220, 38, 38), (254, 236, 236)
GREEN, GREEN_SOFT = (5, 150, 105), (232, 248, 241)
GRAY_SOFT = (241, 245, 249)
LETTERS = "ABCDE"

_font_cache = {}


def font(size: int, bold: bool = False):
    from PIL import ImageFont

    key = (size, bold)
    if key not in _font_cache:
        names = (["DejaVuSans-Bold.ttf", "arialbd.ttf"] if bold else ["DejaVuSans.ttf", "arial.ttf"])
        paths = [os.path.join(_FONTS_DIR, names[0]), os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", names[1])]
        for path in paths:
            try:
                _font_cache[key] = ImageFont.truetype(path, size)
                break
            except OSError:
                continue
        else:
            _font_cache[key] = ImageFont.load_default(size)
    return _font_cache[key]


def wrap(text: str, fnt, width: int) -> list:
    """Mətni piksel eninə görə sətirlərə bölür (uzun sözlər də bölünür)."""
    lines = []
    for para in (text or "").split("\n"):
        line = ""
        for word in para.split():
            trial = f"{line} {word}".strip()
            if fnt.getlength(trial) <= width:
                line = trial
                continue
            if line:
                lines.append(line)
            while fnt.getlength(word) > width:  # çox uzun söz / link
                cut = len(word)
                while cut > 1 and fnt.getlength(word[:cut]) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


class _Canvas:
    """Kartı yuxarıdan aşağı "yığmaq" üçün: hər blok hündürlüyü bilinəndən sonra çəkilir."""

    def __init__(self):
        self.blocks = []  # (height, draw_fn(img, draw, y))

    def add(self, height, fn):
        self.blocks.append((height, fn))

    def text(self, text, fnt, color=INK, gap=6, x=0, width=None):
        width = width or CARD_W - 2 * PAD - x
        lines = wrap(text, fnt, width)
        lh = int(fnt.size * 1.35)

        def draw(img, d, y):
            for i, ln in enumerate(lines):
                d.text((PAD + x, y + i * lh), ln, font=fnt, fill=color)
        self.add(lh * len(lines) + gap, draw)

    def space(self, h):
        self.add(h, lambda img, d, y: None)

    def render(self):
        from PIL import Image, ImageDraw

        height = sum(h for h, _ in self.blocks) + PAD
        img = Image.new("RGB", (CARD_W, height), "white")
        d = ImageDraw.Draw(img)
        y = PAD
        for h, fn in self.blocks:
            fn(img, d, y)
            y += h
        d.rounded_rectangle((0, 0, CARD_W - 1, height - 1), radius=18, outline=BORDER, width=2)
        return img


def _pill(d, x, y, text, fg, bg, fnt):
    w = int(fnt.getlength(text)) + 28
    d.rounded_rectangle((x, y, x + w, y + fnt.size + 16), radius=(fnt.size + 16) // 2, fill=bg)
    d.text((x + 14, y + 7), text, font=fnt, fill=fg)
    return x + w + 10


def card(item: dict):
    """
    item: num, status ("wrong" | "blank"), subject, instruction, passage, text, image (bytes|None),
          options [(letter, text)], mine (hərf / mətn / None), right (hərf / mətn).
    """
    from PIL import Image

    c = _Canvas()
    f_small, f_body, f_bold, f_head = font(22), font(27), font(27, True), font(30, True)

    def header(img, d, y):
        d.text((PAD, y + 4), f"Question {item['num']}", font=f_head, fill=INK)
        x = PAD + int(f_head.getlength(f"Question {item['num']}")) + 18
        if item["status"] == "blank":
            x = _pill(d, x, y, "Not answered", MUTED, GRAY_SOFT, f_small)
        else:
            x = _pill(d, x, y, "Wrong", RED, RED_SOFT, f_small)
        if item.get("subject"):
            d.text((x + 4, y + 8), item["subject"], font=f_small, fill=MUTED)
    c.add(f_head.size + 30, header)

    if item.get("instruction") and not item.get("image"):  # şəkilli sualda şərt şəklin içindədir
        c.text(item["instruction"], font(22), MUTED, gap=10)
    if item.get("passage"):
        passage = item["passage"] if len(item["passage"]) <= 1800 else item["passage"][:1800] + " …"
        c.text(passage, font(23), (51, 65, 85), gap=14)

    if item.get("image"):
        pic = Image.open(io.BytesIO(item["image"])).convert("RGB")
        avail = CARD_W - 2 * PAD
        scale = min(avail / pic.width, 1.1)  # skan 200 dpi, səhifə 150 dpi — bir az böyük, amma yer itməsin
        pic = pic.resize((int(pic.width * scale), int(pic.height * scale)), Image.LANCZOS)
        c.add(pic.height + 18, lambda img, d, y: img.paste(pic, (PAD, y)))
    else:
        c.text(item.get("text") or "", f_bold, gap=16)
        for letter, text in item.get("options") or []:
            is_right, is_mine = letter == item["right"], letter == item.get("mine")
            lines = wrap(f"{letter}) {text}", f_bold if (is_right or is_mine) else f_body, CARD_W - 2 * PAD - 70)
            lh = int(f_body.size * 1.35)
            h = lh * len(lines) + 16

            def draw(img, d, y, lines=lines, h=h, is_right=is_right, is_mine=is_mine, lh=lh):
                if is_right or is_mine:
                    d.rounded_rectangle((PAD - 10, y, CARD_W - PAD + 10, y + h - 6), radius=10,
                                        fill=GREEN_SOFT if is_right else RED_SOFT)
                color = GREEN if is_right else RED if is_mine else INK
                for i, ln in enumerate(lines):
                    d.text((PAD + 4, y + 6 + i * lh), ln, font=f_bold if (is_right or is_mine) else f_body, fill=color)
                mark = "✓" if is_right else "✗" if is_mine else ""
                if mark:
                    d.text((CARD_W - PAD - 34, y + 6), mark, font=f_head, fill=color)
            c.add(h + 4, draw)

    # cavablar: qırmızı — sənin, yaşıl — düzgün (sığmırsa iki sətirdə)
    mine = item.get("mine")
    mine_label = (f"Your answer: {mine}" if mine else "You didn't answer")[:60]
    right_label = f"Correct answer: {item['right']}"[:60]
    two_rows = f_body.getlength(mine_label) + f_body.getlength(right_label) + 76 > CARD_W - 2 * PAD

    def answers(img, d, y):
        d.line((PAD, y, CARD_W - PAD, y), fill=BORDER, width=2)
        x = _pill(d, PAD, y + 16, mine_label, RED if mine else MUTED, RED_SOFT if mine else GRAY_SOFT, f_body)
        if two_rows:
            _pill(d, PAD, y + 16 + f_body.size + 26, right_label, GREEN, GREEN_SOFT, f_body)
        else:
            _pill(d, x, y + 16, right_label, GREEN, GREEN_SOFT, f_body)

    c.add(16 + (f_body.size + 26) * (2 if two_rows else 1) + 6, answers)
    return c.render()


def card_png(item: dict) -> bytes:
    """Telegram-da göstərmək üçün tək kart (ağ fonla)."""
    from PIL import Image

    img = card(item)
    out = Image.new("RGB", (img.width + 40, img.height + 40), (248, 250, 252))
    out.paste(img, (20, 20))
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def pdf(items: list, title: str, subtitle: str = "") -> bytes:
    """Bütün kartlar A4 səhifələrdə. Səhifəyə sığmayan böyük kart kiçildilir."""
    from PIL import Image, ImageDraw

    pages, page, y = [], None, 0

    def new_page():
        nonlocal page, y
        page = Image.new("RGB", A4, "white")
        pages.append(page)
        y = MARGIN
        d = ImageDraw.Draw(page)
        d.text((MARGIN, A4[1] - 44), f"{len(pages)}", font=font(20), fill=MUTED)

    new_page()
    d = ImageDraw.Draw(page)
    d.text((MARGIN, y), title, font=font(40, True), fill=INK)
    y += 56
    if subtitle:
        d.text((MARGIN, y), subtitle, font=font(24), fill=MUTED)
        y += 40
    y += 16
    bottom = A4[1] - 70
    for item in items:
        img = card(item)
        if img.height > bottom - MARGIN:
            scale = (bottom - MARGIN) / img.height
            img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
        if y + img.height > bottom:
            new_page()
        page.paste(img, (MARGIN, y))
        y += img.height + 26
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:], resolution=150, quality=88,
                  title=title, author="Master's exam bot")
    return buf.getvalue()
