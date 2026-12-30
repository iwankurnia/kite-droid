#!/bin/bash
# pair.sh APP N M: two pictures of a run side by side in out/t/both.png
python3 - "$@" <<'P'
import sys
from PIL import Image
d = f'out/t/{sys.argv[1]}/'; a = [Image.open(d + f'{i}.png').convert('RGB') for i in sys.argv[2:]]; o = Image.new('RGB', (610 * len(a) - 10, 1000), 'white')
for i, p in enumerate(a): o.paste(p, (610 * i, 0))
o.resize((o.width * 6 // 10, 600)).save('out/t/both.png')
P
