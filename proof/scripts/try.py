"""try.py ID ["MS tap X,Y;MS shot;MS key CODE;MS text T"]: install once, run without a window, save pictures and one line of results in out/t/ID."""
import sys, os, subprocess, zipfile, time, mmap, struct, re, glob, shutil
if not os.path.isfile("work/hello.zip"): sys.exit("not built")
ident = sys.argv[1]; steps = [s.strip().split(' ', 2) for s in (sys.argv[2] if len(sys.argv) > 2 else '1500 shot;5000 shot').split(';')]
base = os.getcwd(); out = f'{base}/out/t/{ident}'; pkg = ident[4:] if ident.startswith('arm.') else ident; arm = ident.startswith('arm.'); env0 = dict(os.environ, OUT=out, DOOR=pkg if not os.environ.get('NODOOR') and os.path.exists(f'{base}/out/doors/{pkg}.sock') else '')
if os.path.isdir(out): shutil.rmtree(out)
os.makedirs(out); app = f'work/data/app/{ident}'; bind = f'-v {base}/over/public.libraries.txt:/system/etc/public.libraries.txt:ro -v {base}/apps/{ident}/base.apk:/data/app/{ident}/base.apk:ro ' + os.environ.get('BOX', '')
if not os.path.exists(app + '/oat/x86_64/base.odex'):
    os.makedirs(app, exist_ok=True); lib = f'work/data/app-lib/{ident}' + ('/lib/arm64' if arm else ''); os.makedirs(lib, exist_ok=True)
    with zipfile.ZipFile(f'apps/{ident}/base.apk') as z:
        for n in z.namelist():
            m = re.fullmatch(('lib/arm64-v8a/' if arm else 'lib/x86_64/') + r'([\w.+-]+\.so)', n)
            if m: open(f'{lib}/{m[1]}', 'wb').write(z.read(n))
    t = time.time(); r = subprocess.run(['./scripts/box.sh', 'env', 'ID=' + ident, 'bash', '/s/install2.sh'], env=dict(env0, BOX=bind), capture_output=True, text=True); print(ident, 'installed in %.1f s' % (time.time() - t), re.findall(r'exit \d+', r.stdout))
os.mkfifo(out + '/in-a'); sys.path.insert(0, base + '/scripts'); from board import Board; open(out + '/win-a', 'wb').close(); B = Board(out + '/win-a'); m = B.m; pipe = os.open(out + '/in-a', os.O_RDWR); W, H = 600, 1000
last = max(int(s[0]) for s in steps); e = {k: os.environ[k] for k in ('KEYS', 'TREE', 'CRASH', 'NET', 'MAIN', 'PROPS', 'POKE', 'SAMPLE', 'POKEAT', 'POKEIN', 'WAIT', 'WAITS', 'TRACE', 'WEB', 'STACKS', 'OPEN', 'PROBE', 'BUSYAT', 'RATE', 'PIPEWIRE_DEBUG') if k in os.environ}
if arm: e['PROPS'] = e.get('PROPS', '') + ' ro.dalvik.vm.native.bridge=libberberis_arm64.so ro.dalvik.vm.isa.arm64=x86_64 ro.enable.native.bridge.exec=1'
cmd = ['./scripts/box.sh', 'env', 'WIN=a', f'W={W}', f'HH={H}', 'DPI=200', f'STAY={last // 1000 + 1}', 'H=0', 'N=0', 'T=' + os.environ.get('T', '300'), 'LIBS=' + ident + ('/lib/arm64' if arm else ''), 'VM=-Ximage:/data/boot/boot.art -Xnorelocate ' + os.environ.get('VMX', '') + (' -XX:NativeBridge=libberberis_arm64.so -Xforce-nb-testing' if arm else '')] + [f'{k}={v}' for k, v in e.items()] + ['bash', '/s/first.sh', 'App', f'/data/app/{ident}/base.apk']
if os.environ.get('NET'): from dns import start; start(out + '/dnsproxyd')
p = subprocess.Popen(cmd, env=dict(env0, BOX=bind), stdout=open(out + '/run', 'w'), stderr=subprocess.STDOUT); t0 = time.time()
while not struct.unpack_from('<I', m, 0)[0] and p.poll() is None and time.time() - t0 < 25:
    time.sleep(.05); q = open(out + '/live').read() if os.path.exists(out + '/live') else ''
    if 'READY' in q and 'in a window' not in q:
        seen = globals().setdefault('seen', time.time())
        if time.time() - seen > 4: steps = []; break
first = time.time(); n = 0
def shot():
    global n; n += 1; B.save(f'{out}/{n}.png')
for s in steps:
    time.sleep(max(0, first + int(s[0]) / 1000 - time.time())); a = s[2] if len(s) > 2 else ''
    if s[1] == 'tap': x, y = a.split(','); os.write(pipe, f'down {x} {y}\n'.encode()); time.sleep(.06); os.write(pipe, f'up {x} {y}\n'.encode())
    elif s[1] == 'drag':
        x, y, Y = map(int, a.split(',')); os.write(pipe, f'down {x} {y}\n'.encode())
        for i in range(1, 13): time.sleep(.016); os.write(pipe, f'move {x} {y + (Y - y) * i // 12}\n'.encode())
        os.write(pipe, f'up {x} {Y}\n'.encode())
    elif s[1] == 'key': os.write(pipe, f'key {a} 0\n'.encode())
    elif s[1] == 'text': os.write(pipe, f'text {a}\n'.encode())
    elif s[1] == 'shot': shot()
frames = struct.unpack_from('<I', m, 0)[0]
rate = [frames]
while p.poll() is None and len(rate) < 40: time.sleep(.5); rate.append(struct.unpack_from('<I', m, 0)[0])
if os.environ.get('RATE'): print('pictures each half second', rate, 'copy %.2f ms each' % (B.copy_us() / 1000 / max(1, rate[-1])))
try: p.wait(25)
except subprocess.TimeoutExpired: p.terminate(); print('did not stop by itself')
o = open(out + '/o').read() if os.path.exists(out + '/o') else ''; r = open(out + '/after').read() if os.path.exists(out + '/after') else ''
win = re.findall(r'^(\d+) ms +in a window', o, re.M); mem = re.findall(r'^Rss.*Pss +([\d.]+).*Private_Dirty +([\d.]+)', r, re.M); idle = re.findall(r'idle: (\d+)', r); bad = re.findall(r'^(?:!! |Caused by: )?((?:[a-z]\w*\.)+[A-Z]\w*(?:Exception|Error)[^\n]{0,150})', o, re.M); fatal = re.findall(r'Fatal signal \d+ \(\w+\)', open(out + '/log').read()) if os.path.exists(out + '/log') else []
print(f"{ident}: window after {win[0] if win else '-'} ms, {frames} pictures, memory {mem[-1][0] if mem else '-'} MB own {mem[-1][1] if mem else '-'}, idle {idle[-1] if idle else '-'}/200, {len(bad)} errors {fatal[:1]}", flush=True)
for b in list(dict.fromkeys(bad))[:4]: print('    ', b[:200])
