import sys
from PIL import Image, ImageDraw
out = sys.argv[1]; files = sys.argv[2:]
ims = [Image.open(f).convert('RGBA') for f in files]
W = sum(i.width+40 for i in ims); H = max(i.height for i in ims)+40
s = Image.new('RGBA',(W,H),(30,30,45,255)); d = ImageDraw.Draw(s)
x0 = 20
for im in ims:
    s.alpha_composite(im,(x0,20))
    for g in range(0, max(im.size)+1, 25):
        c = (255,80,80,255) if g%100==0 else (90,90,120,255)
        if g <= im.width: d.line([(x0+g,20),(x0+g,20+im.height)], fill=c, width=1)
        if g <= im.height: d.line([(x0,20+g),(x0+im.width,20+g)], fill=c, width=1)
    x0 += im.width+40
s.convert('RGB').save(out)
