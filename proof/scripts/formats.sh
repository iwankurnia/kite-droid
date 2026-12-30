#!/bin/bash
# formats.sh: every test film as fast as it goes, on the chip and on the processor
one() { S=$1; f=$2; O=$(MODE=fast FILMS=$f L=40 BOX="${S:+-e SOFT=1}" RATE=1 python3 scripts/stage2.py Film$S-$f Film "${3:-4500} shot"); echo "$f: $(echo "$O" | grep -oE 'c2\.[a-z0-9.]*: .*|[0-9]+ shown \([0-9]+ by the graphics chip\)|[A-Za-z.]*Exception.*' | tr '\n' ' ')"; }; export -f one
sed "s/^screen = sys.argv\[1\];/key, screen = sys.argv[1], sys.argv[2]; del sys.argv[1];/; s#out/s/{screen}'#out/s/{key}'#" scripts/stage.py > scripts/stage2.py
for f in h264.mp4 hevc.mkv vp9.webm av1.webm vp8.webm h264-1080p60.mp4; do one "" $f; done; for f in h264.mp4 av1.webm; do one S $f 3500; done
