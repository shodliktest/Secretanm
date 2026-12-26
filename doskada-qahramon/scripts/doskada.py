#!/usr/bin/env python3
"""doskada — qora doskada bo'r bilan yozib-chizib tushuntiruvchi video renderer.

Buyruqlar:
  check   SCENES.json                 — ssenariyni tekshiradi (sig'ish, imlo belgilari, chizma chegaralari)
  preview SCENES.json --out DIR       — har sahnaning yakuniy kadrini PNG qilib chiqaradi (tez)
  render  SCENES.json --out DIR       — MP4 (30 fps) + ovoz_matni.txt + kadrlar/ ni yasaydi

Faqat numpy, Pillow va ffmpeg kerak.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import wave
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.normpath(os.path.join(HERE, "..", "assets", "fonts"))
FONT_BOLD = os.path.join(FONT_DIR, "Caveat-Bold.ttf")
FONT_REG = os.path.join(FONT_DIR, "Caveat-Regular.ttf")

FPS = 30
SR = 44100
FORMATS = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
COLORS = {
    "white": (238, 240, 232),
    "yellow": (250, 220, 92),
    "blue": (140, 204, 250),
    "cyan": (120, 230, 240),
    "green": (120, 245, 130),
    "red": (255, 105, 95),
}
ERASE_T = 1.0          # latta bilan o'chirish (s)
UNDERLINE_T = 0.55     # kalit so'z tagiga chizish (s)
MIN_HOLD = 0.9         # sahna oxirida tinch turish (s)
MAX_TEXT_WORDS = 12

# ---------------------------------------------------------------- matn / imlo

APOS_ALL = "'`‘’ʼʻ´"


def normalize_uz(s: str) -> str:
    """o'/g' dagi har qanday apostrofni ʻ (U+02BB) ga, tutuq belgisini ʼ (U+02BC) ga keltiradi."""
    s = re.sub(r"([OoGg])[" + APOS_ALL + r"](?=\w)", lambda m: m.group(1) + "ʻ", s)
    s = re.sub(r"(?<=\w)['`’´ʼ](?=\w)", "ʼ", s)
    return s


def to_display(s: str) -> str:
    # Shriftda ʻ (U+02BB) bo'lmasa (Caveat'da yo'q) — ko'rinishi bir xil ‘ glifini ishlatamiz.
    if 0x02BB in font_cmap():
        return s
    return s.replace("ʻ", "‘")


def parse_markup(text):
    """^so'z^ -> sariq, ~so'z~ -> och ko'k. [(char, color)] qaytaradi."""
    out, color = [], "white"
    for ch in text:
        if ch == "^":
            color = "white" if color == "yellow" else "yellow"
            continue
        if ch == "~":
            color = "white" if color == "blue" else "blue"
            continue
        out.append((ch, color))
    return out


def plain(text):
    return text.replace("^", "").replace("~", "")


_font_cache = {}


def font(path, size):
    key = (path, int(size))
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(path, int(size))
    return _font_cache[key]


_cmap = None


def font_cmap():
    global _cmap
    if _cmap is None:
        from fontTools.ttLib import TTFont
        _cmap = set(TTFont(FONT_BOLD).getBestCmap().keys())
    return _cmap


def missing_glyphs(s):
    cm = font_cmap()
    return sorted({c for c in to_display(s) if not c.isspace() and ord(c) not in cm})


# ---------------------------------------------------------------- geometriya

def layout_boxes(fmt, title):
    W, H = FORMATS[fmt]
    if fmt == "16:9":
        if title:
            text = (140, 130, W - 140, 520)
            draw = (160, 560, W - 160, 1010)
        else:
            text = (110, 60, W - 110, 330)
            draw = (130, 360, W - 130, 1015)
    else:
        if title:
            text = (70, 110, W - 70, 580)
            draw = (70, 620, W - 70, 1640)
        else:
            text = (60, 100, W - 60, 390)
            draw = (60, 420, W - 60, 1620)
    return text, draw


def font_limits(fmt, title):
    if fmt == "16:9":
        return (124, 62) if title else (112, 58)
    return (112, 60) if title else (104, 56)


def catmull(pts, n=10):
    if len(pts) < 3:
        return pts
    P = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = map(np.array, (P[i - 1], P[i], P[i + 1], P[i + 2]))
        for t in np.linspace(0, 1, n, endpoint=False):
            t2, t3 = t * t, t * t * t
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append(tuple(q))
    out.append(tuple(pts[-1]))
    return out


def circ(cx, cy, r, a0=-100, sweep=372, n=56, rx=None, ry=None):
    rx = r if rx is None else rx
    ry = r if ry is None else ry
    return [(cx + rx * math.cos(math.radians(a0 + sweep * i / n)),
             cy + ry * math.sin(math.radians(a0 + sweep * i / n))) for i in range(n + 1)]


def resample(pts, step):
    pts = [np.array(p, float) for p in pts]
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        d = np.linalg.norm(b - a)
        k = max(1, int(d / step))
        for i in range(1, k + 1):
            out.append(a + (b - a) * i / k)
    return np.array(out)


def jitter(arr, amp, rng):
    if len(arr) < 3 or amp <= 0:
        return arr
    n = len(arr)
    k = max(2, n // 8)
    ctrl = rng.normal(0, amp, (k, 2))
    xs = np.linspace(0, k - 1, n)
    off = np.stack([np.interp(xs, np.arange(k), ctrl[:, 0]), np.interp(xs, np.arange(k), ctrl[:, 1])], 1)
    off[0] *= 0.3
    off[-1] *= 0.3
    return arr + off


# Ikonkalar: birlik kvadrat [-0.5, 0.5], y pastga. Har biri chiziqlar ro'yxati.
def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0 - 0.01)]


