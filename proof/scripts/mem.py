"""Memory of one process in MB, by group. Usage: mem.py PID"""
import re, sys, collections
pid = sys.argv[1]; tot = collections.Counter(); g = collections.defaultdict(collections.Counter); name = ''
def group(n):
    if re.search(r'\.(jar|apk|zip)$', n): return 'app code files (jar/apk)'
    if n.endswith('.so') or 'linker64' in n or 'app_process' in n: return 'native libraries'
    if re.search(r'\.(art|oat|vdex|odex)\]?$', n): return 'preloaded image'
    if re.search(r'\.(ttf|ttc|otf)$', n): return 'fonts'
    if 'dalvik-main' in n or 'dalvik-large' in n or 'dalvik-non' in n or 'dalvik-zygote' in n: return 'Java heap'
    if 'jit' in n: return 'JIT'
    if 'scudo' in n or n == '[heap]' or 'malloc' in n: return 'native heap'
    if 'dalvik' in n: return 'runtime bookkeeping'
    if n == '': return 'unnamed'
    return 'other: ' + re.sub(r'\d+', '#', n)[-34:]
for l in open(f'/proc/{pid}/smaps'):
    if re.match(r'^[0-9a-f]+-[0-9a-f]+ ', l): p = l.split(None, 5); name = p[5].strip() if len(p) > 5 else ''
    else:
        k, v = l.split(':', 1)
        if k in ('Rss', 'Pss', 'Private_Dirty', 'Private_Clean', 'Swap'): n = int(v.split()[0]); tot[k] += n; g[group(name)][k] += n
print('  '.join(f'{k} {v/1024:.1f}' for k, v in tot.items())); print('   Pss  own-dirty')
for k, v in sorted(g.items(), key=lambda x: -x[1]['Pss'])[:14]: print(f"{v['Pss']/1024:6.1f} {v['Private_Dirty']/1024:7.1f}  {k}")
