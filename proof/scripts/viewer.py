"""A viewer of ScreenStream: follows its page to the picture stream and takes pictures for three seconds."""
import re, sys, time, urllib.request as u
b = f'http://{sys.argv[1]}:8080'
h = u.urlopen(b + '/', timeout=4).read().decode(); open('/out/page.html', 'w').write(h); print('page', len(h), re.findall(r'["\'(/][\w./-]*(?:mjpeg|jpeg|stream)[\w./-]*', h)[:12])
for p in sys.argv[2:]:
    try: r = u.urlopen(b + p, timeout=4)
    except Exception as e: print(p, e); continue
    t = r.headers.get('Content-Type', ''); print(p, t)
    if 'multipart' not in t: continue
    d = b''; end = time.time() + 3
    while time.time() < end: d += r.read1(65536)
    j = [m.start() for m in re.finditer(b'\xff\xd8\xff', d)]; print('pictures in 3 s:', len(j), 'bytes', len(d)); a = d[j[-2]:j[-1]]; open('/out/stream.jpg', 'wb').write(a); break
