// From the painting to the sculpture, without a cut.
//
// Your animal, exactly as it stands in the painting (repainted in the painting's manner by the
// room's own paint pass), is photographed from all round, the way a Gaussian Splat is made from
// photos: every view gives colour (the painted animal) and depth (its real shape, facets and all).
// Each pixel becomes a point on the body; points are merged into one cloud and every point
// becomes a Gaussian splat: a small flat oriented ellipsoid of colour. The room fades and the
// sculpture assembles itself in the same window.
//
// Kinds of sculpture made from the same cloud:
//   paint   – dense splats lying on the skin: the painted animal in the round
//   stroke  – fewer, long splats wrapped round the body: brushstrokes in space
//   contour – only rings cut through the body at even steps: the abstract outline of it
//   stars   – a sparse, glowing dust of it
// Each stands on a lump of the painting's own ground.
import * as THREE from 'three';
import { OrbitControls } from '/animals-in-the-archive/vendor/three-0.170.0/examples/jsm/controls/OrbitControls.js';

const SZ = 512, VIEWS = [];
for (const [el, n] of [[12, 8], [42, 6], [-20, 4], [80, 1]]) for (let k = 0; k < n; k++) VIEWS.push([el * Math.PI / 180, (k / n) * Math.PI * 2 + (el > 30 ? .4 : 0)]);

const packMat = new THREE.ShaderMaterial({          // copies the depth buffer into a float image we can read
  uniforms: { tDepth: { value: null } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }',
  fragmentShader: 'uniform sampler2D tDepth; varying vec2 vUv; void main(){ gl_FragColor = vec4(texture2D(tDepth, vUv).x, 0., 0., 1.); }',
});
const quadScene = new THREE.Scene(); quadScene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), packMat));
const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);

