#!/bin/bash
# keys.sh tg|demo "STEPS": one app in a window of real pixels, driven by STEPS
i=$1; f() { rm -f out/$1-$i; }; rm -f out/win-$i out/in-$i out/window-$i-*; mkfifo out/in-$i; truncate -s $((32+1600*1200*4)) out/win-$i
STEPS=$2 PW=600 PH=1000 GDK_BACKEND=x11 timeout 16 python3 -I scripts/windows.py "$PWD/out" "$i=Android 17: $i" 2>out/viewer-$i.err &
if [ $i = tg ]; then WIN=tg PW=600 PH=1000 DPI=200 AFTER=4 timeout 40 bash scripts/app.sh run telegram org.telegram.ui.LaunchActivity >out/run-$i 2>&1
else [ -n "$NET" ] && { python3 scripts/dns.py "$PWD/out/dnsproxyd" & D=$!; sleep .3; }; BOX="-v $PWD/over/public.libraries.txt:/system/etc/public.libraries.txt:ro" timeout 40 ./scripts/box.sh env ${CRASH:+CRASH=1} KEYS=$KEYS SCREEN=$SCREEN WIN=$i W=600 HH=1000 DPI=200 AFTER=5 H=0 N=0 T=100 VM="-Ximage:/data/boot/boot.art -Xnorelocate" bash /s/first.sh Stage >out/run-$i 2>&1; fi; cp out/o out/o-$i; [ -n "$D" ] && kill $D; wait %1 2>/dev/null
grep -vE 'get_default|Warning|^$' out/viewer-$i.err | head -4; grep -E -A5 'Exception|Error' out/o-$i | cut -c1-160 | head -12
