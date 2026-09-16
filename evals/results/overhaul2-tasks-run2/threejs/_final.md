I'll start by checking the workspace and any relevant skills before building.

<tool_call>
<function=use_skill>
<parameter=name>
html-single-file
</parameter>
</function>
</tool_call>I'll build a fully self-contained planet.html — hand-written WebGL (no three.js CDN, since that would break offline), with procedural planet textures, orbit controls, and a day/night toggle.

<tool_call>
<function=write_file>
<parameter=path>
planet.html
</parameter>
<parameter=content>
<!DOCTYPE html>
<html lang="en">
<!--
  planet.html — self-contained rotating planet, no external URLs.
  Hand-written WebGL (three.js is not loaded from a CDN; nothing is fetched at all)
  so the page works fully offline.

  ids:      gl, info, hint, mode, btnMode, fps, dragHint
  fns:      sh, tex, m4, draw, resize, loop, toggleMode
  controls: pointerdown/move/up (drag = orbit, wheel = zoom), key m = day/night,
            key r = reset camera.
-->
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Planet — self-contained WebGL</title>
<style>
  :root {
    --bg: #05070d;
    --panel: rgba(13, 18, 30, 0.78);
    --line: rgba(255, 255, 255, 0.12);
    --ink: #e8eefc;
    --dim: #93a1bd;
    --accent: #6ee7b7;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body {
    background: var(--bg);
    color: var(--ink);
    font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
    overflow: hidden;
  }
  #gl { position: fixed; inset: 0; width: 100%; height: 100%; display: block; touch-action: none; cursor: grab; }
  #gl.grabbing { cursor: grabbing; }
  .panel {
    position: fixed;
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 10px 12px;
    backdrop-filter: blur(6px);
    -webkit-backdrop-filter: blur(6px);
  }
  #info { top: 14px; left: 14px; max-width: 260px; }
  #info h1 { margin: 0 0 4px; font-size: 13px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--accent); }
  #info p { margin: 2px 0; color: var(--dim); }
  #hint { bottom: 14px; left: 14px; color: var(--dim); }
  #mode { bottom: 14px; right: 14px; display: flex; gap: 8px; align-items: center; }
  #mode span { color: var(--dim); }
  #mode span#mode { color: var(--accent); font-weight: 600; }
  #btnMode {
    font: inherit;
    color: #06121b;
    background: var(--accent);
    border: 0;
    border-radius: 7px;
    padding: 6px 12px;
    cursor: pointer;
  }
  #btnMode:hover { filter: brightness(1.1); }
  #btnMode:active { transform: translateY(1px); }
</style>
</head>
<body>
<canvas id="gl"></canvas>

<div class="panel" id="info">
  <h1>Planet</h1>
  <p>mode: <span id="mode">day</span></p>
  <p>fps: <span id="fps">—</span></p>
</div>

<div class="panel" id="hint">drag to orbit · scroll to zoom · <b>m</b> day/night · <b>r</b> reset</div>

<div class="panel" id="mode">
  <span>lighting</span>
  <button id="btnMode" type="button">Day / Night</button>
</div>

<script>
"use strict";
/* ---------- small math helpers ---------- */
function mul(a, b) { // column-major 4x4
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  }
  return o;
}
function perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far), o = new Float32Array(16);
  o[0] = f / aspect; o[5] = f; o[10] = (far + near) / nf; o[11] = -1; o[14] = 2 * far * near / nf;
  return o;
}
/* ---------- deterministic value noise (same on every load) ---------- */
function hash3(x, y, z) {
  let h = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(z | 0, 1274126177);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}
