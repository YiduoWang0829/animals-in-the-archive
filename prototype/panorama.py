"""Grow a painting into the space around it: a 180°+ panorama, painted outwards from the
painting itself (prototype).

  0. the painting is placed at the front of an equirectangular panorama with its own calibrated
     field of view (MoGe-2). Its pixels are never repainted.
  1. FLUX 2 Pro Outpaint (fal.ai) continues the painting in its own perspective, out to about
     ±60° left/right and ±45° up/down. It takes no prompt: it only continues what it sees.
  2. FLUX.1 [pro] Fill paints the remaining sides, ceiling and floor in 90° views that already
     contain most of what is known, guided by a description of the PLACE (not "a painting",
     which makes the model draw framed pictures on a wall).
Each result is written back only where the panorama was still empty, with feathered seams.
Paid results are cached in rooms/<id>/paid/ and never requested twice.

Usage:  zsh -lic '../.venv/bin/python -I panorama.py <work-id>'      (FAL_KEY from the shell)
Scene description: rooms/<id>/scene.txt (written by hand or by a vision model).
"""
import base64, io, json, math, os, sys, time, urllib.request
import numpy as np, cv2, torch
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
PW, PH = 6144, 3072
VIEW = 1024
MAX_CALLS = 12
OUT_TAN_X, OUT_TAN_Y = math.tan(math.radians(62)), math.tan(math.radians(46))   # stage 1 reach
VIEWS = [(-84, 0), (84, 0), (0, 62), (0, -62), (-72, 48), (72, 48), (-72, -48), (72, -48)]

# --- directions (MoGe panorama convention: z up; u → θ = (1 - u)·2π, v → φ = v·π) ----------
def dirs_to_uv(d):
    u = (1 - np.arctan2(d[..., 1], d[..., 0]) / (2 * np.pi)) % 1.0
    v = np.arccos(np.clip(d[..., 2], -1, 1)) / np.pi
    return u.astype(np.float32), v.astype(np.float32)
F0, U0 = np.array([-1.0, 0, 0], np.float32), np.array([0, 0, 1.0], np.float32)   # the painting faces -x
R0 = np.cross(F0, U0)

def basis(yaw, pitch):
    y, p = math.radians(yaw), math.radians(pitch)
    f = F0 * math.cos(y) + R0 * math.sin(y)
    r = np.cross(f, U0); r /= np.linalg.norm(r)
    f2 = f * math.cos(p) + U0 * math.sin(p)
    return f2.astype(np.float32), r.astype(np.float32), np.cross(r, f2).astype(np.float32)

def pano_dirs():
    u = (np.arange(PW, dtype=np.float32) + 0.5) / PW; v = (np.arange(PH, dtype=np.float32) + 0.5) / PH
    th = (1 - u) * 2 * np.pi; ph = v * np.pi
    D = np.empty((PH, PW, 3), np.float32)
    D[..., 0] = np.sin(ph)[:, None] * np.cos(th)[None]
    D[..., 1] = np.sin(ph)[:, None] * np.sin(th)[None]
    D[..., 2] = np.cos(ph)[:, None]
    return D

def view_dirs(yaw, pitch, h, w, tan_x, tan_y):
    f, r, u = basis(yaw, pitch)
    xs = ((np.arange(w, dtype=np.float32) + 0.5) / w * 2 - 1) * tan_x
    ys = (1 - (np.arange(h, dtype=np.float32) + 0.5) / h * 2) * tan_y
    d = f[None, None] + xs[None, :, None] * r[None, None] + ys[:, None, None] * u[None, None]
    return d / np.linalg.norm(d, axis=-1, keepdims=True)

def sample(img, d):
    u, v = dirs_to_uv(d)
    return cv2.remap(img, u * PW - 0.5, v * PH - 0.5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)

