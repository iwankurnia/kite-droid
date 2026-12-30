#!/bin/bash
# film.sh: play the test film in VLC, then say what was seen and heard
rm -f out/sheet.png; BOX="-v $PWD/dl/film/test.avi:/data/media/0/Movies/test.avi:ro" OPEN="video/avi file:///data/media/0/Movies/test.avi" MAIN=org.videolan.vlc.gui.video.VideoPlayerActivity RATE=1 STEPS="${STEPS:-1500 shot;3000 shot;4500 shot}" LAST=3 bash scripts/go.sh org.videolan.vlc; d=out/t/org.videolan.vlc
python3 scripts/hear.py "$d/sound*.raw"; grep -A9 -E 'VLC-std: (java|sound|microph|Caused|inner|toast)|^E (VLC|vlc|libvlc)' $d/log | grep -vE 'SQLite|settings' | cut -c1-200 | tail -${L:-16}; ls -la out/sheet.png
