// People: wide toy-like bodies with faces, clothes and hair drawn here. Faces are small pictures, so that they can smile, cry, blink and talk.
import * as T from './lib/three.js';
import {COLORS, box, solid, mat, rnd} from './kit.js';

const SKINS = {light: '#f2c49c', tan: '#d9a071', brown: '#a56a42', dark: '#6f452c'};
export const HAIR = {black: '#26222c', brown: '#553019', blond: '#e8b03c', red: '#b8481e', white: '#e6e4e0', gray: '#9a9aa2', blue: '#3a62c8', pink: '#e06a9e', green: '#3f9e58'};
const shade = (c, k) => '#' + new T.Color(COLORS[c] || c).multiplyScalar(k).getHexString();
const PALE = '#f6efe0';

function picture(w, h, draw) {
  const k = document.createElement('canvas');
  k.width = w; k.height = h; draw(k.getContext('2d'), w, h);
  const t = new T.CanvasTexture(k);
  t.colorSpace = T.SRGBColorSpace; t.anisotropy = 4;
  return t;
}

// ------------------------------------------------------------------ faces
// brows: [inner end up, height]; eyes: open | wide | arc (closed, laughing) | shut; mouth
const LOOKS = {
  neutral: {brow: [0, 0], eyes: 'open', mouth: 'flat'}, happy: {brow: [.1, 4], eyes: 'open', mouth: 'smile', blush: 1}, laughing: {brow: [.1, 8], eyes: 'arc', mouth: 'laugh', blush: 1},
  loving: {brow: [.15, 4], eyes: 'arc', mouth: 'smile', blush: 1}, sad: {brow: [.5, 4], eyes: 'open', mouth: 'frown'}, crying: {brow: [.6, 6], eyes: 'open', mouth: 'wobble', tears: 1},
  scared: {brow: [.5, 14], eyes: 'wide', mouth: 'teeth'}, surprised: {brow: [.1, 16], eyes: 'wide', mouth: 'o'}, angry: {brow: [-.55, -6], eyes: 'open', mouth: 'frown'},
  evil: {brow: [-.6, -6], eyes: 'open', mouth: 'grin'}, asleep: {brow: [.05, 0], eyes: 'shut', mouth: 'small'}};

