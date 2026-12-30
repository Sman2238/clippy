// The finish of every picture: background out of focus, a soft glow around bright things, a little more colour, darker corners.
import * as T from './lib/three.js';

const VERT = 'varying vec2 v; void main() { v = uv; gl_Position = vec4(position.xy, 0., 1.); }';
const quad = (uniforms, frag, extra = {}) => new T.ShaderMaterial({uniforms, vertexShader: VERT, fragmentShader: 'varying vec2 v;\n' + frag, depthTest: false, depthWrite: false, toneMapped: false, ...extra});
const DEPTH = `uniform sampler2D tDepth; uniform float near, far, a, b, mostBlur;
float away(vec2 p) { float z = texture2D(tDepth, p).x * 2. - 1.; return 2. * near * far / (far + near - z * (far - near)); }
float soft(vec2 p) { return smoothstep(a, b, away(p)) * mostBlur; }\n`;

export function makeLook(R, w, h) {
  const opt = {type: T.HalfFloatType}, rt = new T.WebGLRenderTarget(w, h, {...opt, samples: 4});
  rt.depthTexture = new T.DepthTexture(w, h, T.UnsignedIntType);
  const lw = Math.round(w / 3), lh = Math.round(h / 3), sw = Math.round(w / 6), sh = Math.round(h / 6);
  const A = [0, 1].map(() => new T.WebGLRenderTarget(lw, lh, {...opt, depthBuffer: false})), B = [0, 1].map(() => new T.WebGLRenderTarget(sw, sh, {...opt, depthBuffer: false}));
  const depth = {tDepth: {value: rt.depthTexture}, near: {value: .05}, far: {value: 90}, a: {value: 5}, b: {value: 14}, mostBlur: {value: 1}};
  const take = quad({t: {value: rt.texture}, ...depth}, 'uniform sampler2D t;\n' + DEPTH + 'void main() { float k = max(soft(v), .001); gl_FragColor = vec4(min(texture2D(t, v).rgb, 6.) * k, k); }');
  const bright = quad({t: {value: rt.texture}}, 'uniform sampler2D t; void main() { vec3 c = min(texture2D(t, v).rgb, 5.); float l = max(c.r, max(c.g, c.b)); gl_FragColor = vec4(c * smoothstep(1.05, 2.2, l), 1.); }');
  const blur = quad({t: {value: null}, d: {value: new T.Vector2()}}, `uniform sampler2D t; uniform vec2 d;
void main() { vec4 c = texture2D(t, v) * .227; c += (texture2D(t, v + d * 1.385) + texture2D(t, v - d * 1.385)) * .316; c += (texture2D(t, v + d * 3.231) + texture2D(t, v - d * 3.231)) * .0703; gl_FragColor = c; }`);
  const last = quad({t: {value: rt.texture}, s: {value: A[0].texture}, g: {value: B[0].texture}, corner: {value: .3}, ...depth}, 'uniform sampler2D t, s, g; uniform float corner;\n' + DEPTH + `void main() {
  float k = soft(v); vec3 c = texture2D(t, v).rgb; vec4 q = texture2D(s, v);
  c = mix(c, q.rgb / max(q.a, .001), smoothstep(.05, .75, k));
  c += texture2D(g, v).rgb * .55;
  float l = dot(c, vec3(.3, .59, .11)); c = max(vec3(0.), mix(vec3(l), c, 1.14));
  vec2 p = v - .5; c *= 1. - corner * smoothstep(.12, .62, dot(p, p) * 1.5);
  gl_FragColor = vec4(c, 1.);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`, {toneMapped: true});
  const cam = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1), mesh = new T.Mesh(new T.PlaneGeometry(2, 2), last), sc = new T.Scene();
  mesh.frustumCulled = false; sc.add(mesh);
  const pass = (m, to) => { mesh.material = m; R.setRenderTarget(to); R.render(sc, cam); };
  const spread = (P, x, y, n) => { for (let i = 0; i < n; i++) { blur.uniforms.t.value = P[0].texture; blur.uniforms.d.value.set((1 + i) / x, 0); pass(blur, P[1]); blur.uniforms.t.value = P[1].texture; blur.uniforms.d.value.set(0, (1 + i) / y); pass(blur, P[0]); } };
  /** distance: to what is in focus; range: how much further the blur is complete */
  return (scene, camera, distance, {range = 7, most = 1, over = null} = {}) => {
    depth.near.value = camera.near; depth.far.value = camera.far; depth.a.value = distance + 1.1; depth.b.value = distance + 1.1 + range; depth.mostBlur.value = most;
    R.setRenderTarget(rt); R.render(scene, camera);
    pass(take, A[0]); spread(A, lw, lh, 2); pass(bright, B[0]); spread(B, sw, sh, 2); pass(last, null);
    if (over) { R.autoClear = false; R.render(over, camera); R.autoClear = true; }
  };
}
