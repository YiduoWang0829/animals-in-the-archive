// The sculpture: your animal, after it has lived in the painting, among the painting's own things.
// What it says: an animal from the archive walked into a painting; the painting changed it into its
// own kind of form (never again the 3D model it came in as), and the painting's animals gather round
// the newcomer under the painting's trees. Every piece is a whole thing, nothing cut in half:
//   · your animal, whole, but re-formed in the painting's manner
//       oil (Rubens / Brueghel): soft flesh that flows and swells like paint
//       flat (Hicks, folk painting): flattened like a painted board, rounder, stubbier, naive
//       facet (Marc): every part of the body turned into a crystal – a round head becomes a pyramid
//   · the painting's animals, cut out where they were painted, as low reliefs, turned towards it
//   · the painting's things (trees, trunks, rocks, hills), whole cut-outs; for an abstract painting
//     with no things in it, whole crystal shards of its colour
//   · faint gold star-lines join them (the constellation of the flat collage)
// Every arrangement comes from a seed: "重新拼" gives another one.
import * as THREE from 'three';

const mulberry = a => () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
export const ZH = { lion: '狮子', horse: '马', deer: '鹿', peacock: '孔雀', dog: '狗', rabbit: '兔子', calf: '小牛', cub: '小狮子', goat: '山羊', leopard: '豹子',
  ox: '牛', boar: '野猪', wolf: '狼', fox: '狐狸', bear: '熊', cat: '猫', cow: '牛', sheep: '羊', bird: '鸟', parrot: '鹦鹉', heron: '鹭', ostrich: '鸵鸟' };

// ------------------------------------------------------------------ the painting's pieces, loaded once
let cache = null;
async function loadPieces(base, paintingFile) {
  if (cache?.base === base) return cache;
  const img = async src => { const im = new Image(); im.src = src; await im.decode(); return im; };
  const toData = (im, w) => { const h = Math.round(w * im.height / im.width), c = document.createElement('canvas'); c.width = w; c.height = h;
    const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(im, 0, 0, w, h); return { px: g.getImageData(0, 0, w, h).data, w, h }; };
  const hires = await img(base + 'hires/painting.jpg').catch(() => img(base + paintingFile));
  const painting = toData(hires, Math.min(1400, hires.width));
  const load = async (json, dir) => { const out = [], list = await fetch(base + json).then(r => r.ok ? r.json() : []).catch(() => []);
    for (const f of list.filter(f => f.file)) { try { const im = await img(base + dir + f.file); out.push({ ...toData(im, Math.min(360, im.width)), ...f }); } catch { /* missing */ } }
    return out; };
  const figures = await load('figures.json', 'figures/'), things = await load('scene.json', 'scene/');
  cache = { base, painting, figures, things };
  return cache;
}

// ------------------------------------------------------------------ pieces as local point sets
// point: [x,y,z, nx,ny,nz, r,g,b, size]; local frame: centred, y up, facing +z

// a cut-out (painted animal or painted thing) as a low relief, whole: thickest in its middle, thin
// at its outline; its back is the same figure, dimmer, like the back of a painted cut-out
function relief(fig, Hw, cell, thickK = .12) {
  const { px, w, h } = fig, k = Hw / h, step = Math.max(1, cell / k);
  const gw = Math.floor(w / step), gh = Math.floor(h / step);
  const A = new Uint8Array(gw * gh), D = new Float32Array(gw * gh);
  const at = (gx, gy) => (Math.floor(gy * step) * w + Math.floor(gx * step)) * 4;
  for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) { A[y * gw + x] = px[at(x, y) + 3] > 128 ? 1 : 0; D[y * gw + x] = A[y * gw + x] ? 1e9 : 0; }
  for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) { const i = y * gw + x; if (!A[i]) continue;
    D[i] = Math.min(D[i], (x ? D[i - 1] : 0) + 1, (y ? D[i - gw] : 0) + 1); }
  for (let y = gh - 1; y >= 0; y--) for (let x = gw - 1; x >= 0; x--) { const i = y * gw + x; if (!A[i]) continue;
    D[i] = Math.min(D[i], (x < gw - 1 ? D[i + 1] : 0) + 1, (y < gh - 1 ? D[i + gw] : 0) + 1); }
  let dmax = 1; for (const d of D) if (d < 1e8) dmax = Math.max(dmax, d);
  const thick = Hw * thickK, Z = i => thick * Math.sqrt(Math.min(1, D[i] / (dmax * .6))), u = step * k;
  const out = [];
  for (let y = 1; y < gh - 1; y++) for (let x = 1; x < gw - 1; x++) { const i = y * gw + x; if (!A[i]) continue;
    const X = (x - gw / 2) * u, Y = (gh / 2 - y) * u, z = Z(i);
    let nx = -(Z(i + 1) - Z(i - 1)) / (2 * u), ny = (Z(i + gw) - Z(i - gw)) / (2 * u), nz = 1; const nl = Math.hypot(nx, ny, nz); nx /= nl; ny /= nl; nz /= nl;
    const c = at(x, y), sz = Math.max(cell, u) * 1.25;
    out.push([X, Y, z, nx, ny, nz, px[c], px[c + 1], px[c + 2], sz]);
    out.push([X, Y, -z * .6, -nx, -ny, -nz, px[c] * .6, px[c + 1] * .6, px[c + 2] * .6, sz]);
  }
  return out;
}