function drawFace(g, look, blink, talk, drip, o) {
  const L = LOOKS[look] || LOOKS.neutral, dark = '#231a1c', brow = o.brow, ex = 58, ey = 118;
  g.lineCap = g.lineJoin = 'round';
  if (L.blush || o.rosy) { g.fillStyle = o.deep ? 'rgba(200,60,40,.35)' : 'rgba(240,90,80,.5)'; for (const s of [-1, 1]) { g.beginPath(); g.ellipse(128 + s * 92, 158, 17, 14, 0, 0, 7); g.fill(); } }
  const eyes = blink && L.eyes !== 'arc' ? 'shut' : L.eyes;
  for (const s of [-1, 1]) {
    const x = 128 + s * ex;
    g.strokeStyle = g.fillStyle = dark; g.lineWidth = 7;
    if (eyes === 'arc') { g.beginPath(); g.arc(x, ey + 10, 17, Math.PI * 1.12, Math.PI * 1.88); g.stroke(); }
    else if (eyes === 'shut') { g.beginPath(); g.arc(x, ey - 10, 17, Math.PI * .15, Math.PI * .85); g.stroke(); }
    else if (eyes === 'wide') { g.fillStyle = '#ffffff'; g.beginPath(); g.ellipse(x, ey, 25, 28, 0, 0, 7); g.fill(); g.lineWidth = 4; g.stroke(); g.fillStyle = dark; g.beginPath(); g.arc(x, ey + 2, 10, 0, 7); g.fill(); g.fillStyle = '#fff'; g.beginPath(); g.arc(x + 4, ey - 3, 3.5, 0, 7); g.fill(); }
    else { g.beginPath(); g.ellipse(x, ey, 12.5, 18, 0, 0, 7); g.fill(); g.fillStyle = '#ffffff'; g.beginPath(); g.arc(x + 4, ey - 7, 5, 0, 7); g.fill(); g.beginPath(); g.arc(x - 4, ey + 7, 2.4, 0, 7); g.fill(); }
    g.strokeStyle = brow; g.lineWidth = 8;
    const by = ey - 36 - L.brow[1], tilt = L.brow[0] * 15;  // the inner end goes up for worry, down for anger
    g.beginPath(); g.moveTo(x - s * 17, by - tilt); g.quadraticCurveTo(x, by - 5, x + s * 19, by + tilt); g.stroke();
    if (L.tears) { g.fillStyle = 'rgba(120,200,255,.92)'; const y = ey + 24; g.beginPath(); g.roundRect(x - 7, y, 14, 48 + drip * 9, 7); g.fill(); g.beginPath(); g.arc(x, y + 60 + drip * 12, 9, 0, 7); g.fill(); g.fillStyle = '#fff'; g.beginPath(); g.arc(x - 3, y + 57 + drip * 12, 3, 0, 7); g.fill(); }
  }
  const my = o.moustache ? 196 : 180, mouth = talk ? 'talk' : L.mouth;
  g.strokeStyle = '#4a1f1c'; g.lineWidth = 6.5; g.fillStyle = '#6a1c20';
  const curve = (w, d) => { g.beginPath(); g.moveTo(128 - w, my - d * .4); g.quadraticCurveTo(128, my + d, 128 + w, my - d * .4); g.stroke(); };
  if (mouth === 'flat') curve(14, 5); if (mouth === 'small') curve(9, 4); if (mouth === 'smile') curve(24, 17); if (mouth === 'frown') curve(19, -15);
  if (mouth === 'wobble') { g.beginPath(); g.moveTo(104, my + 4); g.bezierCurveTo(114, my - 14, 120, my + 6, 128, my - 6); g.bezierCurveTo(136, my - 14, 142, my + 6, 152, my + 4); g.stroke(); }
  if (mouth === 'laugh') { g.beginPath(); g.moveTo(100, my - 12); g.lineTo(156, my - 12); g.quadraticCurveTo(152, my + 24, 128, my + 25); g.quadraticCurveTo(104, my + 24, 100, my - 12); g.fill(); g.fillStyle = '#f08a88'; g.beginPath(); g.ellipse(128, my + 15, 15, 8, 0, 0, 7); g.fill(); }
  if (mouth === 'o') { g.beginPath(); g.ellipse(128, my, 10, 14, 0, 0, 7); g.fill(); }
  if (mouth === 'teeth') { g.fillStyle = '#fff'; g.beginPath(); g.roundRect(104, my - 11, 48, 22, 8); g.fill(); g.lineWidth = 4; g.stroke(); g.beginPath(); for (const x of [116, 128, 140]) { g.moveTo(x, my - 10); g.lineTo(x, my + 10); } g.moveTo(106, my); g.lineTo(150, my); g.lineWidth = 2.5; g.stroke(); }
  if (mouth === 'grin') { g.fillStyle = '#fff'; g.beginPath(); g.moveTo(88, my - 14); g.quadraticCurveTo(128, my + 34, 168, my - 14); g.quadraticCurveTo(128, my + 6, 88, my - 14); g.fill(); g.lineWidth = 4; g.stroke(); }
  if (mouth === 'talk') { const up = ['', 6, 11, 17][talk]; g.beginPath(); g.ellipse(128, my, 15 + talk, up, 0, 0, 7); g.fill(); if (talk > 1) { g.fillStyle = '#f08a88'; g.beginPath(); g.ellipse(128, my + up * .5, 9, up * .35, 0, 0, 7); g.fill(); } }
  if (o.moustache) { g.fillStyle = brow; for (const s of [-1, 1]) { g.beginPath(); g.moveTo(128, my - 34); g.bezierCurveTo(128 + s * 20, my - 44, 128 + s * 44, my - 30, 128 + s * 54, my - 10); g.bezierCurveTo(128 + s * 34, my - 14, 128 + s * 16, my - 10, 128, my - 16); g.fill(); } }
  if (o.glasses) { g.strokeStyle = '#1c1a22'; g.lineWidth = 7; for (const s of [-1, 1]) { g.beginPath(); g.arc(128 + s * ex, ey + 1, 33, 0, 7); g.stroke(); g.beginPath(); g.moveTo(128 + s * (ex + 33), ey - 4); g.lineTo(128 + s * 125, ey - 10); g.stroke(); } g.beginPath(); g.moveTo(128 - ex + 33, ey - 3); g.quadraticCurveTo(128, ey - 12, 128 + ex - 33, ey - 3); g.stroke(); }
}

let faces = [];
export const forget = () => { faces.forEach(t => t.dispose()); faces = []; };

