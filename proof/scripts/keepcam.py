"""Watches the made-up camera all the time, because that one (unlike a real one) stops when the last viewer leaves."""
import ctypes, time
kr = ctypes.CDLL('/out/remote/libkite_remote.so'); kv = ctypes.CDLL('/out/remote/libkite_view.so'); kv.kv_open.restype = ctypes.c_void_p; kv.kv_open.argtypes = [ctypes.c_int, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.c_int]; n = ctypes.c_int()
while True:
    v = kv.kv_open(kr.kr_camera(b'keeper', ctypes.byref(n)), -1, 1280, 720, 30); s = 0
    while v and (s := kv.kv_next(ctypes.c_void_p(v), s, 1000)) >= 0: pass
    time.sleep(.3)
