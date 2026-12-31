// Building blocks of the 3D scenes: materials, figures, things. Everything is made from rounded boxes and a few primitives; there are no asset files.
import * as T from './lib/three.js';
import {person} from './people.js';

export const COLORS = {red: '#d8352f', orange: '#e8822a', yellow: '#f2c230', green: '#3a9e50', teal: '#18a08c', blue: '#2f7fd0', navy: '#26386e', purple: '#7a48c8', pink: '#e87aa8',
  brown: '#7a4a28', black: '#1c1c24', gray: '#80858f', white: '#f4f4f0', gold: '#e0ac38', skin: '#f0bd92'};
export const rnd = i => { const x = Math.sin(i * 127.1 + 3.7) * 43758.5453; return x - Math.floor(x); };
export const ease = (t, a, b) => { const x = Math.min(1, Math.max(0, (t - a) / (b - a))); return x * x * (3 - 2 * x); };
const color = c => COLORS[c] || c;
export const mat = (c, o = {}) => new T.MeshStandardMaterial({color: color(c), roughness: .68, ...o});
export const glow = (c, i = 2) => mat(c, {emissive: color(c), emissiveIntensity: i});
export const metal = c => mat(c, {metalness: .55, roughness: .38});
const cache = new Map();
function rounded(w, h, d, r) {
  const k = [w, h, d, r].map(x => x.toFixed(3)).join();
  if (!cache.has(k)) cache.set(k, new T.RoundedBoxGeometry(w, h, d, 2, r));
  return cache.get(k);
}
export function box(p, w, h, d, m, x = 0, y = 0, z = 0, r = .03) {
  const o = new T.Mesh(rounded(w, h, d, Math.min(r, w / 2.1, h / 2.1, d / 2.1)), m.isMaterial ? m : mat(m));
  o.position.set(x, y, z);
  o.castShadow = o.receiveShadow = true;
  p.add(o);
  return o;
}
export function solid(p, geometry, m, x = 0, y = 0, z = 0) {
  const o = new T.Mesh(geometry, m.isMaterial ? m : mat(m));
  o.position.set(x, y, z);
  o.castShadow = o.receiveShadow = true;
  p.add(o);
  return o;
}
const ball = (p, r, m, x, y, z) => solid(p, new T.SphereGeometry(r, 18, 14), m, x, y, z);
const tube = (p, r1, r2, h, m, x, y, z, n = 20) => solid(p, new T.CylinderGeometry(r1, r2, h, n), m, x, y, z);
const cone = (p, r, h, m, x, y, z, n = 14) => solid(p, new T.ConeGeometry(r, h, n), m, x, y, z);

/** A flat panel with words on it, as large as they fit. */
export function words(p, text, w, h, x, y, z, {fg = '#3a1a10', bg = '#fff4dc', light = 0} = {}) {
  const k = document.createElement('canvas');
  k.width = 768; k.height = Math.max(64, Math.round(768 * h / w));
  const g = k.getContext('2d');
  g.fillStyle = bg; g.fillRect(0, 0, k.width, k.height);
  g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
  const all = text.split(/\s+/).filter(Boolean);
  let best = {size: 0, lines: []};
  for (let n = 1; n <= Math.min(4, all.length); n++) {  // the number of lines that gives the largest letters
    const lines = [], target = text.length / n;
    let cur = '';
    for (const word of all) {
      if (cur && cur.length + word.length / 2 > target && lines.length < n - 1) { lines.push(cur); cur = word; } else cur = cur ? cur + ' ' + word : word;
    }
    lines.push(cur);
    g.font = 'bold 100px "Nunito Black", "DejaVu Sans", sans-serif';
    const wide = Math.max(...lines.map(l => g.measureText(l).width));
    const size = Math.min(100 * k.width * .86 / Math.max(1, wide), k.height * .84 / lines.length / 1.12);
    if (size > best.size) best = {size, lines};
  }
  g.font = `bold ${best.size}px "Nunito Black", "DejaVu Sans", sans-serif`;
  best.lines.forEach((l, i) => g.fillText(l, k.width / 2, k.height / 2 + (i - (best.lines.length - 1) / 2) * best.size * 1.12));
  const map = new T.CanvasTexture(k);
  map.colorSpace = T.SRGBColorSpace; map.anisotropy = 4;
  const m = new T.Mesh(new T.PlaneGeometry(w, h), mat('#ffffff', {map, roughness: .9, ...(light ? {emissive: '#ffffff', emissiveMap: map, emissiveIntensity: light} : {})}));
  m.position.set(x, y, z);
  p.add(m);
  return m;
}

// ------------------------------------------------------------------ figures

const EYES = {ghost: '#1a1a22', skeleton: '#101014', robot: '#40e8ff', alien: '#101014', shadow: '#ff1808', monster: '#ffd23a'};
const SKIN = {ghost: '#eef4ff', skeleton: '#ece6d4', robot: '#b8c0cc', alien: '#8fd860', shadow: '#060609'};

function hat(h, kind, m, w) {
  const dark = mat('#23232e');
  if (kind === 'cap') { box(h, w + .04, .2, w, m, 0, .54, 0, .08); box(h, w - .1, .06, .28, m, 0, .47, .38); }
  if (kind === 'beanie') { box(h, w + .04, .26, w, m, 0, .56, 0, .1); box(h, w + .07, .1, w + .03, '#f4f4f0', 0, .46, 0, .04); ball(h, .09, '#f4f4f0', 0, .74, 0); }
  if (kind === 'top_hat') { box(h, w + .24, .06, w + .22, dark, 0, .55, 0); box(h, w - .06, .4, w - .08, dark, 0, .76, 0, .04); box(h, w - .03, .09, w - .05, m, 0, .62, 0, .02); }
  if (kind === 'crown') { const g = glow('gold', .35); box(h, w, .14, w - .04, g, 0, .6, 0, .02); for (const [x, z] of [[-1, 1], [0, 1], [1, 1], [-1, -1], [1, -1]]) box(h, .1, .17, .06, g, x * (w / 2 - .06), .72, z * (w / 2 - .06), .02); box(h, .08, .08, .04, glow('red', .6), 0, .6, w / 2 - .01, .02); }
  if (kind === 'helmet') { const s = metal('#a8b0bc'); box(h, w + .06, .32, w + .04, s, 0, .5, -.01, .1); box(h, .07, .24, .06, s, 0, .3, .3, .02); box(h, .08, .16, w * .8, m, 0, .72, 0, .04); }
  if (kind === 'witch_hat') { tube(h, .5, .5, .05, m, 0, .56, 0); cone(h, .3, .62, m, 0, .88, 0).rotation.z = .12; box(h, .5, .08, .5, dark, 0, .62, 0, .02); }
  if (kind === 'santa_hat') { box(h, w + .08, .13, w + .06, '#f8f8f4', 0, .52, 0, .05); const c = cone(h, .3, .5, 'red', .06, .8, 0); c.rotation.z = -.35; ball(h, .1, '#f8f8f4', .17, 1.03, 0); }
  if (kind === 'hood') { box(h, w + .1, .3, w + .06, m, 0, .5, -.02, .12); box(h, w + .1, .5, .16, m, 0, .3, -.27, .07); for (const s of [-1, 1]) box(h, .1, .5, .44, m, s * (w / 2 + .01), .3, -.06, .04); }
  if (kind === 'headphones') { box(h, w + .12, .07, .12, dark, 0, .62, 0, .03); for (const s of [-1, 1]) box(h, .12, .26, .24, m, s * (w / 2 + .06), .32, 0, .05); }
}

function face(g, h, z, eye, evil) {
  g.eyes = []; g.brows = [];
  for (const s of [-1, 1]) {
    const e = new T.Group();
    e.position.set(s * .13, .28, z);
    h.add(e);
    box(e, .09, .14, .03, evil ? glow(eye, 1.7) : mat(eye), 0, 0, 0, .03);
    e.spark = box(e, .03, .04, .02, evil ? glow(eye, 1.7) : glow('#ffffff', 1), .015, .03, .016, .005);
    g.eyes.push(e);
    g.brows.push(box(h, .14, .035, .03, '#2a1a14', s * .13, .42, z + .005, .01));
  }
  g.mouth = box(h, .13, .045, .03, '#7a2424', 0, .12, z + .002, .015);
}

