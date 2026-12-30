"""The pictures of one Android app, put on top of each other: shared by the window program and the tester."""
import cairo, mmap, os, struct
SIZE = 32 + 1600 * 1200 * 4; TOTAL = 4096 + 12 * SIZE
class Board:
    def __init__(s, f):
        with open(f, 'ab') as x: x.truncate(TOTAL)
        s.m = mmap.mmap(os.open(f, os.O_RDWR), 0)
    def seq(s): return struct.unpack_from('<II', s.m, 0)
    def size(s): return struct.unpack_from('<II', s.m, 8)
    def copy_us(s): return sum(struct.unpack_from('<I', s.m, 4096 + i * SIZE + 16)[0] for i in range(12))
    def paint(s, c):
        n, = struct.unpack_from('<I', s.m, 16); seen = 0
        for i in range(min(n, 12)):
            k, x, y, w, h, dim = struct.unpack_from('<6i', s.m, 32 + i * 24); at = 4096 + k * SIZE; q, _, pw, ph = struct.unpack_from('<4I', s.m, at)
            if dim: c.set_source_rgba(0, 0, 0, dim / 255); c.paint()
            if not q or not pw: continue
            c.set_source_surface(cairo.ImageSurface.create_for_data(memoryview(s.m)[at + 32:at + 32 + pw * ph * 4], cairo.FORMAT_ARGB32, pw, ph, pw * 4), x, y); c.paint(); seen += 1
        return seen
    def save(s, f):
        w, h = s.size()
        if not w: return
        o = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h); c = cairo.Context(o); c.set_source_rgb(1, 1, 1); c.paint(); s.paint(c); o.write_to_png(f)
