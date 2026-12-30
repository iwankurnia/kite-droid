"""Turn "crash N: lib+offset" lines on stdin into function names."""
import subprocess, re, sys
for l in sys.stdin:
    m = re.match(r'crash (-?\d+): (\S+)\+(\w+)', l)
    if not m: print(l.rstrip()); continue
    f = next((x for x in subprocess.run(['find', 'work/img/system/lib64', 'work/apex', 'gl/lib', 'work/data', '-maxdepth', '5', '-name', m[2]], capture_output=True, text=True).stdout.split('\n') if x), None)
    if not f or f.endswith('.oat'): print(m[1], m[2], m[3]); continue
    a = int(m[3], 16); v = subprocess.run(['readelf', '-lW', f], capture_output=True, text=True).stdout
    for p in re.findall(r'LOAD\s+0x(\w+) 0x(\w+) 0x\w+ 0x(\w+)', v):
        o, va, s = (int(x, 16) for x in p)
        if o <= a < o + s: a = a - o + va; break
    syms = [(int(y.split()[0], 16), y.split()[2]) for y in subprocess.run(['nm', '-D', '--defined-only', f], capture_output=True, text=True).stdout.split('\n') if len(y.split()) == 3]
    b = max((x for x in syms if x[0] <= a), default=(0, '?')); print(m[1], m[2], b[1][:100], hex(a - b[0]))
