// Inside the painting (prototype): you stand where the painter stood, at your animal's eye
// height, with your animal beside you on the painted floor. You do not walk: you turn your head.
//
//  · look around: drag (mouse / touch) or the arrow keys. The head turns up to 90° either side of
//    the painting's own view (180° in all) and a little up and down, and stops there.
//  · the room is coloured from where the painter stood: inside the painting's frame the painting
//    itself at full resolution, outside it the panorama grown around it. The figures who stand in
//    the room are cut out of the painting and stand on its floor where they were painted.

import * as THREE from 'three';
import { loadAnimal3D } from '/animals-in-the-archive/js/animal3d.js';
import { styleActor } from '/animals-in-the-archive/js/v2/livestyle.js';
import { ANIMALS3D } from '/animals-in-the-archive/js/data.js';
import { paintFX } from './paintfx.js';

const params = new URLSearchParams(location.search);
const ROOM = params.get('w') || 'nga-202761';
const base = `rooms/${ROOM}/`;
const SITE = '/animals-in-the-archive/';

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
document.getElementById('view').appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0a09);
const camera = new THREE.PerspectiveCamera(60, 1, 0.03, 200);
const clock = new THREE.Clock();
const maxAniso = renderer.capabilities.getMaxAnisotropy();

// ------------------------------------------------------------------ the room
let roomMesh;
// the painting itself in 3D (Apple SHARP, aligned to the room by sharp_align.py), when there is one:
// it takes the place of the flat painting; the room around it stays as it is
const SHARP = params.get('sharp') !== '0' && (await fetch(`rooms/${ROOM}/sharp.splat`, { method: 'HEAD' }).then(r => r.ok).catch(() => false));
const room = await (await fetch(base + 'room.json')).json();
// with the 3D painting, its own measurements rule: the scale at which the painted animals have their
// real sizes (the whole room grows or shrinks with it, around the spot under your feet), where the
// painted figures stand, and the ground's height everywhere (meadows rise and fall)
const WKS = SHARP ? await (await fetch(base + 'walk_sharp.json?' + Date.now())).json() : null;
const S = WKS?.scale || 1, eye0 = room.eye;
// the room's own geometry, carried into the 3D painting's frame: turned and scaled about the
// painter's eye (levelling), then scaled about the spot under it (real sizes)
const roomXf = (() => { const m = new THREE.Matrix4(); if (!SHARP) return m;
  const L = WKS.level || [[1, 0, 0], [0, 1, 0], [0, 0, 1]], k = WKS.levelScale || 1;
  const R = new THREE.Matrix4().set(L[0][0], L[0][1], L[0][2], 0, L[1][0], L[1][1], L[1][2], 0, L[2][0], L[2][1], L[2][2], 0, 0, 0, 0, 1);
  return m.makeScale(S, S, S).multiply(new THREE.Matrix4().makeTranslation(0, eye0, 0)).multiply(new THREE.Matrix4().makeScale(k, k, k)).multiply(R).multiply(new THREE.Matrix4().makeTranslation(0, -eye0, 0)); })();
