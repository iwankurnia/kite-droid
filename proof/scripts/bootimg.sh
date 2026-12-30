#!/bin/bash
# Build Android's preloaded image for the older memory cleaner (CC), with Android's own compiler and its own profiles
B=$(python3 /s/bcp.py); B=${B%%core-icu4j.jar*}core-icu4j.jar; D=(); IFS=:; for j in $B; do D+=(--dex-file=$j --dex-location=$j); done; unset IFS
python3 /s/props.py /dev/__properties__ >/dev/null; mkdir -p /dev/socket; python3 /s/logd.py & while [ ! -S /dev/socket/logdw ]; do sleep 0.02; done
/apex/com.android.art/bin/dex2oat64 --runtime-arg -Xms64m --runtime-arg -Xmx900m --runtime-arg -Xgc:CC --runtime-arg -Xbootclasspath:$B --runtime-arg -Xbootclasspath-locations:$B "${D[@]}" \
 --profile-file=/apex/com.android.art/etc/boot-image.prof --profile-file=/system/etc/boot-image.prof --compiler-filter=speed-profile --instruction-set=x86_64 --instruction-set-features=default --base=0x70000000 \
 --oat-file=/data/boot/x86_64/boot.oat --oat-location=/data/boot/boot.oat --image=/data/boot/x86_64/boot.art --android-root=/system --avoid-storing-invocation --no-generate-debug-info --image-format=uncompressed --strip -j3 >/tmp/d 2>&1; echo "exit $?"; grep -hE '^[EWF] ' /tmp/log | grep -vE 'Usage: *$' | head -${N:-12} | cut -c1-300; kill %1; ls -s --block-size=K /data/boot/x86_64 | sort -k2
