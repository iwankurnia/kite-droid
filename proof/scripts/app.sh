#!/bin/bash
W="$(cd "$(dirname "$0")/.." && pwd)"
# app.sh install|run ID MAIN: any package from apps/ID/base.apk
cd "$W"; mkdir -p work/data/app/$2; B="-v $W/over/public.libraries.txt:/system/etc/public.libraries.txt:ro -v $W/apps/$2/base.apk:/data/app/$2/base.apk:ro"
[ $1 = install ] && BOX="$B" exec ./scripts/box.sh env ID=$2 bash /s/install2.sh
BOX="$B" exec ./scripts/box.sh env GPU=${GPU:-1} WIN=$WIN W=$PW HH=$PH DPI=$DPI TREE=$TREE TRIM=1 AFTER=${AFTER:-3} MAIN=$3 H=${H:-0} N=0 T=${T:-160} VM="-Ximage:/data/boot/boot.art -Xnorelocate" bash /s/first.sh App /data/app/$2/base.apk