def _icons():
    I = {}
    I["bank"] = [[(-0.5, -0.17), (0, -0.48), (0.5, -0.17), (-0.5, -0.17)],
                 circ(0, -0.29, 0.055, n=24),
                 [(-0.44, -0.09), (0.44, -0.09)]] + \
                [[(x, -0.04), (x, 0.3)] for x in (-0.33, -0.11, 0.11, 0.33)] + \
                [[(-0.47, 0.36), (0.47, 0.36)], [(-0.5, 0.44), (0.5, 0.44)]]
    I["coin"] = [circ(0, 0, 0.46), circ(0, 0, 0.33, n=44)]
    I["person"] = [circ(0, -0.33, 0.12, n=30), [(0, -0.21), (0, 0.12)],
                   [(-0.26, -0.03), (0, -0.12), (0.26, -0.03)],
                   [(-0.19, 0.46), (0, 0.12), (0.19, 0.46)]]
    I["house"] = [[(-0.36, -0.04), (-0.36, 0.45), (0.36, 0.45), (0.36, -0.04)],
                  [(-0.47, 0.03), (0, -0.43), (0.47, 0.03)],
                  [(-0.08, 0.45), (-0.08, 0.2), (0.08, 0.2), (0.08, 0.45)]]
    I["money"] = [_rect(-0.48, -0.26, 0.48, 0.26), circ(0, 0, 0.13, n=30),
                  [(-0.4, 0.16), (-0.28, 0.16)], [(0.28, -0.16), (0.4, -0.16)]]
    I["document"] = [[(-0.32, -0.45), (0.14, -0.45), (0.32, -0.27), (0.32, 0.45), (-0.32, 0.45), (-0.32, -0.46)],
                     [(0.14, -0.45), (0.14, -0.27), (0.32, -0.27)]] + \
                    [[(-0.2, y), (0.2, y)] for y in (-0.1, 0.07, 0.24)]
    I["lock"] = [[(-0.2, -0.05), (-0.2, -0.2)] + circ(0, -0.2, 0.2, a0=180, sweep=180, n=20) + [(0.2, -0.05)],
                 _rect(-0.32, -0.05, 0.32, 0.45), circ(0, 0.14, 0.05, n=16), [(0, 0.19), (0, 0.31)]]
    I["clock"] = [circ(0, 0, 0.46), [(0, 0), (0, -0.3)], [(0, 0), (0.21, 0.09)]]
    I["chart"] = [[(-0.45, -0.46), (-0.45, 0.45), (0.46, 0.45)],
                  [(-0.35, 0.3), (-0.12, 0.08), (0.06, 0.17), (0.37, -0.3)],
                  [(0.2, -0.27), (0.37, -0.3), (0.36, -0.13)]]
    I["phone"] = [_rect(-0.25, -0.46, 0.25, 0.46), _rect(-0.20, -0.34, 0.20, 0.28), [(-0.07, -0.40), (0.07, -0.40)], [(-0.07, 0.37), (0.07, 0.37)], [(0.25, -0.22), (0.28, -0.22), (0.28, -0.08), (0.25, -0.08)]]
    I["card"] = [_rect(-0.48, -0.3, 0.48, 0.3), [(-0.48, -0.14), (0.48, -0.14)],
                 _rect(-0.36, 0.02, -0.18, 0.16), [(0.08, 0.18), (0.38, 0.18)]]
    I["shop"] = [[(-0.4, -0.04), (-0.4, 0.45), (0.4, 0.45), (0.4, -0.04)],
                 [(-0.46, -0.04), (-0.46, -0.3), (0.46, -0.3), (0.46, -0.04)],
                 [(-0.46, -0.04), (-0.31, 0.06), (-0.15, -0.04), (0, 0.06), (0.15, -0.04), (0.31, 0.06), (0.46, -0.04)],
                 [(-0.1, 0.45), (-0.1, 0.18), (0.1, 0.18), (0.1, 0.45)]]
    I["bag"] = [{"pts": [(-0.12, -0.2), (-0.34, 0.04), (-0.39, 0.3), (-0.2, 0.46), (0.2, 0.46), (0.39, 0.3), (0.34, 0.04), (0.12, -0.2)], "smooth": True},
                [(-0.16, -0.22), (0.16, -0.22)],
                [(-0.12, -0.23), (-0.22, -0.43), (0, -0.33), (0.22, -0.43), (0.12, -0.23)]]
    I["idea"] = [[(-0.1, 0.27)] + circ(0, -0.12, 0.3, a0=125, sweep=290, n=40) + [(0.1, 0.27)],
                 [(-0.11, 0.3), (0.11, 0.3)], [(-0.09, 0.38), (0.09, 0.38)], [(-0.05, 0.46), (0.05, 0.46)]]
    I["building"] = [_rect(-0.3, -0.46, 0.3, 0.46)] + \
                    [_rect(x, y, x + 0.12, y + 0.1) for y in (-0.34, -0.14, 0.06) for x in (-0.2, 0.08)] + \
                    [[(-0.08, 0.46), (-0.08, 0.26), (0.08, 0.26), (0.08, 0.46)]]
    I["check"] = [[(-0.4, 0.0), (-0.12, 0.3), (0.42, -0.36)]]
    I["cross"] = [[(-0.35, -0.35), (0.35, 0.35)], [(0.35, -0.35), (-0.35, 0.35)]]
    I["star"] = [[(0.5 * 0.95 * math.cos(math.radians(-90 + 144 * i)), 0.5 * 0.95 * math.sin(math.radians(-90 + 144 * i))) for i in range(6)]]
    I["book"] = [
        {"pts": [(-0.46, -0.32), (-0.23, -0.38), (0.0, -0.24), (0.23, -0.38), (0.46, -0.32)], "smooth": True},
        [(0.46, -0.32), (0.46, 0.34)],
        {"pts": [(0.46, 0.34), (0.23, 0.28), (0.0, 0.42), (-0.23, 0.28), (-0.46, 0.34)], "smooth": True},
        [(-0.46, 0.34), (-0.46, -0.32)],
        [(0.0, -0.24), (0.0, 0.42)],
        [(-0.37, -0.18), (-0.11, -0.12)], [(-0.37, -0.02), (-0.11, 0.04)], [(-0.37, 0.14), (-0.11, 0.20)],
        [(0.11, -0.12), (0.37, -0.18)], [(0.11, 0.04), (0.37, -0.02)], [(0.11, 0.20), (0.37, 0.14)],
        [(0.16, 0.32), (0.16, 0.48), (0.21, 0.43), (0.26, 0.48), (0.26, 0.30)],
    ]
    I["cup"] = [
        circ(-0.04, -0.10, 0.28, rx=0.28, ry=0.07, n=32),
        {"pts": [(-0.32, -0.10), (-0.28, 0.26), (-0.04, 0.35), (0.20, 0.26), (0.24, -0.10)], "smooth": True},
        {"pts": [(0.23, -0.02), (0.40, 0.00), (0.42, 0.14), (0.22, 0.20)], "smooth": True},
        circ(-0.04, 0.37, 0.42, rx=0.40, ry=0.08, a0=10, sweep=160, n=28),
        {"pts": [(-0.14, -0.22), (-0.19, -0.34), (-0.10, -0.45)], "smooth": True},
        {"pts": [(0.05, -0.22), (0.00, -0.34), (0.09, -0.45)], "smooth": True},
    ]
    I["water"] = [
        circ(0, -0.34, 0.28, rx=0.28, ry=0.06, n=28),
        [(-0.28, -0.34), (-0.20, 0.40)],
        [(0.28, -0.34), (0.20, 0.40)],
        circ(0, 0.40, 0.20, rx=0.20, ry=0.05, a0=0, sweep=180, n=24),
        {"pts": [(-0.25, -0.04), (-0.10, 0.01), (0.08, -0.05), (0.25, -0.01)], "smooth": True},
        circ(-0.06, 0.16, 0.035, n=14),
        circ(0.08, 0.26, 0.025, n=14),
    ]
    I["apple"] = [
        {"pts": [(0, -0.22), (0.18, -0.30), (0.36, -0.16), (0.38, 0.12), (0.24, 0.36), (0.08, 0.42), (0, 0.36), (-0.08, 0.42), (-0.24, 0.36), (-0.38, 0.12), (-0.36, -0.16), (-0.18, -0.30), (0, -0.22)], "smooth": True},
        {"pts": [(0, -0.22), (0.03, -0.38), (0.07, -0.45)], "smooth": True},
        {"pts": [(0.03, -0.34), (0.20, -0.44), (0.28, -0.34), (0.12, -0.28), (0.03, -0.34)], "smooth": True},
    ]
    I["car"] = [
        {"pts": [(-0.47, 0.20), (-0.47, 0.02), (-0.32, -0.02), (-0.18, -0.24), (0.16, -0.24), (0.32, -0.02), (0.47, 0.03), (0.47, 0.20)], "smooth": True},
        [(-0.47, 0.20), (-0.35, 0.20)], [(-0.13, 0.20), (0.13, 0.20)], [(0.35, 0.20), (0.47, 0.20)],
        [(-0.27, -0.02), (-0.15, -0.19), (0.00, -0.19), (0.00, -0.02), (-0.27, -0.02)],
        [(0.04, -0.02), (0.04, -0.19), (0.15, -0.19), (0.27, -0.02), (0.04, -0.02)],
        circ(-0.24, 0.22, 0.11, n=28), circ(-0.24, 0.22, 0.045, n=16),
        circ(0.24, 0.22, 0.11, n=28), circ(0.24, 0.22, 0.045, n=16),
        [(0.40, 0.06), (0.46, 0.06)],
    ]
    I["calendar"] = [
        _rect(-0.40, -0.32, 0.40, 0.42),
        [(-0.40, -0.10), (0.40, -0.10)],
        [(-0.22, -0.44), (-0.22, -0.24)], [(0.22, -0.44), (0.22, -0.24)],
        [(-0.26, 0.06), (-0.10, 0.06)], [(-0.02, 0.06), (0.14, 0.06)], [(0.20, 0.06), (0.30, 0.06)],
        [(-0.26, 0.22), (-0.10, 0.22)], [(-0.02, 0.22), (0.14, 0.22)], [(0.20, 0.22), (0.30, 0.22)],
    ]
    I["pen"] = [
        [(-0.38, 0.38), (-0.30, 0.14), (0.22, -0.38), (0.38, -0.22), (-0.14, 0.30), (-0.38, 0.38)],
        [(-0.30, 0.14), (-0.14, 0.30)],
        [(0.12, -0.28), (0.28, -0.12)],
    ]
    I["friends"] = [
        circ(-0.22, -0.30, 0.11, n=24), [(-0.22, -0.19), (-0.22, 0.14)],
        [(-0.42, -0.02), (-0.22, -0.10), (-0.04, -0.02)], [(-0.36, 0.44), (-0.22, 0.14), (-0.08, 0.44)],
        circ(0.22, -0.30, 0.11, n=24), [(0.22, -0.19), (0.22, 0.14)],
        [(0.04, -0.02), (0.22, -0.10), (0.42, -0.02)], [(0.08, 0.44), (0.22, 0.14), (0.36, 0.44)],
    ]
    I["smile"] = [
        circ(-0.24, -0.10, 0.13, n=28),
        circ(-0.24, -0.10, 0.05, n=18),
        circ(0.24, -0.10, 0.13, n=28),
        circ(0.24, -0.10, 0.05, n=18),
        circ(0.0, 0.04, 0.22, rx=0.22, ry=0.14, a0=18, sweep=144, n=28),
    ]
    return I


ICONS = _icons()


# ---------------------------------------------------------------- elementlar

class Element:
    """Bitta animatsiya qilinadigan narsa: matn qatori yoki chiziqlar to'plami.

    bbox ichida: A (alfa), C (premultiplied rang), R (har piksel paydo bo'ladigan progress 0..1).
    """

    def __init__(self, kind, bbox, A, C, R, tip_fn, sfx, weight, soft=0.02):
        self.kind, self.bbox, self.A, self.C, self.R = kind, bbox, A, C, R
        self.tip_fn, self.sfx, self.weight, self.soft = tip_fn, sfx, weight, soft
        self.t0 = self.t1 = 0.0

    def visible(self, p):
        s = self.soft
        v = np.clip((p * (1 + s) - self.R) / s, 0, 1)
        return self.A * v


