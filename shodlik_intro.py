#!/usr/bin/env python3
"""
Doskada loyihasi uchun: @SHodlik_SHorts intro (aylanuvchi logo) va burchak belgisi.
Standalone @SHodlik_SHorts Intro Spin + Sunlight Gleam + Corner Watermark Overlay.
Works locally on Windows, macOS, and Linux with Python 3.8+, Pillow, NumPy, and FFmpeg.

Usage:
  python3 apply_shodlik_intro.py input.mp4 output.mp4
  python3 apply_shodlik_intro.py input.mp4 output.mp4 --corner top-right --handle "@SHodlik_SHorts"
"""

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LOGO = os.path.join(SCRIPT_DIR, "branding", "shodlik_shorts_logo.jpg")
# Intro va logo o'lchami: 10% kattaroq
BADGE_SCALE = 1.10

# Vaqtlar (soniya)
HOLD_END = 2.1       # markazda turish tugaydi (avval 1.1 edi)
SPIN_END = 3.1       # 360 daraja aylanish tugaydi
DOCK_END = 3.6       # burchakka tushish tugaydi
GLEAM_PERIOD = 5.0   # burchakdagi yorug' chiziq har 5 soniyada o'tadi
GLEAM_DUR = 0.6      # bitta yorug' chiziq o'tishi davomiyligi
BORDER_CYCLE = 4.0   # chegara ranglari bir marta to'liq aylanadigan davr
BORDER_SPIN = 2.0    # chegarada yorug' nuqta halqa bo'ylab bir marta aylanadigan davr



def ease_in_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 4.0 * x * x * x if x < 0.5 else 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0


def lerp(a: float, b: float, u: float) -> float:
    return a + (b - a) * u


def find_bold_font(explicit_path: str | None) -> str | None:
    if explicit_path and os.path.isfile(explicit_path):
        return explicit_path
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "C:\\Windows\\Fonts\\arialbd.ttf",
        "C:\\Windows\\Fonts\\segoeuib.ttf",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def load_font(font_path: str | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def probe_video(input_path: str) -> tuple[int, int, float, int]:
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_ratio,avg_frame_rate,nb_frames:format=duration",
        "-of", "json", input_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(res.stdout)
    st = info["streams"][0]
    w, h = int(st["width"]), int(st["height"])
    rate_str = st.get("avg_frame_rate") or st.get("r_frame_ratio") or "30/1"
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        fps = float(num) / max(1.0, float(den))
    else:
        fps = float(rate_str)
    dur = float(info.get("format", {}).get("duration") or 0.0)
    nb_frames = int(st["nb_frames"]) if st.get("nb_frames") and st["nb_frames"].isdigit() else int(round(dur * fps))
    return w, h, fps, nb_frames


def prepare_circular_logo(logo_path: str, size: int = 128) -> Image.Image:
    im = Image.open(logo_path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def _hsv_np(h, s_, v):
    """HSV -> RGB (0..1), massiv uchun."""
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p = v * (1 - s_)
    q = v * (1 - s_ * f)
    t_ = v * (1 - s_ * (1 - f))
    r = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5], [v, q, p, p, t_, v])
    g = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5], [t_, v, v, q, p, p])
    b = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5], [p, p, t_, v, v, q])
    return r, g, b


