import sys
from PIL import Image, ImageDraw
src, x0, y0, x1, y1, out = sys.argv[1], *map(int, sys.argv[2:6]), sys.argv[6]
step = int(sys.argv[7]) if len(sys.argv) > 7 else 50
im = Image.open(src).convert('RGB').crop((x0, y0, x1, y1))
s = min(1400 / im.width, 1000 / im.height); im = im.resize((int(im.width * s), int(im.height * s)))
d = ImageDraw.Draw(im)
for x in range(x0 - x0 % step + step, x1, step):
    X = (x - x0) * s; d.line([(X, 0), (X, im.height)], fill=(0, 255, 255) if x % (step*4) else (255, 0, 0)); d.text((X + 2, 2), str(x), fill=(255, 255, 0))
for y in range(y0 - y0 % step + step, y1, step):
    Y = (y - y0) * s; d.line([(0, Y), (im.width, Y)], fill=(0, 255, 255) if y % (step*4) else (255, 0, 0)); d.text((2, Y + 2), str(y), fill=(255, 255, 0))
im.save(out)