class Canvas:
    def __init__(self, fmt, seed):
        self.fmt = fmt
        self.W, self.H = FORMATS[fmt]
        self.S = min(self.W, self.H) / 1080.0
        self.rng = np.random.default_rng(seed)
        self.grain = self._grain()

    def _grain(self):
        H, W = self.H, self.W
        g = self.rng.random((H, W)).astype(np.float32)
        img = Image.fromarray((g * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
        g = np.asarray(img, np.float32) / 255.0
        g = (g - g.mean()) / (g.std() + 1e-6)
        streak = self.rng.random((H // 6 + 1, W // 40 + 1)).astype(np.float32)
        streak = np.asarray(Image.fromarray((streak * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32) / 255
        tex = np.clip(0.78 + 0.22 * g - 0.12 * streak, 0.15, 1.0)
        holes = self.rng.random((H, W)) < 0.035
        tex[holes] *= 0.35
        return tex.astype(np.float32)

    def board(self):
        H, W, rng = self.H, self.W, self.rng
        base = np.array([22, 37, 31], np.float32) / 255
        img = np.ones((H, W, 3), np.float32) * base
        low = rng.random((H // 90 + 2, W // 90 + 2)).astype(np.float32)
        low = np.asarray(Image.fromarray((low * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32) / 255
        img += ((low - 0.5) * 0.035)[..., None]
        # eski o'chirilgan izlar
        sm = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(sm)
        for _ in range(int(14 * W * H / (1920 * 1080))):
            cx, cy = rng.uniform(0, W), rng.uniform(0, H)
            r = rng.uniform(120, 420) * self.S
            pts = circ(cx, cy, r, a0=rng.uniform(0, 360), sweep=rng.uniform(60, 200), n=30,
                       rx=r, ry=r * rng.uniform(0.3, 0.8))
            d.line(pts, fill=int(rng.uniform(20, 55)), width=int(rng.uniform(40, 110) * self.S))
        sm = np.asarray(sm.filter(ImageFilter.GaussianBlur(28 * self.S)), np.float32) / 255
        img += (sm * 0.07)[..., None] * np.array([0.9, 1.0, 0.95], np.float32)
        fine = rng.normal(0, 1, (H, W)).astype(np.float32)
        img += (fine * 0.008)[..., None]
        dust = (rng.random((H, W)) < 0.0012).astype(np.float32)
        dust = np.asarray(Image.fromarray((dust * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8)), np.float32) / 255
        img += (dust * 0.25)[..., None]
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        v = ((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2
        img *= (1 - 0.28 * np.clip(v, 0, 1.6) / 1.6)[..., None]
        return np.clip(img, 0, 1)

    # --- chalk alpha from a binary mask, with texture
    def chalkify(self, mask_img, bbox):
        x0, y0, x1, y1 = bbox
        m = np.asarray(mask_img.filter(ImageFilter.GaussianBlur(0.9 * self.S)), np.float32) / 255
        g = self.grain[y0:y1, x0:x1]
        return np.clip(m * (0.35 + 0.75 * g), 0, 1) * 0.97

    def _clip_bbox(self, x0, y0, x1, y1):
        return (max(0, int(x0)), max(0, int(y0)), min(self.W, int(math.ceil(x1))), min(self.H, int(math.ceil(y1))))

    # --- strokes
    def stroke_element(self, polylines, color, width, kind="line", seed=0):
        rng = np.random.default_rng(seed)
        lines = []
        for pl in polylines:
            arr = resample(pl, 5 * self.S)
            arr = jitter(arr, 1.4 * self.S, rng)
            lines.append(arr)
        allp = np.concatenate(lines)
        pad = width * 2 + 6
        bbox = self._clip_bbox(allp[:, 0].min() - pad, allp[:, 1].min() - pad, allp[:, 0].max() + pad, allp[:, 1].max() + pad)
        x0, y0, x1, y1 = bbox
        w, h = x1 - x0, y1 - y0
        gap = 60 * self.S
        seglens = [np.linalg.norm(np.diff(a, axis=0), axis=1) for a in lines]
        total = sum(s.sum() for s in seglens) + gap * (len(lines) - 1)
        total = max(total, 1.0)
        mask = Image.new("L", (w, h), 0)
        dm = ImageDraw.Draw(mask)
        rmap = Image.new("I", (w, h), 65535)
        segs = []
        acc = 0.0
        cum_pts = []
        for a, sl in zip(lines, seglens):
            loc = a - [x0, y0]
            cum = acc + np.concatenate([[0], np.cumsum(sl)])
            cum_pts.append((cum / total, a))
            for i in range(len(loc) - 1):
                segs.append((tuple(loc[i]), tuple(loc[i + 1]), cum[i] / total))
            acc = cum[-1] + gap
            # width variation: draw with slightly varying width
            for i in range(len(loc) - 1):
                ww = max(2, int(width * (0.85 + 0.3 * rng.random())))
                dm.line([tuple(loc[i]), tuple(loc[i + 1])], fill=255, width=ww)
                r = ww / 2
                dm.ellipse([loc[i][0] - r, loc[i][1] - r, loc[i][0] + r, loc[i][1] + r], fill=255)
        dr = ImageDraw.Draw(rmap)
        rw = int(width + 8 * self.S)
        for p, q, val in reversed(segs):
            v = int(val * 65000)
            dr.line([p, q], fill=v, width=rw)
            r = rw / 2
            dr.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=v)
        A = self.chalkify(mask, bbox)
        R = np.asarray(rmap, np.float32) / 65000.0
        R = np.minimum(R, 1.0)
        col = np.array(COLORS[color], np.float32) / 255
        C = A[..., None] * col

        def tip(p):
            for fr, a in cum_pts:
                if p <= fr[-1] + 1e-6:
                    i = int(np.clip(np.searchsorted(fr, p), 1, len(fr) - 1))
                    t = (p - fr[i - 1]) / max(fr[i] - fr[i - 1], 1e-9)
                    t = min(max(t, 0), 1)
                    return tuple(a[i - 1] + (a[i] - a[i - 1]) * t)
            return tuple(cum_pts[-1][1][-1])

        return Element(kind, bbox, A, C, R, tip, kind, total, soft=0.012)

    # --- text line (left-to-right reveal)
    def text_line_element(self, chars, x, y_base, size, fpath, kind="write"):
        f = font(fpath, size)
        s = "".join(c for c, _ in chars)
        disp = to_display(s)
        width = f.getlength(disp)
        asc, desc = f.getmetrics()
        pad = int(10 * self.S)
        over = int(size * 0.3)
        bbox = self._clip_bbox(x - pad - over * 0.5, y_base - asc - pad, x + width + pad + over, y_base + desc + pad)
        x0, y0, x1, y1 = bbox
        w, h = x1 - x0, y1 - y0
        # per-colour masks
        A_tot = np.zeros((h, w), np.float32)
        C = np.zeros((h, w, 3), np.float32)
        runs, cur, curc = [], "", None
        for c, col in chars:
            if col != curc and cur:
                runs.append((cur, curc))
                cur = ""
            cur += c
            curc = col
        if cur:
            runs.append((cur, curc))
        prefix = ""
        for txt, col in runs:
            m = Image.new("L", (w, h), 0)
            ImageDraw.Draw(m).text((x - x0 + f.getlength(to_display(prefix)), y_base - y0), to_display(txt), font=f, fill=255, anchor="ls")
            a = self.chalkify(m, bbox)
            C += a[..., None] * (np.array(COLORS[col], np.float32) / 255)
            A_tot = A_tot + a * (1 - A_tot)
            prefix += txt
        xs = (np.arange(w, dtype=np.float32) + x0 - x) / max(width, 1)
        R = np.broadcast_to(np.clip(xs, 0, 1)[None, :], (h, w)).copy()
        ymid = y_base - asc * 0.35

        def tip(p):
            return (x + p * width, ymid + 0.25 * asc * math.sin(p * len(s) * 2.1))

        el = Element(kind, bbox, A_tot, C, R, tip, "write", max(len(s.strip()), 1), soft=0.6 / max(len(s), 1))
        el.text = s
        el.width = width
        return el


# ---------------------------------------------------------------- sahna qurish

class SceneError(Exception):
    pass


def wrap_text(chars, f, maxw):
    """chars: [(c,col)] -> list of lines, each list of (index, c, col)."""
    words, cur = [], []
    for i, (c, col) in enumerate(chars):
        if c == " ":
            if cur:
                words.append(cur)
            cur = []
        else:
            cur.append((i, c, col))
    if cur:
        words.append(cur)
    lines, line = [], []
    for w in words:
        cand = line + ([(-1, " ", "white")] if line else []) + w
        if line and f.getlength(to_display("".join(c for _, c, _ in cand))) > maxw:
            lines.append(line)
            line = list(w)
        else:
            line = cand
    if line:
        lines.append(line)
    return lines


def balance_lines(chars, f, lines, maxw):
    """Qatorlar sonini saqlagan holda eng uzun qatorni qisqartiradi (yolg'iz so'z qolmasin)."""
    if len(lines) < 2:
        return lines
    n = len(lines)
    lo = max(f.getlength(to_display("".join(c for _, c, _ in ln))) for ln in lines) / n * (n - 0.6)
    best = lines
    w = maxw
    while w > lo:
        w -= 8
        cand = wrap_text(chars, f, w)
        if len(cand) > n:
            break
        best = cand
    return best


def fit_text(text, fmt, title, box):
    chars = parse_markup(text)
    mx, mn = font_limits(fmt, title)
    x0, y0, x1, y1 = box
    maxw, maxh = x1 - x0, y1 - y0
    size = mx
    while size >= mn:
        f = font(FONT_BOLD, size)
        lines = wrap_text(chars, f, maxw)
        lh = size * 1.12
        widest = max(f.getlength(to_display("".join(c for _, c, _ in ln))) for ln in lines)
        if len(lines) * lh <= maxh and widest <= maxw and len(lines) <= 3:
            return size, balance_lines(chars, f, lines, maxw)
        size -= 2
    raise SceneError("matn sig'madi (eng kichik shriftda ham): \"%s\" — qisqartiring" % plain(text))


def area_map(box):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    m = min(w, h)
    return (lambda p: (x0 + p[0] * w, y0 + p[1] * h)), m


def build_scene(cv, sc, idx, fmt, problems):
    title = bool(sc.get("title"))
    tbox, dbox = layout_boxes(fmt, title)
    has_draw = bool(sc.get("drawing"))
    if not has_draw:
        # chizma bo'lmasa matnni markazroqqa tushiramiz
        tbox = (tbox[0], tbox[1], tbox[2], dbox[3] - (dbox[3] - tbox[1]) * 0.25)
    text = normalize_uz(sc["text"])
    size, lines = fit_text(text, fmt, title, tbox)
    f = font(FONT_BOLD, size)
    lh = size * 1.12
    asc, desc = f.getmetrics()
    block_h = lh * (len(lines) - 1) + asc + desc * 0.5
    ytop = tbox[1] + max(0, ((tbox[3] - tbox[1]) - block_h) / 2) if (title or not has_draw) else tbox[1] + max(0, ((tbox[3] - tbox[1]) - block_h) * 0.25)
    elements, text_lines_geo = [], []
    for li, ln in enumerate(lines):
        chars = [(c, col) for _, c, col in ln]
        s = "".join(chars_[0] for chars_ in chars)
        wpx = f.getlength(to_display(s))
        x = (tbox[0] + tbox[2]) / 2 - wpx / 2
        yb = ytop + asc + li * lh
        el = cv.text_line_element(chars, x, yb, size, FONT_BOLD)
        # tahrir uchun: sarlavha matni (manifest uchun) — qaysi sahna/blok ekaniga bog'lanadi
        el.src = {"scene": idx, "block": "title"} if sc.get("title") else None
        elements.append(el)
        text_lines_geo.append((ln, x, yb, f))
    # chizmalar
    amap, unit = area_map(dbox)
    for k, d in enumerate(sc.get("drawing", [])):
        res = build_drawing(cv, d, amap, unit, dbox, idx * 100 + k, problems, idx)
        for el in (res if isinstance(res, list) else [res]):
            if el is not None:
                el.desc = "%d-chizma (%s)" % (k + 1, d.get("name") or d.get("text") or d.get("type"))
                elements.append(el)
    # kalit so'z tagiga chizish
    hl = sc.get("highlight")
    ul = None
    if hl:
        hl_n = normalize_uz(hl).lower()
        flat = "".join(c for c, _ in parse_markup(text)).lower()
        pos = flat.find(hl_n)
        if pos < 0:
            problems.append((idx, "xato", "highlight \"%s\" doskadagi matnda topilmadi" % hl))
        else:
            rng_ = set(range(pos, pos + len(hl_n)))
            polys = []
            for ln, x, yb, ff in text_lines_geo:
                idxs = [j for j, (i, _, _) in enumerate(ln) if i in rng_]
                if not idxs:
                    continue
                s_all = "".join(c for _, c, _ in ln)
                a, b = idxs[0], idxs[-1] + 1
                xa = x + ff.getlength(to_display(s_all[:a]))
                xb = x + ff.getlength(to_display(s_all[:b]))
                yu = yb + ff.getmetrics()[1] * 0.55
                ext = 0.04 * (xb - xa) + 6 * cv.S
                n = 8
                pts = [(xa - ext + (xb - xa + 2 * ext) * i / n, yu + 3 * cv.S * math.sin(i * 1.7)) for i in range(n + 1)]
                polys.append(pts)
            if polys:
                ul = cv.stroke_element(polys, "yellow", max(5, int(8 * cv.S)), kind="underline", seed=idx * 7 + 3)
    else:
        problems.append((idx, "xato", "highlight (kalit so'z) berilmagan"))
    return elements, ul


def build_image(cv, d, amap, dbox, seed, problems, idx):
    """Rangli rasm elementi (Pixabay yoki qo'lda yuklangan fayl). Bo'r kabi chap-o'ngga ochiladi.
    Fayl topilmasa, rasm shunchaki o'tkazib yuboriladi (video baribir chiqadi)."""
    path = d.get("file")
    if not path or not os.path.exists(path):
        problems.append((idx, "ogohlantirish", "rasm topilmadi, o'tkazib yuborildi: %s" % (d.get("name") or path)))
        return None
    try:
        im = Image.open(path).convert("RGBA")
    except Exception as exc:
        problems.append((idx, "ogohlantirish", "rasmni o'qib bo'lmadi (%s): %s" % (d.get("name"), exc)))
        return None
    dx0, dy0, dx1, dy1 = dbox
    h = float(d.get("h", 0.2)) * (dy1 - dy0)
    w = im.width * h / max(im.height, 1)
    maxw = (dx1 - dx0) * float(d.get("maxw", 0.5))
    if w > maxw:
        w = maxw
        h = im.height * w / max(im.width, 1)
    w, h = max(8, int(w)), max(8, int(h))
    im = im.resize((w, h), Image.LANCZOS)
    cx, cy = amap(d.get("at", [0.8, 0.9]))
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    X0, Y0 = max(0, x0), max(0, y0)
    X1, Y1 = min(cv.W, x0 + w), min(cv.H, y0 + h)
    if X1 <= X0 or Y1 <= Y0:
        problems.append((idx, "ogohlantirish", "rasm kadrdan tashqarida: %s" % d.get("name")))
        return None
    arr = np.asarray(im, np.float32) / 255.0
    arr = arr[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]
    alpha = arr[..., 3]
    rgb = arr[..., :3]
    rng = np.random.default_rng(seed)
    xs = np.linspace(0, 1, arr.shape[1], dtype=np.float32)[None, :]
    noise = rng.random(arr.shape[:2]).astype(np.float32)
    R = np.clip(0.8 * xs + 0.2 * noise, 0, 1).astype(np.float32)
    A = alpha.astype(np.float32)
    C = A[..., None] * rgb
    bbox = (X0, Y0, X1, Y1)

    def tip(p):
        return (X0 + min(max(p, 0), 1) * (X1 - X0), (Y0 + Y1) / 2)

    el = Element("image", bbox, A, C, R, tip, "image", 1.0, soft=0.05)
    el.motion = bool(d.get("motion"))
    return el


def build_drawing(cv, d, amap, unit, dbox, seed, problems, idx):
    t = d.get("type")
    color = d.get("color", "white")
    if color not in COLORS:
        problems.append((idx, "xato", "noma'lum rang: %s (white/yellow/blue)" % color))
        color = "white"
    W = max(4, int(7 * cv.S * d.get("weight", 1.0)))

    def chk(p, name="nuqta"):
        if not (-0.02 <= p[0] <= 1.02 and -0.02 <= p[1] <= 1.02):
            problems.append((idx, "xato", "%s chizma maydonidan tashqarida: %s (0..1 bo'lishi kerak)" % (name, p)))

    if t == "image":
        return build_image(cv, d, amap, dbox, seed, problems, idx)

    if t in ("label", "number"):
        raw = normalize_uz(str(d["text"]))
        at = d["at"]
        chk(at, t)
        # ^so'z^ — sariq (va ostiga chiziladi), ~so'z~ — och ko'k; qolgani rang = color
        chars, ymarks, in_y, in_b = [], [], False, False
        for ch in raw:
            if ch == "^":
                if in_y:
                    ymarks[-1][1] = len(chars)
                else:
                    ymarks.append([len(chars), None])
                in_y = not in_y
                continue
            if ch == "~":
                in_b = not in_b
                continue
            chars.append((ch, "yellow" if in_y else ("blue" if in_b else color)))
        for ym in ymarks:
            if ym[1] is None:
                ym[1] = len(chars)
        txt = "".join(c for c, _ in chars)
        size = d.get("size", 0.25 if t == "number" else 0.13) * unit
        size = max(30 * cv.S, size)
        fpath = FONT_BOLD if t == "number" or d.get("bold") else FONT_REG
        # Matn chizma kengligiga sig'sin deb o'lchamni kamaytiramiz (belgi uchun joy ham hisobga olinadi)
        maxw = (dbox[2] - dbox[0]) - 60 * cv.S
        mark_ = d.get("mark")
        while size > 0.045 * unit and font(fpath, int(size)).getlength(to_display(txt)) + (size * 1.3 if mark_ else 0) > maxw:
            size -= 2 * cv.S
        f = font(fpath, size)
        wpx = f.getlength(to_display(txt))
        cx, cy = amap(at)
        asc, desc = f.getmetrics()
        # ✓ / ✗ belgisi (mark): Caveat shriftida yo'q, shuning uchun vektor ikonka sifatida chiziladi
        mark = d.get("mark")
        ic = size * 0.95 if mark else 0.0
        gap = size * 0.35 if mark else 0.0
        # ✓/✗ belgisi gapning BOSHIDA (chapda); boshqa shakllar (ikonka) gap OXIRIDA (o'ngda) — videodagidek
        left_mark = mark in ("check", "cross")
        x = cx - (wpx + ic + gap) / 2
        tx = x + ic + gap if left_mark else x
        yb = cy + (asc - desc) / 2 - asc * 0.1
        if x < dbox[0] - 40 * cv.S or x + ic + gap + wpx > dbox[2] + 40 * cv.S or yb - asc < dbox[1] - 60 * cv.S or yb + desc > dbox[3] + 50 * cv.S:
            problems.append((idx, "xato", "yozuv \"%s\" chizma maydoniga sig'madi — o'lcham yoki joyni o'zgartiring" % txt))
        if len(txt) > 22 and t == "label":
            problems.append((idx, "ogohlantirish", "chizmadagi yozuv uzun: \"%s\"" % txt))
        el = cv.text_line_element(chars, tx, yb, size, fpath, kind="label")
        el.src = d.get("src")  # {"scene", "block"} — plan_to_spec beradi (tahrir manifest uchun)
        out = []
        if mark:
            if mark not in ICONS:
                problems.append((idx, "xato", "noma'lum belgi: %s" % mark))
            else:
                icx = (x + ic / 2) if left_mark else (tx + wpx + gap + ic / 2)
                icy = yb - asc * 0.4
                ipolys = []
                for pl in ICONS[mark]:
                    sm = False
                    if isinstance(pl, dict):
                        sm, pl = pl.get("smooth"), pl["pts"]
                    pts = [(icx + px * ic, icy + py * ic) for px, py in pl]
                    ipolys.append(catmull(pts) if sm else pts)
                if ipolys:
                    out.append(cv.stroke_element(ipolys, color, max(3, int(W * 0.8)), kind="line", seed=seed + 7))
        out.append(el)
        # ^sariq^ so'zlar tagiga chiziq (videodagi kabi kalit so'z tagi)
        uy = yb + size * 0.16
        for a, b in ymarks:
            if b <= a:
                continue
            x0 = tx + f.getlength(to_display(txt[:a]))
            x1 = tx + f.getlength(to_display(txt[:b]))
            out.append(cv.stroke_element([[(x0, uy), (x1, uy)]], "yellow", max(3, int(W * 0.7)), kind="line", seed=seed + 11 + a))
        return out if len(out) > 1 or mark else el
    polys = []
    if t == "line":
        pts = [amap(p) for p in d["points"]]
        for p in d["points"]:
            chk(p)
        polys = [catmull(pts) if d.get("smooth") else pts]
    elif t == "arrow":
        a, b = d["from"], d["to"]
        chk(a)
        chk(b)
        pa, pb = np.array(amap(a)), np.array(amap(b))
        v = pb - pa
        L = np.linalg.norm(v) + 1e-9
        nrm = np.array([-v[1], v[0]]) / L
        if nrm[1] > 1e-6 or (abs(nrm[1]) <= 1e-6 and nrm[0] > 0):
            nrm = -nrm          # musbat curve — yuqoriga (vertikal bo'lsa chapga) egiladi
        bend = d.get("curve", 0.0)
        if bend:
            ctrl = (pa + pb) / 2 + nrm * bend * 2 * L
            ts = np.linspace(0, 1, 40)[:, None]
            shaft = [tuple(q) for q in ((1 - ts) ** 2 * pa + 2 * (1 - ts) * ts * ctrl + ts ** 2 * pb)]
        else:
            shaft = [tuple(pa), tuple(pb)]
        last = np.array(shaft[-1]) - np.array(shaft[-3] if len(shaft) > 2 else shaft[0])
        last /= (np.linalg.norm(last) + 1e-9)
        hs = min(0.3 * L, 34 * cv.S * d.get("head", 1.0) + W)
        ang = math.radians(28)
        rot = lambda vv, a_: np.array([vv[0] * math.cos(a_) - vv[1] * math.sin(a_), vv[0] * math.sin(a_) + vv[1] * math.cos(a_)])
        h1 = pb - rot(last, ang) * hs
        h2 = pb - rot(last, -ang) * hs
        polys = [shaft, [tuple(h1), tuple(pb), tuple(h2)]]
        if d.get("double"):
            first = np.array(shaft[2] if len(shaft) > 2 else shaft[-1]) - np.array(shaft[0])
            first /= (np.linalg.norm(first) + 1e-9)
            polys.append([tuple(pa + rot(first, ang) * hs), tuple(pa), tuple(pa + rot(first, -ang) * hs)])
    elif t in ("circle", "ellipse"):
        c = d["center"]
        chk(c, "markaz")
        cx, cy = amap(c)
        r = d.get("r", 0.2) * unit
        rx = d.get("rx", d.get("r", 0.2)) * unit
        ry = d.get("ry", d.get("r", 0.2)) * unit
        if t == "circle":
            rx = ry = r
        if cx - rx < dbox[0] - 30 or cx + rx > dbox[2] + 30 or cy - ry < dbox[1] - 30 or cy + ry > dbox[3] + 30:
            problems.append((idx, "xato", "%s chizma maydonidan chiqib ketdi" % t))
        polys = [circ(cx, cy, 0, a0=np.random.default_rng(seed).uniform(-140, -60), sweep=370, n=64, rx=rx, ry=ry)]
    elif t == "rect":
        bx = d["box"]
        chk(bx[:2])
        chk(bx[2:])
        p0, p1 = amap(bx[:2]), amap(bx[2:])
        o = 6 * cv.S
        polys = [[(p0[0] - o, p0[1]), (p1[0], p0[1]), (p1[0], p1[1]), (p0[0], p1[1]), (p0[0], p0[1] - o)]]
    elif t == "icon":
        name = d.get("name")
        if name not in ICONS:
            problems.append((idx, "xato", "noma'lum ikonka: %s. Bor: %s" % (name, ", ".join(sorted(ICONS)))))
            return None
        at = d["at"]
        chk(at, "ikonka")
        cx, cy = amap(at)
        s = d.get("size", 0.35) * unit
        if cx - s / 2 < dbox[0] - 30 or cx + s / 2 > dbox[2] + 30 or cy - s / 2 < dbox[1] - 30 or cy + s / 2 > dbox[3] + 30:
            problems.append((idx, "xato", "ikonka %s chizma maydonidan chiqib ketdi" % name))
        for pl in ICONS[name]:
            sm = False
            if isinstance(pl, dict):
                sm, pl = pl.get("smooth"), pl["pts"]
            pts = [(cx + x * s, cy + y * s) for x, y in pl]
            polys.append(catmull(pts) if sm else pts)
    else:
        problems.append((idx, "xato", "noma'lum chizma turi: %s" % t))
        return None
    return cv.stroke_element(polys, color, W, kind="line", seed=seed)


# ---------------------------------------------------------------- vaqt jadvali

def voice_words(s):
    return len(re.findall(r"\w+", s))


def plan_durations(spec, needs=None):
    scenes = spec["scenes"]
    base = []
    for sc in scenes:
        if sc.get("duration"):
            base.append(float(sc["duration"]))
        else:
            base.append(max(6.0, voice_words(sc.get("voice", "")) / 2.0 + 1.2))
    if needs:
        base = [b if sc.get("duration") else max(b, n) for sc, b, n in zip(scenes, base, needs)]
    target = spec.get("duration")
    if target:
        k = float(target) / sum(base)
        base = [b * k for b in base]
    # kadrlarga yaxlitlash
    frames, acc, prev = [], 0.0, 0
    for b in base:
        acc += b
        f = int(round(acc * FPS))
        frames.append(f - prev)
        prev = f
    return frames


def want_time(el):
    if el.kind == "image":
        return 1.6
    if el.kind == "write":
        return max(0.5, len(el.text) / 15.0)
    if el.kind == "label":
        return max(0.35, len(el.text) / 13.0)
    return min(1.6, max(0.35, el.weight / 950.0))


def overlaps(elements, S):
    """Chiziqlari ustma-ust tushgan elementlar juftlari."""
    out = []
    for i in range(len(elements)):
        for j in range(i + 1, len(elements)):
            a, b = elements[i], elements[j]
            x0, y0 = max(a.bbox[0], b.bbox[0]), max(a.bbox[1], b.bbox[1])
            x1, y1 = min(a.bbox[2], b.bbox[2]), min(a.bbox[3], b.bbox[3])
            if x0 >= x1 or y0 >= y1:
                continue
            ma = a.A[y0 - a.bbox[1]:y1 - a.bbox[1], x0 - a.bbox[0]:x1 - a.bbox[0]] > 0.25
            mb = b.A[y0 - b.bbox[1]:y1 - b.bbox[1], x0 - b.bbox[0]:x1 - b.bbox[0]] > 0.25
            n = int((ma & mb).sum())
            if n > 60 * S * S:
                out.append((getattr(a, "desc", "matn"), getattr(b, "desc", "matn"), n))
    return out


def content_need(elements, ul, first):
    t = 0.0 if first else ERASE_T
    t += 0.8 * sum(want_time(e) for e in elements) + 0.12 * len(elements)
    t += (UNDERLINE_T + 0.15 if ul else 0) + MIN_HOLD
    return t


def schedule(scene, elements, ul, nframes, first):
    D = nframes / FPS
    t = 0.0 if first else ERASE_T
    reserve = (UNDERLINE_T + 0.15 if ul else 0) + MIN_HOLD
    want = [want_time(el) for el in elements]
    gaps = 0.12 * len(elements)
    avail = D - t - reserve - gaps
    total = sum(want)
    k = min(1.0, avail / total) if total > 0 else 1.0
    if k < 0.45:
        k = max(k, 0.2)
    for el, w in zip(elements, want):
        el.t0 = t
        el.t1 = t + w * k
        t = el.t1 + 0.12
    if ul:
        ul.t0 = t + 0.05
        ul.t1 = ul.t0 + UNDERLINE_T
        t = ul.t1
    return k, D - t


# ---------------------------------------------------------------- sprite'lar

def chalk_sprite(S):
    L, Wd = int(105 * S), int(21 * S)
    img = Image.new("RGBA", (L + 20, Wd + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([10, 10, 10 + L, 10 + Wd], radius=int(5 * S), fill=(246, 244, 236, 255))
    d.line([(14, 10 + Wd * 0.72), (10 + L - 4, 10 + Wd * 0.72)], fill=(214, 212, 204, 255), width=max(2, int(4 * S)))
    img = img.rotate(32, expand=True, resample=Image.BICUBIC)
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    a = img.split()[3].filter(ImageFilter.GaussianBlur(5 * S))
    sh.putalpha(a.point(lambda v: int(v * 0.45)))
    out = Image.new("RGBA", (img.size[0] + int(14 * S), img.size[1] + int(14 * S)), (0, 0, 0, 0))
    out.alpha_composite(sh, (int(10 * S), int(12 * S)))
    out.alpha_composite(img, (0, 0))
    arr = np.asarray(out, np.float32) / 255
    # yozish uchi — chap-past burchak
    ys, xs = np.nonzero(arr[..., 3] > 0.5)
    tip = (xs.min(), ys.max()) if len(xs) else (0, 0)
    return arr, tip


def rag_sprite(S, rng):
    w, h = int(330 * S), int(220 * S)
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    pts = []
    for i in range(18):
        a = 2 * math.pi * i / 18
        r = 1 + rng.uniform(-0.12, 0.12)
        pts.append((w / 2 + math.cos(a) * w * 0.42 * r, h / 2 + math.sin(a) * h * 0.4 * r))
    d.polygon(pts, fill=255)
    m = np.asarray(img.filter(ImageFilter.GaussianBlur(6 * S)), np.float32) / 255
    tex = rng.random((h, w)).astype(np.float32)
    tex = np.asarray(Image.fromarray((tex * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.6)), np.float32) / 255
    folds = 0.5 + 0.5 * np.sin(np.linspace(0, 9, w))[None, :] * np.cos(np.linspace(0, 4, h))[:, None]
    base = 0.50 + 0.12 * (tex - 0.5) + 0.07 * folds
    rgb = np.stack([base * 0.98, base * 0.97, base * 0.93], -1)
    return np.concatenate([rgb, m[..., None]], -1).astype(np.float32)


def blit(frame, spr, x, y):
    h, w = spr.shape[:2]
    H, W = frame.shape[:2]
    x, y = int(x), int(y)
    xa, ya, xb, yb = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if xa >= xb or ya >= yb:
        return
    s = spr[ya - y:yb - y, xa - x:xb - x]
    a = s[..., 3:4]
    frame[ya:yb, xa:xb] = frame[ya:yb, xa:xb] * (1 - a) + s[..., :3] * a


# ---------------------------------------------------------------- tovush

def bandnoise(n, lo, hi, rng):
    if n <= 0:
        return np.zeros(0, np.float32)
    x = rng.standard_normal(n)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    y = np.fft.irfft(X, n)
    return (y / (np.std(y) + 1e-9)).astype(np.float32)


def env_ar(n, att, rel):
    e = np.ones(n, np.float32)
    a, r = min(n, int(att * SR)), min(n, int(rel * SR))
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def sfx_write(dur, nchars, rng):
    n = int(dur * SR)
    if n < 10:
        return np.zeros(n, np.float32)
    noise = bandnoise(n, 1800, 7500, rng)
    env = np.zeros(n, np.float32) + 0.12
    k = max(2, int(nchars * 2.3))
    for t in np.sort(rng.uniform(0, dur, k)):
        i = int(t * SR)
        L = int(rng.uniform(0.05, 0.12) * SR)
        seg = np.exp(-np.linspace(0, 4, L)) * rng.uniform(0.6, 1.0)
        a = min(n, i + L) - i
        env[i:i + a] += seg[:a].astype(np.float32)
        if rng.random() < 0.5:   # bo'r "tik"
            env[i:i + int(0.004 * SR)] += 1.2
    return noise * np.clip(env, 0, 1.6) * env_ar(n, 0.02, 0.05) * 0.10


def sfx_line(dur, rng, level=0.09):
    n = int(dur * SR)
    if n < 10:
        return np.zeros(n, np.float32)
    noise = bandnoise(n, 900, 4500, rng)
    m = bandnoise(n, 1, 9, rng)
    env = 0.65 + 0.35 * np.tanh(m)
    out = noise * env * env_ar(n, 0.025, 0.06) * level
    click = min(n, int(0.006 * SR))
    out[:click] += (rng.standard_normal(click) * np.linspace(1, 0, click) * 0.25).astype(np.float32)
    return out


def sfx_erase(dur, passes, rng):
    n = int(dur * SR)
    noise = bandnoise(n, 120, 1500, rng) * 0.6 + bandnoise(n, 1500, 3500, rng) * 0.15
    t = np.linspace(0, 1, n)
    env = 0.35 + 0.65 * np.abs(np.sin(np.pi * passes * t))
    return noise * env * env_ar(n, 0.05, 0.12) * 0.13


def build_audio(timeline, total_frames, seed, sfx_volume=0.10):
    rng = np.random.default_rng(seed + 991)
    out = np.zeros(int(total_frames / FPS * SR) + SR, np.float32)

    def add(t0, x):
        i = int(t0 * SR)
        j = min(len(out), i + len(x))
        if j > i:
            out[i:j] += x[: j - i]

    for item in timeline:
        kind, t0, t1 = item["kind"], item["t0"], item["t1"]
        if kind in ("write", "label"):
            add(t0, sfx_write(t1 - t0, item.get("chars", 8), rng))
        elif kind == "line":
            add(t0, sfx_line(t1 - t0, rng))
        elif kind == "underline":
            add(t0, sfx_line(t1 - t0, rng, level=0.11))
        elif kind == "erase":
            add(t0, sfx_erase(t1 - t0, item.get("passes", 3), rng))
    pk = np.max(np.abs(out)) + 1e-9
    out = out * min(1.0, 0.42 / pk) * float(sfx_volume)
    out = out[: int(total_frames / FPS * SR)]
    return out


def write_wav(path, x):
    x16 = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    st = np.stack([x16, x16], 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(st.tobytes())


# ---------------------------------------------------------------- yig'ish

def load_spec(path):
    with open(path, encoding="utf-8") as fh:
        spec = json.load(fh)
    fmt = spec.get("format", "16:9")
    if fmt not in FORMATS:
        raise SystemExit("format 16:9 yoki 9:16 bo'lishi kerak")
    return spec, fmt


def prepare(spec, fmt):
    seed = zlib.crc32(spec.get("topic", "doskada").encode("utf-8"))
    cv = Canvas(fmt, seed)
    problems = []
    scenes = spec["scenes"]
    built, needs = [], []
    for i, sc in enumerate(scenes):
        try:
            els, ul = build_scene(cv, sc, i, fmt, problems)
        except SceneError as e:
            problems.append((i, "xato", str(e)))
            els, ul = [], None
        built.append((els, ul))
        needs.append(content_need(els, ul, i == 0))
    frames = plan_durations(spec, needs)
    for i, sc in enumerate(scenes):
        t_plain = plain(normalize_uz(sc.get("text", "")))
        nw = len(t_plain.split())
        if nw > MAX_TEXT_WORDS:
            problems.append((i, "xato", "doskadagi matn %d so'z (ko'pi bilan %d)" % (nw, MAX_TEXT_WORDS)))
        allstr = sc.get("text", "") + " " + sc.get("voice", "") + " " + " ".join(str(d.get("text", "")) for d in sc.get("drawing", []))
        if re.search(r"[\u0400-\u04FF]", allstr):
            problems.append((i, "xato", "lotin matnida kirill harfi bor: %s" % ", ".join(sorted(set(re.findall(r"[\u0400-\u04FF]", allstr))))))
        miss = missing_glyphs(normalize_uz(allstr.replace("^", "").replace("~", "")))
        if miss:
            problems.append((i, "xato", "shriftda yo'q belgilar: %s" % " ".join(miss)))
        voice = normalize_uz(sc.get("voice", ""))
        nsent = len([x for x in re.split(r"[.!?]+", voice) if x.strip()])
        if nsent > 2:
            problems.append((i, "ogohlantirish", "ovoz matni %d jumla (1–2 tavsiya)" % nsent))
        D = frames[i] / FPS
        wps = voice_words(voice) / max(D - 0.5, 0.1)
        if wps > 2.4:
            problems.append((i, "ogohlantirish", "ovoz matni sahnaga uzun: %.1f so'z/s (%.1f s) — qisqartiring" % (wps, D)))
        if D < 6 or D > 12.5:
            problems.append((i, "ogohlantirish", "sahna davomiyligi %.1f s (8–10 s tavsiya)" % D))
        els, ul = built[i]
        for an, bn, n in overlaps(els, cv.S):
            problems.append((i, "xato", "%s va %s ustma-ust tushdi — joyini suring" % (an, bn)))
        k, hold = schedule(sc, els, ul, frames[i], i == 0)
        if k < 0.55 and els:
            problems.append((i, "ogohlantirish", "animatsiya siqildi (tezlik x%.1f) — chizmani soddalashtiring yoki sahnalar sonini kamaytiring" % (1 / k)))
    return cv, frames, built, problems


def report(spec, fmt, frames, problems):
    print("Mavzu: %s | format %s | %d sahna | jami %.1f s" % (spec.get("topic", "?"), fmt, len(frames), sum(frames) / FPS))
    t = 0
    for i, sc in enumerate(spec["scenes"]):
        D = frames[i] / FPS
        print("  %2d. [%5.1f–%5.1f] %s" % (i + 1, t, t + D, plain(normalize_uz(sc["text"]))))
        t += D
    errs = [p for p in problems if p[1] == "xato"]
    for i, lvl, msg in problems:
        print("  %s — %d-sahna: %s" % (lvl.upper(), i + 1, msg))
    if not problems:
        print("  Muammo topilmadi.")
    return len(errs)


def draw_moving(frame, el, tau, alpha=None):
    """To'liq ochilgan rasmni sekin suzdirib va biroz kattalashtirib chizadi. tau: ochilgandan keyingi vaqt (s).
    tau=0 da harakat nolga teng, shuning uchun sakrash bo'lmaydi.
    alpha berilsa, qoplama kanali ham yangilanadi (o'chirishdan oldin rasmni joyida qotirish uchun)."""
    x0, y0, x1, y1 = el.bbox
    w, h = x1 - x0, y1 - y0
    ease = min(1.0, tau / 0.8)
    scale = 1.0 + ease * (0.035 + 0.025 * math.sin(tau * 1.4))
    dy = -ease * 0.035 * h * math.sin(tau * 2.1)
    nw, nh = max(2, int(round(w * scale))), max(2, int(round(h * scale)))
    rgba = np.dstack([el.C / np.maximum(el.A, 1e-4)[..., None], el.A])
    img = Image.fromarray((np.clip(rgba, 0, 1) * 255).astype(np.uint8), "RGBA").resize((nw, nh), Image.BILINEAR)
    arr = np.asarray(img, np.float32) / 255.0
    px = x0 + (w - nw) // 2
    py = int(round(y0 + (h - nh) / 2 + dy))
    H, W = frame.shape[:2]
    X0, Y0, X1, Y1 = max(0, px), max(0, py), min(W, px + nw), min(H, py + nh)
    if X1 <= X0 or Y1 <= Y0:
        return
    part = arr[Y0 - py:Y1 - py, X0 - px:X1 - px]
    a = part[..., 3:4]
    frame[Y0:Y1, X0:X1] = frame[Y0:Y1, X0:X1] * (1 - a) + part[..., :3] * a
    if alpha is not None:
        alpha[Y0:Y1, X0:X1] = alpha[Y0:Y1, X0:X1] + a[..., 0] * (1 - alpha[Y0:Y1, X0:X1])


def compose_static(board, layers):
    """layers: list of Element fully drawn."""
    img = board.copy()
    for el in layers:
        x0, y0, x1, y1 = el.bbox
        a = el.A[..., None]
        img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - a) + el.C
    return img


def save_png(arr, path):
    Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8)).save(path)


def cmd_preview(spec, fmt, out):
    cv, frames, built, problems = prepare(spec, fmt)
    nerr = report(spec, fmt, frames, problems)
    board = cv.board()
    kd = os.path.join(out, "kadrlar")
    os.makedirs(kd, exist_ok=True)
    paths = []
    for i, (els, ul) in enumerate(built):
        img = compose_static(board, els + ([ul] if ul else []))
        p = os.path.join(kd, "sahna_%02d.png" % (i + 1))
        save_png(img, p)
        paths.append(p)
    print("Kadrlar:", kd)
    return nerr


def voice_script(spec, fmt, frames, path):
    def tc(s):
        return "%02d:%04.1f" % (int(s // 60), s % 60)
    lines = ["DOSKADA — ovoz uchun matn", "Mavzu: %s" % spec.get("topic", ""),
             "Format: %s · Davomiylik: %.1f s · Tezlik: ~2 so'z/soniya" % (fmt, sum(frames) / FPS), ""]
    t = 0.0
    for i, sc in enumerate(spec["scenes"]):
        D = frames[i] / FPS
        v = normalize_uz(sc.get("voice", ""))
        lines.append("%d-sahna  [%s – %s]  (%d so'z)" % (i + 1, tc(t), tc(t + D), voice_words(v)))
        lines.append("Doskada: %s" % plain(normalize_uz(sc["text"])))
        lines.append("Ovoz: %s" % v)
        lines.append("")
        t += D
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def write_manifest(path, built, starts, W, H):
    """Matn bloklarining ekrandagi joyi (0..1) va sahna vaqti: video ustida bosib tahrirlash uchun.
    Har (sahna, blok) uchun bitta yozuv; bbox barcha qatorlarning birlashmasi."""
    import json as _json
    boxes = {}
    for i, (els, ul) in enumerate(built):
        for el in els + ([ul] if ul else []):
            src = getattr(el, "src", None)
            if not src:
                continue
            blk = src["block"] if str(src["block"]) == "title" else int(src["block"])
            key = (int(src["scene"]), blk)
            x0, y0, x1, y1 = el.bbox
            if key in boxes:
                a = boxes[key]
                boxes[key] = [min(a[0], x0), min(a[1], y0), max(a[2], x1), max(a[3], y1)]
            else:
                boxes[key] = [x0, y0, x1, y1]
    # Ixcham format: [sahna, blok (raqam yoki "title"), t0, t1, x0, y0, x1, y1] — x/y 0..1 nisbatda
    items = []
    for (si, blk), (x0, y0, x1, y1) in sorted(boxes.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        items.append([si, blk, round(float(starts[si]) / FPS, 2), round(float(starts[si + 1]) / FPS, 2),
                      round(x0 / W, 4), round(y0 / H, 4), round(x1 / W, 4), round(y1 / H, 4)])
    with open(path, "w", encoding="utf-8") as fh:
        _json.dump({"v": 1, "items": items}, fh, ensure_ascii=False, separators=(",", ":"))


def cmd_render(spec, fmt, out, sfx=True, name=None, sfx_volume=0.10):
    cv, frames, built, problems = prepare(spec, fmt)
    nerr = report(spec, fmt, frames, problems)
    if nerr:
        print("Xatolar bor — avval tuzating (check buyrug'i).")
        return nerr
    os.makedirs(out, exist_ok=True)
    kd = os.path.join(out, "kadrlar")
    os.makedirs(kd, exist_ok=True)
    W, H, S = cv.W, cv.H, cv.S
    board0 = cv.board()
    board = board0.copy()
    chalk, chalk_tip = chalk_sprite(S)
    rag = rag_sprite(S, cv.rng)
    rh, rw = rag.shape[:2]

    # global vaqt jadvali
    timeline = []
    starts = np.concatenate([[0], np.cumsum(frames)])
    for i, (els, ul) in enumerate(built):
        T0 = starts[i] / FPS
        if i > 0:
            timeline.append({"kind": "erase", "t0": T0, "t1": T0 + ERASE_T, "passes": 3})
        for el in els + ([ul] if ul else []):
            timeline.append({"kind": el.kind if el.kind != "label" else "label", "t0": T0 + el.t0, "t1": T0 + el.t1,
                             "chars": len(getattr(el, "text", "")) or 6})
    base = os.path.splitext(os.path.basename(name or "doskada"))[0]
    write_manifest(os.path.join(out, base + "_manifest.json"), built, starts, W, H)
    mp4 = os.path.join(out, base + ".mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H),
           "-r", str(FPS), "-i", "-"]
    wav = os.path.join(out, ".sfx.wav")
    if sfx:
        audio = build_audio(timeline, int(starts[-1]), 7, sfx_volume=sfx_volume)
        write_wav(wav, audio)
        cmd += ["-i", wav, "-c:a", "aac", "-b:a", "160k", "-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    doneC = np.zeros((H, W, 3), np.float32)
    doneA = np.zeros((H, W), np.float32)
    content_box = None
    last_bytes = None

    movers = []  # ochilib bo'lgan harakatli rasmlar: (element, boshlangan global kadr)
    frame_no = 0

    def add_done(el):
        nonlocal content_box
        x0, y0, x1, y1 = el.bbox
        if getattr(el, "motion", False):
            # doneA/doneC ga qo'shilmaydi: har kadrda alohida chiziladi
            movers.append((el, frame_no))
            cb = content_box
            content_box = el.bbox if cb is None else (min(cb[0], x0), min(cb[1], y0), max(cb[2], x1), max(cb[3], y1))
            return
        a = el.A
        doneC[y0:y1, x0:x1] = doneC[y0:y1, x0:x1] * (1 - a[..., None]) + el.C
        doneA[y0:y1, x0:x1] = doneA[y0:y1, x0:x1] + a * (1 - doneA[y0:y1, x0:x1])
        cb = content_box
        content_box = el.bbox if cb is None else (min(cb[0], x0), min(cb[1], y0), max(cb[2], x1), max(cb[3], y1))

    for si, (els, ul) in enumerate(built):
        seq = els + ([ul] if ul else [])
        nF = frames[si]
        # latta yo'li
        E = None
        path = None
        if si > 0 and content_box is not None:
            E = np.zeros((H, W), np.float32)
            bx0, by0, bx1, by1 = content_box
            step_y = rh * 0.62
            rows = max(1, int(math.ceil((by1 - by0) / step_y)))
            pts = []
            for r in range(rows + 1):
                yc = by0 + r * step_y + rh * 0.2
                xs = (bx0 - rw * 0.2, bx1 + rw * 0.2 - rw)
                if r % 2:
                    xs = xs[::-1]
                pts += [(xs[0], yc - rh / 2), (xs[1], yc - rh / 2)]
            path = resample(pts, 6 * S)
            stamp = rag[..., 3] * (0.75 + 0.25 * np.asarray(
                Image.fromarray((cv.rng.random((rh, rw)) * 255).astype(np.uint8)).resize((rw, rh)), np.float32) / 255)
            erased_upto = 0
            erase_frames = int(ERASE_T * FPS)
        if E is not None and movers:
            # o'chirishdan oldin harakatli rasmlar oxirgi ko'ringan holatida qotadi, latta ularni ham o'chiradi
            for el, born in movers:
                draw_moving(doneC, el, (frame_no - 1 - born) / FPS, alpha=doneA)
        movers.clear()
        done_set = set()
        for fi in range(nF):
            t = fi / FPS
            frame = None
            changed = False
            # --- o'chirish bosqichi
            if E is not None and fi <= erase_frames:
                p = min(1.0, fi / max(erase_frames - 1, 1))
                upto = int(p * (len(path) - 1))
                for k in range(erased_upto, upto + 1):
                    x, y = path[k]
                    xi, yi = int(x), int(y)
                    xa, ya, xb, yb = max(0, xi), max(0, yi), min(W, xi + rw), min(H, yi + rh)
                    if xa < xb and ya < yb:
                        E[ya:yb, xa:xb] = np.maximum(E[ya:yb, xa:xb], stamp[ya - yi:yb - yi, xa - xi:xb - xi])
                erased_upto = upto
                fct = 1 - 0.96 * E
                frame = board * (1 - (doneA * fct)[..., None]) + doneC * fct[..., None]
                if fi < erase_frames:
                    x, y = path[min(upto, len(path) - 1)]
                    blit(frame, rag, x, y)
                changed = True
                if fi == erase_frames:
                    # qoldiq bo'r changi
                    small = (W // 4, H // 4)
                    rA = np.asarray(Image.fromarray((doneA * 255).astype(np.uint8)).resize(small).filter(ImageFilter.GaussianBlur(4)).resize((W, H), Image.BICUBIC), np.float32) / 255
                    board = board * (1 - 0.05 * rA[..., None]) + 0.05 * rA[..., None] * 0.85
                    Es = np.asarray(Image.fromarray((E * 255).astype(np.uint8)).resize(small).resize((W, H), Image.BICUBIC), np.float32) / 255
                    board = np.clip(board + (0.012 * Es * cv.grain)[..., None], 0, 1)
                    doneC[:] = 0
                    doneA[:] = 0
                    content_box = None
                    E = None
                    frame = None
            if frame is None:
                active = None
                for k, el in enumerate(seq):
                    if k in done_set:
                        continue
                    if t >= el.t1:
                        add_done(el)
                        done_set.add(k)
                        changed = True
                    elif t >= el.t0:
                        active = el
                        changed = True
                        break
                if changed or movers or last_bytes is None:
                    frame = board * (1 - doneA[..., None]) + doneC
                    for el, born in movers:
                        draw_moving(frame, el, (frame_no - born) / FPS)
                    if active is not None:
                        p = (t - active.t0) / max(active.t1 - active.t0, 1e-6)
                        x0, y0, x1, y1 = active.bbox
                        a = active.visible(p)
                        v = np.where(active.A > 1e-4, a / np.maximum(active.A, 1e-4), 0)[..., None]
                        frame[y0:y1, x0:x1] = frame[y0:y1, x0:x1] * (1 - a[..., None]) + active.C * v
                        tx, ty = active.tip_fn(min(p, 1.0))
                        blit(frame, chalk, tx - chalk_tip[0], ty - chalk_tip[1])
            if frame is not None:
                last_bytes = (np.clip(frame, 0, 1) * 255).astype(np.uint8).tobytes()
            proc.stdin.write(last_bytes)
            frame_no += 1
            if fi == nF - 1:
                img = np.frombuffer(last_bytes, np.uint8).reshape(H, W, 3)
                Image.fromarray(img).save(os.path.join(kd, "sahna_%02d.png" % (si + 1)))
        # sahna oxirida qolganlarini qo'shamiz
        for k, el in enumerate(seq):
            if k not in done_set:
                add_done(el)
    proc.stdin.close()
    proc.wait()
    if os.path.exists(wav):
        os.remove(wav)
    voice_script(spec, fmt, frames, os.path.join(out, base + "_ovoz_matni.txt"))
    print("Tayyor:", mp4)
    return proc.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "preview", "render"])
    ap.add_argument("scenes")
    ap.add_argument("--out", default="doskada_out")
    ap.add_argument("--name", default=None, help="MP4 fayl nomi (kengaytmasiz)")
    ap.add_argument("--no-sfx", action="store_true")
    ap.add_argument("--sfx-volume", type=float, default=0.10, help="bo'r va doska tovushi balandligi (0.0..1.0, standart 0.10 = 10%%)")
    ap.add_argument("--font", default=None, help="boshqa qo'lyozma shrift (TTF/OTF) — matn va yozuvlar uchun")
    a = ap.parse_args()
    if a.font:
        global FONT_BOLD, FONT_REG
        FONT_BOLD = FONT_REG = os.path.abspath(a.font)
    spec, fmt = load_spec(a.scenes)
    if a.cmd == "check":
        cv, frames, built, problems = prepare(spec, fmt)
        sys.exit(1 if report(spec, fmt, frames, problems) else 0)
    if a.cmd == "preview":
        sys.exit(1 if cmd_preview(spec, fmt, a.out) else 0)
    sys.exit(cmd_render(spec, fmt, a.out, sfx=not a.no_sfx, name=a.name, sfx_volume=a.sfx_volume))


if __name__ == "__main__":
    main()