function facePlane(h, o) {
  const m = new T.MeshStandardMaterial({transparent: true, roughness: .8, polygonOffset: true, polygonOffsetFactor: -2}), p = new T.Mesh(new T.PlaneGeometry(.58, .58), m), known = {};
  p.position.set(0, .26, .3); p.receiveShadow = true; h.add(p);
  return (look, t, i, talks) => {
    const blink = (t * .31 + rnd(i + 5)) % 1 > .965, wave = Math.abs(Math.sin(t * 10.3)) * (.45 + .55 * Math.abs(Math.sin(t * 3.7 + i))), talk = talks ? 1 + Math.min(2, Math.floor(wave * 3)) : 0;
    const drip = look === 'crying' ? Math.floor(t * 5) % 3 : 0, key = [look, blink, talk, drip].join();
    if (!known[key]) { known[key] = picture(256, 256, g => drawFace(g, look, blink, talk, drip, o)); faces.push(known[key]); }
    if (m.map !== known[key]) { const first = !m.map; m.map = known[key]; if (first) m.needsUpdate = true; }
  };
}

// ------------------------------------------------------------------ clothes

function cloth(kind, c, c2) {
  const a = COLORS[c] || c, b = COLORS[c2] || c2;
  const light = c === 'white' ? '#cfd6e4' : PALE;
  if (kind === 'striped') return mat('#ffffff', {map: picture(16, 128, (g, w, h) => { g.fillStyle = a; g.fillRect(0, 0, w, h); g.fillStyle = c === 'black' || c === 'navy' ? PALE : shade(a, .16); for (let i = 0; i < 5; i++) g.fillRect(0, 8 + i * 25, w, 12); })});
  if (kind === 'plaid') return mat('#ffffff', {map: picture(128, 128, (g, w, h) => { g.fillStyle = a; g.fillRect(0, 0, w, h); g.fillStyle = shade(a, .45); g.globalAlpha = .65; for (let i = 0; i < 4; i++) { g.fillRect(8 + i * 32, 0, 9, h); g.fillRect(0, 8 + i * 32, w, 9); } })});
  if (kind === 'sweater') return mat('#ffffff', {roughness: .95, map: picture(192, 192, (g, w, h) => { g.fillStyle = a; g.fillRect(0, 0, w, h); g.fillStyle = light; g.fillRect(0, 66, w, 62); g.fillStyle = a; for (let i = 0; i < 5; i++) { const x = 19 + i * 38; g.beginPath(); g.moveTo(x, 74); g.lineTo(x + 15, 97); g.lineTo(x, 120); g.lineTo(x - 15, 97); g.fill(); } })});
  if (kind === 'pajamas') return mat('#ffffff', {map: picture(128, 128, (g, w, h) => { g.fillStyle = a; g.fillRect(0, 0, w, h); g.fillStyle = light; for (let i = 0; i < 16; i++) { g.beginPath(); g.arc(16 + (i % 4) * 32 + (i >> 2) % 2 * 14, 16 + (i >> 2) * 32, 5, 0, 7); g.fill(); } })});
  return mat(kind === 'coat' || kind === 'uniform' ? (kind === 'uniform' ? '#f4f6fa' : a) : a, {roughness: .85});
}

function dress(b, f, main, second) {
  const o = f.outfit, z = .185, dark = '#1c1c26';
  if (o === 'shirt') { box(b, .3, .05, .02, shade(f.color, .75), 0, 1.09, z, .01); for (const y of [.98, .84, .7]) box(b, .04, .04, .02, PALE, 0, y, z, .01); }
  if (o === 'hoodie') { box(b, .54, .15, .46, main, 0, 1.12, -.03, .07); box(b, .4, .2, .03, shade(f.color, .8), 0, .66, z, .03); for (const s of [-1, 1]) box(b, .025, .2, .02, PALE, s * .07, .98, z + .005, .01); }
  if (o === 'suit') { box(b, .24, .6, .03, '#f6f6f8', 0, .82, z - .005, .01); box(b, .1, .44, .03, f.extra === 'tie' ? f.hat_color : dark, 0, .84, z + .01, .02); for (const s of [-1, 1]) { const l = box(b, .1, .44, .03, shade(f.color, .7), s * .15, .92, z + .012, .02); l.rotation.z = s * .18; } }
  if (o === 'overalls') { box(b, .5, .36, .03, second, 0, .72, z, .03); for (const s of [-1, 1]) { box(b, .1, .3, .03, second, s * .19, 1, z, .02); box(b, .05, .05, .03, '#f0c040', s * .19, .87, z + .02, .02); } box(b, .2, .13, .02, shade(f.second, .75), 0, .74, z + .015, .02); }
  if (o === 'coat' || o === 'uniform') { box(b, .22, .62, .03, o === 'uniform' ? f.color : PALE, 0, .82, z - .002, .01); if (o === 'coat') box(b, .74, .08, .42, shade(f.color, .7), 0, .62, 0, .03); else box(b, .12, .13, .02, '#dfe5ee', .2, .92, z, .01); }
  if (o === 'dress') { box(b, .4, .06, .02, PALE, 0, 1.08, z, .02); box(b, .74, .06, .42, shade(f.color, .75), 0, .72, 0, .02); }
  if (o === 'sweater') box(b, .72, .08, .39, PALE, 0, .54, 0, .03);
}