function human(f) {
  if (f.kind === 'person' || f.kind === 'zombie') return person(f, hat);
  const g = new T.Group(), k = f.kind;
  const main = k === 'shadow' ? mat('#050508', {roughness: 1}) : k === 'robot' ? metal(color(f.color)) : mat(f.color), second = k === 'shadow' ? mat('#040406', {roughness: 1}) : mat(f.second);
  const skin = k === 'ghost' ? mat(SKIN.ghost, {transparent: true, opacity: .82}) : SKIN[k] ? (k === 'robot' ? metal(SKIN[k]) : mat(SKIN[k])) : main;
  const cloth = k === 'ghost' ? skin : k === 'skeleton' ? mat(SKIN.skeleton) : main;
  g.legL = new T.Group(); g.legR = new T.Group();
  for (const s of [-1, 1]) {
    const leg = s < 0 ? g.legL : g.legR;
    leg.position.set(s * .13, .5, 0);
    if (k !== 'ghost') { box(leg, k === 'skeleton' ? .1 : .21, .5, k === 'skeleton' ? .1 : .23, k === 'skeleton' ? cloth : second, 0, -.25, 0, .04); box(leg, .22, .1, .28, k === 'shadow' ? '#0a0a10' : '#2c2622', 0, -.45, .03, .03); }
    g.add(leg);
  }
  const b = g.body = new T.Group();
  g.add(b);
  if (k === 'skeleton') { box(b, .12, .6, .1, cloth, 0, .8, 0); for (const y of [.65, .8, .95]) box(b, .5, .07, .26, cloth, 0, y, 0); }
  else if (k === 'ghost') { box(b, .56, .72, .36, cloth, 0, .72, 0, .1); for (const s of [-1, 0, 1]) box(b, .16, .24, .26, cloth, s * .19, .34, 0, .07); }
  else { box(b, .56, .62, .34, main, 0, .8, 0, .07); if (k === 'robot') { box(b, .3, .2, .03, '#23303c', 0, .86, .17, .02); for (const s of [-1, 0, 1]) box(b, .05, .05, .02, glow(s ? 'green' : 'red', 3), s * .09, .86, .19, .01); } }
  for (const s of [-1, 1]) {
    const a = new T.Group();
    a.position.set(s * .37, 1.05, 0);
    box(a, k === 'skeleton' ? .09 : .17, .5, k === 'skeleton' ? .09 : .19, cloth, 0, -.19, 0, .05);
    box(a, .15, .13, .17, skin, 0, -.49, 0, .05);
    b.add(a);
    g[s < 0 ? 'armL' : 'armR'] = a;
  }
  const h = g.head = new T.Group();
  h.position.y = 1.13;
  b.add(h);
  box(h, .58, .54, .54, skin, 0, .29, 0, k === 'alien' ? .2 : .1);
  g.kind = k; face(g, h, .27, EYES[k] || '#1a1a22', k === 'shadow' || k === 'robot');
  if (k === 'alien') { g.eyes.forEach(e => e.scale.set(1.5, 1.5, 1)); for (const s of [-1, 1]) { box(h, .03, .26, .03, skin, s * .16, .66, 0, .01); ball(h, .06, glow('green', 1.5), s * .16, .82, 0); } }
  if (k === 'robot') { box(h, .03, .2, .03, '#5a6270', 0, .66, 0, .01); ball(h, .05, glow('red', 1.7), 0, .78, 0); }
  if (k === 'skeleton') { g.eyes.forEach(e => e.scale.set(1.5, 1.3, 1)); g.brows.forEach(o => { o.visible = false; }); for (const x of [-.12, -.04, .04, .12]) box(h, .05, .07, .02, '#f8f4e6', x, .09, .275, .01); }
  hat(h, f.hat, mat(f.hat_color), .6);
  if (f.extra === 'glasses' || f.extra === 'sunglasses') { for (const s of [-1, 1]) box(h, .2, .17, .03, f.extra === 'glasses' ? mat('#e8f4ff', {transparent: true, opacity: .45}) : mat('#14141c'), s * .13, .28, .298, .03); box(h, .5, .03, .035, '#14141c', 0, .37, .3, .01); }
  if (f.extra === 'beard') { box(h, .5, .24, .12, '#e8e4da', 0, .02, .25, .06); g.mouth.position.z += .06; }
  if (f.extra === 'cape') { const c = box(b, .62, .9, .05, f.hat_color, 0, .68, -.22, .02); c.rotation.x = .12; g.cape = c; }
  if (f.extra === 'backpack') box(b, .42, .46, .2, f.hat_color, 0, .82, -.27, .07);
  if (f.extra === 'scarf') { box(b, .5, .13, .44, f.hat_color, 0, 1.1, 0, .05); box(b, .13, .36, .06, f.hat_color, .14, .92, .19, .03); }
  if (f.extra === 'tie') box(b, .1, .36, .03, f.hat_color, 0, .88, .185, .02);
  g.tall = 1.72;
  return g;
}

function monster(f) {
  const g = new T.Group(), m = mat(f.color), h = g.head = new T.Group(), b = g.body = new T.Group();
  g.add(b); b.add(h);
  box(b, 1, 1.1, .8, m, 0, .85, 0, .24);
  for (let i = 0; i < 5; i++) cone(b, .09, .24, f.second, 0, 1.3 - i * .2, -.42).rotation.x = -1.5;
  g.legL = new T.Group(); g.legR = new T.Group();
  for (const s of [-1, 1]) {
    const leg = s < 0 ? g.legL : g.legR;
    leg.position.set(s * .27, .35, 0); box(leg, .28, .35, .34, m, 0, -.17, .02, .08); g.add(leg);
    const a = new T.Group();
    a.position.set(s * .54, 1.05, .05); box(a, .2, .62, .24, m, 0, -.26, 0, .08);
    for (const x of [-.06, .06]) cone(a, .035, .14, '#f4f0e0', x, -.62, .04).rotation.x = Math.PI;
    b.add(a); g[s < 0 ? 'armL' : 'armR'] = a;
    cone(b, .1, .32, '#f0e6cc', s * .3, 1.52, 0).rotation.z = -s * .3;
  }
  h.position.set(0, .86, .14);
  face(g, h, .28, '#ffd23a', true);
  g.eyes.forEach(e => e.scale.setScalar(1.7)); g.brows.forEach((o, i) => { o.scale.set(1.5, 1.6, 1); o.position.y = .5; o.position.x *= 1.25; });
  g.mouth.scale.set(3.6, 2.4, 1); g.mouth.position.y = -.06;
  for (const x of [-.18, -.06, .06, .18]) cone(h, .04, .1, '#f8f4e6', x, -.03, .3, 6).rotation.x = Math.PI;
  hat(h, f.hat, mat(f.hat_color), .6);
  g.tall = 1.72;
  return g;
}

function snowman(f) {
  const g = new T.Group(), w = mat('#f6f9ff', {roughness: .85}), h = g.head = new T.Group(), b = g.body = new T.Group(), s2 = f.color === 'white' ? 'red' : f.color;
  g.add(b); box(b, 1, .8, .95, w, 0, .4, 0, .2); box(b, .76, .62, .72, w, 0, 1.05, 0, .17);
  h.position.y = 1.34; b.add(h); box(h, .58, .52, .54, w, 0, .26, 0, .14);
  face(g, h, .27, '#14141a', false); g.eyes.forEach(e => { e.spark.visible = false; e.position.y = .34; }); g.brows.forEach(o => { o.position.y = .46; }); g.mouth.visible = false;
  const c = cone(h, .055, .34, 'orange', 0, .24, .42, 8); c.rotation.x = Math.PI / 2;
  for (let i = -2; i < 3; i++) box(h, .035, .035, .03, '#14141a', i * .06, .1 + Math.abs(i) * .018, .27, .01);
  hat(h, f.hat === 'none' ? 'top_hat' : f.hat, mat(s2), .56);
  box(b, .66, .13, .62, s2, 0, 1.34, 0, .05); box(b, .14, .4, .08, s2, .2, 1.13, .36, .03);
  for (const y of [1.12, .92]) box(b, .07, .07, .05, '#14141a', 0, y, .37, .03);
  for (const s of [-1, 1]) { const a = new T.Group(); a.position.set(s * .36, 1.15, 0); box(a, .05, .55, .05, '#6b4526', 0, -.25, 0, .02); a.rest = s * 2.0; a.rotation.z = a.rest; b.add(a); g[s < 0 ? 'armL' : 'armR'] = a; }
  g.tall = 2.1; g.stiff = true;
  return g;
}

function bird(f) {  // chicken
  const g = new T.Group(), w = mat(f.color), b = g.body = new T.Group(), h = g.head = new T.Group();
  g.add(b); box(b, .5, .42, .62, w, 0, .46, 0, .1); box(b, .3, .28, .14, w, 0, .6, -.34, .05);
  g.legL = new T.Group(); g.legR = new T.Group();
  for (const s of [-1, 1]) {
    const a = new T.Group(); a.position.set(s * .28, .6, 0); box(a, .08, .28, .42, w, 0, -.13, 0, .03); b.add(a); g[s < 0 ? 'armL' : 'armR'] = a;
    const leg = s < 0 ? g.legL : g.legR; leg.position.set(s * .12, .27, 0); box(leg, .06, .26, .06, 'orange', 0, -.13, 0, .01); box(leg, .14, .04, .2, 'orange', 0, -.25, .05, .01); g.add(leg);
  }
  h.position.set(0, .68, .24); b.add(h); box(h, .32, .42, .3, w, 0, .16, 0, .07); box(h, .2, .09, .18, 'orange', 0, .15, .22, .02); box(h, .1, .12, .06, 'red', 0, .04, .19, .02); box(h, .08, .12, .24, 'red', 0, .41, 0, .03);
  animalFace(g, h, .1, .25, .155, .06); const top = new T.Group(); top.scale.setScalar(.56); top.position.y = .08; h.add(top); hat(top, f.hat, mat(f.hat_color), .6);
  if (f.extra === 'sunglasses' || f.extra === 'glasses') { if (f.extra === 'glasses') for (const s of [-1, 1]) box(h, .14, .12, .03, mat('#e8f4ff', {transparent: true, opacity: .4}), s * .1, .25, .17, .02); box(h, .36, f.extra === 'glasses' ? .025 : .1, .03, '#14141c', 0, f.extra === 'glasses' ? .32 : .25, .175, .01); };
  g.tall = 1.12;
  return g;
}

