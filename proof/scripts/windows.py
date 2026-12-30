"""KiteOS side: one normal window per Android app. windows.py FOLDER ID=TITLE..."""
import gi, sys, os, struct; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from board import Board
gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0')
from gi.repository import Gtk, Gdk, GLib, GdkPixbuf
SIZE = (int(os.environ.get('PW', 480)), int(os.environ.get('PH', 800)))
class W:
    def __init__(s, d, i, title):
        s.i, s.seq, s.pb, s.size, s.d = i, 0, None, SIZE, d; s.f = f'{d}/win-{i}'; s.pipe = os.open(f'{d}/in-{i}', os.O_RDWR)
        s.b = Board(s.f); s.last = None
        s.w = Gtk.Window(title=title); s.w.set_default_size(*SIZE); s.a = Gtk.DrawingArea(); s.w.add(s.a)
        s.a.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.BUTTON1_MOTION_MASK)
        s.a.connect('draw', s.draw); s.a.connect('size-allocate', s.resized)
        for n, k in (('button-press-event', 'down'), ('button-release-event', 'up'), ('motion-notify-event', 'move')): s.a.connect(n, lambda a, e, k=k: s.send(k, e.x, e.y))
        s.im = Gtk.IMMulticontext(); s.im.connect('commit', lambda c, t: s.text(t)); s.w.connect('realize', lambda w: s.im.set_client_window(w.get_window()))
        s.w.connect('focus-in-event', lambda w, e: (s.im.focus_in(), False)[1]); s.w.connect('focus-out-event', lambda w, e: (s.im.focus_out(), False)[1]); s.w.connect('key-press-event', s.key); s.w.connect('key-release-event', lambda w, e: s.im.filter_keypress(e))
        s.w.show_all(); GLib.timeout_add(30, s.poll)
    def send(s, k, x, y): os.write(s.pipe, f'{k} {int(x)} {int(y)}\n'.encode())
    def text(s, t):
        for l in t.replace('\r', '\n').split('\n')[:1]: os.write(s.pipe, f'text {l}\n'.encode())
    KEYS = {'BackSpace': 67, 'Delete': 112, 'Return': 66, 'KP_Enter': 160, 'Tab': 61, 'ISO_Left_Tab': 61, 'Left': 21, 'Right': 22, 'Up': 19, 'Down': 20, 'Home': 122, 'End': 123, 'Page_Up': 92, 'Page_Down': 93, 'Escape': 4}
    def key(s, w, e):
        n = Gdk.keyval_name(e.keyval) or ''; ctrl = e.state & Gdk.ModifierType.CONTROL_MASK; meta = (1 if e.state & Gdk.ModifierType.SHIFT_MASK else 0) | (0x1000 if ctrl else 0)
        if n in s.KEYS or ctrl and len(n) == 1 and n.lower() in 'acvxz': os.write(s.pipe, f"key {s.KEYS[n] if n in s.KEYS else 29 + ord(n.lower()) - 97} {meta}\n".encode()); return True
        return s.im.filter_keypress(e)
    def press(s, k, ctrl=False):
        """The same event a real key makes, for checks: goes to this window only."""
        e = Gdk.Event.new(Gdk.EventType.KEY_PRESS); e.window = s.w.get_window(); e.keyval = Gdk.keyval_from_name(k) if len(k) > 1 else Gdk.unicode_to_keyval(ord(k)); e.time = 0; e.send_event = True; e.state = Gdk.ModifierType.CONTROL_MASK if ctrl else 0
        ok, ks = Gdk.Keymap.get_default().get_entries_for_keyval(e.keyval)
        if ok: e.hardware_keycode = ks[0].keycode; e.group = ks[0].group; e.state |= Gdk.ModifierType.SHIFT_MASK if ks[0].level == 1 else 0
        e.set_device(Gdk.Display.get_default().get_default_seat().get_keyboard()); s.w.emit('key-press-event', e)
    def resized(s, a, r):
        if (r.width, r.height) != s.size: s.size = (r.width, r.height); s.send('size', *s.size)
    def poll(s):
        q = s.b.seq()
        if q != s.last: s.last = q; s.seq = q[0]; s.a.queue_draw()
        return True
    def draw(s, a, c):
        c.set_source_rgb(1, 1, 1); c.paint()
        s.b.paint(c)
    def shot(s, n):
        g = s.a.get_window(); p = Gdk.pixbuf_get_from_window(g, 0, 0, g.get_width(), g.get_height()); p.savev(f'{s.d}/window-{s.i}-{n}.png', 'png', [], [])
