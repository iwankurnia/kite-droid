"""busy.py PID: which threads used the processor in one second"""
import sys, os, time
p = sys.argv[1]; r = lambda: {t: (open(f'/proc/{p}/task/{t}/comm').read().strip(), sum(map(int, open(f'/proc/{p}/task/{t}/stat').read().rsplit(')', 1)[1].split()[11:13])), int([l for l in open(f'/proc/{p}/task/{t}/status') if l.startswith('voluntary')][0].split()[1])) for t in os.listdir(f'/proc/{p}/task')}
a = r(); time.sleep(1); b = r()
for t in sorted(b, key=lambda t: -(b[t][1] - a.get(t, ('', 0, 0))[1])):
    d = b[t][1] - a.get(t, ('', 0, 0))[1]; w = b[t][2] - a.get(t, ('', 0, 0))[2]
    if d or w > 2: print(f'thread {b[t][0]}: {d}/100 s, {w} wake-ups, at', open(f'/proc/{p}/task/{t}/syscall').read().split()[:3])
import collections; c = collections.Counter(); t = max(b, key=lambda t: b[t][1] - a.get(t, ('', 0, 0))[1]); e = time.time() + 1
while time.time() < e: c[' '.join(open(f'/proc/{p}/task/{t}/syscall').read().split()[:6])] += 1
print('busiest', b[t][0], c.most_common(5)); print([(f, os.readlink(f'/proc/{p}/fd/{f}')) for f in os.listdir(f'/proc/{p}/fd') if 'eventfd' in os.readlink(f'/proc/{p}/fd/{f}') or 'poll' in os.readlink(f'/proc/{p}/fd/{f}')])
