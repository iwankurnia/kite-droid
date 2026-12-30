#!/bin/bash
# Three copies of the app at the same time, each its own process; memory once each has been used again
python3 /s/props.py /dev/__properties__ >/dev/null; mkdir -p /dev/socket; : > /dev/binder; export BOOTCLASSPATH=$(python3 /s/bcp.py); export DEX2OATBOOTCLASSPATH=${BOOTCLASSPATH%%core-icu4j.jar*}core-icu4j.jar CLASSPATH=/hello.zip LD_PRELOAD=/data/libbinder_shim.so
( unset LD_PRELOAD; exec python3 /s/logd.py ) & P=()
for i in 1 2 3; do TAG=x$i /system/bin/app_process64 $VM /system/bin Stage >/tmp/o$i 2>/tmp/e$i & P+=($!); done; unset LD_PRELOAD; sleep 7
for i in 0 1 2; do echo "app $((i+1)): $(grep -c READY /tmp/o$((i+1))) of 2 steps, $(python3 /s/mem.py ${P[$i]} | head -1), swap-free cpu ticks in 5 s: $(a=$(awk '{print $14+$15}' /proc/${P[$i]}/stat); sleep 1; b=$(awk '{print $14+$15}' /proc/${P[$i]}/stat); echo $((b-a))/1s)"; done
kill -9 "${P[@]}"