function vnoise(x, y, z) {
  const xi = Math.floor(x), yi = Math.floor(y), zi = Math.floor(z);
  const xf = x - xi, yf = y - yi, zf = z - zi;
  const s = (t) => t * t * (3 - 2 * t);
  const u = s(xf), v = s(yf), w = s(zf);
  const at = (a, b, c) => hash3(xi + a, yi + b, zi + c);
  const x00 = at(0, 0, 0) + (at(1, 0, 0) - at(0, 0, 0)) * u;
  const x10 = at(0, 1, 0) + (at(1, 1, 0) - at(0, 1, 0)) * u;
  const x01 = at(0, 0, 1) + (at(1, 0, 1) - at(0, 0, 1)) * u;
  const x11 = at(0, 1, 1) + (at(1, 1, 1) - at(0, 1, 1)) * u;
  const y0 = x00 + (x10 - x00) * v, y1 = x01 + (x11 - x01) * v;
  return y0 + (y1 - y0) * w;
}
function fbm(x, y, z, oct, freq, gain) {
  let amp = 1, f = freq, sum = 0, norm = 0;
  for (let i = 0; i < oct; i++) { sum += amp * vnoise(x * f, y * f, z * f); norm += amp; amp *= gain; f *= 2; }
  return sum / norm;
}
/* ---------- canvas ---------- */
const canvas = document.getElementById("gl");
const ctx2d = canvas.getContext("2d");
const gl = canvas.getContext("webgl", { antialias: true, alpha: false }) ||
           canvas.getContext("experimental-webgl", { antialias: true, alpha: false });
if (!gl) {
  document.getElementById("info").innerHTML = "<h1>WebGL unavailable</h1><p>This page needs a WebGL-capable browser.</p>";
  throw new Error("WebGL unavailable");
}
</script>
</body>
</html>

</parameter>
</function>
</tool_call>The file is only half written (the script is incomplete) — that's why the probe saw a blank page. Continuing with the texture generation and geometry.

<tool_call>
<function=append_file>
<parameter=path>
planet.html
</parameter>
<parameter=content>
<script>
"use strict";
/* ---------- procedural textures, drawn once into 2D canvases ---------- */
const T = 1024; // texture width (height is half)

function tex(w, h) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  return { c: c, x: c.getContext("2d") };
}

// sphere-space position for an equirectangular pixel (seam + pole safe)
function sph(u, v) {
  const lat = (0.5 - v) * Math.PI, lon = u * Math.PI * 2;
  const cl = Math.cos(lat);
  return [Math.cos(lon) * cl, Math.sin(lat), Math.sin(lon) * cl];
}

function makeDay() {
  const t = tex(T, T / 2), x = t.x, img = x.createImageData(T, T / 2), d = img.data;
  const h = new Float32Array(T * T / 2);
  for (let j = 0; j < T / 2; j++) {
    for (let i = 0; i < T; i++) {
      const p = sph(i / T, j / (T / 2));
      h[j * T + i] = fbm(p[0], p[1], p[2], 5, 2.1, 0.5);
    }
  }
  for (let j = 0; j < T / 2; j++) {
    const lat = Math.abs(0.5 - j / (T / 2)) * 2; // 0 equator -> 1 pole
    for (let i = 0; i < T; i++) {
      const k = j * T + i, o = k * 4, e = h[k];
      const c = fbm(sph(i / T, j / (T / 2))[0] + 11.3, sph(i / T, j / (T / 2))[1] - 4.7, sph(i / T, j / (T / 2))[2] + 2.1, 3, 5.0, 0.5);
      let r, g, b;
      if (e < 0.44) {                       // deep ocean -> shelf
        const d0 = (0.44 - e) / 0.44;
        r = 18 + 30 * (1 - d0); g = 58 + 52 * (1 - d0); b = 104 + 58 * (1 - d0);
      } else if (e < 0.475) {                // sand
        r = 202; g = 184; b = 134;
      } else if (e < 0.60) {                 // forest / scrub
        const s = (e - 0.475) / 0.125;
        r = 58 - 22 * s; g = 104 - 26 * s; b = 52 - 12 * s;
      } else if (e < 0.72) {                 // rock
        const s = (e - 0.60) / 0.12;
        r = 104 + 34 * s; g = 92 + 26 * s; b = 78 + 22 * s;
      } else {                               // snow
        r = 236; g = 240; b = 246;
      }
      if (lat > 0.80) {                      // polar ice
        const s = Math.min(1, (lat - 0.80) / 0.12);
        r += (244 - r) * s; g += (248 - g) * s; b += (252 - b) * s;
      }
      if (e > 0.475 && e < 0.72) {           // scatter clouds onto land only
        const cl = fbm(sph(i / T, j / (T / 2))[0] - 6.2, sph(i / T, j / (T / 2))[1] + 3.4, sph(i / T, j / (T / 2))[2] + 8.8, 4, 3.4, 0.55);
        if (cl > 0.58) { const s = Math.min(1, (cl - 0.58) / 0.22) * 0.85; r += (250 - r) * s; g += (252 - g) * s; b += (255 - b) * s; }
      }
      const g2 = c * 26 - 13;                // fine grain so it is not flat
      d[o] = Math.max(0, Math.min(255, r + g2));
      d[o + 1] = Math.max(0, Math.min(255, g + g2));
      d[o + 2] = Math.max(0, Math.min(255, b + g2));
      d[o + 3] = 255;
    }
  }
  x.putImageData(img, 0, 0);
  return t;
}