const placeRoom = o => { o.matrixAutoUpdate = false; o.matrix.copy(roomXf); o.matrixWorldNeedsUpdate = true; };
if (SHARP) {
  room.eye *= S; room.radius *= S; if (room.floor) room.floor.half *= S;
  if (WKS.level) {          // the 3D painting's own ground is level: the room turns with it
    const L = WKS.level, T0 = room.toPano || [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    room.toPano = [0, 1, 2].map(i => [0, 1, 2].map(j => T0[i][0] * L[j][0] + T0[i][1] * L[j][1] + T0[i][2] * L[j][2]));   // T0 · Lᵀ
  }
  if (WKS.figures?.length) { room.figures = WKS.figures; room.animals = WKS.figures.filter(f => f.type === 'animal'); }
}
const GROUND = SHARP ? await fetch(base + 'ground_sharp.bin?' + Date.now()).then(r => r.ok ? r.arrayBuffer() : null).then(b => b && new Float32Array(b)).catch(() => null) : null;
const groundAt = (x, z) => {
  if (!GROUND) return 0;
  const i = Math.floor((x - WKS.origin[0]) / WKS.cell), j = Math.floor((z - WKS.origin[1]) / WKS.cell);
  const g = i >= 0 && j >= 0 && i < WKS.size && j < WKS.size ? GROUND[j * WKS.size + i] : NaN;
  return Number.isFinite(g) ? g : 0;
};
const hasGround = (x, z) => {
  if (!GROUND) return true;
  const i = Math.floor((x - WKS.origin[0]) / WKS.cell), j = Math.floor((z - WKS.origin[1]) / WKS.cell);
  return i >= 0 && j >= 0 && i < WKS.size && j < WKS.size && Number.isFinite(GROUND[j * WKS.size + i]);
};
let RELAX = false;           // last resort (a crowded painting): any ground of the 3D painting, not only the open map
const EYE = new THREE.Vector3(0, room.eye, 0);                // where the painter's eye was
const loadTex = async (url, srgb) => {
  const t = await new THREE.TextureLoader().loadAsync(url);
  t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  t.anisotropy = maxAniso; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true;
  return t;
};
const [pano, plate, floorMap] = await Promise.all([loadTex(base + 'pano_clean.jpg'), loadTex(base + room.painting.file), loadTex(base + (room.floor?.file || 'floor.jpg'))]);
pano.flipY = plate.flipY = floorMap.flipY = false; pano.wrapS = THREE.RepeatWrapping;
pano.needsUpdate = plate.needsUpdate = floorMap.needsUpdate = true;

// every surface is coloured by projecting from the painter's eye: exactly the painting from there
const roomMat = (extra = {}) => new THREE.ShaderMaterial({
  uniforms: { pano: { value: pano }, plate: { value: plate }, floorMap: { value: floorMap }, floorHalf: { value: room.floor?.half || 0 }, eye: { value: EYE }, toPano: { value: new THREE.Matrix3().set(...(room.toPano ? room.toPano.flat() : [1, 0, 0, 0, 1, 0, 0, 0, 1])) }, tx: { value: room.painting.tx }, ty: { value: room.painting.ty } },
  vertexShader: `
    varying vec3 vW;
    void main() { vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`,
  fragmentShader: `
    uniform sampler2D pano, plate, floorMap; uniform vec3 eye; uniform mat3 toPano; uniform float tx, ty, floorHalf;
    varying vec3 vW;
    void main() {
      vec3 dw = normalize(vW - eye);
      vec3 d = toPano * dw;                      // the room is levelled; the pictures are in the painter's frame
      // the panorama (MoGe's layout: the painting at u = 0.5, u growing to the left)
      float th = atan(d.x, d.z);
      vec2 pu = vec2(fract(1.0 - th / 6.2831853), acos(clamp(d.y, -1.0, 1.0)) / 3.1415927);
      // (the panorama's seam is straight behind you, never in view)
      vec3 c = texture2D(pano, pu).rgb;
      // the floor around your feet, from the top-down floor map (the panorama has no picture there)
      if (floorHalf > 0.0 && abs(vW.y) < 0.03) {
        vec2 fu = (vW.xz + floorHalf) / (2.0 * floorHalf);
        float fe = min(min(fu.x, 1.0 - fu.x), min(fu.y, 1.0 - fu.y));
        if (fe > 0.0) c = mix(c, texture2D(floorMap, fu).rgb, smoothstep(0.0, 0.08, fe));
      }
      if (d.z < -1e-4) {
        vec2 q = vec2(d.x / -d.z / tx, d.y / -d.z / ty);
        vec2 uv = vec2(q.x * 0.5 + 0.5, 0.5 - q.y * 0.5);
        float e = min(min(uv.x, 1.0 - uv.x), min(uv.y, 1.0 - uv.y));
        if (e > 0.0) c = mix(c, texture2D(plate, uv).rgb, smoothstep(0.0, 0.006, e));
      }
      // the pictures are sRGB: hand three.js linear light (it converts back for the screen)
      gl_FragColor = linearToOutputTexel(sRGBTransferEOTF(vec4(c, 1.0)));
    }`,
  side: THREE.DoubleSide, ...extra,
});
{
  const buf = await (await fetch(base + 'room.bin')).arrayBuffer();
  const [nv, nf] = new Uint32Array(buf, 0, 2);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(buf, 8, nv * 3), 3));
  let idx = new Uint32Array(buf, 8 + nv * 20, nf * 3); var under = [];
  if (SHARP) {
    // leave out the part of the room the painting covers (seen from the painter's eye): the 3D
    // painting stands there
    const P = new Float32Array(buf, 8, nv * 3), T = room.toPano || [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    const keep = []; under = [];
    for (let f = 0; f < nf; f++) {
      let cx = 0, cy = 0, cz = 0;
      for (let k = 0; k < 3; k++) { const i = idx[f * 3 + k] * 3; cx += P[i]; cy += P[i + 1]; cz += P[i + 2]; }
      cx /= 3; cy = cy / 3 - eye0; cz /= 3;
      const dx = T[0][0] * cx + T[0][1] * cy + T[0][2] * cz, dy = T[1][0] * cx + T[1][1] * cy + T[1][2] * cz, dz = T[2][0] * cx + T[2][1] * cy + T[2][2] * cz;
      const inside = dz < 0 && Math.abs(dx / -dz) < room.painting.tx * 0.985 && Math.abs(dy / -dz) < room.painting.ty * 0.985;
      (inside ? under : keep).push(idx[f * 3], idx[f * 3 + 1], idx[f * 3 + 2]);
    }
    idx = new Uint32Array(keep);
  }
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  if (SHARP && under.length) {
    // under the 3D painting, the flat one stays (writing no depth): it shows where the 3D painting
    // fades out at its border, so there is no seam
    const gu = new THREE.BufferGeometry(); gu.setAttribute('position', g.attributes.position);
    gu.setIndex(new THREE.BufferAttribute(new Uint32Array(under), 1));
    const mu = new THREE.Mesh(gu, roomMat({ depthWrite: false })); mu.renderOrder = -0.5; placeRoom(mu); scene.add(mu);
  }
  roomMesh = new THREE.Mesh(g, roomMat()); placeRoom(roomMesh); scene.add(roomMesh);
  // behind the room: a far sphere coloured the same way, so a crack shows the right colour, not black
  const back = new THREE.Mesh(new THREE.SphereGeometry(room.radius * 3, 96, 48), roomMat({ depthWrite: false, side: THREE.BackSide }));
  back.position.copy(EYE); back.renderOrder = -1;
  scene.add(back);
}
if (SHARP) {
  const GS = await import('@mkkellogg/gaussian-splats-3d');
  const dv = new GS.DropInViewer({ sharedMemoryForWorkers: false, sphericalHarmonicsDegree: 0, gpuAcceleratedSort: false });
  await dv.addSplatScene(`rooms/${ROOM}/sharp.splat?v=${Date.now()}`, { showLoadingUI: false, progressiveLoad: false, format: GS.SceneFormat.Splat });
  scene.add(dv);
}
// the painted figures: each a card standing where it was painted, its corners exactly where the
// cut-out's corners are seen from the painter's eye
for (const f of (SHARP ? [] : room.figures || [])) {
  const t = await loadTex(base + f.file, true);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(f.quad.flat()), 3));
  g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]), 2));
  g.setIndex([0, 1, 2, 0, 2, 3]);
  // seen from here a painted figure is in front of every bit of room it covers (that is what the
  // painting shows), whatever the depth estimate says: figures are drawn over the room, the far
  // ones first, and leave their depth, so your animal (drawn last) hides behind a nearer figure
  // and in front of a farther one
  const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: t, alphaTest: 0.5, alphaToCoverage: true, side: THREE.DoubleSide, depthTest: false, depthWrite: true }));
  m.renderOrder = 10 - Math.hypot(f.feet[0], f.feet[2]);
  scene.add(m);
}

