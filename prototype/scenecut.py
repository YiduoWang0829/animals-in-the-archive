"""Whole things of the painted scene, cut out (free, local): trees, flowers, fruit, rocks, clouds…
OWLv2 finds them, SAM traces each to its own outline; every one is saved whole as a cut-out
(rooms/<id>/scene/<n>.png, transparent round it) and listed in rooms/<id>/scene.json with what it is.
The sculpture builds with these instead of torn rectangles of the painting.
Usage: python scenecut.py <room-id> [...]"""
import os, sys, json
import numpy as np, torch
from PIL import Image
from transformers import Owlv2Processor, Owlv2ForObjectDetection, SamModel, SamProcessor
HERE = os.path.dirname(os.path.abspath(__file__))
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
Q = ['a tree', 'a flower', 'a bush', 'a plant', 'a fruit', 'an apple', 'a rock', 'a cloud', 'a mountain', 'a house',
     'a tree trunk', 'a branch with leaves', 'a waterfall', 'a vase', 'a basket', 'a hill']
ZH = {'a tree': '树', 'a flower': '花', 'a bush': '灌木', 'a plant': '植物', 'a fruit': '果子', 'an apple': '苹果', 'a rock': '石头',
      'a cloud': '云', 'a mountain': '山', 'a house': '房子', 'a tree trunk': '树干', 'a branch with leaves': '树枝', 'a waterfall': '瀑布',
      'a vase': '花瓶', 'a basket': '篮子', 'a hill': '山丘'}

@torch.inference_mode()
def main(ids):
    proc = Owlv2Processor.from_pretrained('google/owlv2-base-patch16-ensemble')
    owl = Owlv2ForObjectDetection.from_pretrained('google/owlv2-base-patch16-ensemble').to(dev).eval()
    sam_p = SamProcessor.from_pretrained('facebook/sam-vit-base'); sam = SamModel.from_pretrained('facebook/sam-vit-base').to(dev).eval()
    for wid in ids:
        out = os.path.join(HERE, 'rooms', wid); p = os.path.join(out, 'hires', 'painting.jpg')
        if not os.path.exists(p): continue
        img = Image.open(p).convert('RGB'); W, H = img.size
        k = 1024 / max(W, H); small = img.resize((round(W * k), round(H * k))); sw, sh = small.size
        ko = np.array(Image.open(os.path.join(out, 'keepout.png')).convert('L').resize((sw, sh))) > 128 if os.path.exists(os.path.join(out, 'keepout.png')) else np.zeros((sh, sw), bool)
        dets = []
        for (x0, y0, x1, y1) in [(0, 0, W, H), (0, 0, W * .55, H * .55), (W * .45, 0, W, H * .55), (0, H * .45, W * .55, H), (W * .45, H * .45, W, H)]:
            crop = img.crop((int(x0), int(y0), int(x1), int(y1)))
            inp = proc(text=[Q], images=crop, return_tensors='pt').to(dev)
            s = max(crop.size)
            r = proc.post_process_grounded_object_detection(owl(**inp), threshold=0.18, target_sizes=torch.tensor([[s, s]]).to(dev))[0]
            for b, c, l in zip(r['boxes'].cpu().tolist(), r['scores'].cpu().tolist(), r['labels'].cpu().tolist()):
                bx = [(x0 + b[0]) / W, (y0 + b[1]) / H, (x0 + b[2]) / W, (y0 + b[3]) / H]
                a = (bx[2] - bx[0]) * (bx[3] - bx[1])
                if a < .004 or a > .3: continue
                dets.append((c, Q[l], bx))
        dets.sort(key=lambda d: -d[0])
        keep, masks = [], []
        os.makedirs(os.path.join(out, 'scene'), exist_ok=True)
        for c, lab, bx in dets:
            bb = [bx[0] * sw, bx[1] * sh, bx[2] * sw, bx[3] * sh]
            inp = sam_p(small, input_boxes=[[bb]], return_tensors='pt')
            o = sam(pixel_values=inp['pixel_values'].float().to(dev), input_boxes=inp['input_boxes'].float().to(dev), multimask_output=True)
            mm = sam_p.image_processor.post_process_masks(o.pred_masks.cpu(), inp['original_sizes'], inp['reshaped_input_sizes'])[0][0]
            m = mm[int(o.iou_scores[0, 0].argmax())].numpy().astype(bool)
            clip = np.zeros_like(m); X0, Y0, X1, Y1 = [int(round(v)) for v in bb]; clip[max(0, Y0):Y1, max(0, X0):X1] = True; m &= clip
            area = m.sum(); boxa = max(1, (X1 - X0) * (Y1 - Y0))
            if area < 400 or area > .92 * boxa: continue                           # nothing, or just the box (background)
            # one whole thing: its largest piece only, small holes closed; scraps and lace are not things
            import cv2
            m8 = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
            nlab, lab_, st, _ = cv2.connectedComponentsWithStats(m8, 8)
            if nlab < 2: continue
            big = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA])); m = lab_ == big
            if m.sum() < .8 * area: continue
            cnts, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            hull = cv2.contourArea(cv2.convexHull(max(cnts, key=cv2.contourArea)))
            if m.sum() < .55 * hull: continue                                     # too ragged to read as one thing
            area = m.sum()
            if (m & ko).sum() > .25 * area: continue                               # mostly a painted animal or person: those come as figures
            if any((m & q).sum() > .3 * min(area, q.sum()) for q in masks): continue   # the same thing again
            masks.append(m)
            # the cut-out at full resolution, transparent round it
            ys, xs = np.where(m); x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
            X0f, Y0f, X1f, Y1f = int(x0 / k), int(y0 / k), int(x1 / k), int(y1 / k)
            rgb = img.crop((X0f, Y0f, X1f, Y1f))
            al = Image.fromarray((m[y0:y1, x0:x1] * 255).astype(np.uint8)).resize(rgb.size, Image.BILINEAR)
            cut = rgb.copy(); cut.putalpha(al)
            if max(cut.size) > 400: cut.thumbnail((400, 400))
            n = len(keep); cut.save(os.path.join(out, 'scene', f'{n}.png'))
            keep.append({'file': f'{n}.png', 'label': lab, 'zh': ZH[lab], 'score': round(c, 3), 'bbox': [X0f / W, Y0f / H, X1f / W, Y1f / H]})
            print(' ', wid, lab, round(c, 2), cut.size, flush=True)
            if len(keep) >= 10: break
        json.dump(keep, open(os.path.join(out, 'scene.json'), 'w'), ensure_ascii=False, indent=1)
        print(wid, len(keep), 'scene things', flush=True)

if __name__ == '__main__':
    main(sys.argv[1:])