function animalFace(g, h, x, y, z, s) {
  g.eyes = []; g.brows = [];
  for (const k of [-1, 1]) {
    const e = new T.Group(); e.position.set(k * x, y, z); h.add(e);
    box(e, s, s * 1.4, .02, '#15151c', 0, 0, 0, .01); e.spark = box(e, s * .35, s * .35, .015, glow('#ffffff', 1), s * .15, s * .3, .01, .004); g.eyes.push(e);
    g.brows.push(box(h, s * 1.6, s * .35, .02, '#2a1a14', k * x, y + s * 1.4, z + .005, .006));
  }
}

const BEASTS = {  // body length, height of the legs, body thickness, head size
  cat: [.75, .28, .3, .36], dog: [.8, .36, .34, .38], pig: [.85, .24, .48, .42], cow: [1.1, .48, .54, .42], wolf: [.95, .42, .38, .4], dragon: [1.5, .5, .7, .6], spider: [.6, .3, .5, .36]};
function beast(f) {
  const g = new T.Group(), k = f.kind, [len, leg, th, hs] = BEASTS[k], m = mat(f.color), m2 = mat(f.second), b = g.body = new T.Group(), h = g.head = new T.Group();
  g.add(b); g.legs = [];
  box(b, th, th, len, m, 0, leg + th / 2, 0, th * .25);
  if (k === 'spider') for (let i = 0; i < 8; i++) { const s = i % 2 ? 1 : -1, l = new T.Group(); l.position.set(s * th * .4, leg + .2, -.2 + (i >> 1) * .15); const o = box(l, .5, .06, .06, m, s * .24, .06, 0, .02); o.rotation.z = s * .5; const q = box(l, .06, .5, .06, m, s * .48, -.08, 0, .02); q.rotation.z = s * .15; g.add(l); g.legs.push(l); }
  else for (const [x, z] of [[-1, 1], [1, 1], [-1, -1], [1, -1]]) { const l = new T.Group(); l.position.set(x * th * .32, leg + .04, z * len * .36); box(l, th * .3, leg + .04, th * .3, k === 'cow' ? m2 : m, 0, -leg / 2, 0, .03); g.add(l); g.legs.push(l); }
  h.position.set(0, leg + th * (k === 'cow' || k === 'dragon' ? 1.1 : .95), len / 2 + hs * .22); b.add(h);
  box(h, hs, hs * .9, hs * .85, m, 0, 0, 0, hs * .2);
  const z = hs * .43, snout = {cat: .1, dog: .2, pig: .1, cow: .14, wolf: .24, dragon: .34, spider: .02}[k];
  box(h, hs * .5, hs * .36, snout, k === 'pig' || k === 'cow' || k === 'cat' ? m2 : m, 0, -hs * .16, z + snout / 2, .03);
  if (k !== 'pig' && k !== 'spider') box(h, .07, .05, .03, '#1a1418', 0, -hs * .04, z + snout, .015); else if (k === 'pig') for (const s of [-1, 1]) box(h, .035, .06, .02, '#7a3a48', s * .05, -hs * .16, z + snout, .01);
  animalFace(g, h, hs * .27, hs * .16, z + .005, hs * .17);
  if (k === 'spider') { g.eyes.forEach(e => e.children[0].material = glow('red', 1.7)); for (const s of [-1, 1]) box(h, .05, .05, .02, glow('red', 1.7), s * .05, hs * .33, z, .01); }
  for (const s of [-1, 1]) {
    if (k === 'cat' || k === 'wolf') { const e = cone(h, .08, .18, m, s * hs * .32, hs * .55, 0, 4); e.rotation.y = .78; }
    if (k === 'dog') box(h, .08, .26, .14, m2, s * hs * .52, hs * .1, 0, .03);
    if (k === 'pig') box(h, .12, .1, .05, m, s * hs * .34, hs * .5, .02, .02);
    if (k === 'cow' || k === 'dragon') { const e = cone(h, .05, .24, '#f0e6cc', s * hs * .4, hs * .62, 0); e.rotation.z = -s * .4; }
    if (k === 'dragon') { const w = new T.Group(); w.position.set(s * th * .4, leg + th * .9, 0); const a = box(w, 1.1, .06, .8, m2, s * .55, .1, -.1, .02); a.rotation.z = s * .5; b.add(w); g[s < 0 ? 'armL' : 'armR'] = w; }
  }
  if (k === 'cow') { box(b, th * 1.02, th * .5, len * .3, m2, 0, leg + th * .7, -len * .12, .05); }
  if (k !== 'spider') { const t = g.tail = box(b, k === 'dragon' ? .2 : .08, k === 'dragon' ? .2 : .08, k === 'pig' ? .12 : k === 'dragon' ? .9 : .42, m, 0, leg + th * .75, -len / 2 - (k === 'dragon' ? .4 : .16), .03); t.rotation.x = .5; }
  const top = new T.Group(); top.scale.setScalar(hs / .6); top.position.y = -hs * .4; h.add(top); hat(top, f.hat, mat(f.hat_color), .6);
  g.tall = leg + th + hs * .75;
  return g;
}

export function figure(f) {
  const g = f.kind === 'monster' ? monster(f) : f.kind === 'snowman' ? snowman(f) : f.kind === 'chicken' ? bird(f) : BEASTS[f.kind] ? beast(f) : human(f);
  g.spec = f;
  const s = {small: .72, normal: 1, big: 1.35, giant: 1.9}[f.size];
  const o = new T.Group();  // scale and position live outside, the pose inside
  g.scale.setScalar(s); o.add(g); o.rig = g; o.tall = g.tall * s;
  return o;
}

