import numpy as np, cv2, sys
from PIL import Image
im = np.array(Image.open(sys.argv[1]).convert('RGB')).astype(np.int16)
H,W,_ = im.shape
print(H,W, 'corner', im[5,5], im[H//2, 5])
mn = im.min(axis=2); mx = im.max(axis=2)
fg = ((mn < 225) | (mx-mn > 25)).astype(np.uint8)
n, lab, stats, cent = cv2.connectedComponentsWithStats(fg, 8)
for i in range(1,n):
    x,y,w,h,a = stats[i]
    if a > 300: print(i, x,y,w,h,a)
