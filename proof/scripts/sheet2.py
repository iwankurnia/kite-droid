from PIL import Image, ImageDraw, ImageFont
import glob
f = lambda s, b=True: ImageFont.truetype([p for p in glob.glob('/usr/share/fonts/**/*.ttf', recursive=True) if ('DejaVuSans-Bold.ttf' if b else 'DejaVuSans.ttf') in p][0], s)
S = Image.new('RGB', (1800, 1130), '#f3f4f7'); d = ImageDraw.Draw(S); o = lambda n: Image.open(f'out/r/{n}').convert('RGB')
def put(im, x, y, w, h, t, s): im = im.copy(); im.thumbnail((w, h), Image.LANCZOS); S.paste(im, (x, y + 52)); d.text((x, y), t, '#1c1e24', f(20)); d.text((x, y + 27), s, '#5b606b', f(14, False))
put(o('card.png').crop((340, 260, 940, 540)), 30, 24, 560, 270, 'KiteOS asks by name', 'Once per app, and it can be taken back')
put(o('camera.png').crop((0, 300, 600, 1000)), 30, 390, 560, 660, 'Open Camera, live picture', 'From a made-up camera')
put(o('files.png'), 620, 24, 560, 360, 'KiteOS\'s own file window', 'The app gets only what is chosen')
p = o('pick.png').crop((1280, 0, 2304, 768)); put(p, 620, 480, 560, 430, 'KiteOS\'s own screen picker', 'Two made-up screens, one is shared')
put(o('sharing.png').crop((0, 0, 600, 440)), 1210, 24, 560, 420, 'ScreenStream shares the screen', '23 pictures a second, 1 viewer')
put(o('stream.jpg'), 1210, 520, 560, 360, 'What the viewer sees', 'The moving test window, as on the screen')
S.save('result-files-camera.png')
