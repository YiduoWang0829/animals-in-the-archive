"""Find the painted figures (people and animals) in a painting and cut them out (prototype).
OWLv2 finds them (open vocabulary), SAM draws each outline. Writes rooms/<id>/figures/<n>.png
(RGBA cut-outs at the painting's full resolution) and figures.json (boxes, kinds).
Usage: python figures.py <work-id>"""
import json, os, sys
import numpy as np, cv2, torch
from PIL import Image
from transformers import Owlv2Processor, Owlv2ForObjectDetection, SamModel, SamProcessor

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
QUERIES = [('person', 'a person'), ('person', 'a woman'), ('person', 'a child'), ('person', 'a man'), ('animal', 'an animal'),
           ('dog', 'a dog'), ('cat', 'a cat'), ('horse', 'a horse'), ('bird', 'a bird')]

def iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    i = max(0, x1 - x0) * max(0, y1 - y0); u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u else 0

@torch.inference_mode()
def main(wid):
    out = os.path.join(HERE, 'rooms', wid); os.makedirs(os.path.join(out, 'figures'), exist_ok=True)
    img = Image.open(os.path.join(SITE, f'assets/paintings/v2/{wid}.jpg')).convert('RGB')
    W, H = img.size
    proc = Owlv2Processor.from_pretrained('google/owlv2-base-patch16-ensemble')
    owl = Owlv2ForObjectDetection.from_pretrained('google/owlv2-base-patch16-ensemble').to(dev).eval()
    small = img.copy(); small.thumbnail((960, 960)); S = max(small.size); k = W / small.size[0]
    inp = proc(text=[[q for _, q in QUERIES]], images=small, return_tensors='pt').to(dev)
    r = proc.image_processor.post_process_object_detection(owl(**inp), threshold=0.12, target_sizes=torch.tensor([[S, S]]).to(dev))[0]
    dets = []
    for box, sc, lab in sorted(zip(r['boxes'].cpu().numpy(), r['scores'].cpu().numpy(), r['labels'].cpu().numpy()), key=lambda t: -t[1]):
        b = (box * k).clip(0, [W, H, W, H]).tolist()
        area = (b[2] - b[0]) * (b[3] - b[1]) / (W * H)
        if area < 0.002 or area > 0.5: continue
        if any(iou(b, d['box']) > 0.4 for d in dets): continue
        kind = QUERIES[lab][0]
        dets.append({'kind': kind, 'type': 'person' if kind == 'person' else 'animal', 'score': round(float(sc), 3), 'box': b})
    sam_p = SamProcessor.from_pretrained('facebook/sam-vit-base'); sam = SamModel.from_pretrained('facebook/sam-vit-base').to(dev).eval()
    figs = []
    for n, d in enumerate(dets[:10]):
        inp = sam_p(img, input_boxes=[[[float(v) for v in d['box']]]], return_tensors='pt')
        sizes = (inp['original_sizes'].clone(), inp['reshaped_input_sizes'].clone())
        o = sam(pixel_values=inp['pixel_values'].float().to(dev), input_boxes=inp['input_boxes'].float().to(dev), multimask_output=True)
        masks = sam_p.image_processor.post_process_masks(o.pred_masks.cpu(), sizes[0], sizes[1])[0][0]
        m = masks[int(o.iou_scores[0, 0].argmax())].numpy().astype(np.uint8)
        x0, y0, x1, y1 = [int(v) for v in d['box']]
        clip = np.zeros_like(m); clip[y0:y1, x0:x1] = 1; m *= clip
        nc, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        if nc < 2: continue
        m = (lab == 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        ys, xs = np.where(m); bx = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        a = (cv2.GaussianBlur(m.astype(np.float32), (0, 0), 0.8) * 255).clip(0, 255).astype(np.uint8)
        rgba = np.dstack([np.array(img), a])[bx[1]:bx[3], bx[0]:bx[2]]
        fn = f'{n}.png'; Image.fromarray(rgba).save(os.path.join(out, 'figures', fn))
        cv2.imwrite(os.path.join(out, 'figures', f'{n}_mask.png'), m * 255)
        figs.append({**d, 'file': fn, 'bbox': [bx[0] / W, bx[1] / H, bx[2] / W, bx[3] / H]})
        print(n, d['kind'], d['score'], [round(v, 3) for v in figs[-1]['bbox']], flush=True)
    json.dump(figs, open(os.path.join(out, 'figures.json'), 'w'), indent=1)

if __name__ == '__main__':
    main(sys.argv[1])