// for a painting with no "things" in it (Marc): a whole crystal shard of its colour, a flat convex
// polygon cut from the painting
function shard(P, rnd, Ww, cell) {
  const n = 3 + Math.floor(rnd() * 3), ang = Array.from({ length: n }, () => rnd() * Math.PI * 2).sort((a, b) => a - b);
  const V = ang.map(a => [Math.cos(a) * (.6 + rnd() * .4), Math.sin(a) * (.6 + rnd() * .4)]);
  const inside = (x, y) => V.every((v, i) => { const w2 = V[(i + 1) % n]; return (w2[0] - v[0]) * (y - v[1]) - (w2[1] - v[1]) * (x - v[0]) >= 0; });
  const u0 = .08 + rnd() * .72, v0 = .08 + rnd() * .72, span = .12 + rnd() * .12, out = [];
  for (let y = -1; y <= 1; y += cell / (Ww / 2)) for (let x = -1; x <= 1; x += cell / (Ww / 2)) { if (!inside(x, y)) continue;
    const ix = Math.min(P.w - 1, Math.max(0, Math.floor((u0 + x * span / 2) * P.w))), iy = Math.min(P.h - 1, Math.max(0, Math.floor((v0 - y * span / 2 * P.w / P.h) * P.h))), c = (iy * P.w + ix) * 4;
    out.push([x * Ww / 2, y * Ww / 2, 0, 0, 0, 1, P.px[c], P.px[c + 1], P.px[c + 2], cell * 1.2]);
    out.push([x * Ww / 2, y * Ww / 2, -cell * .5, 0, 0, -1, P.px[c] * .7, P.px[c + 1] * .7, P.px[c + 2] * .7, cell * 1.2]); }
  return out;
}

