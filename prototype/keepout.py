"""Everything painted that your animal must not stand in front of (free, local).
OWLv2 looks for people and animals all over the painting (the whole picture and, for detailed
paintings, its four quarters at higher resolution); their boxes become rooms/<id>/keepout.png
(white = painted figure, 512 px wide, the painting's proportions), each box traced to the figure's
own outline by SAM (so a gap between two painted animals stays free). room.js keeps the animal off them.
Usage: python keepout.py <room-id> [...]"""
import os, sys, json
import numpy as np, torch
from PIL import Image, ImageDraw
from transformers import Owlv2Processor, Owlv2ForObjectDetection, SamModel, SamProcessor
HERE = os.path.dirname(os.path.abspath(__file__))
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
Q = ['a person', 'a naked person', 'a child', 'an animal', 'a bird', 'a dog', 'a horse', 'a cow', 'an ox', 'a deer', 'a lion',
     'a leopard', 'a tiger', 'a sheep', 'a goat', 'a cat', 'a rabbit', 'a pig', 'a boar', 'a fox', 'a wolf', 'a bear', 'a monkey',
     'a peacock', 'a chicken', 'a duck', 'a swan', 'a parrot', 'an elephant', 'a camel', 'a donkey', 'a fish']

@torch.inference_mode()
def main(ids):
    proc = Owlv2Processor.from_pretrained('google/owlv2-base-patch16-ensemble')
    owl = Owlv2ForObjectDetection.from_pretrained('google/owlv2-base-patch16-ensemble').to(dev).eval()
    sam_p = SamProcessor.from_pretrained('facebook/sam-vit-base'); sam = SamModel.from_pretrained('facebook/sam-vit-base').to(dev).eval()
    def detect(im, thr):
        inp = proc(text=[Q], images=im, return_tensors='pt').to(dev)
        out = owl(**inp)
        s = max(im.size)                         # OWLv2 pads to a square
        r = proc.post_process_grounded_object_detection(out, threshold=thr, target_sizes=torch.tensor([[s, s]]).to(dev))[0]
        return [(b.tolist(), float(c), Q[int(l)]) for b, c, l in zip(r['boxes'].cpu(), r['scores'].cpu(), r['labels'].cpu())]
    for wid in ids:
        out = os.path.join(HERE, 'rooms', wid)
        p = os.path.join(out, 'hires', 'painting.jpg')
        if not os.path.exists(p): continue
        img = Image.open(p).convert('RGB'); W, H = img.size
        boxes = []; dets = []
        for (x0, y0, x1, y1) in [(0, 0, W, H), (0, 0, W * .55, H * .55), (W * .45, 0, W, H * .55), (0, H * .45, W * .55, H), (W * .45, H * .45, W, H)]:
            crop = img.crop((int(x0), int(y0), int(x1), int(y1)))
            for (a, b, c, d), sc, lab in detect(crop, 0.16):
                bw, bh = c - a, d - b
                if bw * bh > 0.35 * (x1 - x0) * (y1 - y0): continue        # "the whole scene is an animal": no
                boxes.append([(x0 + a) / W, (y0 + b) / H, (x0 + c) / W, (y0 + d) / H, sc])
                dets.append({'box': boxes[-1][:4], 'score': sc, 'label': lab})
        # the room's own cut-out figures count too
        fj = os.path.join(out, 'figures.json')
        if os.path.exists(fj):
            for f in json.load(open(fj)): boxes.append(list(f['bbox']) + [1.0])
        spec = os.path.join(out, 'figures_spec.json')
        if os.path.exists(spec):
            for k in json.load(open(spec)).get('keep_visible', []): boxes.append(list(k) + [1.0])
        w = 512; h = round(512 * H / W)
        # each box traced to its figure's outline (SAM, on the painting at 1024 px)
        k = 1024 / max(W, H); small = img.resize((round(W * k), round(H * k)))
        acc = np.zeros((small.height, small.width), np.uint8)
        for a, b, c, d, sc in boxes:
            bb = [a * small.width, b * small.height, c * small.width, d * small.height]
            inp = sam_p(small, input_boxes=[[bb]], return_tensors='pt')
            sizes = (inp['original_sizes'].clone(), inp['reshaped_input_sizes'].clone())
            o = sam(pixel_values=inp['pixel_values'].float().to(dev), input_boxes=inp['input_boxes'].float().to(dev), multimask_output=True)
            masks = sam_p.image_processor.post_process_masks(o.pred_masks.cpu(), sizes[0], sizes[1])[0][0]
            mm = masks[int(o.iou_scores[0, 0].argmax())].numpy().astype(np.uint8)
            clip = np.zeros_like(mm); x0_, y0_, x1_, y1_ = [int(round(v)) for v in bb]; clip[max(0, y0_):y1_, max(0, x0_):x1_] = 1
            mm *= clip
            if mm.sum() > 0.85 * max(1, (x1_ - x0_) * (y1_ - y0_)) or mm.sum() < 4:      # SAM took the whole box (background): keep the box's middle
                mm = np.zeros_like(mm); cx_, bw_ = (x0_ + x1_) / 2, (x1_ - x0_) * 0.35
                mm[max(0, y0_):y1_, max(0, int(cx_ - bw_)):int(cx_ + bw_)] = 1
            acc |= mm
        import cv2
        acc = cv2.dilate(acc, np.ones((5, 5), np.uint8))                     # a little room around each
        m = Image.fromarray(acc * 255).resize((w, h), Image.BILINEAR).point(lambda v: 255 if v > 100 else 0)
        m.save(os.path.join(out, 'keepout.png'))
        # where nothing can stand: water and sky (the 3D painting reads a calm river as level ground)
        WQ = ['water', 'a river', 'a canal', 'a lake', 'a pond', 'the sea', 'a stream', 'the sky']
        inp = proc(text=[WQ], images=img, return_tensors='pt').to(dev)
        r = proc.post_process_grounded_object_detection(owl(**inp), threshold=0.12, target_sizes=torch.tensor([[max(W, H), max(W, H)]]).to(dev))[0]
        nw = np.zeros((small.height, small.width), np.uint8)
        for bx, sc, lb in zip(r['boxes'].cpu().tolist(), r['scores'].cpu().tolist(), r['labels'].cpu().tolist()):
            if sc < (0.25 if WQ[lb] == 'the sky' else 0.35): continue      # only what it is sure of
            bb = [bx[0] / W * small.width, bx[1] / H * small.height, bx[2] / W * small.width, bx[3] / H * small.height]
            inp2 = sam_p(small, input_boxes=[[bb]], return_tensors='pt')
            sizes = (inp2['original_sizes'].clone(), inp2['reshaped_input_sizes'].clone())
            o = sam(pixel_values=inp2['pixel_values'].float().to(dev), input_boxes=inp2['input_boxes'].float().to(dev), multimask_output=True)
            mm = sam_p.image_processor.post_process_masks(o.pred_masks.cpu(), sizes[0], sizes[1])[0][0]
            mm = mm[int(o.iou_scores[0, 0].argmax())].numpy().astype(np.uint8)
            clip = np.zeros_like(mm); x0_, y0_, x1_, y1_ = [int(round(v)) for v in bb]; clip[max(0, y0_):y1_, max(0, x0_):x1_] = 1
            nw |= mm * clip
            print('  no ground:', WQ[lb], round(sc, 2), flush=True)
        Image.fromarray(nw * 255).resize((w, h), Image.BILINEAR).point(lambda v: 255 if v > 100 else 0).save(os.path.join(out, 'nowalk.png'))
        json.dump(dets, open(os.path.join(out, 'detections.json'), 'w'))
        chk = img.resize((w, h)).convert('RGB'); ov = Image.new('RGB', (w, h), (255, 0, 0))
        Image.composite(Image.blend(chk, ov, 0.45), chk, m).save(os.path.join(out, 'keepout_check.jpg'), quality=85)
        print(wid, len(boxes), 'figures kept clear', flush=True)

if __name__ == '__main__':
    main(sys.argv[1:])
