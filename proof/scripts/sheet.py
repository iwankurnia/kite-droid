"""sheet.py OUT.png PIC...: pictures side by side"""
import sys, gi; gi.require_version('GdkPixbuf', '2.0'); from gi.repository import GdkPixbuf as G; import os
p = [G.Pixbuf.new_from_file(x) for x in sys.argv[2:] if os.path.exists(x)]; h = 560; p = [x.scale_simple(int(x.get_width() * h / x.get_height()), h, 2) for x in p]; w = sum(x.get_width() + 10 for x in p); o = G.Pixbuf.new(0, False, 8, w, h); o.fill(0x5a6b7aff); X = 0
for q in p: q.composite(o, X, 0, q.get_width(), h, X, 0, 1, 1, 0, 255); X += q.get_width() + 10
o.savev(sys.argv[1], 'png', [], [])
