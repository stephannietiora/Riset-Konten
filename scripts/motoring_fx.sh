#!/usr/bin/env bash
# Preset edit "motoring cepat" — lihat templates/motoring-omo-x.md
# Pakai: scripts/motoring_fx.sh INPUT OUTPUT [SPEED=1.8] [LOOK=day|night] [SHAKE=1|0]
set -euo pipefail
IN="$1"; OUT="$2"; SPEED="${3:-1.8}"; LOOK="${4:-day}"; SHAKE="${5:-1}"
# Opsional: SS=detik_mulai T=durasi_sumber (env var) untuk ambil potongan saja
TRIM=()
[ -n "${SS:-}" ] && TRIM+=(-ss "$SS")
[ -n "${T:-}" ] && TRIM+=(-t "$T")

# 1. Speed-up + motion blur alami (gabung frame) → kesan ngebut
SPD="setpts=PTS/${SPEED},fps=60,tmix=frames=3:weights='1 2 1'"

# 2. Crop/scale ke 9:16 1080x1920
FRAME="scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"

# 3. Getaran halus (simulasi getaran jalan / angin)
if [ "$SHAKE" = "1" ]; then
  SHK="scale=1160:2062,crop=1080:1920:(iw-ow)/2+sin(t*23)*5+sin(t*41)*3:(ih-oh)/2+cos(t*29)*5+cos(t*47)*3"
else
  SHK="null"
fi

# 4. Grading
if [ "$LOOK" = "night" ]; then
  # Malam: hitam pekat, highlight lampu hangat, hijau aurora tetap nyala
  GRADE="eq=contrast=1.15:brightness=-0.03:saturation=1.15:gamma=0.92,colorbalance=rs=-0.04:bs=0.06:rh=0.06:bh=-0.03,selectivecolor=greens=0 0 0 -0.1:cyans=-0.1 0 0 0,vignette=PI/4.5"
else
  # Siang: cinematic teal-orange lembut, kontras naik, hijau body motor dipertegas
  GRADE="eq=contrast=1.1:brightness=0.02:saturation=1.1:gamma=1.03,colorbalance=rs=-0.03:bs=0.04:rh=0.04:bh=-0.02,selectivecolor=greens=-0.05 0 0.05 -0.08:yellows=0 0 -0.05 0,unsharp=5:5:0.6,vignette=PI/5"
fi

ffmpeg -hide_banner -loglevel error -y "${TRIM[@]}" -i "$IN" -an \
  -vf "${SPD},${FRAME},${SHK},${GRADE},format=yuv420p" \
  -c:v libx264 -preset medium -crf 18 -r 30 "$OUT"
