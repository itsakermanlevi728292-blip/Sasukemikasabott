import asyncio
import glob
import io
import os
import random
import re
import time
from collections import deque

import aiohttp
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from youtubesearchpython.__future__ import VideosSearch

from SHUKLAMUSIC import app

# Templates yahan daalo (jitni chaho, har baar random ek aayega)
TEMPLATE_DIRS = ["SHUKLAMUSIC/assets/templates", "assets/templates"]
FONT_PATHS = [
    "SHUKLAMUSIC/assets/thumb_font.ttf",
    "assets/thumb_font.ttf",
    # thumb_font.ttf na ho to repo ki ye fonts try hongi
    "SHUKLAMUSIC/assets/font2.ttf",
    "SHUKLAMUSIC/assets/font.ttf",
    "SHUKLAMUSIC/assets/font3.ttf",
]
CACHE = "cache"

# True  = upar PFP, neeche song thumbnail
# False = upar song thumbnail, neeche PFP
SWAP = True

# videoid -> user_id (kisne song play kiya)
REQUESTERS = {}
_CIRCLES = {}


def register_requester(videoid, user_id):
    REQUESTERS[videoid] = user_id


# ---------------- template cache ----------------
_TEMPLATES = {}


def load_template(path):
    """Template ek baar khulta hai, 1280px tak chhota hota hai aur memory me rehta hai"""
    if path not in _TEMPLATES:
        img = Image.open(path).convert("RGB")
        if img.width > 1280:
            img = img.resize((1280, int(img.height * 1280 / img.width)), Image.LANCZOS)
        _TEMPLATES[path] = img
    return _TEMPLATES[path].copy()


