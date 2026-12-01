import os, sys
from PIL import Image, ImageDraw
d = sys.argv[1]; out = sys.argv[2]
fs = sorted(os.listdir(d)); T = 170; cols = 10
rows = (len(fs) + cols - 1) // cols
sh = Image.new('RGB', (cols * T, rows * (T + 14)), (20, 20, 20)); dr = ImageDraw.Draw(sh)
for i, f in enumerate(fs):
    try: im = Image.open(os.path.join(d, f)).convert('RGB')
    except Exception: continue
    im.thumbnail((T, T)); x = (i % cols) * T; y = (i // cols) * (T + 14)
    sh.paste(im, (x, y)); dr.text((x + 2, y + T), f"{i}:{f[:-4]}", fill=(255, 255, 0))
sh.save(out, quality=85)