def write_view(pano, known, D, res, yaw, pitch, tan_x, tan_y, feather=0.1, protect=None):
    """write a perspective image back into the panorama, only where it is still empty"""
    f, r, u = basis(yaw, pitch)
    z = D @ f
    ok = z > 1e-3
    x = np.where(ok, (D @ r) / np.maximum(z, 1e-3) / tan_x, 9).astype(np.float32)
    y = np.where(ok, (D @ u) / np.maximum(z, 1e-3) / tan_y, 9).astype(np.float32)
    inv = (np.abs(x) < 1) & (np.abs(y) < 1)
    h, w = res.shape[:2]
    src = cv2.remap(res, (x + 1) / 2 * w - 0.5, (1 - y) / 2 * h - 0.5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    edge = np.clip((1 - np.maximum(np.abs(x), np.abs(y))) / feather, 0, 1)
    wgt = (inv * edge * (1 - known)).astype(np.float32)
    if protect is not None: wgt *= (1 - protect)
    pano[:] = (pano * (1 - wgt[..., None]) + src * wgt[..., None]).astype(np.uint8)
    known[:] = np.maximum(known, (inv & (edge > 0.98)).astype(np.float32))
    return float(inv.mean())

# --- fal.ai (cached) -----------------------------------------------------------------------------
def data_uri(arr, fmt='PNG'):
    b = io.BytesIO(); Image.fromarray(arr).save(b, fmt); return f"data:image/{fmt.lower()};base64," + base64.b64encode(b.getvalue()).decode()
def fal(endpoint, payload, cache, size=None):
    if os.path.exists(cache):
        return np.array(Image.open(cache).convert('RGB')), False
    if os.environ.get('DRY'):
        raise SystemExit('DRY: would call ' + endpoint)
    req = urllib.request.Request('https://fal.run/' + endpoint, data=json.dumps({**payload, 'sync_mode': True, 'output_format': 'png'}).encode(),
        headers={'Authorization': 'Key ' + os.environ['FAL_KEY'], 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=600) as r:
        out = json.load(r)
    url = (out.get('images') or [out.get('image')])[0]['url']
    raw = base64.b64decode(url.split(',', 1)[1]) if url.startswith('data:') else urllib.request.urlopen(url, timeout=180).read()
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    if size: im = im.resize(size, Image.LANCZOS)
    im.save(cache)
    return np.array(im), True

NEGATIVE = ('museum, art gallery, exhibition, framed pictures hanging on the walls, picture frames, gallery spotlights, '
            'track lighting, modern architecture, photograph, photorealistic render, text, letters, words, signature, '
            'watermark, people, figures, crowd, animals, blurry, distorted perspective')
def expand(img, canvas, at, prompt, cache):
    """Bria Expand: put `img` at `at` (x, y) inside a canvas of size `canvas` (w, h) and paint the rest"""
    return fal('fal-ai/bria/expand', {'image_url': data_uri(img), 'canvas_size': list(canvas), 'original_image_size': [img.shape[1], img.shape[0]],
               'original_image_location': list(at), 'prompt': prompt, 'negative_prompt': NEGATIVE, 'seed': 7}, cache, size=tuple(canvas))

def find_work(wid):
    own = os.path.join(HERE, 'rooms', wid, 'work.json')
    if os.path.exists(own): return json.load(open(own))
    for c in json.load(open(os.path.join(SITE, 'js/collection.json'))):
        if c['id'] == wid: return {**c, 'file': f'assets/paintings/v2/{wid}.jpg'}
    raise SystemExit('unknown ' + wid)

def main(wid):
    w = find_work(wid)
    out = os.path.join(HERE, 'rooms', wid); paid = os.path.join(out, 'paid'); os.makedirs(paid, exist_ok=True)
    img = np.array(Image.open(os.path.join(SITE, w['file'])).convert('RGB'))
    H, W = img.shape[:2]
    # calibrated field of view (MoGe-2)
    from moge.model.v2 import MoGeModel
    dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
    m = MoGeModel.from_pretrained('Ruicheng/moge-2-vitl-normal').to(dev).eval().float()
    small = cv2.resize(img, (round(W * 1024 / max(W, H)), round(H * 1024 / max(W, H))), interpolation=cv2.INTER_AREA)
    with torch.inference_mode():
        o = m.infer(torch.tensor(small / 255, dtype=torch.float32, device=dev).permute(2, 0, 1), use_fp16=False)
    K = o['intrinsics'].cpu().numpy(); del m
    tan_x, tan_y = float(0.5 / K[0, 0]), float(0.5 / K[1, 1])
    meta = {'fov_x': math.degrees(2 * math.atan(tan_x)), 'fov_y': math.degrees(2 * math.atan(tan_y))}

    D = pano_dirs()
    pano = np.zeros((PH, PW, 3), np.uint8); known = np.zeros((PH, PW), np.float32)
    # 0 · the painting itself, full resolution, never repainted
    write_view(pano, known, D, img, 0, 0, tan_x, tan_y, feather=1e-4)
    painting_mask = known.copy()

    # 1 · outpaint the painting in its own perspective (no prompt: it only continues what it sees)
    # the expanded canvas may be at most 2560 px on a side: choose the starting size to fit
    sx, sy = OUT_TAN_X / tan_x, OUT_TAN_Y / tan_y
    base_w = int(min(2540 / sx, 2540 / sy * W / H))
    base = cv2.resize(img, (base_w, round(H * base_w / W)), interpolation=cv2.INTER_AREA)
    bh = base.shape[0]
    ex = min(2048, round((OUT_TAN_X / tan_x - 1) / 2 * base_w)); ey = min(2048, round((OUT_TAN_Y / tan_y - 1) / 2 * bh))
    scene = open(os.path.join(out, 'scene.txt')).read().strip()
    ext, spent = expand(base, (base_w + 2 * ex, bh + 2 * ey), (ex, ey), scene, os.path.join(paid, 'expand_front.png'))
    calls = int(spent)
    etx, ety = tan_x * (base_w + 2 * ex) / base_w, tan_y * (bh + 2 * ey) / bh
    write_view(pano, known, D, ext, 0, 0, etx, ety, feather=0.06, protect=painting_mask)
    meta['outpaint_fov'] = [math.degrees(2 * math.atan(etx)), math.degrees(2 * math.atan(ety))]
    print('stage 1 outpaint', meta['outpaint_fov'], 'paid' if spent else 'cached', flush=True)

    # 2 · the far sides: seen from each side, the known part of the room continues outwards
    #     (outpaint again: no prompt, so no text and no change of style). No steep up/down views:
    #     the viewer only lets you look up and down a little, so the poles are never needed.
    TV = math.tan(math.radians(50))                          # side views: 100° × 100°
    for side in (1, -1):
        yaw = 78 * side
        d = view_dirs(0 * yaw + yaw, 0, VIEW, VIEW, TV, TV)
        view = sample(pano, d)
        kn = sample(known[..., None].repeat(3, -1), d)[..., 0] > 0.5
        cols = kn.mean(0)
        # the widest strip of columns on the front side that is fully known over a band of rows
        rows = np.where(kn[:, VIEW // 4 if side > 0 else 3 * VIEW // 4])[0]
        y0, y1 = (rows.min() + 4, rows.max() - 4) if len(rows) else (VIEW // 4, 3 * VIEW // 4)
        band = kn[y0:y1].all(0)
        if side > 0:
            xk = int(np.argmin(band)) if not band.all() else VIEW
            crop = view[y0:y1, :xk]; pad = dict(expand_left=0, expand_right=VIEW - xk)
        else:
            xk = VIEW - int(np.argmin(band[::-1])) if not band.all() else 0
            crop = view[y0:y1, xk:]; pad = dict(expand_left=xk, expand_right=0)
        if crop.shape[1] < 64: continue
        res, spent = expand(crop, (VIEW, VIEW), (pad['expand_left'], int(y0)), scene, os.path.join(paid, f'expand_side_{side}.png'))
        calls += int(spent)
        write_view(pano, known, D, res, yaw, 0, TV, TV, feather=0.08, protect=painting_mask)
        print(f'stage 2 side {side}: kept {xk if side > 0 else VIEW - xk}px of the room, rows {y0}-{y1}', 'paid' if spent else 'cached', flush=True)

    # 3 · any small gap left inside what can be seen (|yaw| ≤ 130°, |pitch| ≤ 60°): LaMa, locally
    vis = np.zeros((PH, PW), bool)
    u0, u1 = int(PW * (0.5 - 130 / 360)), int(PW * (0.5 + 130 / 360)); v0, v1 = int(PH * (30 / 180)), int(PH * (150 / 180))
    vis[v0:v1, u0:u1] = True
    gap = vis & (known < 0.5)
    if gap.any():
        sys.path.insert(0, HERE)
        from reconstruct import inpaint
        sub = pano[v0:v1, u0:u1].copy(); g = gap[v0:v1, u0:u1]
        sub = inpaint(sub, cv2.dilate(g.astype(np.uint8), np.ones((7, 7), np.uint8)), max_side=1536)
        pano[v0:v1, u0:u1][g] = sub[g]; known[gap] = 1
        print(f'stage 3 local fill of {gap.mean():.1%} of the panorama', flush=True)
    meta['view_limits'] = {'yaw': 90, 'pitch': 30}

    Image.fromarray(pano).save(os.path.join(out, 'pano.jpg'), quality=94)
    Image.fromarray((known * 255).astype(np.uint8)).save(os.path.join(out, 'known.png'))
    Image.fromarray((painting_mask * 255).astype(np.uint8)).save(os.path.join(out, 'painting_mask.png'))
    meta.update({'paid_calls_this_run': calls, 'title': w['title'], 'artist': w['artist'], 'date': w['date'],
                 'look': w.get('look'), 'palette': w.get('palette'), 'parts': w.get('parts', [])})
    json.dump(meta, open(os.path.join(out, 'meta.json'), 'w'), indent=1)
    print('done', wid, {k: meta[k] for k in ('fov_x', 'paid_calls_this_run')})

if __name__ == '__main__':
    main(sys.argv[1])
