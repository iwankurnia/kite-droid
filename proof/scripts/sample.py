"""sample.py PID NAME N: with CRASH=2, a thread reports its place N times and goes on"""
import sys, os, ctypes, time
p = sys.argv[1]; c = ctypes.CDLL(None)
if sys.argv[2] == '*':
    for t in sorted(os.listdir(f'/proc/{p}/task'), key=int): print('thread', t, open(f'/proc/{p}/task/{t}/comm').read().strip()); c.syscall(234, int(p), int(t), 12); time.sleep(.03)
    sys.exit()
for t in os.listdir(f'/proc/{p}/task'):
    if open(f'/proc/{p}/task/{t}/comm').read().strip() == sys.argv[2]:
        for i in range(int(sys.argv[3])): c.syscall(234, int(p), int(t), 12); time.sleep(.31)
        break
