"""Test driver: send debug commands to a running `cat.pyw --debug` and capture crops around the cat.
usage: drive.py LOG OUT.png "cmd:delay:shots:interval" ...
"""
import sys, time, os, re
from PIL import ImageGrab, Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG, OUT = sys.argv[1], sys.argv[2]
CMD = os.path.join(HERE, 'debug_cmd.txt')


def send(c):
    with open(CMD, 'w') as f:
        f.write(c)
    for _ in range(40):
        if not os.path.exists(CMD):
            return
        time.sleep(0.05)


def cat_pos():
    send('state')
    time.sleep(0.1)
    lines = [l for l in open(LOG, encoding='utf-8', errors='ignore') if ' state ' in l]
    m = re.search(r'state ([\d.\-]+) ([\d.\-]+)', lines[-1])
    return float(m.group(1)), float(m.group(2)), lines[-1].strip()[11:140]


tiles = []
for spec in sys.argv[3:]:
    cmd, delay, shots, interval = spec.split(':')
    if cmd != '-':
        send(cmd)
    time.sleep(float(delay))
    for i in range(int(shots)):
        x, y, info = cat_pos()
        im = ImageGrab.grab(all_screens=True)
        box = (int(x - 260), int(y - 380), int(x + 260), int(y + 60))
        crop = im.crop(box)
        d = ImageDraw.Draw(crop)
        d.rectangle([0, 0, 520, 16], fill=(0, 0, 0))
        d.text((3, 2), f'{cmd} #{i} {info[:80]}', fill=(255, 255, 0))
        tiles.append(crop)
        time.sleep(float(interval))

cols = 4
rows = (len(tiles) + cols - 1) // cols
sheet = Image.new('RGB', (cols * 520, rows * 440), (0, 0, 0))
for k, t in enumerate(tiles):
    sheet.paste(t, ((k % cols) * 520, (k // cols) * 440))
sheet.save(OUT)
print('saved', len(tiles))
