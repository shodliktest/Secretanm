#!/usr/bin/env python3
"""
split_doskada.py (v3) — yuqorida video, pastda qora-yashil doskada karaoke subtitr.

Imkoniyatlar:
  * istalgan video nisbati (16:9, 9:16, 1:1): "sig'dirish" yoki "to'ldirish (kesish)"
  * uzun gaplar avtomatik qatorlarga o'raladi (2-3 qator), tarjima ham o'raladi
  * so'zma-so'z karaoke: aytilgan so'z oq, joriy so'z sariq ramkada, keyingilari xira
  * video ostida jonli progress chizig'i
  * chalk-draw intro (sarlavha va izoh sozlanadi) va @handle obuna outrosi
  * rotatsiya metadata'si (telefon videolari) va ovozsiz videolar qo'llab-quvvatlanadi

CLI:
  python3 split_doskada.py --video in.mp4 --subs subs.json --out out.mp4
Streamlit ilovasi shu modulning render_video() / render_preview() funksiyalarini ishlatadi.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
FONTS_DIR = ASSETS / "fonts"

CHALK_WHITE = (244, 247, 241)
CHALK_SOFT = (160, 182, 170)
CHALK_UZ = (178, 214, 198)
CHALK_YELLOW = (250, 220, 92)
CHALK_LIME = (182, 255, 110)
CHALK_GREEN = (125, 235, 145)
CARD_FILL = (255, 255, 255, 20)
CARD_BORDER = (165, 225, 180, 135)
WINDOW_BG = (8, 15, 11)

Progress = Optional[Callable[[float, str], None]]


# ───────────────────────────── matn yordamchilari ─────────────────────────────

def normalize_uz(s: str) -> str:
    s = re.sub(r"([OoGg])['`‘’ʹʼʻ]", r"\1ʻ", s)
    s = s.replace("'", "ʼ")
    return s


def font_safe(text: str, style: str) -> str:
    """Caveat shriftida ʻ (U+02BB) yo'q: chalk uslubida ʼ ga almashtiramiz."""
    return text.replace("ʻ", "ʼ") if style == "chalk" else text


def strip_punct(word: str) -> str:
    return re.sub(r"^[^\wʻʼ']+|[^\wʻʼ']+$", "", word.lower())


_FONT_CACHE: Dict[Tuple[str, bool, int], ImageFont.FreeTypeFont] = {}