// ------------------------------------------------------------------ your animal, standing beside you
const pick = ANIMALS3D.find(a => a.id === (params.get('animal') || 'wolf')) || ANIMALS3D.find(a => a.id === 'wolf');
const animal = await loadAnimal3D(SITE + pick.glb, { height: 1, look: 'real' });
const H = pick.realH;                                          // its real height in metres
animal.setHeight(H);
styleActor(animal, room.look || 'oil', room.palette);          // inside the painting: in the painting's manner
animal.ground = () => 0;
animal.addTo(scene);
animal.group.traverse(o => { o.renderOrder = 20; });
// a little ahead and to the left, so it does not stand in front of the painted scene, turned
// towards the painted animal
const other = SHARP ? (room.animals || []).slice().sort((a, b) => Math.hypot(a.feet[0], a.feet[2]) - Math.hypot(b.feet[0], b.feet[2]))[0] : (room.animals || [])[0];
// sizes are real: the room is in metres (scaled from a painted figure of known height, here the
// nurse at 1.62 m) and every animal has its real height (a grey wolf 0.85 m).
//
// where it stands: found, not guessed. Its whole body (nose to tail, side to side, measured from
// its own skeleton) must be on open floor (the room's walk map: no wall, door, column or furniture
// under it) and keep clear of every painted figure (never on the dog, never in a person). Among the
// places that pass, it takes the one where it faces the painted animal at talking distance, side
// on to you, not hidden behind a figure and hiding as little of the painting as it can.
const WK = SHARP ? WKS : room.walk;
// where it may stand: the room's walk map (room_build.py: open, roughly level ground with nothing
// standing on it and no step in it, 10 cm cells)
const walkImg = await new Promise(res => { const im = new Image(); im.onload = () => res(im); im.src = base + (SHARP ? 'walk_sharp.png?' : 'walk.png?') + Date.now(); });
const walk = (() => { const c = document.createElement('canvas'); c.width = walkImg.width; c.height = walkImg.height; const g = c.getContext('2d'); g.drawImage(walkImg, 0, 0); return g.getImageData(0, 0, c.width, c.height).data; })();
const free = (x, z) => {
  const i = Math.floor((x - WK.origin[0]) / WK.cell), j = Math.floor((z - WK.origin[1]) / WK.cell);
  return i >= 0 && j >= 0 && i < WK.size && j < WK.size && walk[(j * WK.size + i) * 4] > 128;
};
// floor the painter painted (inside the picture's frame), rather than floor the AI grew around it
const painted = (x, z) => z < -room.eye / room.painting.ty && Math.abs(x / -z) < room.painting.tx * 0.95;
// the painted figures' footprints on the floor (a circle each, as wide as the figure)
const bodies = (room.figures || []).map(f => {
  const w = Math.hypot(f.quad[1][0] - f.quad[0][0], f.quad[1][2] - f.quad[0][2]);
  return { x: f.feet[0], z: f.feet[2], r: Math.max(0.2, w * 0.5), d: Math.hypot(f.feet[0], f.feet[2]), name: f.name,
           a0: Math.atan2(f.quad[0][0], -f.quad[0][2]), a1: Math.atan2(f.quad[1][0], -f.quad[1][2]), top: f.quad[2][1] };
});
// its own footprint, from its skeleton in the standing pose: how far it reaches ahead, behind, aside
animal.group.position.set(0, 0, 0); animal.yaw = 0; animal.inner.rotation.y = 0; animal.face?.(0, true);
animal.update(0.016, 0); animal.group.updateMatrixWorld(true);
let ahead = 0.1, behind = 0.1, aside = 0.05;
{ // the skinned surface itself, in the pose it stands in (a sample of its vertices)
  const v = new THREE.Vector3();
  animal.root.traverse(m => {
    if (!m.isSkinnedMesh || !m.visible) return;
    const pos = m.geometry.attributes.position, step = Math.max(1, Math.floor(pos.count / 4000));
    for (let i = 0; i < pos.count; i += step) {
      v.fromBufferAttribute(pos, i); m.applyBoneTransform(i, v); v.applyMatrix4(m.matrixWorld);
      if (v.y > H * 1.6) continue;
      ahead = Math.max(ahead, v.z); behind = Math.max(behind, -v.z); aside = Math.max(aside, Math.abs(v.x));
    }
  });
}
// the painting's own centre, seen from your eye (the room is levelled, the painter may have looked down)
const LOOK0 = (() => { const T = room.toPano; if (!T) return { yaw: 0, pitch: 0 };
  const v = [-T[2][0], -T[2][1], -T[2][2]];                         // (toPano)^T · (0, 0, -1)
  return { yaw: Math.atan2(-v[0], -v[2]), pitch: Math.asin(Math.max(-1, Math.min(1, v[1]))) }; })();
