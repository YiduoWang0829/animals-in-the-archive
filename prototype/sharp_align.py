"""Put SHARP's 3D painting into the room (prototype).
SHARP sees the painting with its own guess of the lens; the room was built with MoGe's. Both look
from the painter's eye, so the 3D Gaussians are first re-projected to the room's lens (stretch x and y
so every splat lands on the same pixel of the painting the room uses), then turned with the room's
levelling, scaled so SHARP's floor lies on the room's floor, and lifted to the painter's eye height.
Every Gaussian's shape is carried through the same (non-uniform) transform.
Usage: python sharp_align.py <room-id> <sharp.ply>   → rooms/<id>/sharp.splat"""
import json, math, os, sys
import numpy as np
from plyfile import PlyData
HERE = os.path.dirname(os.path.abspath(__file__))

def quat_to_mat(q):                       # q = (w, x, y, z), rows
    w, x, y, z = q.T
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
                     np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
                     np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], 1)

def mat_to_quat(R):
    t = np.trace(R, axis1=1, axis2=2)
    q = np.zeros((len(R), 4))
    w = np.sqrt(np.clip(1 + t, 1e-12, None)) / 2
    q[:, 0] = w
    q[:, 1] = (R[:, 2, 1] - R[:, 1, 2]) / (4 * w); q[:, 2] = (R[:, 0, 2] - R[:, 2, 0]) / (4 * w); q[:, 3] = (R[:, 1, 0] - R[:, 0, 1]) / (4 * w)
    bad = w < 1e-3                         # rare: rotations near 180° — the slow, safe way
    for i in np.flatnonzero(bad):
        m = R[i]; k = int(np.argmax(np.diag(m)))
        if k == 0: s = math.sqrt(max(1e-12, 1 + m[0, 0] - m[1, 1] - m[2, 2])) * 2; q[i] = [(m[2, 1] - m[1, 2]) / s, s / 4, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
        elif k == 1: s = math.sqrt(max(1e-12, 1 + m[1, 1] - m[0, 0] - m[2, 2])) * 2; q[i] = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, s / 4, (m[1, 2] + m[2, 1]) / s]
        else: s = math.sqrt(max(1e-12, 1 + m[2, 2] - m[0, 0] - m[1, 1])) * 2; q[i] = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, s / 4]
    return q / np.linalg.norm(q, axis=1, keepdims=True)

