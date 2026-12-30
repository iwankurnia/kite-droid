#!/bin/bash
# lab.sh "STEPS" [PICTURES]: build, run the test screen, join the pictures into out/lab.png
docker run --rm --pull never --network none -v "$PWD":/w anproof-tools bash /w/scripts/build.sh 2>&1 | grep -A3 error | head -20; [ -e work/hello.zip ] || exit 1
SCREEN=${SCREEN:-Lab} bash scripts/keys.sh ${APP:-demo} "$1" | grep -v '^\s*at '; grep -vE '^asked|^\s+at (java|android|com.android)' out/o-${APP:-demo} | cut -c1-220 | tail -${L:-25}; sed -n 1p out/after; tail -1 out/after; grep -E '^F |graphics:' out/log out/run-${APP:-demo} | cut -c1-250 | head -12
python3 - ${APP:-demo} ${2:-3} <<'P'
import gi, os, sys; gi.require_version('GdkPixbuf','2.0'); from gi.repository import GdkPixbuf as G
p=[G.Pixbuf.new_from_file(f'out/window-{sys.argv[1]}-{n}.png') for n in range(1,int(sys.argv[2])+1) if os.path.exists(f'out/window-{sys.argv[1]}-{n}.png')]
if p:
    w=sum(x.get_width() for x in p)+20*(len(p)-1); h=max(x.get_height() for x in p); o=G.Pixbuf.new(G.Colorspace.RGB,False,8,w,h); o.fill(0x5a6b7aff); x=0
    for q in p: q.composite(o,x,0,q.get_width(),q.get_height(),x,0,1,1,G.InterpType.NEAREST,255); x+=q.get_width()+20
    k=min(1,1300/w); o.scale_simple(int(w*k),int(h*k),G.InterpType.BILINEAR).savev('out/lab.png','png',[],[])
P
