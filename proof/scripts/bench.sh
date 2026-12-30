#!/bin/bash
# bench.sh arm64|x86_64: the speed test for one kind of code
mkdir -p out/b-$1; [ $1 = arm64 ] && { V="-XX:NativeBridge=libberberis_arm64.so -Xforce-nb-testing"; P="ro.dalvik.vm.native.bridge=libberberis_arm64.so ro.dalvik.vm.isa.arm64=x86_64"; }
OUT=$PWD/out/b-$1 BOX="-v $PWD/work/bench:/bench:ro -v $PWD/over/public.libraries.txt:/system/etc/public.libraries.txt:ro" timeout 45 ./scripts/box.sh env BENCH=/bench/lib/$1 PROPS="$P" H=0 N=0 T=600 AFTER=0 VM="-Ximage:/data/boot/boot.art -Xnorelocate $V" bash /s/first.sh Stage >out/b-$1/run 2>&1; grep -hE '^speed|Unsatisfied|Exception' out/b-$1/live out/b-$1/o | sort -u | head -4 | cut -c1-300
