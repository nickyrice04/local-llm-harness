
"use strict";
/* ---------- math helpers ---------- */
const M4 = {
  mul(a, b) { // a*b, column-major
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
      o[c*4+r] = a[r]*b[c*4] + a[4+r]*b[c*4+1] + a[8+r]*b[c*4+2] + a[12+r]*b[c*4+3];
    }
    return o;
  },
  persp(fov, asp, n, f) {
    const t = 1 / Math.tan(fov / 2), o = new Float32Array(16);
    o[0] = t / asp; o[5] = t; o[10] = (f + n) / (n - f); o[11] = -1;
    o[14] = 2 * f * n / (n - f);
    return o;
  },
  lookAt(e, c, up) {
    let zx = e[0]-c[0], zy = e[1]-c[1], zz = e[2]-c[2];
    let l = Math.hypot(zx, zy, zz); zx /= l; zy /= l; zz /= l;
    let xx = up[1]*zz - up[2]*zy, xy = up[2]*zx - up[0]*zz, xz = up[0]*zy - up[1]*zx;
    l = Math.hypot(xx, xy, xz); xx /= l; xy /= l; xz /= l;
    const yx = zy*xz - zz*xy, yy = zz*xx - zx*xz, yz = zx*xy - zy*xx;
    return new Float32Array([xx, yx, zx, 0,  xy, yy, zy, 0,  xz, yz, zz, 0,
      -(xx*e[0]+xy*e[1]+xz*e[2]), -(yx*e[0]+yy*e[1]+yz*e[2]), -(zx*e[0]+zy*e[1]+zz*e[2]), 1]);
  }
};

/* ---------- canvas + GL context ---------- */
const canvas = document.getElementById("c");
const gl = canvas.getContext("webgl", { antialias: true }) ||
           canvas.getContext("experimental-webgl", { antialias: true });
if (!gl) {
  document.getElementById("hud").innerHTML =
    "<b>WebGL unavailable</b> — this page needs hardware acceleration.";
  throw new Error("no webgl");
}

