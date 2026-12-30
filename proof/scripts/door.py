"""door.py FOLDER: KiteOS's side for Android apps. One socket per app in FOLDER; the app asks, KiteOS's own windows ask the person,
and only what was allowed goes back: open files, a camera connection, a screen connection. The app never sees a path or the bus.
A line of JSON each way; open files travel beside the answer."""
import array, json, os, secrets, socket, stat, sys, ctypes, mimetypes, time
from gi.repository import Gio, GLib
FOLDER = sys.argv[1]; STATE = os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'kite-android'); PORTAL = 'org.freedesktop.portal.Desktop'; AT = '/org/freedesktop/portal/desktop'; libc = ctypes.CDLL(None, use_errno=True)
kr = ctypes.CDLL('/remote/libkite_remote.so'); SHELVES = {'Pictures': 'PICTURES', 'Videos': 'VIDEOS', 'Music': 'MUSIC', 'Downloads': 'DOWNLOAD'}
ASKS = {'camera': ('It can see you while it is open.', 'camera-web-symbolic'), 'microphone': ('It can hear you while it is open.', 'audio-input-microphone-symbolic')}
def log(*a): print('%.3f' % time.monotonic(), *a, flush=True)
def beneath(top, rel, flags, mode=0o644):
    """Open REL below the open folder TOP; the kernel refuses every way out of it (.., links to elsewhere)."""
    how = (ctypes.c_uint64 * 3)(flags | os.O_CLOEXEC, mode if flags & os.O_CREAT else 0, 0x08 | 0x02); fd = libc.syscall(437, top, os.fsencode(rel or '.'), how, 24)   # openat2, RESOLVE_BENEATH | RESOLVE_NO_MAGICLINKS
    if fd < 0: e = ctypes.get_errno(); raise OSError(e, os.strerror(e))
    return fd
