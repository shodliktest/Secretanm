#!/usr/bin/env python3
"""Sahna rejasi (JSON) va audioni Remotion loyihasiga tayyorlaydi.

Natija:
  props/lesson.json   — Remotion Studio'dagi "Default Props" (matn, rang, vaqt, audio tezligi/ovozi/siljishi)
  public/<nom>.<ext>  — audio fayl (Remotion staticFile orqali o'qiydi)

Keyin: npm run studio  (tahrir, jonli ko'rish)  yoki  --render OUT.mp4 bilan to'g'ridan-to'g'ri render.

Misol:
  python export_lesson.py --plan ../sahna_reja.json --audio dars.wav --topic "Used to" --speed 1.1 --volume 1.2
  python export_lesson.py --plan ../sahna_reja.json --audio dars.wav --render out/lesson.mp4
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COLOR_NAMES = {"white", "yellow", "blue", "cyan", "green", "red"}


def audio_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return round(float(out.stdout.strip()), 2)


def load_scenes(plan_path: Path) -> list:
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    raw = data.get("scenes", []) if isinstance(data, dict) else data
    scenes = []
    for sc in raw:
        blocks = []
        for b in sc.get("blocks", []):
            text = str(b.get("text", "")).strip()
            if not text:
                continue
            color = str(b.get("color", "white")).lower()
            blocks.append({"text": text, "color": color if color in COLOR_NAMES else "white"})
        title = str(sc.get("title", "")).strip()
        if not title and not blocks:
            continue
        scenes.append({
            "start": round(float(sc["start"]), 2),
            "end": round(float(sc["end"]), 2),
            "title": title,
            "blocks": blocks,
        })
    scenes.sort(key=lambda s: s["start"])
    return scenes


def main() -> int:
    ap = argparse.ArgumentParser(description="Sahna JSON + audio -> Remotion props")
    ap.add_argument("--plan", required=True, help="Sahna rejasi JSON (scenes ro'yxati yoki {scenes: [...]})")
    ap.add_argument("--audio", required=True, help="Diktor audio fayli (wav/mp3/m4a)")
    ap.add_argument("--topic", default="", help="Mavzu nomi (ixtiyoriy)")
    ap.add_argument("--speed", type=float, default=1.0, help="Audio tezligi (1 = asl, 1.1 = 10%% tezroq)")
    ap.add_argument("--volume", type=float, default=1.0, help="Audio ovozi (1 = asl)")
    ap.add_argument("--offset", type=float, default=0.0, help="Audio boshlanish siljishi (s)")
    ap.add_argument("--bg", default="#0f1f1a", help="Fon rangi")
    ap.add_argument("--accent", default="#ffd54a", help="Sarlavha rangi")
    ap.add_argument("--render", default="", help="Berilsa, shu fayl nomiga render qiladi (mp4)")
    ap.add_argument("--browser", default="", help="Chrome/Chromium yo'li (ixtiyoriy)")
    args = ap.parse_args()

    plan_path = Path(args.plan).resolve()
    audio_path = Path(args.audio).resolve()
    if not plan_path.exists() or not audio_path.exists():
        print("XATO: --plan yoki --audio fayli topilmadi", file=sys.stderr)
        return 1

    scenes = load_scenes(plan_path)
    if not scenes:
        print("XATO: sahna topilmadi", file=sys.stderr)
        return 1

    audio_name = f"lesson_audio{audio_path.suffix.lower()}"
    public_dir = HERE / "public"
    public_dir.mkdir(exist_ok=True)
    for old in public_dir.glob("lesson_audio.*"):
        old.unlink()
    shutil.copyfile(audio_path, public_dir / audio_name)

    dur = audio_duration(audio_path)
    speed = max(0.25, min(3.0, args.speed))
    played = dur / speed + max(0.0, args.offset)
    total = max(played, max(s["end"] for s in scenes)) + 0.5

    props = {
        "topic": args.topic or plan_path.stem,
        "backgroundColor": args.bg,
        "accentColor": args.accent,
        "durationSec": round(total, 2),
        "audio": {
            "file": audio_name,
            "volume": round(max(0.0, min(3.0, args.volume)), 2),
            "playbackRate": round(speed, 3),
            "offsetSec": round(max(0.0, args.offset), 2),
        },
        "scenes": scenes,
    }
    props_path = HERE / "props" / "lesson.json"
    props_path.parent.mkdir(exist_ok=True)
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Props yozildi: {props_path} ({len(scenes)} sahna, {props['durationSec']} s)")

    if args.render:
        cmd = ["npx", "remotion", "render", "LessonVideo", args.render, "--props", str(props_path)]
        if args.browser:
            cmd += ["--browser-executable", args.browser]
        print("Render: " + " ".join(cmd))
        return subprocess.run(cmd, cwd=HERE).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
