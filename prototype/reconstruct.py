"""Painting → explorable 3D world (prototype, independent of the website).

The painting is the ground truth. The world is built so that, seen from the painter's eye,
it renders back to the painting pixel for pixel, and away from it is solid geometry.

  1. camera      MoGe-2 (monocular geometry) predicts a metric point map, normals and the field
                 of view; a ground plane fitted to upward-facing points gives horizon, tilt and
                 the painter's eye height (the world is levelled so the ground is y = 0)
  2. beyond the frame
                 the canvas is extended on every side with LaMa (in the painting's own textures)
                 and its geometry predicted with the same camera, scale-aligned to the original;
                 the original pixels are never touched
  3. layers      the surface is cut where depth jumps (no rubber sheets between a figure and the
                 wall behind it). Foreground objects (pieces whose border is nearer than what is
                 around them, and every detected animal) are lifted out; only the regions they
                 hide are inpainted (LaMa) and given geometry → a hidden background layer
  4. texture     every layer is textured by projecting the image from the painter's camera
                 (projective texturing in the viewer), so the original view is exact
  5. animals     each animal's 3D position and extent from its cut-out mask (collection.json)

Usage: python reconstruct.py <work-id> [<work-id> ...]
Writes worlds/<id>/scene.json, layer*.bin, tex*.jpg
"""
import json, os, sys, time, math
import numpy as np, cv2, torch
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
MARGIN = 0.32           # canvas extension on each side (fraction of the painting)
STEP = 3                # mesh grid step in pixels (of the working resolution)
WORK = 1280             # long side of the working resolution (texture keeps full resolution)

_moge = _lama = None
def moge():
    global _moge
    if _moge is None:
        from moge.model.v2 import MoGeModel
        _moge = MoGeModel.from_pretrained('Ruicheng/moge-2-vitl-normal').to(dev).eval().float()
    return _moge
def lama():
    global _lama
    if _lama is None:
        from simple_lama_inpainting.utils import download_model
        from simple_lama_inpainting.models.model import LAMA_MODEL_URL
        _lama = torch.jit.load(download_model(LAMA_MODEL_URL), map_location='cpu').eval()
    return _lama

