#!/usr/bin/env python3
"""add_outro_and_avatar.py — doska videosining burchagiga @SHodlikai avatarini qo'yadi va oxiriga bo'r animatsiyali markaziy obuna outrosi qo'shadi."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "assets"))
DOSKADA_PY = os.path.join(HERE, "doskada.py")


def build_center_avatar(out_png: str, size: int = 320):
    src = Image.open(os.path.join(ASSETS, "poses", "pose_point.jpg")).convert("RGBA")
    sw, sh = src.size
    side = int(sw * 0.56)
    left = (sw - side) // 2
    top = int(sh * 0.48)
    crop = src.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((6, 6, size - 6, size - 6), fill=255)

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(crop, (0, 0), mask)
    ImageDraw.Draw(out).ellipse((3, 3, size - 3, size - 3), outline=(250, 220, 92, 240), width=7)
    out.save(out_png)


def main():
    parser = argparse.ArgumentParser(description="Doska videosiga @SHodlikai avatari va bo'r animatsiyali outro qo'shish")
    parser.add_argument("--input", required=True, help="doskada.py chiqargan 9:16 MP4")
    parser.add_argument("--out", required=True, help="Yakuniy MP4 yo'li")
    parser.add_argument("--crf", type=int, default=24, help="Siqish darajasi (24-27)")
    args = parser.parse_args()

    badge_png = os.path.join(ASSETS, "avatar_badge.png")
    with tempfile.TemporaryDirectory() as tmp:
        main_av = os.path.join(tmp, "main_av.mp4")
        center_av_png = os.path.join(tmp, "center_av.png")
        outro_json = os.path.join(tmp, "outro.json")
        outro_dir = os.path.join(tmp, "outro_render")
        outro_raw = os.path.join(outro_dir, "outro_chalk.mp4")
        outro_final = os.path.join(tmp, "outro_final.mp4")

        # 1. Overlay @SHodlikai corner badge on main chalkboard video
        subprocess.run([
            "ffmpeg", "-y", "-i", args.input, "-i", badge_png,
            "-filter_complex", "[0:v][1:v]overlay=50:1500[vout]",
            "-map", "[vout]", "-map", "0:a",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(args.crf),
            "-c:a", "aac", "-b:a", "128k", main_av,
        ], check=True)

        # 2. Render chalk-animated Outro using doskada.py
        outro_data = {
            "topic": "SHodlikai Outro",
            "format": "9:16",
            "duration": 5.0,
            "scenes": [
                {
                    "text": "^@SHodlikai^",
                    "highlight": "@SHodlikai",
                    "drawing": [
                        {"type": "label", "text": "Dars yoqqan bo'lsa,", "at": [0.50, 0.54], "size": 0.12, "color": "white"},
                        {"type": "label", "text": "LIKE va OBUNA bo'ling!", "at": [0.50, 0.69], "size": 0.12, "bold": True, "color": "blue"},
                        {"type": "icon", "name": "smile", "at": [0.50, 0.87], "size": 0.14, "color": "yellow"}
                    ],
                    "voice": "Dars yoqqan bo'lsa, layk bosing va obuna bo'ling!"
                }
            ]
        }
        with open(outro_json, "w", encoding="utf-8") as f:
            json.dump(outro_data, f, ensure_ascii=False, indent=2)

        subprocess.run([
            sys.executable, DOSKADA_PY, "render", outro_json, "--out", outro_dir, "--name", "outro_chalk"
        ], check=True)

        # 3. Overlay centered circular boy avatar onto the chalk-animated outro
        build_center_avatar(center_av_png, size=320)
        subprocess.run([
            "ffmpeg", "-y", "-i", outro_raw, "-loop", "1", "-t", "5.0", "-i", center_av_png,
            "-filter_complex",
            "[1:v]format=rgba,fade=t=in:st=0.2:d=0.5:alpha=1[av];"
            "[0:v][av]overlay=380:520:shortest=1[vout]",
            "-map", "[vout]", "-map", "0:a",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(args.crf),
            "-c:a", "aac", "-b:a", "128k", outro_final,
        ], check=True)

        # 4. Concat main + chalk-animated outro
        concat_txt = os.path.join(tmp, "concat.txt")
        with open(concat_txt, "w") as f:
            f.write(f"file '{main_av}'\n")
            f.write(f"file '{outro_final}'\n")

        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        subprocess.run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt,
            "-c", "copy", args.out,
        ], check=True)

    print("Tayyor:", args.out)


if __name__ == "__main__":
    main()
