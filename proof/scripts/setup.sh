#!/bin/bash
# setup.sh: unpack Android and build everything around it (after fetch.sh)
cd "$(dirname "$0")/.."; W=$PWD; T() { docker run --rm --pull never --network none -v "$W":/w anproof-tools "$@"; }
rm -rf work; mkdir -p work/{img,data,linkerconfig} work/data/boot/x86_64 out gl/lib gl/gbm; L=/usr/lib/x86_64-linux-gnu
T bash -c 'cd /w/work && unzip -q -o ../download/*.zip system.img && fsck.erofs --extract=img --no-preserve --overwrite system.img 2>&1 | tail -1; rm system.img; bash /w/scripts/apex.sh | wc -l; python3 /w/scripts/apexlist.py'; ls work
{ for l in libEGL.so.1 libEGL_mesa.so.0 libGLESv2.so.2 libGLESv1_CM.so.1 libgbm.so.1; do echo $L/$l; ldd $L/$l | awk '$3 ~ /^\//{print $3}'; done; echo $L/ld-linux-x86-64.so.2; } | sort -u | while read f; do [ -e "$f" ] && cp -Lu "$f" gl/lib/; done; cp -L $L/gbm/*.so gl/gbm/; echo '{"file_format_version":"1.0.0","ICD":{"library_path":"libEGL_mesa.so.0"}}' > gl/mesa.json
touch work/hello.zip; ./scripts/box.sh bash -c 'L=/apex/com.android.runtime/lib64/bionic:/apex/com.android.art/lib64:/system/lib64; LD_LIBRARY_PATH=$L /apex/com.android.runtime/bin/linkerconfig --target /linkerconfig 2>&1 | grep -v "failed to find gen" | tail -3; ls /linkerconfig | wc -l'
bash scripts/native.sh & T bash /w/scripts/build.sh; wait; ./scripts/box.sh bash /s/bootimg.sh; ls -la work/data gl/lib | head -40
