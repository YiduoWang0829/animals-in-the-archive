"""Get a painting ready for its room (prototype).
  · the painting at high resolution (NGA open-access IIIF, 2880 px wide; else the site's copy)
  · rooms/<id>/figures_spec.json: the figures that will stand up out of it, found by OWLv2
    (people and animals whose feet are on the ground, large enough to matter). Edit by hand if
    a figure is missed or cut badly, then run cutout.py.
Usage: python prep.py <work-id> [--ref-height 1.65]"""
import csv, json, os, sys, urllib.request
import numpy as np, torch
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
NGA_CSV = os.environ.get('NGA_CSV', '/private/tmp/claude-501/-Users-wangyiduo--claude-spares-spare-EZWCsq/d5eaf586-b2e2-418d-b76e-1114e6f3717a/scratchpad/nga/published_images.csv')
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
QUERIES = [('person', 'a man'), ('person', 'a woman'), ('child', 'a child'), ('dog', 'a dog'), ('cat', 'a cat'), ('horse', 'a horse'),
           ('cow', 'a cow'), ('sheep', 'a sheep'), ('bird', 'a chicken'), ('donkey', 'a donkey'), ('animal', 'an animal')]
ANIMAL_H = {'dog': 0.5, 'cat': 0.25, 'horse': 1.6, 'cow': 1.4, 'sheep': 0.8, 'bird': 0.35, 'donkey': 1.2, 'animal': 0.6}

def hires(wid, out):
    dst = os.path.join(out, 'hires', 'painting.jpg')
    if os.path.exists(dst): return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if wid.startswith('nga-') and os.path.exists(NGA_CSV):
        oid = wid[4:]
        for row in csv.DictReader(open(NGA_CSV)):
            if row['depictstmsobjectid'] == oid and row['viewtype'] == 'primary':
                urllib.request.urlretrieve(row['iiifurl'] + '/full/2880,/0/default.jpg', dst)
                site = Image.open(os.path.join(SITE, f'assets/paintings/v2/{wid}.jpg'))
                hi = Image.open(dst)
                # the site copy may have been cropped (colour cards, frames): keep the same view
                if abs(hi.size[0] / hi.size[1] - site.size[0] / site.size[1]) > 0.01:
                    print('  hi-res has a different crop: using the site copy'); os.remove(dst); break
                print('  hi-res', hi.size); return
    Image.open(os.path.join(SITE, f'assets/paintings/v2/{wid}.jpg')).convert('RGB').save(dst, quality=95)
    print('  using the site copy')

def iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    i = max(0, x1 - x0) * max(0, y1 - y0); u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u else 0

@torch.inference_mode()
def spec(wid, out, ref_h):
    from transformers import Owlv2Processor, Owlv2ForObjectDetection
    img = Image.open(os.path.join(out, 'hires', 'painting.jpg')).convert('RGB')
    W, H = img.size
    proc = Owlv2Processor.from_pretrained('google/owlv2-base-patch16-ensemble')
    owl = Owlv2ForObjectDetection.from_pretrained('google/owlv2-base-patch16-ensemble').to(dev).eval()
    small = img.copy(); small.thumbnail((960, 960)); S = max(small.size); k = W / small.size[0]
    inp = proc(text=[[q for _, q in QUERIES]], images=small, return_tensors='pt').to(dev)
    r = proc.image_processor.post_process_object_detection(owl(**inp), threshold=0.16, target_sizes=torch.tensor([[S, S]]).to(dev))[0]
    dets = []
    for box, sc, lab in sorted(zip(r['boxes'].cpu().numpy(), r['scores'].cpu().numpy(), r['labels'].cpu().numpy()), key=lambda t: -t[1]):
        b = (box * k).clip(0, [W, H, W, H]) / [W, H, W, H]
        h = b[3] - b[1]; area = (b[2] - b[0]) * h
        if h < 0.07 or area > 0.45 or b[3] < 0.4: continue          # too small, the whole picture, or floating high up
        if any(iou(b, d['box']) > 0.3 for d in dets): continue
        kind = QUERIES[lab][0]
        dets.append({'kind': kind, 'type': 'person' if kind in ('person', 'child') else 'animal', 'box': [round(float(v), 4) for v in b], 'score': float(sc)})
    figs = []
    for n, d in enumerate(dets[:8]):
        b = d['box']; cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        figs.append({'name': f"{d['kind']}{n}", 'kind': d['kind'], 'type': d['type'], 'box': b,
                     'pos': [[round(cx, 4), round(cy, 4)], [round(cx, 4), round(b[1] + 0.7 * (b[3] - b[1]), 4)]], 'neg': []})
        print(' ', figs[-1]['name'], round(d['score'], 2), b)
    s = {'note': 'found by prep.py (OWLv2); edit boxes / points by hand if needed', 'figures': figs}
    # the room's size: the tallest standing adult (1.65 m), else an animal of known size
    adults = [f for f in figs if f['kind'] == 'person']
    if ref_h: adults and s.update(scale_ref={'name': max(adults, key=lambda f: f['box'][3] - f['box'][1])['name'], 'height': ref_h})
    elif adults: s['scale_ref'] = {'name': max(adults, key=lambda f: f['box'][3] - f['box'][1])['name'], 'height': 1.65}
    elif figs:
        a = max(figs, key=lambda f: f['box'][3] - f['box'][1]); s['scale_ref'] = {'name': a['name'], 'height': ANIMAL_H.get(a['kind'], 0.6)}
    p = os.path.join(out, 'figures_spec.json')
    if os.path.exists(p):
        old = json.load(open(p)); s = {**s, **{k: v for k, v in old.items() if k in ('floor',)}}
    json.dump(s, open(p, 'w'), indent=1)

if __name__ == '__main__':
    wid = sys.argv[1]; out = os.path.join(HERE, 'rooms', wid); os.makedirs(out, exist_ok=True)
    ref = float(sys.argv[sys.argv.index('--ref-height') + 1]) if '--ref-height' in sys.argv else None
    hires(wid, out)
    spec(wid, out, ref)
