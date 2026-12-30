"""load.py NAME SECS: processor use and frames of the busiest process whose name holds NAME, each second, from outside"""
import os, sys, time
name, secs = sys.argv[1], int(sys.argv[2]); last = {}
def now():
    r = {}
    for p in os.listdir('/proc'):
        if p.isdigit():
            try:
                c = open(f'/proc/{p}/comm').read().strip()
                if name in c: f = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split(); r[p] = int(f[11]) + int(f[12])
            except OSError: pass
    return r
for i in range(secs):
    a = now(); print(i, {p: f'{a[p] - last[p]}%' for p in a if p in last}, flush=True); last = a; time.sleep(1)
