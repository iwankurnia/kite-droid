#!/bin/bash
bash scripts/native.sh 2>&1 | grep -E 'error' | head; KEYS=${1:-Lrt} bash scripts/lab.sh "800 tap 300,100;1900 shot 1;2000 quit" 1 | grep -E 'error: |!!'; python3 - <<'P'
b=[];o=[]
for l in open('out/o-demo',errors='replace'):
    if l.startswith('gl '):
        b.append(l[3:].strip())
        if l.startswith('gl show'):
            if '600x' not in l: o.append(b)
            b=[]
print(len(o))
for x in o[:3]: print(' | '.join(x)); print()
P
