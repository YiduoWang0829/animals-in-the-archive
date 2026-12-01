// Viewer for reconstructed painting worlds (prototype).
//  · every layer is textured by projection from the painter's camera, so the painter's view
//    renders the painting itself; away from it the geometry is solid and occludes correctly
//  · "Validate" renders the painter's view at the painting's own size and compares it with
//    the painting pixel by pixel (PSNR, share of pixels within 2/255, a difference map)
//  · on entering, the camera walks from the painter's eye to the animals and settles on one
//    stable framing that holds them all with some of their surroundings (computed per painting)
//  · "Explore" lets you walk freely (WASD / arrows, drag to look)

import * as THREE from './vendor/three.module.js';

const $ = s => document.querySelector(s);
const params = new URLSearchParams(location.search);
const ease = t => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

const renderer = new THREE.WebGLRenderer({ antialias: false, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
$('#view').appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 0.02, 400);
let skin = null, S = null, world = null, collide = null, painterPose = null, approach = null, mode = 'painter', layerMats = [];
const keys = new Set();

async function loadBin(url) {
  const b = await (await fetch(url)).arrayBuffer();
  const [nv, nf] = new Uint32Array(b, 0, 2);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(b, 8, nv * 3), 3));
  g.setIndex(new THREE.BufferAttribute(new Uint32Array(b, 8 + nv * 12, nf * 3), 1));
  g.computeBoundingSphere();
  return g;
}
function loadTex(url) {
  return new Promise(res => new THREE.TextureLoader().load(url, t => {
    t.colorSpace = THREE.SRGBColorSpace; t.flipY = false; t.generateMipmaps = true; t.premultiplyAlpha = false;
    t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter; t.anisotropy = 8; res(t);
  }));
}
// 1 while the camera is at the painter's eye: textures are read texel for texel (no mipmap blur)
const exactU = { value: 0 };
// the projective material: texture coordinates from the painter's camera, per fragment
function projMaterial(tex, p, tint = 0) {
  return new THREE.ShaderMaterial({
    uniforms: { uTex: { value: tex }, uP: { value: new THREE.Vector4(p.fx, p.fy, p.cx, p.cy) }, uTint: { value: tint }, uExact: exactU },
    vertexShader: `varying vec3 vCam; void main() { vCam = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform sampler2D uTex; uniform vec4 uP; uniform float uTint; uniform float uExact; varying vec3 vCam;
      void main() {
        vec2 uv = vec2(uP.x * vCam.x / vCam.z + uP.z, uP.y * vCam.y / vCam.z + uP.w);
        vec4 c = uExact > 0.5 ? texelFetch(uTex, clamp(ivec2(uv * vec2(textureSize(uTex, 0))), ivec2(0), textureSize(uTex, 0) - 1), 0) : texture2D(uTex, uv);
        c.rgb = mix(c.rgb, vec3(1.0, 0.25, 0.6), uTint);
        gl_FragColor = c;
        #include <colorspace_fragment>
      }`,
    side: THREE.DoubleSide,
  });
}