// ------------------------------------------------------------------ your animal, re-formed by the painting
// k-means into body parts (head, legs, trunk, tail…) so each part can change on its own
function parts(P, K, rnd) {
  const C = Array.from({ length: K }, () => P[Math.floor(rnd() * P.length)].slice(0, 3)), g = new Int32Array(P.length);
  for (let it = 0; it < 6; it++) {
    P.forEach((p, i) => { let b = 0, bd = 1e9; C.forEach((c, k) => { const d = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2; if (d < bd) { bd = d; b = k; } }); g[i] = b; });
    const S = C.map(() => [0, 0, 0, 0]); P.forEach((p, i) => { const s = S[g[i]]; s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3]++; });
    S.forEach((s, k) => { if (s[3]) C[k] = [s[0] / s[3], s[1] / s[3], s[2] / s[3]]; });
  }
  const rad = C.map(() => [0, 0]); P.forEach((p, i) => { const c = C[g[i]]; rad[g[i]][0] += Math.hypot(p[0] - c[0], p[1] - c[1], p[2] - c[2]); rad[g[i]][1]++; });
  return { C, g, rad: rad.map(([s, n]) => s / Math.max(1, n)) };
}
const TET = [[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]].map(v => new THREE.Vector3(...v).normalize());
function reform(pts, look, fwd, R, rnd) {
  const m = [0, 0, 0]; pts.forEach(p => { m[0] += p[0]; m[1] += p[1]; m[2] += p[2]; }); m.forEach((v, i) => m[i] = v / pts.length);
  const P = pts.map(p => [p[0] - m[0], p[1] - m[1], p[2] - m[2], p[3], p[4], p[5], p[6], p[7], p[8], 0]);
  let ymin = 1e9; P.forEach(p => { ymin = Math.min(ymin, p[1]); });
  const side = new THREE.Vector3(fwd.z, 0, -fwd.x), q = new THREE.Vector3(), d = new THREE.Vector3();
  if (look === 'facet' || look === 'woodblock') {
    // every part a crystal: its points pushed onto a tetrahedron-like solid round the part's centre –
    // a round head comes out a pyramid, a leg a long prism; colours already in three flat tones
    const { C, g, rad } = parts(P, 9, rnd);
    const N = C.map(() => { const r = new THREE.Quaternion().setFromEuler(new THREE.Euler(rnd() * 6.28, rnd() * 6.28, rnd() * 6.28)); return TET.map(n => n.clone().applyQuaternion(r)); });
    P.forEach((p, i) => { const k = g[i], c = C[k]; d.set(p[0] - c[0], p[1] - c[1], p[2] - c[2]); const r = d.length(); if (r < 1e-6) return; d.divideScalar(r);
      const s = Math.max(.3, ...N[k].map(n => n.dot(d))), r2 = r * .25 + (rad[k] * 1.15 / s) * .75;
      p[0] = c[0] + d.x * r2; p[1] = c[1] + d.y * r2; p[2] = c[2] + d.z * r2; });
  } else if (look === 'flat') {
    // a folk painter's animal: flat like a painted board, its parts rounder and fuller, legs short
    const { C, g, rad } = parts(P, 7, rnd), yLeg = ymin + R * .45;
    P.forEach((p, i) => { const c = C[g[i]]; d.set(p[0] - c[0], p[1] - c[1], p[2] - c[2]); const r = d.length();
      if (r > 1e-6) d.multiplyScalar((r * .45 + rad[g[i]] * 1.1 * .55) / r);                          // rounder
      q.set(c[0] + d.x, c[1] + d.y, c[2] + d.z);
      q.addScaledVector(side, -q.dot(side) * .6);                                                     // flattened sideways: a board
      if (q.y < yLeg) q.y = yLeg - (yLeg - q.y) * .55;                                                 // stubby legs
      p[0] = q.x; p[1] = q.y; p[2] = q.z; });
    P.forEach(p => { for (let j = 6; j < 9; j++) p[j] = Math.min(255, Math.round(p[j] / 40) * 40 + 12); });   // fewer, plainer colours
  } else {
    // oil: flesh that flows like paint – a slow swirl up the body, swellings and sags, a stretch upward
    const W = Array.from({ length: 4 }, () => [rnd() * 6.28, (2 + rnd() * 3) / R]);
    P.forEach(p => { let x = p[0], y = p[1], z = p[2];
      const tw = Math.sin(y / R * 2.2 + W[0][0]) * .55, cx = Math.cos(tw), sx = Math.sin(tw);                 // twist about the upright
      [x, z] = [x * cx - z * sx, x * sx + z * cx];
      const sw = 1 + .28 * Math.sin(x * W[1][1] + W[1][0]) * Math.sin(z * W[2][1] + W[2][0]);           // swelling
      x *= sw; z *= sw; y = y * 1.18 + .12 * R * Math.sin(x * W[3][1] + W[3][0]);                        // taller, and sagging
      p[0] = x; p[1] = y; p[2] = z; });
  }
  return P;
}

// ------------------------------------------------------------------ the arrangement
const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), E = new THREE.Euler(), V = new THREE.Vector3(), Nv = new THREE.Vector3();
function place(arr, { pos, yaw = 0, pitch = 0, roll = 0, s = 1 }, into) {
  Q.setFromEuler(E.set(pitch, yaw, roll, 'YXZ')); M.compose(pos, Q, V.set(s, s, s));
  for (const p of arr) { V.set(p[0], p[1], p[2]).applyMatrix4(M); Nv.set(p[3], p[4], p[5]).applyQuaternion(Q);
    into.push([V.x, V.y, V.z, Nv.x, Nv.y, Nv.z, p[6], p[7], p[8], p[9] * s]); }
}
const bottom = arr => arr.reduce((a, p) => Math.min(a, p[1]), 1e9);

