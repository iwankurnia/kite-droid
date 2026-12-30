"""dns.py SOCKET: answers Android's name lookups with KiteOS's own (the part Android's netd normally plays)."""
import socket, struct, sys, os, threading
def serve(c):
    b = b''
    while not b.endswith(b'\0'):
        x = c.recv(4096)
        if not x: return c.close()
        b += x
    w = b[:-1].decode().split(' '); be = lambda v: struct.pack('>i', v)
    try:
        if w[0] != 'getaddrinfo': raise OSError
        host, serv, flags, fam, typ, proto = [None if v == '^' else v for v in w[1:3]] + [int(v) for v in w[3:7]]
        o = b'222\0'
        for f, t, p, n, a in socket.getaddrinfo(host, serv, socket.AF_INET, max(typ, 0), max(proto, 0)): o += be(1) + be(0) + be(2) + be(int(t)) + be(p) + be(16) + struct.pack('<H', 2) + struct.pack('>H', a[1]) + socket.inet_aton(a[0]) + bytes(8) + be(0)
        c.sendall(o + be(0))
    except OSError: c.sendall(b'401\0' + be(4) + be(7))
    c.close()
def start(f):
    if os.path.exists(f): os.unlink(f)
    here = os.getcwd(); os.chdir(os.path.dirname(f)); s = socket.socket(socket.AF_UNIX); s.bind(os.path.basename(f)); os.chdir(here); s.listen(16)
    def loop():
        while True: threading.Thread(target=serve, args=(s.accept()[0],), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
if __name__ == '__main__': start(sys.argv[1]); threading.Event().wait()
