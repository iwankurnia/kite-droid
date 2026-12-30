"""Android's boot class path from its own lists, in the order of derive_classpath: platform first, then the modules by name (the runtime's own come before all)."""
import glob, re, sys
def jars(f): return [m.decode() for m in re.findall(rb'/[\x21-\x7e]+?\.jar', open(f, 'rb').read())]
a = sys.argv[1] if len(sys.argv) > 1 else ''
fs = [f'{a}/apex/com.android.art/etc/classpaths/bootclasspath.pb', f'{a}/system/etc/classpaths/bootclasspath.pb'] + sorted(glob.glob(f'{a}/apex/*/etc/classpaths/bootclasspath.pb'))
seen = []
for f in fs:
    for j in jars(f):
        j = j.replace('//', '/')
        if j not in seen: seen.append(j)
import os
keep = os.environ.get('KEEP')
print(':'.join(j for i, j in enumerate(seen) if keep is None or i < 14 or re.search(keep, j)))
