#!/bin/bash
# Two test apps and WhatsApp at the same time, each its own process and its own window
python3 /s/props.py /dev/__properties__ >/dev/null; mkdir -p /dev/socket; : > /dev/binder; export BOOTCLASSPATH=$(python3 /s/bcp.py); export DEX2OATBOOTCLASSPATH=${BOOTCLASSPATH%%core-icu4j.jar*}core-icu4j.jar CLASSPATH=/hello.zip; python3 /s/logd.py & sleep 0.3
V="-Ximage:/data/boot/boot.art -Xnorelocate"; P=()
for i in a b; do WIN=$i LD_PRELOAD=/data/libbinder_shim.so /system/bin/app_process64 $V /system/bin Stage >/out/o-$i 2>&1 & P+=($!); done
WIN=wa TRIM=1 MAIN=com.whatsapp.Main LD_PRELOAD=/data/libbinder_shim.so /system/bin/app_process64 $V /system/bin App /data/app/base.apk >/out/o-wa 2>&1 & P+=($!)
sleep 9; for p in "${P[@]}"; do python3 /s/mem.py $p | head -1; done; cp /tmp/log /out/log; sleep 2; kill -9 "${P[@]}"
