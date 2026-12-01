"""Cut the standing figures out of the painting at high resolution (prototype).

rooms/<id>/figures_spec.json names each figure (box + a few points on it / off it, fractions of
the painting). For each one SAM looks only at a crop around the figure, so the outline is drawn at
the painting's own detail, not at SAM's 1024-px view of the whole picture. The mask is kept whole
(one piece, holes filled), its edge softened by about a pixel.

Writes rooms/<id>/figures/<name>.png (RGBA, cropped), <name>_mask.png (full-size), figures.json,
and cutout_check.jpg (all masks over the painting, for a look by eye).
Usage: python cutout.py <work-id>"""
import json, os, sys
import numpy as np, cv2, torch
from PIL import Image
from transformers import SamModel, SamProcessor

HERE = os.path.dirname(os.path.abspath(__file__))
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
SAM = os.environ.get('SAM', 'facebook/sam-vit-huge')

@torch.inference_mode()
def main(wid):
    out = os.path.join(HERE, 'rooms', wid); fdir = os.path.join(out, 'figures')
    os.makedirs(fdir, exist_ok=True)
    for f in os.listdir(fdir): os.remove(os.path.join(fdir, f))
    spec = json.load(open(os.path.join(out, 'figures_spec.json')))['figures']
    img = np.array(Image.open(os.path.join(out, 'hires', 'painting.jpg')).convert('RGB'))
    H, W = img.shape[:2]
    proc = SamProcessor.from_pretrained(SAM); sam = SamModel.from_pretrained(SAM).to(dev).eval()
    figs, check = [], img.copy()
    rng = np.random.default_rng(3)
    for s in spec:
        full = np.zeros((H, W), np.float32); pts_all = []
        if s.get('sprite'):                       # a cut-out made before (the site's own sprite): its alpha is the mask
            sp = np.array(Image.open(os.path.join(os.path.dirname(HERE), s['sprite'])).convert('RGBA'))
            bx = [int(round(v)) for v in np.array(s['box']) * [W, H, W, H]]
            al = cv2.resize(sp[..., 3], (bx[2] - bx[0], bx[3] - bx[1]), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
            full[bx[1]:bx[3], bx[0]:bx[2]] = al; score = 1.0
        for part in ([] if s.get('sprite') else [s] + s.get('extra', [])):
            a, (cx0, cy0, cx1, cy1), pts, lab, sc_k = segment(img, part, proc, sam)
            full[cy0:cy1, cx0:cx1] = np.maximum(full[cy0:cy1, cx0:cx1], a)
            pts_all += [((x + cx0), (y + cy0), l) for (x, y), l in zip(pts, lab)]
            if part is s: score = sc_k
        ys, xs = np.where(full > 0.02)
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        rgba = np.dstack([img, (full * 255).astype(np.uint8)])[y0:y1, x0:x1]
        Image.fromarray(rgba).save(os.path.join(fdir, s['name'] + '.png'))
        cv2.imwrite(os.path.join(fdir, s['name'] + '_mask.png'), (full * 255).astype(np.uint8))
        col = rng.integers(60, 255, 3)
        check[full > 0.5] = (check[full > 0.5] * 0.45 + col * 0.55).astype(np.uint8)
        for x, y, l in pts_all:
            cv2.circle(check, (int(x), int(y)), 9, (0, 255, 0) if l else (255, 0, 0), -1)
        figs.append({'name': s['name'], 'kind': s['kind'], 'type': s['type'], 'file': s['name'] + '.png',
                     'bbox': [x0 / W, y0 / H, x1 / W, y1 / H], 'feet_v': s.get('feet_v', y1 / H), 'score': score})
        print(s['name'], 'score', score, 'px', int((full > 0.5).sum()), flush=True)
    json.dump(figs, open(os.path.join(out, 'figures.json'), 'w'), indent=1)
    Image.fromarray(check).resize((W // 2, H // 2), Image.LANCZOS).save(os.path.join(out, 'cutout_check.jpg'), quality=90)

@torch.inference_mode()
def segment(img, s, proc, sam):
    H, W = img.shape[:2]
    if True:
        bx = np.array(s['box']) * [W, H, W, H]
        pad = 0.12 * max(bx[2] - bx[0], bx[3] - bx[1])
        cx0, cy0 = int(max(0, bx[0] - pad)), int(max(0, bx[1] - pad))
        cx1, cy1 = int(min(W, bx[2] + pad)), int(min(H, bx[3] + pad))
        crop = img[cy0:cy1, cx0:cx1]
        pts = [[x * W - cx0, y * H - cy0] for x, y in s['pos']] + [[x * W - cx0, y * H - cy0] for x, y in s['neg']]
        lab = [1] * len(s['pos']) + [0] * len(s['neg'])
        box = [float(bx[0] - cx0), float(bx[1] - cy0), float(bx[2] - cx0), float(bx[3] - cy0)]
        inp = proc(Image.fromarray(crop), input_boxes=[[box]], input_points=[[pts]], input_labels=[[lab]], return_tensors='pt')
        o = sam(pixel_values=inp['pixel_values'].float().to(dev), input_boxes=inp['input_boxes'].float().to(dev),
                input_points=inp['input_points'].float().to(dev), input_labels=inp['input_labels'].to(dev), multimask_output=True)
        # keep the soft logits: upsampled smoothly they give a clean edge instead of SAM's 256-px steps
        logits = proc.image_processor.post_process_masks(o.pred_masks.cpu(), inp['original_sizes'], inp['reshaped_input_sizes'], binarize=False)[0][0]
        sc = o.iou_scores[0, 0].cpu().numpy()
        # of SAM's three answers: the best-scoring one that agrees with every point
        best, bk = -1, 0
        for k in range(logits.shape[0]):
            m = logits[k].numpy() > 0
            agree = all(m[int(p[1]), int(p[0])] == bool(l) for p, l in zip(pts, lab))
            v = sc[k] + (1 if agree else 0)
            if v > best: best, bk = v, k
        L = logits[bk].numpy().astype(np.float32)
        m = (L > 0).astype(np.uint8)
        clip = np.zeros_like(m); b = [int(v) for v in box]; clip[b[1]:b[3], b[0]:b[2]] = 1; m *= clip
        # one piece: the biggest part, plus any part touching a positive point; holes filled
        nc, cc, st, _ = cv2.connectedComponentsWithStats(m, 8)
        keep = {1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))} if nc > 1 else set()
        for (x, y) in pts[:len(s['pos'])]:
            c = cc[int(y), int(x)]
            if c: keep.add(c)
        m = np.isin(cc, list(keep)).astype(np.uint8)
        fill = m.copy(); ff = np.zeros((m.shape[0] + 2, m.shape[1] + 2), np.uint8)
        cv2.floodFill(fill, ff, (0, 0), 1); m = m | (1 - fill)
        # soft edge: the logit itself near the boundary (sub-pixel), then a tiny blur
        a = np.clip(L * 0.5 + 0.5, 0, 1) * cv2.dilate(m, np.ones((3, 3), np.uint8))
        a = np.maximum(a, cv2.erode(m, np.ones((3, 3), np.uint8)).astype(np.float32))
        a = cv2.GaussianBlur(a, (0, 0), 0.7) * clip
        return a, (cx0, cy0, cx1, cy1), pts, lab, round(float(sc[bk]), 3)

if __name__ == '__main__':
    main(sys.argv[1])
