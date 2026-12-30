// Turns one checked scene description into a small animated set. The description is data: names from fixed lists, colours and short texts.
import * as T from './lib/three.js';
import {COLORS, box, solid, mat, glow, metal, rnd, ease, figure, pose, thing, flames} from './kit.js';

const canvas = document.getElementById('c');
let R, S, cam, tick;

// ------------------------------------------------------------------ light
const SKY = {day: '#7cc4f0', sunset: '#f0925a', night: '#22386e', dawn: '#f0b8a8'};
const LIGHT = {  // hemisphere sky, ground, strength; sun colour, strength
  day: ['#dcecff', '#8a8468', 2.0, '#fff0d4', 2.8], sunset: ['#ffc8a0', '#7a5a5a', 1.7, '#ffc080', 2.8], night: ['#9db8f5', '#40486a', 1.9, '#bcd0ff', 2.0], dawn: ['#f8d8e0', '#80748a', 1.8, '#ffd8c0', 2.2]};
const TINT = {natural: null, warm: ['#ffb060', 7], cold: ['#8fb8ff', 8], spooky: ['#58e08a', 6], danger: ['#ff3a20', 11], magic: ['#a060ff', 10], dark: ['#8090c0', 2.5]};

function lamp(c, i, x, y, z) { const l = new T.PointLight(COLORS[c] || c, i, 0, 1.8); l.position.set(x, y, z); S.add(l); return l; }

// ------------------------------------------------------------------ places
const ground = (c, y = 0) => box(S, 70, .2, 60, c, 0, y - .1, 0, .01);
const treeline = (kind, n = 13, z = -6.4) => { for (let i = 0; i < n; i++) { const g = thing({kind, color: 'green'}); const s = 1 + rnd(i + 3) * .6; g.scale.setScalar(s); g.position.set(-8 + i * 16 / (n - 1) + rnd(i) * .7, 0, z - rnd(i + 5) * 4); S.add(g); } };
const rocks = (c, z, n = 48, wide = 12) => { for (let i = 0; i < n; i++) { const s = 1.05 + rnd(i) * .9; box(S, s, s, s, c[i % c.length], -wide / 2 + (i % 12) * wide / 11.5, Math.floor(i / 12) * 1.05 + .35, z - rnd(i + 9) * .7, .08); } };
function room(wall, floor, {trim = null, tiles = false, bricks = false, w = 3.1, back = -3.4, h = 3.6} = {}) {
  const m2 = c => { const m = c.isColor ? mat('#ffffff', {color: c}) : mat(c); m.color.multiplyScalar(.86); return m; };
  if (tiles) for (let i = 0; i < 7; i++) for (let k = 0; k < 15; k++) box(S, w * 2 / 7 - .02, .1, .98, (i + k) % 2 ? floor : m2(floor), -w + w / 7 + i * w * 2 / 7, -.05, back + .5 + k, .01);
  else for (let i = 0; i < 9; i++) box(S, w * 2 / 9 - .02, .1, 18, i % 2 ? floor : m2(floor), -w + w / 9 + i * w * 2 / 9, -.05, back + 9, .01);
  box(S, w * 2, h, .1, wall, 0, h / 2, back - .05, 0.01);
  for (const s of [-1, 1]) box(S, .1, h, 18, m2(wall), s * w, h / 2, back + 9, .01);
  const top = box(S, w * 2, .1, 18, m2(m2(wall).color), 0, h + .05, back + 9, .01); top.castShadow = false;  // the light comes through it
  if (bricks) for (let y = 0; y < 6; y++) for (let i = 0; i < 8; i++) box(S, .8, .56, .08, i % 3 ? wall : m2(wall), -w + .3 + i * .86 - (y % 2) * .4, .3 + y * .6, back, .03);
  else if (!tiles) for (let i = 0; i < 9; i++) box(S, .07, h, .04, m2(wall), -w + .35 + i * (w * 2 - .7) / 8, h / 2, back + .02, .01);
  if (trim) { box(S, w * 2, .18, .08, trim, 0, .09, back + .03, .01); for (const s of [-1, 1]) box(S, .08, .18, 18, trim, s * (w - .06), .09, back + 9, .01); }
  return {indoor: true, back, w, h};
}
const deco = (kind, x, z, o = {}, s = 1, ry = 0) => { const g = thing({kind, color: 'brown', ...o}); g.position.set(x, g.info.wall > 1 ? g.info.wall : 0, z); g.scale.setScalar(s); g.rotation.y += ry; S.add(g); return g; };

