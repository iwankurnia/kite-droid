"""viewtest.py: the camera library by itself, without Android."""
import ctypes, sys, time
kr = ctypes.CDLL('/out/remote/libkite_remote.so'); n = ctypes.c_int(); fd = kr.kr_camera(b'test', ctypes.byref(n)); print('connection', fd, 'cameras', n.value)
kv = ctypes.CDLL('/s/../gl/lib/libkite_view.so' if len(sys.argv) < 2 else sys.argv[1]); kv.kv_open.restype = ctypes.c_void_p; kv.kv_open.argtypes = [ctypes.c_int, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.c_int]
W, H = map(int, sys.argv[2:4] or (1280, 720)); v = kv.kv_open(fd, -1, W, H, 30); print('open', bool(v))
if v:
    kv.kv_about.restype = ctypes.c_int64; s = 0
    for i in range(5): s = kv.kv_next(ctypes.c_void_p(v), s, 1000); print('picture', s, end=' ')
    print([kv.kv_about(ctypes.c_void_p(v), i) for i in range(5)]); b = ctypes.create_string_buffer(640 * 480 * 4); print('copy', kv.kv_copy(ctypes.c_void_p(v), b, 640, 480, 1))
    from PIL import Image; Image.frombuffer('RGBA', (640, 480), b, 'raw', 'RGBA', 0, 1).convert('RGB').save('/out/desk/view.png'); kv.kv_close(ctypes.c_void_p(v))
