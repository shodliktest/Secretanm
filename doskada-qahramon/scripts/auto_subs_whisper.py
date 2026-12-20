#!/usr/bin/env python3
"""
auto_subs_whisper.py — Offline automatic speech-to-text (word-level timestamps)
using faster-whisper to generate subs.json compatible with split_doskada.py.

Usage:
  pip install faster-whisper
  python3 scripts/auto_subs_whisper.py --video input.mp4 --out subs.json --model base
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description="Offline Whisper -> subs.json")
    ap.add_argument("--video", required=True, help="Kirish video yoki audio fayl")
    ap.add_argument("--out", default="subs.json", help="Chiqish JSON fayli")
    ap.add_argument("--model", default="base", help="Whisper modeli: tiny / base / small / medium")
    ap.add_argument("--lang", default="en", help="Asl audio tili (standart: en)")
    args = ap.parse_args()

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print(
            "XATO: 'faster-whisper' o'rnatilmagan.\n"
            "O'rnatish uchun:\n"
            "  pip install faster-whisper",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Model yuklanmoqda ({args.model})... Birinchi marta internetdan yuklab oladi, keyin 100% offline ishlaydi.")
    model = WhisperModel(args.model, device="auto", compute_type="int8")

    segments_gen, info = model.transcribe(
        args.video,
        language=args.lang,
        word_timestamps=True,
        vad_filter=True,
    )
    segments = []
    for seg in segments_gen:
        text = seg.text.strip()
        if not text:
            continue
        words = []
        if seg.words:
            for w in seg.words:
                wt = w.word.strip()
                if wt:
                    words.append({
                        "text": wt,
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                    })
        item = {
            "start": round(float(seg.start), 3),
            "end": round(float(seg.end), 3),
            "en": text,
            "uz": "",  # Shu yerga o'zbekcha tarjimani yozing
            "gloss": {},
        }
        if words:
            item["words"] = words
        segments.append(item)

    out_path = Path(args.out)
    out_path.write_text(
        json.dumps({"topic": Path(args.video).stem, "segments": segments}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Tayyor: {out_path} ({len(segments)} ta gap). Endi har bir 'uz' maydoniga o'zbekcha tarjimani yozib, split_doskada.py ni ishga tushiring.")


if __name__ == "__main__":
    main()
