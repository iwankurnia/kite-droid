"""where.py FILE WORD: threads whose stack names WORD, with function names"""
import re, sys, subprocess
b = []
for l in open(sys.argv[1]):
    if l.startswith('crash in'): b.append([l.strip()])
    elif b: b[-1].append(l.strip())
for x in b:
    if re.search(sys.argv[2], '\n'.join(x), re.I): print(x[0]); print('   ' + ' | '.join(re.sub(r'^-?\d+ ', '', y) for y in subprocess.run(['python3', 'scripts/sym.py'], input='\n'.join(x[1:14]), capture_output=True, text=True).stdout.strip().split('\n')))
