bash scripts/keys.sh demo "2500 tap 300,215;2900 ctrl a;3100 type Hello KiteOS, café;3500 key BackSpace;3600 type é 日本;3800 shot 1;3900 ctrl a;4000 ctrl c;4100 key End;4200 type  + ;4400 ctrl v;4600 key Left;4700 key BackSpace;5400 shot 2;5500 quit"; grep 'keyboard type' out/o-demo
python3 - <<'P'
import gi; gi.require_version('GdkPixbuf','2.0'); from gi.repository import GdkPixbuf as G
p=[G.Pixbuf.new_from_file(f'out/window-demo-{n}.png') for n in (1,2)]; o=G.Pixbuf.new(G.Colorspace.RGB,False,8,600,640); o.fill(0x5a6b7aff)
for i,q in enumerate(p): q.composite(o,0,i*330,600,310,0,i*330-70,1,1,G.InterpType.NEAREST,255)
o.savev('out/typing.png','png',[],[])
P
