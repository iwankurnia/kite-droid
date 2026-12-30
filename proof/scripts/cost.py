"""Inside an app's box: memory share and own memory, then processor use over SECONDS."""
import os, sys, time
p = [d for d in os.listdir('/proc') if d.isdigit() and d != str(os.getpid())]
p = max(p, key=lambda d: int((open(f'/proc/{d}/statm').read().split() or [0, 0])[1])); s = float(sys.argv[1])
def cpu(): f = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split(); return int(f[11]) + int(f[12])
a = cpu(); t = time.time(); time.sleep(s); b = cpu(); u = time.time() - t
d = {l.split(':')[0]: int(l.split()[1]) for l in open(f'/proc/{p}/smaps_rollup') if l.split()[1].isdigit()}
print(f"share {d['Pss']/1024:.0f} MB, own {(d['Private_Dirty']+d['Private_Clean'])/1024:.0f} MB, {(b-a)/u:.1f} % of one core, {len(os.listdir(f'/proc/{p}/task'))} threads")
import collections
def each(): return {t: (open(f'/proc/{p}/task/{t}/comm').read().strip(), sum(map(int, open(f'/proc/{p}/task/{t}/stat').read().rsplit(')', 1)[1].split()[11:13]))) for t in os.listdir(f'/proc/{p}/task')}
if len(sys.argv) > 2:
    a = each(); time.sleep(s); b = each(); c = collections.Counter()
    for t in b: c[b[t][0]] += b[t][1] - a.get(t, ('', 0))[1]
    print('  '.join(f'{k} {v/s:.0f}%' for k, v in c.most_common(9) if v))