async function load(id) {
  S = await (await fetch(`worlds/${id}/scene.json`)).json();
  document.title = S.title;
  $('#title').textContent = `${S.title}${S.artist ? ' · ' + S.artist : ''}${S.date ? ' · ' + S.date : ''}`;
  $('#log').textContent = `fov ${S.fov_x.toFixed(1)}° · eye height ${S.eye.toFixed(2)} m · ${S.animals.length} animal(s)`;
  world = new THREE.Group();
  const M = new THREE.Matrix4().set(...S.worldFromCamera.flat());
  world.matrixAutoUpdate = false; world.matrix.copy(M);
  scene.add(world);
  layerMats = [];
  for (const [i, L] of S.layers.entries()) {
    const [g, t] = await Promise.all([loadBin(`worlds/${id}/${L.file}`), loadTex(`worlds/${id}/${L.tex}`)]);
    const m = projMaterial(t, S.proj);
    layerMats.push(m);
    const mesh = new THREE.Mesh(g, m); mesh.frustumCulled = false; mesh.renderOrder = i ? 0 : 1;
    world.add(mesh);
  }
  // the backstop: a far shell projected with the painting itself. Seen from the painter's eye,
  // any crack between layers shows exactly the painted pixel behind it.
  {
    const R = S.far * 1.6, g = new THREE.SphereGeometry(R, 96, 64);
    const m = projMaterial(layerMats[0].uniforms.uTex.value, S.proj);
    m.fragmentShader = m.fragmentShader.replace('vec4 c = texture2D(uTex, uv);', 'if (vCam.z <= 0.0 || uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;\n        vec4 c = texture2D(uTex, uv);');
    m.side = THREE.BackSide; m.depthWrite = false;
    const shell = new THREE.Mesh(g, m); shell.renderOrder = -1; shell.frustumCulled = false;
    world.add(shell);
  }
  // the skin over depth edges: drawn only from within ~1.2° of the painter's line of sight
  if (S.skin) {
    const g = await loadBin(`worlds/${id}/${S.skin}`);
    const m = projMaterial(layerMats[0].uniforms.uTex.value, S.proj);
    m.uniforms.uEye = { value: new THREE.Vector3() };
    m.fragmentShader = m.fragmentShader.replace('uniform float uTint;', 'uniform float uTint; uniform vec3 uEye;')
      .replace('vec4 c = texture2D(uTex, uv);', 'if (dot(normalize(vCam), normalize(vCam - uEye)) < 0.99978) discard;\n        vec4 c = texture2D(uTex, uv);');
    skin = new THREE.Mesh(g, m); skin.frustumCulled = false;
    world.add(skin);
  }
  const cg = await loadBin(`worlds/${id}/collide.bin`);
  collide = new THREE.Mesh(cg, new THREE.MeshBasicMaterial({ visible: false, side: THREE.DoubleSide }));
  world.add(collide); world.updateMatrixWorld(true);
  scene.background = new THREE.Color(0x0b0a09);
  // the painter's camera in the world: OpenCV axes → GL camera (x, -y, -z)
  const R = new THREE.Matrix4().set(...S.worldFromCamera.flat());
  const flip = new THREE.Matrix4().makeScale(1, -1, -1);
  const pose = R.clone().multiply(flip);
  painterPose = { pos: new THREE.Vector3().setFromMatrixPosition(pose), quat: new THREE.Quaternion().setFromRotationMatrix(pose) };
  toPainter();
  approach = planApproach();
  drawPlan();
}

function setFovForPainting() {
  // the painting fills the view exactly in height (or width when the window is narrower)
  const pa = S.painting.w / S.painting.h, sa = innerWidth / innerHeight;
  const tanY = Math.tan(THREE.MathUtils.degToRad(S.fov_y / 2));
  camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(sa < pa ? tanY * pa / sa : tanY));
  camera.updateProjectionMatrix();
}
function toPainter() {
  mode = 'painter';
  camera.position.copy(painterPose.pos); camera.quaternion.copy(painterPose.quat);
  setFovForPainting();
  setMode('painter');
}

