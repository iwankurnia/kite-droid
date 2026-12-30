#!/bin/bash
# Run Hello with the given VM options, read its memory when it says READY
A=/apex/com.android.art/javalib; B=$A/core-oj.jar:$A/core-libart.jar:$A/okhttp.jar:$A/bouncycastle.jar:$A/apache-xml.jar:/apex/com.android.i18n/javalib/core-icu4j.jar
L=/apex/com.android.art/lib64:/apex/com.android.i18n/lib64:/apex/com.android.runtime/lib64/bionic:/apex/com.android.conscrypt/lib64:/system/lib64:/apex/com.android.os.statsd/lib64
t=$(date +%s%N)
/apex/com.android.art/bin/dalvikvm64 -Xbootclasspath:$B -Xbootclasspath-locations:$B -Xuse-stderr-logger "$@" -cp /hello.zip Hello 25 >/tmp/o 2>/tmp/e & p=$!
for i in $(seq 200); do grep -q READY /tmp/o && break; [ -d /proc/$p ] || break; sleep 0.05; done
echo "ready after $((($(date +%s%N)-t)/1000000)) ms"; cat /tmp/o; [ -d /proc/$p ] && { sleep 2; python3 /s/mem.py $p; }
echo "--- messages"; sort /tmp/e | uniq -c | sort -rn | head -${N:-14} | cut -c1-260; kill $p 2>/dev/null