/* ---------- procedural planet texture (seamless in longitude) ---------- */
function mulberry32(seed) {
  return function () {
    seed |= 0; seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}
const rnd = mulberry32(1337);
const TW = 512, TH = 256;
const tex = new Uint8Array(TW * TH * 3);
const blobs = [];
for (let i = 0; i < 14; i++) {
  blobs.push({ x: rnd() * TW, y: 24 + rnd() * (TH - 48),
               r: 14 + rnd() * 34, c: rnd() < 0.35 ? "ice" : "land" });
}
for (let y = 0; y < TH; y++) {
  const lat = Math.abs(y / TH - 0.5) * 2;
  for (let x = 0; x < TW; x++) {
    let h = 0.18 + 0.10 * Math.sin(x * 0.011 + y * 0.004) +
            0.07 * Math.sin(x * 0.0023 - y * 0.009) +
            0.05 * Math.sin(x * 0.041 + y * 0.027) +
            0.04 * Math.sin(x * 0.097 - y * 0.061) +
            0.03 * Math.sin(x * 0.211 + y * 0.147);
    for (const b of blobs) {
      let dx = x - b.x; if (dx > TW / 2) dx -= TW; if (dx < -TW / 2) dx += TW;
      const dy = y - b.y, d = Math.hypot(dx, dy);
      if (d < b.r) h += (b.c === "ice" ? 0.55 : 0.42) * (1 - d / b.r);
    }
    let r, g, b;
    if (h > 0.52) { r = 236; g = 242; b = 248; }                 // ice caps
    else if (h > 0.50) { r = 222; g = 232; b = 240; }             // ice edge
    else if (h > 0.36) {                                          // land
      const t = (h - 0.36) / 0.14;
      r = 68 + 66 * t; g = 118 - 24 * t; b = 52 + 14 * t;
      if (lat > 0.62) { r = 210; g = 222; b = 232; }              // high-latitude ice
    } else if (h > 0.31) { r = 200; g = 190; b = 140; }           // shallow sea
    else { r = 16; g = 52 + 26 * h; b = 96 + 44 * h; }             // deep ocean
    const i = (y * TW + x) * 3;
    tex[i] = r; tex[i + 1] = g; tex[i + 2] = b;
  }
}

/* ---------- geometry: sphere ---------- */
const SEG = 48, RINGS = 24, RAD = 1.15;
const verts = [];
for (let r = 0; r <= RINGS; r++) {
  const phi = Math.PI * r / RINGS, sp = Math.sin(phi), cp = Math.cos(phi);
  for (let s = 0; s <= SEG; s++) {
    const th = 2 * Math.PI * s / SEG;
    verts.push(RAD * sp * Math.cos(th), RAD * cp, RAD * sp * Math.sin(th));
  }
}
const idx = [];
for (let r = 0; r < RINGS; r++) for (let s = 0; s < SEG; s++) {
  const a = r * (SEG + 1) + s, b = a + SEG + 1;
  idx.push(a, b, a + 1, b, b + 1, a + 1);
}

/* ---------- shaders ---------- */
function shader(type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS))
    throw new Error("shader: " + gl.getShaderInfoLog(s));
  return s;
}
function program(vs, fs) {
  const p = gl.createProgram();
  gl.attachShader(p, shader(gl.VERTEX_SHADER, vs));
  gl.attachShader(p, shader(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS))
    throw new Error("link: " + gl.getProgramInfoLog(p));
  return p;
}
const skyProg = program(`
attribute V3 aP; varying V3 vD;
void main(){ vD = aP; gl_Position = V4(aP, 1.0); }`, `
precision mediump float; varying V3 vD;
void main(){
  V3 d = normalize(vD);
  float h = d.y * 0.5 + 0.5;
  V3 c = mix(V3(0.012,0.014,0.034), V3(0.055,0.075,0.145), h);
  float tw = fract(sin(dot(floor(d*240.0), V3(12.9898,78.233,45.164)))*43758.5453);
  c += step(0.9975, tw) * V3(0.9, 0.95, 1.0);
  gl_FragColor = V4(c, 1.0);
}`);
const skyP = gl.getAttribLocation(skyProg, "aP");
const skyBuf = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, skyBuf);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1,-1, 1,-1,-1, -1,1,-1, 1,1,-1,
  -1,-1,1, 1,-1,1, -1,1,1, 1,1,1, -1,-1,-1, -1,-1,1, -1,1,-1, -1,1,1,
  1,-1,-1, 1,-1,1, 1,1,-1, 1,1,1, -1,-1,-1, 1,-1,-1, -1,-1,1, 1,-1,1,
  -1,1,-1, 1,1,-1, -1,1,1, 1,1,1]), gl.STATIC_DRAW);
gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, (function(){
  const ib = gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib);
  const ci = [];
  for (const f of [[0,1,2,2,1,3],[4,6,5,5,6,7],[0,4,2,2,4,6],[5,7,1,1,7,3],
                   [0,2,1,1,2,3],[4,5,6,6,5,7]]) for (const v of f) ci.push(v);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(ci), gl.STATIC_DRAW);
  return ib;
})());

const planetProg = program(`
attribute V3 aP; attribute vec2 aT;
uniform mat4 uVP; uniform mat4 uM;
varying V3 vN; varying vec2 vT;
void main(){
  vN = aP;
  vT = vec2(aT.x, 1.0 - aT.y);
  gl_Position = uVP * uM * V4(aP, 1.0);
}`, `
precision mediump float;
uniform sampler2D uTex; uniform V3 uLight; uniform float uNight;
varying V3 vN; varying vec2 vT;
void main(){
  V3 n = normalize(vN);
  V3 l = normalize(uLight);
  float d = max(dot(n, l), 0.0);
  V3 base = texture2D(uTex, vT).rgb;
  V3 col = base * (0.05 + 0.95 * d);
  col += base * 0.22 * uNight;                                   // moonlight
  float m = 1.0 - smoothstep(0.0, 0.10, d);
  col += V3(0.0, 0.55, 0.9) * m * uNight * step(0.38, base.b); // city glow on ocean
  gl_FragColor = V4(col, 1.0);
}`);
const pPos = gl.getAttribLocation(planetProg, "aP");
const pTex = gl.getAttribLocation(planetProg, "aT");
const uVP = gl.getUniformLocation(planetProg, "uVP");
const uM  = gl.getUniformLocation(planetProg, "uM");
const uL  = gl.getUniformLocation(planetProg, "uLight");
const uN  = gl.getUniformLocation(planetProg, "uNight");