// ------------------------------------------------------------------ automatic approach
const ray = new THREE.Raycaster();
function blocked(a, b, slack = 0.92) {
  const d = b.clone().sub(a), L = d.length();
  ray.set(a, d.normalize()); ray.far = L * slack;
  return ray.intersectObject(collide, false).length > 0;
}
function planApproach() {
  if (!S.animals.length) return null;
  const group = pickGroup();
  const lo = new THREE.Vector3(Infinity, Infinity, Infinity), hi = new THREE.Vector3(-Infinity, -Infinity, -Infinity);
  const centers = group.map(a => new THREE.Vector3(...a.center));
  for (const a of group) { lo.min(new THREE.Vector3(...a.min)); hi.max(new THREE.Vector3(...a.max)); }
  const T = lo.clone().add(hi).multiplyScalar(0.5);
  const ext = hi.clone().sub(lo);
  const big = Math.max(ext.x, ext.y, ext.z, 0.3);
  // eye: about the painter's eye, but never far above small animals (look at them, not over them)
  const eyeY = THREE.MathUtils.clamp(Math.min(S.eye, hi.y + 0.25 * big + 0.35), 0.35, Math.max(S.eye, 1.7));
  const vf = THREE.MathUtils.degToRad(S.fov_y) / 2, hf = THREE.MathUtils.degToRad(S.fov_x) / 2;
  // a comfortable distance: the group and some of what is around it fill ~60% of the frame
  const context = 0.35 * big + 0.25;
  const halfW = Math.hypot(ext.x, ext.z) / 2 + context, halfH = ext.y / 2 + context * 0.6;
  let d = Math.max(halfW / Math.tan(hf), halfH / Math.tan(vf)) * 1.08;
  const start = painterPose.pos.clone();
  const toStart = start.clone().sub(T); toStart.y = 0;
  const startDist = toStart.length();
  // always a real walk into the picture (at least a third of the way), never past a comfortable distance
  d = Math.min(d, startDist * 0.67);
  d = Math.max(d, big * 0.9 + 0.3);
  // never closer than the painting has detail for: on screen, the group may be at most ~2× the
  // size it was painted at (a far-off donkey painted in 40 pixels stays a far-off donkey)
  const pc = new THREE.PerspectiveCamera(S.fov_y, S.painting.w / S.painting.h, 0.01, 1000);
  pc.position.copy(painterPose.pos); pc.quaternion.copy(painterPose.quat); pc.updateMatrixWorld();
  const pa = lo.clone().project(pc), pb = hi.clone().project(pc);
  const paintedPx = Math.max(8, Math.abs(pa.y - pb.y) / 2 * S.painting.h, Math.abs(pa.x - pb.x) / 2 * S.painting.w * (S.painting.h / S.painting.w));
  const pxPerUnitAt = dist => (innerHeight / 2) / Math.tan(vf) / dist;          // screen pixels per metre at a distance
  const dRes = (ext.y || big) * pxPerUnitAt(1) / (2.0 * paintedPx * innerHeight / S.painting.h);
  d = Math.max(d, Math.min(dRes, startDist * 0.97));
  const base = Math.atan2(toStart.x, toStart.z);
  // keep the original direction of view; turn only if something stands in the way
  let best = null;
  for (const da of [0, 0.2, -0.2, 0.4, -0.4, 0.6, -0.6, 0.85, -0.85]) {
    for (const dk of [1, 0.85, 0.7]) {
      const a = base + da, dd = d * dk;
      const P = new THREE.Vector3(T.x + Math.sin(a) * dd, eyeY, T.z + Math.cos(a) * dd);
      if (Math.hypot(P.x - start.x, P.z - start.z) > startDist + 0.3 && da !== 0) continue;
      const vis = centers.filter(c => !blocked(P, c)).length;
      const pathOk = !blocked(start, P, 1.0) || P.distanceTo(start) < 0.3;
      const score = vis * 10 + (pathOk ? 5 : 0) - Math.abs(da) * 4 - (1 - dk) * 3;
      if (!best || score > best.score) best = { P, score, vis, pathOk };
    }
  }
  const end = best.P;
  // the look: from straight ahead (the painting) to the middle of the group, slightly above the ground
  const look1 = T.clone(); look1.y = THREE.MathUtils.lerp(T.y, eyeY, 0.25);
  const fwd = new THREE.Vector3(0, 0, -1).applyQuaternion(painterPose.quat);
  const look0 = start.clone().addScaledVector(fwd, startDist);
  // path: walk on the level of the eye; a side step if the straight line is blocked
  const pts = [start.clone()];
  if (!best.pathOk) {
    const mid = start.clone().lerp(end, 0.5);
    const side = new THREE.Vector3(-(end.z - start.z), 0, end.x - start.x).normalize();
    for (const s of [0.6, -0.6, 1.2, -1.2]) { const m = mid.clone().addScaledVector(side, s); if (!blocked(start, m, 1) && !blocked(m, end, 1)) { pts.push(m); break; } }
  }
  // start gently from the painter's height, arrive at the comfortable eye height
  pts.push(end.clone());
  const curve = new THREE.CatmullRomCurve3(pts, false, 'centripetal');
  const len = curve.getLength();
  // the field of view that holds the whole group (with its surroundings) from there
  const dd = end.distanceTo(T);
  const needV = 2 * Math.atan(halfH / dd), needH = 2 * Math.atan(halfW / dd);
  const aspect = innerWidth / innerHeight;
  const fovEnd = THREE.MathUtils.clamp(THREE.MathUtils.radToDeg(Math.max(needV, 2 * Math.atan(Math.tan(needH / 2) / aspect))), Math.max(S.fov_y, 45), 75);
  return { fovEnd, curve, len, look0, look1, end, T, dur: THREE.MathUtils.clamp(len / 0.9, 3.5, 16), visible: best.vis, total: centers.length, group: group.map(a => a.kind) };
}
// the animals in the conversation: named in the URL (?animals=0,2), or the most prominent animal
// (largest as seen from the painter) and its nearest companions, at most three
function pickGroup() {
  const A = S.animals.map((a, i) => ({ ...a, i, c: new THREE.Vector3(...a.center), size: new THREE.Vector3(...a.max).sub(new THREE.Vector3(...a.min)).length() }));
  const named = params.get('animals');
  if (named) return named.split(',').map(Number).map(i => A[i]).filter(Boolean);
  const prom = a => a.size / Math.max(0.5, a.c.distanceTo(painterPose.pos));
  const lead = A.reduce((b, a) => (!b || prom(a) > prom(b)) ? a : b, null);
  const near = A.filter(a => a !== lead && a.c.distanceTo(lead.c) < Math.max(1.2, lead.size * 1.6)).sort((p, q) => p.c.distanceTo(lead.c) - q.c.distanceTo(lead.c));
  return [lead, ...near.slice(0, 2)];
}
function drawPlan() {
  $('#plan').textContent = approach ? `approach: ${approach.len.toFixed(1)} m walk, ${approach.dur.toFixed(1)} s · ${approach.group.join(', ')} · ${approach.visible}/${approach.total} in clear view` : 'no animals detected: free exploration only';
}
function walkIn() {
  if (!approach) return;
  mode = 'walking'; setMode('walking');
  const t0 = performance.now(), A = approach;
  const fov0 = camera.fov, fov1 = A.fovEnd;
  walkIn.tick = () => {
    const k = Math.min(1, (performance.now() - t0) / (A.dur * 1000));
    const e = ease(k);
    const p = A.curve.getPointAt(e);
    // a slight step rhythm while moving (fades in and out)
    const speed = Math.sin(Math.PI * k);
    p.y += Math.sin(e * A.len / 0.65 * Math.PI) * 0.012 * speed;
    camera.position.copy(p);
    const lk = A.look0.clone().lerp(A.look1, ease(THREE.MathUtils.clamp((k - 0.1) / 0.75, 0, 1)));
    camera.up.set(0, 1, 0); camera.lookAt(lk);
    camera.fov = fov0 + (fov1 - fov0) * e; camera.updateProjectionMatrix();
    if (k >= 1) { walkIn.tick = null; mode = 'framed'; setMode('framed'); }
  };
}