// ---------------------------------------------------------------- 1 · photograph the painted animal
async function capture({ renderer, scene, animal, fx, roomCamera, painting }) {
  const vis0 = animal.group.visible; animal.group.visible = true;      // (the room may have had no place for it)
  const box = new THREE.Box3().setFromObject(animal.group, true), size = box.getSize(new THREE.Vector3()), ctr = box.getCenter(new THREE.Vector3());
  const R = size.length() * .5;
  // how big the animal is on the room's screen: the paint pass's brush keeps the same size against the animal
  const db = renderer.getDrawingBufferSize(new THREE.Vector2());
  const roomPx = (() => { let y0 = 1e9, y1 = -1e9; const v = new THREE.Vector3();
    for (let k = 0; k < 8; k++) { v.set(k & 1 ? box.max.x : box.min.x, k & 2 ? box.max.y : box.min.y, k & 4 ? box.max.z : box.min.z).project(roomCamera); y0 = Math.min(y0, v.y); y1 = Math.max(y1, v.y); }
    return Math.max(40, (y1 - y0) * .5 * db.y); })();
  // only the animal (and the lights) stay; the painting's own colour behind it
  const hidden = [];
  scene.traverse(o => { if (!(o.isMesh || o.isPoints || o.isLine || o.isSprite) || !o.visible) return; let a = o; while (a && a !== animal.group) a = a.parent; if (!a) { hidden.push(o); o.visible = false; } });
  const bg0 = scene.background; scene.background = new THREE.Color(painting.mean[0], painting.mean[1], painting.mean[2]);
  const pr0 = renderer.getPixelRatio(), sz0 = renderer.getSize(new THREE.Vector2());
  renderer.setPixelRatio(1); renderer.setSize(SZ, SZ, false);
  const cam = new THREE.PerspectiveCamera(30, 1, Math.max(.01, R * .2), R * 12), dist = R / Math.sin(15 * Math.PI / 180) * 1.05;
  const brush0 = fx?.brushK ?? 1; if (fx) fx.brushK = Math.min(4, brush0 * (SZ * .8) / roomPx);
  const rtD = new THREE.WebGLRenderTarget(SZ, SZ, { depthTexture: new THREE.DepthTexture(SZ, SZ, THREE.FloatType) }), rtP = new THREE.WebGLRenderTarget(SZ, SZ, { type: THREE.FloatType });
  const c2 = document.createElement('canvas'); c2.width = c2.height = SZ; const g2 = c2.getContext('2d', { willReadFrequently: true });
  const shots = [], v = new THREE.Vector3();
  for (const [el, az] of VIEWS) {
    cam.position.set(ctr.x + Math.cos(el) * Math.sin(az) * dist, ctr.y + Math.sin(el) * dist, ctr.z + Math.cos(el) * Math.cos(az) * dist); cam.lookAt(ctr); cam.updateMatrixWorld(); cam.updateProjectionMatrix();
    animal.updateStyle?.(renderer);
    // colour: the animal through the room's paint pass
    if (fx) { let u0 = 1, u1 = 0, v0 = 1, v1 = 0; for (let k = 0; k < 8; k++) { v.set(k & 1 ? box.max.x : box.min.x, k & 2 ? box.max.y : box.min.y, k & 4 ? box.max.z : box.min.z).project(cam);
        u0 = Math.min(u0, v.x * .5 + .5); u1 = Math.max(u1, v.x * .5 + .5); v0 = Math.min(v0, v.y * .5 + .5); v1 = Math.max(v1, v.y * .5 + .5); }
      fx.setBox(u0, v0, u1, v1); fx.render(scene, cam, animal.group); }
    else { renderer.setRenderTarget(null); renderer.render(scene, cam); }
    g2.drawImage(renderer.domElement, 0, 0, SZ, SZ); const col = g2.getImageData(0, 0, SZ, SZ).data;
    // depth: the real surface, whatever the style's shader did to it
    renderer.setRenderTarget(rtD); renderer.setClearColor(0x000000, 0); renderer.clear(); const bg = scene.background; scene.background = null; renderer.render(scene, cam); scene.background = bg;
    packMat.uniforms.tDepth.value = rtD.depthTexture; renderer.setRenderTarget(rtP); renderer.render(quadScene, quadCam);
    const dp = new Float32Array(SZ * SZ * 4); renderer.readRenderTargetPixels(rtP, 0, 0, SZ, SZ, dp); renderer.setRenderTarget(null);
    shots.push({ cam: cam.clone(), col, dp });
    await new Promise(r => setTimeout(r, 0));
  }
  if (fx) fx.brushK = brush0;
  renderer.setPixelRatio(pr0); renderer.setSize(sz0.x, sz0.y, false);
  hidden.forEach(o => o.visible = true); scene.background = bg0; animal.group.visible = vis0;
  rtD.dispose(); rtP.dispose();
  return { shots, box, ctr, R };
}