def ring_layer(t: float, bw: int, bh: int, width: int, alpha: int) -> Image.Image:
    """Chegara halqasi: yorug' nuqta halqa bo'ylab doimiy aylanadi, ranglar ham aylanadi.
    Halqaning qolgan qismi xira turadi, shuning uchun u bir xilda yonmaydi."""
    mask_im = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask_im).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=bh // 2, outline=255, width=width)
    mask = np.asarray(mask_im, dtype=np.float32) / 255.0
    ys, xs = np.mgrid[0:bh, 0:bw].astype(np.float32)
    ang = np.arctan2((ys - (bh - 1) / 2.0) / (bh / 2.0), (xs - (bw - 1) / 2.0) / (bw / 2.0))
    hue = ((t / BORDER_CYCLE) + ang / (2.0 * np.pi)) % 1.0
    spot = 2.0 * np.pi * (t / BORDER_SPIN)
    d = np.angle(np.exp(1j * (ang - spot)))  # [-pi, pi] ga o'raydi
    val = 0.3 + 0.7 * np.exp(-((d / 0.6) ** 2))
    r, g, b = _hsv_np(hue, 0.85, val)
    out = np.zeros((bh, bw, 4), dtype=np.uint8)
    out[..., 0] = np.clip(r * 255, 0, 255).astype(np.uint8)
    out[..., 1] = np.clip(g * 255, 0, 255).astype(np.uint8)
    out[..., 2] = np.clip(b * 255, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(mask * alpha, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def render_badge_rgba(
    t: float,
    w: int,
    h: int,
    logo_circ: Image.Image,
    handle: str,
    corner: str,
    font_path: str | None,
) -> tuple[Image.Image, int, int]:
    base_unit = min(w, h) / 1080.0
    dock_x = (210.0 if corner == "top-left" else w - 210.0) * (1.0 if corner == "top-left" else 1.0)
    if corner == "top-left":
        dock_x = 210.0 * base_unit
    else:
        dock_x = w - 210.0 * base_unit
    dock_y = 90.0 * base_unit

    start_x = w / 2.0
    start_y = h * 0.583

    if t < HOLD_END:
        bx, by, sc, ang, op, gleam_u = start_x, start_y, 1.0, 0.0, 245, -1.0
    elif t < SPIN_END:
        u = (t - HOLD_END) / (SPIN_END - HOLD_END)
        bx, by, sc, ang, op, gleam_u = start_x, start_y, 1.0, 360.0 * ease_in_out(u), 245, u
    elif t < DOCK_END:
        u = ease_in_out((t - SPIN_END) / (DOCK_END - SPIN_END))
        bx = lerp(start_x, dock_x, u)
        by = lerp(start_y, dock_y, u)
        sc = lerp(1.0, 0.72, u)
        ang = 0.0
        op = int(lerp(245, 224, u))
        gleam_u = -1.0
    else:
        bx, by, sc, ang, op = dock_x, dock_y, 0.72, 0.0, 224
        # Burchakda: har GLEAM_PERIOD sekundda yorug' chiziq o'tadi (logo ustidan ham)
        phase = (t - DOCK_END) % GLEAM_PERIOD
        gleam_u = phase / GLEAM_DUR if phase < GLEAM_DUR else -1.0

    sc_u = sc * base_unit * BADGE_SCALE
    f_sz = max(12, int(round(28 * sc_u)))
    f_b = load_font(font_path, f_sz)

    tmp_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    tw = tmp_draw.textbbox((0, 0), handle, font=f_b)[2]
    l_sz = max(16, int(round(68 * sc_u)))
    pad_l = int(round(9 * sc_u))
    gap = int(round(12 * sc_u))
    pad_r = int(round(26 * sc_u))
    bw = max(l_sz + 40, pad_l + l_sz + gap + tw + pad_r)
    bh = max(24, int(round(86 * sc_u)))

    badge = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    bd = ImageDraw.Draw(badge)
    bd.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=bh // 2, fill=(18, 22, 32, op))
    border_w = max(2, int(round(4 * sc_u)))
    badge.alpha_composite(ring_layer(t, bw, bh, border_w, 255), (0, 0))

    l_rot = logo_circ.resize((l_sz, l_sz), Image.Resampling.LANCZOS).rotate(-ang, resample=Image.Resampling.BILINEAR)
    badge.alpha_composite(l_rot, (pad_l, (bh - l_sz) // 2))

    tx = pad_l + l_sz + gap
    ty = int(round(27 * sc_u))
    bd.text((tx, ty), handle, font=f_b, fill=(255, 255, 255, op))

    if 0.0 <= gleam_u <= 1.0:
        gx = int(lerp(-40 * base_unit, bw + 40 * base_unit, gleam_u))
        gl = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        gw = max(8, int(round(18 * base_unit)))
        skew = max(10, int(round(40 * base_unit)))
        ImageDraw.Draw(gl).polygon(
            [(gx - gw, 0), (gx + gw, 0), (gx + gw - skew, bh), (gx - gw - skew, bh)],
            fill=(255, 255, 255, 115),
        )
        # Mask gleam to pill shape
        pill_mask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(pill_mask).rounded_rectangle([0, 0, bw - 1, bh - 1], radius=bh // 2, fill=255)
        gl.putalpha(Image.composite(gl.split()[3], Image.new("L", (bw, bh), 0), pill_mask))
        badge = Image.alpha_composite(badge, gl)

    return badge, int(round(bx - bw / 2.0)), int(round(by - bh / 2.0))


def apply_intro_to_video(
    input_path: str,
    output_path: str,
    logo_path: str = DEFAULT_LOGO,
    handle: str = "@SHodlik_SHorts",
    corner: str = "top-left",
    font_path: str | None = None,
) -> None:
    if not os.path.isfile(input_path):
        raise FileNotFoundError(f"Input video not found: {input_path}")
    if not os.path.isfile(logo_path):
        raise FileNotFoundError(f"Logo image not found: {logo_path}")

    w, h, fps, _ = probe_video(input_path)
    font_resolved = find_bold_font(font_path)
    logo_circ = prepare_circular_logo(logo_path, size=128)

    dec = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", input_path, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    enc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", f"{fps:.6f}", "-i", "pipe:0",
            "-i", input_path,
            "-map", "0:v:0", "-map", "1:a?",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19", "-preset", "fast",
            "-c:a", "copy", "-shortest", output_path,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    frame_bytes = w * h * 3
    f_idx = 0

    try:
        while True:
            raw = dec.stdout.read(frame_bytes)
            if not raw or len(raw) < frame_bytes:
                break
            t = f_idx / fps
            frame = Image.frombytes("RGB", (w, h), raw).convert("RGBA")
            badge, px, py = render_badge_rgba(t, w, h, logo_circ, handle, corner, font_resolved)
            frame.alpha_composite(badge, (px, py))
            enc.stdin.write(frame.convert("RGB").tobytes())
            f_idx += 1
    finally:
        dec.stdout.close()
        enc.stdin.close()
        dec_ret = dec.wait()
        enc_ret = enc.wait()
        if dec_ret != 0:
            raise RuntimeError(f"FFmpeg decode error: {dec.stderr.read().decode('utf-8', errors='ignore')}")
        if enc_ret != 0:
            raise RuntimeError(f"FFmpeg encode error: {enc.stderr.read().decode('utf-8', errors='ignore')}")

    print(f"Done! Branded {f_idx} frames ({w}x{h} @ {fps:.2f}fps) -> {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply @SHodlik_SHorts animated intro & corner watermark to any video.")
    parser.add_argument("input", help="Path to input video (MP4, MOV, etc.)")
    parser.add_argument("output", help="Path to output branded video (MP4)")
    parser.add_argument("--logo", default=DEFAULT_LOGO, help="Path to logo image")
    parser.add_argument("--handle", default="@SHodlik_SHorts", help="Channel handle text")
    parser.add_argument("--corner", choices=["top-left", "top-right"], default="top-left", help="Docked corner after 2.1s")
    parser.add_argument("--font", default=None, help="Optional path to bold TTF font")
    args = parser.parse_args()
    apply_intro_to_video(args.input, args.output, args.logo, args.handle, args.corner, args.font)


if __name__ == "__main__":
    main()
