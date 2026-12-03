#!/usr/bin/env python3
"""compose_qahramon.py — doskada.py videosini 3D bola o'qituvchi rasmlari bilan birlashtiradi."""
import argparse
import os
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
POSES_DIR = os.path.normpath(os.path.join(HERE, "..", "assets", "poses"))


def get_duration(mp4_path: str) -> float:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", mp4_path,
        ],
        capture_output=True, text=True, check=True,
    )
    return float(res.stdout.strip())


def main():
    parser = argparse.ArgumentParser(description="Doska animatsiyasini qahramon holatlari bilan birlashtirish")
    parser.add_argument("--chalk-mp4", required=True, help="doskada.py render qilgan 9:16 MP4 fayl")
    parser.add_argument("--out", required=True, help="Yakuniy MP4 chiqish yo'li")
    args = parser.parse_args()

    p_think = os.path.join(POSES_DIR, "pose_think.jpg")
    p_point = os.path.join(POSES_DIR, "pose_point.jpg")
    p_teach = os.path.join(POSES_DIR, "pose_teach.jpg")

    dur = get_duration(args.chalk_mp4)
    # 4 teng/tabiiy segmentga bo'lamiz: think -> point -> teach -> think
    t1 = round(dur * 0.18, 2)
    t2 = round(dur * 0.53, 2)
    t3 = round(dur * 0.82, 2)
    fade = 0.35

    with tempfile.TemporaryDirectory() as tmp:
        bg_mp4 = os.path.join(tmp, "bg_poses.mp4")
        cmd_bg = [
            "ffmpeg", "-y",
            "-loop", "1", "-t", str(t1 + fade), "-i", p_think,
            "-loop", "1", "-t", str((t2 - t1) + fade), "-i", p_point,
            "-loop", "1", "-t", str((t3 - t2) + fade), "-i", p_teach,
            "-loop", "1", "-t", str(max(1.0, dur - t3)), "-i", p_think,
            "-filter_complex",
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[v0];"
            "[1:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[v1];"
            "[2:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[v2];"
            "[3:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[v3];"
            f"[v0][v1]xfade=transition=fade:duration={fade}:offset={t1}[x1];"
            f"[x1][v2]xfade=transition=fade:duration={fade}:offset={t2}[x2];"
            f"[x2][v3]xfade=transition=fade:duration={fade}:offset={t3}[bg]",
            "-map", "[bg]", "-t", str(dur),
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            bg_mp4,
        ]
        subprocess.run(cmd_bg, check=True)

        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        cmd_comp = [
            "ffmpeg", "-y",
            "-i", bg_mp4,
            "-i", args.chalk_mp4,
            "-filter_complex",
            "[1:v]crop=1080:1320:0:320,scale=920:940,eq=brightness=-0.06:contrast=1.25,"
            "pad=1080:1920:80:75:black,format=gbrp[chalk];"
            "[0:v]format=gbrp[bg];"
            "[bg][chalk]blend=all_mode=lighten,format=yuv420p[out]",
            "-map", "[out]", "-map", "1:a?",
            "-t", str(dur),
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-c:a", "aac", "-b:a", "128k",
            args.out,
        ]
        subprocess.run(cmd_comp, check=True)

    print("Tayyor:", args.out)


if __name__ == "__main__":
    main()