// ---------------------------------------------------------------- 2 · from photographs to one cloud of points
function toPoints({ shots, R }) {
  const vs = R * 2 / 260;                                        // merge cell: about one pixel of a view
  const best = new Map(), inv = new THREE.Matrix4(), p = new THREE.Vector3();
  const dAt = (dp, i) => dp[i * 4];
  for (const { cam, col, dp } of shots) {
    inv.copy(cam.projectionMatrixInverse).premultiply(cam.matrixWorld);
    const W = SZ, P = new Float32Array(W * W * 3), ok = new Uint8Array(W * W);
    for (let y = 0; y < W; y++) for (let x = 0; x < W; x++) { const i = y * W + x, d = dAt(dp, i); if (d >= .9999) continue;
      p.set((x + .5) / W * 2 - 1, (y + .5) / W * 2 - 1, d * 2 - 1).applyMatrix4(inv); P[i * 3] = p.x; P[i * 3 + 1] = p.y; P[i * 3 + 2] = p.z; ok[i] = 1; }
    const eye = cam.position;
    for (let y = 2; y < W - 2; y += 2) for (let x = 2; x < W - 2; x += 2) { const i = y * W + x; if (!ok[i]) continue;
      // inside the silhouette by a margin: the paint pass smears the edge into the background
      if (!ok[i - 2] || !ok[i + 2] || !ok[i - 2 * W] || !ok[i + 2 * W] || !ok[i - 2 * W - 2] || !ok[i + 2 * W + 2]) continue;
      const ax = P[(i + 1) * 3] - P[(i - 1) * 3], ay = P[(i + 1) * 3 + 1] - P[(i - 1) * 3 + 1], az = P[(i + 1) * 3 + 2] - P[(i - 1) * 3 + 2];
      const bx = P[(i + W) * 3] - P[(i - W) * 3], by = P[(i + W) * 3 + 1] - P[(i - W) * 3 + 1], bz = P[(i + W) * 3 + 2] - P[(i - W) * 3 + 2];
      let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx; const nl = Math.hypot(nx, ny, nz); if (nl < 1e-12) continue; nx /= nl; ny /= nl; nz /= nl;
      const X = P[i * 3], Y = P[i * 3 + 1], Z = P[i * 3 + 2]; let ex = eye.x - X, ey = eye.y - Y, ez = eye.z - Z; const el = Math.hypot(ex, ey, ez); ex /= el; ey /= el; ez /= el;
      let face = nx * ex + ny * ey + nz * ez; if (face < 0) { nx = -nx; ny = -ny; nz = -nz; face = -face; }
      if (face < .25) continue;                                  // grazing: a smeared, stretched sample
      const yi = W - 1 - y, ci = (yi * W + x) * 4;                // the colour image is upside down to GL
      const key = `${Math.floor(X / vs)},${Math.floor(Y / vs)},${Math.floor(Z / vs)}`, b = best.get(key);
      if (!b || face > b[9]) best.set(key, [X, Y, Z, nx, ny, nz, col[ci], col[ci + 1], col[ci + 2], face]);
    }
  }
  return [...best.values()];
}

