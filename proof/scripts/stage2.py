"""stage.py SCREEN ["MS shot;MS tap X,Y"]: run one of our own test screens without any window; pictures and messages in out/s/SCREEN."""
import sys, os, subprocess, time, struct, shutil, re
key, screen = sys.argv[1], sys.argv[2]; del sys.argv[1]; steps = [s.strip().split(' ', 2) for s in (sys.argv[2] if len(sys.argv) > 2 else '3000 shot').split(';')]; base = os.getcwd(); out = f'{base}/out/s/{key}'; shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
os.mkfifo(out + '/in-a'); sys.path.insert(0, base + '/scripts'); from board import Board; open(out + '/win-a', 'wb').close(); B = Board(out + '/win-a'); pipe = os.open(out + '/in-a', os.O_RDWR); last = max(int(s[0]) for s in steps)
e = {k: v for k, v in os.environ.items() if k in ('KEYS', 'CRASH', 'NET', 'PROPS', 'STACKS', 'FILMS', 'SENSES', 'MODE', 'RATE', 'SOFT', 'BUSYAT', 'WHY')}
cmd = ['./scripts/box.sh', 'env', 'WIN=a', 'W=600', 'HH=1000', 'DPI=200', f'STAY={last // 1000 + 1}', 'H=0', 'N=0', 'T=300', 'SCREEN=' + screen, 'VM=-Ximage:/data/boot/boot.art -Xnorelocate'] + [f'{k}={v}' for k, v in e.items()] + ['bash', '/s/first.sh', 'Stage']
p = subprocess.Popen(cmd, env=dict(os.environ, OUT=out, BOX=f'-v {base}/over/public.libraries.txt:/system/etc/public.libraries.txt:ro -v {base}/dl/film:/film:ro ' + os.environ.get('BOX', '')), stdout=open(out + '/run', 'w'), stderr=subprocess.STDOUT); t = time.time()
while not struct.unpack_from('<I', B.m, 0)[0] and p.poll() is None and time.time() - t < 20: time.sleep(.03)
first = time.time(); n = 0
for s in steps:
    time.sleep(max(0, first + int(s[0]) / 1000 - time.time())); a = s[2] if len(s) > 2 else ''
    if s[1] == 'tap': x, y = a.split(','); os.write(pipe, f'down {x} {y}\n'.encode()); time.sleep(.06); os.write(pipe, f'up {x} {y}\n'.encode())
    elif s[1] == 'shot': n += 1; B.save(f'{out}/{n}.png')
try: p.wait(20)
except subprocess.TimeoutExpired: p.terminate(); print('did not stop by itself')
for f in ('o', 'log', 'e'):
    if os.path.exists(f'{out}/{f}'):
        L = open(f'{out}/{f}', errors='replace').read().split('\n'); L = [l for l in L if (f == 'o' and not re.search(r'^asked|^\s+at (java|android|com\.android|sun|libcore)', l)) or (f == 'log' and re.search(r'^F (?!DEBUG|.*native: #[2-9])', l)) or (f == 'e' and re.search(r'missing:|sound:|graphics:|decoder|on the chip', l))]
        print('\n'.join(l[:260] for l in L[:12] + (['...'] if len(L) > 12 else []) + L[12:][-int(os.environ.get('L', 30)):] if l))
