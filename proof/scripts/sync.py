"""sync.py KEY SECS [X Y]: how far apart flash and beep are, from the pixels handed to the desktop and the samples reaching the silent speaker"""
import sys, os, time, struct, subprocess, threading, statistics
key, secs = sys.argv[1], float(sys.argv[2]); X, Y = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (20, 351); base = os.getcwd(); sys.path.insert(0, base + '/scripts'); from board import Board, SIZE
rec = subprocess.Popen(['docker', 'exec', 'anproof-pw', 'timeout', str(secs + 1), 'pw-record', '-P', '{ stream.capture.sink = true }', '--latency', '256', '--target', 'silent-speaker', '--format', 's16', '--rate', '48000', '--channels', '1', '--raw', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
got = []; data = bytearray()
def hear():
    while True:
        b = os.read(rec.stdout.fileno(), 65536)
        if not b: return
        data.extend(b); got.append((time.monotonic(), len(data) // 2))
threading.Thread(target=hear, daemon=True).start()
f = f'{base}/out/{key}/win-a' if '/' in key else f'{base}/out/s/{key}/win-a'; end = time.monotonic() + secs; B = None; was = 0; flash = []
while time.monotonic() < end:
    if B is None:
        if os.path.exists(f) and os.path.getsize(f) > 4096: B = Board(f)
        else: time.sleep(.02); continue
    n, = struct.unpack_from('<I', B.m, 16); v = 0
    for i in range(min(n, 12)):
        k, x, y, w, h, dim = struct.unpack_from('<6i', B.m, 32 + i * 24); at = 4096 + k * SIZE; q, _, pw, ph = struct.unpack_from('<4I', B.m, at)
        if pw and 0 <= X - x < pw and 0 <= Y - y < ph:
            p = B.m[at + 32 + ((Y - y) * pw + X - x) * 4:][:4] if False else bytes(B.m[at + 32 + ((Y - y) * pw + X - x) * 4: at + 36 + ((Y - y) * pw + X - x) * 4])
            if p[3] > 200: v = 1 if min(p[:3]) > 140 else 0
    if v and not was: flash.append(time.monotonic())
    was = v; time.sleep(.001)
rec.wait(); s = struct.unpack('<%dh' % (len(data) // 2), bytes(data[:len(data) // 2 * 2])); t0 = min(t - n / 48000 for t, n in got) if got else 0
beep = []; quiet = 9999
for i, a in enumerate(s):
    if abs(a) > 300:
        if quiet > 2400: beep.append(t0 + i / 48000)
        quiet = 0
    else: quiet += 1
d = [(min(beep, key=lambda b: abs(b - t)) - t) * 1000 for t in flash if beep]; d = [x for x in d if abs(x) < 450]
print(f'{key}: {len(flash)} flashes, {len(beep)} beeps; beep after flash, in ms:', ' '.join(f'{x:+.0f}' for x in d), f'| middle {statistics.median(d):+.0f}, spread {max(d) - min(d):.0f}' if d else '')