const FACES = {neutral: [0, 0, 1, 1, 1], happy: [.12, .02, 1.5, 1.5, 1], sad: [.35, .02, 1, .7, .9], scared: [.35, .06, .8, 2.4, 1.3], angry: [-.42, -.03, 1.4, .8, .9], surprised: [0, .08, .8, 2.8, 1.35], evil: [-.45, -.02, 2.2, 1.1, .85], asleep: [0, -.02, .7, .6, .12]};
Object.assign(FACES, {laughing: [.12, .05, 2, 2.6, .35], loving: [.15, .03, 1.5, 1.4, .2], crying: FACES.sad});
export function pose(o, a, t, i, length) {
  const g = o.rig, s = Math.sin, run = a.action === 'run', legs = (sp, am) => { const x = s(t * sp + i) * am; if (g.legL) { g.legL.rotation.x = x; g.legR.rotation.x = -x; } (g.legs || []).forEach((l, k) => { l.rotation.x = (k === 0 || k === 3 || k === 5 || k === 6 ? x : -x) * .8; }); if (g.armL && !g.stiff && !g.legs) { g.armL.rotation.x = -x; g.armR.rotation.x = x; } g.position.y = Math.abs(s(t * sp + i)) * .05; };
  const both = (x, z) => { if (g.armL) { g.armL.rotation.x = g.armR.rotation.x = x; g.armL.rotation.z = (g.armL.rest || 0) - z; g.armR.rotation.z = (g.armR.rest || 0) + z; } };
  const right = (x, z) => { if (g.armR) { g.armR.rotation.x = x; g.armR.rotation.z = (g.armR.rest || 0) + z; } };
  g.position.set(0, 0, 0); g.rotation.set(0, 0, 0); both(s(t * 1.7 + i) * .05, .04);
  if (g.legL) g.legL.rotation.x = g.legR.rotation.x = 0;
  g.body.scale.y = 1 + .012 * s(t * 2.4 + i);
  g.head.rotation.set(.03 * s(t * 1.3 + i), .1 * s(t * .9 + i * 2), .02 * s(t * 1.1 + i));
  let face = a.face, mood = FACES[a.face] || FACES.neutral;
  switch (a.action) {
    case 'walk': legs(8, .5); break;
    case 'run': legs(13, .95); g.rotation.x = .14; break;
    case 'sneak': legs(4.5, .35); both(-1.0, .1); g.rotation.x = .2; g.position.y -= .04; break;
    case 'jump': { const y = Math.abs(s(t * 4.2)); g.position.y = y * .55; both(-2.4 * y, .3); break; }
    case 'wave': right(0, 2.5 + .35 * s(t * 9)); break;
    case 'point': right(-1.55 * ease(t, 0, .4), 0); break;
    case 'reach': both(-1.4 * ease(t, 0, .6), 0); g.rotation.x = .08; break;
    case 'show': right(-2.5 * ease(t, .1, .6), .25); break;
    case 'hold': both(-1.25, -.12); break;
    case 'sit': if (g.legL) { g.legL.rotation.x = g.legR.rotation.x = -1.5; g.position.y = -.28; } both(-.5, 0); break;
    case 'sleep': if (a.abed) { g.rotation.x = -1.42; g.position.set(0, .06, g.bedAt[1]); face = 'asleep'; g.body.scale.y = 1; g.body.scale.z = 1 + .03 * s(t * 1.8); break; } g.rotation.z = Math.PI / 2; g.position.set(o.rig.tall * .45, .3, 0); mood = FACES.asleep; face = 'asleep'; break;
    case 'hide': g.position.y = -.34 + .06 * s(t * 1.5); g.head.rotation.y = .7 * s(t * 1.6); both(-.6, 0); if (g.legL) g.legL.rotation.x = g.legR.rotation.x = -1; break;
    case 'look_around': g.head.rotation.y = .85 * s(t * 1.9); break;
    case 'look_up': g.head.rotation.x = -.5 * ease(t, 0, .7); break;
    case 'look_down': g.head.rotation.x = .5 * ease(t, 0, .7); break;
    case 'dance': g.rotation.y = .45 * s(t * 5); g.rotation.z = .12 * s(t * 5); g.position.y = Math.abs(s(t * 5)) * .13; both(-1.6 + .8 * s(t * 5), .5); break;
    case 'fall': g.rotation.x = -1.45 * ease(t, .25, .75); g.position.y = .28 * ease(t, .25, .75); both(-2.2 * ease(t, 0, .5), .5); break;
    case 'float': g.position.y = .4 + .1 * s(t * 2 + i); g.rotation.z = .06 * s(t * 1.4); if (g.legs || g.spec.kind === 'dragon') both(0, .5 * s(t * 7)); break;
    case 'fight': { const x = s(t * 8); right(-1.7 + .9 * x, 0); g.rotation.y = .3 * x; if (g.legL) { g.legL.rotation.x = .3; g.legR.rotation.x = -.3; } break; }
    case 'work': if (g.armL && !g.legs) { g.armL.rotation.x = -1.2 + .22 * s(t * 14); g.armR.rotation.x = -1.2 - .22 * s(t * 13); } g.head.rotation.x = .14; break;
    case 'knock': right(-1.75 + (t % 1.6 < .8 ? .28 * s(t * 22) : 0), 0); break;
    case 'cry': g.head.rotation.x = .16 + .03 * s(t * 11); both(-1.15 + .05 * s(t * 11), -.5); g.rotation.x = .04; g.body.scale.y = 1 + .02 * s(t * 12); mood = FACES.sad; face = 'crying'; break;
    case 'laugh': g.head.rotation.x = -.16 + .07 * s(t * 14); g.body.scale.y = 1 + .025 * s(t * 14); both(-.4, .1); if (!['evil', 'crying'].includes(face)) face = 'laughing'; break;
    case 'cheer': g.position.y = Math.abs(s(t * 6)) * .18; both(0, 2.5 + .3 * s(t * 9)); break;
    case 'tremble': g.position.x = .014 * s(t * 47); g.head.rotation.z = .03 * s(t * 39); both(-1.5, -.3); break;
    case 'hug': { const e = ease(t, .1, .7); both(-1.42 * e, -.36 * e); g.rotation.x = .07 * e; g.rotation.z = .025 * s(t * 2.2); g.head.rotation.set(.08, 0, (a.lean || 1) * .16 * e); break; }
    case 'clap': { const x = Math.abs(s(t * 9)); both(-1.35, -.55 * x + .1); break; }
    case 'nod': g.head.rotation.x = .1 + .22 * s(t * 5) * (t < 1.9 ? 1 : .2); break;
    case 'kneel': g.position.y = -.36; if (g.legL) { g.legL.rotation.x = -1.4; g.legR.rotation.x = 1.4; } both(-.7, 0); g.rotation.x = .06; break;
    case 'read': both(-1.15, -.3); g.head.rotation.x = .24; break;
    case 'creep': { const e = ease(t, 0, length); g.head.rotation.z = .3 * e; g.head.rotation.x = .1; break; }
  }
  if (g.tail) g.tail.rotation.y = .4 * s(t * 6 + i);
  if (g.cape) g.cape.rotation.x = .16 + .06 * s(t * 3);
  if (g.paint) return g.paint(face, t, i, a.talks);
  if (g.kind === 'shadow') { const kind = !['evil', 'angry', 'neutral', 'scared'].includes(face), m = kind ? g.soft ??= glow('#ffe9c4', 1.1) : g.hard ??= glow(EYES.shadow, 2.2); for (const e of [...g.eyes, g.mouth]) e.traverse(o => { if (o.isMesh) o.material = m; }); }
  const [tilt, up, mw, mh, eh] = mood, blink = mood === FACES.asleep ? 1 : (t * .37 + rnd(i + 5)) % 1 > .965 ? .1 : 1;
  g.brows.forEach((o2, k) => { o2.y0 ??= o2.position.y; o2.position.y = o2.y0 + up; o2.rotation.z = (k ? -1 : 1) * -tilt * -1 * (k ? 1 : 1); });
  g.brows[0].rotation.z = tilt; g.brows[1].rotation.z = -tilt;
  g.eyes.forEach(e => { e.s0 ??= e.scale.clone(); e.scale.set(e.s0.x * (eh > 1 ? 1.1 : 1), e.s0.y * eh * blink, 1); });
  if (g.mouth) { g.mouth.s0 ??= g.mouth.scale.clone(); const talk = a.talks ? .7 + 1.5 * Math.abs(s(t * 10)) * (.5 + .5 * Math.abs(s(t * 3.1))) : 1; g.mouth.scale.set(g.mouth.s0.x * mw, g.mouth.s0.y * mh * talk, 1); }
}

// ------------------------------------------------------------------ things