// an abstract painting's animal is cut into flat planes (Marc's crystals): the body is split into
// patches, every point is pressed flat onto its patch's plane and takes one of three tones of its colour
function facet(pts, R, K = 140) {
  const seeds = []; for (let k = 0; k < K; k++) seeds.push(pts[Math.floor(Math.random() * pts.length)]);
  const grp = pts.map(p => { let b = 0, bd = 1e9; for (let k = 0; k < K; k++) { const s = seeds[k], d = (p[0] - s[0]) ** 2 + (p[1] - s[1]) ** 2 + (p[2] - s[2]) ** 2; if (d < bd) { bd = d; b = k; } } return b; });
  const acc = seeds.map(() => [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
  pts.forEach((p, i) => { const a = acc[grp[i]]; for (let j = 0; j < 9; j++) a[j] += p[j]; a[9]++; });
  return pts.map((p, i) => { const a = acc[grp[i]], n = a[9];
    const c = [a[0] / n, a[1] / n, a[2] / n]; let nx = a[3], ny = a[4], nz = a[5]; const l = Math.hypot(nx, ny, nz) || 1; nx /= l; ny /= l; nz /= l;
    const d = (p[0] - c[0]) * nx + (p[1] - c[1]) * ny + (p[2] - c[2]) * nz;
    const tone = [.72, 1, 1.25][(grp[i] * 7) % 3] * (.85 + .3 * Math.max(0, ny));          // three flat values, lit a little from above
    return [p[0] - nx * d, p[1] - ny * d, p[2] - nz * d, nx, ny, nz, Math.min(255, a[6] / n * tone), Math.min(255, a[7] / n * tone), Math.min(255, a[8] / n * tone), p[9]]; });
}

// ---------------------------------------------------------------- 3 · a lump of the painting's ground to stand on
function plinth(painting, foot, R, n) {
  const out = [], img = painting.px, Wp = painting.w, Hp = painting.h;
  const Rb = R * .82, h = R * .28, noise = a => Math.sin(a * 3 + 1.7) * .08 + Math.sin(a * 5 + .4) * .05 + Math.sin(a * 9) * .03;
  for (let k = 0; k < n; k++) {
    const a = Math.random() * Math.PI * 2, rr = Rb * (1 + noise(a)), side = Math.random() < .45;
    let x, y, z, nx, ny, nz, u, v;
    if (!side) { const r = rr * Math.sqrt(Math.random()); x = Math.cos(a) * r; z = Math.sin(a) * r; y = -Math.pow(r / rr, 4) * h * .25 + (Math.random() - .5) * R * .004; nx = 0; ny = 1; nz = 0;
      u = .5 + x / (Rb * 2) * .55; v = .8 + z / (Rb * 2) * .3; }                                      // the picture's ground, laid flat
    else { const t = Math.random(), k2 = 1 - t * .18; x = Math.cos(a) * rr * k2; z = Math.sin(a) * rr * k2; y = -h * .25 - t * h * .75; nx = Math.cos(a); ny = .25; nz = Math.sin(a);
      u = a / (Math.PI * 2); v = .78 + t * .2; }                                              // its earth, darker, round the sides
    const px = Math.min(Wp - 1, Math.max(0, Math.floor(u * Wp))), py = Math.min(Hp - 1, Math.max(0, Math.floor(v * Hp))), i = (py * Wp + px) * 4, dk = side ? .62 : 1;
    out.push([foot.x + x, foot.y + y, foot.z + z, nx, ny, nz, img[i] * dk, img[i + 1] * dk, img[i + 2] * dk, 1, 1]);
  }
  return out;
}

// ---------------------------------------------------------------- 4 · points → Gaussian splats (.splat: 32 bytes each)
const qtmp = new THREE.Quaternion(), mtmp = new THREE.Matrix4(), T = new THREE.Vector3(), B = new THREE.Vector3(), N = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0);
function frame(nx, ny, nz, along) {
  N.set(nx, ny, nz); T.copy(along || UP).cross(N); if (T.lengthSq() < 1e-6) T.set(1, 0, 0).cross(N); T.normalize(); B.crossVectors(N, T);
  mtmp.makeBasis(T, B, N); return qtmp.setFromRotationMatrix(mtmp);
}
function writeSplats(list) {      // list: [x,y,z, sx,sy,sz, r,g,b,a, qw,qx,qy,qz]
  const buf = new ArrayBuffer(list.length * 32), f = new Float32Array(buf), u = new Uint8Array(buf);
  list.forEach((s, k) => { f.set(s.slice(0, 6), k * 8); const o = k * 32 + 24;
    u[o] = Math.min(255, Math.max(0, s[6])); u[o + 1] = Math.min(255, Math.max(0, s[7])); u[o + 2] = Math.min(255, Math.max(0, s[8])); u[o + 3] = Math.min(255, Math.max(0, s[9]));
    for (let j = 0; j < 4; j++) u[o + 4 + j] = Math.min(255, Math.max(0, Math.round(s[10 + j] * 128 + 128))); });
  return buf;
}
const sp = (x, y, z, s0, s1, s2, r, g, b, a, q) => [x, y, z, s0, s1, s2, r, g, b, a, q.w, q.x, q.y, q.z];

export const KINDS = [
  { key: 'collage', name: '点点雕塑' }, { key: 'collageSolid', name: '实心雕塑' }, { key: 'paint', name: '油画点云' }, { key: 'stroke', name: '笔触' }, { key: 'contour', name: '轮廓' }, { key: 'stars', name: '星尘' },
];
function makeKind(key, pts, base, R, fwd) {
  const out = [], cell = R * 2 / 260;
  if (key === 'paint') {
    for (const p of pts) out.push(sp(p[0], p[1], p[2], cell * 1.25, cell * 1.25, cell * .22, p[6], p[7], p[8], 245, frame(p[3], p[4], p[5])));
    for (const p of base) out.push(sp(p[0], p[1], p[2], cell * 1.5, cell * 1.5, cell * .3, p[6], p[7], p[8], 240, frame(p[3], p[4], p[5])));
  }
  if (key === 'stroke') {     // long marks laid round the body, like a brush following its form
    for (const p of pts) { if (Math.random() > .3) continue; const L = cell * (2 + Math.random() * 1.6), Wd = cell * (.55 + Math.random() * .25), j = .9 + Math.random() * .2;
      const along = new THREE.Vector3(0, 1, 0).applyAxisAngle(new THREE.Vector3(p[3], p[4], p[5]), (Math.random() - .5) * .6);
      const q = frame(p[3], p[4], p[5], along); out.push(sp(p[0], p[1], p[2], L, Wd, cell * .2, p[6] * j, p[7] * j, p[8] * j, 250, q)); }
    for (const p of base) { if (Math.random() > .5) continue; const j = .88 + Math.random() * .24; out.push(sp(p[0], p[1], p[2], cell * 3.2, cell * .9, cell * .25, p[6] * j, p[7] * j, p[8] * j, 245, frame(p[3], p[4], p[5], new THREE.Vector3(Math.random() - .5, 0, Math.random() - .5).normalize()))); }
  }
  if (key === 'contour') {    // rings cut through it, across and along: only its outline is left
    const gap = R / 13, band = cell * .9, side = new THREE.Vector3(fwd.z, 0, -fwd.x);
    for (const p of pts) { const yy = p[1] / gap, ss = (p[0] * fwd.x + p[2] * fwd.z) / gap;
      const onY = Math.abs(yy - Math.round(yy)) * gap < band, onS = Math.abs(ss - Math.round(ss)) * gap < band;
      if (!onY && !onS) continue;
      const k = 1.25; out.push(sp(p[0], p[1], p[2], cell * .75, cell * .75, cell * .75, Math.min(255, p[6] * k + 25), Math.min(255, p[7] * k + 25), Math.min(255, p[8] * k + 25), 255, frame(p[3], p[4], p[5]))); }
    for (const p of base) { const ang = Math.atan2(p[2] - base.foot.z, p[0] - base.foot.x), rr = Math.hypot(p[0] - base.foot.x, p[2] - base.foot.z);
      if (p[4] > .5 && Math.abs((rr / gap) - Math.round(rr / gap)) * gap < band * 1.2) out.push(sp(p[0], p[1], p[2], cell * .9, cell * .9, cell * .4, p[6] * 1.1, p[7] * 1.1, p[8] * 1.1, 230, frame(0, 1, 0))); }
    void side;
  }
  if (key === 'stars') {      // a sparse glowing dust of it: small bright points, the odd brighter star
    for (const p of pts) { if (Math.random() > .08) continue; const big = Math.random() < .03, s = cell * (big ? 1.1 : .32 + Math.random() * .3);
      out.push(sp(p[0] + p[3] * cell * .5, p[1] + p[4] * cell * .5, p[2] + p[5] * cell * .5, s, s, s, Math.min(255, p[6] * 1.6 + 70), Math.min(255, p[7] * 1.6 + 70), Math.min(255, p[8] * 1.6 + 70), 255, frame(0, 1, 0))); }
    for (const p of base) { if (Math.random() > .07) continue; const s = cell * (.3 + Math.random() * .25); out.push(sp(p[0], p[1], p[2], s, s, s, Math.min(255, p[6] * 1.4 + 40), Math.min(255, p[7] * 1.4 + 40), Math.min(255, p[8] * 1.4 + 40), 230, frame(0, 1, 0))); }
  }
  return out;
}
// the same splats as a standard 3DGS .ply, for any Gaussian Splat site or tool (SuperSplat and the like)
function toPly(list) {
  const n = list.length, props = ['x', 'y', 'z', 'nx', 'ny', 'nz', 'f_dc_0', 'f_dc_1', 'f_dc_2', 'opacity', 'scale_0', 'scale_1', 'scale_2', 'rot_0', 'rot_1', 'rot_2', 'rot_3'];
  const head = `ply\nformat binary_little_endian 1.0\nelement vertex ${n}\n${props.map(p => `property float ${p}`).join('\n')}\nend_header\n`;
  const hb = new TextEncoder().encode(head), body = new Float32Array(n * props.length), C0 = .28209479177387814;
  list.forEach((s, k) => { const a = Math.min(.999, Math.max(.001, s[9] / 255)); body.set([s[0], s[1], s[2], 0, 0, 0, (s[6] / 255 - .5) / C0, (s[7] / 255 - .5) / C0, (s[8] / 255 - .5) / C0,
    Math.log(a / (1 - a)), Math.log(s[3]), Math.log(s[4]), Math.log(s[5]), s[10], s[11], s[12], s[13]], k * props.length); });
  return new Blob([hb, body.buffer], { type: 'application/octet-stream' });
}

// ---------------------------------------------------------------- 5 · the sculpture, in the same window
export async function toSculpture(ctx) {
  const { renderer, scene, animal, room, base } = ctx;
  const veil = document.getElementById('veil'), hint = document.getElementById('hint');
  veil.textContent = ''; veil.classList.remove('off');
  const msg = document.createElement('div'); msg.className = 'sculpt-msg'; msg.textContent = '它正在从画里走出来，变成一座雕塑…'; document.body.appendChild(msg);
  await new Promise(r => setTimeout(r, 1500));
  // the painting: its mean colour (behind the photographs) and its pixels (for the plinth)
  const im = new Image(); im.src = base + room.painting.file; await im.decode();
  const pw = 400, ph = Math.round(400 * im.height / im.width), pc = document.createElement('canvas'); pc.width = pw; pc.height = ph;
  const pg = pc.getContext('2d'); pg.drawImage(im, 0, 0, pw, ph); const px = pg.getImageData(0, 0, pw, ph).data;
  const lin = v => { v /= 255; return v <= .04045 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); };
  const mean = [0, 0, 0]; for (let i = 0; i < px.length; i += 4) for (let k = 0; k < 3; k++) mean[k] += lin(px[i + k]); mean.forEach((v, k) => mean[k] = v / (px.length / 4));
  const painting = { mean, px, w: pw, h: ph };
  const cap = await capture({ ...ctx, roomCamera: ctx.camera, painting });
  const raw = toPoints(cap), pts = (room.look === 'facet' || room.look === 'woodblock') ? facet(raw, cap.R) : raw, foot = new THREE.Vector3(cap.ctr.x, cap.box.min.y, cap.ctr.z), basePts = plinth(painting, foot, cap.R, 70000); basePts.foot = foot;
  const fwd = new THREE.Vector3(Math.sin(animal.yaw || 0), 0, Math.cos(animal.yaw || 0));
  console.log('sculpture:', pts.length, 'points from', cap.shots.length, 'views');
  // a new stage: dark, the sculpture turning slowly in it
  const GS = await import('@mkkellogg/gaussian-splats-3d');
  const stage = new THREE.Scene(); stage.background = new THREE.Color(0x0b0a09);
  const cam = new THREE.PerspectiveCamera(35, innerWidth / innerHeight, .01, 200);
  const tgt = new THREE.Vector3(foot.x, foot.y + (cap.box.max.y - foot.y) * .45, foot.z);
  cam.position.copy(tgt).add(new THREE.Vector3(fwd.z, .35, -fwd.x).normalize().multiplyScalar(cap.R * 5));
  const controls = new OrbitControls(cam, renderer.domElement); controls.target.copy(tgt); controls.enableDamping = true; controls.autoRotate = true; controls.autoRotateSpeed = .7;
  controls.minDistance = cap.R * 1.2; controls.maxDistance = cap.R * 12;
  const size = () => { renderer.setSize(innerWidth, innerHeight); cam.aspect = innerWidth / innerHeight; cam.updateProjectionMatrix(); };
  addEventListener('resize', size); size();
  let dv = null, current = null, lastList = null, busy = false;
  let seed = 1 + Math.floor(Math.random() * 1e6);
  // a museum label for it: what it is made of, and what it says
  const lab = document.createElement('div'); lab.className = 'sculpt-label'; document.body.appendChild(lab);
  const PAINT = { eden: '伊甸园', hicks: '和平王国', marc: '动物的命运' }, roomId = new URLSearchParams(location.search).get('w');
  const STYLE = { oil: '被画成了油画里的样子：身体像颜料一样流动、鼓起、往下坠', flat: '被画成了民间画里的样子：扁得像一块画板，圆滚滚的，腿短短的',
    facet: '被画成了马尔克的样子：身体每一块都成了晶体，圆的头变成了尖的三棱锥', woodblock: '被刻成了木版画里的样子：一块块硬朗的平面' };
  function label(c, ZH) {
    const an = new URLSearchParams(location.search).get('animal') || 'wolf', me = ZH[an] || an, pn = PAINT[roomId] || room.title || '这幅画';
    const met = c.met.map(k => ZH[k] || k).join('、');
    lab.innerHTML = `<b>《${me}，走进了${pn}》</b>` +
      `<p><i>中间</i>${me}：你带进画里的那只，${STYLE[room.look] || STYLE.oil}。它再也不是原来那个 3D 模型了。</p>` +
      (met ? `<p><i>围着它</i>${met}：画里原来的动物，转过身来看这个新来的。</p>` : '') +
      `<p><i>四周</i>${c.things.join('、')}：${c.things[0] === '色块' ? '这幅画本身碎成的晶体' : '画里的世界'}。金色的线把它们连成一个星座。</p>`;
    lab.style.display = '';
  }
  async function show(key, again = false) {
    if (busy || (key === current && !again)) return; busy = true; current = key;
    [...ui.querySelectorAll('button[data-k]')].forEach(b => b.classList.toggle('on', b.dataset.k === key));
    reshuffle.style.display = key.startsWith('collage') ? '' : 'none';
    if (key.startsWith('collage')) {
      const cell = cap.R * 2 / 260, { buildCollage, ZH } = await import('./sculptcollage.js');
      const c = await buildCollage({ pts, base, paintingFile: room.painting.file, look: room.look, R: cap.R, fwd, foot, seed, cell });
      label(c, ZH);
      lastList = [];
      if (key === 'collageSolid') {
        for (const p of c.pts) lastList.push(sp(p[0], p[1], p[2], p[9], p[9], cell * .22, p[6], p[7], p[8], 245, frame(p[3], p[4], p[5])));
        for (const p of basePts) lastList.push(sp(p[0], p[1], p[2], cell * 1.5, cell * 1.5, cell * .3, p[6], p[7], p[8], 240, frame(p[3], p[4], p[5])));
      } else {      // 点点: loose round dots whose density drifts through space – thick clusters, thin veils, dust breaking away
        const I = new THREE.Quaternion(), rr = (() => { let a = seed * 9301 + 49297; return () => { a = (a * 9301 + 49297) % 233280; return a / 233280; }; })();
        // a slow 3D field (a few crossed waves, phases from the seed): where it is high the dots crowd, where low they thin out
        const W = Array.from({ length: 5 }, () => [(rr() - .5) * 2, (rr() - .5) * 2, (rr() - .5) * 2, rr() * 6.28, (1.2 + rr() * 2.6) / cap.R]);
        const field = (x, y, z) => { let v = 0; for (const [a, b, c2, ph, f] of W) v += Math.sin((a * x + b * y + c2 * z) * f + ph); return v / W.length * 2.6; };
        const sm = t => t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t);
        const dot = (p, scale, k0, k1) => {
          const n = sm(field(p[0], p[1], p[2]) * .5 + .5);                         // 0 thin … 1 thick
          if (Math.random() > (.05 + .85 * Math.pow(n, 1.3)) * scale) return;
          let x = p[0], y = p[1], z = p[2];
          if (n < .45 && Math.random() < .35) { const d = cap.R * .25 * (.45 - n) * Math.random();   // in the thin parts, dust lifts off the surface
            x += p[3] * d + (Math.random() - .5) * d; y += p[4] * d + Math.random() * d * .6; z += p[5] * d + (Math.random() - .5) * d; }
          else { x += (Math.random() - .5) * cell * .8; y += (Math.random() - .5) * cell * .8; z += (Math.random() - .5) * cell * .8; }
          const big = Math.random() < (n < .4 ? .07 : .012), s = big ? cell * (.8 + Math.random() * .6) : cell * (n > .6 ? .22 + Math.random() * .2 : .3 + Math.random() * .35);
          const L = v => Math.min(255, v * k0 + k1 + (big ? 50 : 0) + (1 - n) * 25);
          lastList.push(sp(x, y, z, s, s, s, L(p[6]), L(p[7]), L(p[8]), big ? 255 : 200 + 55 * n, I)); };
        for (const p of c.pts) dot(p, 1, 1.25, 14);
        for (const p of basePts) dot(p, .35, 1.15, 8);
      }
      // the gold lines: only a dotted trace, every third or so grain
      for (const s of c.stars) { if (s[3] < cell && Math.random() > .3) continue; lastList.push([s[0], s[1], s[2], s[3], s[3], s[3], s[4], s[5], s[6], s[3] < cell ? 170 : 255, 1, 0, 0, 0]); }
      controls.target.set(foot.x, foot.y + cap.R * .8, foot.z);
    } else { lastList = makeKind(key, pts, basePts, cap.R, fwd); controls.target.copy(tgt); lab.style.display = 'none'; }
    // splats written about the sculpture's own foot (the viewer's reveal grows from its origin), then put back in place
    const url = URL.createObjectURL(new Blob([writeSplats(lastList.map(q => [q[0] - foot.x, q[1] - foot.y, q[2] - foot.z, ...q.slice(3)]))]));
    const nv = new GS.DropInViewer({ sharedMemoryForWorkers: false, sphericalHarmonicsDegree: 0, gpuAcceleratedSort: false, sceneRevealMode: GS.SceneRevealMode.Gradual, sceneFadeInRateMultiplier: 1.5 });
    await nv.addSplatScene(url, { showLoadingUI: false, progressiveLoad: false, format: GS.SceneFormat.Splat });
    nv.position.copy(foot); if (dv) { stage.remove(dv); dv.dispose?.(); } dv = nv; stage.add(dv); URL.revokeObjectURL(url); busy = false;
  }
  // the room's few words, top right, become the sculpture's
  hint.innerHTML = ''; hint.style.pointerEvents = 'auto';
  const ui = hint;
  KINDS.forEach(k => { const b = document.createElement('button'); b.dataset.k = k.key; b.textContent = k.name; b.onclick = () => show(k.key); ui.appendChild(b); });
  const reshuffle = document.createElement('button'); reshuffle.textContent = '重新拼 ↻'; reshuffle.onclick = () => { seed += 7919; show(current, true); };
  ui.appendChild(reshuffle);
  const dl = document.createElement('button'); dl.textContent = '下载 .ply'; dl.onclick = () => { if (!lastList) return; const a = document.createElement('a'); a.href = URL.createObjectURL(toPly(lastList)); a.download = `sculpture-${current}.ply`; a.click(); };
  const back = document.createElement('button'); back.textContent = '回到画里'; back.onclick = () => location.reload();
  ui.append(dl, back);
  renderer.setAnimationLoop(() => { controls.update(); renderer.render(stage, cam); });
  await show('collage');
  msg.remove(); veil.classList.add('off');
  window.__sculpt = { get list() { return lastList; }, show, reshuffle, pts, cap, stage, cam, controls };
}