def pick_font(style: str, bold: bool, size: int) -> ImageFont.FreeTypeFont:
    key = (style, bold, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates: List[str] = []
    if style == "chalk":
        candidates.append(str(FONTS_DIR / ("Caveat-Bold.ttf" if bold else "Caveat-Regular.ttf")))
    else:
        candidates.append(str(FONTS_DIR / ("Inter-Bold.otf" if bold else "Inter-Medium.otf")))
        candidates += (
            [
                "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/opentype/inter/Inter-Medium.otf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            ]
        )
    candidates.append(str(FONTS_DIR / ("Caveat-Bold.ttf" if bold else "Caveat-Regular.ttf")))
    font = None
    for path in candidates:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size)
                break
            except Exception:
                continue
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


# ───────────────────────────── ma'lumot modeli ─────────────────────────────

@dataclass
class WordTiming:
    text: str
    start: float
    end: float
    gloss: Optional[str] = None


@dataclass
class Segment:
    start: float
    end: float
    en: str
    uz: str
    words: List[WordTiming] = field(default_factory=list)


def _words_for(item: dict, start: float, end: float, en: str, gloss_map: Dict[str, str]) -> List[WordTiming]:
    words: List[WordTiming] = []
    if item.get("words"):
        for w in item["words"]:
            w_text = str(w["text"]).strip()
            if not w_text:
                continue
            w_gloss = normalize_uz(w["gloss"]) if w.get("gloss") else gloss_map.get(strip_punct(w_text))
            words.append(WordTiming(w_text, float(w["start"]), float(w["end"]), w_gloss))
        if words:
            return words
    tokens = [t for t in en.split() if t]
    dur = max(0.05, end - start)
    weights = [max(2.0, len(strip_punct(t))) for t in tokens]
    w_sum = sum(weights) or 1.0
    cur = start
    for tok, wt in zip(tokens, weights):
        wd = dur * (wt / w_sum)
        words.append(WordTiming(tok, cur, cur + wd, gloss_map.get(strip_punct(tok))))
        cur += wd
    return words


def segments_from_items(items: List[dict]) -> List[Segment]:
    segments: List[Segment] = []
    for item in items:
        start = float(item["start"])
        end = float(item["end"])
        en = str(item.get("en", "")).strip()
        if not en or end <= start:
            continue
        uz = normalize_uz(str(item.get("uz", "") or "").strip())
        gloss_map: Dict[str, str] = {
            str(k).lower(): normalize_uz(str(v)) for k, v in (item.get("gloss") or {}).items() if v
        }
        segments.append(Segment(start, end, en, uz, _words_for(item, start, end, en, gloss_map)))
    segments.sort(key=lambda s: s.start)
    return segments


def load_segments(subs_path: str) -> List[Segment]:
    raw = json.loads(Path(subs_path).read_text(encoding="utf-8"))
    items = raw.get("segments", raw if isinstance(raw, list) else [])
    segs = segments_from_items(items)
    if not segs:
        raise ValueError("JSON ichida 'segments' ro'yxati topilmadi yoki bo'sh.")
    return segs


# ───────────────────────────── qatorlarga o'rash ─────────────────────────────

def _space_w(font: ImageFont.FreeTypeFont) -> float:
    return font.getlength(" ") * 1.3


def wrap_word_widths(widths: List[float], space: float, max_w: float) -> List[List[int]]:
    """So'z indekslarini qatorlarga bo'ladi (greedy)."""
    lines: List[List[int]] = []
    cur: List[int] = []
    cur_w = 0.0
    for i, w in enumerate(widths):
        add = w if not cur else space + w
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur, cur_w = [i], w
        else:
            cur.append(i)
            cur_w += add
    if cur:
        lines.append(cur)
    return lines


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> List[str]:
    words = text.split()
    if not words:
        return []
    widths = [font.getlength(w) for w in words]
    lines = wrap_word_widths(widths, font.getlength(" "), max_w)
    return [" ".join(words[i] for i in ln) for ln in lines]


def split_for_display(
    segments: List[Segment],
    font: ImageFont.FreeTypeFont,
    max_w: float,
    max_lines: int = 2,
    max_gap: float = 0.7,
) -> List[Segment]:
    """Uzun segmentlarni ko'rsatishga qulay bo'laklarga ajratadi (so'z vaqtlari saqlanadi).

    Bo'lak <= max_lines qator; gap'da yoki gap oxirida (min. 3 so'zdan keyin) yangi bo'lak boshlanadi.
    Tarjima (uz) bo'linmaydi: faqat birinchi bo'lakka tushadi — shuning uchun bu funksiya tarjimadan OLDIN
    chaqiriladi.
    """
    space = _space_w(font)
    out: List[Segment] = []
    for seg in segments:
        words = seg.words
        if not words:
            out.append(seg)
            continue
        groups: List[List[WordTiming]] = []
        cur: List[WordTiming] = []
        for w in words:
            if cur:
                gap = w.start - cur[-1].end
                trial = cur + [w]
                n_lines = len(wrap_word_widths([font.getlength(x.text) for x in trial], space, max_w))
                ends_sentence = bool(re.search(r"[.!?…]$", cur[-1].text)) and len(cur) >= 3
                if n_lines > max_lines or gap > max_gap or ends_sentence:
                    groups.append(cur)
                    cur = []
            cur.append(w)
        if cur:
            groups.append(cur)
        # juda qisqa oxirgi bo'lakni oldingisiga qo'shamiz (agar sig'sa)
        if len(groups) >= 2 and len(groups[-1]) <= 1:
            merged = groups[-2] + groups[-1]
            n_lines = len(wrap_word_widths([font.getlength(x.text) for x in merged], space, max_w))
            if n_lines <= max_lines + 1:
                groups[-2:] = [merged]
        for gi, g in enumerate(groups):
            text = " ".join(x.text for x in g)
            out.append(
                Segment(
                    start=g[0].start if gi else min(seg.start, g[0].start),
                    end=g[-1].end if gi < len(groups) - 1 else max(seg.end, g[-1].end),
                    en=text,
                    uz=seg.uz if (gi == 0 and len(groups) == 1) else "",
                    words=g,
                )
            )
    return out


# ───────────────────────────── yordamchi grafika ─────────────────────────────

def make_chalkboard_bg(w: int, h: int, seed: int = 42) -> Image.Image:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w * 0.5) / (w * 0.65)
    ny = (yy - h * 0.45) / (h * 0.65)
    dist2 = nx * nx + ny * ny

    vignette = np.clip(1.0 - 0.28 * dist2, 0.68, 1.04)
    base_r = 26.0 * vignette
    base_g = 48.0 * vignette
    base_b = 37.0 * vignette

    lh, lw = max(4, h // 180), max(4, w // 180)
    cloud = rng.normal(0.0, 1.0, (lh, lw)).astype(np.float32)
    cloud_img = Image.fromarray(np.clip(128 + cloud * 30, 0, 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
    cloud_arr = (np.asarray(cloud_img, dtype=np.float32) - 128.0) / 30.0
    streak = np.sin((xx * 0.004 + yy * 0.008) + 0.8) * 0.5 + 0.5
    grain = rng.normal(0.0, 1.9, (h, w)).astype(np.float32)

    r = np.clip(base_r + cloud_arr * 2.2 + streak * 2.4 + grain, 12, 58)
    g = np.clip(base_g + cloud_arr * 3.0 + streak * 3.4 + grain, 24, 78)
    b = np.clip(base_b + cloud_arr * 2.5 + streak * 2.7 + grain, 18, 68)
    return Image.fromarray(np.stack([r, g, b], axis=-1).astype(np.uint8), mode="RGB").convert("RGBA")


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def active_index_at(segments: List[Segment], t: float) -> int:
    """Jimlik oralig'ida oxirgi aytilgan qator ushlab turiladi."""
    if t < segments[0].start:
        return 0
    for i, seg in enumerate(segments):
        if seg.start <= t < seg.end:
            return i
        if i + 1 < len(segments) and seg.end <= t < segments[i + 1].start:
            return i
    return len(segments) - 1


def trace_rect_points(x0: float, y0: float, x1: float, y1: float, progress: float) -> List[Tuple[float, float]]:
    progress = max(0.0, min(1.0, progress))
    if progress <= 0.0:
        return []
    top_l = x1 - x0
    side_l = y1 - y0
    perim = 2.0 * (top_l + side_l)
    target = perim * progress
    segs = [
        ((x0, y0), (x1, y0), top_l),
        ((x1, y0), (x1, y1), side_l),
        ((x1, y1), (x0, y1), top_l),
        ((x0, y1), (x0, y0), side_l),
    ]
    pts: List[Tuple[float, float]] = [(float(x0), float(y0))]
    rem = target
    for p0, p1, sl in segs:
        if rem >= sl:
            pts.append((float(p1[0]), float(p1[1])))
            rem -= sl
        elif rem > 0:
            f = rem / sl
            pts.append((p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f))
            break
    return pts


# ───────────────────────────── video ma'lumoti va joylashuv ─────────────────────────────

def ffprobe_info(path: str) -> Dict[str, object]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,width,height:stream_tags=rotate:stream_side_data=rotation",
            "-show_entries", "format=duration",
            "-of", "json", path,
        ]
    ).decode()
    data = json.loads(out)
    vid = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if vid is None:
        raise ValueError("Faylda video oqimi topilmadi.")
    w, h = int(vid["width"]), int(vid["height"])
    rot = 0
    for sd in vid.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    if not rot and vid.get("tags", {}).get("rotate"):
        rot = int(float(vid["tags"]["rotate"]))
    if abs(rot) % 180 == 90:
        w, h = h, w
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    dur = float(data.get("format", {}).get("duration") or 0.0)
    return {"width": w, "height": h, "duration": dur, "has_audio": has_audio}


def parse_size(s: str) -> Tuple[int, int]:
    m = re.match(r"^(\d+)x(\d+)$", s.lower().strip())
    if not m:
        raise ValueError(f"Noto'g'ri o'lcham: {s}")
    return int(m.group(1)), int(m.group(2))


@dataclass
class Layout:
    out_w: int
    out_h: int
    scale: float
    vx: int
    vy: int
    vw: int
    vh: int
    fit: str  # "fit" | "cover" | "blur"
    sub_top: int
    sub_h: int
    margin: int
    iw: int = 0  # blur rejimida: oyna ichidagi asosiy video o'lchami
    ih: int = 0
    crop: str = ""  # ffmpeg crop filtri (manba videodan kesib olinadigan qism)


def _even(v: float) -> int:
    return max(2, int(round(v / 2.0)) * 2)


def compute_layout(
    out_w: int, out_h: int, src_w: int, src_h: int,
    margin_720: int = 34, max_height_frac: float = 0.40, fit: str = "fit",
) -> Layout:
    scale = out_w / 1080.0
    margin = int(round(margin_720 * (out_w / 720.0)))
    box_w = out_w - margin * 2
    box_h = _even(out_h * max_height_frac)
    aspect = src_w / src_h
    iw = ih = 0
    if fit == "cover":
        vw, vh = box_w, box_h
    elif fit == "blur":
        vw, vh = box_w, box_h
        iw = box_w
        ih = iw / aspect
        if ih > box_h:
            ih = box_h
            iw = ih * aspect
        iw, ih = _even(iw), _even(ih)
    else:
        vw = box_w
        vh = vw / aspect
        if vh > box_h:
            vh = box_h
            vw = vh * aspect
        vw, vh = _even(vw), _even(vh)
    vx = (out_w - vw) // 2
    vy = int(round(margin * 1.15))
    sub_top = vy + vh + int(46 * scale)
    return Layout(out_w, out_h, scale, vx, vy, vw, vh, fit, sub_top, out_h - sub_top - int(44 * scale), margin, iw, ih)


def crop_box(src_w: int, src_h: int, crop: Optional[Tuple[float, float, float, float]]) -> Tuple[int, int, int, int]:
    """crop = (x, y, w, h) ulushlarda (0..1) -> piksel (x, y, w, h), juft sonlar, chegaradan chiqmaydi."""
    if not crop:
        return 0, 0, src_w - src_w % 2, src_h - src_h % 2
    fx, fy, fw, fh = [max(0.0, min(1.0, float(v))) for v in crop]
    fw = max(0.05, min(fw, 1.0 - fx))
    fh = max(0.05, min(fh, 1.0 - fy))
    w = max(16, int(src_w * fw) // 2 * 2)
    h = max(16, int(src_h * fh) // 2 * 2)
    x = min(int(src_w * fx) // 2 * 2, max(0, src_w - w))
    y = min(int(src_h * fy) // 2 * 2, max(0, src_h - h))
    return x, y, w, h


def video_filter(lay: Layout) -> str:
    return (lay.crop + "," if lay.crop else "") + _video_filter_inner(lay)


def _video_filter_inner(lay: Layout) -> str:
    if lay.fit == "cover":
        return (f"scale={lay.vw}:{lay.vh}:force_original_aspect_ratio=increase,"
                f"crop={lay.vw}:{lay.vh},setsar=1")
    if lay.fit == "blur":
        # Yorliqlar asosiy zanjirdagi [bg] bilan to'qnashmasligi uchun noyob (vblur_*) nomlangan.
        return (f"split[vblur_a][vblur_b];[vblur_a]scale={lay.vw}:{lay.vh}:force_original_aspect_ratio=increase,"
                f"crop={lay.vw}:{lay.vh},boxblur=24:3,eq=brightness=-0.14:saturation=0.85[vblur_bg];"
                f"[vblur_b]scale={lay.iw}:{lay.ih}[vblur_fg];[vblur_bg][vblur_fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    return f"scale={lay.vw}:{lay.vh},setsar=1"


# ───────────────────────────── qatorlar joylashuvi ─────────────────────────────

@dataclass
class RowLayout:
    seg: Segment
    lines: List[List[int]]        # har qatordagi so'z indekslari
    line_has_gloss: List[bool]
    uz_lines: List[str]
    height: int


@dataclass
class Fonts:
    en: ImageFont.FreeTypeFont
    uz: ImageFont.FreeTypeFont
    gloss: ImageFont.FreeTypeFont
    style: str


def make_fonts(style: str, scale: float, en_scale: float = 1.0) -> Fonts:
    chalk = style == "chalk"
    return Fonts(
        en=pick_font(style, True, int((56 if chalk else 44) * scale * en_scale)),
        uz=pick_font(style, False, int((38 if chalk else 28) * scale * en_scale)),
        gloss=pick_font(style, True, int((27 if chalk else 20) * scale * en_scale)),
        style=style,
    )


def build_rows(segments: List[Segment], fonts: Fonts, lay: Layout, show_gloss: bool) -> Tuple[List[RowLayout], List[int]]:
    sc = lay.scale
    x_pad = int(60 * sc)
    max_w = lay.out_w - 2 * x_pad - int(12 * sc)
    space = _space_w(fonts.en)
    en_h = int(fonts.en.size * 1.24)
    gloss_h = int(fonts.gloss.size + 12 * sc)
    uz_line_h = int(fonts.uz.size * 1.32)
    rows: List[RowLayout] = []
    for seg in segments:
        widths = [fonts.en.getlength(font_safe(w.text, fonts.style)) for w in seg.words]
        lines = wrap_word_widths(widths, space, max_w) if widths else []
        has_g = [show_gloss and any(seg.words[i].gloss for i in ln) for ln in lines]
        uz_lines = wrap_text(font_safe(seg.uz, fonts.style), fonts.uz, max_w) if seg.uz else []
        h = sum(en_h + (gloss_h if g else 0) for g in has_g)
        h += (int(10 * sc) + len(uz_lines) * uz_line_h) if uz_lines else 0
        h += int(34 * sc)  # kartaning yuqori/pastki ichki bo'shlig'i
        rows.append(RowLayout(seg, lines, has_g, uz_lines, h))
    gap = int(16 * sc)
    tops, y = [], 0
    for r in rows:
        tops.append(y)
        y += r.height + gap
    return rows, tops


def scroll_state(rows: List[RowLayout], tops: List[int], segments: List[Segment], t: float,
                 scroll_dur: float = 0.30) -> Tuple[float, float, int, float]:
    """(scroll_y, smooth_idx, active_idx, blend) — blend: yangi qatorga o'tish progressi (1 = tugagan)."""
    idx = active_index_at(segments, t)
    if idx == 0:
        return float(tops[0]), 0.0, 0, 1.0
    elapsed = t - segments[idx].start
    if 0.0 <= elapsed < scroll_dur:
        u = ease_out_cubic(elapsed / scroll_dur)
        return lerp(tops[idx - 1], tops[idx], u), (idx - 1) + u, idx, u
    return float(tops[idx]), float(idx), idx, 1.0


# ───────────────────────────── statik qatlam (bir marta chiziladi) ─────────────────────────────

def build_background(lay: Layout, intro_title_box: bool = True) -> Image.Image:
    """Doska foni + video oynasi uchun qora taglik + oyna soyasi + doska tokchasi."""
    bg = make_chalkboard_bg(lay.out_w, lay.out_h, seed=42)
    sc = lay.scale
    # soya
    sh = Image.new("RGBA", bg.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [lay.vx - 2, lay.vy + int(6 * sc), lay.vx + lay.vw + 2, lay.vy + lay.vh + int(14 * sc)],
        radius=int(18 * sc), fill=(0, 0, 0, 150),
    )
    sh = sh.filter(ImageFilter.GaussianBlur(int(14 * sc)))
    bg.alpha_composite(sh)
    d = ImageDraw.Draw(bg)
    d.rounded_rectangle([lay.vx, lay.vy, lay.vx + lay.vw, lay.vy + lay.vh], radius=int(14 * sc), fill=WINDOW_BG + (255,))
    # doska tokchasi (pastki chiziq + bo'r bo'laklari)
    ty = lay.out_h - int(44 * sc)
    d.rectangle([0, ty, lay.out_w, lay.out_h], fill=(36, 26, 18, 255))
    d.rectangle([0, ty, lay.out_w, ty + max(2, int(4 * sc))], fill=(92, 66, 42, 255))
    rng = np.random.default_rng(7)
    for _ in range(3):
        cx = int(rng.integers(int(lay.out_w * 0.08), int(lay.out_w * 0.45)))
        cw = int(rng.integers(int(26 * sc), int(46 * sc)))
        col = [(244, 247, 241), (250, 220, 92), (255, 150, 150)][int(rng.integers(0, 3))]
        d.rounded_rectangle([cx, ty - int(9 * sc), cx + cw, ty + 1], radius=int(3 * sc), fill=col + (235,))
    return bg


def build_static_overlay(lay: Layout, badge: Optional[Image.Image]) -> Image.Image:
    """Video ramkasi, subtitr oynasi tepasidagi va pastidagi so'nish gradyentlari."""
    sc = lay.scale
    ov = Image.new("RGBA", (lay.out_w, lay.out_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle(
        [lay.vx - 3, lay.vy - 3, lay.vx + lay.vw + 3, lay.vy + lay.vh + 3],
        radius=int(16 * sc), outline=(250, 220, 92, 200), width=max(2, int(4 * sc)),
    )
    # progress treki
    py = lay.vy + lay.vh + int(20 * sc)
    d.rounded_rectangle([lay.vx, py, lay.vx + lay.vw, py + max(3, int(5 * sc))],
                        radius=int(3 * sc), fill=(255, 255, 255, 46))
    return ov


def fade_mask(lay: Layout) -> Image.Image:
    """Subtitr oynasi uchun vertikal alfa-maska: tepada va pastda yumshoq so'nish (soyasiz, chokisiz)."""
    sc = lay.scale
    h, w = lay.sub_h, lay.out_w
    col = np.ones(h, dtype=np.float32)
    top = max(2, int(54 * sc))
    bot = max(2, int(96 * sc))
    col[:top] = np.linspace(0.0, 1.0, top) ** 1.4
    col[h - bot:] = np.minimum(col[h - bot:], np.linspace(1.0, 0.0, bot) ** 1.2)
    arr = np.repeat((col * 255).astype(np.uint8)[:, None], w, axis=1)
    return Image.fromarray(arr, mode="L")


# ───────────────────────────── subtitr qatorini chizish ─────────────────────────────

def _col(rgb: Tuple[int, int, int], alpha: float, mult: float = 1.0) -> Tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], int(max(0, min(255, round(255 * alpha * mult)))))


def draw_row(
    d: ImageDraw.ImageDraw, row: RowLayout, x_left: int, y_top: int, fonts: Fonts, alpha: float,
    is_active: bool, t: float, sc: float, show_gloss: bool,
) -> None:
    seg = row.seg
    pad_x, pad_y = int(8 * sc), int(3 * sc)
    en_h = int(fonts.en.size * 1.24)
    gloss_h = int(fonts.gloss.size + 12 * sc)
    space = _space_w(fonts.en)

    # joriy so'z: boshlangan oxirgi so'z (so'zlar orasidagi kichik uzilishlarda ramka miltillamasin)
    cur_i = -1
    if is_active:
        for i, w in enumerate(seg.words):
            if w.start <= t:
                cur_i = i
        if cur_i >= 0 and t > seg.words[cur_i].end + 0.35 and cur_i == len(seg.words) - 1:
            cur_i = len(seg.words)  # oxirgi so'zdan keyin hammasi "aytilgan"

    y = y_top + int(17 * sc)
    for ln, has_g in zip(row.lines, row.line_has_gloss):
        cx = x_left
        for wi in ln:
            w_obj = seg.words[wi]
            text = font_safe(w_obj.text, fonts.style)
            ww = int(fonts.en.getlength(text))
            is_cur = is_active and wi == cur_i
            is_spoken = is_active and (wi < cur_i)
            if is_cur:
                box = [cx - pad_x, y - pad_y, cx + ww + pad_x, y + en_h + pad_y - 2]
                d.rounded_rectangle(box, radius=int(10 * sc), fill=(182, 255, 110, int(46 * alpha)),
                                    outline=_col(CHALK_LIME, alpha, 0.95), width=max(2, int(3 * sc)))
                color = _col(CHALK_YELLOW, alpha)
            elif is_spoken:
                color = _col(CHALK_WHITE, alpha)
            elif is_active:
                color = _col(CHALK_SOFT, alpha, 1.0)
            else:
                color = _col(CHALK_SOFT, alpha, 0.95)
            d.text((cx, y), text, font=fonts.en, fill=color)
            if show_gloss and w_obj.gloss:
                g = font_safe(w_obj.gloss, fonts.style)
                gw = int(fonts.gloss.getlength(g))
                gx = cx + (ww - gw) // 2
                gy = y + en_h + int(6 * sc)
                if is_cur:
                    gbox = [gx - int(6 * sc), gy - 2, gx + gw + int(6 * sc), gy + fonts.gloss.size + int(5 * sc)]
                    d.rounded_rectangle(gbox, radius=int(6 * sc), fill=(182, 255, 110, int(235 * alpha)))
                    d.text((gx, gy), g, font=fonts.gloss, fill=(20, 38, 28, int(255 * alpha)))
                else:
                    d.text((gx, gy), g, font=fonts.gloss,
                           fill=_col(CHALK_GREEN, alpha, 0.85 if is_active else 0.55))
            cx += ww + int(space)
        y += en_h + (gloss_h if has_g else 0)

    if row.uz_lines:
        y += int(10 * sc)
        uz_line_h = int(fonts.uz.size * 1.32)
        for ul in row.uz_lines:
            d.text((x_left, y), ul, font=fonts.uz, fill=_col(CHALK_UZ, alpha, 1.0 if is_active else 0.78))
            y += uz_line_h


def _draw_card(d: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, sc: float, alpha: float) -> None:
    if alpha <= 0.01:
        return
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(22 * sc),
                        fill=(255, 255, 255, int(20 * alpha)),
                        outline=(165, 225, 180, int(135 * alpha)), width=max(2, int(2.5 * sc)))
    # chap tomondagi aksent chiziq
    d.rounded_rectangle([x0 + int(12 * sc), y0 + int(18 * sc), x0 + int(12 * sc) + max(3, int(5 * sc)), y1 - int(18 * sc)],
                        radius=int(3 * sc), fill=(182, 255, 110, int(220 * alpha)))


class Renderer:
    """Bir marta tayyorlanadigan qatlamlar + har kadr uchun yengil chizish."""

    def __init__(self, lay: Layout, segments: List[Segment], style: str, show_gloss: bool,
                 badge: Optional[Image.Image], vid_dur: float, en_scale: float = 1.0,
                 intro_title: str = "", intro_sub: str = "", handle: str = "@SHodlikai"):
        self.lay = lay
        self.segments = segments
        self.style = style
        self.show_gloss = show_gloss
        self.badge = badge
        self.vid_dur = max(0.1, vid_dur)
        self.intro_title = intro_title
        self.intro_sub = intro_sub
        self.handle = handle
        self.fonts = make_fonts(style, lay.scale, en_scale)
        self.rows, self.tops = build_rows(segments, self.fonts, lay, show_gloss)
        self.bg = build_background(lay)
        self.static = build_static_overlay(lay, badge)
        self.vmask = fade_mask(lay)
        self.x_pad = int(60 * lay.scale)
        self.card_x0 = int(34 * lay.scale)
        self.card_x1 = lay.out_w - int(34 * lay.scale)
        self.anchor = lay.sub_top + int(lay.sub_h * 0.15)

    # — asosiy kadr qatlami (video oynasi shaffof qoladi) —
    def main_layer(self, t: float) -> Image.Image:
        lay, sc = self.lay, self.lay.scale
        ov = self.static.copy()
        d = ImageDraw.Draw(ov)
        # progress
        py = lay.vy + lay.vh + int(20 * sc)
        frac = max(0.0, min(1.0, t / self.vid_dur))
        if frac > 0:
            ph = max(3, int(5 * sc))
            x_end = lay.vx + int(lay.vw * frac)
            d.rounded_rectangle([lay.vx, py, max(lay.vx + ph, x_end), py + ph], radius=int(3 * sc),
                                fill=(250, 220, 92, 235))
            r = int(7 * sc)
            d.ellipse([x_end - r, py + ph // 2 - r, x_end + r, py + ph // 2 + r], fill=(250, 220, 92, 255))

        sub_h = lay.sub_h
        sub_ov = Image.new("RGBA", (lay.out_w, sub_h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sub_ov)
        scroll, smooth, idx, blend = scroll_state(self.rows, self.tops, self.segments, t)
        anchor_rel = self.anchor - lay.sub_top

        def row_y(i: int) -> int:
            return int(anchor_rel + self.tops[i] - scroll)

        # kartalar (yangi va oldingi — o'zaro so'nadi)
        if blend < 1.0 and idx > 0:
            p = idx - 1
            _draw_card(sd, self.card_x0, row_y(p), self.card_x1, row_y(p) + self.rows[p].height, sc, 1.0 - blend)
        _draw_card(sd, self.card_x0, row_y(idx), self.card_x1, row_y(idx) + self.rows[idx].height, sc,
                   blend if idx > 0 else 1.0)

        for i, row in enumerate(self.rows):
            y = row_y(i)
            if y > sub_h or y + row.height < -4:
                continue
            dist = abs(i - smooth)
            alpha = 1.0 if dist < 0.35 else (0.62 if dist < 1.35 else (0.40 if dist < 2.35 else 0.22))
            draw_row(sd, row, self.x_pad, y, self.fonts, alpha, i == idx, t, sc, self.show_gloss)

        r, g, b, a = sub_ov.split()
        sub_ov = Image.merge("RGBA", (r, g, b, ImageChops.multiply(a, self.vmask)))
        ov.alpha_composite(sub_ov, dest=(0, lay.sub_top))
        if self.badge is not None:
            ov.alpha_composite(self.badge, dest=(lay.out_w - self.badge.width - int(26 * sc),
                                                 lay.out_h - self.badge.height - int(52 * sc)))
        return ov

    # — chalk-draw intro —
    def intro_layer(self, prog: float) -> Image.Image:
        lay, sc = self.lay, self.lay.scale
        ov = Image.new("RGBA", (lay.out_w, lay.out_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        p_frame = min(1.0, prog / 0.52)
        p_card = max(0.0, min(1.0, (prog - 0.35) / 0.45))
        p_text = max(0.0, min(1.0, (prog - 0.62) / 0.38))
        pts = trace_rect_points(lay.vx - 3, lay.vy - 3, lay.vx + lay.vw + 3, lay.vy + lay.vh + 3,
                                ease_out_cubic(p_frame))
        if len(pts) >= 2:
            d.line(pts, fill=(250, 220, 92, 235), width=max(3, int(6 * sc)))
        if p_card > 0 and self.rows:
            y0 = self.anchor
            cp = trace_rect_points(self.card_x0, y0, self.card_x1, y0 + self.rows[0].height, ease_out_cubic(p_card))
            if len(cp) >= 2:
                d.line(cp, fill=(165, 225, 180, 190), width=max(2, int(4 * sc)))
        if p_text > 0 and (self.intro_title or self.intro_sub):
            inner = lay.vw - int(36 * sc)
            title = font_safe(self.intro_title, "chalk")
            size = int(56 * sc)
            tf = pick_font("chalk", True, size)
            while size > int(22 * sc) and tf.getlength(title) > inner:
                size -= 2
                tf = pick_font("chalk", True, size)
            cy = lay.vy + lay.vh // 2
            tw = int(tf.getlength(title))
            if title:
                d.text((lay.vx + (lay.vw - tw) // 2, cy - int(36 * sc)), title, font=tf,
                       fill=(245, 248, 240, int(255 * p_text)))
            sub = self.intro_sub
            if sub:
                ssize = int(27 * sc)
                sf = pick_font("sans", False, ssize)
                while ssize > int(14 * sc) and sf.getlength(sub) > inner:
                    ssize -= 1
                    sf = pick_font("sans", False, ssize)
                sw = int(sf.getlength(sub))
                d.text((lay.vx + (lay.vw - sw) // 2, cy + int(40 * sc)), sub, font=sf,
                       fill=(250, 220, 92, int(235 * p_text)))
        if self.badge is not None and p_card > 0.3:
            ov.alpha_composite(self.badge, dest=(lay.out_w - self.badge.width - int(26 * sc),
                                                 lay.out_h - self.badge.height - int(52 * sc)))
        return ov

    def outro_frame(self, center_av: Optional[Image.Image], prog: float) -> Image.Image:
        return render_outro_frame(self.bg, center_av, prog, self.lay.scale, self.handle)


# ───────────────────────────── avatar va outro ─────────────────────────────

def load_badge(scale: float) -> Optional[Image.Image]:
    bp = ASSETS / "avatar_badge.png"
    if not bp.exists():
        return None
    img = Image.open(bp).convert("RGBA")
    bw = int(146 * scale)
    return img.resize((bw, int(img.height * (bw / img.width))), Image.LANCZOS)


def build_center_avatar(size: int) -> Optional[Image.Image]:
    p = ASSETS / "poses" / "pose_point.jpg"
    if not p.exists():
        return None
    src = Image.open(p).convert("RGBA")
    sw, sh = src.size
    side = int(sw * 0.56)
    left = (sw - side) // 2
    top = int(sh * 0.48)
    crop = src.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((6, 6, size - 6, size - 6), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(crop, (0, 0), mask)
    ImageDraw.Draw(out).ellipse((3, 3, size - 3, size - 3), outline=(250, 220, 92, 240), width=6)
    return out


def render_outro_frame(bg: Image.Image, center_av: Optional[Image.Image], prog: float, scale: float,
                       handle: str = "@SHodlikai") -> Image.Image:
    w, h = bg.size
    # outro to'liq doska: video oynasi va tokcha izlarini yopamiz
    clean = _CLEAN_CACHE.get((w, h))
    if clean is None:
        clean = make_chalkboard_bg(w, h, seed=42)
        _CLEAN_CACHE[(w, h)] = clean
    frame = clean.copy()
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)
    p = ease_out_cubic(min(1.0, prog / 0.35))
    a = int(255 * p)

    f_handle = pick_font("chalk", True, int(86 * scale))
    f_main = pick_font("sans", True, int(38 * scale))
    f_sub = pick_font("sans", False, int(28 * scale))

    hw = int(f_handle.getlength(handle))
    while hw > w - int(80 * scale) and f_handle.size > 24:
        f_handle = pick_font("chalk", True, f_handle.size - 4)
        hw = int(f_handle.getlength(handle))
    draw.text(((w - hw) // 2, int(h * 0.16)), handle, font=f_handle, fill=(250, 220, 92, a))
    ul_w = int(hw * min(1.0, max(0.0, (prog - 0.15) / 0.3)))
    if ul_w > 10:
        yy = int(h * 0.16) + int(102 * scale)
        draw.line([((w - hw) // 2, yy), ((w - hw) // 2 + ul_w, yy)], fill=(250, 220, 92, a), width=max(3, int(6 * scale)))

    if center_av is not None:
        ov.alpha_composite(center_av, dest=((w - center_av.width) // 2, int(h * 0.28)))

    l1, l2, l3 = "Dars yoqqan boʻlsa,", "LIKE va OBUNA boʻling!", "Yangi videolar uchun kanalni kuzatib boring"
    l1w, l2w, l3w = int(f_sub.getlength(l1)), int(f_main.getlength(l2)), int(f_sub.getlength(l3))
    draw.text(((w - l1w) // 2, int(h * 0.56)), l1, font=f_sub, fill=(242, 246, 240, a))
    bx0, bx1 = (w - l2w) // 2 - int(34 * scale), (w + l2w) // 2 + int(34 * scale)
    by0 = int(h * 0.62)
    by1 = by0 + int(78 * scale)
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=int(24 * scale), fill=(230, 58, 58, int(235 * p)),
                           outline=(255, 225, 130, a), width=max(2, int(3 * scale)))
    draw.text(((w - l2w) // 2, by0 + int(16 * scale)), l2, font=f_main, fill=(255, 255, 255, a))
    draw.text(((w - l3w) // 2, int(h * 0.72)), l3, font=f_sub, fill=(182, 220, 200, a))

    cx_s, cy_s = w // 2, int(h * 0.815)
    eye_dx, eye_r = int(42 * scale), int(12 * scale)
    lw = max(3, int(4 * scale))
    for sx in (-1, 1):
        ex = cx_s + sx * eye_dx
        draw.ellipse([ex - eye_r, cy_s - eye_r, ex + eye_r, cy_s + eye_r], outline=(250, 220, 92, a), width=lw)
        draw.ellipse([ex - eye_r // 2, cy_s - eye_r // 2, ex + eye_r // 2, cy_s + eye_r // 2], fill=(250, 220, 92, a))
    draw.arc([cx_s - int(28 * scale), cy_s - int(6 * scale), cx_s + int(28 * scale), cy_s + int(28 * scale)],
             start=15, end=165, fill=(250, 220, 92, a), width=max(3, int(5 * scale)))
    frame.alpha_composite(ov)
    return frame


_CLEAN_CACHE: Dict[Tuple[int, int], Image.Image] = {}


# ───────────────────────────── yuqori darajali API ─────────────────────────────

def source_frame(video: str, t: float = 0.0) -> Image.Image:
    """Manba videodan to'liq kadr (kesish tanlash uchun)."""
    raw = subprocess.check_output([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}", "-i", video,
        "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-",
    ])
    return Image.open(BytesIO(raw)).convert("RGB")


def draw_crop_overlay(img: Image.Image, crop: Optional[Tuple[float, float, float, float]]) -> Image.Image:
    """Kesiladigan qism atrofini xiralashtirib, sariq ramka bilan ko'rsatadi."""
    if not crop:
        return img
    w, h = img.size
    x, y, cw, ch = crop_box(w, h, crop)
    dim = Image.new("RGB", img.size, (0, 0, 0))
    out = Image.blend(img, dim, 0.62)
    out.paste(img.crop((x, y, x + cw, y + ch)), (x, y))
    ImageDraw.Draw(out).rectangle([x, y, x + cw - 1, y + ch - 1], outline=(250, 220, 92), width=max(3, w // 240))
    return out


def _extract_frame(video: str, t: float, lay: Layout) -> Image.Image:
    raw = subprocess.check_output([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}", "-i", video,
        "-frames:v", "1", "-vf", video_filter(lay), "-f", "image2pipe", "-vcodec", "png", "-",
    ])
    return Image.open(BytesIO(raw)).convert("RGBA")


def display_metrics(size: str, style: str, en_scale: float = 1.0) -> Tuple[ImageFont.FreeTypeFont, float]:
    """Subtitr bo'laklarini bo'lish uchun: (ingliz shrifti, qator kengligi px)."""
    out_w, _ = parse_size(size)
    sc = out_w / 1080.0
    fonts = make_fonts(style, sc, en_scale)
    return fonts.en, out_w - 2 * int(60 * sc) - int(12 * sc)


def prepare(video: str, segments: List[Segment], size: str = "720x1280", style: str = "sans",
            show_gloss: bool = True, avatar: bool = True, margin: int = 34, window_frac: float = 0.40,
            fit: str = "fit", en_scale: float = 1.0, intro_title: str = "", intro_sub: str = "",
            handle: str = "@SHodlikai",
            crop: Optional[Tuple[float, float, float, float]] = None) -> Tuple[Renderer, Dict[str, object]]:
    info = ffprobe_info(video)
    out_w, out_h = parse_size(size)
    cx, cy, cw, ch = crop_box(int(info["width"]), int(info["height"]), crop)
    lay = compute_layout(out_w, out_h, cw, ch, margin, window_frac, fit)
    if crop:
        lay.crop = f"crop={cw}:{ch}:{cx}:{cy}"
    badge = load_badge(lay.scale) if avatar else None
    rend = Renderer(lay, segments, style, show_gloss, badge, float(info["duration"]), en_scale,
                    intro_title, intro_sub, handle)
    return rend, info


def render_preview(video: str, rend: Renderer, t: float, phase: str = "main") -> Image.Image:
    lay = rend.lay
    if phase == "outro":
        return render_outro_frame(rend.bg, build_center_avatar(int(260 * lay.scale)), 0.9, lay.scale,
                                  rend.handle).convert("RGB")
    frame = rend.bg.copy()
    if phase == "intro":
        frame.alpha_composite(rend.intro_layer(0.86))
        return frame.convert("RGB")
    frame.paste(_extract_frame(video, t, lay), (lay.vx, lay.vy))
    frame.alpha_composite(rend.main_layer(t))
    return frame.convert("RGB")


def render_video(video: str, rend: Renderer, info: Dict[str, object], out_path: str, fps: int = 30,
                 intro: float = 2.2, outro: float = 4.5, crf: int = 25, preset: str = "medium",
                 progress: Progress = None) -> None:
    lay = rend.lay
    vid_dur = float(info["duration"])
    intro_s, outro_s = max(0.0, intro), max(0.0, outro)
    total_dur = intro_s + vid_dur + outro_s
    intro_frames = int(round(intro_s * fps))
    main_frames = int(round(vid_dur * fps))
    outro_frames = int(round(outro_s * fps))
    n_total = max(1, intro_frames + main_frames + outro_frames)
    delay_ms = int(round(intro_s * 1000))
    center_av = build_center_avatar(int(260 * lay.scale)) if outro_s > 0 else None

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    bg_png = out.with_suffix(".bg_tmp.png")
    rend.bg.convert("RGB").save(bg_png)

    has_audio = bool(info.get("has_audio"))
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-t", f"{total_dur:.3f}", "-r", str(fps), "-i", str(bg_png),
        "-i", video,
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{lay.out_w}x{lay.out_h}", "-r", str(fps), "-i", "-",
    ]
    if not has_audio:
        cmd += ["-f", "lavfi", "-t", f"{total_dur:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        a_chain = "[3:a]anull[aout]"
    else:
        a_chain = f"[1:a]adelay={delay_ms}|{delay_ms},apad[aout]"
    fc = (
        f"[0:v]fps={fps},format=yuv420p[bg];"
        f"[1:v]{video_filter(lay)},fps={fps},setpts=PTS+{intro_s:.3f}/TB[vid];"
        f"[bg][vid]overlay={lay.vx}:{lay.vy}:enable='between(t,{intro_s:.3f},{intro_s + vid_dur:.3f})':eof_action=pass[base];"
        f"[base][2:v]overlay=0:0:format=auto,format=yuv420p[vout];"
        f"{a_chain}"
    )
    cmd += [
        "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]", "-t", f"{total_dur:.3f}",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k", str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    done = 0
    try:
        for i in range(intro_frames):
            proc.stdin.write(rend.intro_layer((i + 1) / max(1, intro_frames)).tobytes())
            done += 1
            if progress and done % 6 == 0:
                progress(done / n_total, "Intro chizilmoqda...")
        for i in range(main_frames):
            proc.stdin.write(rend.main_layer(i / fps).tobytes())
            done += 1
            if progress and done % 6 == 0:
                progress(done / n_total, "Video va subtitrlar renderlanmoqda...")
        for i in range(outro_frames):
            proc.stdin.write(rend.outro_frame(center_av, (i + 1) / max(1, outro_frames)).tobytes())
            done += 1
            if progress and done % 6 == 0:
                progress(done / n_total, "Outro...")
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
        ret = proc.wait()
    except BrokenPipeError:
        err = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
        ret = proc.wait()
        raise RuntimeError(f"FFmpeg to'xtadi: {err[-600:]}")
    finally:
        if bg_png.exists():
            bg_png.unlink()
    if ret != 0:
        raise RuntimeError(f"FFmpeg xato bilan tugadi (kod {ret}): {err[-600:]}")
    # Himoya: chiqish kadri rejalashtirilgan o'lchamda bo'lishi shart (filtr zanjiri buzilsa, ko'pincha manba o'lchamiga tushib qoladi).
    got = ffprobe_info(str(out))
    if (int(got["width"]), int(got["height"])) != (lay.out_w, lay.out_h):
        raise RuntimeError(f"Render o'lchami noto'g'ri: {got['width']}x{got['height']}, kutilgan {lay.out_w}x{lay.out_h}")
    if progress:
        progress(1.0, "Tayyor")


# ───────────────────────────── CLI ─────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser(description="Doska split-screen: video + karaoke subtitr + intro + outro")
    ap.add_argument("--video", required=True)
    ap.add_argument("--subs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", default="720x1280")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--video-margin", type=int, default=34, help="Chap/o'ng/tepa bo'shliq (px, 720p asosida)")
    ap.add_argument("--window-height", type=float, default=0.40, help="Video oynasining maksimal balandligi (ekran ulushi)")
    ap.add_argument("--fit", choices=["fit", "cover", "blur"], default="fit",
                    help="fit = sig'dirish (tor oyna), cover = to'ldirib kesish, blur = aniq balandlik + xira fon")
    ap.add_argument("--crop", default=None,
                    help="Manba videodan kesib olish: x,y,eni,bo'yi (0-1 ulushlarda), masalan 0.2,0,0.6,1")
    ap.add_argument("--intro", type=float, default=2.2)
    ap.add_argument("--outro", type=float, default=4.5)
    ap.add_argument("--title", default="Ingliz tilini o‘rganamiz!", help="Intro sarlavhasi")
    ap.add_argument("--subtitle", default="Video + oʻzbekcha karaoke subtitrlar", help="Intro izohi")
    ap.add_argument("--handle", default="@SHodlikai", help="Outro'dagi kanal nomi")
    ap.add_argument("--font-style", choices=["sans", "chalk"], default="sans")
    ap.add_argument("--font-scale", type=float, default=1.0)
    ap.add_argument("--avatar", action="store_true")
    ap.add_argument("--no-gloss", action="store_true")
    ap.add_argument("--crf", type=int, default=25)
    ap.add_argument("--preview-time", type=float, default=None, help="Bitta PNG kadr (video vaqti)")
    ap.add_argument("--preview-phase", choices=["intro", "main", "outro"], default="main")
    args = ap.parse_args()

    segments = load_segments(args.subs)
    rend, info = prepare(
        args.video, segments, args.size, args.font_style, not args.no_gloss, args.avatar,
        args.video_margin, args.window_height, args.fit, args.font_scale,
        args.title, args.subtitle, args.handle,
        tuple(float(v) for v in args.crop.split(",")) if args.crop else None,
    )
    if args.preview_time is not None:
        render_preview(args.video, rend, args.preview_time, args.preview_phase).save(args.out)
        print(f"Preview tayyor: {args.out}")
        return
    render_video(args.video, rend, info, args.out, args.fps, args.intro, args.outro, args.crf)
    lay = rend.lay
    total = args.intro + float(info["duration"]) + args.outro
    print(f"Tayyor: {args.out} ({total:.2f}s, {lay.out_w}x{lay.out_h}, {args.fps} fps, video oynasi: {lay.vw}x{lay.vh})")


if __name__ == "__main__":
    main()
