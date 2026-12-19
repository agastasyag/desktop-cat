"""Burst-capture a strip around the cat right after a debug command, to inspect transitions.
usage: rapid.py LOG OUT.png CMD WAIT FRAMES [width]
"""
import sys, time, os, re
from PIL import ImageGrab, Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG, OUT, CMD, WAIT, N = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), int(sys.argv[5])
W = int(sys.argv[6]) if len(sys.argv) > 6 else 360
f = os.path.join(HERE, 'debug_cmd.txt')


def send(c):
    open(f, 'w').write(c)
    for _ in range(40):
        if not os.path.exists(f):
            return
        time.sleep(0.03)


send('state'); time.sleep(0.15)
l = [x for x in open(LOG, encoding='utf-8', errors='ignore') if ' state ' in x][-1]
m = re.search(r'state ([\d.\-]+) ([\d.\-]+)', l)
x, y = float(m.group(1)), float(m.group(2))
if CMD != '-':
    send(CMD)
time.sleep(WAIT)
box = (int(x - W / 2), int(y - 170), int(x + W / 2), int(y + 8))
frames, ts = [], []
t0 = time.perf_counter()
for i in range(N):
    frames.append(ImageGrab.grab(bbox=box, all_screens=True))
    ts.append(time.perf_counter() - t0)
cols = 6
fw, fh = frames[0].size
sheet = Image.new('RGB', (cols * fw, ((N + cols - 1) // cols) * fh))
for i, (im, t) in enumerate(zip(frames, ts)):
    d = ImageDraw.Draw(im)
    d.text((3, 3), f'{t*1000:.0f}ms', fill=(255, 255, 0))
    sheet.paste(im, ((i % cols) * fw, (i // cols) * fh))
sheet.save(OUT)
print(N, 'frames in', f'{ts[-1]:.2f}s')