const PLACES = {
  forest() { ground('#5f9e4a'); treeline('tree'); for (let i = 0; i < 14; i++) box(S, .08, .2, .08, '#4a8a3a', (rnd(i) - .5) * 8, .08, -1 - rnd(i + 4) * 4, .01); return {}; },
  snow() { ground('#e8f0ff'); treeline('pine'); return {weather: 'snow'}; },
  beach() { ground('#e6d096'); const sea = box(S, 60, .08, 14, mat('#3a98d0', {roughness: .15, metalness: .2}), 0, .03, -11, .01); for (let i = 0; i < 2; i++) { const x = i ? 3 : -3.1; const t = box(S, .22, 2.6, .22, '#8a6238', x, 1.3, -4.4); t.rotation.z = i ? .1 : -.12; for (let k = 0; k < 6; k++) { const l = box(S, 1.3, .07, .3, '#3f9e4a', x + (i ? -.12 : .15), 2.65, -4.4, .03); l.rotation.set(0, k * 1.05, -.35); } } return {tick: t => { sea.position.y = .03 + .025 * Math.sin(t * 1.6); }}; },
  underwater() { ground('#c8b888'); for (let i = 0; i < 16; i++) { const g = box(S, .12, .7 + rnd(i) * 1.1, .12, i % 3 ? '#2fa060' : '#d86a7a', -4 + i * .55, .4, -2.6 - rnd(i + 3) * 2.5, .04); g.rotation.z = (rnd(i + 8) - .5) * .5; } rocks(['#3a5a70', '#46687e'], -7, 24, 14); return {sky: '#146290', near: 4, far: 18, weather: 'bubbles', cool: true}; },
  desert() { ground('#dcb878'); for (let i = 0; i < 6; i++) { const x = -5 + i * 2.1, z = -5 - rnd(i) * 3, h = 1.3 + rnd(i) * 1.2; box(S, .4, h, .4, '#4a8a4a', x, h / 2, z, .12); box(S, .5, .2, .22, '#4a8a4a', x + .35, h * .55, z, .08); box(S, .2, .5, .22, '#4a8a4a', x + .55, h * .55 + .25, z, .08); } for (let i = 0; i < 3; i++) box(S, 3.4, 2 + rnd(i) * 2, 3, '#c08a5a', -5 + i * 5, 1, -13, .2); return {}; },
  mountain() { ground('#7a8a70'); for (let i = 0; i < 7; i++) { const x = -9 + i * 3, h = 4 + rnd(i) * 4; solid(S, new T.ConeGeometry(2.6, h, 5), '#6a7080', x, h / 2 - .3, -13 - rnd(i + 2) * 3); solid(S, new T.ConeGeometry(1, h * .36, 5), '#f4f8ff', x, h * .83 - .3, -13 - rnd(i + 2) * 3 + .02); } rocks(['#80868e', '#6e747e'], -5.5, 12, 13); return {}; },
  village() { ground('#74a85a'); ['#d8b080', '#c88a6a', '#e0c890'].forEach((c, i) => { const g = deco('house', -3.6 + i * 3.6, -6 - (i % 2) * 1.2, {color: 'brown'}, 1.15); }); box(S, 1.7, .03, 12, '#c8a878', 0, .01, -1, .01); treeline('tree', 9, -10); return {}; },
  farm() { ground('#7ab050'); for (let i = 0; i < 3; i++) deco('fence', -3 + i * 2.9, -3.1); box(S, 3, 2.4, 2.4, '#b8392c', 2.6, 1.2, -7); for (let i = 0; i < 5; i++) box(S, 3.5 - i * .68, .3, 2.6, '#e8e0d0', 2.6, 2.5 + i * .28, -7); box(S, 1, 1.4, .06, '#f0e8d8', 2.6, .7, -5.78); for (let i = 0; i < 14; i++) box(S, .2, .8, .2, i % 2 ? '#d8b040' : '#8ab040', -5 + (i % 7) * .6, .4, -5.6 - (i > 6 ? .8 : 0), .06); return {}; },
  city() { ground('#4a4e58'); for (let i = 0; i < 9; i++) { const h = 4 + rnd(i) * 6, x = -9 + i * 2.25, z = -7 - rnd(i + 4) * 2; box(S, 2, h, 2, ['#5a6478', '#6a5a6c', '#4e5a6a'][i % 3], x, h / 2, z, .03); for (let y = 0; y < h - 1; y++) for (let k = -1; k < 2; k++) if (rnd(i * 31 + y * 7 + k) > .35) box(S, .32, .42, .05, glow('#ffd880', 1.1), x + k * .55, y + .8, z + 1.01, .01); } for (let i = 0; i < 6; i++) box(S, .16, .02, 1, '#e8e4d0', 0, .01, 3 - i * 1.9, .01); for (const x of [-3, 3]) { box(S, .1, 3, .1, '#2a2e38', x, 1.5, -3.4); box(S, .5, .1, .2, glow('#ffe0a0', 3), x - Math.sign(x) * .2, 3, -3.4); } return {}; },
  graveyard() { ground('#4a5a48'); for (let i = 0; i < 8; i++) { const g = deco('gravestone', -4 + (i % 4) * 2.6 + rnd(i) * .5, -3.4 - Math.floor(i / 4) * 2, {words: 'RIP'}); g.rotation.z = (rnd(i + 2) - .5) * .2; } for (let i = 0; i < 5; i++) { const x = -5 + i * 2.6; box(S, .24, 2.6, .24, '#3a3030', x, 1.3, -7.5); for (let k = 0; k < 4; k++) { const b = box(S, 1, .09, .09, '#3a3030', x + (k % 2 ? .4 : -.4), 1.7 + k * .28, -7.5, .02); b.rotation.z = k % 2 ? .6 : -.6; } } return {weather: 'fog'}; },
  cave() { ground('#5a5560'); rocks(['#5c5866', '#6a6472', '#504b5a'], -5, 60, 11); for (const s of [-1, 1]) for (let i = 0; i < 16; i++) { const k = 1.1 + rnd(i + 70) * .8; box(S, k, k, k, i % 2 ? '#5c5866' : '#504b5a', s * (3.8 + rnd(i) * .5), (i % 4) * 1.05, -4 + Math.floor(i / 4) * 1.8, .08); } const F = []; for (const x of [-2.2, 2.2]) { box(S, .08, .5, .08, '#5a3a20', x, 1.8, -3.7); const g = new T.Group(); S.add(g); flames(g, x, 2.2, -3.7, .4); F.push(...g.fires); lamp('#ff9a40', 7, x * .9, 2.3, -3.1); } return {sky: '#1a1522', enclosed: true, w: 3.2, back: -4, tick: t => F.forEach(f => f(t)), dim: .62}; },
  castle() { const r = room('#7a7684', '#6a4a3a', {bricks: true, h: 4.4}); box(S, 1.5, .02, 9, '#9a2a30', 0, .01, 1.1, .01); for (const x of [-2.3, 2.3]) { box(S, .9, 2, .04, x < 0 ? '#9a2a30' : '#2a4a9a', x, 2.3, r.back + .08); box(S, .3, .3, .05, glow('gold', .4), x, 2.5, r.back + .11).rotation.z = .78; } return r; },
  hallway() { const r = room('#44645a', '#7a1f28', {trim: '#4a2c18', w: 1.75, back: -7}); for (let z = -5.4; z < 1; z += 2.2) for (const s of [-1, 1]) { box(S, .08, 1.95, .95, '#4a2c18', s * 1.68, .98, z); box(S, .07, .08, .08, glow('gold', .4), s * 1.62, .95, z + .32); } for (const z of [-5, -1.6]) { box(S, .5, .06, .5, glow('#ffd8a0', 2.4), 0, r.h - .05, z); lamp('#ffbe78', 6, 0, 3.1, z); } return r; },
  bedroom() { const r = room('#5a6a98', '#8a6242', {trim: '#e8e0d0'}); deco('window', -1.7, r.back + .08, {color: 'navy'}); box(S, 1.2, .05, .32, '#6b4526', 1.8, 1.7, r.back + .2); for (let i = 0; i < 5; i++) box(S, .13, .36 + rnd(i) * .12, .22, ['red', 'yellow', 'green', 'blue', 'purple'][i], 1.4 + i * .17, 1.93, r.back + .2, .01); box(S, 2.8, .03, 2, '#c86a58', 0, .02, -.6, .01); return r; },
  living_room() { const r = room('#8a5048', '#8a5a34', {trim: '#e8d8c0'}); deco('window', 1.75, r.back + .08, {color: 'navy'}); box(S, 1, .74, .06, '#6b4526', -1.7, 2, r.back + .04); box(S, .86, .6, .03, '#6aa0c0', -1.7, 2, r.back + .08); box(S, 3, .03, 2, '#4a6a8a', 0, .02, -.6, .01); return r; },
  kitchen() { const r = room('#d8c8a0', '#b8a890', {tiles: true}); for (let i = 0; i < 5; i++) { box(S, 1.18, .9, .6, i % 2 ? '#5a8a8a' : '#649494', -2.5 + i * 1.22, .45, r.back + .32); box(S, .06, .2, .05, '#d8d8d8', -2.2 + i * 1.22, .6, r.back + .64, .01); if (i !== 2) box(S, 1.16, .8, .36, '#5a8a8a', -2.5 + i * 1.22, 2.4, r.back + .2); } box(S, 6.2, .08, .7, '#e8e4dc', 0, .94, r.back + .34, .01); return r; },
  classroom() { const r = room('#a8b89a', '#a07850', {trim: '#e8e0d0'}); box(S, 3.4, 1.5, .08, '#7a5230', 0, 1.95, r.back + .05); box(S, 3.2, 1.3, .06, '#1f4a3a', 0, 1.95, r.back + .09, .01); for (let i = 0; i < 4; i++) box(S, .9 - rnd(i) * .5, .03, .02, '#d8e0d8', -1 + rnd(i) * .3, 2.35 - i * .24, r.back + .13, .005); for (const x of [-2.3, 2.3]) for (const z of [-2, -.4]) deco('table', x, z, {}, .7); return r; },
  laboratory() { const r = room('#c0ccd4', '#8a949e', {tiles: true}); for (const x of [-2.1, 2.1]) { const c = x < 0 ? '#40e0a0' : '#50a0ff'; box(S, 1, .3, .8, '#4a5460', x, .15, r.back + .6); solid(S, new T.CylinderGeometry(.4, .4, 1.9, 24), mat(c, {transparent: true, opacity: .45, emissive: c, emissiveIntensity: .7}), x, 1.25, r.back + .6); box(S, 1, .25, .8, '#4a5460', x, 2.3, r.back + .6); lamp(c, 4, x * .8, 1.3, r.back + 1.4); } for (let i = 0; i < 10; i++) box(S, .1, .1, .04, glow(['red', 'green', 'yellow'][i % 3], 2.5), -.6 + (i % 5) * .3, 2.2 + (i > 4 ? .25 : 0), r.back + .04, .02); return r; },
  elevator() { const st = metal('#8a919c'), r = room('#7e8590', '#3a3f48', {w: 1.6, back: -1.9, h: 3}); for (let i = 0; i < 6; i++) box(S, .5, 2.9, .06, st, -1.32 + i * .53, 1.45, r.back + .04); box(S, 3, .07, .07, metal('#c9b27a'), 0, 1, r.back + .14); box(S, 1.4, .05, 1.2, glow('#dff0ff', 1.5), 0, 2.98, -.6); lamp('#dfeeff', 8, 0, 2.7, -.2); return r; },
  space() { ground('#8a8a98'); for (let i = 0; i < 9; i++) { const c = solid(S, new T.CylinderGeometry(.5 + rnd(i) * .6, .6 + rnd(i) * .7, .08, 18), '#72727f', -5 + i * 1.3, .01, -3 - rnd(i + 2) * 4); } solid(S, new T.SphereGeometry(2, 26, 20), glow('#4a90d8', .5), 3.4, 6.2, -17); for (let i = 0; i < 90; i++) box(S, .07, .07, .07, glow('#ffffff', 2), (rnd(i) - .5) * 30, rnd(i + 40) * 16, -19 - rnd(i + 80) * 3, .01); return {sky: '#0a0a1c', near: 30, far: 80, night: true}; },
  game_world() { ground('#5ab85a'); for (let i = 0; i < 9; i++) { const c = ['red', 'yellow', 'blue', 'purple', 'orange'][i % 5]; box(S, 1.5, .4, 1.5, c, -5 + i * 1.3, .5 + (i % 4) * .8, -5 - (i % 3) * 1.3, .08); } for (let i = 0; i < 40; i++) box(S, .16, .06, .16, '#66c866', -3.8 + (i % 10) * .85, .02, -3 + Math.floor(i / 10) * 1.1, .03); for (let i = 0; i < 5; i++) { const x = -6 + i * 3; for (let k = 0; k < 3; k++) box(S, 1.3 - k * .3, .5, .8, '#ffffff', x + k * .5 - .4, 5.4 + (i % 2) * .9 + k * .1, -13, .2); } return {}; },
  sky_island() { box(S, 7, .5, 5.4, '#6ab850', 0, -.25, -.9, .12); for (let i = 0; i < 4; i++) box(S, 6.2 - i * 1.4, .8, 4.6 - i, '#8a6242', 0, -.85 - i * .7, -.9, .15); for (let i = 0; i < 8; i++) for (let k = 0; k < 3; k++) box(S, 1.7 - k * .4, .6, 1, '#ffffff', -9 + i * 2.6 + k * .7, -1.5 + (i % 3) * 2.3 + k * .15, -10 - (i % 2) * 2, .25); const g = deco('tree', -2.5, -2.6); g.scale.setScalar(.9); return {}; },
  ship_deck() { for (let i = 0; i < 12; i++) box(S, .58, .12, 9, i % 2 ? '#8a5a34' : '#7c4f2c', -3.2 + i * .59, -.06, -.5, .01); for (const s of [-1, 1]) { box(S, .12, .1, 9, '#5a3820', s * 3.2, .95, -.5); for (let i = 0; i < 9; i++) box(S, .1, .95, .1, '#5a3820', s * 3.2, .48, -4.6 + i * 1.1); } box(S, 6.4, .1, .12, '#5a3820', 0, .95, -4.9); for (let i = 0; i < 9; i++) box(S, .1, .95, .1, '#5a3820', -3.2 + i * .8, .48, -4.9); box(S, .3, 6, .3, '#5a3820', -1.7, 3, -3.7); box(S, 3.4, 2, .06, '#e8dfc8', -1.5, 4.2, -3.5); const sea = box(S, 80, .1, 40, mat('#2f6a9a', {roughness: .2}), 0, -1.6, -20, .01); return {tick: t => { sea.position.y = -1.6 + .1 * Math.sin(t); }}; },
  void() { box(S, 60, .1, 60, mat('#2a2636', {roughness: .8}), 0, -.05, 0, .01); return {sky: '#14101e', near: 7, far: 20, night: true}; },
};

