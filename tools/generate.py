"""Generate extra animation frames from the extracted poses.

Creates:
  *_blink.png        closed-eye versions of the open-eyed poses
  sleep_0..N.png     a lying-down sleeping cat (purr head on a drawn loaf body), breathing frames
  walk_0..7.png      four-legged walk cycle warped from the pounce pose
  run_0..5.png       gallop cycle warped from the chase pose
  <pose>_tail_0..N   tail sway cycles for the sitting poses
  icon.png           tray icon (cat head)
"""
import os, sys, math, json
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFilter

RAW = sys.argv[1]
OUT = sys.argv[2]
os.makedirs(OUT, exist_ok=True)

FUR = (245, 189, 103)
STRIPE = (215, 140, 70)
CREAM = (255, 240, 211)
LINE = (93, 46, 24)
PINK = (240, 160, 150)


def load(name):
    return np.array(Image.open(os.path.join(RAW, name + '.png')).convert('RGBA'))


def save(arr, name):
    Image.fromarray(arr.astype(np.uint8)).save(os.path.join(OUT, name + '.png'))


# ---------------------------------------------------------------- eyes / blink
def find_eyes(rgba):
    dark = ((rgba[..., :3].max(-1) < 120) & (rgba[..., 3] > 200)).astype(np.uint8)
    k, lab, st, _ = cv2.connectedComponentsWithStats(dark, 8)
    eyes = []
    for i in range(1, k):
        x, y, w, h, ar = st[i]
        if 250 < ar < 6000 and 0.6 < w / h < 1.6 and ar / (w * h) > 0.5:
            eyes.append((x, y, w, h))
    return sorted(eyes)