// your eye: at the animal's eye height, where the painter stood (never higher than the painter, and
// never more than 45 cm below: lower than that the picture runs out under your feet)
// your eye: where the painter's was, so the scene opens exactly as it was painted
const camH = room.eye;
// what must stay in view (figures painted into the picture that are not cut out, e.g. a girl in her
// chair): figures_spec.json keep_visible, boxes on the painting → directions from your eye
const keepVisible = await fetch(`rooms/${ROOM}/figures_spec.json`).then(r => r.ok ? r.json() : {}).catch(() => ({}))
  .then(sp => (sp.keep_visible || []).map(([x0, y0, x1, y1]) => {
    const T = room.toPano || [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    const dirOf = (u, v) => { const p = [(u * 2 - 1) * room.painting.tx, (1 - v * 2) * room.painting.ty, -1];
      return [T[0][0] * p[0] + T[1][0] * p[1] + T[2][0] * p[2], T[0][1] * p[0] + T[1][1] * p[1] + T[2][1] * p[2], T[0][2] * p[0] + T[1][2] * p[1] + T[2][2] * p[2]]; };
    const a = dirOf(x0, (y0 + y1) / 2), b = dirOf(x1, (y0 + y1) / 2);
    return { a0: Math.atan2(a[0], -a[2]), a1: Math.atan2(b[0], -b[2]) };
  }));
// every person and animal painted in the picture (keepout.py: OWLv2 boxes): your animal must not
// stand in front of any of them. A summed-area table answers "how much of this box is painted
// figure" at once.
const KO = await new Promise(res => { const im = new Image(); im.onload = () => {
  const c = document.createElement('canvas'); c.width = im.width; c.height = im.height; const g = c.getContext('2d'); g.drawImage(im, 0, 0);
  const d = g.getImageData(0, 0, c.width, c.height).data, w = c.width, h = c.height, sat = new Float32Array((w + 1) * (h + 1));
  for (let y = 0; y < h; y++) { let row = 0; for (let x = 0; x < w; x++) { row += d[(y * w + x) * 4] > 128 ? 1 : 0; sat[(y + 1) * (w + 1) + x + 1] = sat[y * (w + 1) + x + 1] + row; } }
  res({ w, h, sat }); }; im.onerror = () => res(null); im.src = base + 'keepout.png?' + Date.now(); });
const NW = await new Promise(res => { const im = new Image(); im.onload = () => {
  const c = document.createElement('canvas'); c.width = im.width; c.height = im.height; const g = c.getContext('2d'); g.drawImage(im, 0, 0);
  res({ w: im.width, h: im.height, d: g.getImageData(0, 0, im.width, im.height).data }); }; im.onerror = () => res(null); im.src = base + 'nowalk.png?' + Date.now(); });
const onWater = p => NW && p && p[0] >= 0 && p[0] < 1 && p[1] >= 0 && p[1] < 1 && NW.d[(Math.floor(p[1] * NW.h) * NW.w + Math.floor(p[0] * NW.w)) * 4] > 128;
const uvOfP = (x, y, z) => { const T = room.toPano || [[1, 0, 0], [0, 1, 0], [0, 0, 1]]; const d = [x, y - room.eye, z];
  const q = [T[0][0] * d[0] + T[0][1] * d[1] + T[0][2] * d[2], T[1][0] * d[0] + T[1][1] * d[1] + T[1][2] * d[2], T[2][0] * d[0] + T[2][1] * d[1] + T[2][2] * d[2]];
  if (q[2] >= -1e-6) return null;
  return [(q[0] / -q[2] / room.painting.tx) * 0.5 + 0.5, 0.5 - (q[1] / -q[2] / room.painting.ty) * 0.5]; };
function koFrac(x, z, yaw) {          // the share of its box in the picture that covers painted figures
  if (!KO) return 0;
  const fx = Math.sin(yaw), fz = Math.cos(yaw), gy = groundAt(x, z);
  let u0 = 1e9, u1 = -1e9, v0 = 1e9, v1 = -1e9;
  for (const t of [-behind, ahead]) for (const sd of [-aside, aside]) for (const hh of [0, H]) {
    const p = uvOfP(x + fx * t + fz * sd, gy + hh, z + fz * t - fx * sd); if (!p) return 0;
    u0 = Math.min(u0, p[0]); u1 = Math.max(u1, p[0]); v0 = Math.min(v0, p[1]); v1 = Math.max(v1, p[1]);
  }
  const X0 = Math.max(0, Math.floor(u0 * KO.w)), X1 = Math.min(KO.w, Math.ceil(u1 * KO.w)), Y0 = Math.max(0, Math.floor(v0 * KO.h)), Y1 = Math.min(KO.h, Math.ceil(v1 * KO.h));
  if (X1 <= X0 || Y1 <= Y0) return 0;
  const W1 = KO.w + 1, sum = KO.sat[Y1 * W1 + X1] - KO.sat[Y0 * W1 + X1] - KO.sat[Y1 * W1 + X0] + KO.sat[Y0 * W1 + X0];
  return sum / ((X1 - X0) * (Y1 - Y0));
}
// the 3D painting's depth seen from your eye (sharp_align.py): its body must be in front of it
const DEPTH = SHARP && WKS.depth ? await fetch(base + 'depth_sharp.bin?' + Date.now()).then(r => r.ok ? r.arrayBuffer() : null).then(b => b && new Float32Array(b)).catch(() => null) : null;
function seenFrac(x, z, yaw) {    // the share of points on its body you can see from your eye
  if (!DEPTH) return 1;
  const [dw, dh] = WKS.depth, fx = Math.sin(yaw), fz = Math.cos(yaw), gy = groundAt(x, z);
  let n = 0, k = 0;
  for (const t of [-behind * 0.85, -behind * 0.4, 0, ahead * 0.5, ahead * 0.95]) for (const hh of [0.25, 0.55, 0.85, 1.0]) {
    const px = x + fx * t, py = gy + H * hh, pz = z + fz * t, p = uvOfP(px, py, pz);
    k++; if (!p || p[0] < 0 || p[0] >= 1 || p[1] < 0 || p[1] >= 1) continue;
    const d = DEPTH[Math.floor(p[1] * dh) * dw + Math.floor(p[0] * dw)];
    if (Math.hypot(px, py - room.eye, pz) < d * 1.04 + 0.15) n++;
  }
  return n / k;
}
let CLEAR = 0.25;                                                     // never closer than this to a figure (0.12 at the very least)
// the ground along the body (a straight slope fitted under it): its gradient and how far the
// ground strays from that line
function slopeUnder(x, z, yaw) {
  const fx = Math.sin(yaw), fz = Math.cos(yaw), T = [], G = [];
  for (let t = -behind; t <= ahead + 1e-6; t += 0.1) { T.push(t); G.push(groundAt(x + fx * t, z + fz * t)); }
  const n = T.length, mt = T.reduce((a, b) => a + b) / n, mg = G.reduce((a, b) => a + b) / n;
  let sxy = 0, sxx = 0; for (let i = 0; i < n; i++) { sxy += (T[i] - mt) * (G[i] - mg); sxx += (T[i] - mt) ** 2; }
  const b = sxy / Math.max(1e-6, sxx); let r = 0;
  for (let i = 0; i < n; i++) r = Math.max(r, Math.abs(G[i] - (mg + b * (T[i] - mt))));
  return { b, r, at0: mg - b * mt };
}
function fits(x, z, yaw) {
  const fx = Math.sin(yaw), fz = Math.cos(yaw), rx = fz, rz = -fx;
  // the 3D painting's ground is read from a single picture: a few cells of it may be missing or
  // rough. Most of the body (80 %) must be over open ground; the ground under it may slope along
  // the body (up to 15°, it leans with it) but not across it, and never step.
  let n = 0, open = 0;
  const ok = (px, pz) => RELAX ? hasGround(px, pz) : free(px, pz);
  if (GROUND) {
    if (!ok(x, z)) return false;
    const sl = slopeUnder(x, z, yaw);
    if (Math.abs(sl.b) > 0.27 || sl.r > 0.09) return false;      // up to 15°
    for (const t of [-behind * 0.7, 0, ahead * 0.7]) for (const sd of [-aside, aside]) {
      const g0 = groundAt(x + fx * t, z + fz * t), g1 = groundAt(x + fx * t + rx * sd, z + fz * t + rz * sd);
      if (Math.abs(g1 - g0) > 0.08) return false;
    }
  }
  for (let t = -behind; t <= ahead + 1e-6; t += 0.05) for (const s of [-aside, 0, aside]) {
    const px = x + fx * t + rx * s, pz = z + fz * t + rz * s;
    n++; if (ok(px, pz)) open++; else if (!GROUND) return false;
    for (const b of bodies) if (Math.hypot(px - b.x, pz - b.z) < b.r + CLEAR) return false;
  }
  return open >= 0.8 * n;
}
function score(x, z, yaw) {
  const d = Math.hypot(x, z), bearing = Math.atan2(x, -z);
  // the span of directions its body covers, seen from your eye (its footprint's corners)
  let bl = Infinity, bh = -Infinity;
  { const fx = Math.sin(yaw), fz = Math.cos(yaw);
    for (const t of [-behind, ahead]) for (const sd of [-aside, aside]) {
      const px = x + fx * t + fz * sd, pz = z + fz * t - fx * sd, b = Math.atan2(px, -pz);
      bl = Math.min(bl, b); bh = Math.max(bh, b);
    } }
  let s = 0;
  // side on to you: its heading across your line of sight
  s += 0.6 * Math.abs(Math.sin(yaw - Math.atan2(x, z)));
  for (const b of bodies) {
    const lo = Math.min(b.a0, b.a1), hi = Math.max(b.a0, b.a1);
    const overlap = Math.max(0, Math.min(hi, bh) - Math.max(lo, bl));
    if (b.d < d) s -= 16 * overlap;                                     // a figure in front of it hides it
    else s -= 16 * overlap * Math.min(1, 1.6 * H / Math.max(0.2, b.top)); // it hides a figure behind it
  }
  { const k = koFrac(x, z, yaw); s -= 30 * k + (k > 0.25 ? 50 : 0); }   // never in front of a painted figure
  { const v = seenFrac(x, z, yaw); s -= 30 * (1 - v) + (v < 0.9 ? 50 : 0); }   // never hidden behind the painting's things
  if (SHARP) {      // all of it inside the painted picture (not cut by its frame)
    const fx = Math.sin(yaw), fz = Math.cos(yaw), gy = groundAt(x, z); let out = 0;
    for (const t of [-behind, ahead]) for (const sd of [-aside, aside]) for (const hh of [0, H]) {
      const p = uvOfP(x + fx * t + fz * sd, gy + hh, z + fz * t - fx * sd);
      if (!p) { out = 1; continue; }
      out = Math.max(out, -p[0] + 0.03, p[0] - 0.97, -p[1] + 0.03, p[1] - 0.985);
    }
    if (out > 0) s -= 70 + 200 * out;
  }
  { // never on water or in the sky: every paw on painted ground
    const fx = Math.sin(yaw), fz = Math.cos(yaw), gy = groundAt(x, z); let wet = 0;
    for (const t of [-behind * 0.8, 0, ahead * 0.8]) for (const sd of [-aside, aside]) if (onWater(uvOfP(x + fx * t + fz * sd, gy, z + fz * t - fx * sd))) wet++;
    if (wet) s -= 80 + 10 * wet;
  }
  if (SHARP) {      // in the painting's foreground: its feet in the lower part of the picture, where painters put the ground you could walk on
    const p = uvOfP(x, groundAt(x, z), z);
    if (!p || p[1] < 0.5) s -= 60; else s += 4 * Math.min(1, (p[1] - 0.5) / 0.4);
  }
  for (const k of keepVisible) {                                      // never stand in front of them
    const lo = Math.min(k.a0, k.a1), hi = Math.max(k.a0, k.a1);
    s -= 20 * Math.max(0, Math.min(hi, bh) - Math.max(lo, bl));
  }
  s -= 0.25 * Math.abs(d - (other ? Math.min(3.5, Math.hypot(other.feet[0], other.feet[2])) : 2.5));   // at the scene's depth
  { const halfH0 = Math.atan(Math.max(room.painting.ty * innerWidth / innerHeight, room.painting.tx) * 1.02);
    if (d < 1.2 || Math.abs(Math.atan2(Math.sin(bearing + LOOK0.yaw), Math.cos(bearing + LOOK0.yaw))) > halfH0 - 0.15) s -= 60; }
  // all of it in the first view: its nearest paw no steeper than 22° below your eye
  { const fx = Math.sin(yaw), fz = Math.cos(yaw); let dn = 1e9;
    for (const t of [-behind, ahead]) dn = Math.min(dn, Math.hypot(x + fx * t, z + fz * t));
    const halfV0 = Math.atan(Math.max(room.painting.ty, room.painting.tx / (innerWidth / innerHeight)) * 1.02);
    // its paws in the picture if at all possible (a little cut by the frame's bottom edge is allowed, as
    // painters do with figures in front); and never much nearer than where the painted floor begins,
    // so it is seen at the painting's own scale, not looming in front of it
    const over = Math.atan2(camH, dn) - (halfV0 - 0.04 - LOOK0.pitch);
    if (over > 0) s -= 2 + 25 * over;
    const floorStart = room.eye / Math.max(0.05, Math.tan(Math.atan(room.painting.ty) - LOOK0.pitch));
    if (d < 0.7 * floorStart) s -= 60; }
  { // on the painted floor: as much of its footprint as possible
    const fx = Math.sin(yaw), fz = Math.cos(yaw); let n = 0, k = 0;
    for (let t = -behind; t <= ahead; t += 0.1) { k++; if (painted(x + fx * t, z + fz * t)) n++; }
    s += 0.8 * n / k;
  }                     // in the first view, not under your nose
  return s;
}
let best = null;
const target = other ? new THREE.Vector3(other.feet[0], 0, other.feet[2]) : new THREE.Vector3(0, 0, -2.6);
// every open spot of floor and every heading. Tried in turn, until one fits:
//  1 · beside the painted animal, looking at it (within 80°: the head turns the rest of the way),
//      its nose 0.3 – 1.8 m from it (or, if that animal is far off, 2.5 – 4.5 m in front of you,
//      looking its way)
//  2 · anywhere open, looking at the painted animal as well as it can
//  3 · the same, a little closer to the painted figures (never nearer than 12 cm)
function search(near) {
  let b = null;
  // the search reaches as far as the scene does (a landscape seen from a hill, a farm seen from above)
  const Rs = Math.min(-WK.origin[0] || room.radius || 7, 40), st = Math.max(0.05, Math.min(0.25, Rs / 70)), ys = Rs < 6 ? 10 : 20;
  for (let x = -Rs; x <= Rs; x += st) for (let z = -1.1; z >= -Rs; z -= st) {
    if (!(RELAX ? hasGround(x, z) : free(x, z))) continue;
    for (let yd = 0; yd < 360; yd += ys) {
      const yaw = yd * Math.PI / 180, fx = Math.sin(yaw), fz = Math.cos(yaw);
      const nx = x + fx * ahead, nz = z + fz * ahead;
      const tx_ = target.x - nx, tz_ = target.z - nz, nd = Math.hypot(tx_, tz_);
      const off = other ? Math.acos(Math.max(-1, Math.min(1, (tx_ * fx + tz_ * fz) / Math.max(1e-6, nd)))) : 0;
      if (near) {
        const farOff = other && Math.hypot(target.x, target.z) > 5.5;
        if (farOff) { const dd = Math.hypot(x, z), tdist = Math.hypot(target.x, target.z); if (dd < 2.5 || dd > Math.max(4.5, 0.7 * tdist) || dd > tdist - 1) continue; }
        else if (other && (nd < 0.3 || nd > 1.8)) continue;
        if (off > (farOff ? 0.9 : 1.4)) continue;
      }
      if (!fits(x, z, yaw)) continue;
      const sc = score(x, z, yaw) - 0.3 * Math.min(nd, 4) - 0.3 * off;
      if (sc < -40) continue;                                       // not in the first view at all
      if (!b || sc > b.sc) b = { x, z, yaw, sc, off };
    }
  }
  return b;
}
best = search(true) || search(false);
if (!best) { CLEAR = 0.12; best = search(true) || search(false); }
if (!best && GROUND) { RELAX = true; best = search(true) || search(false); }
if (!best) console.warn('no open floor for this animal here');
if (!best) animal.group.visible = false;                            // never floating, never inside something
const spot = new THREE.Vector3(best?.x ?? 0, 0, best?.z ?? -2);
const toward = best?.yaw ?? Math.PI;
animal.group.position.copy(spot);
animal.yaw = toward; animal.inner.rotation.y = toward;
animal.face?.(toward, true);
// on a slope it leans with the ground (a little less than the ground does, as animals do)
let lean = 0;
if (GROUND && best) {
  const fx = Math.sin(toward), fz = Math.cos(toward);
  lean = -Math.atan(slopeUnder(spot.x, spot.z, toward).b);      // with the slope: every paw on the ground
  animal.inner.rotation.order = 'YXZ'; animal.inner.rotation.x = lean;
}
// it looks at the painted animal (its head turns; its body stays where it was placed)
if (other) animal.gazeAt = new THREE.Vector3(other.feet[0], (other.feet[1] || 0) + (other.height || 0.3) * 0.8, other.feet[2]);
console.log('stands at', spot.x.toFixed(2), spot.z.toFixed(2), 'facing', (toward * 180 / Math.PI).toFixed(0), 'footprint', ahead.toFixed(2), behind.toFixed(2), aside.toFixed(2));
animal.play?.('idle');
animal.idleT = Infinity;                                        // it stands still: no random gestures

// feet flat on the floor: every frame, after the animation, each paw (ankle → tip of the toes) is
// turned level, and the whole animal is lowered or raised so the paws rest on the floor, never on
// tiptoe and never floating. Works on any rig whose foot bones are called ankle / foot / paw / hoof.
const V3 = THREE.Vector3, Q = THREE.Quaternion;
const feet = [];
animal.root.traverse(b => {
  if (!b.isBone || !/ankle|foot|paw|hoof/i.test(b.name) || /ankle|foot|paw|hoof/i.test(b.parent?.name || '')) return;
  let tip = b; while (tip.children.some(c => c.isBone)) tip = tip.children.find(c => c.isBone);
  if (tip !== b) feet.push({ bone: b, tip });
});
function plantFeet() {
  if (!feet.length) return;
  animal.group.updateMatrixWorld(true);
  const a = new V3(), t = new V3(), wq = new Q(), pq = new Q(), fix = new Q();
  let low = Infinity;
  for (const f of feet) {
    f.bone.getWorldPosition(a); f.tip.getWorldPosition(t);
    const d = t.clone().sub(a), flat = new V3(d.x, 0, d.z);
    if (flat.lengthSq() > 1e-10 && d.lengthSq() > 1e-10) {
      fix.setFromUnitVectors(d.normalize(), flat.normalize());
      f.bone.getWorldQuaternion(wq); f.bone.parent.getWorldQuaternion(pq);
      f.bone.quaternion.copy(pq.invert().multiply(fix.multiply(wq)));
      f.bone.updateMatrixWorld(true);
    }
    f.bone.getWorldPosition(a); f.tip.getWorldPosition(t);
    low = Math.min(low, a.y, t.y);
  }
  // the bones run through the middle of the paw: the pad is a little below them
  animal.group.position.y += groundY - low + H * 0.012;
}

// the floor's real height where the animal stands (the room's floor is not perfectly flat)
const groundY = SHARP ? (() => {
  // the 3D painting's ground under its footprint (the median of its samples)
  // (on a slope: the slope's line where its lowest paws stand)
  const sl = slopeUnder(spot.x, spot.z, toward);
  return sl.at0 + sl.b * (sl.b > 0 ? -behind * 0.7 : ahead * 0.7);
})() : (() => {
  // the room's own surface points under the footprint (within 25 cm)
  const P = roomMesh.geometry.attributes.position.array, ys = [];
  for (let k = 0; k < P.length; k += 3) if (P[k + 1] > -0.8 && P[k + 1] < 0.5 && Math.hypot(P[k] - spot.x, P[k + 2] - spot.z) < 0.25) ys.push(P[k + 1]);
  if (ys.length < 3) { if (SHARP) return 0; animal.group.visible = false; return 0; }   // the 3D painting's floor is at 0; else no ground: not shown
  // the height most of them share (a 3 cm band): the ground; stray points far above or below don't count
  ys.sort((a, b) => a - b);
  let bi = 0, bn = 0;
  for (let i = 0, j = 0; i < ys.length; i++) { while (ys[j] < ys[i] - 0.03) j++; if (i - j + 1 > bn) { bn = i - j + 1; bi = i; } }
  return ys[bi] - 0.015;
})();

// its shadow on the floor. The painting's light comes in through the open door on the left (the
// painted dog's shadow falls to the right and towards you), so a light from there casts the
// animal's real shadow onto a floor that shows only shadow; a soft dark patch right under the body
// and paws (where little light reaches) grounds it.
animal.shadow.visible = false;
const sun = new THREE.DirectionalLight(0xffffff, 0);           // casts shadow only: the animal keeps its own light
sun.position.set(spot.x - 2.2, groundY + 2.6, spot.z - 1.2); sun.target.position.set(spot.x, groundY, spot.z);
sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 6; sun.shadow.bias = -0.0008;
Object.assign(sun.shadow.camera, { left: -2, right: 2, top: 2, bottom: -2, near: 0.5, far: 8 });
scene.add(sun, sun.target);
animal.root.traverse(o => { if (o.isMesh) o.castShadow = true; });
const catcher = new THREE.Mesh(new THREE.PlaneGeometry(4, 4).rotateX(-Math.PI / 2), new THREE.ShadowMaterial({ opacity: 0.42, color: 0x1a120c, depthWrite: false }));
catcher.position.set(spot.x, groundY + 0.012, spot.z); catcher.receiveShadow = true; catcher.renderOrder = 1000;   // after the 3D painting, or it would cover the shadow
scene.add(catcher);
{ // contact: a soft dark oval under the body
  const c = document.createElement('canvas'); c.width = c.height = 128; const g = c.getContext('2d');
  const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64); gr.addColorStop(0, 'rgba(20,14,10,0.55)'); gr.addColorStop(0.6, 'rgba(20,14,10,0.22)'); gr.addColorStop(1, 'rgba(20,14,10,0)');
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  var contact = new THREE.Mesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }));
  contact.renderOrder = 1001; scene.add(contact);
}
function placeContact() {
  // follows the four paws: stretched over them, a little wider than the body
  const pts = feet.map(f => f.bone.getWorldPosition(new V3()));
  if (!pts.length) return;
  const c = pts.reduce((a, b) => a.add(b), new V3()).multiplyScalar(1 / pts.length);
  const fwd = new V3(Math.sin(animal.inner.rotation.y), 0, Math.cos(animal.inner.rotation.y));
  let len = 0; for (const p of pts) len = Math.max(len, Math.abs(p.clone().sub(c).dot(fwd)));
  contact.position.set(c.x, groundY + 0.013, c.z);
  contact.rotation.y = animal.inner.rotation.y;
  contact.scale.set(H * 0.55, 1, 2 * len + H * 0.45);
}