const PAPER = {fg: '#5a2016', bg: '#f4e6c4'};
const framed = (g, w, h, m, y) => { box(g, w, h, .1, m, 0, y, 0, .03); };
/** Every entry builds one thing standing on the ground at the origin, facing the camera. Options: small (can be held or stand on furniture), wall (hangs on or stands against a wall), top (height of its surface), big */
export const THINGS = {
  door(g, o) {
    box(g, 1.4, 2.4, .08, '#2e1a0e', 0, 1.2, -.05); g.behind = box(g, 1.12, 2.16, .04, glow(o.glow ? o.color : '#0a0810', o.glow ? 1.4 : .01), 0, 1.08, -.005, .01);
    const d = g.leaf = new T.Group(); d.position.set(-.55, 0, .04); g.add(d);
    box(d, 1.1, 2.14, .08, o.color, .55, 1.07, 0); const m = mat(o.color); m.color.multiplyScalar(.8);
    for (const y of [.58, 1.4]) box(d, .76, .62, .03, m, .55, y, .045, .03);
    box(d, .09, .09, .1, glow('gold', .5), .96, 1.02, .08, .03); if (o.words) words(d, o.words, .6, .3, .55, 1.72, .075, {fg: '#ffe2a0', bg: '#2c180c'});
    if (o.glow) box(g, 1.05, .05, .05, glow(o.color, 4), 0, .03, .1);
    g.act = (k) => { d.rotation.y = -1.75 * k; }; return {wall: true};
  },
  chest(g, o) { const m = mat(o.color === 'brown' ? '#a06a30' : o.color), i = metal('#c8a850'); box(g, 1.1, .5, .7, m, 0, .25, 0, .04); box(g, 1.12, .07, .72, i, 0, .46, 0, .01); g.inner = box(g, .96, .05, .56, glow(o.glow ? 'gold' : '#1a0e06', o.glow ? 3 : 0), 0, .485, 0, .01); const l = new T.Group(); l.position.set(0, .5, -.35); g.add(l); box(l, 1.12, .26, .72, m, 0, .13, .36, .08); box(l, .18, .2, .06, i, 0, .06, .73, .02); g.act = k => { l.rotation.x = -1.75 * k; }; return {top: .76}; },
  key(g, o) { const m = glow(o.color, .55); solid(g, new T.TorusGeometry(.15, .05, 8, 22), m, 0, .62, 0); box(g, .07, .46, .07, m, 0, .27, 0, .02); box(g, .16, .07, .07, m, .09, .09, 0, .01); box(g, .12, .07, .07, m, .08, .2, 0, .01); return {small: true}; },
  diamond(g, o) { const m = mat(o.color, {emissive: color(o.color), emissiveIntensity: .55, roughness: .12}); const d = solid(g, new T.OctahedronGeometry(.27), m, 0, .3, 0); d.scale.y = 1.15; return {small: true}; },
  coin(g, o) { const c = tube(g, .22, .22, .06, glow('gold', .4), 0, .24, 0, 26); c.rotation.x = Math.PI / 2; box(g, .06, .2, .08, '#a87a1c', 0, .24, 0, .01); return {small: true}; },
  phone(g, o) { box(g, .38, .74, .06, '#1a1c26', 0, .38, 0, .06); g.screen = screen(g, o, .32, .62, 0, .39, .035); return {small: true, light: true}; },
  computer(g, o) { const b = mat('#d9cfb4'); box(g, 1.7, .1, .8, '#6b4a30', 0, .74, 0); for (const s of [-1, 1]) box(g, .1, .72, .62, '#54381f', s * .72, .36, 0); box(g, 1.2, .9, .3, b, 0, 1.3, -.12, .06); box(g, .5, .08, .3, b, 0, .82, -.1); g.screen = screen(g, o, 1, .68, 0, 1.33, .04); box(g, .8, .05, .24, '#c8bd9e', 0, .81, .26, .02); for (let i = 0; i < 24; i++) box(g, .07, .03, .05, '#efe6cc', -.33 + (i % 8) * .095, .845, .2 + (i >> 3) * .065, .008); return {light: true, top: .8, focus: 1.32}; },
  tv(g, o) { box(g, 1.3, .3, .4, '#54381f', 0, .15, 0); box(g, 1.5, .96, .12, '#17171f', 0, .84, 0, .04); g.screen = screen(g, o, 1.36, .8, 0, .85, .07); return {light: true}; },
  sign(g, o) { box(g, .1, 1.1, .1, '#6b4526', 0, .55, -.05); box(g, 1.3, .66, .08, '#8a5a30', 0, 1.18, 0); words(g, o.words || '?', 1.18, .54, 0, 1.18, .046, {fg: '#2a1408', bg: '#d8ac6c'}); return {}; },
  poster(g, o) { box(g, 1.12, 1.46, .06, '#8a6230', 0, 0, 0); if (o.words && o.shows) { box(g, 1, 1.34, .02, PAPER.bg, 0, 0, .03, .005); g.window = [0, .16, .06, .92, .9]; words(g, o.words, .92, .3, 0, -.47, .05, {fg: '#c02018', bg: PAPER.bg}); } else if (o.shows) { box(g, 1, 1.34, .02, PAPER.bg, 0, 0, .03, .005); g.window = [0, 0, .06, .92, 1.2]; } else words(g, o.words || '?', 1, 1.34, 0, 0, .04, PAPER); return {wall: 1.75}; },
  letter(g, o) { const p = new T.Group(); p.position.y = .42; p.rotation.x = -.12; g.add(p); box(p, 1.04, .78, .03, '#c98a3a', 0, 0, -.02, .01); words(p, o.words || '?', .98, .72, 0, 0, .004, {fg: '#4a1c12', bg: '#fff6e0'}); return {small: true}; },
  book(g, o) { box(g, .56, .74, .16, o.color, 0, .38, 0, .03); box(g, .5, .68, .13, '#f0e8d0', .035, .38, 0, .01); if (o.words) words(g, o.words, .42, .4, 0, .44, .085, {fg: '#ffe8a8', bg: '#3a2410'}); return {small: true}; },
  present(g, o) { const r = o.color === 'yellow' ? 'red' : 'yellow'; box(g, .6, .5, .6, o.color, 0, .25, 0); box(g, .62, .52, .12, r, 0, .25, 0, .01); box(g, .12, .52, .62, r, 0, .25, 0, .01); for (const s of [-1, 1]) box(g, .24, .12, .1, r, s * .12, .56, 0, .04).rotation.z = -s * .4; return {small: true, top: .5}; },
  button(g, o) { box(g, .7, .7, .5, '#5a606c', 0, .35, 0, .05); tube(g, .28, .3, .08, metal('#c8ccd4'), 0, .73, 0); g.cap = tube(g, .22, .22, .14, glow(o.color, o.glow ? .6 : .3), 0, .81, 0); if (o.words) words(g, o.words, .58, .26, 0, .36, .255, {fg: '#ffffff', bg: '#23262e'}); g.act = k => { g.cap.position.y = .81 - .08 * k; }; return {light: o.glow}; },
  lamp(g, o) { tube(g, .16, .2, .05, '#3a2c24', 0, .03, 0); box(g, .05, 1.1, .05, '#3a2c24', 0, .58, 0, .01); tube(g, .17, .28, .34, glow('#ffd48a', 1.4), 0, 1.24, 0); return {light: '#ffbf70', at: 1.25}; },
  lantern(g, o) { box(g, .34, .06, .34, '#2c2a30', 0, .03, 0); box(g, .24, .34, .24, glow('#ffb84a', 2.4), 0, .23, 0, .03); box(g, .34, .08, .34, '#2c2a30', 0, .44, 0); solid(g, new T.TorusGeometry(.1, .02, 6, 16), '#2c2a30', 0, .55, 0); return {small: true, light: '#ffae4a', at: .3}; },
  table(g, o) { box(g, 1.7, .1, .9, o.color === 'brown' ? '#8a5a34' : o.color, 0, .72, 0); for (const [x, z] of [[-1, 1], [1, 1], [-1, -1], [1, -1]]) box(g, .1, .7, .1, '#5a3820', x * .74, .35, z * .36); return {top: .77}; },
  chair(g, o) { box(g, .56, .09, .54, o.color, 0, .46, 0); box(g, .56, .72, .08, o.color, 0, .86, -.24); for (const [x, z] of [[-1, 1], [1, 1], [-1, -1], [1, -1]]) box(g, .07, .44, .07, '#54381f', x * .22, .22, z * .2); return {top: .5}; },
  bed(g, o) { box(g, 1.3, .3, 2, '#6b4526', 0, .2, 0); box(g, 1.22, .22, 1.9, '#f4f0e6', 0, .42, 0, .07); box(g, 1.28, .16, 1.3, o.color, 0, .5, .32, .06); box(g, .8, .16, .4, '#ffffff', 0, .56, -.7, .07); box(g, 1.34, .9, .12, '#5a3820', 0, .5, -1.02); return {top: .56}; },
  sofa(g, o) { box(g, 2, .42, .8, o.color, 0, .28, 0, .12); box(g, 2, .72, .26, o.color, 0, .74, -.32, .12); for (const s of [-1, 1]) box(g, .28, .62, .84, o.color, s * .98, .4, 0, .1); return {top: .5}; },
  tree(g, o) { tube(g, .15, .22, 1.7, '#6b4326', 0, .85, 0, 8); const c = o.color === 'brown' || o.color === 'green' ? ['#3f9148', '#4aa053', '#378141'] : [o.color, o.color, o.color]; [[0, 2.35, 0, .85], [-.6, 1.95, .1, .58], [.62, 2, -.1, .6], [.1, 1.85, .5, .5], [.15, 2.95, 0, .5]].forEach(([x, y, z, r], i) => ball(g, r, c[i % 3], x, y, z)); return {big: true}; },
  pine(g, o) { box(g, .28, .7, .28, '#5b3a22', 0, .35, 0); [1.6, 1.28, .94, .56].forEach((w, i) => { box(g, w, .5, w, i % 2 ? '#2c7a4a' : '#256b40', 0, .85 + i * .5, 0, .06); box(g, w * .92, .09, w * .92, '#f4f8ff', 0, 1.11 + i * .5, 0, .04); }); return {big: true}; },
  christmas_tree(g, o) { box(g, .26, .5, .26, '#5b3a22', 0, .25, 0); const L = []; [1.35, 1.08, .8, .48].forEach((w, i) => { box(g, w, .42, w, i % 2 ? '#2c7a4a' : '#256b40', 0, .62 + i * .42, 0, .06); for (let k = 0; k < 5; k++) L.push(box(g, .1, .1, .1, glow(['red', 'yellow', 'blue', 'pink'][(i + k) % 4], 1.5), -w * .42 + k * w * .21, .5 + i * .42 + (k % 2) * .16, w * .51, .03)); }); box(g, .24, .24, .1, glow('gold', 2.5), 0, 2.36, 0, .04).rotation.z = .78; g.tick = t => L.forEach((l, i) => { l.material.emissiveIntensity = (Math.floor(t * 2.5) + i) % 3 ? 1.7 : .2; }); return {light: '#ffd090', at: 1.2}; },
  campfire(g, o) { for (let i = 0; i < 4; i++) { const l = box(g, .12, .12, .9, '#5a3820', 0, .1 + i * .015, 0, .04); l.rotation.y = i * .79; } flames(g, 0, .32, 0, 1); return {light: '#ff8a3a', at: .7, fire: true}; },
  fireplace(g, o) { box(g, 1.8, 1.5, .5, '#9a5a48', 0, .75, 0); for (let i = 0; i < 16; i++) box(g, .4, .14, .04, '#b06a55', -.65 + (i % 4) * .43, .26 + (i >> 2) * .36, .25, .02); box(g, 1.02, .95, .06, '#0c0605', 0, .5, .26); box(g, 2.05, .14, .7, '#5a3520', 0, 1.56, .05); flames(g, 0, .34, .32, 1); box(g, .8, .13, .16, '#4a2a16', 0, .1, .34); return {wall: true, light: '#ff8a3a', at: .7, fire: true, forward: 1.1}; },
  car(g, o) { box(g, 1.5, .5, 2.9, o.color, 0, .5, 0, .14); box(g, 1.3, .5, 1.5, '#a8d0e8', 0, .95, -.15, .16); box(g, 1.26, .08, 1.36, o.color, 0, 1.2, -.15, .04); for (const [x, z] of [[-1, 1], [1, 1], [-1, -1], [1, -1]]) { const w = tube(g, .29, .29, .24, '#1a1a20', x * .72, .29, z * .92); w.rotation.z = Math.PI / 2; } for (const s of [-1, 1]) box(g, .3, .16, .06, glow('#fff0c0', 3), s * .5, .55, 1.45); g.rotation.y = .5; return {big: true, light: '#fff0c0', at: .6}; },
  clock(g, o) { const c = tube(g, .56, .56, .1, o.color === 'brown' ? '#c8842c' : o.color, 0, 0, 0, 34); c.rotation.x = Math.PI / 2; const f = tube(g, .48, .48, .11, '#f4e8cc', 0, 0, .01, 34); f.rotation.x = Math.PI / 2; for (let i = 0; i < 12; i++) box(g, .04, .08, .02, '#2a1a14', Math.sin(i * Math.PI / 6) * .41, Math.cos(i * Math.PI / 6) * .41, .07, .005).rotation.z = -i * Math.PI / 6; const a = new T.Group(), b = new T.Group(); a.position.z = b.position.z = .085; box(a, .05, .28, .02, '#1a1418', 0, .13, 0, .01); box(b, .035, .4, .02, '#c02a20', 0, .18, .012, .01); g.add(a, b); g.tick = t => { b.rotation.z = -Math.floor(t * 2) * .105; }; return {wall: 1.9}; },
  trophy(g, o) { const m = glow('gold', .3); box(g, .4, .14, .4, '#3a2418', 0, .07, 0); box(g, .1, .2, .1, m, 0, .24, 0); tube(g, .26, .12, .36, m, 0, .5, 0); for (const s of [-1, 1]) solid(g, new T.TorusGeometry(.11, .03, 6, 16), m, s * .28, .52, 0); return {small: true}; },
  crown(g, o) { const h = new T.Group(); h.position.y = -.4; h.scale.setScalar(.9); g.add(h); hat(h, 'crown', mat('gold'), .6); return {small: true}; },
  egg(g, o) { const e = ball(g, .24, o.glow ? glow(o.color, .5) : o.color, 0, .32, 0); e.scale.y = 1.32; return {small: true}; },
  cake(g, o) { box(g, .7, .3, .56, '#f6e6d8', 0, .15, 0, .05); box(g, .73, .1, .59, o.color, 0, .31, 0, .04); flames(g, -.2, .56, 0, .16); flames(g, 0, .56, 0, .16); flames(g, .2, .56, 0, .16); for (const x of [-.2, 0, .2]) box(g, .04, .16, .04, '#ffffff', x, .43, 0, .01); return {small: true, light: '#ffb84a', at: .6}; },
  food(g, o) { box(g, .52, .13, .5, '#c98a44', 0, .07, 0, .05); box(g, .56, .06, .54, '#4a9a3a', 0, .16, 0, .02); box(g, .52, .1, .5, '#5a3018', 0, .23, 0, .03); box(g, .56, .04, .54, '#f0b830', 0, .3, 0, .01); box(g, .54, .2, .52, '#d89a50', 0, .4, 0, .09); return {small: true}; },
  sword(g, o) { const m = o.glow ? glow(o.color, 1.6) : metal('#c8d4e0'); box(g, .1, .84, .04, m, 0, .72, 0, .02); box(g, .36, .07, .09, 'gold', 0, .29, 0, .02); box(g, .07, .24, .07, '#5a3018', 0, .14, 0, .02); return {small: true}; },
  portal(g, o) { const r = solid(g, new T.TorusGeometry(.95, .12, 10, 40), glow(o.color, .9), 0, 1.15, 0); r.scale.y = 1.12; const S = []; for (let i = 0; i < 4; i++) { const s = solid(g, new T.RingGeometry(.12 + i * .2, .24 + i * .2, 30, 1, i, 4.6), mat(o.color, {emissive: color(o.color), emissiveIntensity: 1 - i * .12, side: T.DoubleSide}), 0, 1.15, -.02 * i); s.castShadow = false; S.push(s); } g.tick = t => S.forEach((s, i) => { s.rotation.z = t * (2.6 - i * .5); }); return {light: o.color, at: 1.1, wall: true, forward: .5}; },
  gravestone(g, o) { box(g, .9, .16, .5, '#5a6068', 0, .08, 0); box(g, .76, 1, .2, '#7c828c', 0, .62, 0, .1); words(g, o.words || 'RIP', .58, .42, 0, .74, .106, {fg: '#23262c', bg: '#7c828c'}); return {}; },
  box(g, o) { box(g, .8, .66, .8, o.color === 'brown' ? '#b8874e' : o.color, 0, .33, 0); box(g, .14, .67, .81, '#d8b888', 0, .33, 0, .01); if (o.words) words(g, o.words, .62, .3, 0, .32, .415, {fg: '#3a1a0c', bg: '#f0dcb4'}); return {top: .66}; },
  mirror(g, o) { box(g, 1.1, 1.9, .08, 'gold', 0, 1.1, -.02, .06); box(g, .94, 1.74, .05, mat('#9ab8cc', {roughness: .1, metalness: .4}), 0, 1.1, .02, .03); g.window = [0, 1.1, .1, .9, 1.7]; return {wall: true}; },
  window(g, o) { box(g, 1.7, 1.7, .06, glow(o.color === 'brown' ? '#28407c' : o.color, .5), 0, 0, -.02, .01); g.window = [0, 0, .06, 1.5, 1.5]; for (const s of [-1, 0, 1]) { box(g, .08, 1.74, .1, '#f0e4cc', s * .84, 0, .16); box(g, 1.76, .08, .1, '#f0e4cc', 0, s * .84, .16); } if (o.words !== '-') { for (const s of [-1, 1]) for (let i = 0; i < 4; i++) box(g, .13, 2.3, .13, o.curtain || '#c8503c', s * (.92 + i * .11), -.12, .2 + (i % 2) * .05, .05); box(g, 2.9, .07, .07, '#8a5a2c', 0, 1.08, .24, .03); } return {wall: 1.8}; },
  ship(g, o) { for (let i = 0; i < 6; i++) box(g, 3.6 - (5 - i) * .22, .3, 1 - (5 - i) * .06, i % 2 ? '#7a5232' : '#6b4628', 0, .2 + i * .28, 0); box(g, .16, 2.8, .16, '#5a3820', 0, 3, 0); box(g, 1.7, 1.4, .06, '#e8dfc8', 0, 3.4, .1); return {big: true}; },
  rocket(g, o) { tube(g, .42, .5, 2, '#f0f0ec', 0, 1.6, 0); cone(g, .42, .8, o.color, 0, 3, 0, 20); for (let i = 0; i < 3; i++) { const f = new T.Group(); f.rotation.y = i * 2.09 + .5; box(f, .08, .8, .5, o.color, 0, .7, .6); g.add(f); } const w = tube(g, .2, .2, .06, glow('#8ad8ff', .8), 0, 2.1, .44); w.rotation.x = Math.PI / 2; const f = new T.Group(); g.add(f); flames(f, 0, .1, 0, 1.1); f.visible = false; g.act = k => { f.visible = k > 0; g.children.forEach(c => { c.y0 ??= c.position.y; c.position.y = c.y0 + k * k * 3; }); }; return {big: true}; },
  ladder(g, o) { for (const s of [-1, 1]) box(g, .09, 2.8, .09, '#9a6a38', s * .3, 1.4, 0); for (let i = 0; i < 8; i++) box(g, .6, .07, .07, '#b07e48', 0, .25 + i * .34, 0); g.rotation.x = -.12; return {}; },
  potion(g, o) { ball(g, .25, glow(o.color, .45), 0, .26, 0); tube(g, .08, .1, .22, mat('#d8f0ff', {transparent: true, opacity: .6}), 0, .56, 0); box(g, .13, .1, .13, '#8a5a30', 0, .7, 0); return {small: true, light: o.color, at: .4}; },
  ball(g, o) { ball(g, .3, o.color, 0, .3, 0); const b = solid(g, new T.TorusGeometry(.3, .025, 6, 30), '#f4f4f0', 0, .3, 0); b.rotation.y = .6; return {small: true}; },
  fence(g, o) { for (let i = 0; i < 5; i++) box(g, .12, .9, .12, '#9a6a3a', -1.2 + i * .6, .45, 0); for (const y of [.35, .68]) box(g, 2.7, .1, .07, '#b07e48', 0, y, 0); return {}; },
  house(g, o) { box(g, 2.4, 1.8, 1.8, o.color === 'brown' ? '#b88a5a' : o.color, 0, .9, 0); for (let i = 0; i < 5; i++) box(g, 2.9 - i * .56, .26, 2.1, '#8a3a2c', 0, 1.9 + i * .24, 0); box(g, .56, 1.1, .06, '#5a3018', 0, .55, .91); for (const s of [-1, 1]) { box(g, .5, .5, .06, glow('#ffd070', 1.6), s * .78, 1, .91); box(g, .5, .05, .08, '#f0e4cc', s * .78, 1, .92, .01); } return {big: true, light: '#ffc060', at: 1, forward: 1.5}; },
  bomb(g, o) { ball(g, .3, '#1c1c24', 0, .32, 0); box(g, .12, .12, .12, '#4a4a54', 0, .64, 0); const f = ball(g, .06, glow('orange', 5), .1, .8, 0); g.tick = t => f.scale.setScalar(1 + .6 * Math.abs(Math.sin(t * 19))); return {small: true, light: '#ff9a40', at: .8}; },
  skull(g, o) { box(g, .44, .4, .42, '#ece6d4', 0, .32, 0, .12); box(g, .3, .14, .3, '#ece6d4', 0, .1, .03, .03); for (const s of [-1, 1]) box(g, .12, .13, .04, o.glow ? glow('red', 1.7) : mat('#14141a'), s * .1, .33, .2, .03); return {small: true}; },
  footprints(g, o) { for (let i = 0; i < 8; i++) { const f = box(g, .15, .02, .28, mat(o.color, {transparent: true, opacity: .85}), (i % 2 ? .14 : -.14), .012, 1.1 - i * .42, .01); f.castShadow = false; } return {flat: true}; },
  eyes(g, o) { const E = []; for (const s of [-1, 1]) E.push(box(g, .15, .1, .04, glow(o.color, 1.8), s * .16, 1.5, 0, .04)); g.tick = t => E.forEach(e => { e.scale.y = (t * .45) % 1 > .93 ? .1 : 1; }); return {light: o.color, at: 1.5}; },
  cage(g, o) { const m = metal('#8a909c'); for (const y of [.05, 1.95]) box(g, 1.5, .1, 1.5, m, 0, y, 0); for (let i = 0; i < 6; i++) for (const z of [-.7, .7]) box(g, .05, 1.9, .05, m, -.7 + i * .28, 1, z, .01); return {hollow: true}; },
  pumpkin(g, o) { const m = mat('orange'); for (const x of [-.18, 0, .18]) { const b = ball(g, .28, m, x, .28, 0); b.scale.y = .95; } box(g, .08, .16, .08, '#4a6a2a', 0, .6, 0); for (const s of [-1, 1]) box(g, .1, .1, .04, glow('#ffb020', 1.7), s * .13, .36, .27, .01); box(g, .32, .07, .04, glow('#ffb020', 1.7), 0, .2, .28, .01); return {small: true, light: '#ffa030', at: .3}; },
  stairs(g, o) { for (let i = 0; i < 8; i++) box(g, 1.5, .2 + i * .24, .32, i % 2 ? '#7a7f8c' : '#6c707e', 0, (.2 + i * .24) / 2, -i * .32); return {big: true}; },
  lever(g, o) { box(g, .4, .7, .3, '#5a606c', 0, .35, 0, .04); const a = new T.Group(); a.position.set(0, .7, 0); box(a, .07, .5, .07, '#c8ccd4', 0, .25, 0, .02); ball(a, .09, glow(o.color, .8), 0, .54, 0); a.rotation.z = .7; g.add(a); g.act = k => { a.rotation.z = .7 - 1.4 * k; }; return {}; },
  fridge(g, o) { const m = mat(o.color === 'brown' ? '#7fcfb0' : o.color), i = metal('#e4e8ec'); box(g, .98, 2, .8, m, 0, 1.02, 0, .1); g.behind = box(g, .84, 1.12, .03, glow('#e8faff', .9), 0, .72, .4, .02); for (const y of [.5, .85]) box(g, .8, .03, .06, '#c8dce4', 0, y, .42, .01); box(g, .2, .16, .05, 'red', -.2, .6, .44, .04); box(g, .16, .22, .05, 'yellow', .16, .98, .44, .04); box(g, .98, .62, .06, m, 0, 1.68, .42, .05); box(g, .05, .34, .07, i, .36, 1.62, .48, .02); const d = new T.Group(); d.position.set(-.49, 0, .42); g.add(d); box(d, .98, 1.28, .06, m, .49, .7, 0, .05); box(d, .05, .5, .07, i, .85, .95, .06, .02); box(d, .16, .18, .02, '#fff4c0', .42, 1.05, .04, .005); box(d, .12, .12, .03, 'red', .58, .8, .04, .03).rotation.z = .78; g.act = k => { d.rotation.y = -1.9 * k; }; return {focus: 1}; },
  bathtub(g, o) { const w = mat('#f6f8fa', {roughness: .35}); box(g, 2, .62, 1, w, 0, .42, 0, .2); box(g, 2.12, .1, 1.1, w, 0, .74, 0, .05); for (const [x, z] of [[-1, 1], [1, 1], [-1, -1], [1, -1]]) ball(g, .1, 'gold', x * .75, .1, z * .36); for (let i = 0; i < 26; i++) ball(g, .1 + rnd(i) * .1, mat('#ffffff', {roughness: .3}), -.82 + rnd(i + 5) * 1.64, .8, -.36 + rnd(i + 9) * .72); box(g, .2, .16, .24, 'yellow', .55, .98, .2, .07); ball(g, .1, 'yellow', .55, 1.12, .28); box(g, .1, .04, .08, 'orange', .55, 1.1, .39, .01); return {top: .62}; },
  suitcase(g, o) { box(g, .86, .64, .32, o.color, 0, .38, 0, .07); for (const x of [-.26, .26]) box(g, .07, .66, .34, '#f0d8a8', x, .38, 0, .02); box(g, .26, .05, .07, '#3a2418', 0, .76, 0, .02); for (const s of [-1, 1]) box(g, .05, .1, .06, '#3a2418', s * .12, .72, 0, .01); if (o.words) words(g, o.words, .4, .26, 0, .4, .168, {fg: '#ffffff', bg: '#2a6ab0'}); return {small: true, top: .72}; },
  calendar(g, o) { box(g, .92, 1.06, .05, '#fbf7ec', 0, 0, 0, .02); box(g, .94, .24, .07, 'red', 0, .44, .005, .02); for (const s of [-1, 1]) box(g, .05, .14, .09, '#4a4a54', s * .24, .55, .01, .01); words(g, o.words || '1', .8, .66, 0, -.08, .03, {fg: '#c02018', bg: '#fbf7ec'}); return {wall: 1.75}; },
  microphone(g, o) { tube(g, .2, .22, .04, '#1a1a20', 0, .02, 0); tube(g, .025, .025, 1.14, metal('#8a909c'), 0, .58, 0); const h = tube(g, .05, .035, .22, '#1a1a20', 0, 1.2, .05); h.rotation.x = .5; ball(g, .085, metal('#5a5e68'), 0, 1.32, .11); return {}; },
  monument(g, o) { const m = mat('#9a9ea4', {roughness: .95}); box(g, 2, .28, 1.1, '#84888e', 0, .14, 0, .04); box(g, 1.6, 2.7, .5, m, 0, 1.6, 0, .16); tube(g, .8, .8, .5, m, 0, 2.9, 0, 30).rotation.x = Math.PI / 2; words(g, o.words || '?', 1.36, 1.5, 0, 2.1, .256, {fg: '#33363c', bg: '#9a9ea4'}); return {tallish: true}; },
  bench(g, o) { for (let i = 0; i < 3; i++) box(g, 1.8, .06, .15, '#a06a3a', 0, .48, -.16 + i * .17, .02); for (let i = 0; i < 2; i++) box(g, 1.8, .15, .05, '#a06a3a', 0, .74 + i * .2, -.27, .02); for (const s of [-1, 1]) { box(g, .07, .5, .44, '#2a2e36', s * .76, .24, 0, .02); box(g, .06, .54, .05, '#2a2e36', s * .76, .72, -.31, .01); } return {top: .51}; },
  flowers(g, o) { for (let i = 0; i < 7; i++) { const x = (rnd(i) - .5) * .4, y = .44 + rnd(i + 3) * .22, z = (rnd(i + 6) - .5) * .3; box(g, .025, y, .025, '#3f8a3f', x * .5, y / 2, z * .5, .005).rotation.z = -x * .6; for (let k = 0; k < 5; k++) ball(g, .05, i % 2 ? o.color : 'pink', x + .06 * Math.cos(k * 1.26), y + .06 * Math.sin(k * 1.26), z); ball(g, .045, '#ffd84a', x, y, z + .035); } box(g, .26, .3, .22, '#f0e0c0', 0, .15, 0, .05); return {small: true}; },
  plant(g, o) { tube(g, .24, .17, .34, o.color === 'brown' ? '#c86a3a' : o.color, 0, .17, 0); for (let i = 0; i < 9; i++) { const l = ball(g, .15, i % 2 ? '#3f9a4a' : '#57b45c', 0, 0, 0), a = i * 2.4; l.scale.set(.5, 1.9, .3); l.position.set(Math.cos(a) * .15, .58 + rnd(i) * .2, Math.sin(a) * .15); l.rotation.set(Math.sin(a) * .5, 0, -Math.cos(a) * .5); } return {small: true}; },
  balloons(g, o) { const P = []; [o.color, 'yellow', 'blue', 'pink', 'red'].forEach((c, i) => { const q = new T.Group(); g.add(q); q.position.set((i - 2) * .26, 1.55 + (i % 2) * .32, -(i % 3) * .1); ball(q, .22, mat(c, {roughness: .25}), 0, 0, 0).scale.y = 1.18; const l = box(q, .01, 1.3, .01, '#f0f0f0', -(i - 2) * .11, -.86, 0, .002); l.rotation.z = -(i - 2) * .17; P.push(q); }); g.tick = t => P.forEach((q, i) => { q.rotation.z = .07 * Math.sin(t * 1.7 + i); }); return {}; },
  blanket(g, o) { const m = mat(o.color === 'brown' ? 'red' : o.color, {roughness: .95}); box(g, 1.1, .1, .8, m, 0, .06, 0, .05); box(g, .95, .1, .66, m, .04, .15, .02, .05); box(g, .8, .1, .5, m, -.03, .24, 0, .05); for (const x of [-.42, 0, .42]) box(g, .07, .105, .81, '#f6ecd8', x, .062, 0, .01); return {small: true}; },
  shelf(g, o) { box(g, 1.9, 2.3, .06, '#4a2c18', 0, 1.15, -.2, .02); for (const s of [-1, 1]) box(g, .08, 2.3, .44, '#6a4226', s * .95, 1.15, 0, .02); for (let y = 0; y < 4; y++) box(g, 1.9, .07, .44, '#7a4e2c', 0, .1 + y * .72, 0, .02); for (let y = 0; y < 3; y++) for (let i = 0; i < 4; i++) { const x = -.66 + i * .44, c = ['#ffd060', '#70d0ff', '#ff90b8', '#90f0a0'][(i + y) % 4], b = .14 + y * .72; tube(g, .14, .14, .36, new T.MeshStandardMaterial({color: '#dff0ff', transparent: true, opacity: .35, roughness: .1}), x, b + .2, .02); ball(g, .085, glow(c, 1.8), x, b + .17, .02); tube(g, .12, .12, .06, '#b08040', x, b + .41, .02); } if (o.words) words(g, o.words, 1.3, .3, 0, 2.44, .1, {fg: '#3a2010', bg: '#f0dcae'}); return {tallish: true}; },
  bus_stop(g, o) { box(g, .1, 2.5, .1, '#3a4454', 0, 1.25, -.08, .02); box(g, .9, .62, .08, o.color === 'brown' ? 'blue' : o.color, 0, 2.3, 0, .05); words(g, o.words || 'BUS', .78, .48, 0, 2.3, .046, {fg: '#ffffff', bg: '#1f5fae'}); box(g, .5, .7, .05, '#f4f0e4', 0, 1.35, .06, .02); for (let i = 0; i < 5; i++) box(g, .36, .03, .02, '#8a8f98', 0, 1.58 - i * .11, .09, .005); tube(g, .24, .28, .08, '#5a6474', 0, .04, 0); return {}; },
  bicycle(g, o) { const m = mat(o.color === 'brown' ? 'red' : o.color, {roughness: .35}), bar = (x1, y1, x2, y2, r = .035) => { const l = Math.hypot(x2 - x1, y2 - y1), b = tube(g, r, r, l, m, (x1 + x2) / 2, (y1 + y2) / 2, 0); b.rotation.z = Math.atan2(y2 - y1, x2 - x1) - Math.PI / 2; }; for (const x of [-.62, .62]) { solid(g, new T.TorusGeometry(.36, .045, 10, 32), '#22242c', x, .4, 0); for (let i = 0; i < 4; i++) { const k = box(g, .69, .012, .012, '#c8ccd4', x, .4, 0, .002); k.rotation.z = i * .785; } } bar(-.62, .4, -.22, .95); bar(-.62, .4, 0, .4); bar(0, .4, -.22, .95); bar(0, .4, .46, .92); bar(-.2, .88, .46, .92); bar(.62, .4, .42, 1.16); box(g, .34, .08, .18, '#22242c', -.24, 1, 0, .04); box(g, .06, .05, .56, '#22242c', .42, 1.18, 0, .02); return {}; },
  bucket(g, o) { tube(g, .27, .2, .42, o.color === 'brown' ? 'blue' : o.color, 0, .21, 0); tube(g, .24, .24, .02, mat('#a8dcf4', {roughness: .1}), 0, .42, 0); for (let i = 0; i < 6; i++) ball(g, .07, '#ffffff', Math.cos(i) * .14, .44, Math.sin(i) * .14); box(g, .04, 1.3, .04, '#a87844', .34, .66, .1, .01).rotation.z = -.22; return {small: true}; },
  fire(g, o) { for (const [x, z, k] of [[-.55, 0, 1.5], [0, -.2, 2.5], [.6, .05, 1.8], [.15, .3, 1.1]]) flames(g, x, .19 * k, z, k); return {light: '#ff7a2a', at: .9, fire: true}; },
  hospital_bed(g, o) { const i = metal('#c8d0d8'); box(g, 1.3, .12, 2.1, i, 0, .42, 0, .03); box(g, 1.24, .22, 2, '#fbfcff', 0, .58, 0, .08); box(g, 1.28, .14, 1.3, o.color === 'brown' ? '#8accd8' : o.color, 0, .68, .36, .06); box(g, .8, .16, .4, '#ffffff', 0, .74, -.72, .07); for (const z of [-1.04, 1.04]) { box(g, 1.32, .5, .06, '#eef2f6', 0, .7 + (z < 0 ? .2 : 0), z, .06); } for (const s of [-1, 1]) { box(g, .04, .05, 1.1, i, s * .68, .92, -.2, .02); for (const z of [-.7, .3]) box(g, .04, .4, .04, i, s * .68, .74, z, .01); for (const z of [-.8, .8]) tube(g, .1, .1, .06, '#2a2e36', s * .5, .1, z).rotation.z = Math.PI / 2; } return {top: .72}; },
  camera(g, o) { box(g, .5, .28, .28, '#e4e6ea', 0, 0, .3, .05); box(g, .16, .16, .08, '#14141c', -.1, 0, .47, .04); ball(g, .035, glow('red', 5), .15, .06, .45); box(g, .08, .08, .3, '#80858f', 0, .1, .08); g.tick = t => { g.rotation.y = .5 * Math.sin(t * 1.4); }; return {wall: 2.2}; },
};

