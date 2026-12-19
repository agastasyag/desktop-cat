"""Extract cat poses from the sprite sheet into transparent PNGs."""
import numpy as np, cv2, sys, os, json
from PIL import Image
from scipy import ndimage as ndi

SRC = sys.argv[1]
OUT = sys.argv[2]
os.makedirs(OUT, exist_ok=True)
rgb = np.array(Image.open(SRC).convert('RGB')).astype(np.float32)
mn = rgb.min(axis=2); mx = rgb.max(axis=2)
fg = ((mn < 225) | (mx - mn > 25)).astype(np.uint8)
n, lab, stats, _ = cv2.connectedComponentsWithStats(fg, 8)

# name -> approximate top-left of the component, matched to nearest component
WANT = {
    'groom': (231, 101), 'chase': (939, 137), 'pounce': (1654, 105),
    'butterfly': (863, 133), 'sleepy': (242, 698), 'scratch': (936, 646),
    'box': (1660, 673), 'purr': (216, 1190), 'curious': (957, 1182), 'beg': (1721, 1179),
}
meta = {}
for name, (wx, wy) in WANT.items():
    best = min(range(1, n), key=lambda i: abs(stats[i][0]-wx) + abs(stats[i][1]-wy) - (0 if stats[i][4] > 3000 else -1e6))
    x, y, w, h, a = stats[best]
    pad = 8
    x0, y0, x1, y1 = max(0, x-pad), max(0, y-pad), min(rgb.shape[1], x+w+pad), min(rgb.shape[0], y+h+pad)
    crop = rgb[y0:y1, x0:x1]
    m = (lab[y0:y1, x0:x1] == best)
    solid = ndi.binary_fill_holes(m)
    inner = ndi.binary_erosion(solid, iterations=3)
    outer = ndi.binary_dilation(solid, iterations=2)
    cmin = crop.min(axis=2)
    a_edge = np.clip((255 - cmin) / 190.0, 0, 1)
    alpha = np.where(inner, 1.0, np.where(outer, a_edge, 0.0))
    # decontaminate white fringe
    aa = np.maximum(alpha, 1e-3)[..., None]
    col = np.clip((crop - 255 * (1 - aa)) / aa, 0, 255)
    col = np.where(inner[..., None], crop, col)
    rgba = np.dstack([col, alpha * 255]).astype(np.uint8)
    # trim
    ys, xs = np.where(alpha > 0.02)
    rgba = rgba[ys.min():ys.max()+1, xs.min():xs.max()+1]
    Image.fromarray(rgba).save(os.path.join(OUT, f'{name}.png'))
    meta[name] = {'w': int(rgba.shape[1]), 'h': int(rgba.shape[0]), 'sheet_xy': [int(x0 + xs.min()), int(y0 + ys.min())]}
    print(name, rgba.shape)
json.dump(meta, open(os.path.join(OUT, '_extract.json'), 'w'), indent=1)
