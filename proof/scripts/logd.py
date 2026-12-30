"""Receive Android's log messages and write them as text; a second thread writes, so quick bursts are not lost."""
import socket, os, queue, threading, struct
T = os.environ.get('LOGTIME')
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 23); s.bind('/dev/socket/logdw'); os.chmod('/dev/socket/logdw', 0o666)
q = queue.SimpleQueue()
def write():
    f = open('/tmp/log', 'w', buffering=1)
    while True:
        b = q.get()
        if b[0] in (2, 5, 7): continue
        tag, _, msg = b[12:].partition(b'\0'); f.write(f"{'??VDIWEF'[min(b[11], 8)] if b[11] < 9 else '?'} {tag.decode(errors='replace')}: {msg.rstrip(bytes(1)).decode(errors='replace').rstrip()}{(' ~%d t%d' % ((struct.unpack_from('<I', b, 3)[0] % 1000) * 1000 + struct.unpack_from('<I', b, 7)[0] // 1000000, struct.unpack_from('<H', b, 1)[0])) if T else ''}\n")
threading.Thread(target=write, daemon=True).start()
while True: q.put(s.recv(8192))