const FRONT = {forest: ['#4a8a3a', '#6fb455', '#d8c050', '#8a8f86'], snow: ['#cfdcf4', '#ffffff', '#b8c8e4'], village: ['#5c9446', '#d86a7a', '#e8d060'], farm: ['#5f9640', '#d8b040', '#8ab040'], mountain: ['#66755c', '#8a9098'], desert: ['#c09a5c', '#6a9a58', '#cda468'],
  beach: ['#d2ba7c', '#f0a890', '#f4ecd8'], underwater: ['#2fa060', '#d86a7a', '#b0a070'], graveyard: ['#3a4a38', '#5c6a5a'], game_world: ['#4aa64a', '#ffe060', '#ff8a8a'], sky_island: ['#57a344', '#ffe060'], space: ['#74748a', '#9c9cae'], cave: ['#4c4854', '#68626f']};

const WEATHER = {
  snow: [130, () => box(S, .05, .05, .05, glow('#ffffff', .6)), -.9, .3], rain: [170, () => box(S, .015, .34, .015, mat('#b8d4f0', {transparent: true, opacity: .6}), 0, 0, 0, .005), -9, 0], leaves: [36, i => box(S, .13, .03, .1, ['orange', 'red', 'yellow'][i % 3]), -.7, .8],
  bubbles: [40, i => solid(S, new T.SphereGeometry(.03 + rnd(i) * .05, 8, 6), mat('#c8f4ff', {transparent: true, opacity: .6})), 1.1, .15], embers: [60, () => box(S, .04, .04, .04, glow('#ff8a30', 4)), .9, .5],
  confetti: [90, i => box(S, .09, .02, .07, ['red', 'yellow', 'blue', 'green', 'pink'][i % 5]), -1.6, .6], sparkles: [46, () => box(S, .05, .05, .05, glow('#ffe89a', 4)), .25, .3],
};
function weather(kind, indoor) {
  if (!WEATHER[kind]) return () => {};
  const [n, make, speed, sway] = WEATHER[kind], P = [], w = indoor ? 5 : 8;
  for (let i = 0; i < n; i++) { const o = make(i); o.castShadow = false; P.push(o); }
  return t => P.forEach((o, i) => { const h = 6; o.position.set((rnd(i) - .5) * w + sway * Math.sin(t * 1.3 + i), (((rnd(i + 500) * h + t * speed * (.7 + rnd(i + 90) * .6)) % h) + h) % h, (rnd(i + 900) - .62) * 8); if (kind === 'confetti' || kind === 'leaves') o.rotation.set(t * 3 + i, t * 2 + i, i); if (kind === 'sparkles') o.scale.setScalar(Math.max(.01, Math.sin(t * 5 + i * 2))); });
}

