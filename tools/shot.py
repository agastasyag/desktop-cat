import sys, time
from PIL import ImageGrab
time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 0)
im = ImageGrab.grab(all_screens=True)
print(im.size)
im.save(sys.argv[1])
