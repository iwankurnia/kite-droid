"""The largest unnamed private areas of a process: address, size, resident, rights."""
import re, sys
r = []; cur = None
for l in open(f'/proc/{sys.argv[1]}/smaps'):
    m = re.match(r'^([0-9a-f]+)-([0-9a-f]+) (\S+) \S+ \S+ \S+\s*(.*)', l)
    if m: cur = [int(m[1], 16), int(m[2], 16), m[3], m[4], 0]; r.append(cur)
    elif l.startswith('Private_Dirty:'): cur[4] = int(l.split()[1])
a = [x for x in r if not x[3]]; low = sum(x[4] for x in a if x[0] < 1 << 32); print(f"unnamed: {sum(x[4] for x in a)//1024} MB, below 4 GB (Java heap): {low//1024} MB, areas: {len(a)}")
for s, e, p, n, d in sorted(a, key=lambda x: -x[4])[:14]: print(f"  {d/1024:6.1f} of {(e-s)/1048576:7.1f} MB  {p}  {s:x}")