# ---------------- template ke gol frames dhundhna ----------------
def find_circles(path):
    if path in _CIRCLES:
        return _CIRCLES[path]
    img = load_template(path)
    W, H = img.size
    s = 4
    small = np.asarray(img.resize((W // s, H // s), Image.BILINEAR)).astype(int)
    mask = small.max(axis=2) < 55
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    found = []
    for y0 in range(h):
        for x0 in range(w):
            if not mask[y0, x0] or seen[y0, x0]:
                continue
            q = deque([(y0, x0)])
            seen[y0, x0] = True
            pts = []
            while q:
                y, x = q.popleft()
                pts.append((y, x))
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            if len(pts) < 400:
                continue
            ys = [p[0] for p in pts]
            xs = [p[1] for p in pts]
            bw, bh = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
            fill = len(pts) / (np.pi * bw * bh / 4)
            if 0.85 < bw / bh < 1.18 and fill > 0.8 and bw > 25:
                cx = (max(xs) + min(xs)) / 2 * s + s / 2
                cy = (max(ys) + min(ys)) / 2 * s + s / 2
                found.append((int(cx), int(cy), int((bw + bh) / 4 * s)))
    _CIRCLES[path] = sorted(found, key=lambda c: c[1])
    return _CIRCLES[path]


# ---------------- helpers ----------------
def clean_title(title):
    """Sirf song ka naam: | - ( ) [ ] ke baad ka hissa aur 'official video' hata deta hai"""
    parts = [p for p in re.split(r"\s[|\-–—]\s|\||\.{2,}|…", title) if p.strip()]
    # singers ke naam (comma wale) chhod ke gaane ka naam chuno
    t = next((p for p in parts if "," not in p and "&" not in p), parts[0] if parts else title)
    t = re.sub(r"[\(\[\{].*?[\)\]\}]", "", t)
    t = re.sub(
        r"\b(official|video|audio|lyrical|lyrics|full song|song|hd|4k|music video)\b",
        "", t, flags=re.I,
    )
    t = re.sub(r"\s+", " ", t).strip(" -–—|:")
    t = t or title.strip()
    words = t.split()
    if len(words) > 5 or len(t) > 32:
        t = ""
        for w in words[:5]:
            if len(t) + len(w) + 1 > 32:
                break
            t = f"{t} {w}".strip()
    return t or title.strip()[:32]


def _font(size):
    for p in FONT_PATHS:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _trim_bars(img):
    """YouTube thumbnail ki upar-neeche / side ki kali patti hatata hai"""
    img = img.convert("RGB")
    a = np.asarray(img.convert("L")).astype(int)
    rows = np.where(a.mean(axis=1) > 14)[0]
    cols = np.where(a.mean(axis=0) > 14)[0]
    if len(rows) < 10 or len(cols) < 10:
        return img
    t, b, l, rr = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    if (t < img.height * 0.3 and img.height - b < img.height * 0.3
            and l < img.width * 0.3 and img.width - rr < img.width * 0.3):
        return img.crop((l, t, rr, b))
    return img


def _circle_photo(img, cx, cy, r, canvas):
    r = r + 10  # frame ke kinare chhupane ke liye
    d = r * 2
    img = _trim_bars(img)
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((d, d), Image.LANCZOS)
    mask = Image.new("L", (d * 4, d * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d * 4 - 1, d * 4 - 1), fill=255)
    mask = mask.resize((d, d), Image.LANCZOS)
    canvas.paste(img, (cx - r, cy - r), mask)


def _letter_avatar(name):
    img = Image.new("RGB", (400, 400), (40, 70, 140))
    d = ImageDraw.Draw(img)
    d.text((200, 200), (name or "?")[:1].upper(), font=_font(220), fill="white", anchor="mm")
    return img


def _accent(base, cx, cy, r):
    """Frame ki ring ka chamakta colour (pill ka border isi se match hoga)"""
    a = np.asarray(base.convert("RGB")).astype(int)
    h, w = a.shape[:2]
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ring = a[(dist > r + 8) & (dist < r + 40)]
    if len(ring) == 0:
        return (150, 200, 255)
    bright = ring[np.argsort(ring.sum(axis=1))[-max(10, len(ring) // 8):]]
    return tuple(int(v) for v in bright.mean(axis=0))


def compose(template_path, song_img, user_img, title):
    base = load_template(template_path)
    W, H = base.size
    circles = find_circles(template_path)
    if len(circles) < 2:
        return None
    upper, lower = circles[0], circles[-1]
    (tx, ty, tr), (ux, uy, ur) = (lower, upper) if SWAP else (upper, lower)
    # title ke peeche sirf ek chhoti dark pill (baaki image poori dikhegi)
    accent = _accent(base, lower[0], lower[1], lower[2])
    base = base.convert("RGBA")
    max_w = int(W * 0.42)
    size = int(H * 0.07)
    font = _font(size)
    d = ImageDraw.Draw(base)
    while d.textlength(title, font=font) > max_w and size > 28:
        size -= 2
        font = _font(size)
    while d.textlength(title, font=font) > max_w and len(title) > 3:
        title = title[:-2].rstrip() + "…"
    cx, cy = int(W * 0.495), int(H * 0.885)
    tw = d.textlength(title, font=font)
    pw = max(tw + W * 0.07, W * 0.33) / 2   # purana text dhakne ke liye minimum chaudai
    ph = H * 0.068
    pill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(pill).rounded_rectangle(
        (cx - pw, cy - ph, cx + pw, cy + ph), int(ph), fill=(6, 8, 18, 238),
        outline=accent + (230,), width=3,
    )
    glow = pill.filter(ImageFilter.GaussianBlur(12))
    base = Image.alpha_composite(base, glow)
    base = Image.alpha_composite(base, pill)
    ImageDraw.Draw(base).text((cx, cy), title, font=font, fill=(255, 255, 255, 255), anchor="mm")
    base = base.convert("RGB")
    _circle_photo(song_img, tx, ty, tr, base)
    _circle_photo(user_img, ux, uy, ur, base)
    return base


# ---------------- network ----------------
async def _download(url):
    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as resp:
            if resp.status == 200:
                return Image.open(io.BytesIO(await resp.read()))
    return None


async def _user_photo(user_id):
    try:
        user = await asyncio.wait_for(app.get_users(user_id), 8)
        name = user.first_name
        if user.photo:
            path = await asyncio.wait_for(
                app.download_media(user.photo.big_file_id, file_name=f"{CACHE}/u{user_id}.jpg"), 8
            )
            return Image.open(path), name
        return _letter_avatar(name), name
    except Exception:
        return _letter_avatar("?"), "?"


async def get_thumb(videoid):
    os.makedirs(CACHE, exist_ok=True)
    user_id = REQUESTERS.get(videoid)
    out = f"{CACHE}/{videoid}_{user_id}.jpg"
    if os.path.isfile(out):
        return out

    t0 = time.time()

    async def song_info():
        try:
            results = VideosSearch(f"https://www.youtube.com/watch?v={videoid}", limit=1)
            for r in (await asyncio.wait_for(results.next(), 8))["result"]:
                return r["title"], await _download(r["thumbnails"][0]["url"].split("?")[0])
        except Exception:
            pass
        return "Unknown", None

    async def user_info():
        if not user_id:
            return _letter_avatar("♪"), ""
        return await _user_photo(user_id)

    # dono kaam ek saath (pehle ek ke baad ek hote the)
    (title, song_img), (user_img, _) = await asyncio.gather(song_info(), user_info())
    if song_img is None:
        for q in ("maxresdefault", "hqdefault"):
            try:
                song_img = await _download(f"https://i.ytimg.com/vi/{videoid}/{q}.jpg")
                if song_img:
                    break
            except Exception:
                pass
    if song_img is None:
        return "https://telegra.ph/file/ac5a9bdc4a4b7f2bba9ea.jpg"

    # YouTube ki original thumbnail (agar template na mile to yehi jayegi)
    fallback = f"{CACHE}/{videoid}.jpg"
    song_img.convert("RGB").save(fallback)

    templates = []
    for folder in TEMPLATE_DIRS:
        templates += glob.glob(f"{folder}/*.jpg") + glob.glob(f"{folder}/*.png")
    # assets ke andar kahin bhi "template*.jpg/png" naam ki image mil jaye
    for root in ("SHUKLAMUSIC/assets", "assets"):
        for ext in ("jpg", "jpeg", "png"):
            templates += glob.glob(f"{root}/**/template*.{ext}", recursive=True)
    # 2-byte wali khaali ya kharab files skip
    templates = [p for p in dict.fromkeys(templates) if os.path.getsize(p) > 5000]
    if not templates:
        return fallback
    random.shuffle(templates)
    loop = asyncio.get_running_loop()
    for path in templates:
        try:
            # bhaari kaam alag thread me, taaki bot na atke
            result = await loop.run_in_executor(
                None, compose, path, song_img, user_img, clean_title(title)
            )
            if result:
                result.save(out, quality=90)
                print(f"Thumbnail ready in {time.time() - t0:.1f}s")
                return out
        except Exception as ex:
            print(f"Thumbnail template failed ({path}): {ex}")
    return fallback
