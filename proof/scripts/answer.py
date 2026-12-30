"""answer.py ANSWER...: plays the person on the private desktop. Waits for each question at the door, takes a picture, answers it.
path:/A/FILE  paths:NAME NAME (several, in the folder first named)  cancel  allow  deny  share:N  wait"""
import os, re, subprocess, sys, time
env = dict(os.environ, DISPLAY=':7'); L = '/out/desk/door.log'; at = os.path.getsize(L); n = 0; shots = os.environ.get('SHOT', 'q')
x = lambda *a: subprocess.run(['xdotool', *a], env=env, stderr=subprocess.DEVNULL); key = lambda k: (x('key', k), time.sleep(.12))
def click(a, b): x('mousemove', str(a), str(b)); time.sleep(.06); x('mousedown', '1'); time.sleep(.04); x('mouseup', '1'); time.sleep(.15)
def say(v): x('type', v[0]); time.sleep(.45); x('type', '--delay', '12', v[1:]); time.sleep(.4)
def ask():
    global at; end = time.time() + 25
    while time.time() < end:
        with open(L) as f: f.seek(at); t = f.read()
        m = re.search(r'asks \{"do":"(pick|permission|screen)".*\n', t)
        if m: at += m.end(); return m[1]
        time.sleep(.05)
    sys.exit('no question came')
for a in sys.argv[1:]:
    what = ask(); time.sleep(float(os.environ.get('LOOK', 1.0))); n += 1; subprocess.run(['grim', f'/out/desk/{shots}{n}.png']); k, _, v = a.partition(':'); x('mousemove', '640', '20')
    if k == 'readonly': click(56, 777); say(v); subprocess.run(['grim', f'/out/desk/{shots}{n}b.png']); key('Return')
    elif k == 'root': click(98, 107); time.sleep(.4); click(1195, 23); time.sleep(1.2); subprocess.run(['grim', f'/out/desk/{shots}{n}c.png']); say(v); subprocess.run(['grim', f'/out/desk/{shots}{n}b.png']); key('Return')      # first a folder that cannot be written to
    elif k == 'name': say(v); subprocess.run(['grim', f'/out/desk/{shots}{n}b.png']); key('Return')
    elif k == 'path': say(v); subprocess.run(['grim', f'/out/desk/{shots}{n}b.png']); key('Return')
    elif k == 'folder': click(98, 107); time.sleep(.4); click(400, int(v)); time.sleep(.2); subprocess.run(['grim', f'/out/desk/{shots}{n}b.png']); click(1195, 23)          # Home, the row at height V, Select
    elif k == 'several': click(98, 107); time.sleep(.4); click(400, int(v)); x('click', '--repeat', '2', '--delay', '60', '1'); time.sleep(.5); click(400, 132); key('ctrl+a'); time.sleep(.2); subprocess.run(['grim', f'/out/desk/{shots}{n}b.png']); click(1195, 23)
    elif k == 'cancel': key('Escape')
    elif k in ('allow', 'deny') and os.environ.get('CHIP'): subprocess.run(['wtype', '-s', '700', *(['-k', 'Tab', '-s', '150'] if k == 'allow' else []), '-k', 'Return'])      # the keyboard has to be there a moment before the card notices it
    elif k == 'allow': key('Tab'); key('Return')
    elif k == 'deny': key('Return')
    elif k == 'key': [key(z) for z in v.split()]
    print('answered', what, a, flush=True)
