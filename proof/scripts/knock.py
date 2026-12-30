"""knock.py SOCKET JSON...: ask the door by hand, as an app would"""
import array, json, socket, sys, os
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(float(os.environ.get('T', 20)))
for i, q in enumerate(sys.argv[2:]):
    s.sendall(json.dumps({**json.loads(q), 'id': i + 1}).encode() + b'\n'); d, a, _, _ = s.recvmsg(65536, socket.CMSG_SPACE(16)); f = array.array('i')
    for _, _, x in a: f.frombytes(x)
    print(d.decode().strip()[:600], [os.readlink(f'/proc/self/fd/{x}') for x in f])
