#!/bin/bash
# Run a class with Android's whole boot class path and its framework natives: fw.sh CLASS [VM options]
c=$1; shift; BOOTCLASSPATH=$(python3 /s/bcp.py)
export BOOTCLASSPATH=$BOOTCLASSPATH:/hello.zip
t=$(date +%s%N)
/apex/com.android.art/bin/dalvikvm64 -Xbootclasspath:$BOOTCLASSPATH -Xbootclasspath-locations:$BOOTCLASSPATH ${GC:--Xgc:CMC} -Ximage:${IMG:-/system/framework/boot.art} -Xuse-stderr-logger -Xms2m -Xmx128m "$@" -cp /hello.zip Fw $c 25 >/tmp/o 2>/tmp/e & p=$!
for i in $(seq ${T:-300}); do grep -q READY /tmp/o && break; [ -d /proc/$p ] || break; sleep 0.05; done
echo "ready after $((($(date +%s%N)-t)/1000000)) ms"; cat /tmp/o; [ -d /proc/$p ] && { sleep 2; python3 /s/mem.py $p; }
echo "--- messages"; grep -vE '\| |native: |  at .*libart' /tmp/e | cut -d' ' -f3- | sed 's/^ *[0-9]* *[0-9]* //' | uniq | tail -${N:-25} | cut -c1-${C:-260}; kill $p 2>/dev/null