function screen(g, o, w, h, x, y, z) {
  if (o.words && !o.shows) return words(g, o.words, w, h, x, y, z, {fg: '#d8fff0', bg: '#0c3a34', light: .9});
  const s = box(g, w, h, .015, glow(o.shows ? '#1c4a4a' : o.glow || !o.words ? '#58d8c0' : '#58d8c0', o.shows ? .7 : 1.1), x, y, z - .004, .005);
  if (o.shows) g.window = [x, y, z + .03, w * .94, h * .94];
  return s;
}

export function flames(g, x, y, z, s) {
  const F = [];
  for (let i = 0; i < (s < .5 ? 1 : 7); i++) { const f = box(g, .16 * s * (s < .5 ? 1.6 : 1), .42 * s, .13 * s * (s < .5 ? 1.6 : 1), glow(i % 2 ? '#ff5a08' : '#ffa818', 1.5), x + (s < .5 ? 0 : (i - 3) * .1 * s), y, z + (rnd(i) - .5) * .12 * s, .05 * s); f.castShadow = false; F.push(f); }
  (g.fires ??= []).push(t => F.forEach((f, i) => { f.scale.y = .75 + .5 * Math.sin(t * 13 + i * 2.1) ** 2; f.rotation.z = .12 * Math.sin(t * 9 + i); }));
}

export function thing(o) {
  const g = new T.Group();
  const info = THINGS[o.kind](g, o) || {};
  g.info = info;
  const box3 = new T.Box3().setFromObject(g);
  g.tall = box3.max.y; g.wide = box3.max.x - box3.min.x;
  return g;
}
