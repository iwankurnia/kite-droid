import os, subprocess, sys; sys.path.insert(0, 'scripts'); from board import Board
o = os.path.abspath('out/many'); subprocess.run(['rm', '-rf', o]); os.makedirs(o); b = f'-v {os.path.abspath("over/public.libraries.txt")}:/system/etc/public.libraries.txt:ro'; B = []
for n, a in enumerate(sys.argv[1:], 1): os.mkfifo(f'{o}/in-{n}'); open(f'{o}/win-{n}', 'wb').close(); B.append(Board(f'{o}/win-{n}')); i = a.split('=')[0]; b += f' -v {os.path.realpath(f"apps/{i}/base.apk")}:/data/app/{i}/base.apk:ro'
r = subprocess.run(['./scripts/box.sh', 'bash', '/s/many.sh'] + sys.argv[1:], env=dict(os.environ, OUT=o, BOX=b, GPU='1'), capture_output=True, text=True); print(r.stdout[-1500:], r.stderr[-300:])
for n, x in enumerate(B, 1): x.save(f'{o}/{n}.png')