def main(wid, plyp):
    room = json.load(open(os.path.join(HERE, 'rooms', wid, 'room.json')))
    p = PlyData.read(plyp); v = p['vertex'].data
    K = np.array(p['intrinsic'].data['intrinsic']).reshape(3, 3); Wi, Hi = p['image_size'].data['image_size']
    tx, ty = room['painting']['tx'], room['painting']['ty']
    sx = K[0, 0] * tx / (Wi / 2); sy = K[1, 1] * ty / (Hi / 2)
    A0 = np.diag([sx, -sy, -1.0])           # OpenCV (x right, y down, z ahead) → the painter's frame, room lens
    T = np.array(room.get('toPano') or np.eye(3).tolist())   # room → panorama;  panorama → room = Tᵀ
    Rr = T.T
    xyz = np.stack([v['x'], v['y'], v['z']], 1).astype(np.float64)
    q0 = xyz @ (Rr @ A0).T                  # in the levelled room frame, eye at the origin, unscaled
    # SHARP's floor: the lowest dense layer of splats below the eye, in the lower part of the picture
    a = 1 / (1 + np.exp(-v['opacity']))
    below = (a > 0.3) & (q0[:, 1] < 0)
    ys = q0[below, 1]; ys = ys[ys < np.percentile(ys, 40)]
    hist, edges = np.histogram(ys, bins=200)
    floor_y = float(edges[np.argmax(hist)] + (edges[1] - edges[0]) / 2)
    k = room['eye'] / -floor_y
    M = k * (Rr @ A0)
    pos = xyz @ M.T + np.array([0, room['eye'], 0])
    # the ground as the 3D painting itself has it: a plane fitted (RANSAC) to the solid splats in the
    # lower part of the picture. It may lean a little against the room's estimate: the 3D painting
    # (and the room with it) is turned so it is level, and scaled about your eye so the ground lies
    # exactly at your feet's height.
    E = np.array([0.0, room['eye'], 0.0])
    uu = (K[0, 0] * xyz[:, 0] / np.maximum(xyz[:, 2], 1e-6) + K[0, 2]) / Wi
    vv = (K[1, 1] * xyz[:, 1] / np.maximum(xyz[:, 2], 1e-6) + K[1, 2]) / Hi
    cand = pos[(a > 0.5) & (vv > 0.55) & (uu > 0.03) & (uu < 0.97) & (pos[:, 1] < room['eye'] * 0.6)]
    rng = np.random.default_rng(1); best = (0, None)
    if len(cand) > 1000:
        sub = cand[rng.choice(len(cand), min(len(cand), 60000), replace=False)]
        thr = 0.04 * room['eye']
        for _ in range(600):
            p3 = sub[rng.choice(len(sub), 3, replace=False)]
            nrm = np.cross(p3[1] - p3[0], p3[2] - p3[0]); ln = np.linalg.norm(nrm)
            if ln < 1e-9: continue
            nrm /= ln
            if nrm[1] < 0: nrm = -nrm
            if nrm[1] < math.cos(math.radians(20)): continue
            inl = np.abs((sub - p3[0]) @ nrm) < thr
            # the lowest broad surface wins: count inliers, but never a plane with much below it
            below = ((sub - p3[0]) @ nrm < -3 * thr).mean()
            sc = inl.sum() * (1 - 2 * below)
            if sc > best[0]: best = (sc, (nrm, p3[0]))
    Rd = np.eye(3); kk = 1.0
    # (measured and reported only: turning the room would tilt the painting in your first view; the
    # ground's slopes are kept in the ground map instead, and the animal stands on them)
    if best[1] is not None and os.environ.get('SHARP_LEVEL'):
        nrm, p0 = best[1]
        inl = cand[np.abs((cand - p0) @ nrm) < 0.04 * room['eye']]
        c0 = inl.mean(0); _, _, vt = np.linalg.svd(inl - c0, full_matrices=False); nrm = vt[2] * (1 if vt[2][1] > 0 else -1)
        # only the lean towards / away from you is taken out (a turn about the painter's left-right
        # axis): a sideways lean would tilt the painting in your first view; it stays in the ground map
        npf = T @ nrm                                       # in the painter's frame (x right, y up, z back)
        ang = math.atan2(npf[2], npf[1])
        ca, sa = math.cos(-ang), math.sin(-ang)
        Rx = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
        Rd = T.T @ Rx @ T
        cs = float((Rd @ nrm)[1])
        nrm = Rd @ nrm; nrm = nrm / np.linalg.norm(nrm)
        c0 = E + Rd @ (c0 - E)
        hE = float((E - c0) @ nrm) / max(0.5, nrm[1])     # the eye's height over that ground (straight down)
        kk = room['eye'] / max(1e-3, hE)
        print('3D ground leans', round(math.degrees(ang), 1), '° forward,', round(math.degrees(math.acos(min(1, cs))), 1), '° sideways remains; eye over it', round(hE, 2), '→ scale', round(kk, 3), 'inliers', len(inl), '/', len(cand))
    M = kk * (Rd @ M)
    pos = xyz @ M.T + E
    T = T @ Rd.T                                          # the room's levelled frame, turned with it
    # each Gaussian's shape: Σ' = M Σ Mᵀ
    sc = np.exp(np.stack([v['scale_0'], v['scale_1'], v['scale_2']], 1)).astype(np.float64)
    q = np.stack([v['rot_0'], v['rot_1'], v['rot_2'], v['rot_3']], 1).astype(np.float64); q /= np.linalg.norm(q, axis=1, keepdims=True)
    out_s = np.zeros_like(sc); out_q = np.zeros_like(q)
    for i0 in range(0, len(sc), 200000):
        R = quat_to_mat(q[i0:i0 + 200000]); S = sc[i0:i0 + 200000]
        L = R * S[:, None, :]                                   # R · diag(s)
        C = np.einsum('ij,njk->nik', M, L); Sig = C @ C.transpose(0, 2, 1)
        ev, evec = np.linalg.eigh(Sig)
        det = np.linalg.det(evec); evec[det < 0, :, 0] *= -1
        sd = np.sqrt(np.clip(ev, 1e-14, None))
        # SHARP fills the gaps at outlines with splats drawn out towards the eye: seen from a little
        # lower than the painter they show as saw-teeth. Their long axis is cut to twice the next one.
        cen = (xyz[i0:i0 + 200000] @ M.T); ray = cen / (np.linalg.norm(cen, axis=1, keepdims=True) + 1e-9)
        along = np.abs(np.einsum('ni,ni->n', evec[:, :, 2], ray))           # eigh: last = longest
        stretched = (along > 0.7) & (sd[:, 2] > 2.0 * sd[:, 1])
        sd[stretched, 2] = 2.0 * sd[stretched, 1]
        out_s[i0:i0 + 200000] = sd; out_q[i0:i0 + 200000] = mat_to_quat(evec)
    SH0 = 0.28209479177387814
    rgb = 0.5 + SH0 * np.stack([v['f_dc_0'], v['f_dc_1'], v['f_dc_2']], 1)
    # fade out towards the picture's border (bottom most): there the room's own flat copy of the
    # painting shows through, so the 3D painting has no hard edge against the room
    uu = (K[0, 0] * xyz[:, 0] / np.maximum(xyz[:, 2], 1e-6) + K[0, 2]) / Wi
    vv = (K[1, 1] * xyz[:, 1] / np.maximum(xyz[:, 2], 1e-6) + K[1, 2]) / Hi
    ss = lambda e, w: np.clip(e / w, 0, 1) ** 2 * (3 - 2 * np.clip(e / w, 0, 1))
    fade = ss(uu, 0.06) * ss(1 - uu, 0.06) * ss(vv, 0.08) * ss(1 - vv, 0.10)
    a = a * fade
    keep = a > 0.02
    order = np.argsort(-(a * sc.prod(1) ** (1 / 3))[keep])
    # at most 750 000 splats (the most visible first): loads in a few seconds, sorts smoothly
    order = order[:750000]
    buf = np.zeros(len(order), dtype=[('p', '<f4', 3), ('s', '<f4', 3), ('c', 'u1', 4), ('r', 'u1', 4)])
    buf['p'] = pos[keep][order]; buf['s'] = out_s[keep][order]
    buf['c'] = np.clip(np.concatenate([rgb, a[:, None]], 1)[keep][order] * 255, 0, 255).astype(np.uint8)
    buf['r'] = np.clip(out_q[keep][order] * 128 + 128, 0, 255).astype(np.uint8)
    dst = os.path.join(HERE, 'rooms', wid, 'sharp.splat')
    # where the animal may stand, inside the painting: from the 3D painting itself (far better than
    # the room's own estimate there). A cell is open floor when its lowest solid splats lie on the
    # floor (y ≈ 0) and nothing solid stands 25 cm – 1.6 m above it; outside the painting the room's
    # walk map stays as it was.
    from PIL import Image
    import cv2
    # ---- the painted figures, found in the 3D painting itself: every figure's cut-out mask picks its
    # splats; their middle is where it stands, and the angle from its feet to its head gives its height
    figs = {f['name']: f for f in json.load(open(os.path.join(HERE, 'rooms', wid, 'figures.json')))} if os.path.exists(os.path.join(HERE, 'rooms', wid, 'figures.json')) else {}
    spec = json.load(open(os.path.join(HERE, 'rooms', wid, 'figures_spec.json'))) if os.path.exists(os.path.join(HERE, 'rooms', wid, 'figures_spec.json')) else {}
    solid = a > 0.5
    E = np.array([0.0, room['eye'], 0.0])
    def ray(u, v):
        d = np.array([(u * 2 - 1) * tx, (1 - v * 2) * ty, -1.0]); return T.T @ (d / np.linalg.norm(d))
    found = []
    for name, f in figs.items():
        mp = os.path.join(HERE, 'rooms', wid, 'figures', name + '_mask.png')
        if not os.path.exists(mp): continue
        m = cv2.imread(mp, 0); mh, mw = m.shape
        px = np.clip((uu * mw).astype(int), 0, mw - 1); py = np.clip((vv * mh).astype(int), 0, mh - 1)
        sel = solid & (uu > 0) & (uu < 1) & (vv > 0) & (vv < 1)
        sel[sel] = m[py[sel], px[sel]] > 128
        if sel.sum() < 50: continue
        Q = pos[sel]; hd_all = np.hypot(Q[:, 0], Q[:, 2])
        near = hd_all <= np.percentile(hd_all, 60)                         # the figure, not strays behind it
        c = np.median(Q[near], 0); hd = float(np.median(hd_all[near]))
        x0, y0, x1, y1 = f['bbox']; fv = f.get('feet_v', y1)
        fb, ft = ray((x0 + x1) / 2, fv), ray((x0 + x1) / 2, y0)
        h = hd * (ft[1] / math.hypot(ft[0], ft[2]) - fb[1] / math.hypot(fb[0], fb[2]))
        feet_y = room['eye'] + hd * fb[1] / math.hypot(fb[0], fb[2])
        def at(u, v):
            d = ray(u, v); return E + d * (hd / math.hypot(d[0], d[2]))
        quad = [at(x0, fv), at(x1, fv), at(x1, y0), at(x0, y0)]
        found.append(dict(name=name, kind=f.get('kind'), type=f.get('type'), file='figures/' + f['file'] if 'file' in f else None,
                          feet=[float(c[0]), float(feet_y), float(c[2])], quad=[q.tolist() for q in quad], height=float(h)))
    # ---- the scale: the painted animals and people at their real sizes (the median of what they say)
    KIND_H = {'horse': 1.6, 'ox': 1.5, 'cow': 1.4, 'cattle': 1.4, 'bull': 1.5, 'deer': 1.5, 'lion': 1.1, 'leopard': 0.7, 'tiger': 1.0,
              'dog': 0.55, 'goat': 0.7, 'sheep': 0.8, 'calf': 0.9, 'boar': 0.85, 'pig': 0.8, 'rabbit': 0.25, 'cat': 0.25, 'fox': 0.4,
              'wolf': 0.85, 'bear': 1.2, 'donkey': 1.3, 'camel': 2.0}
    ratios = []
    ref = spec.get('scale_ref')
    for g in found:
        real = REAL_H.get(g['name']) or (ref['height'] if ref and ref['name'] == g['name'] else None) or KIND_H.get(g['kind'])
        if real and g['height'] > 0.05: ratios.append(real / g['height'])
    # a figure of known size named by the spec (the nurse, 1.62 m) decides alone, as the room did
    if ref:
        rr = [REAL_H.get(g['name']) or ref['height'] for g in found if g['name'] == ref['name'] and g['height'] > 0.05]
        rr = [ref['height'] / g['height'] for g in found if g['name'] == ref['name'] and g['height'] > 0.05]
        if rr: ratios = rr
    if not ratios and os.path.exists(os.path.join(HERE, 'rooms', wid, 'detections.json')):
        # no figure of known size was cut out: the people and animals the detector found tell the
        # scale instead (a person 1.7 m, a horse 1.6 m …), measured in the 3D painting the same way
        DH = {'a person': 1.7, 'a naked person': 1.7, 'a horse': 1.6, 'a cow': 1.4, 'an ox': 1.5, 'a deer': 1.5, 'a dog': 0.55, 'a sheep': 0.8, 'a goat': 0.7}
        for d_ in json.load(open(os.path.join(HERE, 'rooms', wid, 'detections.json'))):
            real = DH.get(d_['label'])
            if not real or d_['score'] < 0.3: continue
            x0, y0, x1, y1 = d_['box']
            if (y1 - y0) < 0.04 or (y1 - y0) > 0.6: continue
            cx0, cx1 = x0 + (x1 - x0) * 0.3, x1 - (x1 - x0) * 0.3
            sel = solid & (uu > cx0) & (uu < cx1) & (vv > y0) & (vv < y1)
            if sel.sum() < 30: continue
            hd_all = np.hypot(pos[sel, 0], pos[sel, 2]); hd = float(np.percentile(hd_all, 30))
            fb, ft = ray((x0 + x1) / 2, y1), ray((x0 + x1) / 2, y0)
            h = hd * (ft[1] / math.hypot(ft[0], ft[2]) - fb[1] / math.hypot(fb[0], fb[2]))
            if h > 0.05: ratios.append(real / h)
        if ratios: print('scale from detected figures:', [round(r, 2) for r in ratios])
    S = float(np.clip(np.median(ratios), 0.2, 12.0)) if ratios else 1.0
    print('scale from', len(ratios), 'figures:', [round(r, 2) for r in ratios], '→', round(S, 3))
    pos = pos * S
    for g in found:
        g['feet'] = [v * S for v in g['feet']]; g['quad'] = [[v * S for v in q] for q in g['quad']]; g['height'] *= S
    buf['p'] = pos[keep][order]; buf['s'] = (out_s * S)[keep][order]; buf.tofile(dst)
    # ---- where the animal may stand: from the 3D painting itself. Ground may rise and fall (a meadow,
    # a river bank): a cell is open when it has ground, the ground is smooth around it, and nothing
    # solid stands 25 cm – 1.6 m above it. Outside the painting the room's own walk map stays.
    Wk = room['walk']; n0 = Wk['size']; cell0 = Wk['cell']; ox0, oz0 = Wk['origin']
    old0 = np.array(Image.open(os.path.join(HERE, 'rooms', wid, 'walk.png')).convert('L'))
    sol = pos[solid]
    Rn = float(max(-ox0 * S, np.percentile(np.abs(sol[:, [0, 2]]), 99) + 0.5)); Rn = min(Rn, 45.0)
    cell = 0.1 if Rn < 15 else 0.15
    n = int(np.ceil(2 * Rn / cell)); ox = oz = -Rn
    xs = ox + (np.arange(n) + 0.5) * cell; zs = oz + (np.arange(n) + 0.5) * cell
    X, Z = np.meshgrid(xs, zs)
    oi = np.floor((X / S - ox0) / cell0).astype(int); oj = np.floor((Z / S - oz0) / cell0).astype(int)
    okk = (oi >= 0) & (oj >= 0) & (oi < n0) & (oj < n0)
    old = np.zeros((n, n), np.uint8); old[okk] = old0[oj[okk], oi[okk]]
    P = sol
    ci = np.floor((P[:, 0] - ox) / cell).astype(int); cj = np.floor((P[:, 2] - oz) / cell).astype(int)
    ok = (ci >= 0) & (cj >= 0) & (ci < n) & (cj < n); P, ci, cj = P[ok], ci[ok], cj[ok]
    lin = cj * n + ci
    order_ = np.lexsort((P[:, 1], lin)); ls = lin[order_]; ys_ = P[order_, 1]
    starts = np.r_[0, np.flatnonzero(np.diff(ls)) + 1]; ends = np.r_[starts[1:], len(ls)]
    ground = np.full(n * n, np.nan, np.float32)
    for s0, e0 in zip(starts, ends):
        if e0 - s0 >= 3: ground[ls[s0]] = ys_[s0 + int((e0 - s0) * 0.15)]
    hasp = np.isfinite(ground)
    gfill = np.where(hasp, ground, 0)
    rel = P[:, 1] - gfill[lin]
    # something stands there (an animal, a trunk, a bush) when a good share of the cell's solid splats
    # are 30 cm – 1.6 m above its ground (grass and flowers are lower, or too few)
    cnt = np.bincount(lin[(rel > 0.3) & (rel < 1.6)], minlength=n * n); allc = np.bincount(lin, minlength=n * n)
    tall = (cnt >= 12) & (cnt > 0.3 * allc)
    G = ground.reshape(n, n)
    # the ground, smoothed: a 5-cell median (strays out), holes of a cell or two filled from around
    Gf = np.where(np.isfinite(G), G, 0).astype(np.float32); Wf = np.isfinite(G).astype(np.float32)
    num = cv2.GaussianBlur(Gf * Wf, (0, 0), 1.2); den = cv2.GaussianBlur(Wf, (0, 0), 1.2)
    Gs_ = np.where(den > 0.08, num / np.maximum(den, 1e-6), np.nan).astype(np.float32)
    num2 = cv2.GaussianBlur(Gf * Wf, (0, 0), 3.0); den2 = cv2.GaussianBlur(Wf, (0, 0), 3.0)
    Gs_ = np.where(np.isfinite(Gs_), Gs_, np.where(den2 > 0.05, num2 / np.maximum(den2, 1e-6), np.nan)).astype(np.float32)
    Gm = cv2.medianBlur(np.nan_to_num(Gs_, nan=0).astype(np.float32), 5)
    G = np.where(np.isfinite(Gs_), Gm, np.nan).astype(np.float32)
    # and smoothed over about half a metre: banks and meadows keep their shape, the noise of a
    # flat painting's depth goes
    sg = max(1.0, 0.45 / cell)
    Wg = np.isfinite(G).astype(np.float32)
    G = np.where(Wg > 0, cv2.GaussianBlur(np.nan_to_num(G).astype(np.float32), (0, 0), sg) / np.maximum(cv2.GaussianBlur(Wg, (0, 0), sg), 1e-6), np.nan).astype(np.float32)
    hasp = np.isfinite(G).reshape(-1)
    # smooth ground: within 8 cm (per 10 cm) of its neighbours' median, and not up in the air
    Gp = np.pad(G, 1, constant_values=np.nan)
    nb = np.stack([Gp[1 + dy:1 + dy + n, 1 + dx:1 + dx + n] for dy in (-1, 0, 1) for dx in (-1, 0, 1)], 0)
    with np.errstate(all='ignore'):
        med = np.nanmedian(nb, 0); cntn = np.isfinite(nb).sum(0)
    smooth = np.isfinite(G) & (np.abs(G - med) < 0.14 * cell / 0.1) & (cntn >= 4)
    level = np.isfinite(G) & (np.abs(np.nan_to_num(G, nan=99)) < max(1.0, 0.6 * room['eye'] * S))   # not up in the trees
    floorok = smooth & level & ~tall.reshape(n, n)
    sharp_walk = (floorok * 255).astype(np.uint8)
    # SHARP lays the ground in thin rays out from your eye: close the gaps between them
    sharp_walk = cv2.morphologyEx(sharp_walk, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    sharp_walk[~np.isfinite(G)] = 0
    sharp_walk = cv2.morphologyEx(sharp_walk, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    sharp_walk[tall.reshape(n, n)] = 0
    d = np.stack([X, np.full_like(X, -room['eye'] * S), Z], -1) @ T.T
    inside = (d[..., 2] < 0) & (np.abs(d[..., 0] / -d[..., 2]) < tx) & (np.abs(d[..., 1] / -d[..., 2]) < ty)
    walk = np.where(inside | hasp.reshape(n, n), sharp_walk, old)
    # ground heights for the animal's feet: the 3D painting's where it has some, else the room floor (0)
    Gs = G.astype(np.float32)                           # NaN where the painting shows no ground
    Gs.tofile(os.path.join(HERE, 'rooms', wid, 'ground_sharp.bin'))
    # what you can see from the painter's eye: the nearest solid splat behind every pixel of the
    # painting (a depth map, 256 px wide). Your animal must stand where its body is not hidden by it.
    dw = 256; dh = max(1, round(256 * Hi / Wi))
    vis = solid & (uu > 0) & (uu < 1) & (vv > 0) & (vv < 1)
    dist = np.linalg.norm(pos[vis] - E * S, axis=1)
    di = np.clip((uu[vis] * dw).astype(int), 0, dw - 1); dj = np.clip((vv[vis] * dh).astype(int), 0, dh - 1)
    Dm = np.full(dh * dw, np.inf, np.float32); np.minimum.at(Dm, dj * dw + di, dist.astype(np.float32))
    Dm = Dm.reshape(dh, dw); Dm[~np.isfinite(Dm)] = 1e4
    Dm = cv2.medianBlur(Dm, 3)
    Dm.astype(np.float32).tofile(os.path.join(HERE, 'rooms', wid, 'depth_sharp.bin'))
    Image.fromarray(walk).save(os.path.join(HERE, 'rooms', wid, 'walk_sharp.png'))
    json.dump({'size': n, 'cell': cell, 'origin': [ox, oz], 'scale': S, 'figures': found, 'level': Rd.tolist(), 'levelScale': kk, 'depth': [dw, dh]},
              open(os.path.join(HERE, 'rooms', wid, 'walk_sharp.json'), 'w'))
    print('walk map: open cells', int((walk > 128).sum()), '| painting region', int(inside.sum()), 'with ground', int((hasp.reshape(n, n) & inside).sum()),
          'open there', int((floorok & inside).sum()), 'R', round(Rn, 1))
    for g in found: print('  ', g['name'], 'at', round(math.hypot(g['feet'][0], g['feet'][2]), 2), 'm, height', round(g['height'], 2), 'feet y', round(g['feet'][1], 2))
    print(wid, 'lens stretch', round(sx, 3), round(sy, 3), 'floor', round(floor_y, 3), 'eye', round(room['eye'] * S, 2), len(buf), 'splats →', dst)

REAL_H = {'eden-lion': 1.0, 'eden-horse': 1.6, 'eden-deer': 1.75, 'eden-rabbit': 0.25, 'eden-dog': 0.32, 'eden-peacock': 1.1,
          'hicks-ox': 1.6, 'hicks-leopard2': 0.9, 'hicks-lion': 1.25, 'hicks-cub': 0.45, 'hicks-calf': 0.6, 'hicks-goat': 0.6,
          'hicks-leopard': 0.55, 'marc-deer': 1.9, 'marc-boar': 0.85}

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
