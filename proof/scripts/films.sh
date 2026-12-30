#!/bin/bash
# films.sh: made-up test films (a white flash and a beep in the same moment, once a second) and tones; runs in kite-tests
cd /w/dl/film; V='testsrc2=s=1280x720:r=30:d=10,drawbox=x=0:y=0:w=200:h=200:color=black:t=fill,drawbox=x=0:y=0:w=200:h=200:color=white:t=fill:enable=lt(mod(t\,1)\,0.1)'; A='aevalsrc=0.5*sin(2*PI*1000*t)*lt(mod(t\,1)\,0.1):s=48000:c=stereo:d=10'; q="nice ffmpeg -nostdin -v error -y"
$q -f lavfi -i "$V" -f lavfi -i "$A" -c:v libx264 -preset fast -bf 2 -pix_fmt yuv420p -c:a aac -b:a 128k h264.mp4
$q -i h264.mp4 -c:v libx265 -preset ultrafast -x265-params log-level=none -tag:v hvc1 -c:a libopus hevc.mkv & $q -i h264.mp4 -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -c:a libopus vp9.webm & wait
$q -i h264.mp4 -c:v libsvtav1 -preset 12 -c:a libopus av1.webm 2>&1 | grep -v Svt; $q -i h264.mp4 -c:v libvpx -deadline realtime -cpu-used 8 -c:a libvorbis vp8.webm
for a in "libmp3lame mp3" "libvorbis ogg" "flac flac" "aac m4a" "libopus opus"; do set -- $a; $q -f lavfi -i 'aevalsrc=0.3*sin(2*PI*1000*t)|0.3*sin(2*PI*500*t):s=48000:d=20' -metadata title="Tone $2" -metadata artist="KiteOS test" -c:a $1 tone.$2; done
$q -f lavfi -i "testsrc2=s=1920x1080:r=60:d=10" -f lavfi -i "$A" -c:v libx264 -preset veryfast -pix_fmt yuv420p -c:a aac h264-1080p60.mp4; ls -la
