#!/bin/bash
W="$(cd "$(dirname "$0")/.." && pwd)"
BOX="-v $W/over/public.libraries.txt:/system/etc/public.libraries.txt:ro -v ${WA:?path of an x86-64 WhatsApp package}:/data/app/base.apk:ro" exec $W/scripts/box.sh env TRIM=1 AFTER=${AFTER:-7} MAIN=com.whatsapp.Main H=${H:-60} N=${N:-16} T=${T:-160} VM="-Ximage:/data/boot/boot.art -Xnorelocate" bash /s/first.sh App /data/app/base.apk