def inpaint(img, mask, max_side=1024):
    """LaMa at a size it handles well; only masked pixels change."""
    from simple_lama_inpainting.utils import prepare_img_and_mask
    H, W = mask.shape
    k = min(1.0, max_side / max(H, W))
    small = Image.fromarray(img).resize((int(W * k) // 8 * 8, int(H * k) // 8 * 8), Image.LANCZOS)
    m = Image.fromarray((mask * 255).astype(np.uint8)).resize(small.size, Image.NEAREST)
    a, b = prepare_img_and_mask(small, m, torch.device('cpu'))
    with torch.inference_mode():
        out = lama()(a, b)[0].permute(1, 2, 0).numpy()
    out = cv2.resize(np.clip(out * 255, 0, 255).astype(np.uint8)[:small.size[1], :small.size[0]], (W, H), interpolation=cv2.INTER_CUBIC)
    res = img.copy(); res[mask > 0] = out[mask > 0]
    return res

@torch.inference_mode()
def geometry(img, fov_x=None):
    x = torch.tensor(img / 255, dtype=torch.float32, device=dev).permute(2, 0, 1)
    o = moge().infer(x, use_fp16=False, fov_x=fov_x)
    o = {k: v.cpu().numpy() for k, v in o.items()}
    # invalid pixels (sky) come back as inf: keep them finite, the mask says they are invalid
    bad = ~np.isfinite(o['depth']) | ~o['mask'].astype(bool)
    o['mask'] = o['mask'].astype(bool) & ~bad
    o['points'] = np.nan_to_num(o['points'], nan=0, posinf=0, neginf=0); o['points'][bad] = 0
    o['depth'] = np.nan_to_num(o['depth'], nan=1, posinf=1, neginf=1); o['depth'][bad] = 1
    o['normal'] = np.nan_to_num(o['normal'])
    return o

_da = None
def relative_geometry(img, fov_x):
    """for flat-looking pictures (abstract, decorative, a painted surface): Depth Anything V2's
    relative depth of the painted forms, placed in a spatial range along the calibrated camera's rays"""
    global _da
    if _da is None:
        from transformers import pipeline
        _da = pipeline('depth-estimation', model='depth-anything/Depth-Anything-V2-Small-hf', device=dev)
    H, W = img.shape[:2]
    small = Image.fromarray(img); small.thumbnail((768, 768))
    d = np.array(_da(small)['predicted_depth'].squeeze().cpu(), dtype=np.float32)
    d = cv2.resize(d, (W, H), interpolation=cv2.INTER_CUBIC)
    d = (d - np.percentile(d, 1)) / (np.percentile(d, 99) - np.percentile(d, 1) + 1e-6)
    d = np.clip(d, 0, 1)
    near, far = 2.0, 14.0
    depth = 1 / (1 / far + (1 / near - 1 / far) * d)        # inverse-depth ramp: near forms near, far forms far
    fx = 0.5 / math.tan(math.radians(fov_x) / 2) * W
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    pts = np.stack([(xx + 0.5 - W / 2) / fx * depth, (yy + 0.5 - H / 2) / fx * depth, depth], -1)
    gy, gx = np.gradient(depth)
    nrm = np.stack([-gx * fx / depth, -gy * fx / depth, -np.ones_like(depth)], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    K = np.array([[fx / W, 0, 0.5], [0, fx / H, 0.5], [0, 0, 1]], np.float32)
    return {'points': pts, 'depth': depth, 'normal': nrm, 'mask': np.ones((H, W), bool), 'intrinsics': K}

def fov_from_K(K):            # normalised intrinsics → horizontal fov (degrees)
    return math.degrees(2 * math.atan(0.5 / K[0, 0]))

def align_scale(d_new, d_ref, m):
    """scale that makes d_new agree with d_ref on mask m (robust, in log space)"""
    r = np.log(d_ref[m]) - np.log(d_new[m])
    r = r[np.isfinite(r)]
    return float(np.exp(np.median(r))) if len(r) else 1.0

def fit_ground(points, normals, valid):
    """RANSAC plane on points whose normal faces up (OpenCV camera: up = -y)."""
    H, W = valid.shape
    cand = valid & (normals[..., 1] < -0.75)
    cand[: int(H * 0.35)] = False                      # the ground is low in the picture
    P = points[cand]
    if len(P) < 500:                                   # no visible ground: assume level camera, ground under the lowest points
        y = np.percentile(points[valid][:, 1], 97)     # OpenCV y points down: the ground is at +y
        return np.array([0, -1.0, 0]), float(y), 0.0
    P = P[np.random.default_rng(0).choice(len(P), min(len(P), 20000), replace=False)]
    best, bn, bd = 0, None, None
    rng = np.random.default_rng(1)
    for _ in range(400):
        a, b, c = P[rng.choice(len(P), 3, replace=False)]
        n = np.cross(b - a, c - a); ln = np.linalg.norm(n)
        if ln < 1e-9: continue
        n /= ln
        if n[1] > 0: n = -n
        if n[1] > -0.7: continue
        d = -n @ a
        inl = np.abs(P @ n + d) < 0.03 * np.median(np.linalg.norm(P, axis=1))
        if inl.sum() > best: best, bn, bd = inl.sum(), n, d
    if bn is None:                                     # nothing level enough: a level camera over the lowest points
        y = np.percentile(points[valid][:, 1], 97)
        return np.array([0, -1.0, 0]), float(y), 0.0
    # refine on inliers
    inl = np.abs(P @ bn + bd) < 0.03 * np.median(np.linalg.norm(P, axis=1))
    Q = P[inl]; c = Q.mean(0)
    u, s, vt = np.linalg.svd(Q - c); n = vt[2]
    if n[1] > 0: n = -n
    return n, -n @ c, float(inl.mean())

def world_from_camera(n, d):
    """level world from OpenCV camera space: ground normal n (pointing up) → +y, ground at y = 0,
    world z points back towards the painter (the painter looks along -z); camera at height d."""
    y = n / np.linalg.norm(n)
    z = np.array([0, 0, -1.0]); z = z - y * (z @ y); z /= np.linalg.norm(z)
    x = np.cross(y, z)
    M = np.eye(4); M[:3, :3] = np.stack([x, y, z]); M[1, 3] = d
    return M, float(d)

def depth_edges(depth, rtol=0.035):
    """pixels next to a jump in depth (relative), from a 3x3 min/max of log depth"""
    lg = np.log(np.maximum(depth, 1e-6)).astype(np.float32)
    k = np.ones((3, 3), np.uint8)
    return (cv2.dilate(lg, k) - cv2.erode(lg, k)) > math.log1p(rtol)

def occluders(depth, valid, edges, animal_mask, max_frac=0.35):
    """foreground pieces: components (cut at depth edges) that are nearer than their surroundings"""
    H, W = depth.shape
    lab_in = (valid & ~edges).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(lab_in, 4)
    fg = np.zeros((H, W), bool)
    for i in range(1, n):
        area = st[i, cv2.CC_STAT_AREA]
        if area < 0.0004 * H * W or area > max_frac * H * W: continue
        comp = lab == i
        ring = cv2.dilate(comp.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool) & ~comp & valid
        if ring.sum() < 20: continue
        inner = np.median(depth[comp]); outer = np.median(depth[ring])
        if outer > inner * 1.06: fg |= comp
    fg |= animal_mask
    return fg

def grid_mesh(points, keep, step):
    """triangles over a regular pixel grid; a triangle is kept only if all its corners are kept"""
    H, W = keep.shape
    ys = np.arange(0, H, step); xs = np.arange(0, W, step)
    gy, gx = np.meshgrid(ys, xs, indexing='ij')
    P = points[gy, gx].reshape(-1, 3).astype(np.float32)
    K = keep[gy, gx]
    h, w = K.shape
    idx = np.arange(h * w).reshape(h, w)
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    ka, kb, kc, kd = K[:-1, :-1], K[:-1, 1:], K[1:, :-1], K[1:, 1:]
    t1 = np.stack([a, c, b], -1)[ka & kc & kb]
    t2 = np.stack([b, c, d], -1)[kb & kc & kd]
    F = np.concatenate([t1, t2]).astype(np.uint32)
    used = np.unique(F)
    remap = -np.ones(len(P), np.int64); remap[used] = np.arange(len(used))
    return P[used], remap[F].astype(np.uint32)

def skin_only(vs, fs, v0):
    """the triangles of the full mesh that the cut mesh does not have (they touch an edge)"""
    key = lambda v: np.round(v * 1e4).astype(np.int64)
    have = {tuple(r) for r in key(v0)}
    kv = key(vs)
    inside = np.array([tuple(r) in have for r in kv])
    keepf = ~inside[fs].all(1)
    F = fs[keepf]
    used = np.unique(F); remap = -np.ones(len(vs), np.int64); remap[used] = np.arange(len(used))
    return vs[used], remap[F].astype(np.uint32)

def animal_masks(work, size, ext):
    """masks of the painted animals (from the site's cut-outs), on the extended canvas"""
    H, W = size; (oy, ox) = ext
    m = np.zeros((H + 2 * oy, W + 2 * ox), bool)
    out = []
    for p in work.get('parts', []):
        if p.get('type') != 'animal' or not p.get('file'): continue
        try: cut = Image.open(os.path.join(SITE, 'assets/paintings/v2/parts', p['file'])).convert('RGBA')
        except Exception: continue
        x0, y0, x1, y1 = p['box']
        bw, bh = max(1, int((x1 - x0) * W)), max(1, int((y1 - y0) * H))
        a = np.array(cut.resize((bw, bh)))[..., 3] > 110
        mm = np.zeros_like(m)
        X0, Y0 = int(x0 * W) + ox, int(y0 * H) + oy
        mm[Y0:Y0 + bh, X0:X0 + bw] = a[:mm[Y0:Y0 + bh, X0:X0 + bw].shape[0], :mm[Y0:Y0 + bh, X0:X0 + bw].shape[1]]
        if mm.sum() < 30: continue
        out.append((p, mm)); m |= mm
    return m, out

def reconstruct(work):
    t0 = time.time()
    wid = work['id']
    out_dir = os.path.join(HERE, 'worlds', wid); os.makedirs(out_dir, exist_ok=True)
    src = Image.open(os.path.join(SITE, work['file'])).convert('RGB')
    full = np.array(src)                                   # texture keeps the full resolution
    k = WORK / max(src.size)
    img = np.array(src.resize((round(src.size[0] * k), round(src.size[1] * k)), Image.LANCZOS)) if k < 1 else full.copy()
    H, W = img.shape[:2]

    # 1 · camera and geometry of the painting itself
    g0 = geometry(img)
    K0 = g0['intrinsics'].astype(np.float64)
    fov = fov_from_K(K0)
    log = {'fov_x': round(fov, 2)}
    # a picture the geometry model reads as a flat painted surface (abstract, decorative):
    # interpret its painted forms in depth instead (relative depth), with the same camera
    dv = g0['depth'][g0['mask']]
    flat = len(dv) == 0 or np.percentile(dv, 95) / max(1e-6, np.percentile(dv, 5)) < 1.35
    geom = (lambda im, fov_x=None: relative_geometry(im, fov_x or fov)) if flat else geometry
    if flat:
        g0 = relative_geometry(img, fov); K0 = g0['intrinsics'].astype(np.float64)
        log['interpretation'] = 'relative depth (flat picture)'

    # 2 · beyond the frame: extend the canvas, predict it with the same camera
    ox, oy = int(W * MARGIN), int(H * MARGIN)
    EH, EW = H + 2 * oy, W + 2 * ox
    ext = np.zeros((EH, EW, 3), np.uint8); ext[oy:oy + H, ox:ox + W] = img
    unknown = np.ones((EH, EW), np.uint8); unknown[oy:oy + H, ox:ox + W] = 0
    ext = inpaint(ext, unknown)
    fov_e = math.degrees(2 * math.atan(math.tan(math.radians(fov) / 2) * EW / W))
    ge = geom(ext, fov_x=fov_e)
    inner = np.zeros((EH, EW), bool); inner[oy:oy + H, ox:ox + W] = True
    m_al = inner.copy(); m_al[oy:oy + H, ox:ox + W] &= g0['mask'].astype(bool)
    m_al &= ge['mask'].astype(bool)
    s = align_scale(ge['depth'], np.pad(g0['depth'], ((oy, oy), (ox, ox)), constant_values=1), m_al)
    # a smooth scale field, not one number: exact agreement at the frame, easing outwards to the
    # global scale (the extension continues the painted geometry without a step at the border)
    ref = np.pad(g0['depth'], ((oy, oy), (ox, ox)), constant_values=1)
    lr = np.zeros((EH, EW), np.float32); lr[m_al] = (np.log(ref[m_al]) - np.log(ge['depth'][m_al])).astype(np.float32)
    known = m_al.astype(np.float32)
    field = np.full((EH, EW), math.log(s), np.float32)
    for r in (151, 61, 21):                                  # normalised blur = smooth extrapolation
        num = cv2.GaussianBlur(lr * known, (0, 0), r / 3); den = cv2.GaussianBlur(known, (0, 0), r / 3)
        f = np.where(den > 1e-3, num / np.maximum(den, 1e-3), math.log(s))
        w = np.clip(den * 4, 0, 1); field = field * (1 - w) + f * w
    sf = np.exp(field)[..., None]
    P = ge['points'] * sf; D = ge['depth'] * sf[..., 0]; N = ge['normal']; V = ge['mask'].astype(bool)
    # inside the frame: the painting's own geometry, feathered into the extension at the border
    feather = np.zeros((EH, EW), np.float32); feather[oy:oy + H, ox:ox + W] = 1
    feather = cv2.blur(cv2.erode(feather, np.ones((25, 25), np.uint8)), (25, 25))
    P0 = np.zeros_like(P); P0[oy:oy + H, ox:ox + W] = g0['points']
    D0 = np.ones_like(D); D0[oy:oy + H, ox:ox + W] = g0['depth']
    V0 = np.zeros_like(V); V0[oy:oy + H, ox:ox + W] = g0['mask'].astype(bool)
    f = (feather * V0)[..., None]
    P = P * (1 - f) + P0 * f; D = D * (1 - f[..., 0]) + D0 * f[..., 0]
    N0 = np.zeros_like(N); N0[oy:oy + H, ox:ox + W] = g0['normal']; N = N * (1 - f) + N0 * f
    V = V | V0
    log['ext_scale'] = round(s, 3)

    # sky / invalid: a far shell along each pixel's ray, so the backdrop stays continuous
    far = float(np.percentile(D[V], 99.5)) * 1.6
    rays = np.zeros_like(P)
    fx = 0.5 / math.tan(math.radians(fov_e) / 2) * EW
    yy, xx = np.mgrid[0:EH, 0:EW].astype(np.float32)
    rays[..., 0] = (xx + 0.5 - EW / 2) / fx; rays[..., 1] = (yy + 0.5 - EH / 2) / fx; rays[..., 2] = 1
    rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
    sky = ~V
    P[sky] = rays[sky] * far; D[sky] = P[sky][:, 2]

    # ground plane → a level world
    if flat:   # no painted ground to measure: a level camera above the lowest painted forms
        n, d, ground_frac = np.array([0, -1.0, 0]), float(np.percentile(P[V & inner][:, 1], 97)), 0.0
    else:
        n, d, ground_frac = fit_ground(P, N, V & inner)
    M, eye = world_from_camera(n, d)
    log.update({'eye_height_m': round(eye, 2), 'ground_inliers': round(ground_frac, 2)})

    # 3 · layers: cut at depth edges; foreground pieces lifted out; only what they hide is inpainted
    edges = depth_edges(D) & V
    amask, animals = animal_masks(work, (H, W), (oy, ox))
    fg = occluders(D, V, edges, amask)
    # the near side of every depth edge also hides something: the background continues under it
    lg = np.log(np.maximum(D, 1e-6)).astype(np.float32)
    near = edges & (lg < cv2.dilate(lg, np.ones((5, 5), np.uint8)) - math.log1p(0.02))
    hidden = cv2.dilate((fg | near).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    bg_img = inpaint(ext, hidden.astype(np.uint8))
    gb = geom(bg_img, fov_x=fov_e)
    sb = align_scale(gb['depth'], D, V & ~hidden & gb['mask'].astype(bool))
    PB = gb['points'] * sb
    # the hidden background must lie behind what hid it
    behind = (gb['depth'] * sb) > D * 1.01
    keepB = hidden & gb['mask'].astype(bool) & behind
    keepB = cv2.dilate(keepB.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & gb['mask'].astype(bool)
    log['hidden_px'] = int(keepB.sum())

    # 4 · meshes (camera space; the viewer textures them by projection from the painter's eye)
    keep0 = np.ones((EH, EW), bool)
    keep0 &= ~cv2.dilate(edges.astype(np.uint8), np.ones((2, 2), np.uint8)).astype(bool)
    v0, f0 = grid_mesh(P, keep0, STEP)
    # the skin: the triangles that bridge each depth edge. The viewer draws them only from (almost)
    # the painter's own line of sight, where they are exactly the painting; aside, they vanish.
    vs, fs = grid_mesh(P, V | sky, STEP)
    vs, fs = skin_only(vs, fs, v0)
    vb, fb = grid_mesh(PB, keepB, STEP)
    # textures: the extended canvas at full resolution in the middle (the painting itself)
    KF = full.shape[1] / W
    tex = cv2.resize(ext, (round(EW * KF), round(EH * KF)), interpolation=cv2.INTER_CUBIC)
    OX, OY = round(ox * KF), round(oy * KF)
    tex[OY:OY + full.shape[0], OX:OX + full.shape[1]] = full
    texB = cv2.resize(bg_img, (tex.shape[1], tex.shape[0]), interpolation=cv2.INTER_CUBIC)
    texB[cv2.resize(keepB.astype(np.uint8), (tex.shape[1], tex.shape[0]), interpolation=cv2.INTER_NEAREST) == 0] = tex[cv2.resize(keepB.astype(np.uint8), (tex.shape[1], tex.shape[0]), interpolation=cv2.INTER_NEAREST) == 0]
    Image.fromarray(tex).save(os.path.join(out_dir, 'tex0.png'), optimize=True)
    Image.fromarray(texB).save(os.path.join(out_dir, 'tex1.jpg'), quality=90)
    Image.fromarray(full).save(os.path.join(out_dir, 'painting.png'))
    def save(name, v, f):
        with open(os.path.join(out_dir, name), 'wb') as fh:
            fh.write(np.array([len(v), len(f)], np.uint32).tobytes()); fh.write(v.astype(np.float32).tobytes()); fh.write(f.astype(np.uint32).tobytes())
    save('layer0.bin', v0, f0); save('layer1.bin', vb, fb); save('skin.bin', vs, fs)
    vc, fc = grid_mesh(P, keep0, STEP * 5)                  # a light copy for walking / visibility tests
    save('collide.bin', vc, fc)

    # 5 · animals in the world
    an = []
    Rw, tw = M[:3, :3], M[:3, 3]
    for p, mm in animals:
        pts = P[mm & V]
        if len(pts) < 20: continue
        wpts = pts @ Rw.T + tw
        lo, hi = np.percentile(wpts, 5, 0), np.percentile(wpts, 95, 0)
        an.append({'kind': p['kind'], 'file': p['file'], 'min': lo.round(3).tolist(), 'max': hi.round(3).tolist(),
                   'center': ((lo + hi) / 2).round(3).tolist()})
    scene = {
        'id': wid, 'title': work.get('title', wid), 'artist': work.get('artist', ''), 'date': work.get('date', ''),
        'painting': {'w': full.shape[1], 'h': full.shape[0]},
        'texture': {'w': tex.shape[1], 'h': tex.shape[0], 'ox': OX, 'oy': OY},
        # normalised projection of the texture (extended canvas): u = fx * x / z + cx (OpenCV camera)
        'proj': {'fx': K0[0, 0] * full.shape[1] / tex.shape[1], 'fy': K0[1, 1] * full.shape[0] / tex.shape[0],
                 'cx': (OX + K0[0, 2] * full.shape[1]) / tex.shape[1], 'cy': (OY + K0[1, 2] * full.shape[0]) / tex.shape[0]},
        'fov_x': fov, 'fov_y': math.degrees(2 * math.atan(math.tan(math.radians(fov) / 2) * H / W)),
        'worldFromCamera': M.tolist(), 'eye': eye,
        'layers': [{'file': 'layer0.bin', 'tex': 'tex0.png'}, {'file': 'layer1.bin', 'tex': 'tex1.jpg'}],
        'skin': 'skin.bin',
        'animals': an, 'far': far, 'log': log,
    }
    json.dump(scene, open(os.path.join(out_dir, 'scene.json'), 'w'), indent=1)
    log.update({'verts': len(v0) + len(vb), 'animals': len(an), 'seconds': round(time.time() - t0, 1)})
    print(wid, log, flush=True)
    return scene

def find_work(wid):
    col = json.load(open(os.path.join(SITE, 'js/collection.json')))
    for c in col:
        if c['id'] == wid: return {**c, 'file': f"assets/paintings/v2/{wid}.jpg"}
    orig = json.load(open(os.path.join(SITE, 'js/originals.json')))
    files = {'eden': 'garden-of-eden', 'hicks': 'peaceable-kingdom', 'marc': 'fate-of-the-animals'}
    titles = {'eden': 'The Garden of Eden with the Fall of Man', 'hicks': 'Peaceable Kingdom', 'marc': 'Fate of the Animals'}
    if wid in orig: return {**orig[wid], 'id': wid, 'title': titles[wid], 'file': f"assets/paintings/hd/{files[wid]}.jpg"}
    raise SystemExit('unknown work ' + wid)

if __name__ == '__main__':
    done = []
    for wid in sys.argv[1:]:
        done.append(reconstruct(find_work(wid)))
    idx = os.path.join(HERE, 'worlds', 'index.json')
    have = json.load(open(idx)) if os.path.exists(idx) else []
    have = [h for h in have if h['id'] not in {d['id'] for d in done}] + [{'id': d['id'], 'title': d['title'], 'artist': d['artist']} for d in done]
    json.dump(have, open(idx, 'w'), indent=1)
