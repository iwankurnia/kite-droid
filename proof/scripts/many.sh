#!/bin/bash
# many.sh ID[=MAIN]...: real apps side by side, each its own process; memory together and idle work
python3 /s/props.py /dev/__properties__ ro.sf.lcd_density=200 ro.hardware.egl=kite debug.hwui.renderer=skiagl ro.hwui.use_vulkan=false debug.hwui.use_hint_manager=false audio.service.client_wait_ms=1; mkdir -p /dev/socket; : > /dev/binder; export BOOTCLASSPATH=$(python3 /s/bcp.py); export DEX2OATBOOTCLASSPATH=${BOOTCLASSPATH%%core-icu4j.jar*}core-icu4j.jar CLASSPATH=/hello.zip; python3 /s/logd.py & sleep 0.3
P=(); n=0; for a in "$@"; do i=${a%%=*}; m=${a#*=}; [ "$m" = "$a" ] && unset MAIN || export MAIN=$m; n=$((n+1)); WIN=$n W=600 HH=1000 DPI=200 GPU=1 LIBS=$i LD_PRELOAD=/data/libbinder_shim.so:/data/libkite_gl.so /system/bin/app_process64 -Ximage:/data/boot/boot.art -Xnorelocate /system/bin App /data/app/$i/base.apk >/out/o-$n 2>&1 & P+=($!); sleep 1; done
sleep ${1:+8}; cat > /tmp/t.py <<'P'
import sys, time, os
def pss(p):
    d = {l.split(':')[0]: int(l.split()[1]) for l in open(f'/proc/{p}/smaps_rollup') if l.split()[1].isdigit()}; return d['Pss'] / 1024, (d['Private_Dirty'] + d['Private_Clean']) / 1024
def cpu(p): f = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split(); return int(f[11]) + int(f[12])
ps = [p for p in sys.argv[1:] if os.path.exists('/proc/' + p)]; a = {p: cpu(p) for p in ps}; time.sleep(4); t = 0
for p in ps: s, o = pss(p); t += s; print(f'app {sys.argv.index(p)}: share {s:.0f} MB own {o:.0f} MB, {(cpu(p) - a[p]) / 4:.0f} % of one core')
print(f'{len(ps)} apps together {t:.0f} MB, {t / max(1, len(ps)):.0f} MB each')
P
python3 /tmp/t.py "${P[@]}"; cp /tmp/log /out/log; kill -9 "${P[@]}" %1 2>/dev/null
