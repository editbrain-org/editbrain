#!/usr/bin/env bash
# Automatic masking's test clip (docs/compositing-audio-spec.md, step 6, and keying's,
# step 7): scripts/greenscreen_media.sh <folder>
#
# <folder>/key.mov (keying's): 96 frames at 24 fps, 1920 by 1080, DNxHR 444 as 10-bit RGB
# (no chroma halved, no matrix: the edge's colors as made): a flat skin-colored ellipse
# (217, 115, 77 of 255) moving over a flat #00B140 field, its edge 2 pixels soft. At file
# frame N, pixel (X, Y), its alpha is (python/key_check.py works it out the same way):
#     cx = 500 + 8 N, cy = 540 + 100 sin(N / 15)
#     d = (sqrt(((X + 0.5 - cx) / 300)^2 + ((Y + 0.5 - cy) / 220)^2) - 1) * 220
#     alpha = clip(0.5 - d / 2, 0, 1)
#
# <folder>/disc.mov: 240 frames at 24 fps, 640 by 360, DNxHR HQ: a red disc, striped,
# moving over a noisy green field, its edge a pixel soft. Its alpha at file frame N, pixel
# (X, Y), is known exactly (python/automask_check.py works it out the same way):
#     d = sqrt(((X + 0.5 - (120 + 1.6 N)) / 70)^2 + ((Y + 0.5 - (180 + 60 sin(N / 30))) / 50)^2)
#     alpha = clip((1 - d) * 50 + 0.5, 0, 1)
set -euo pipefail
D=${1:?usage: greenscreen_media.sh <folder>}
mkdir -p "$D"
key="$D/key.mov"
if [ -f "$key" ]; then
  echo "$key is there"
else
  K='clip(0.5-(sqrt(pow((X+0.5-(500+8*N))/300,2)+pow((Y+0.5-(540+100*sin(N/15)))/220,2))-1)*110,0,1)'
  ffmpeg -hide_banner -loglevel error -y -f lavfi -i "color=c=black:s=1920x1080:r=24:d=4" \
    -vf "format=gbrp10le,geq=r='$K*217*1023/255':g='$K*115*1023/255+(1-$K)*177*1023/255':b='$K*77*1023/255+(1-$K)*64*1023/255'" \
    -frames:v 96 -c:v dnxhd -profile:v dnxhr_444 -pix_fmt gbrp10le "$key.part.mov"
  mv "$key.part.mov" "$key"
  echo "made $key"
fi
out="$D/disc.mov"
if [ -f "$out" ]; then echo "$out is there"; exit 0; fi
A='clip((1-sqrt(pow((X+0.5-(120+1.6*N))/70,2)+pow((Y+0.5-(180+60*sin(N/30)))/50,2)))*50+0.5,0,1)'
ffmpeg -hide_banner -loglevel error -y -f lavfi -i "color=c=black:s=640x360:r=24:d=10" \
  -vf "format=gbrp,geq=r='(1-$A)*(60+12*(random(1)-0.5))+$A*200':g='(1-$A)*(170+12*(random(2)-0.5))+$A*(80+60*sin(X/9))':b='(1-$A)*(40+12*(random(3)-0.5))+$A*90',format=yuv422p" \
  -frames:v 240 -c:v dnxhd -profile:v dnxhr_hq "$out.part.mov"
mv "$out.part.mov" "$out"
echo "made $out"
