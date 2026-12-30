#!/bin/bash
# refl.sh CLASS...: fields and methods of framework classes, from the framework itself
BOX="-v $PWD/over/public.libraries.txt:/system/etc/public.libraries.txt:ro" timeout 25 ./scripts/box.sh env H=0 N=0 T=60 VM="-Ximage:/data/boot/boot.art -Xnorelocate" bash /s/first.sh Refl "$@" >/dev/null 2>&1; cat out/o