def exact(w):
    """Is the app's picture on the screen pixel for pixel? Looks only for the app's own rows and keeps nothing else of the screen."""
    import subprocess
    raw = subprocess.run(['grim', '-t', 'ppm', '-'], capture_output=True).stdout; a, b, c, px = raw.split(b'\n', 3) if raw.count(b'\n', 0, 40) >= 3 else (b'', b'0 0', b'', b''); sw, sh = map(int, b.split())
    fw, fh = struct.unpack_from('<II', w.m, 8); hit = n = 0
    for y in range(fh // 10, fh * 9 // 10, 7):
        r = w.m[32 + y * fw * 4:32 + (y + 1) * fw * 4]; row = b''.join(r[i:i + 3] for i in range(80, len(r) - 80, 4))
        if len(set(row[i:i + 3] for i in range(0, len(row), 3))) > 12: n += 1; hit += row in px
    del raw, px; print(f'screen {sw}x{sh}, app picture {fw}x{fh}: {hit} of {n} detailed rows are on the screen exactly')
if __name__ == '__main__':
    d = sys.argv[1]; ws = [W(d, *a.split('=', 1)) for a in sys.argv[2:]]
    def begin():                                                        # steps are timed from the first picture
        if not ws[0].seq: return True
        for step in filter(None, os.environ.get('STEPS', '').split(';')):      # MS WHAT ARG: tap X,Y | type TEXT | key NAME | ctrl LETTER | shot N | quit
            ms, what, arg = (step.strip().split(' ', 2) + [''])[:3]; w = ws[0]
            def do(what=what, arg=arg):
                if what == 'tap': x, y = map(int, arg.split(',')); w.send('down', x, y); w.send('up', x, y)
                elif what == 'send': os.write(w.pipe, (arg + '\n').encode())
                elif what == 'pinch':                                             # X,Y FROM TO: two fingers apart from each other
                    xy, a, b = arg.split(); x, y = map(int, xy.split(',')); a, b = int(a), int(b); os.write(w.pipe, f'touch 0 0 0 {x-a} {y}\ntouch 5 1 0 {x-a} {y} 1 {x+a} {y}\n'.encode())
                    for i in range(1, 13): GLib.timeout_add(16 * i, lambda q=a + (b - a) * i // 12: (os.write(w.pipe, f'touch 2 0 0 {x-q} {y} 1 {x+q} {y}\n'.encode()), False)[1])
                    GLib.timeout_add(230, lambda: (os.write(w.pipe, f'touch 6 1 0 {x-b} {y} 1 {x+b} {y}\ntouch 1 0 0 {x-b} {y}\n'.encode()), False)[1])
                elif what == 'type': [w.press(c) if ord(c) < 256 else w.text(c) for c in arg]
                elif what == 'key': w.press(arg)
                elif what == 'ctrl': w.press(arg, True)
                elif what == 'exact': exact(w)
                elif what == 'shot': w.shot(arg)
                elif what == 'quit': print(w.i, 'frames', w.seq); Gtk.main_quit()
            GLib.timeout_add(int(ms), lambda do=do: (do(), False)[1])
        return False
    if os.environ.get('STEPS'): GLib.timeout_add(30, begin); GLib.timeout_add(14000, Gtk.main_quit)
    if os.environ.get('PRESS'):                                       # one press at X,Y, a picture before and after it
        x, y = map(int, os.environ['PRESS'].split(',')); t = GLib.timeout_add; w = ws[0]
        t(4500, lambda: (w.shot(1), exact(w), w.send('down', x, y), False)[-1]); t(4600, lambda: (w.send('up', x, y), False)[-1]); t(7500, lambda: (w.shot(2), print(w.i, 'frames', w.seq), Gtk.main_quit(), False)[-1])
    if os.environ.get('CHECK'):                                       # the same messages a mouse makes, then a new size
        t = GLib.timeout_add; b = [w for w in ws if w.i != 'wa']
        for w in b: t(5000, lambda w=w: (w.shot(1), w.send('down', 240, 253), False)[-1]); t(5100, lambda w=w: (w.send('up', 240, 253), False)[-1])
        t(7000, lambda: (ws[0].w.resize(760, 520), False)[-1])
        for w in ws: t(9500, lambda w=w: (w.shot(2), print(w.i, 'frames', w.seq, 'size', w.size), False)[-1])
        t(10500, lambda: (Gtk.main_quit(), False)[-1])
    ws[0].w.connect('destroy', lambda *_: Gtk.main_quit()); Gtk.main()