MODES = {'r': os.O_RDONLY, 'w': os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 'wt': os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 'wa': os.O_WRONLY | os.O_CREAT | os.O_APPEND, 'rw': os.O_RDWR | os.O_CREAT, 'rwt': os.O_RDWR | os.O_CREAT | os.O_TRUNC}
class App:
    """One app: its own bus connection (so the portal knows it by name), its picked files, its running shares."""
    all = set(); last = None
    def __init__(self, ident, conn):
        App.all.add(self)
        self.ident, self.conn, self.buf, self.picked, self.sessions, self.n, self.asking, self.gone = ident, conn, b'', {}, {}, 0, {}, False
        self.bus = Gio.DBusConnection.new_for_address_sync(os.environ['DBUS_SESSION_BUS_ADDRESS'], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        self.bus.call_sync(PORTAL, AT, 'org.freedesktop.host.portal.Registry', 'Register', GLib.Variant('(sa{sv})', (ident, {})), None, 0, 5000, None)
        # Taking a permission back while the app runs ends the app, as on Android: it may still hold an open camera.
        def store(_c, _s, _p, _i, _n, v, *_):
            t, what, _d, _x, may = v.unpack()
            if t == 'devices' and what in ASKS and what in self.had and may.get(ident, [''])[0] != 'yes': log(ident, what, 'taken back'); self.say({'id': 0, 'withdrawn': what})
            if t == 'devices' and may.get(ident, [''])[0] == 'yes': self.had.add(what)
        self.had = {w for w in ASKS if self.allowed(w) == 'yes'}; self.bus.signal_subscribe(None, 'org.freedesktop.impl.portal.PermissionStore', 'Changed', '/org/freedesktop/impl/portal/PermissionStore', None, 0, store)
        self.keep = os.path.join(STATE, ident + '.json')
        try: self.kept = json.load(open(self.keep))
        except (OSError, ValueError): self.kept = {}
        GLib.io_add_watch(conn.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.on_read)
    # ---- the line
    def say(self, answer, fds=()):
        data = json.dumps(answer).encode() + b'\n'
        try: self.conn.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', fds))] if fds else [])
        except OSError as e: log(self.ident, 'gone:', e)
        for f in fds: os.close(f)
    def on_read(self, _fd, cond):
        try: d = self.conn.recv(65536)
        except OSError: d = b''
        if not d:
            for s in list(self.sessions): self.end(s)
            for h, side in list(self.asking.items()):                        # the app is gone: its question goes too, and counts as no answer
                try: self.bus.call_sync(side, h, 'org.freedesktop.impl.portal.Request', 'Close', None, None, 0, 2000, None)
                except GLib.Error as e: log('close question:', e.message)
            self.gone = True; App.all.discard(self); self.conn.close(); self.bus.close_sync(None); log(self.ident, 'left'); return False
        self.buf += d
        while b'\n' in self.buf:
            line, self.buf = self.buf.split(b'\n', 1)
            try:
                q = json.loads(line); log(self.ident, 'asks', line.decode()[:200])
                if q.get('do') not in DOES: raise ValueError('no such request')
                r = getattr(self, 'do_' + q['do'])(q)
                if r is not None: self.say({'id': q['id'], 'ok': True, **r[0]}, r[1])
            except Exception as e: log(self.ident, 'no:', repr(e)); self.say({'id': q.get('id', 0) if isinstance(q, dict) else 0, 'ok': False, 'why': type(e).__name__ + ': ' + (e.strerror if isinstance(e, OSError) and e.strerror else str(e)), 'errno': getattr(e, 'errno', 0) or 0})
        return True
    # ---- the portal
    def ask(self, face, method, sig, args, options, done):
        """Call a portal method that answers later; DONE(code, results)."""
        self.n += 1; token = f'kite{self.n}'; path = f"{AT}/request/{self.bus.get_unique_name()[1:].replace('.', '_')}/{token}"
        def answer(_b, _s, _p, _i, _m, v): self.bus.signal_unsubscribe(sub); code, res = v.unpack(); log(self.ident, method, 'answered', code, str(res)[:200]); done(code, res)
        sub = self.bus.signal_subscribe(PORTAL, 'org.freedesktop.portal.Request', 'Response', path, None, Gio.DBusSignalFlags.NO_MATCH_RULE if False else Gio.DBusSignalFlags.NONE, answer)
        def called(b, r):
            try: b.call_finish(r)
            except GLib.Error as e: self.bus.signal_unsubscribe(sub); log(self.ident, method, e.message); done(2, {})
        self.bus.call(PORTAL, AT, 'org.freedesktop.portal.' + face, method, GLib.Variant(sig, (*args, {'handle_token': GLib.Variant('s', token), **options})), None, 0, -1, None, called)
    def window(self, side, face, method, args, done):
        """One of KiteOS's own windows, asked in this app's name. DONE(code, results); 2 when nobody answered."""
        handle = f'{AT}/request/kite/{secrets.token_hex(4)}'; self.asking[handle] = 'org.freedesktop.impl.portal.desktop.' + side
        def called(b, r):
            self.asking.pop(handle, None)
            try: code, res = b.call_finish(r).unpack()
            except GLib.Error as e: log(self.ident, 'question:', e.message); code, res = 2, {}
            log(self.ident, method, 'answered', code, str(res)[:200])
            if not self.gone: done(code, res)
        self.bus.call('org.freedesktop.impl.portal.desktop.' + side, AT, 'org.freedesktop.impl.portal.' + face, method, GLib.Variant('(osss%sa{sv})' % ('' if len(args) == 2 else 'ss'), (handle, self.ident, '', *args)), None, 0, 2 ** 31 - 1, None, called)
    def name(self): i = Gio.DesktopAppInfo.new(self.ident + '.desktop'); return i.get_name() if i else self.ident
    def shelf(self, kind):
        """Where this app may put its own photos, videos, music and downloads without asking, as on Android: a folder with the app's name."""
        top = GLib.get_user_special_dir(getattr(GLib.UserDirectory, 'DIRECTORY_' + SHELVES[kind])) or os.path.join(os.path.expanduser('~'), kind); info = Gio.DesktopAppInfo.new(self.ident + '.desktop'); d = os.path.join(top, (info.get_name() if info else self.ident).replace('/', '-').lstrip('.') or self.ident)
        os.makedirs(d, exist_ok=True); return d
    # ---- files
    def add(self, path, write):
        key = secrets.token_hex(8); self.picked[key] = [path, write]; return key
    def path(self, key, change=False):
        if key.startswith('own.') and key[4:] in SHELVES: return self.shelf(key[4:])
        p = self.picked.get(key) or self.kept.get(key)
        if not p: raise PermissionError(13, 'nobody picked this')
        if change and not p[1]: raise PermissionError(13, 'picked for reading only')
        return p[0]
    def about(self, key, rel, st, name): folder = stat.S_ISDIR(st.st_mode); return {'key': key, 'rel': rel, 'name': name, 'size': st.st_size, 'time': int(st.st_mtime * 1000), 'dir': folder, 'mime': 'dir' if folder else mimetypes.guess_type(name)[0] or 'application/octet-stream'}
    def do_pick(self, q):
        mimes = [m for m in q.get('mimes') or [] if m and m != '*/*']; o = {'modal': GLib.Variant('b', True)}; kind = q.get('kind', 'open')
        if kind == 'save': method = 'SaveFile'; o['current_name'] = GLib.Variant('s', os.path.basename(q.get('name') or 'New file')); title = 'You can’t save there. Choose another place' if q.get('again') else 'Save as'
        else:
            method = 'OpenFile'; title = 'Choose a folder' if kind == 'folder' else 'Choose files' if q.get('many') else 'Choose a file'; o['directory'] = GLib.Variant('b', kind == 'folder'); o['multiple'] = GLib.Variant('b', bool(q.get('many')))
        if mimes and kind != 'folder': f = ('What the app can open', [(1, m) for m in mimes]); o['filters'] = GLib.Variant('a(sa(us))', [f, ('All files', [(0, '*')])]); o['current_filter'] = GLib.Variant('(sa(us))', f)
        def done(code, res):
            files = []
            for u in res.get('uris', []) if code == 0 else []:
                p = Gio.File.new_for_uri(u).get_path()
                if kind == 'save':
                    try: os.close(os.open(p, os.O_CREAT | os.O_WRONLY | os.O_CLOEXEC, 0o644))
                    except OSError as e: log(self.ident, 'cannot save there:', e.strerror); return self.do_pick(dict(q, again=True))
                self.last = p if kind == 'folder' else os.path.dirname(p); files.append(self.about(self.add(p, kind == 'save' or res.get('writable', False)), '', os.stat(p), os.path.basename(p) or p))
            self.say({'id': q['id'], 'ok': bool(files), 'files': files, 'why': '' if files else 'cancelled'})
        start = self.last or GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or os.path.expanduser('~/Documents')     # where this app was last time, else Documents: never the root of the disk
        if os.path.isdir(start): o['current_folder'] = GLib.Variant('ay', os.fsencode(start) + b'\0')
        self.window('gtk', 'FileChooser', method, (title, o), done)
    def at(self, q, flags, mode=0o644):
        p = self.path(q['key'], bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))); rel = q.get('rel') or ''
        if os.path.isdir(p):
            top = os.open(p, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
            try: return beneath(top, rel, flags, mode)
            finally: os.close(top)
        if rel: raise PermissionError(13, 'a file, not a folder')
        return os.open(p, flags | os.O_CLOEXEC, mode)
    def do_open(self, q): return {}, [self.at(q, MODES[q.get('mode', 'r')])]
    def do_about(self, q):
        f = self.at(q, os.O_PATH); st = os.fstat(f); os.close(f); return {'file': self.about(q['key'], q.get('rel') or '', st, os.path.basename(q.get('rel') or self.path(q['key'])))}, []
    def do_list(self, q):
        f = self.at(q, os.O_RDONLY | os.O_DIRECTORY); rel = q.get('rel') or ''
        try: l = [self.about(q['key'], (rel + '/' if rel else '') + e.name, e.stat(follow_symlinks=False), e.name) for e in os.scandir(f) if not e.is_symlink()]
        finally: os.close(f)
        return {'files': l}, []
    def parent(self, q): self.path(q['key'], True); rel = q['rel']; d, _, n = rel.rpartition('/'); return self.at({'key': q['key'], 'rel': d}, os.O_RDONLY | os.O_DIRECTORY), d, n
    @staticmethod
    def plain(n):
        if not n or n in ('.', '..') or '/' in n or '\0' in n: raise ValueError('not a file name')
        return n
    def do_make(self, q):
        self.path(q['key'], True); d = self.at(q, os.O_RDONLY | os.O_DIRECTORY); n = self.plain(q['name']); stem, ext = os.path.splitext(n); k = 1
        try:
            while True:
                try:
                    if q.get('dir'): os.mkdir(n, 0o755, dir_fd=d)
                    else: os.close(os.open(n, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o644, dir_fd=d))
                    break
                except FileExistsError: k += 1; n = f'{stem} ({k}){ext}'
        finally: os.close(d)
        rel = q.get('rel') or ''; return self.do_about({'key': q['key'], 'rel': (rel + '/' if rel else '') + n})
    def do_rename(self, q):
        d, up, n = self.parent(q); to = self.plain(q['name'])
        try:
            try: os.stat(to, dir_fd=d, follow_symlinks=False); raise FileExistsError(17, 'there is a file with this name')
            except FileNotFoundError: os.rename(n, to, src_dir_fd=d, dst_dir_fd=d)
        finally: os.close(d)
        return self.do_about({'key': q['key'], 'rel': (up + '/' if up else '') + to})
    def do_delete(self, q):
        d, _, n = self.parent(q)
        try: os.rmdir(n, dir_fd=d) if stat.S_ISDIR(os.stat(n, dir_fd=d, follow_symlinks=False).st_mode) else os.unlink(n, dir_fd=d)
        finally: os.close(d)
        return {}, []
    def do_keep(self, q):
        if q.get('off'): self.kept.pop(q['key'], None)
        else: self.path(q['key']); self.kept[q['key']] = self.picked.get(q['key']) or self.kept[q['key']]
        os.makedirs(STATE, exist_ok=True); t = self.keep + '.new'
        with open(t, 'w') as f: json.dump(self.kept, f)
        os.replace(t, self.keep); return {}, []
    def do_kept(self, q): return {'keys': list(self.kept)}, []
    # ---- the camera and the microphone
    def allowed(self, what):
        try: return self.bus.call_sync('org.freedesktop.impl.portal.PermissionStore', '/org/freedesktop/impl/portal/PermissionStore', 'org.freedesktop.impl.portal.PermissionStore', 'Lookup', GLib.Variant('(ss)', ('devices', what)), None, 0, 3000, None).unpack()[0].get(self.ident, [''])[0]
        except GLib.Error: return ''
    def do_state(self, q): return {w: self.allowed(w) == 'yes' for w in ('camera', 'microphone')}, []
    def do_permission(self, q):
        what = q['what']; tell = lambda code: self.say({'id': q['id'], 'ok': True, 'allowed': code == 0})
        if what not in ASKS: raise ValueError('no such permission')
        if (now := self.allowed(what)) in ('yes', 'no'): tell(1 if now == 'no' else 0); return
        info = Gio.DesktopAppInfo.new(self.ident + '.desktop') if os.path.exists(f'/usr/share/applications/{self.ident}.desktop') else None
        def done(code, _r):
            if code < 2: self.bus.call_sync('org.freedesktop.impl.portal.PermissionStore', '/org/freedesktop/impl/portal/PermissionStore', 'org.freedesktop.impl.portal.PermissionStore', 'SetPermission', GLib.Variant('(sbssas)', ('devices', True, what, self.ident, ['no' if code else 'yes'])), None, 0, 3000, None)
            tell(code)
        self.window('kite', 'Access', 'AccessDialog', (f'Allow {info.get_name() if info else self.ident} to use the {what}?', ASKS[what][0], '', {'icon': GLib.Variant('s', ASKS[what][1])}), done)
    def do_camera(self, q):
        if self.allowed('camera') != 'yes': raise PermissionError(13, 'the camera is not allowed')
        n = ctypes.c_int(); fd = kr.kr_camera(self.ident.encode(), ctypes.byref(n)); log(self.ident, 'camera connection', fd, 'cameras', n.value)
        if fd < 0: raise OSError(5, 'no PipeWire')
        return {'cameras': n.value}, [fd]
    def remote(self, face, sig, args):
        r, l = self.bus.call_with_unix_fd_list_sync(PORTAL, AT, 'org.freedesktop.portal.' + face, 'OpenPipeWireRemote', GLib.Variant(sig, (*args, {})), None, 0, 5000, None, None); return l.get(r.unpack()[0])
    # ---- the screen
    def do_screen(self, q):
        s = Gio.DBusProxy; self.n += 1; token = f's{self.n}'; no = lambda why: self.say({'id': q['id'], 'ok': False, 'why': why})
        def made(c, r):
            if c: return no('no session')
            session = r['session_handle']; self.ask('ScreenCast', 'SelectSources', '(oa{sv})', (session,), {'types': GLib.Variant('u', 1), 'cursor_mode': GLib.Variant('u', 2)}, lambda c, r: chosen(c, session))
        def chosen(c, session): no('cancelled') if c else self.ask('ScreenCast', 'Start', '(osa{sv})', (session, ''), {}, lambda c, r: started(c, r, session))
        def started(c, r, session):
            if c or not r.get('streams'): self.bus.call(PORTAL, session, 'org.freedesktop.portal.Session', 'Close', None, None, 0, -1, None, None); return no('cancelled')
            node, p = r['streams'][0]; key = secrets.token_hex(4); fd = self.remote('ScreenCast', '(oa{sv})', (session,))
            def closed(*a): self.end(key, False); self.say({'id': 0, 'ended': key})
            self.sessions[key] = (session, self.bus.signal_subscribe(PORTAL, 'org.freedesktop.portal.Session', 'Closed', session, None, 0, closed)); self.say({'id': q['id'], 'ok': True, 'key': key, 'node': node, 'w': p.get('size', (0, 0))[0], 'h': p.get('size', (0, 0))[1]}, [fd])
        # KiteOS's own picker shows no window when there is one screen: it takes the asking program to have asked already. An app's word is not enough, so ask here, every time, by name.
        self.window('kite', 'Access', 'AccessDialog', (f'Let {self.name()} see your screen?', 'It sees everything on the screen, also other windows and notifications, until you or the app stop it.', '', {'icon': GLib.Variant('s', 'video-display'), 'grant_label': GLib.Variant('s', 'Share')}), lambda c, r: no('cancelled') if c else self.ask('ScreenCast', 'CreateSession', '(a{sv})', (), {'session_handle_token': GLib.Variant('s', token)}, made))
    def end(self, key, tell=True):
        s = self.sessions.pop(key, None)
        if not s: return
        self.bus.signal_unsubscribe(s[1])
        if tell:
            try: self.bus.call_sync(PORTAL, s[0], 'org.freedesktop.portal.Session', 'Close', None, None, 0, 3000, None)
            except GLib.Error as e: log('close:', e.message)
        log(self.ident, 'screen sharing ended')
    def do_end(self, q): self.end(q['key']); return {}, []
DOES = {n[3:] for n in dir(App) if n.startswith('do_')}
def listen(ident):
    p = os.path.join(FOLDER, ident + '.sock')
    if os.path.exists(p): os.unlink(p)
    s = socket.socket(socket.AF_UNIX); s.bind(p); os.chmod(p, 0o666); s.listen(4)
    def on(_f, _c): c, _ = s.accept(); log(ident, 'comes in'); App(ident, c); return True
    GLib.io_add_watch(s.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, on); return s
def stop_all():
    """Every share ends now: what a 'Stop sharing' button on KiteOS's red sign would press (SIGUSR1)."""
    for a in list(App.all):
        for k in list(a.sessions): a.end(k); a.say({'id': 0, 'ended': k})
    return True
if __name__ == '__main__': GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 10, stop_all); doors = [listen(i) for i in sys.argv[2:]]; log('open for', len(doors), 'apps'); GLib.MainLoop().run()
