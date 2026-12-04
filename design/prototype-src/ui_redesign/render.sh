#!/bin/zsh
# 用 Chrome 把 SVG 渲染成 PNG 以便目检：render.sh <svg> <out.png>
set -euo pipefail
if [[ $# -ne 2 ]]; then
  echo "用法：render.sh <svg> <out.png>" >&2
  exit 2
fi
C="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SVG_PATH="${1:A}"
OUT_PATH="${2:A}"
FILE_URL=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().as_uri())' "$SVG_PATH")
W=$(grep -o 'width="[0-9]*"' "$SVG_PATH" | head -1 | tr -dc 0-9); H=$(grep -o 'height="[0-9]*"' "$SVG_PATH" | head -1 | tr -dc 0-9)
"$C" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --window-size=$W,$H --screenshot="$OUT_PATH" "$FILE_URL" >/dev/null 2>&1
if [[ ! -s "$OUT_PATH" ]]; then
  echo "渲染失败：未生成 $OUT_PATH" >&2
  exit 1
fi
