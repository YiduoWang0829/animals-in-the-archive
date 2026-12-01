"""Panorama (rooms/<id>/pano.jpg) → a 3D room you can stand in (prototype).

  · MoGe-2 in panorama mode (the panorama split into 90° views, predicted, merged) gives the
    distance of every direction; the room is a mesh over the visible part of the panorama
    (|yaw| ≤ 135°), cut where depth jumps, textured by the panorama itself.
  · the floor: a RANSAC plane through points below the horizon whose normals face up; the room
    is levelled so the floor is y = 0 (metres, three.js axes: x right, y up, -z = the painting).
  · where the animal may walk: a top-down grid, floor cells free, cells with furniture / walls
    (points 5 cm – 1.6 m above the floor) blocked.
  · the painted animals: each cut-out's centre and feet, through the painting's camera, into the room.
Writes rooms/<id>/room.bin (mesh), room.json, walk.png (top-down walk map).
"""
import json, math, os, sys
import numpy as np, cv2, torch
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
dev = 'mps' if torch.backends.mps.is_available() else 'cpu'

def erase(img, mask, cache):
    """remove what the mask covers: Bria's eraser (fal.ai, $0.04, made for taking objects out
    without inventing new ones; cached), else LaMa locally. Only masked pixels change, softly."""
    import panorama as PN
    from reconstruct import inpaint
    h, w = mask.shape
    if os.environ.get('FAL_KEY') or os.path.exists(cache):
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        k = min(1.0, 2048 / max(h, w)); sw, sh = int(w * k), int(h * k)
        small = cv2.resize(img, (sw, sh), interpolation=cv2.INTER_AREA)
        sm = cv2.resize(mask * 255, (sw, sh), interpolation=cv2.INTER_NEAREST)
        res, paid = PN.fal('fal-ai/bria/eraser', {'image_url': PN.data_uri(small), 'mask_url': PN.data_uri(sm), 'mask_type': 'manual'}, cache)
        if paid: print('  paid: bria eraser $0.04', flush=True)
        res = cv2.resize(res, (w, h), interpolation=cv2.INTER_CUBIC)
    else:
        res = inpaint(img, mask, max_side=1600)
    a = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 2)[..., None]
    return (img * (1 - a) + res * a).astype(np.uint8)