// ------------------------------------------------------------------ hair

function hair(h, f, capped) {
  const m = mat(HAIR[f.hair_color] || HAIR.brown, {roughness: .8}), k = f.hair, lump = (w, hh, d, x, y, z, rz = 0, rx = 0, r = .07) => { const o = box(h, w, hh, d, m, x, y, z, r); o.rotation.set(rx, 0, rz); return o; };
  lump(.72, .42, .2, 0, .4, -.24);  // back of the head
  for (const s of [-1, 1]) lump(.09, .22, .4, s * .345, .43, -.08, 0, 0, .04);
  if (!capped) {
    lump(.74, .16, .68, 0, .6, -.02);
    if (k === 'spiky') for (let i = 0; i < 9; i++) { const x = -.28 + (i % 5) * .14, z = i < 5 ? .2 : -.08, c = solid(h, new T.ConeGeometry(.15, .38, 6), m, x + (i > 4 ? .07 : 0), .76, z); c.rotation.set(i < 5 ? .35 : -.15, i, -x * 1.3); }
    if (k === 'curly') for (let i = 0; i < 16; i++) solid(h, new T.SphereGeometry(.13 + rnd(i) * .04, 10, 8), m, -.3 + (i % 4) * .2, .62 + rnd(i + 3) * .1, -.24 + (i >> 2) * .17);
    if (k === 'bun') { solid(h, new T.SphereGeometry(.17, 16, 12), m, 0, .82, -.06); }
    if (['short', 'long', 'bun', 'ponytail'].includes(k)) { lump(.4, .13, .1, -.15, .52, .3, .2, 0, .05); lump(.3, .12, .1, .2, .53, .3, -.24, 0, .05); }
    if (k === 'short') { lump(.34, .14, .36, .12, .7, .04, -.12); lump(.3, .13, .3, -.18, .69, .02, .14); }
  }
  if (k === 'long') { lump(.74, .86, .18, 0, .14, -.26); for (const s of [-1, 1]) lump(.13, .74, .3, s * .37, .18, -.1, s * .03); }
  if (k === 'ponytail') { lump(.2, .5, .18, 0, .24, -.42, 0, .25); box(h, .14, .1, .14, f.hat_color, 0, .5, -.38, .04); }
}

// ------------------------------------------------------------------ the whole person

