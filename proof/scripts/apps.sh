#!/bin/bash
# apps.sh: a film in Gallery and a song in Music, without a window; what was decoded and heard
B="-v $PWD/dl/film:/data/media/0/Movies:ro"; export NOBUILD=1 NOPIPE=1
(BOX="$B" MAIN=org.fossify.gallery.activities.VideoPlayerActivity OPEN="video/mp4 file:///data/media/0/Movies/h264.mp4" python3 scripts/try.py org.fossify.gallery "2000 shot;5000 shot" > out/gg) & (BOX="$B" python3 scripts/try.py org.fossify.musicplayer "1500 tap 60,120;2500 tap 300,320;5000 shot" > out/mm) & wait
for i in gallery musicplayer; do d=out/t/org.fossify.$i; echo "== $i"; grep -hoE '(decoder c2.*(set up|closed).*|sound (1|2|closed).*|[A-Za-z.]*(Exception|Error): .{0,140})' $d/o $d/log | grep -vE 'Aconfig|Glide' | sort | uniq -c | head -9 | cut -c1-240; for r in $d/*.raw; do [ -f $r ] && python3 scripts/heard.py $r; done; done; python3 scripts/sheet.py out/sheet.png out/t/org.fossify.gallery/*.png out/t/org.fossify.musicplayer/*.png
