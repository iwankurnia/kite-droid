"""code.py CLASS METHOD [LINES]: Android's own code for a media method, the calls and constants only"""
import re, sys
c, n = sys.argv[1], sys.argv[2]; k = int(sys.argv[3]) if len(sys.argv) > 3 else 40; t = open('out/media.txt', errors='replace').read()
for m in re.finditer(r'\|\[\w+\] android\.media\.' + re.escape(c) + r'\.' + re.escape(n) + r':(.*?)\n(.*?)\n\s+catches', t, re.S):
    L = [l.split('|', 1)[-1][6:170] for l in m[2].split('\n') if '|' in l]; L = [l for l in L if not re.match(r'(move|nop|goto|return-void)', l)]; print('==', c, n, m[1], len(L)); print('\n'.join(L[:k]))