export function person(f, hat) {
  const g = new T.Group(), zombie = f.kind === 'zombie', skin = mat(zombie ? '#7fae5a' : SKINS[f.skin] || SKINS.light, {roughness: .75}), second = mat(f.second, {roughness: .85}), kind = f.outfit || 'shirt';
  const main = cloth(kind, f.color, f.second), sleeve = kind === 'overalls' ? mat(PALE) : main, chest = kind === 'overalls' ? mat(f.color) : main, shoe = mat(['suit', 'uniform'].includes(kind) ? '#1a1a20' : '#4a2e20'), kid = f.size === 'small';
  g.legL = new T.Group(); g.legR = new T.Group();
  for (const s of [-1, 1]) {
    const leg = s < 0 ? g.legL : g.legR, bare = kind === 'dress';
    leg.position.set(s * .165, .5, 0);
    box(leg, .315, .5, .33, bare ? skin : kind === 'pajamas' ? main : second, 0, -.25, 0, .05); box(leg, .33, .13, .39, shoe, 0, -.44, .03, .045);
    g.add(leg);
  }
  const b = g.body = new T.Group(); g.add(b);
  box(b, .7, .66, .36, chest, 0, .8, 0, .075);
  if (kind === 'dress') { const k = solid(b, new T.CylinderGeometry(.36, .52, .46, 4, 1), main, 0, .5, 0); k.rotation.y = Math.PI / 4; k.scale.z = .72; }
  if (kind === 'coat' || kind === 'uniform') box(b, .73, .34, .39, main, 0, .46, 0, .05);
  dress(b, {...f, outfit: kind}, main, second);
  for (const s of [-1, 1]) {
    const a = new T.Group(); a.position.set(s * .48, 1.06, 0);
    const short = kind === 'shirt' || kind === 'dress';
    box(a, .25, short ? .3 : .44, .29, sleeve, 0, short ? -.1 : -.17, 0, .06); if (short) box(a, .225, .3, .26, skin, 0, -.32, 0, .05);
    if (kind === 'sweater' || kind === 'suit') box(a, .265, .07, .3, PALE, 0, -.38, 0, .03);
    box(a, .23, .18, .265, skin, 0, -.48, 0, .06);
    b.add(a); g[s < 0 ? 'armL' : 'armR'] = a;
  }
  const h = g.head = new T.Group(); h.position.y = 1.14; b.add(h);
  if (kid) h.scale.setScalar(1.14);
  box(h, .68, .58, .58, skin, 0, .29, 0, .13);
  const capped = !['none', 'headphones', 'crown'].includes(f.hat);
  if (f.hair !== 'none') hair(h, f, capped);
  const top = new T.Group(); top.scale.setScalar(1.17); top.position.y = -.06; h.add(top); hat(top, f.hat, mat(f.hat_color), .6);
  const brow = f.hair_color === 'white' || f.hair_color === 'gray' ? '#8a868a' : f.hair_color === 'blond' ? '#9a6a20' : f.hair === 'none' ? '#4a3026' : shade(HAIR[f.hair_color] || HAIR.brown, .75);
  g.paint = facePlane(h, {brow, moustache: f.extra === 'moustache', glasses: f.extra === 'glasses', deep: f.skin === 'dark' || f.skin === 'brown', rosy: kid});
  if (f.extra === 'ski_mask') { for (const [hh, y] of [[.3, .53], [.14, .06]]) box(h, .7, hh, .68, '#262a35', 0, y, 0, .06); for (const s of [-1, 1]) box(h, .07, .3, .68, '#262a35', s * .32, .3, 0, .03); }
  if (f.extra === 'sunglasses') { for (const s of [-1, 1]) box(h, .24, .17, .03, '#14141c', s * .14, .3, .315, .04); box(h, .6, .035, .035, '#14141c', 0, .37, .315, .01); }
  if (f.extra === 'beard') { const m = mat(HAIR[f.hair_color] || HAIR.white, {roughness: .9}); box(h, .6, .2, .12, m, 0, .02, .27, .06); for (const s of [-1, 1]) box(h, .1, .3, .2, m, s * .32, .14, .16, .04); }
  if (f.extra === 'cape') { const c = box(b, .72, .92, .05, f.hat_color, 0, .68, -.23, .02); c.rotation.x = .12; g.cape = c; }
  if (f.extra === 'backpack') { box(b, .52, .52, .24, f.hat_color, 0, .82, -.3, .08); box(b, .36, .2, .08, shade(f.hat_color, .75), 0, .74, -.43, .03); for (const s of [-1, 1]) box(b, .08, .5, .03, shade(f.hat_color, .8), s * .24, .88, .185, .01); }
  if (f.extra === 'scarf') { box(b, .62, .17, .52, f.hat_color, 0, 1.13, 0, .07); box(b, .17, .44, .08, f.hat_color, .17, .9, .21, .03); for (const y of [.8, .95]) box(b, .175, .035, .085, PALE, .17, y, .212, .01); }
  if (f.extra === 'tie' && kind !== 'suit') box(b, .11, .42, .03, f.hat_color, 0, .87, .2, .02);
  g.tall = 1.8; g.person = true;
  return g;
}

const KINDS = ['shirt', 'striped', 'sweater', 'hoodie', 'plaid', 'coat', 'overalls', 'dress', 'shirt'], pick = (l, i, k) => l[Math.floor(rnd(i * 7.7 + k * 13.1) * l.length)];
/** Somebody else from the same town. */
export const neighbour = (f, i) => f.kind !== 'person' || !i ? f : {...f, color: pick(['red', 'orange', 'yellow', 'green', 'teal', 'blue', 'purple', 'pink', 'white'], i, 1), second: pick(['navy', 'brown', 'gray', 'black', 'blue'], i, 2), skin: pick(Object.keys(SKINS), i, 3),
  hair: pick(['short', 'long', 'spiky', 'bun', 'curly', 'ponytail', 'short'], i, 4), hair_color: pick(['black', 'brown', 'blond', 'red', 'white', 'brown'], i, 5), outfit: ['suit', 'uniform'].includes(f.outfit) ? f.outfit : pick(KINDS, i, 6), hat: rnd(i + 31) > .85 ? 'beanie' : 'none', extra: pick(['none', 'none', 'glasses', 'moustache', 'scarf'], i, 8), size: rnd(i + 77) > .82 ? 'small' : 'normal'};
