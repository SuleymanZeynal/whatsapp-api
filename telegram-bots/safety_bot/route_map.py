"""
Səfərdə keçilən yolu xəritə şəklinə çevirir (kontaktlara həyəcan zamanı göndərilir).

Xəritə OpenStreetMap plitələrindən yığılır, üstünə yol (mavi xətt), başlanğıc (yaşıl)
və son yer (qırmızı) çəkilir. Plitələr yalnız həyəcan zamanı yüklənir — OSM-in pulsuz
serveri üçün bu, icazə verilən az istifadədir. Başqa xəritə provayderi üçün:
    SAFETY_TILE_URL="https://.../{z}/{x}/{y}.png?key=..."
"""

import io
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from PIL import Image, ImageDraw, ImageFont

TILE_URL = os.environ.get("SAFETY_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
# OSM qaydası: sorğular tanınan User-Agent ilə göndərilməlidir
USER_AGENT = os.environ.get("SAFETY_TILE_UA", "EveCatdimTelegramBot/1.0 (personal safety bot)")
ATTRIBUTION = "© OpenStreetMap contributors"

TILE = 256
WIDTH, HEIGHT = 960, 720
PAD = 90                 # yol kənarlara yapışmasın
MAX_ZOOM = 17
SINGLE_ZOOM = 16         # tək nöqtə olanda
SCALE = 2                # xətlər hamar olsun deyə 2x çəkilib kiçildilir

ROUTE = (37, 99, 235, 255)
START = (22, 163, 74, 255)
END = (220, 38, 38, 255)
WHITE = (255, 255, 255, 255)

_cache: dict = {}
_cache_lock = threading.Lock()
_CACHE_MAX = 300


def pixel(lat: float, lon: float, zoom: int):
    """Coğrafi nöqtənin Web Mercator piksel koordinatı (bütün dünya xəritəsində)."""
    size = TILE * 2 ** zoom
    lat = max(min(lat, 85.0511), -85.0511)
    s = math.sin(math.radians(lat))
    x = (lon + 180.0) / 360.0 * size
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * size
    return x, y


def fit_zoom(points) -> int:
    """Bütün yolun şəkilə sığdığı ən yaxın miqyas."""
    for zoom in range(MAX_ZOOM, 1, -1):
        xs, ys = zip(*(pixel(lat, lon, zoom) for lat, lon in points))
        if max(xs) - min(xs) <= WIDTH - 2 * PAD and max(ys) - min(ys) <= HEIGHT - 2 * PAD:
            return min(zoom, SINGLE_ZOOM) if len(set(points)) == 1 else zoom
    return 2


def fetch_tile(zoom: int, x: int, y: int):
    """Bir xəritə plitəsi (yaddaşda saxlanır). Alınmasa None."""
    key = (zoom, x, y)
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    try:
        resp = requests.get(TILE_URL.format(z=zoom, x=x, y=y), headers={"User-Agent": USER_AGENT}, timeout=(5, 10))
        if resp.status_code != 200:
            return None
        tile = Image.open(io.BytesIO(resp.content)).convert("RGB")
    except Exception:  # noqa: BLE001 — bir plitə alınmasa xəritə yenə çəkilir
        return None
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = tile
    return tile


def _font(size: int):
    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # köhnə Pillow
        return ImageFont.load_default()


def _dot(draw, center, radius, color, ring=0):
    x, y = center
    if ring:
        draw.ellipse((x - radius - ring, y - radius - ring, x + radius + ring, y + radius + ring), fill=WHITE)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)


def render(points, fetch=None):
    """
    points: [(lat, lon), ...] — köhnədən yeniyə. JPEG baytları qaytarır;
    heç bir xəritə plitəsi alınmasa None (onda kontaktlara yalnız lokasiya gedir).
    """
    if not points:
        return None
    fetch = fetch or fetch_tile
    zoom = fit_zoom(points)
    pix = [pixel(lat, lon, zoom) for lat, lon in points]
    xs, ys = zip(*pix)
    left = (min(xs) + max(xs)) / 2 - WIDTH / 2
    top = (min(ys) + max(ys)) / 2 - HEIGHT / 2

    world = 2 ** zoom
    tiles = [
        (tx, ty)
        for tx in range(math.floor(left / TILE), math.floor((left + WIDTH - 1) / TILE) + 1)
        for ty in range(math.floor(top / TILE), math.floor((top + HEIGHT - 1) / TILE) + 1)
    ]
    # OSM qaydası: eyni anda ən çox 2 bağlantı
    with ThreadPoolExecutor(max_workers=2) as pool:
        images = list(pool.map(lambda t: fetch(zoom, t[0] % world, t[1]) if 0 <= t[1] < world else None, tiles))
    if not any(images):
        return None

    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (229, 227, 223, 255))
    for (tx, ty), tile in zip(tiles, images):
        if tile is not None:
            canvas.paste(tile, (round(tx * TILE - left), round(ty * TILE - top)))

    overlay = Image.new("RGBA", (WIDTH * SCALE, HEIGHT * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    route = [((x - left) * SCALE, (y - top) * SCALE) for x, y in pix]
    if len(route) > 1:
        draw.line(route, fill=WHITE, width=11 * SCALE, joint="curve")
        draw.line(route, fill=ROUTE, width=6 * SCALE, joint="curve")
        _dot(draw, route[0], 7 * SCALE, START, ring=3 * SCALE)
    end = route[-1]
    _dot(draw, end, 20 * SCALE, (220, 38, 38, 60))      # hale
    _dot(draw, end, 9 * SCALE, END, ring=4 * SCALE)
    overlay = overlay.resize((WIDTH, HEIGHT), Image.LANCZOS)
    canvas = Image.alpha_composite(canvas, overlay)

    # OSM lisenziyası: müəllif qeydi şəkildə görünməlidir
    draw = ImageDraw.Draw(canvas)
    font = _font(14)
    box = draw.textbbox((0, 0), ATTRIBUTION, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    draw.rectangle((WIDTH - w - 16, HEIGHT - h - 14, WIDTH, HEIGHT), fill=(255, 255, 255, 255))
    draw.text((WIDTH - w - 8, HEIGHT - h - 8 - box[1]), ATTRIBUTION, font=font, fill=(60, 60, 60, 255))

    out = io.BytesIO()
    canvas.convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue()