// ------------------------------------------------------------------ layout
const SPOT = {left: [-.68, 0], center: [0, .1], right: [.68, 0], back_left: [-1.35, -1.7], back: [0, -1.9], back_right: [1.35, -1.7], far: [0, -3.6], front_left: [-.72, .9], front_right: [.72, .9]};
const TURN = {camera: 0, left: -1.35, right: 1.35, away: Math.PI};

function build(d) {
  S = new T.Scene();
  const p = PLACES[d.place]() || {}, time = p.night ? 'night' : d.time, inside = p.indoor || p.enclosed;
  const back = p.back ?? -4.2, half = (p.w ?? 9) - .1;
  const sky = p.sky || (p.indoor ? '#17131c' : SKY[time]), ticks = [], base = [];
  S.background = new T.Color(sky);
  if (d.mood === 'dark' && !p.indoor) S.background.multiplyScalar(.45);
  const fog = d.weather === 'fog' || p.weather === 'fog';
  S.fog = new T.Fog(S.background, fog ? 5 : p.near ?? 12, fog ? 19 : p.far ?? 36);
  const L = LIGHT[p.indoor ? 'night' : time], level = {dark: .52, spooky: .62, danger: .6, magic: .72}[d.mood] ?? 1;
  const hemi = new T.HemisphereLight(p.indoor ? '#d8c8bc' : L[0], p.indoor ? '#6a4a40' : L[1], (p.indoor ? 1.35 : L[2]) * level * (p.dim ?? 1)); S.add(hemi);
  const sun = new T.DirectionalLight(p.indoor ? '#ffe8cc' : p.cool ? '#a0f0ff' : L[3], (p.indoor ? 1.7 : p.enclosed ? .9 : L[4]) * level);
  sun.position.set(-3.6, 7.5, 6.5); sun.castShadow = true; sun.shadow.mapSize.set(1024, 1024); sun.shadow.bias = -.0012; sun.shadow.normalBias = .02;
  Object.assign(sun.shadow.camera, {left: -6, right: 6, top: 7, bottom: -5, near: .5, far: 24}); S.add(sun);
  const tint = TINT[d.mood]; if (tint) base.push(lamp(tint[0], tint[1], 1.7, 2.5, 1.9));
  if (p.tick) ticks.push(p.tick);
  const near = FRONT[d.place];  // something small between the camera and the figures, so that the lower half is not empty
  if (near) for (let i = 0; i < 26; i++) { const x = (rnd(i + 60) - .5) * 5.4, z = .7 + rnd(i + 90) * 3, s = .7 + rnd(i) * .8, c = near[i % near.length]; if (i % 4) box(S, .07 * s, .2 * s, .07 * s, c, x, .08 * s, z, .015); else box(S, .24 * s, .14 * s, .2 * s, c, x, .05 * s, z, .05); }

  const at = {}, tops = {}, targets = {}, all = [];
  const clampX = (x, wide) => Math.max(-half + wide / 2, Math.min(half - wide / 2, x));
  const big = d.things.some(o => ['car', 'house', 'ship', 'rocket', 'tree', 'pine', 'stairs'].includes(o.kind)) || d.figures.some(f => f.size === 'giant' || f.kind === 'dragon');
  // furniture first: small things may stand on it
  const props = d.things.map((o, i) => ({o, i, g: thing(o)})).sort((a, b) => !!a.g.info.small - !!b.g.info.small);
  for (const {o, i, g} of props) {
    const n = g.info; let [x, z] = SPOT[o.where];
    const holder = new T.Group(); holder.add(g); S.add(holder);
    if (n.big) { z = Math.min(z, 0) - (inside ? .4 : 2.4); x *= inside ? 1 : 1.7; if (p.indoor) g.scale.multiplyScalar(Math.min(1, (p.h - .2) / g.tall)); }
    let y = 0;
    if (n.wall) {
      const flat = ['door', 'mirror', 'fireplace', 'portal'].includes(o.kind);
      if (inside || !flat) z = inside ? back + (o.kind === 'fireplace' ? .32 : .1) : Math.min(z, -1.2);
      if (half < 2 && !flat) x *= .8;
      if (n.wall > 1) { y = n.wall; if (!inside) { box(holder, .1, y, .1, '#6b4526', 0, -y / 2 + .1, -.06); } }
      if (inside && x === 0 && d.place === 'elevator') x = 0;
    }
    if (n.small) {
      const under = tops[o.where];
      if (under) { y = under.y; z = under.z + .12; x = under.x; }
      else { g.scale.multiplyScalar(1.45); if (o.glow || (d.focus === `thing:${i}` && d.shot !== 'wide')) { y = .42; const y0 = y; ticks.push(t => { g.rotation.y = .9 * Math.sin(t * 1.4); holder.position.y = y0 + .06 * Math.sin(t * 2.2); }); } }
      if (o.glow) lamp(o.color, 3.2, x, y + .7, z + .7);
    } else if (n.top) tops[o.where] = {x, y: n.top, z};
    if (!n.wall && !n.big && !(n.small && tops[o.where]) && Math.abs(x) === .68) x = Math.sign(x) * Math.max(.68, .34 + (g.wide || .5) * g.scale.x / 2);  // beside a figure, not in front of it
    // two things or a figure on the same spot: step aside
    const kx = `${o.where}${n.wall ? 'w' : n.small && tops[o.where] ? 's' : ''}`; if (at[kx]) x += at[kx]++ * .75; else at[kx] = 1;
    holder.position.set(clampX(x, Math.min(half * 1.6, g.wide || .5)), y, z);
    if (o.shows && g.window) { const [wx, wy, wz, ww, wh] = g.window, f = figure(o.shows), s = Math.min(wh * .92 / f.tall, ww * .95 / 1.1); f.scale.set(s, s, s * .22); f.position.set(wx, wy - wh * .46, wz + .04 * s); g.add(f); const act = {...o.shows, action: o.shows.action || 'stand', face: o.shows.face || 'neutral'}; ticks.push(t => pose(f, act, t, 40 + i, d.seconds)); }
    if (n.light) { const c = n.light === true ? '#58ffd0' : n.light, l = lamp(c, n.fire ? 13 : 5, holder.position.x, y + (n.at ?? 1) * g.scale.x, z + (n.forward ?? .8)); base.push(l); if (n.fire) { const i0 = l.intensity; ticks.push(t => { l.userData.flick = .85 + .2 * Math.sin(t * 17) + .1 * Math.sin(t * 29); }); } }
    for (const f of g.fires || []) ticks.push(f); if (g.tick) ticks.push(g.tick);
    g.children.forEach(c => (c.fires || []).forEach(f => ticks.push(f)));
    targets[`thing:${i}`] = {o: holder, g, tall: g.tall * g.scale.y, near: n.focus};
    all.push(holder);
  }
  d.figures.forEach((f, i) => {
    const o = figure(f); let [x, z] = SPOT[f.where]; const seat = tops[f.where], hollow = props.some(q => q.g.info.hollow && q.o.where === f.where);
    let y = 0;
    if (big) z += .5;
    if (seat && ['sit', 'sleep'].includes(f.action)) { x = seat.x; y = seat.y - (f.action === 'sit' ? .22 : 0) * o.rig.scale.x; z = seat.z + (f.action === 'sit' ? .12 : 0); }
    else if (f.action === 'work' && props.some(q => q.o.kind === 'computer' && q.o.where === f.where)) { x += .9; z += .75; f.facing = 'desk'; }  // seen from behind, so the screen stays visible
    else if (seat && !hollow) z -= f.action === 'work' || f.action === 'hide' ? .75 : -.85;
    const key = `f${f.where}`; if (at[key]) { x += (at[key] % 2 ? .85 : -.85) * Math.ceil(at[key] / 2); z -= .25; at[key]++; } else at[key] = 1;
    if (f.where === 'far' && inside) z = Math.max(z, back + .8);
    z = Math.max(z, inside ? back + .7 : -9); x = clampX(x, .8 * o.rig.scale.x);
    o.position.set(x, y, z); o.home = o.position.clone(); S.add(o);
    let turn = f.facing === 'desk' ? Math.PI + .35 : TURN[f.facing] ?? 0;
    if (f.facing === 'other') { const q = d.figures.findIndex((_, k) => k !== i), other = q >= 0 ? SPOT[d.figures[q].where] : d.things.length ? SPOT[d.things[0].where] : null; if (other) { turn = Math.atan2(other[0] - x, other[1] - z + .001); if (Math.abs(turn) < 2.6) turn *= .8; } }
    o.rotation.y = turn;
    if (f.holds) { const h = thing(f.holds); h.scale.setScalar(.62); const arm = o.rig.armR; if (arm && !o.rig.stiff && !o.rig.legs && f.kind !== 'chicken') { if (f.action === 'hold') { h.position.set(0, .92, .55); o.rig.body.add(h); } else { h.position.set(0, -.55, .1); h.rotation.x = f.action === 'show' ? Math.PI : 1.3; if (f.action === 'show') h.position.y = -.6; arm.add(h); } } else { h.scale.setScalar(.5); h.position.set(0, o.rig.stiff ? .7 : -.06, o.rig.stiff ? .62 : .42); (o.rig.stiff ? o.rig.body : o.rig.head).add(h); } if (h.info.light || f.holds.glow) base.push(lamp(typeof h.info.light === 'string' ? h.info.light : f.holds.color, 2.4, x, y + 1.2, z + .9)); (h.fires || []).forEach(q => ticks.push(q)); if (h.tick) ticks.push(h.tick); }
    const moving = {walk: .45, run: 1.1, sneak: .3, creep: .42}[f.action];
    ticks.push(t => {
      pose(o, f, t, i, d.seconds);
      if (moving) { const k = moving * t, a = f.action === 'creep' ? 0 : turn; const nx = o.home.x + Math.sin(a) * Math.min(k, 1.7), nz = o.home.z + Math.cos(a) * Math.min(k, a ? 2.4 : 1.2); o.position.set(clampX(nx, .8), o.home.y, Math.max(nz, inside ? back + .7 : -9)); }
    });
    targets[`figure:${i}`] = {o, tall: o.tall, figure: true}; all.push(o);
  });
  if (d.crowd) for (let i = 0; i < d.crowd.count; i++) {
    const o = figure(d.crowd), n = Math.min(5, half < 2 ? 3 : 5), row = Math.floor(i / n); const z0 = Math.min(-1.5, ...all.filter(a => a.position.z > back + .5).map(a => a.position.z - 1));
    o.position.set(clampX((i % n - (n - 1) / 2) * (half < 2 ? .85 : 1.15) + (row % 2) * .4, .7), 0, Math.max(z0 - row * .8, inside ? back + .6 : -8)); S.add(o);
    const a = {...d.crowd}; ticks.push(t => pose(o, a, t, 11 + i, d.seconds));
  }
  if (d.weather !== 'none' || p.weather) ticks.push(weather(d.weather !== 'none' ? d.weather : p.weather, inside));

  // what happens in the middle of the scene
  const E = d.event, hit = targets[E.on], when = Math.min(d.seconds * .42, 1.6);
  const boom = E.kind === 'explosion' ? Array.from({length: 46}, (_, i) => box(S, .22, .22, .22, glow(['#ff8a20', '#ffd040', '#ff4a20', '#5a5050'][i % 4], 3))) : [], flash = E.kind === 'explosion' || E.kind === 'lightning' ? lamp('#fff0d0', 0, 0, 3.4, 2.4) : null;
  const intensities = [hemi, sun, ...base].map(l => l.intensity);
  ticks.push(t => {
    const k = ease(t, when, when + .5); let lit = 1;
    if (E.kind === 'lights_out') lit = t < when ? 1 : t < when + .25 ? (Math.sin(t * 60) > 0 ? .9 : .12) : .13;
    if (E.kind === 'flicker') lit = Math.sin(t * 23) + Math.sin(t * 37) > 1.1 ? .3 : 1;
    [hemi, sun, ...base].forEach((l, i) => { l.intensity = intensities[i] * lit * (l.userData.flick ?? 1); });
    if (hit) {
      if (E.kind === 'appear') { hit.o.visible = t >= when; const q = ease(t, when, when + .22); hit.o.scale.setScalar(.6 + .4 * q + .12 * Math.sin(q * 3.14)); }
      if (E.kind === 'vanish') hit.o.visible = t < when || t < when + .3 && Math.sin(t * 70) > 0;
      if (E.kind === 'grow') hit.o.scale.setScalar(1 + .55 * ease(t, when, when + 1));
      if (E.kind === 'open') hit.g?.act?.(ease(t, when * .7, when * .7 + .9));
      if (E.kind === 'approach' && hit.figure) { hit.o.position.z = hit.o.home.z + 1.3 * ease(t, when * .5, d.seconds); }
      if (E.kind === 'turn_around' && hit.figure) hit.o.rotation.y += 0, hit.o.rig.rotation.y += Math.PI * k;
      if (E.kind === 'shake') hit.o.rotation.z = .045 * Math.sin(t * 41) * (t > when * .5 ? 1 : 0);
    }
    if (flash) flash.intensity = E.kind === 'lightning' ? (t > when && t < when + .5 && Math.sin((t - when) * 38) > 0 ? 90 : 0) : 90 * Math.max(0, 1 - Math.abs(t - when - .08) * 4);
    boom.forEach((o, i) => { const q = t - when, c = hit ? hit.o.position : new T.Vector3(0, 0, -1.6), a = i * 2.4, v = 1.2 + rnd(i) * 2.4; o.visible = q > 0; if (q > 0) { o.position.set(c.x + Math.cos(a) * v * q, c.y + .7 + (1 + rnd(i + 9) * 3.4) * q - 3.2 * q * q, c.z + Math.sin(a) * v * q); o.scale.setScalar(Math.max(.01, 1.5 - q * .9)); o.rotation.set(q * 5 + i, q * 4, 0); } });
  });

  // ---------------------------------------------------------------- camera
  cam = new T.PerspectiveCamera(46, canvas.width / canvas.height, .05, 90);
  ticks.forEach(f => f(when + .8)); S.updateMatrixWorld(true);  // measure in the middle of the action
  const wasVisible = hit ? hit.o.visible : true; if (hit) hit.o.visible = true;
  const boxOf = q => { const b = new T.Box3().setFromObject(q.o); if (q.figure) { const c = q.o.position, w = .5 * q.o.rig.scale.x; const lying = q.o.rig.spec && d.figures.some((f, i) => targets[`figure:${i}`] === q && (f.action === 'sleep' || f.action === 'fall')); if (!lying && q.o.rig.spec.kind === 'dragon') { b.min.x = Math.max(b.min.x, c.x - w * 1.9); b.max.x = Math.min(b.max.x, c.x + w * 1.9); } else if (!lying && !q.o.rig.legs) { b.min.x = Math.max(b.min.x, c.x - w * 1.25); b.max.x = Math.min(b.max.x, c.x + w * 1.25); } } return b; };
  const main = targets[d.focus] || targets['figure:0'] || targets['thing:0'];
  const B = main ? boxOf(main) : new T.Box3(new T.Vector3(-1, 0, -1), new T.Vector3(1, 1.8, 0));
  if (d.shot === 'wide') { for (const q of Object.values(targets)) { const b = boxOf(q); if (!q.figure && q !== main) { const c = b.getCenter(new T.Vector3()); b.min.lerp(c, .45); b.max.lerp(c, .45); } B.union(b); } B.min.y = Math.min(B.min.y, 0); B.max.y = Math.max(B.max.y, inside ? 2.3 : 2.9); }
  else if (d.shot === 'medium' && Object.keys(targets).length > 1) { const near = Object.values(targets).filter(q => q !== main).sort((a, b) => a.o.position.distanceTo(main.o.position) - b.o.position.distanceTo(main.o.position))[0]; const u = boxOf(near); if (near.o.position.distanceTo(main.o.position) < 3) B.union(u); }
  if (main && ['close', 'extreme'].includes(d.shot)) {
    if (main.figure) { const h = new T.Box3().setFromObject(main.o.rig.head); B.copy(h); B.min.y -= (h.max.y - h.min.y) * (d.shot === 'close' ? .95 : .1); }
    else if (main.near) B.min.y = B.max.y - 1.1;
  }
  if (hit) hit.o.visible = wasVisible;
  const c = B.getCenter(new T.Vector3()), size = B.getSize(new T.Vector3()), fov = cam.fov * Math.PI / 180;
  const fill = {wide: .92, medium: .8, close: .7, extreme: .86, low: .74, high: .74, over_shoulder: .7}[d.shot] ?? .8;
  const need = Math.max(size.y / (2 * Math.tan(fov / 2) * fill * .82), size.x / (2 * Math.tan(fov / 2) * cam.aspect * fill)) + size.z / 2;
  let dist = Math.max(d.shot === 'extreme' ? .9 : 1.5, need);
  const flip = rnd(d.seed) > .5 ? 1 : -1, wallish = main && !main.figure && main.g?.info.wall;
  const face = main?.figure ? main.o.rotation.y : 0;  // look at a figure rather from the side it is facing
  let az = {wide: .16, medium: .3, close: .3, extreme: .12, low: .34, high: .2, over_shoulder: .42}[d.shot] * flip; if (Math.abs(face) > .2 && Math.abs(face) < 2.6) az = Math.sign(face) * Math.max(.4, Math.abs(az)); if (wallish) az *= .45;
  const el = {wide: d.crowd ? .34 : .16, medium: .1, close: .05, extreme: .02, low: -.16, high: .62, over_shoulder: .12}[d.shot];
  if (d.shot !== 'over_shoulder' && d.shot !== 'wide' && main) {  // walk around whoever stands in the way
    const others = Object.values(targets).filter(q => q !== main && q.o.position.distanceTo(main.o.position) > .25).map(q => boxOf(q));
    const blocked = a => { const eye = new T.Vector3(c.x + Math.sin(a) * dist, c.y + Math.sin(el) * dist + .1, c.z + Math.cos(a) * dist); if (inside && Math.abs(eye.x) > half - .3) return 1.5; let n = 0; for (const s of [-.3, 0, .3]) { const to = new T.Vector3(c.x + s * size.x, c.y + .1 * size.y, c.z), ray = new T.Ray(eye, to.clone().sub(eye).normalize()), hitAt = new T.Vector3(); for (const b of others) if (ray.intersectBox(b, hitAt) && hitAt.distanceTo(eye) < to.distanceTo(eye) - .15) { n++; break; } } return n; };
    let least = blocked(az);
    const most = inside ? Math.asin(Math.min(.95, (half - .4) / dist)) : 1;
    for (const a of [-az, Math.min(.45, most), -Math.min(.45, most), .45, -.45, .7, -.7, .95, -.95]) { if (!least) break; const n = blocked(a); if (n < least) { least = n; az = a; } }
  }
  const place = (r, a, e, look) => {
    let x = look.x + Math.sin(a) * Math.cos(e) * r, y = look.y + Math.sin(e) * r, z = look.z + Math.cos(a) * Math.cos(e) * r;
    if (inside) { x = Math.max(-half + .35, Math.min(half - .35, x)); if (p.h) y = Math.min(p.h - .3, y); }
    cam.position.set(x, Math.max(.28, y), z); cam.lookAt(look);
    const drop = r * Math.tan(fov / 2) * .06;  // subject a little above the middle: captions are below it
    cam.translateY(-drop);
    cam.position.y = Math.max(.22, cam.position.y);
  };
  if (d.shot === 'over_shoulder') { const i = d.figures.findIndex((f, k) => targets[`figure:${k}`] !== main), o = i >= 0 && targets[`figure:${i}`].o; if (o) { o.home.set(c.x + Math.sin(az) * dist * .52 + flip * .5, 0, c.z + Math.cos(az) * dist * .52); if (inside) o.home.x = clampX(o.home.x, .7); o.position.copy(o.home); o.rotation.y = Math.atan2(c.x - o.home.x, c.z - o.home.z); } }
  if (['wide', 'medium'].includes(d.shot)) for (let i = 0; i < 9; i++) {  // everything that matters has to be inside the picture
    place(dist, az, el, c); cam.updateMatrixWorld(true);
    let far = 0; for (let k = 0; k < 8; k++) far = Math.max(far, Math.abs(new T.Vector3(k & 1 ? B.min.x : B.max.x, k & 2 ? B.min.y : B.max.y, k & 4 ? B.min.z : B.max.z).project(cam).x));
    if (far < .97) break; dist *= Math.min(1.25, far / .95);
  }
  const T0 = Math.max(1, d.seconds), look = c.clone(), follow = main?.figure ? main.o : null, start = follow ? follow.position.clone() : null;
  tick = t => {
    ticks.forEach(f => f(t));
    const k = Math.min(1.15, t / T0), q = look.clone();
    if (follow && ['walk', 'run', 'sneak'].includes(d.figures.find((_, i) => targets[`figure:${i}`] === main)?.action)) q.x += (follow.position.x - start.x) * .95, q.z += (follow.position.z - start.z) * .95;
    let r = dist, a = az, e = el, dx = 0;
    if (d.move === 'push_in') r *= 1.12 - .24 * k; if (d.move === 'pull_back') r *= .92 + .3 * k;
    if (d.move === 'orbit') a += flip * (-.3 + .6 * k); if (d.move === 'slide') dx = flip * (-.3 + .6 * k) * Math.min(1, r / 3);
    if (d.move === 'rise') { e += -.06 + .22 * k; } if (d.move === 'still') r *= 1.02 - .03 * k;
    q.x += dx; place(r, a, e, q);
    const sh = (d.move === 'shake' ? .02 : 0) + (E.kind === 'explosion' && t > when ? .07 * Math.max(0, 1 - (t - when)) : 0);
    if (sh) { cam.position.x += sh * Math.sin(t * 53); cam.position.y += sh * Math.sin(t * 47 + 1); }
  };
}

window.stage = {
  size(w, h) { canvas.width = w; canvas.height = h; R = new T.WebGLRenderer({canvas, antialias: true, preserveDrawingBuffer: true}); R.setSize(w, h, false); R.shadowMap.enabled = true; R.shadowMap.type = T.PCFShadowMap; R.toneMapping = T.ACESFilmicToneMapping; R.toneMappingExposure = 1.22; },
  load(d) { S?.traverse(o => { if (o.isMesh) { o.material.map?.dispose(); o.material.dispose(); } }); build(d); return true; },
  frame(t) { tick(t); R.render(S, cam); return canvas.toDataURL('image/jpeg', .92).slice(23); },
};
