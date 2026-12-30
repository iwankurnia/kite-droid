"""heard.py FILE [HZ]: what the silent speaker got: length, tone, holes; 16 bit, 2 channels, 48000"""
import struct, sys
d = open(sys.argv[1], 'rb').read(); s = struct.unpack('<%dh' % (len(d) // 2), d[:len(d) // 2 * 2]); l, r = s[::2], s[1::2]; on = [i for i in range(len(l)) if abs(l[i]) > 200]
if not on: print('heard: silence,', len(l), 'frames'); sys.exit()
a, b = on[0], on[-1]; x = l[a:b + 1]; y = r[a:b + 1]; T = max(1, b - a) / 48000; z = lambda q: sum(1 for i in range(1, len(q)) if q[i - 1] < 0 <= q[i]) / T; run = holes = 0
for v in x:
    if abs(v) < 40: run += 1
    else: holes += run > 100; run = 0
print(f'heard: {T:.2f} s, {z(x):.0f} Hz left, {z(y):.0f} Hz right, loudest {max(x)}, {holes} holes')
