"""Write Android's system properties as one property area file (the old single-file layout, which bionic still reads)."""
import struct, sys, os
props = {}
for f in ('/system/build.prop', '/system/product/etc/build.prop', '/system/system_ext/etc/build.prop'):
    if os.path.exists(f):
        for l in open(f, errors='replace'):
            l = l.strip()
            if l and l[0] != '#' and '=' in l: k, v = l.split('=', 1); props[k] = v
props.update({'ro.product.cpu.abilist': 'x86_64', 'ro.product.cpu.abilist64': 'x86_64', 'ro.product.cpu.abilist32': '', 'ro.product.cpu.abi': 'x86_64',
  'ro.build.fingerprint': 'kiteos/proof/proof:17/test', 'ro.product.name': 'proof', 'ro.product.device': 'proof', 'ro.product.brand': 'kiteos', 'ro.product.model': 'KiteOS proof', 'ro.product.manufacturer': 'kiteos',
  'ro.hardware': 'proof', 'ro.zygote': 'zygote64', 'ro.debuggable': '0', 'ro.sf.lcd_density': '160', 'dalvik.vm.gctype': 'CMC', 'dalvik.vm.heapsize': '128m', 'dalvik.vm.heapstartsize': '2m', 'dalvik.vm.heapgrowthlimit': '128m', 'dalvik.vm.usejit': 'true', 'debug.hwui.renderer': 'skiagl', 'persist.sys.locale': 'en-GB', 'sys.use_memfd': 'true', 'servicemanager.ready': 'true', 'debug.choreographer.vsync': 'false', 'ro.vendor.api_level': '202604', 'ro.board.api_level': '202604'})
props.update(a.split('=', 1) for a in sys.argv[2:])
data = bytearray(20 + 92)
def alloc(b):
    o = len(data); data.extend(b + bytes(-len(b) % 4)); return o
def get(o): return struct.unpack_from('<I', data, o)[0]
def node(at, name):
    """Find or add NAME in the binary tree whose link is at AT; shorter names sort first."""
    while get(at):
        o = get(at); n = get(o); have = bytes(data[o + 20:o + 20 + n]); a, b = (len(name), name), (n, have)
        if a == b: return o
        at = o + (8 if a < b else 12)
    o = alloc(struct.pack('<5I', len(name), 0, 0, 0, 0) + name + b'\0'); struct.pack_into('<I', data, at, o); return o
for k, v in props.items():
    v = v.encode()[:91]; cur = 0
    for part in k.encode().split(b'.'): cur = node(cur + 16, part)
    struct.pack_into('<I', data, cur + 4, alloc(struct.pack('<I', len(v) << 24) + v.ljust(92, b'\0') + k.encode() + b'\0'))
size = 256 * 1024; assert len(data) < size - 128
fd = os.open(sys.argv[1], os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o444)
os.write(fd, struct.pack('<4I', len(data), 0, 0x504f5250, 0xfc6ed0ab) + bytes(112) + bytes(data).ljust(size - 128, b'\0')); os.close(fd); print(len(props), 'properties')
