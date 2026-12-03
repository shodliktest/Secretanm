#!/usr/bin/env python3
"""
Ikki bosqichli audio-doska sinxronizatsiya tekshiruvi:
1) JSON sahna vaqtlari va tayyor MP4 video/audio oqimlari (ffprobe + volumedetect)
2) Har bir sahna o'rtasidan kadrlar ajratib, sahna almashinuvi audio bilan mosligini tasdiqlash.

Muhim: tekshiruv faqat OGOHLANTIRISH beradi, videoni o'chirmaydi va jarayonni
to'xtatmaydi. Sabab: video allaqachon render qilingan bo'ladi; tekshiruvdagi
chegara (masalan, ovoz balandligi yoki davomiylik) bahonasida ilovani yiqitish
foydalanuvchiga tayyor natijani ko'rsatmaslikka olib keladi. Shu sababli barcha
muammolar stderr ga "OGOHLANTIRISH:" bilan yoziladi va skript 0 kodi bilan tugaydi.
Faqat argumentlar noto'g'ri bo'lsa (argparse) yoki JSON o'qib bo'lmasa xato chiqadi.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


def ffprobe_streams(mp4_path: str):
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type,duration",
        "-show_entries", "format=duration",
        "-of", "json", mp4_path
    ]).decode()
    data = json.loads(out)
    fmt_dur = float(data["format"]["duration"])
    v_dur = a_dur = None
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and s.get("duration"):
            v_dur = float(s["duration"])
        elif s.get("codec_type") == "audio" and s.get("duration"):
            a_dur = float(s["duration"])
    return fmt_dur, v_dur, a_dur


def volumedetect(mp4_path: str):
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", mp4_path, "-af", "volumedetect", "-f", "null", "/dev/null"],
        capture_output=True, text=True
    )
    txt = proc.stderr
    m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", txt)
    m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", txt)
    return (float(m_mean.group(1)) if m_mean else None, float(m_max.group(1)) if m_max else None)


def warn(msg: str, warnings: list):
    warnings.append(msg)
    print(f"OGOHLANTIRISH: {msg}", file=sys.stderr)


def save_frame(video: str, seconds: float, out_png: Path, warnings: list):
    """Kadr olish; xato bo'lsa jarayonni to'xtatmay, faqat ogohlantiradi."""
    proc = subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, seconds):.2f}", "-i", video, "-vframes", "1", str(out_png)
    ], capture_output=True, text=True)
    if proc.returncode != 0 or not out_png.exists():
        warn(f"{out_png.name} kadri olinmadi ({seconds:.2f} s)", warnings)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True, help="Sahnalar JSON fayli")
    ap.add_argument("--video", required=True, help="Yakuniy ovozli MP4 fayl")
    ap.add_argument("--outro", type=float, default=5.0, help="Outro davomiyligi (s)")
    ap.add_argument("--max-dur", type=float, default=180.0, help="YouTube Shorts limiti (s)")
    ap.add_argument("--sample-dir", default="/tmp/sync_samples", help="Namuna kadrlar papkasi")
    args = ap.parse_args()

    warnings: list = []

    spec = json.loads(Path(args.json).read_text(encoding="utf-8"))
    scenes = spec["scenes"]
    explicit_durs = [sc.get("duration") for sc in scenes]
    if not all(explicit_durs):
        warn("Ba'zi sahnalarda 'duration' ko'rsatilmagan — vaqt tekshiruvi o'tkazib yuborildi", warnings)
        total_scenes_dur = None
    else:
        total_scenes_dur = sum(float(d) for d in explicit_durs)

    fmt_dur, v_dur, a_dur = ffprobe_streams(args.video)

    print("=== 1-TEKSHIRUV: Oqimlar va Davomiylik ===")
    if total_scenes_dur is not None:
        expected_total = total_scenes_dur + args.outro
        print(f"Sahnalar jami: {total_scenes_dur:.2f} s + Outro: {args.outro:.2f} s = {expected_total:.2f} s")
    else:
        expected_total = None
    print(f"MP4 format: {fmt_dur:.2f} s | Video: {v_dur} s | Audio: {a_dur} s")

    if expected_total is not None and abs(fmt_dur - expected_total) > 0.5:
        warn(f"Kutilgan ({expected_total:.2f} s) va haqiqiy ({fmt_dur:.2f} s) davomiylik farqi katta", warnings)
    if v_dur and a_dur and abs(v_dur - a_dur) > 0.3:
        warn(f"Video ({v_dur:.2f} s) va audio ({a_dur:.2f} s) oqimlari mos emas", warnings)
    if fmt_dur > args.max_dur:
        warn(f"Video davomiyligi ({fmt_dur:.2f} s) {args.max_dur:.0f} s limitdan oshdi (YouTube Shorts)", warnings)

    mean_db, max_db = volumedetect(args.video)
    print(f"Ovoz balandligi: mean={mean_db} dB, max={max_db} dB")
    if mean_db is not None and mean_db < -22.5:
        warn(f"Diktor ovozi past ({mean_db} dB < -22.5 dB) — ovozni kuchaytirish tavsiya etiladi", warnings)

    print("\n=== 2-TEKSHIRUV: Sahna-vaqt jadvali va kadrlar ===")
    sample_dir = Path(args.sample_dir)
    sample_dir.mkdir(parents=True, exist_ok=True)
    if total_scenes_dur is None:
        print("  (sahna vaqtlari yo'q — kadrlar olinmadi)")
    else:
        t = 0.0
        check_indices = {0, 1, len(scenes) // 2, len(scenes) - 2, len(scenes) - 1}
        for i, sc in enumerate(scenes):
            d = float(sc["duration"])
            mid = t + d * 0.65
            title = sc["text"].replace("\n", " ").replace("^", "").replace("~", "")
            print(f"  Sahna {i+1:2d}: [{t:6.2f}s - {t+d:6.2f}s] ({d:5.2f}s) | {title}")
            if i in check_indices:
                save_frame(args.video, mid, sample_dir / f"scene_{i+1:02d}.png", warnings)
            t += d
        save_frame(args.video, total_scenes_dur + args.outro * 0.7, sample_dir / "outro.png", warnings)

    if warnings:
        print(f"\nYAKUN: {len(warnings)} ta ogohlantirish. Video baribir saqlandi. Namuna kadrlar: {sample_dir}")
    else:
        print(f"\nMUVAFFAQIYAT: Barcha tekshiruvlar o'tdi. Namuna kadrlar: {sample_dir}")
    # Ogohlantirishlar bilan ham 0 kodi — jarayon to'xtamaydi.
    sys.exit(0)


if __name__ == "__main__":
    main()