// ------------------------------------------------------------------ the head: turns, never moves
const LIMIT_YAW = THREE.MathUtils.degToRad(room.limits?.yaw ?? 90), LIMIT_PITCH = THREE.MathUtils.degToRad(room.limits?.pitch ?? 30);
// your eye: at the animal's eye height, where the painter stood (never higher than the painter)
const eyeH = camH;
camera.position.set(0, eyeH, 0);
// first look: the painted scene, with your animal at the lower left of the view
const look = { yaw: LOOK0.yaw, pitch: LOOK0.pitch }, lookTarget = { ...look };
function aim(dt) {
  look.yaw += (lookTarget.yaw - look.yaw) * Math.min(1, dt * 8);
  look.pitch += (lookTarget.pitch - look.pitch) * Math.min(1, dt * 8);
  const cp = Math.cos(look.pitch);
  // your head is held the way the painter held his: the painting is upright in your view, even
  // where the room's ground leans a little (the painter's "up", in the room)
  if (room.toPano) camera.up.set(room.toPano[1][0], room.toPano[1][1], room.toPano[1][2]);
  camera.lookAt(camera.position.x - Math.sin(look.yaw) * cp, eyeH + Math.sin(look.pitch), camera.position.z - Math.cos(look.yaw) * cp);
}
// the head stops where the picture stops: the edge of the view never goes past what was painted
// or grown (about 128° to each side, 40° down, 48° up), whatever the screen's shape
const D = THREE.MathUtils.degToRad;
function limits() {
  const halfV = D(camera.fov / 2), halfH = Math.atan(Math.tan(halfV) * camera.aspect);
  return { yaw: Math.max(0, Math.min(LIMIT_YAW, D(126) - halfH)), down: Math.max(0, Math.min(LIMIT_PITCH, D(40) - halfV)), up: Math.max(0, Math.min(LIMIT_PITCH, D(48) - halfV)) };
}
function clampLook() {
  const L = limits();
  lookTarget.yaw = THREE.MathUtils.clamp(lookTarget.yaw, -L.yaw, L.yaw);
  lookTarget.pitch = THREE.MathUtils.clamp(lookTarget.pitch, LOOK0.pitch - L.down, LOOK0.pitch + L.up);   // around where the painter looked
}
const turn = (dy, dp) => { lookTarget.yaw += dy; lookTarget.pitch += dp; clampLook(); };
let drag = null;
const el = renderer.domElement;
el.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY }; el.setPointerCapture(e.pointerId); });
el.addEventListener('pointermove', e => {
  if (!drag) return;
  const k = camera.fov / innerHeight * Math.PI / 180;            // the scene follows the finger
  turn((e.clientX - drag.x) * k, (e.clientY - drag.y) * k);
  drag.x = e.clientX; drag.y = e.clientY;
});
el.addEventListener('pointerup', () => { drag = null; });
addEventListener('keydown', e => {
  if (e.key === 'Escape') history.back();
  const s = 0.12;
  if (e.key === 'ArrowLeft') turn(s, 0);
  if (e.key === 'ArrowRight') turn(-s, 0);
  if (e.key === 'ArrowUp') turn(0, s * 0.6);
  if (e.key === 'ArrowDown') turn(0, -s * 0.6);
});

