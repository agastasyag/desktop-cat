"""Render the README images straight from the animation frames.

usage: python tools/make_docs.py docs
Writes docs/spritesheet.png (the source sheet, small), docs/poses.png (every pose) and
looping GIFs of the walk, gallop, sleep-breathing and tail-sway cycles.
"""
import os, sys, json
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FR = os.path.join(HERE, 'assets', 'frames')
BG = (246, 239, 230)
CAT_H = 170          # on-image height of a standing cat


def load(name):
    return Image.open(os.path.join(FR, name + '.png')).convert('RGBA')


def trim(im):
    return im.crop(im.getchannel('A').point(lambda a: 255 if a > 8 else 0).getbbox())


def ref_scale(name):
    """Scale that makes this pose family match the standing cat's size in the app."""
    return CAT_H / trim(load('pounce')).height


def card(w, h):
    im = Image.new('RGBA', (w, h), BG + (255,))
    return im


def place(canvas, sprite, cx, floor_y, shadow=True):
    if shadow:
        sh = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(sh)
        w = sprite.width * 0.42
        d.ellipse([cx - w, floor_y - 7, cx + w, floor_y + 7], fill=(90, 60, 40, 60))
        canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)))
    canvas.alpha_composite(sprite, (int(cx - sprite.width / 2), int(floor_y - sprite.height)))


def scaled(name, s, crop_box=None):
    im = load(name)
    if crop_box is None:
        crop_box = im.getchannel('A').point(lambda a: 255 if a > 8 else 0).getbbox()
    im = im.crop(crop_box)
    return im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)


def union_box(names):
    boxes = [load(n).getchannel('A').point(lambda a: 255 if a > 8 else 0).getbbox() for n in names]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def gif(path, names, fps, size=(300, 230), pingpong=False):
    s = ref_scale(names[0])
    box = union_box(names)            # one crop for the whole cycle so the cat doesn't jitter
    seq = list(names) + (list(names[-2:0:-1]) if pingpong else [])
    frames = []
    for n in seq:
        c = card(*size)
        place(c, scaled(n, s, box), size[0] / 2, size[1] - 22)
        frames.append(c.convert('RGB').quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(1000 / fps), loop=0, optimize=True)
    print(path, len(frames), 'frames')


def poses(path):
    names = [('groom', 'grooming'), ('chase', 'chasing'), ('pounce', 'pouncing'), ('sleepy', 'sleepy'),
             ('scratch', 'scratching'), ('box', 'in a box'), ('purr', 'purring'), ('curious', 'curious'),
             ('beg', 'begging'), ('sleep_0', 'napping*'), ('walk_2', 'walking*'), ('run_1', 'galloping*')]
    cols, cw, ch = 6, 230, 250
    rows = (len(names) + cols - 1) // cols
    sheet = card(cols * cw, rows * ch)
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype('segoeui.ttf', 17)
    except OSError:
        font = ImageFont.load_default()
    for i, (n, label) in enumerate(names):
        cx, top = (i % cols) * cw + cw / 2, (i // cols) * ch
        im = trim(load(n))
        s = min(ref_scale(n), (cw - 30) / im.width, (ch - 60) / im.height)
        place(sheet, scaled(n, s), cx, top + ch - 45)
        tw = d.textlength(label, font=font)
        d.text((cx - tw / 2, top + ch - 34), label, fill=(110, 80, 60), font=font)
    sheet.convert('RGB').save(path, optimize=True)
    print(path)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'docs')
    os.makedirs(out, exist_ok=True)
    src = Image.open(os.path.join(HERE, 'Gemini_Generated_Image_4rc71a4rc71a4rc7.png')).convert('RGB')
    src.thumbnail((1100, 1100), Image.LANCZOS)
    src.save(os.path.join(out, 'spritesheet.png'), optimize=True)
    poses(os.path.join(out, 'poses.png'))
    gif(os.path.join(out, 'walk.gif'), [f'walk_{i}' for i in range(8)], 10)
    gif(os.path.join(out, 'run.gif'), [f'run_{i}' for i in range(6)], 14)
    gif(os.path.join(out, 'sleep.gif'), [f'sleep_{i}' for i in range(6)], 5, pingpong=True)
    gif(os.path.join(out, 'tail.gif'), [f'purr_tail_{i}' for i in range(10)], 12, pingpong=True)


if __name__ == '__main__':
    main()
