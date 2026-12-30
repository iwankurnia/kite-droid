# dex.sh: the code of Android's media classes, readable, into /out/media.txt
mkdir -p /tmp/x; cd /tmp/x; unzip -q -o /system/framework/framework.jar 'classes*.dex'; python3 /s/props.py /dev/__properties__ >/dev/null
for d in classes*.dex; do (/apex/com.android.art/bin/dexdump -d $d 2>/dev/null | awk '/Class descriptor/{k=/Landroid\/media\/(Media|Sound|Image|AudioTrack)/} k' > $d.txt) & done; wait; cat *.txt > /out/media.txt; ls -la /out/media.txt
