#!/bin/bash
W="$(cd "$(dirname "$0")/.." && pwd)"
# Three apps in three windows, with the click and resize check, and one picture of the windows
cd "$W"; rm -f out/win-* out/in-* out/window-*; for i in a b wa; do mkfifo out/in-$i; truncate -s $((32+1600*1200*4)) out/win-$i; done
CHECK=1 timeout 25 python3 -I scripts/windows.py "$W/out" "a=Android 17: app 1" "b=Android 17: app 2" "wa=WhatsApp (Android 17)" 2>out/viewer.err & BOX="-v $W/over/public.libraries.txt:/system/etc/public.libraries.txt:ro -v ${WA:?path of an x86-64 WhatsApp package}:/data/app/base.apk:ro" timeout 40 ./scripts/box.sh bash /s/multi.sh; wait
python3 - <<'P'
import gi; gi.require_version('GdkPixbuf','2.0'); from gi.repository import GdkPixbuf as G
p=[G.Pixbuf.new_from_file(f'out/window-{n}.png') for n in ('a-2','b-2','wa-2')]; w=sum(x.get_width() for x in p)+40; h=max(x.get_height() for x in p); o=G.Pixbuf.new(G.Colorspace.RGB,False,8,w,h); o.fill(0x5a6b7aff); x=0
for q in p: q.composite(o,x,0,q.get_width(),q.get_height(),x,0,1,1,G.InterpType.NEAREST,255); x+=q.get_width()+20
o.scale_simple(w*2//3,h*2//3,G.InterpType.BILINEAR).savev('out/windows.png','png',[],[])
P