// ------------------------------------------------------------------ loop
function resize() {
  renderer.setSize(innerWidth, innerHeight); camera.aspect = innerWidth / innerHeight;
  // the painting fills the view at its own proportions, the whole of it; a wider screen shows the
  // room continuing at the sides
  camera.fov = 2 * Math.atan(Math.max(room.painting.ty, room.painting.tx / camera.aspect) * 1.02) * 180 / Math.PI;
  camera.updateProjectionMatrix(); clampLook();
}
addEventListener('resize', resize); resize();
// inside the painting the animal is repainted in the painting's manner (?fx=0 shows it unpainted)
const fx = params.get('fx') === '0' ? null : paintFX(renderer, room.look || 'oil', room.palette);
// the painter's own animal (the nearest painted animal, else the nearest painted figure): its
// brushwork goes onto yours, and its colours pull on yours
// (an animal of the same build first: for a wolf a painted dog, a fox, a lion; for a bird a bird;
// among those, the one nearest you, whose brushwork is the most legible)
const BUILD = { wolf: 'canine', dog: 'canine', fox: 'canine', lion: 'cat', tiger: 'cat', leopard: 'cat', cat: 'cat', lynx: 'cat',
  horse: 'hoof', deer: 'hoof', stag: 'hoof', donkey: 'hoof', zebra: 'hoof', lioness: 'cat', ox: 'hoof', cow: 'hoof', calf: 'hoof', goat: 'hoof', sheep: 'hoof', boar: 'hoof', pig: 'hoof', bear: 'cat', rabbit: 'small', squirrel: 'small', hedgehog: 'small',
  bird: 'bird', peacock: 'bird', parrot: 'bird', owl: 'bird', duck: 'bird', chicken: 'bird', swan: 'bird', person: 'person' };
