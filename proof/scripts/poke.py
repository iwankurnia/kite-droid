"""poke.py PID NAME [SYSCALL]: make a thread report where it is (with CRASH=1), at once or inside a given system call"""
import sys, os, ctypes, time
p = sys.argv[1]; c = ctypes.CDLL(None)
for t in os.listdir(f'/proc/{p}/task'):
    if open(f'/proc/{p}/task/{t}/comm').read().strip() == sys.argv[2] or sys.argv[2] == 'main' and t == p:
        e = time.time() + 3; f = f'/proc/{p}/task/{t}/syscall'
        hits = []
        while len(sys.argv) > 3 and time.time() < e:
            if open(f).read().startswith(sys.argv[3] + ' '):
                hits = [h for h in hits if time.time() - h < .2] + [time.time()]
                if len(hits) > 4 and hits[-1] - hits[0] > .05: break
        c.syscall(234, int(p), int(t), 11); break
