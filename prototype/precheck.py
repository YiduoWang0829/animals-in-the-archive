"""Which paintings can become a room? (free, local: no paid call)
For each work in the collection's order: MoGe-2 on the painting alone; the share of the picture
that is ground (surface facing up, below the horizon) and how deep the scene goes. A room needs a
fair stretch of ground in front of the painted animals; scrolls, still lifes, portraits and flat
pictures have none and are skipped before any money is spent.
Usage: python precheck.py [n]   → rooms/precheck.json"""
import json, os, sys
import numpy as np, torch, cv2
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'

@torch.inference_mode()
def main(n):
    from moge.model.v2 import MoGeModel
    m = MoGeModel.from_pretrained('Ruicheng/moge-2-vitl-normal').to(dev).eval().float()
    works = json.load(open(os.path.join(SITE, 'js/collection.json')))[:n]
    outp = os.path.join(HERE, 'rooms', 'precheck.json')
    res = json.load(open(outp)) if os.path.exists(outp) else {}
    for w in works:
        if w['id'] in res: continue
        img = np.array(Image.open(os.path.join(SITE, f"assets/paintings/v2/{w['id']}.jpg")).convert('RGB'))
        H, W = img.shape[:2]; k = 640 / max(H, W)
        small = cv2.resize(img, (int(W * k), int(H * k)), interpolation=cv2.INTER_AREA)
        o = m.infer(torch.tensor(small / 255, dtype=torch.float32, device=dev).permute(2, 0, 1), use_fp16=False)
        P = o['points'].cpu().numpy(); mask = o['mask'].cpu().numpy().astype(bool)
        nrm = o['normal'].cpu().numpy() if 'normal' in o else None
        if nrm is None:
            gy, gx = np.gradient(P, axis=(0, 1)); nrm = np.cross(gx, gy); nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True) + 1e-9
        # camera frame: x right, y down, z forward (OpenCV) → ground faces up = -y
        up = -nrm[..., 1]
        ground = mask & (up > 0.75)
        frac = float(ground.mean())
        depth = P[..., 2][mask]
        spread = float(np.percentile(depth, 90) / max(1e-3, np.percentile(depth, 10))) if mask.any() else 0
        res[w['id']] = {'ground': round(frac, 3), 'depth_ratio': round(spread, 2), 'kinds': w.get('kinds', []), 'title': w['title']}
        print(w['id'], round(frac, 3), round(spread, 2), w['title'][:50], flush=True)
        json.dump(res, open(outp, 'w'), indent=1)

if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 60)
