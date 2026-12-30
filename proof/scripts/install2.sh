#!/bin/bash
# What Android does once when it installs an app: check the code and keep it unpacked on disk
python3 /s/props.py /dev/__properties__ >/dev/null; mkdir -p /dev/socket /data/app/$ID/oat/x86_64; python3 /s/logd.py & sleep 0.3; B=$(python3 /s/bcp.py); export BOOTCLASSPATH=$B DEX2OATBOOTCLASSPATH=${B%%core-icu4j.jar*}core-icu4j.jar
s=$(date +%s%N); /apex/com.android.art/bin/dex2oat64 --runtime-arg -Xms64m --runtime-arg -Xmx512m --runtime-arg -Xgc:CC --runtime-arg -Xbootclasspath:$B --runtime-arg -Xbootclasspath-locations:$B --boot-image=/data/boot/boot.art \
 --dex-file=/data/app/$ID/base.apk --dex-location=/data/app/$ID/base.apk --oat-file=/data/app/$ID/oat/x86_64/base.odex --android-root=/system --instruction-set=x86_64 --compiler-filter=verify --class-loader-context='PCL[]' -j4 >/tmp/d 2>&1
echo "exit $? after $((($(date +%s%N)-s)/1000000)) ms"; grep -E '^[EF] ' /tmp/log | head -5 | cut -c1-250; ls -l /data/app/$ID/oat/x86_64; kill %1
