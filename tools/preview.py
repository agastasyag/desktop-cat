import sys, os
from PIL import Image
d = sys.argv[1]; out = sys.argv[2]; bg = tuple(int(c) for c in (sys.argv[3] if len(sys.argv)>3 else '40,40,60').split(','))
files = sorted(f for f in os.listdir(d) if f.endswith('.png'))
ims = [Image.open(os.path.join(d,f)).convert('RGBA') for f in files]
cell = max(max(i.size) for i in ims) + 20
cols = 5; rows = (len(ims)+cols-1)//cols
sheet = Image.new('RGBA', (cols*cell, rows*cell), bg+(255,))
for k,(f,i) in enumerate(zip(files,ims)):
    x = (k%cols)*cell + (cell-i.width)//2; y = (k//cols)*cell + (cell-i.height)//2
    sheet.alpha_composite(i, (x,y))
sheet.convert('RGB').save(out); print(files)