const myKind = (pick.id || '').replace(/^.*_/, '');
const refFig = (room.figures || []).filter(f => f.file).map(f => {
  const b = BUILD[f.kind] || 'other', mb = BUILD[myKind] || 'canine';
  const sim = f.kind === myKind ? 0 : b === mb ? 1 : (b !== 'bird' && b !== 'person' && mb !== 'bird') ? 2 : b === 'person' ? 3.5 : 4;
  return { f, k: sim * 10 + Math.hypot(f.feet[0], f.feet[2]) };
}).sort((a, b) => a.k - b.k)[0]?.f;
console.log('brushwork from the painted', refFig?.kind, refFig?.name);
let refStats = null;
if (fx && refFig?.file) {
  const t = await loadTex(base + refFig.file, true).catch(() => null);
  if (t) { t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; fx.setRef(t);
    const c = document.createElement('canvas'), w = 160, h = Math.max(1, Math.round(160 * t.image.height / t.image.width));
    c.width = w; c.height = h; const g = c.getContext('2d'); g.drawImage(t.image, 0, 0, w, h);
    const d = g.getImageData(0, 0, w, h).data, lin = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    const m = [0, 0, 0], q = [0, 0, 0]; let n = 0;
    for (let i = 0; i < d.length; i += 4) { if (d[i + 3] < 200) continue; n++; for (let k = 0; k < 3; k++) { const v = lin(d[i + k]); m[k] += v; q[k] += v * v; } }
    if (n > 50) { const mu = m.map(v => v / n); refStats = { mean: mu, sd: q.map((v, k) => Math.sqrt(Math.max(1e-6, v / n - mu[k] * mu[k]))) }; }
  }
}
if (fx) fx.mat.uniforms.detailK.value = 0;     // (laying the painted animal's own texture on gave stripes: its colours are used, not its texture)
const boxV = new THREE.Vector3();
function refScreen() {            // how big the painter's own animal is on the screen
  let u0 = 1e9, u1 = -1e9, v0 = 1e9, v1 = -1e9;
  for (const q of refFig.quad) { boxV.set(q[0], q[1], q[2]).project(camera); u0 = Math.min(u0, boxV.x); u1 = Math.max(u1, boxV.x); v0 = Math.min(v0, boxV.y); v1 = Math.max(v1, boxV.y); }
  return [(u1 - u0) * 0.5, (v1 - v0) * 0.5];
}
function animalBox() {            // where your animal is on the screen (0..1, as the paint pass sees it)
  const P0 = animal.group.position, fx_ = Math.sin(animal.yaw), fz_ = Math.cos(animal.yaw);
  let u0 = 1e9, u1 = -1e9, v0 = 1e9, v1 = -1e9;
  for (const t of [-behind, ahead]) for (const sd of [-aside, aside]) for (const h of [0, H * 1.05]) {
    boxV.set(P0.x + fx_ * t + fz_ * sd, P0.y + h, P0.z + fz_ * t - fx_ * sd).project(camera);
    u0 = Math.min(u0, boxV.x * 0.5 + 0.5); u1 = Math.max(u1, boxV.x * 0.5 + 0.5); v0 = Math.min(v0, boxV.y * 0.5 + 0.5); v1 = Math.max(v1, boxV.y * 0.5 + 0.5);
  }
  // facing left or right: the painted animal's brushwork is laid on the same way round
  const flip = Math.sin(animal.yaw - Math.atan2(P0.x, P0.z)) > 0;
  return flip ? [u1, v0, u0, v1] : [u0, v0, u1, v1];
}
renderer.setAnimationLoop(() => {
  const dt = Math.min(0.05, clock.getDelta()), t = clock.elapsedTime;
  animal.update(dt, t);
  // it stands: no walking or hopping cycle in place
  if (animal.actions?.idle && animal.current !== animal.actions.idle && !animal.target) animal.play('idle', 0.2);
  animal.group.position.y = 0; plantFeet(); placeContact();
  animal.updateStyle?.(renderer);
  aim(dt);
  if (fx) { const b = animalBox(); fx.setBox(...b); if (refFig?.quad) fx.setRefScale(...refScreen()); fx.render(scene, camera, animal.group); } else renderer.render(scene, camera);
});
// the animal takes on the painting's light and colour where it stands: the painting around it is
// measured (mean and spread of its colours), and the paint pass moves the animal's colours onto them
async function matchLight() {
  if (!fx || !animal.group.visible) return;
  const im = new Image(); im.src = base + room.painting.file; await im.decode();
  const cw = 720, ch = Math.round(720 * im.height / im.width);
  const cv = document.createElement('canvas'); cv.width = cw; cv.height = ch;
  const g = cv.getContext('2d', { willReadFrequently: true }); g.drawImage(im, 0, 0, cw, ch);
  const T = room.toPano || [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  const uvOf = p => { const d = [p.x - EYE.x, p.y - EYE.y, p.z - EYE.z];
    const q = [T[0][0] * d[0] + T[0][1] * d[1] + T[0][2] * d[2], T[1][0] * d[0] + T[1][1] * d[1] + T[1][2] * d[2], T[2][0] * d[0] + T[2][1] * d[1] + T[2][2] * d[2]];
    if (q[2] >= 0) return null;
    return [(q[0] / -q[2] / room.painting.tx) * 0.5 + 0.5, 0.5 - (q[1] / -q[2] / room.painting.ty) * 0.5]; };
  const fx_ = Math.sin(animal.yaw), fz_ = Math.cos(animal.yaw), P0 = animal.group.position;
  const pts = [];
  for (const t of [-behind, ahead]) for (const sd of [-aside, aside]) for (const h of [0, H]) pts.push(uvOf(new THREE.Vector3(P0.x + fx_ * t + fz_ * sd, P0.y + h, P0.z + fz_ * t - fx_ * sd)));
  const ok = pts.filter(Boolean); if (!ok.length) return;
  let u0 = Math.min(...ok.map(p => p[0])), u1 = Math.max(...ok.map(p => p[0])), v0 = Math.min(...ok.map(p => p[1])), v1 = Math.max(...ok.map(p => p[1]));
  const cu = (u0 + u1) / 2, cvv = (v0 + v1) / 2, hu = Math.max(0.06, (u1 - u0)) * 1.2, hv = Math.max(0.06, (v1 - v0)) * 1.2;   // a ring of painting around it
  u0 = Math.max(0, cu - hu); u1 = Math.min(1, cu + hu); v0 = Math.max(0, cvv - hv); v1 = Math.min(1, cvv + hv);
  if (u1 <= u0 || v1 <= v0) return;
  const rw = Math.max(1, Math.ceil((u1 - u0) * cw)), rh = Math.max(1, Math.ceil((v1 - v0) * ch));
  const data = g.getImageData(Math.floor(u0 * cw), Math.floor(v0 * ch), rw, rh).data;
  { // how finely the painter painted here: fine detail (Brueghel) → a fine brush; broad (Hicks) → broad
    let e = 0, m = 0;
    for (let y = 1; y < rh - 1; y++) for (let x = 1; x < rw - 1; x++) { const i = (y * rw + x) * 4;
      const L = q => data[q] * 0.3 + data[q + 1] * 0.59 + data[q + 2] * 0.11;
      e += Math.abs(4 * L(i) - L(i - 4) - L(i + 4) - L(i - rw * 4) - L(i + rw * 4)); m++; }
    const E = e / Math.max(1, m);                                       // ≈ 4 (smooth) … 30+ (fine detail)
    fx.brushK = Math.max(0.3, Math.min(1.1, 9 / Math.max(1, E)));
    console.log('painting detail', E.toFixed(1), '→ brush ×', fx.brushK.toFixed(2));
  }
  const lin = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const m = [0, 0, 0], q = [0, 0, 0]; let n = 0;
  for (let i = 0; i < data.length; i += 4) { n++; for (let k = 0; k < 3; k++) { const v = lin(data[i + k]); m[k] += v; q[k] += v * v; } }
  const mean = m.map(v => v / n), sd = q.map((v, k) => Math.sqrt(Math.max(1e-6, v / n - mean[k] * mean[k])));
  // the light where it stands, and a little of the colours the painter gave his own animals
  const kR = refStats ? 0.5 : 0;
  // (the painter's animal's hue, at the brightness of the light where yours stands)
  const lumL = (mean[0] + mean[1] + mean[2]) / 3, lumR = refStats ? (refStats.mean[0] + refStats.mean[1] + refStats.mean[2]) / 3 : 1;
  const tgt = refStats ? { mean: mean.map((v, k) => v * (1 - kR) + refStats.mean[k] * (lumL / Math.max(1e-3, lumR)) * kR),
                           sd: sd.map((v, k) => v * (1 - kR) + refStats.sd[k] * (lumL / Math.max(1e-3, lumR)) * kR) } : { mean, sd };
  // how far: fine old-master oils keep the animal's own modelling (they painted animals true to life);
  // folk, expressionist and flat manners take it much further
  const strength = { oil: 0.45, gilded: 0.5, splat: 0.65, dots: 0.7, flat: 0.8, woodblock: 0.8, facet: 0.3, ink: 0.9 }[room.look] ?? 0.6;
  const r = fx.calibrate(scene, camera, animal.group, tgt, strength);
  console.log('light matched', JSON.stringify(r));
}
setTimeout(() => document.getElementById('veil').classList.add('off'), 300);
setTimeout(() => matchLight().catch(e => console.warn('light match failed', e)), 1500);
window.__room = { search, setRelax: v => { RELAX = v; }, fx, seenFrac, koFrac, groundAt, animal, camera, room, look: lookTarget, turn, fits, score, bodies, free, foot: () => ({ ahead, behind, aside }) };
// leaving the painting as a sculpture: your animal, as it is painted here, becomes Gaussian splats
document.getElementById('toSculpt')?.addEventListener('click', async e => {
  e.currentTarget.disabled = true;
  const { toSculpture } = await import('./sculptsplat.js');
  toSculpture({ renderer, scene, camera, animal, fx, room, base }).catch(err => console.error('sculpture failed', err));
});
