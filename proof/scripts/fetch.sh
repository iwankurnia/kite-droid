#!/bin/bash
# fetch.sh: everything the proof borrows, checked against known checksums. All of it goes away again with clean.sh
cd "$(dirname "$0")/.."; mkdir -p download tools work dl/sdk dl/fdroid apps gl/lib out
F=lineage-24.0-20261017-VANILLA-waydroid_x86_64-system.zip; M=https://dl.google.com/dl/android/maven2/com/android/tools/r8
(curl -fsSL --retry 3 -C - -o download/$F "https://github.com/WayDroid-ATV/waydroid-builds/releases/download/20261017/$F"; cd download; echo "4c7e13a39bcbecc598726c959c6f4eb2aa8a89e67f2902581ab250ec6a75184b  $F" | sha256sum -c) &
(V=$(curl -fsS -m 30 $M/maven-metadata.xml | grep -oP '<version>\K[0-9]+\.[0-9]+\.[0-9]+(?=</version>)' | sort -V | tail -1); curl -fsS -m 100 -o tools/r8.jar "$M/$V/r8-$V.jar"; echo "$(curl -fsS -m 20 $M/$V/r8-$V.jar.sha1)  tools/r8.jar" | sha1sum -c) &
(cd dl/sdk; B=https://deb.debian.org/debian/pool/main/a/android-framework-23/; u=$(curl -fsS -m 20 $B | grep -oE 'libandroid-23-java[^"<>]*_all\.deb' | sort -u | tail -1); curl -fsS -m 60 -O "$B$u"; docker run --rm --pull never --network none -v "$PWD":/d debian:trixie bash -c 'cd /d; for f in *.deb; do dpkg-deb -x $f x; done'; f=$(find x -name '*.jar' -type f -size +1M | head -1); cp "$f" ../../tools/android.jar; ls -l ../../tools/android.jar) &
(docker build --pull=false -q -t anproof-tools box 2>&1 | tail -1) &
(curl -fsSL -m 110 -o dl/fdroid/index-v2.json https://f-droid.org/repo/index-v2.json; python3 scripts/get.py org.videolan.vlc org.schabi.newpipe com.shatteredpixel.shatteredpixeldungeon org.fossify.musicplayer org.fossify.gallery de.danoeh.antennapod org.fossify.notes) &
wait; echo done