export async function buildCollage({ pts, base, paintingFile, look, R, fwd, foot, seed, cell }) {
  const { painting, figures, things } = await loadPieces(base, paintingFile);
  const rnd = mulberry(seed), out = [], anchors = [], tilt = k => (rnd() - .5) * k;
  const H = R * 1.6;
  const at = (a, r, y) => new THREE.Vector3(foot.x + Math.cos(a) * r, foot.y + y, foot.z + Math.sin(a) * r);
  const outward = a => Math.PI / 2 - a;                       // yaw that turns a piece's face (+z) away from the middle

  // 1 · your animal, whole and re-formed, near the middle, a little off and a little leaning
  const me = reform(pts, look, fwd, R, rnd); me.forEach(p => p[9] = cell * 1.3);
  const meS = .8 + rnd() * .15, meP = at(rnd() * 6.28, R * (.05 + rnd() * .15), -bottom(me) * meS + R * .02);
  place(me, { pos: meP, s: meS, yaw: rnd() * 6.28, roll: tilt(.25) }, out); anchors.push(meP.clone().setY(meP.y + R * .2));

  // 2 · the painting's animals, whole, round it at uneven angles, turned three-quarters towards it
  const figs = [...figures].sort(() => rnd() - .5).slice(0, Math.min(4, figures.length)), seen = [];
  let a = rnd() * 6.28;
  for (const f of figs) {
    a += (Math.PI * 2 / figs.length) * (.6 + rnd() * .8);
    const Hw = R * (.45 + rnd() * .4) * Math.min(1.4, Math.sqrt(f.h / f.w) * 1.1), rl = relief(f, Hw, cell);
    const lift = rnd() < .65 ? Hw / 2 : Hw / 2 + rnd() * H * .55;                  // most stand on the ground, some float
    const p = at(a, R * (.6 + rnd() * .35), lift);
    place(rl, { pos: p, yaw: outward(a) + Math.PI + tilt(2.2), pitch: tilt(.3), roll: tilt(.35) }, out); anchors.push(p); seen.push(f.kind);
  }

  // 3 · the painting's world: its things, whole (trees, trunks, rocks…), standing behind and above;
  //     an abstract painting gives crystal shards of itself instead
  const named = [];
  if (things.length) {
    const pool = [...things].sort((x, y) => y.score - x.score).slice(0, 7).sort(() => rnd() - .5).slice(0, 3 + Math.floor(rnd() * 2));
    for (const t of pool) {
      const Hw = R * (.7 + rnd() * .6), rl = relief(t, Hw, cell, .05);
      const ta = rnd() * 6.28, p = at(ta, R * (.35 + rnd() * .55), Hw / 2 + rnd() * (H - Hw * .5) * .8);
      place(rl, { pos: p, yaw: outward(ta) + tilt(1.6), pitch: tilt(.5), roll: tilt(.8) }, out); anchors.push(p); named.push(t.zh);
    }
  } else {
    const n = 5 + Math.floor(rnd() * 3);
    for (let k = 0; k < n; k++) {
      const Ww = R * (.3 + rnd() * .5), sh = shard(painting, rnd, Ww, cell * 1.1), ta = rnd() * 6.28;
      const p = at(ta, R * (.15 + rnd() * .7), R * .15 + rnd() * H);
      place(sh, { pos: p, yaw: rnd() * 6.28, pitch: tilt(2), roll: tilt(2) }, out); anchors.push(p);
    }
    named.push('色块');
  }

  // 4 · star-lines between the pieces (each to its nearest two), and a star at every joint
  const lines = [];
  anchors.forEach((p, i) => anchors.map((b, j) => [p.distanceTo(b), j]).filter(([, j]) => j !== i).sort((x, y) => x[0] - y[0]).slice(0, 2)
    .forEach(([, j]) => { if (!lines.some(([x, y]) => (x === i && y === j) || (x === j && y === i))) lines.push([i, j]); }));
  const stars = [];
  for (const [i, j] of lines) { const p = anchors[i], b = anchors[j], n = Math.ceil(p.distanceTo(b) / (cell * 1.1));
    for (let t = 0; t <= n; t++) { const c = p.clone().lerp(b, t / n); stars.push([c.x, c.y, c.z, cell * .28, 236, 206, 140, 200]); } }
  for (const p of anchors) stars.push([p.x, p.y, p.z, cell * 1.6, 255, 238, 190, 255]);
  return { pts: out, stars, met: [...new Set(seen)], things: [...new Set(named)] };
}