def main(wid):
    out = os.path.join(HERE, 'rooms', wid)
    meta = json.load(open(os.path.join(out, 'meta.json')))
    pano = np.array(Image.open(os.path.join(out, 'pano.jpg')).convert('RGB'))
    # the painted figures stand up on their own: lift them out of the panorama, repaint the hall
    # behind them (LaMa), and build the room from the cleaned panorama
    # the standing figures (cutout.py, high resolution) come out of the painting; only the places
    # they covered are repainted (LaMa, each group of figures on its own crop, at high resolution).
    # Everything else, the back room, the street, keeps the painter's own pixels.
    figs = json.load(open(os.path.join(out, 'figures.json')))
    hi = np.array(Image.open(os.path.join(out, 'hires', 'painting.jpg')).convert('RGB'))
    hH, hW = hi.shape[:2]
    sys.path.insert(0, HERE); from reconstruct import inpaint
    import panorama as PN
    union = np.zeros((hH, hW), np.uint8)
    for f in figs:
        union |= (cv2.imread(os.path.join(out, 'figures', f['name'] + '_mask.png'), 0) > 20).astype(np.uint8)
    hole = cv2.dilate(union, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (27, 27)))
    plate = hi.copy()
    nc, cc, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(hole, np.ones((61, 61), np.uint8)), 8)
    for c in range(1, nc):
        x, y, w, h = st[c, :4]
        x0, y0, x1, y1 = max(0, x - 120), max(0, y - 120), min(hW, x + w + 120), min(hH, y + h + 120)
        sub = hole[y0:y1, x0:x1] * (cc[y0:y1, x0:x1] == c)
        plate[y0:y1, x0:x1] = erase(plate[y0:y1, x0:x1].copy(), sub, os.path.join(out, 'paid', f'erase27_{c}.png'))
    # what you see of the painting is seen from the painter's eye (you turn your head, you never
    # walk), so the figures stay exactly where they were painted: the plate keeps the painter's own
    # figures, untouched; the repainted hall is only for the room around them. (Showing the repainted
    # hall left a pale outline round each figure: the eraser repaints a band brighter than the wall.)
    Image.fromarray(hi).save(os.path.join(out, 'plate_hi.jpg'), quality=93)
    # the panorama around it gets the same cleaned painting (it was made with the painting at yaw 0)
    sys.path.insert(0, HERE)
    import panorama as PN
    tx, ty = math.tan(math.radians(meta['fov_x'] / 2)), math.tan(math.radians(meta['fov_y'] / 2))
    pw = int(round(pano.shape[1] * meta['fov_x'] / 360 * 1.6))
    small_plate = cv2.resize(plate, (pw, int(pw * hH / hW)), interpolation=cv2.INTER_AREA)
    Dp = PN.pano_dirs()
    PN.write_view(pano, np.zeros(pano.shape[:2], np.float32), Dp, small_plate, 0, 0, tx, ty, feather=1e-4)
    del Dp
    Image.fromarray(pano).save(os.path.join(out, 'pano_clean.jpg'), quality=94)
    print('lifted', len(figs), 'figures; plate repainted', flush=True)
    from moge.model.v2 import MoGeModel
    from moge.utils.panorama import get_panorama_cameras, split_panorama_image, merge_panorama_depth, spherical_uv_to_directions
    import utils3d_moge as utils3d
    m = MoGeModel.from_pretrained('Ruicheng/moge-2-vitl-normal').to(dev).eval().float()
    small = cv2.resize(pano, (3072, 1536), interpolation=cv2.INTER_AREA)
    tx, ty = math.tan(math.radians(meta['fov_x'] / 2)), math.tan(math.radians(meta['fov_y'] / 2))
    ext, intr = get_panorama_cameras()
    views = split_panorama_image(small, ext, intr, 512)
    dists, masks = [], []
    with torch.inference_mode():
        for i in range(0, len(views), 4):
            t = torch.tensor(np.stack(views[i:i + 4]) / 255, dtype=torch.float32, device=dev).permute(0, 3, 1, 2)
            o = m.infer(t, fov_x=torch.full((t.shape[0],), 90.0, device=dev), apply_mask=False, use_fp16=False)
            dists += list(o['points'].norm(dim=-1).cpu().numpy()); masks += list(o['mask'].cpu().numpy())
    W, H = 1024, 512
    dist, dmask = merge_panorama_depth(W, H, dists, masks, list(ext), intr)
    dist = dist.astype(np.float32)
    uv = utils3d.np.uv_map(H, W)
    dirs = spherical_uv_to_directions(uv).astype(np.float32)          # MoGe: z up, the painting at -x
    P = dirs * dist[..., None]
    # MoGe axes → three.js axes: x = right (MoGe y), y = up (MoGe z), z = back (MoGe x)
    P = np.stack([P[..., 1], P[..., 2], P[..., 0]], -1)
    D = np.stack([dirs[..., 1], dirs[..., 2], dirs[..., 0]], -1)
    # what can be seen: the front ±135°
    yaw = np.degrees(np.arctan2(D[..., 0], -D[..., 2]))
    pitch = np.degrees(np.arcsin(np.clip(D[..., 1], -1, 1)))
    vis = (np.abs(yaw) <= 135) & (np.abs(pitch) <= 80) & dmask

    # the floor plane, at whatever tilt: a painter often looks a little down (or up), so the ground
    # need not be level in the panorama's frame. RANSAC on points below the horizon whose surface
    # faces up; then the whole room is turned so that this plane is level (R: panorama → room).
    gy, gx = np.gradient(P, axis=(0, 1))
    N = np.cross(gx, gy); N /= np.linalg.norm(N, axis=-1, keepdims=True) + 1e-9
    N[N[..., 1] < 0] *= -1
    # only ground the painter painted (inside the picture's frame): grown areas and hillsides mislead
    fx_ = math.tan(math.radians(meta['fov_x'] / 2)); fy_ = math.tan(math.radians(meta['fov_y'] / 2))
    zf = np.maximum(-D[..., 2], 1e-6)
    inpaint_ = (D[..., 2] < 0) & (np.abs(D[..., 0] / zf) < fx_) & (np.abs(D[..., 1] / zf) < fy_)
    cand = vis & inpaint_ & (pitch < -3) & (N[..., 1] > 0.6)
    print('ground candidates: painted', int(inpaint_.sum()), 'below', int((inpaint_ & (pitch < -3)).sum()), 'facing up', int(cand.sum()), flush=True)
    if cand.sum() < 300: cand = vis & (pitch < -3) & (N[..., 1] > 0.6) & (np.abs(yaw) < 60)
    Q = P[cand]
    rng = np.random.default_rng(0)
    best, bn, bd = 0, np.array([0.0, 1.0, 0.0]), None
    for _ in range(600):
        a, b, c = Q[rng.integers(len(Q), size=3)]
        n = np.cross(b - a, c - a); ln = np.linalg.norm(n)
        if ln < 1e-9: continue
        n /= ln
        if n[1] < 0: n = -n
        if n[1] < 0.966: continue                                        # tilted more than 15°: not the ground
        dd = -np.dot(n, a)
        inl = int((np.abs(Q @ n + dd) < 0.02 * np.linalg.norm(Q, axis=1)).sum())
        if inl > best: best, bn, bd = inl, n, dd
    # refine with all inliers (least squares)
    dd0 = bd if bd is not None else np.median(-(Q @ bn))
    I = Q[np.abs(Q @ bn + dd0) < 0.02 * np.linalg.norm(Q, axis=1)]
    c0 = I.mean(0); _, _, vt = np.linalg.svd(I - c0, full_matrices=False); n = vt[2]
    if n[1] < 0: n = -n
    if n[1] < 0.966: n = bn
    up = np.array([0.0, 1.0, 0.0]); v = np.cross(n, up); sn = np.linalg.norm(v); cs = float(np.dot(n, up))
    if sn > 1e-6:
        vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        ROT = np.eye(3) + vx + vx @ vx * ((1 - cs) / sn ** 2)
    else:
        ROT = np.eye(3)
    tilt = math.degrees(math.acos(min(1.0, cs)))
    P = P @ ROT.T; D = D @ ROT.T
    floor_y = float(np.median((I @ ROT.T)[:, 1]))
    print(f'ground tilted {tilt:.1f}° in the panorama: levelled', flush=True)
    P[..., 1] -= floor_y                                                  # floor at y = 0
    # a single image has no absolute scale: set it so the painter stood with his eye at 1.55 m
    # its height: from a figure of known size when the spec gives one (the nurse ≈ 1.62 m), else 1.55 m
    eye = 1.55
    spec = json.load(open(os.path.join(out, 'figures_spec.json'))) if os.path.exists(os.path.join(out, 'figures_spec.json')) else {}
    ref = spec.get('scale_ref')
    if ref:
        f = next(f for f in figs if f['name'] == ref['name'])
        x0, y0, x1, y1 = f['bbox']; tx_, ty_ = math.tan(math.radians(meta['fov_x'] / 2)), math.tan(math.radians(meta['fov_y'] / 2))
        def r_(u, v):
            d = np.array([(u * 2 - 1) * tx_, (1 - v * 2) * ty_, -1.0]); return ROT @ (d / np.linalg.norm(d))
        fb_ = r_((x0 + x1) / 2, f.get('feet_v', y1)); ft_ = r_((x0 + x1) / 2, y0)
        hd = math.hypot(fb_[0], fb_[2]); hd2 = math.hypot(ft_[0], ft_[2])
        fb = fb_[1] / hd; ft = ft_[1] / hd2                                 # slopes (per unit forward)
        h1 = (ft - fb) / -fb                                               # its height when the eye is at 1
        eye = ref['height'] / h1
    if not ref and spec.get('eye'): eye = float(spec['eye'])
    k = eye / max(0.2, -floor_y)
    P *= k
    print('eye height', round(eye, 2), 'floor inliers', best, flush=True)

    # the floor around your feet. The grown panorama stops about 58° below the horizon, so right
    # around the painter's spot there is no picture; seen from an animal's low eye that would be a
    # black hole. The floor is flat: look at it from straight above (a top-down map, 5 mm a pixel,
    # coloured from the panorama wherever it shows floor), and repaint only the missing disc, where
    # the tiles' pattern is regular and easy to continue. The room's points there go onto the floor.
    known = cv2.resize(np.array(Image.open(os.path.join(out, 'known.png')).convert('L')), (W, H), interpolation=cv2.INTER_NEAREST) > 127
    below = D[..., 1] < -0.05
    hit = np.where(below, eye / np.maximum(-D[..., 1], 1e-3), 0)
    floorP = D * hit[..., None]; floorP[..., 1] = 0
    nearfloor = below & (~known | (pitch < -52) | ((np.abs(P[..., 1]) < 0.12) & (pitch < -35)))
    nearfloor &= (np.abs(yaw) <= 135)
    P[nearfloor] = floorP[nearfloor]
    vis = vis | nearfloor
    G, RN = 0.005, 2.4
    nn = int(2 * RN / G)
    xs = (np.arange(nn) + 0.5) * G - RN
    X, Z = np.meshgrid(xs, xs)
    dv = np.stack([X, np.full_like(X, -eye), Z], -1); dv /= np.linalg.norm(dv, axis=-1, keepdims=True)
    dv = dv @ ROT                                                      # room → panorama frame
    fu = ((1 - np.arctan2(dv[..., 0], dv[..., 2]) / (2 * np.pi)) % 1).astype(np.float32)
    fv = (np.arccos(np.clip(dv[..., 1], -1, 1)) / np.pi).astype(np.float32)
    PH, PW = pano.shape[:2]
    fmap = cv2.remap(pano, fu * PW - 0.5, fv * PH - 0.5, cv2.INTER_AREA if False else cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
    kn = cv2.remap(cv2.resize(known.astype(np.uint8), (PW, PH), interpolation=cv2.INTER_NEAREST), fu * PW, fv * PH, cv2.INTER_NEAREST) > 0
    gi_x = np.clip((fu * W).astype(int), 0, W - 1); gi_y = np.clip((fv * H).astype(int), 0, H - 1)
    sees_floor = np.abs(P[gi_y, gi_x, 1]) < 0.06
    # repaint: the disc nearer than 45° below the painter's eye (its picture there is smeared),
    # and everything on the map that is not clearly floor in the picture
    hole = (~(kn & sees_floor) | (np.hypot(X, Z) < eye * 1.05)).astype(np.uint8)
    hole = cv2.dilate(hole, np.ones((9, 9), np.uint8))
    # the disc is repainted by FLUX Fill (fal.ai, ≈ $0.05, cached) from the floor around it and a
    # plain description of that floor; LaMa when there is no key
    fcache = os.path.join(out, 'paid', 'floor_fill2.png' if tilt < 1 else f'floor_fill2_t{tilt:.0f}.png')
    if os.environ.get('FAL_KEY') or os.path.exists(fcache):
        import panorama as PN
        sm = cv2.resize(fmap, (1024, 1024), interpolation=cv2.INTER_AREA)
        mk = cv2.resize(hole * 255, (1024, 1024), interpolation=cv2.INTER_NEAREST)
        desc = spec.get('floor', 'the floor of the room, seen from straight above, continuing the same tiles')
        res, paid = PN.fal('fal-ai/flux-pro/v1/fill', {'image_url': PN.data_uri(sm), 'mask_url': PN.data_uri(mk), 'prompt': desc}, fcache)
        if paid: print('  paid: flux fill ~$0.05', flush=True)
        res = cv2.resize(res, (nn, nn), interpolation=cv2.INTER_CUBIC)
        a = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 3)[..., None]
        fmap = (fmap * (1 - a) + res * a).astype(np.uint8)
        # behind and beside you (where the picture shows walls on the map) the floor goes on: a
        # second fill of that half with floor only
        back = (Z > -0.35).astype(np.uint8)
        sm = cv2.resize(fmap, (1024, 1024), interpolation=cv2.INTER_AREA)
        mk = cv2.resize(back * 255, (1024, 1024), interpolation=cv2.INTER_NEAREST)
        res, paid = PN.fal('fal-ai/flux-pro/v1/fill', {'image_url': PN.data_uri(sm), 'mask_url': PN.data_uri(mk),
                           'prompt': desc + ', only floor tiles, nothing standing on it, no walls, no furniture'}, os.path.join(out, 'paid', 'floor_fill_back.png' if tilt < 1 else f'floor_fill_back_t{tilt:.0f}.png'))
        if paid: print('  paid: flux fill ~$0.05', flush=True)
        res = cv2.resize(res, (nn, nn), interpolation=cv2.INTER_CUBIC)
        a = cv2.GaussianBlur(back.astype(np.float32), (0, 0), 3)[..., None]
        fmap = (fmap * (1 - a) + res * a).astype(np.uint8)
    else:
        fmap = inpaint(fmap, hole, max_side=1024)
    Image.fromarray(fmap).save(os.path.join(out, 'floor.jpg'), quality=92)
    print('floor map: repainted', round(hole.mean() * 100, 1), '% around the feet', flush=True)

    # mesh over the visible panorama, cut where depth jumps
    lg = np.log(np.maximum(dist, 1e-4)).astype(np.float32)
    edge = (cv2.dilate(lg, np.ones((3, 3), np.uint8)) - cv2.erode(lg, np.ones((3, 3), np.uint8))) > math.log1p(0.06)
    # the view only turns (the eye stays where the painter stood, give or take the animal's
    # height): the room is coloured from the painter's eye, so a surface stretched across a depth
    # jump shows exactly the painting's pixels along it. No cuts, then: a cut would open a crack
    # that shows a slightly different direction.
    keep = vis
    idx = -np.ones((H, W), np.int64); idx[keep] = np.arange(keep.sum())
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    t1 = np.stack([a, c, b], -1)[(a >= 0) & (b >= 0) & (c >= 0)]
    t2 = np.stack([b, c, d], -1)[(b >= 0) & (c >= 0) & (d >= 0)]
    F = np.concatenate([t1, t2]).astype(np.uint32)
    V = P[keep].astype(np.float32)
    UV = np.stack([(uv[..., 0])[keep], (uv[..., 1])[keep]], -1).astype(np.float32)
    with open(os.path.join(out, 'room.bin'), 'wb') as fh:
        fh.write(np.array([len(V), len(F)], np.uint32).tobytes()); fh.write(V.tobytes()); fh.write(UV.tobytes()); fh.write(F.tobytes())

    # where the animal may walk: a top-down grid (10 cm cells). The ground in a cell is the median
    # height of its up-facing surface (it may slope); the cell is open when it has ground, nothing
    # stands 25 cm – 1.6 m above that ground, and the ground does not jump by more than 8 cm against
    # its neighbours (no step to sink into)
    gy2, gx2 = np.gradient(P, axis=(0, 1))
    N2 = np.cross(gx2, gy2); N2 /= np.linalg.norm(N2, axis=-1, keepdims=True) + 1e-9
    N2[N2[..., 1] < 0] *= -1
    pts = P[vis]; nrm = N2[vis]
    R = float(np.percentile(np.hypot(pts[:, 0], pts[:, 2]), 92))
    cell = 0.1; n = int(math.ceil(2 * R / cell))
    gi = lambda p: (np.clip(((p[:, 0] + R) / cell).astype(int), 0, n - 1), np.clip(((p[:, 2] + R) / cell).astype(int), 0, n - 1))
    up = nrm[:, 1] > 0.85
    xi, zi = gi(pts[up]); idx_ = zi * n + xi
    ground = np.full(n * n, np.nan, np.float32)
    order = np.argsort(idx_); ys_ = pts[up][order, 1]; ids_ = idx_[order]
    starts = np.r_[0, np.flatnonzero(np.diff(ids_)) + 1]; ends = np.r_[starts[1:], len(ids_)]
    for s0, e0 in zip(starts, ends): ground[ids_[s0]] = np.median(ys_[s0:e0])
    ground = ground.reshape(n, n)
    # fill single empty cells from their neighbours (sparse far floor), then smooth a little
    gfill = ground.copy(); m_ = np.isnan(gfill); gfill[m_] = 0
    w_ = cv2.blur((~m_).astype(np.float32), (3, 3)); g_ = cv2.blur(gfill, (3, 3)) / np.maximum(w_, 1e-6)
    ground = np.where(m_ & (w_ > 0.3), g_, ground)
    has = ~np.isnan(ground)
    walk = has.astype(np.uint8) * 255
    gz = np.where(has, ground, 0).astype(np.float32)
    jump = np.zeros((n, n), bool)
    for dy, dx in ((0, 1), (1, 0)):
        a_ = gz[dy:, dx:] if True else None; b_ = gz[:n - dy, :n - dx]
        hh = has[dy:, dx:] & has[:n - dy, :n - dx]
        j_ = hh & (np.abs(a_ - b_) > 0.08)
        jump[dy:, dx:] |= j_; jump[:n - dy, :n - dx] |= j_
    walk[jump] = 0
    xi, zi = gi(pts); gp = np.where(has[zi, xi], ground[zi, xi], 0.0)
    hrel = pts[:, 1] - gp
    ob = has[zi, xi] & (hrel > 0.25) & (hrel < 1.6)
    block = np.zeros_like(walk); block[zi[ob], xi[ob]] = 255
    block = cv2.dilate(block, np.ones((3, 3), np.uint8))
    walk[block > 0] = 0
    walk = cv2.morphologyEx(walk, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    np.save(os.path.join(out, 'ground.npy'), np.nan_to_num(ground, nan=-9).astype(np.float16))
    Image.fromarray(walk).save(os.path.join(out, 'walk.png'))

    # the painted animals: through the painting's camera (front, yaw 0) into the room
    tx, ty = math.tan(math.radians(meta['fov_x'] / 2)), math.tan(math.radians(meta['fov_y'] / 2))
    def room_point(u, v):
        dvec = np.array([(u * 2 - 1) * tx, (1 - v * 2) * ty, -1.0]); dvec /= np.linalg.norm(dvec)
        pu = (np.arctan2(dvec[0], -dvec[2]) / (2 * np.pi)); pv = np.arccos(dvec[1]) / np.pi
        # back into the equirect grid (u = 0.5 at the front, increasing to the right)
        X = int((0.5 + pu) * W) % W; Y = int(np.clip(pv * H, 0, H - 1))
        return P[Y, X].tolist()
    animals = []
    for p in meta.get('parts', []):
        if p.get('type') != 'animal': continue
        x0, y0, x1, y1 = p['box']
        animals.append({'kind': p['kind'], 'feet': room_point((x0 + x1) / 2, y1 - 0.01), 'center': room_point((x0 + x1) / 2, (y0 + y1) / 2),
                        'top': room_point((x0 + x1) / 2, y0 + 0.01)})
    # each figure stands at its painted feet on the floor; its height from the angle up to its head
    figures = []
    for f in figs:
        x0, y0, x1, y1 = f['bbox']
        def ray(u, v):
            d = np.array([(u * 2 - 1) * tx, (1 - v * 2) * ty, -1.0]); return ROT @ (d / np.linalg.norm(d))
        fd = ray((x0 + x1) / 2, f.get('feet_v', y1))
        if fd[1] >= -0.01: continue                                     # feet above the horizon: cannot stand on this floor
        t = eye / -fd[1]; feet = fd * t; feet[1] = 0.0                   # where the feet ray meets the floor
        dist = math.hypot(feet[0], feet[2])
        # the card: the plane through the feet, square to the line of sight; its four corners are
        # where the cut-out's corners, seen from the painter's eye, meet that plane (exact from there)
        E = np.array([0.0, eye, 0.0]); nrm = np.array([feet[0], 0.0, feet[2]]) / dist
        def onplane(u, v):
            d = ray(u, v); return (E + d * (np.dot(feet - E, nrm) / np.dot(d, nrm))).round(4).tolist()
        quad = [onplane(x0, y1), onplane(x1, y1), onplane(x1, y0), onplane(x0, y0)]
        figures.append({'name': f['name'], 'file': 'figures/' + f['file'], 'kind': f['kind'], 'type': f['type'],
                        'feet': feet.round(3).tolist(), 'quad': quad, 'height': round(quad[2][1] - max(0, quad[0][1]), 3)})
        print(f['name'], 'at', round(dist, 2), 'm, height', figures[-1]['height'], flush=True)
    room_animals = [f for f in figures if f['type'] == 'animal']
    room = {'id': wid, 'figures': figures, 'title': meta['title'], 'artist': meta['artist'], 'date': meta['date'], 'look': meta.get('look'), 'palette': meta.get('palette'),
            'eye': eye, 'walk': {'size': n, 'cell': cell, 'origin': [-R, -R]}, 'animals': room_animals or animals,
            'limits': meta.get('view_limits', {'yaw': 90, 'pitch': 30}), 'radius': R,
            'painting': {'file': 'plate_hi.jpg', 'tx': tx, 'ty': ty}, 'floor': {'file': 'floor.jpg', 'half': RN}, 'toPano': ROT.T.round(6).tolist()}
    json.dump(room, open(os.path.join(out, 'room.json'), 'w'), indent=1)
    print('room', wid, 'verts', len(V), 'tris', len(F), 'animals', len(animals), 'walk cells', int((walk > 0).sum()))

if __name__ == '__main__':
    main(sys.argv[1])
