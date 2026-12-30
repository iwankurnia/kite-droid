"""get.py ID... : download picked F-Droid packages into apps/ID/base.apk, checked against the list's sha256. ARM:ID takes the newest arm64 version."""
import json, sys, hashlib, os, subprocess, concurrent.futures as f
P = json.load(open('dl/fdroid/index-v2.json'))['packages']
def one(a):
    arm = a.startswith('ARM:'); k = a[4:] if arm else a; c = []
    for q in P[k]['versions'].values():
        n = q['manifest'].get('nativecode') or []
        if ('arm64-v8a' in n) if arm else (not n or 'x86_64' in n): c.append((q['manifest']['versionCode'], q['file']['name'], q['file']['sha256'], q['file']['size']))
    c = max(c); d = 'apps/' + ('arm.' if arm else '') + k; os.makedirs(d, exist_ok=True); t = d + '/base.apk'
    if not os.path.exists(t): subprocess.run(['curl', '-fsSL', '-m', '100', '-o', t, 'https://f-droid.org/repo' + c[1]], check=True)
    h = hashlib.sha256(open(t, 'rb').read()).hexdigest(); return f"{a}: {c[3] / 1e6:.0f} MB, checksum {'right' if h == c[2] else 'WRONG'}"
with f.ThreadPoolExecutor(4) as e:
    for r in [e.submit(one, a) for a in sys.argv[1:]]:
        try: print(r.result(), flush=True)
        except Exception as x: print('failed', x)