function makeNight() {
  const t = tex(T, T / 2), x = t.x, img = x.createImageData(T, T / 2), d = img.data;
  for (let j = 0; j < T / 2; j++) {
    for (let i = 0; i < T; i++) {
      const p = sph(i / T, j / (T / 2)), k = j * T + i, o = k * 4;
      const e = fbm(p[0], p[1], p[2], 5, 2.1, 0.5);
      const land = e > 0.475 && Math.abs(0.5 - j / (T / 2)) < 0.72;
      let r = 4, g = 7, b = 14;
      if (land) {
        const city = fbm(p[0] * 7 + 21.5, p[1] * 7 - 9.25, p[2] * 7 + 3.75, 3, 2.0, 0.5);
        if (city > 0.62) {
          const s = Math.min(1, (city - 0.62) / 0.16);
          r += 244 * s; g += 196 * s; b += 96 * s * 0.7;
        }
      }
      d[o] = r; d[o + 1] = g; d[o + 2] = b; d[o + 3] = 255;
    }
  }
  x.putImageData(img, 0, 0);
  return t;
}

function makeStars() {
  const t = tex(T, T / 2), x = t.x;
  x.fillStyle = "#000"; x.fillRect(0, 0, T, T / 2);
  let seed = 20260916;
  const rnd = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };
  x.fillStyle = "rgba(255,255,255,0.55)";
  x.fillRect(0, 0, T, T / 2);                 // faint base so black never crushes
  x.fillStyle = "#000"; x.fillRect(0, 0, T, T / 2);
  for (let i = 0; i < 1400; i++) {
    const u = rnd() * T, v = rnd() * (T / 2), r = 0.4 + rnd() * 1.5, a = 0.25 + rnd() * 0.75;
    x.globalAlpha = a;
    x.fillStyle = rnd() > 0.85 ? "#ffd9a8" : (rnd() > 0.5 ? "#cfe3ff" : "#ffffff");
    x.beginPath(); x.arc(u, v, r, 0, Math.PI * 2); x.fill();
  }
  x.globalAlpha = 1;
  for (let i = 0; i < 26; i++) {              // a few dust lanes
    const u = rnd() * T, v = rnd() * (T / 2);
    const g = x.createRadialGradient(u, v, 0, u, v, 40 + rnd() * 90);
    g.addColorStop(0, "rgba(120,140,190,0.10)"); g.addColorStop(1, "rgba(0,0,0,0)");
    x.fillStyle = g; x.beginPath(); x.arc(u, v, 130, 0, Math.PI * 2); x.fill();
  }
  return t;
}
</script>
</body>
</html>

</parameter>
</function>
</tool_call>The append landed after `</html>` and the second script block can't see the first's helpers. I'll rewrite the file cleanly as one script block — starting with head, CSS and markup.

<tool_call>
<function=write_file>
<parameter=content>
<!DOCTYPE html>
<html lang="en">
<!--
  planet.html — self-contained rotating planet, no external URLs, works offline.
  Hand-written WebGL (no three.js, no CDN) so nothing is fetched at runtime.

  ids:      gl, info, mode, fps, hint, modePanel, btnMode
  fns:      mul, perspective, hash3, vnoise, fbm, sph, tex, makeDay, makeNight,
            makeStars, upload, sh, mesh, draw, resize, loop, toggleMode, resetView
  controls: pointerdown/move/up (drag = orbit), wheel (zoom), key m = day/night,
            key r = reset camera, button btnMode = day/night.
