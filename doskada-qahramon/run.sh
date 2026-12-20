#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ $# -lt 2 ]]; then
  echo "Foydalanish: ./run.sh video.mp4 subs.json [chiqish.mp4]"
  exit 1
fi

VIDEO="$1"
SUBS="$2"
OUT="${3:-${VIDEO%.*}_doskada.mp4}"

python3 "$SCRIPT_DIR/scripts/split_doskada.py" \
  --video "$VIDEO" \
  --subs "$SUBS" \
  --out "$OUT" \
  --size 720x1280 --fps 30 --video-margin 36 --intro 2.2 --outro 4.5 --font-style sans --avatar --crf 25

echo "Tayyor: $OUT"