const vbo = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
const ibo = gl.createBuffer();
gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);

const texId = gl.createTexture();
gl.bindTexture(gl.TEXTURE_2D, texId);
gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, TW, TH, 0, gl.RGB, gl.UNSIGNED_BYTE, tex);
gl.generateMipmap(gl.TEXTURE_2D);
gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

/* ---------- camera state ---------- */
const cam = { th: 0.7, ph: 1.15, r: 3.2, rMin: 1.7, rMax: 9 };
let spin = 0, night = false;
const btn = document.getElementById("toggle");
function setNight(on) {
  night = on;
  btn.textContent = on ? "Day" : "Night";
  btn.setAttribute("data-mode", on ? "night" : "day");
}
btn.addEventListener("click", () => setNight(!night));
addEventListener("keydown", (e) => { if (e.key === "d" || e.key === "D") setNight(!night); });

/* ---------- input: drag to orbit, wheel to zoom ---------- */
let dragging = false, lx = 0, ly = 0;
canvas.addEventListener("pointerdown", (e) => {
  dragging = true; lx = e.clientX; ly = e.clientY;
  canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener("pointermove", (e) => {
  if (!dragging) return;
  cam.th -= (e.clientX - lx) * 0.005;
  cam.ph = Math.min(2.9, Math.max(0.25, cam.ph - (e.clientY - ly) * 0.005));
  lx = e.clientX; ly = e.clientY;
});
canvas.addEventListener("pointerup", () => { dragging = false; });
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  cam.r = Math.min(cam.rMax, Math.max(cam.rMin, cam.r + e.deltaY * 0.002));
}, { passive: false });

/* ---------- render loop ---------- */
gl.enable(gl.DEPTH_TEST);
gl.clearColor(0.012, 0.014, 0.034, 1);
let last = performance.now();
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now;
  spin += dt * 0.12;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.round(innerWidth * dpr), h = Math.round(innerHeight * dpr);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w; canvas.height = h; gl.viewport(0, 0, w, h);
  }
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

  const sp = Math.sin(cam.ph), cp = Math.cos(cam.ph);
  const eye = [cam.r * sp * Math.cos(cam.th), cam.r * cp, cam.r * sp * Math.sin(cam.th)];
  const vp = M4.mul(M4.persp(1.0, w / h, 0.1, 60), M4.lookAt(eye, [0, 0, 0], [0, 1, 0]));

  gl.useProgram(skyProg);
  gl.depthMask(false);
  gl.bindBuffer(gl.ARRAY_BUFFER, skyBuf);
  gl.enableVertexAttribArray(skyP);
  gl.vertexAttribPointer(skyP, 3, gl.FLOAT, false, 0, 0);
  gl.drawElements(gl.TRIANGLES, 36, gl.UNSIGNED_SHORT, 0);
  gl.depthMask(true);

  const cs = Math.cos(spin), sn = Math.sin(spin);
  const rot = new Float32Array([cs, 0, -sn, 0,  0, 1, 0, 0,  sn, 0, cs, 0,  0, 0, 0, 1]);
  const moon = [0.7 * cs + 0.4 * sn, 0.45, -0.7 * sn + 0.4 * cs];

  gl.useProgram(planetProg);
  gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
  gl.enableVertexAttribArray(pPos);
  gl.vertexAttribPointer(pPos, 3, gl.FLOAT, false, 20, 0);
  gl.enableVertexAttribArray(pTex);
  gl.vertexAttribPointer(pTex, 2, gl.FLOAT, false, 20, 12);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
  gl.uniformMatrix4fv(uVP, false, vp);
  gl.uniformMatrix4fv(uM, false, rot);
  gl.uniform3fv(uL, moon);
  gl.uniform1f(uN, night ? 1 : 0);
  gl.drawElements(gl.TRIANGLES, idx.length, gl.UNSIGNED_SHORT, 0);

  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