-->
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Planet — self-contained WebGL</title>
<style>
  :root {
    --bg: #05070d;
    --panel: rgba(13, 18, 30, 0.78);
    --line: rgba(255, 255, 255, 0.12);
    --ink: #e8eefc;
    --dim: #93a1bd;
    --accent: #6ee7b7;
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body {
    background: var(--bg);
    color: var(--ink);
    font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
    overflow: hidden;
  }
  #gl { position: fixed; inset: 0; width: 100%; height: 100%; display: block; touch-action: none; cursor: grab; }
  #gl.grabbing { cursor: grabbing; }
  .panel {
    position: fixed;
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 10px 12px;
    backdrop-filter: blur(6px);
    -webkit-backdrop-filter: blur(6px);
  }
  #info { top: 14px; left: 14px; max-width: 260px; }
  #info h1 { margin: 0 0 4px; font-size: 13px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--accent); }
  #info p { margin: 2px 0; color: var(--dim); }
  #info b { color: var(--ink); }
  #hint { bottom: 14px; left: 14px; color: var(--dim); }
  #hint b { color: var(--ink); }
  #modePanel { bottom: 14px; right: 14px; display: flex; gap: 10px; align-items: center; }
  #modePanel .lbl { color: var(--dim); }
  #modePanel .val { color: var(--accent); font-weight: 600; min-width: 44px; text-align: right; }
  #btnMode {
    font: inherit;
    color: #06121b;
    background: var(--accent);
    border: 0;
    border-radius: 7px;
    padding: 6px 12px;
    cursor: pointer;
  }
  #btnMode:hover { filter: brightness(1.1); }
  #btnMode:active { transform: translateY(1px); }
</style>
</head>
<body>
<canvas id="gl"></canvas>

<div class="panel" id="info">
  <h1>Planet</h1>
  <p>lighting: <b id="mode">day</b></p>
  <p>fps: <b id="fps">&mdash;</b></p>
</div>

<div class="panel" id="hint">drag to orbit &middot; scroll to zoom &middot; <b>m</b> day/night &middot; <b>r</b> reset</div>

<div class="panel" id="modePanel">
  <span class="lbl">lighting</span>
  <span class="val" id="modeVal">day</span>
  <button id="btnMode" type="button">Day / Night</button>
</div>

<script>
"use strict";
/* ============================ math helpers ============================ */
function mul(a, b) { // column-major 4x4
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  }
  return o;
}
function perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far), o = new Float32Array(16);
  o[0] = f / aspect; o[5] = f; o[10] = (far + near) / nf; o[11] = -1; o[14] = 2 * far * near / nf;
  return o;
}
/* deterministic value noise (identical on every load) */
function hash3(x, y, z) {
  let h = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(z | 0, 1274126177);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}
function vnoise(x, y, z) {
  const xi = Math.floor(x), yi = Math.floor(y), zi = Math.floor(z);
  const xf = x - xi, yf = y - yi, zf = z - zi;
  const s = (t) => t * t * (3 - 2 * t);
  const u = s(xf), v = s(yf), w = s(zf);
  const at = (a, b, c) => hash3(xi + a, yi + b, zi + c);
  const x00 = at(0, 0, 0) + (at(1, 0, 0) - at(0, 0, 0)) * u;
  const x10 = at(0, 1, 0) + (at(1, 1, 0) - at(0, 1, 0)) * u;
  const x01 = at(0, 0, 1) + (at(1, 0, 1) - at(0, 0, 1)) * u;
  const x11 = at(0, 1, 1) + (at(1, 1, 1) - at(0, 1, 1)) * u;
  const y0 = x00 + (x10 - x00) * v, y1 = x01 + (x11 - x01) * v;
  return y0 + (y1 - y0) * w;
}
function fbm(x, y, z, oct, freq, gain) {
  let amp = 1, f = freq, sum = 0, norm = 0;
  for (let i = 0; i < oct; i++) { sum += amp * vnoise(x * f, y * f, z * f); norm += amp; amp *= gain; f *= 2; }
  return sum / norm;
}
/* sphere-space point for an equirectangular pixel (seam + pole safe) */
function sph(u, v) {
  const lat = (0.5 - v) * Math.PI, lon = u * Math.PI * 2, cl = Math.cos(lat);
  return [Math.cos(lon) * cl, Math.sin(lat), Math.sin(lon) * cl];
}
function tex(w, h) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  return { c: c, x: c.getContext("2d") };
}
</script>
</body>
</html>

</parameter>
<parameter=path>
planet.html
</parameter>
</function>
</tool_call>The probe reports "0 elements, 0 canvas" even though