def close_eyes(rgba, style='blink'):
    out = rgba.copy()
    rgb = np.ascontiguousarray(out[..., :3])
    mask = np.zeros(rgba.shape[:2], np.uint8)
    eyes = find_eyes(rgba)
    for (x, y, w, h) in eyes:
        cx, cy = x + w / 2, y + h / 2
        cv2.ellipse(mask, (int(cx), int(cy)), (int(w * 0.72), int(h * 0.68)), 0, 0, 360, 255, -1)
    filled = cv2.inpaint(rgb, mask, 9, cv2.INPAINT_TELEA)
    # soften the inpainted patch a little so it reads as flat fur
    blur = cv2.GaussianBlur(filled, (0, 0), 3)
    m3 = (cv2.GaussianBlur(mask, (0, 0), 2) / 255.0)[..., None]
    rgb2 = filled * (1 - m3) + blur * m3
    out[..., :3] = rgb2.astype(np.uint8)
    # draw closed-eye arcs, supersampled
    S = 4
    H, W = rgba.shape[:2]
    layer = Image.new('RGBA', (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for (x, y, w, h) in eyes:
        cx, cy = x + w / 2, y + h / 2
        ew = w * 0.62
        lw = max(4, int(w * 0.13))
        if style == 'blink':      # relaxed closed eye: gentle downward arc
            box = [(cx - ew) * S, (cy - h * 0.55) * S, (cx + ew) * S, (cy + h * 0.30) * S]
            d.arc(box, 20, 160, fill=LINE + (255,), width=lw * S)
        else:                      # happy squint ^ ^
            box = [(cx - ew) * S, (cy - h * 0.15) * S, (cx + ew) * S, (cy + h * 0.75) * S]
            d.arc(box, 200, 340, fill=LINE + (255,), width=lw * S)
    layer = layer.resize((W, H), Image.LANCZOS)
    base = Image.fromarray(out)
    base.alpha_composite(layer)
    return np.array(base)


# ---------------------------------------------------------------- warping helpers
def remap(rgba, mapx, mapy):
    # premultiply to avoid dark fringes when sampling across alpha edges
    f = rgba.astype(np.float32)
    a = f[..., 3:4] / 255.0
    pre = np.dstack([f[..., :3] * a, f[..., 3:4]])
    w = cv2.remap(pre, mapx.astype(np.float32), mapy.astype(np.float32), cv2.INTER_LINEAR,
                  borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    al = np.maximum(w[..., 3:4], 1e-3) / 255.0
    rgb = np.clip(w[..., :3] / al, 0, 255)
    return np.dstack([rgb, w[..., 3:4]]).clip(0, 255).astype(np.uint8)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def pad(rgba, l=0, t=0, r=0, b=0):
    return np.pad(rgba, ((t, b), (l, r), (0, 0)))


def leg_frames(rgba, paws, n, amp, lift, pad_px=24):
    """paws: list of (cx, y_top, sigma, phase). Swing each paw forward/back (x) and lift it."""
    src = pad(rgba, pad_px, pad_px, pad_px, pad_px)
    H, W = src.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    frames = []
    floor = rgba.shape[0] + pad_px
    for f in range(n):
        ph = 2 * math.pi * f / n
        dx = np.zeros_like(xx); dy = np.zeros_like(yy)
        for (cx, ytop, sig, phase) in paws:
            cx += pad_px; ytop += pad_px
            wx = np.exp(-((xx - cx) ** 2) / (2 * sig ** 2))
            wy = smoothstep(ytop, floor, yy)
            s = math.sin(ph + phase)
            up = max(0.0, math.cos(ph + phase))  # lift while swinging forward
            dx += wx * wy * amp * s
            dy += wx * wy * lift * up
        # inverse map: destination pixel samples from source shifted
        frames.append(remap(src, xx - dx, yy + dy))
    return frames


def tail_frames(rgba, pivot, direction_deg, spread_deg, r0, n, amp_deg, pad_px=30, rmax=200):
    src = pad(rgba, pad_px, pad_px, pad_px, pad_px)
    H, W = src.shape[:2]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    px, py = pivot[0] + pad_px, pivot[1] + pad_px
    vx, vy = xx - px, yy - py
    r = np.sqrt(vx ** 2 + vy ** 2)
    ang = np.degrees(np.arctan2(vy, vx))
    da = (ang - direction_deg + 540) % 360 - 180
    wa = 1 - smoothstep(spread_deg * 0.7, spread_deg, np.abs(da))
    wr = smoothstep(r0 * 0.4, r0 * 1.6, r)
    wgt = wa * wr * (1 - smoothstep(rmax * 0.8, rmax, r))
    frames = []
    for f in range(n):
        a = math.radians(amp_deg * math.sin(2 * math.pi * f / n)) * wgt
        # bend: farther points rotate a little more (whip)
        a = a * (0.7 + 0.5 * np.clip(r / (r0 * 4), 0, 1))
        c, s = np.cos(-a), np.sin(-a)
        sx = px + vx * c - vy * s
        sy = py + vx * s + vy * c
        frames.append(remap(src, sx, sy))
    return frames, pad_px


# ---------------------------------------------------------------- sleeping loaf
def catmull(points, closed=True, steps=16):
    pts = list(points)
    n = len(pts)
    out = []
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = pts[(i - 1) % n] if closed or i > 0 else pts[0]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if closed or i + 2 < n else pts[-1]
        for t in np.linspace(0, 1, steps, endpoint=False):
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    if not closed:
        out.append(pts[-1])
    return out


def make_sleep(purr, breathe_frames=6):
    S = 4
    W, H = 640, 372
    GROUND = 352
    head_src = Image.fromarray(purr[:282].copy())
    frames = []
    for f in range(breathe_frames):
        br = math.sin(2 * math.pi * f / breathe_frames)
        rise = 4.0 * br
        sc = lambda pts: [(x * S, y * S) for x, y in pts]

        # ---- body silhouette (bean), behind the head
        body_pts = [(230, 170 - rise * .5), (330, 128 - rise), (440, 120 - rise), (540, 150 - rise * .8),
                    (600, 220 - rise * .4), (612, 300), (585, GROUND - 4), (420, GROUND), (200, GROUND - 2), (130, GROUND - 20), (150, 250)]
        body_poly = sc(catmull(body_pts))
        layer = Image.new('RGBA', (W * S, H * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.polygon(body_poly, fill=FUR + (255,))
        # stripes clipped to the body
        stripes = Image.new('RGBA', layer.size, (0, 0, 0, 0))
        ds = ImageDraw.Draw(stripes)
        for i, x in enumerate([300, 350, 400, 450, 500, 548]):
            top = 110 - rise
            ln = 70 if i % 2 == 0 else 52
            pts = sc(catmull([(x - 6, top), (x + 4, top + ln * .5), (x - 4, top + ln)], closed=False, steps=8))
            ds.line(pts, fill=STRIPE + (255,), width=17 * S, joint='curve')
        # haunch stripes
        for i, (x, y) in enumerate([(560, 230), (575, 262)]):
            ds.line(sc([(x - 30, y), (x + 20, y + 6)]), fill=STRIPE + (255,), width=12 * S)
        mask = Image.new('L', layer.size, 0)
        ImageDraw.Draw(mask).polygon(body_poly, fill=255)
        layer.paste(stripes, (0, 0), Image.fromarray((np.array(stripes)[..., 3] * (np.array(mask) / 255.0)).astype(np.uint8)))
        d = ImageDraw.Draw(layer)
        # haunch / hind leg contour
        d.line(sc(catmull([(490, GROUND - 20), (468, 260 - rise * .3), (520, 215 - rise * .5), (585, 235)], closed=False)),
               fill=LINE + (255,), width=6 * S, joint='curve')
        d.line(body_poly + [body_poly[0]], fill=LINE + (255,), width=8 * S, joint='curve')
        img = layer.resize((W, H), Image.LANCZOS)

        # ---- head + chest from the purr pose
        hd = head_src.rotate(4 + 0.8 * br, resample=Image.BICUBIC, expand=True, center=(200, 290))
        img.alpha_composite(hd, (8, int(GROUND - 296 - rise * .35)))

        # ---- front paws and tail wrapped around the front (covers the chest cut)
        top = Image.new('RGBA', (W * S, H * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(top)
        tail = catmull([(520, GROUND - 12), (450, GROUND - 4), (360, GROUND - 6), (305, GROUND - 14)], closed=False)
        dense = catmull([(520, GROUND - 12), (450, GROUND - 4), (360, GROUND - 6), (305, GROUND - 14)], closed=False, steps=60)
        for rad, col in ((20, LINE), (13, FUR)):
            for (x, y) in dense:
                d.ellipse(sc([(x - rad, y - rad), (x + rad, y + rad)]), fill=col + (255,))
        for x in (470, 425):
            d.line(sc([(x + 3, GROUND - 17), (x - 3, GROUND + 7)]), fill=STRIPE + (255,), width=11 * S)
        tip = tail[-1]
        d.ellipse(sc([(tip[0] - 30, tip[1] - 20), (tip[0] + 14, tip[1] + 20)]), fill=CREAM + (255,),
                  outline=LINE + (255,), width=7 * S)
        # hind paw hides where the tail starts
        d.ellipse(sc([(486, GROUND - 30), (556, GROUND + 6)]), fill=CREAM + (255,), outline=LINE + (255,), width=6 * S)
        # front paws on top
        for (x0, x1) in ((106, 188), (186, 268)):
            d.ellipse(sc([(x0, GROUND - 36), (x1, GROUND + 6)]), fill=CREAM + (255,), outline=LINE + (255,), width=6 * S)
            mx = (x0 + x1) / 2
            for dx in (-12, 12):
                d.line(sc([(mx + dx, GROUND - 6), (mx + dx, GROUND + 4)]), fill=LINE + (255,), width=3 * S)
        img.alpha_composite(top.resize((W, H), Image.LANCZOS))
        frames.append(np.array(img))
    return frames


def main():
    meta = {}
    poses = ['groom', 'chase', 'pounce', 'sleepy', 'scratch', 'box', 'purr', 'curious', 'beg', 'butterfly']
    raw = {p: load(p) for p in poses}

    for p in poses:
        save(pad(raw[p], 30, 30, 30, 30), p)
        meta[p] = {'frames': [p]}

    # blink variants
    for p in ['pounce', 'chase', 'curious', 'beg', 'box']:
        save(pad(close_eyes(raw[p]), 30, 30, 30, 30), p + '_blink')
        meta[p]['blink'] = p + '_blink'

    # sleeping cat (eyes closed via the purr head, then relaxed)
    purr_sleepy = raw['purr']
    sl = make_sleep(purr_sleepy)
    for i, fr in enumerate(sl):
        save(fr, f'sleep_{i}')
    meta['sleep'] = {'frames': [f'sleep_{i}' for i in range(len(sl))]}

    # walk cycle from pounce pose (4 paws, diagonal gait)
    pw = 30
    walk = leg_frames(raw['pounce'], [
        (52, 345, 22, 0.0),          # front-left paw
        (192, 362, 22, math.pi),     # front-right paw
        (318, 300, 16, math.pi),     # back far paw
        (408, 295, 20, 0.0),         # back near paw
    ], n=8, amp=10, lift=7, pad_px=pw)
    for i, fr in enumerate(walk):
        save(fr, f'walk_{i}')
    meta['walk'] = {'frames': [f'walk_{i}' for i in range(len(walk))], 'pad': pw}

    # run (gallop) from chase pose: front pair vs back pair
    run = leg_frames(raw['chase'], [
        (160, 285, 30, 0.0),
        (345, 280, 22, math.pi * 0.85),
        (425, 280, 24, math.pi),
    ], n=6, amp=16, lift=8, pad_px=pw)
    for i, fr in enumerate(run):
        save(fr, f'run_{i}')
    meta['run'] = {'frames': [f'run_{i}' for i in range(len(run))], 'pad': pw}

    # tail sway on sitting poses: (pivot, direction of tail from pivot, spread, r0)
    tails = {
        'purr':    ((112, 372), 205, 50, 30, 150),
        'curious': ((95, 345), 225, 45, 30, 170),
        'groom':   ((92, 350), 215, 45, 30, 170),
        'beg':     ((285, 345), 305, 42, 30, 150),
    }
    for p, (piv, dirn, spread, r0, rmax) in tails.items():
        frs, tp = tail_frames(raw[p], piv, dirn, spread, r0, n=10, amp_deg=9, rmax=rmax)
        for i, fr in enumerate(frs):
            save(fr, f'{p}_tail_{i}')
        meta[p]['tail'] = [f'{p}_tail_{i}' for i in range(len(frs))]
        meta[p]['tail_pad'] = tp
        if 'blink' in meta[p]:
            b = close_eyes(raw[p])
            frs_b, _ = tail_frames(b, piv, dirn, spread, r0, n=10, amp_deg=9, rmax=rmax)
            # only need the blink in the neutral tail position
            save(frs_b[0], f'{p}_blink_tail')
            meta[p]['blink_tail'] = f'{p}_blink_tail'

    # tray icon: purr head
    head = Image.fromarray(raw['purr'][10:270, 40:330])
    sz = max(head.size)
    sq = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
    sq.alpha_composite(head, ((sz - head.width) // 2, (sz - head.height) // 2))
    sq.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, 'icon.png'))
    sq.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, 'icon.ico'),
                                               sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])

    json.dump(meta, open(os.path.join(OUT, 'frames.json'), 'w'), indent=1)
    print('generated', len(os.listdir(OUT)), 'files')


if __name__ == '__main__':
    main()
