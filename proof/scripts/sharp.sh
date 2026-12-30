#!/bin/bash
# sharp.sh BACKEND W H DPI X,Y: Telegram in a window of W x H real pixels
export PW=$2 PH=$3 DPI=$4 WIN=tg; rm -f out/win-tg out/in-tg out/window-tg*; mkfifo out/in-tg; truncate -s $((32+1600*1200*4)) out/win-tg
GDK_BACKEND=$1 PRESS=$5 timeout 15 python3 -I scripts/windows.py "$PWD/out" "tg=Telegram (Android 17)" 2>out/viewer.err & AFTER=5 timeout 40 bash scripts/app.sh run telegram org.telegram.ui.LaunchActivity >out/run 2>&1; wait; head -1 out/after; head -3 out/viewer.err