// ------------------------------------------------------------------ explore
let yaw = 0, pitch = 0, drag = null;
function explore() {
  mode = 'explore'; setMode('explore');
  const e = new THREE.Euler().setFromQuaternion(camera.quaternion, 'YXZ'); yaw = e.y; pitch = e.x;
}
renderer.domElement.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY]; if (mode !== 'explore' && mode !== 'walking') explore(); });
addEventListener('pointerup', () => drag = null);
addEventListener('pointermove', e => {
  if (!drag || mode !== 'explore') return;
  yaw -= (e.clientX - drag[0]) * 0.004; pitch = THREE.MathUtils.clamp(pitch - (e.clientY - drag[1]) * 0.004, -1.2, 1.2);
  drag = [e.clientX, e.clientY];
});
addEventListener('keydown', e => { keys.add(e.key.toLowerCase()); if (/^(w|a|s|d|arrow)/.test(e.key.toLowerCase()) && mode !== 'explore' && mode !== 'walking') explore(); });
addEventListener('keyup', e => keys.delete(e.key.toLowerCase()));
function stepExplore(dt) {
  camera.quaternion.setFromEuler(new THREE.Euler(pitch, yaw, 0, 'YXZ'));
  const f = new THREE.Vector3(-Math.sin(yaw), 0, -Math.cos(yaw)), r = new THREE.Vector3(Math.cos(yaw), 0, -Math.sin(yaw));
  const v = new THREE.Vector3();
  if (keys.has('w') || keys.has('arrowup')) v.add(f);
  if (keys.has('s') || keys.has('arrowdown')) v.sub(f);
  if (keys.has('d') || keys.has('arrowright')) v.add(r);
  if (keys.has('a') || keys.has('arrowleft')) v.sub(r);
  if (v.lengthSq()) {
    v.normalize().multiplyScalar(1.4 * dt);
    const next = camera.position.clone().add(v);
    if (!blocked(camera.position, next.clone().addScaledVector(v.clone().normalize(), 0.25), 1)) camera.position.copy(next);   // solid walls
  }
}

