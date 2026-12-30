"""Something that moves on the private desktop: a window with a running box, redrawn on every screen refresh."""
import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk, GLib
w = Gtk.Window(title='mover'); w.set_default_size(600, 400); a = Gtk.DrawingArea(); w.add(a); n = [0]
def draw(d, c): n[0] += 1; c.set_source_rgb(1, .8, 0); c.paint(); c.set_source_rgb(.8, 0, 0); c.rectangle(n[0] * 5 % 560, 180, 40, 40); c.fill(); return False
a.connect('draw', draw); a.add_tick_callback(lambda *_: (a.queue_draw(), True)[1]); w.show_all(); Gtk.main()
