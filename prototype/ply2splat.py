"""SHARP's .ply (3D Gaussians) → the compact .splat format web viewers read (32 bytes a splat:
position, scale, colour + opacity, rotation), most visible splats first, invisible ones dropped.
Also writes <name>.json with the camera SHARP saw the painting from.
Usage: python ply2splat.py in.ply out.splat"""
import json, sys
import numpy as np
from plyfile import PlyData
p = PlyData.read(sys.argv[1]); v = p['vertex'].data
SH0 = 0.28209479177387814
rgb = 0.5 + SH0 * np.stack([v['f_dc_0'], v['f_dc_1'], v['f_dc_2']], 1)
cs = int(p['color_space'].data[0][0]) if 'color_space' in p else 0
if cs == 1:                                    # linear light → sRGB for the screen
    rgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(np.clip(rgb, 0, None), 1 / 2.4) - 0.055)
a = 1 / (1 + np.exp(-v['opacity']))
sc = np.exp(np.stack([v['scale_0'], v['scale_1'], v['scale_2']], 1))
q = np.stack([v['rot_0'], v['rot_1'], v['rot_2'], v['rot_3']], 1); q /= np.linalg.norm(q, axis=1, keepdims=True)
xyz = np.stack([v['x'], v['y'], v['z']], 1)
keep = a > 0.02
imp = (a * sc.prod(1) ** (1 / 3))[keep]
order = np.argsort(-imp)
xyz, sc, rgb, a, q = xyz[keep][order], sc[keep][order], rgb[keep][order], a[keep][order], q[keep][order]
buf = np.zeros(len(xyz), dtype=[('p', '<f4', 3), ('s', '<f4', 3), ('c', 'u1', 4), ('r', 'u1', 4)])
buf['p'] = xyz; buf['s'] = sc
buf['c'] = np.clip(np.concatenate([rgb, a[:, None]], 1) * 255, 0, 255).astype(np.uint8)
buf['r'] = np.clip(q * 128 + 128, 0, 255).astype(np.uint8)
buf.tofile(sys.argv[2])
cam = {'extrinsic': p['extrinsic'].data['extrinsic'].tolist(), 'intrinsic': p['intrinsic'].data['intrinsic'].tolist(),
       'image_size': p['image_size'].data['image_size'].tolist(), 'color_space': cs, 'count': int(len(xyz)),
       'depth_median': float(np.median(xyz[:, 2])), 'depth_p10': float(np.percentile(xyz[:, 2], 10))}
json.dump(cam, open(sys.argv[2].rsplit('.', 1)[0] + '.json', 'w'))
print(sys.argv[2], len(xyz), 'splats', 'color_space', cs, 'median depth', round(cam['depth_median'], 2))