// ------------------------------------------------------------------ validation
async function validate() {
  const { w, h } = S.painting;
  const W = w, H = h;                                        // at the painting's own resolution
  const rt = new THREE.WebGLRenderTarget(W, H, { colorSpace: THREE.SRGBColorSpace });
  const cam = new THREE.PerspectiveCamera(S.fov_y, W / H, 0.02, 400);
  cam.position.copy(painterPose.pos); cam.quaternion.copy(painterPose.quat); cam.updateMatrixWorld();
  if (skin) skin.material.uniforms.uEye.value.set(0, 0, 0);
  exactU.value = 1;
  renderer.setRenderTarget(rt); renderer.render(scene, cam); renderer.setRenderTarget(null);
  const px = new Uint8Array(W * H * 4); renderer.readRenderTargetPixels(rt, 0, 0, W, H, px);
  const img = await new Promise(r => { const i = new Image(); i.onload = () => r(i); i.src = `worlds/${S.id}/painting.png`; });
  const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(img, 0, 0, W, H); const ref = g.getImageData(0, 0, W, H).data;
  const diff = g.createImageData(W, H);
  let se = 0, ok = 0, n = 0;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const i = ((H - 1 - y) * W + x) * 4, j = (y * W + x) * 4;          // GL rows are bottom-up
    let m = 0;
    for (let k = 0; k < 3; k++) { const d = px[i + k] - ref[j + k]; se += d * d; m = Math.max(m, Math.abs(d)); }
    if (m <= 2) ok++; n++;
    const v = Math.min(255, m * 6); diff.data[j] = v; diff.data[j + 1] = v * 0.3; diff.data[j + 2] = 0; diff.data[j + 3] = 255;
  }
  const mse = se / (n * 3), psnr = 10 * Math.log10(255 * 255 / Math.max(mse, 1e-6));
  g.putImageData(diff, 0, 0);
  $('#diff').src = c.toDataURL(); $('#diff').hidden = false;
  // where the error is: mean max-channel difference per cell of an 8×8 grid
  const grid = Array.from({ length: 8 }, () => new Array(8).fill(0)), cnt = Array.from({ length: 8 }, () => new Array(8).fill(0));
  for (let y = 0; y < H; y += 2) for (let x = 0; x < W; x += 2) { const j = (y * W + x) * 4, gy = Math.floor(y / H * 8), gx = Math.floor(x / W * 8); grid[gy][gx] += diff.data[j] / 6; cnt[gy][gx]++; }
  const res = { psnr: +psnr.toFixed(2), within2: +(ok / n * 100).toFixed(2), size: [W, H], grid: grid.map((r, i) => r.map((v, k) => Math.round(v / cnt[i][k]))) };
  $('#val').textContent = `painter's view vs painting: PSNR ${res.psnr} dB · ${res.within2}% of pixels within 2/255`;
  rt.dispose();
  return res;
}

// ------------------------------------------------------------------ ui
function setMode(m) {
  document.querySelectorAll('[data-mode]').forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === m));
  $('#hint').textContent = { painter: 'The painter’s viewpoint: this is the painting itself, now a 3D world.', walking: 'Walking into the painting…',
    framed: 'With the animals. The view stays still while they talk.', explore: 'Explore: W A S D / arrows to walk, drag to look.' }[m] || '';
}
document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.id === 'b-painter') toPainter();
  if (b.id === 'b-walk') { toPainter(); setTimeout(walkIn, 600); }
  if (b.id === 'b-explore') explore();
  if (b.id === 'b-validate') { toPainter(); validate(); }
  if (b.id === 'b-hidden') { const on = b.getAttribute('aria-pressed') !== 'true'; b.setAttribute('aria-pressed', on); if (layerMats[1]) layerMats[1].uniforms.uTint.value = on ? 0.55 : 0; }
});
function resize() {
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  if (mode === 'painter' && S) setFovForPainting(); else camera.updateProjectionMatrix();
}
addEventListener('resize', resize);
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const dt = Math.min(0.05, clock.getDelta());
  if (walkIn.tick) walkIn.tick();
  else if (mode === 'explore') stepExplore(dt);
  if (skin) skin.material.uniforms.uEye.value.copy(camera.position).applyMatrix4(new THREE.Matrix4().copy(world.matrix).invert());
  exactU.value = painterPose && camera.position.distanceTo(painterPose.pos) < 1e-3 && camera.quaternion.angleTo(painterPose.quat) < 1e-3 ? 1 : 0;
  renderer.render(scene, camera);
});

// worlds list
const list = await (await fetch('worlds/index.json')).json();
$('#pick').innerHTML = list.map(w => `<option value="${w.id}">${w.title}</option>`).join('');
const id = params.get('w') || list[0]?.id;
$('#pick').value = id;
$('#pick').addEventListener('change', e => { location.search = '?w=' + e.target.value; });
resize();
await load(id);
if (params.get('auto') !== '0') setTimeout(walkIn, 1500);
window.__w = { scene, get world() { return world; }, validate, walkIn, toPainter, get S() { return S; }, get approach() { return approach; }, camera };
