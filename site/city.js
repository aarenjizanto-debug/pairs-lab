// One tower per pair on the chosen date. Height is -log10(p): ten times stronger evidence adds one step.
import { THREE, stage, animate, still } from './scene.js';
const UNIT = 4.6, GAP = 1.5;

export function city(canvas, ev, label, onPick) {
  const n = ev.stocks.length, ij = [];
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) ij.push([i, j]);
  const np = ij.length, same = ij.map(([i, j]) => ev.stocks[i].sector === ev.stocks[j].sector), half = (n - 1) / 2;
  const at = v => (v - half) * GAP, height = p => p === null ? 0 : Math.max(0.12, -Math.log10(p) * UNIT);
  const s = stage(canvas, { fov: 28, az: -0.62, pol: 1.27, dist: 120, target: [6, 9, -6], azRange: 0.9 }, frame);
  s.scene.fog = new THREE.Fog(0x221c72, 150, 265);
  s.scene.add(new THREE.HemisphereLight(0xdcd9ff, 0x1a155c, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 2.3); sun.position.set(-50, 60, 45); s.scene.add(sun);
  const geo = new THREE.BoxGeometry(1.08, 1, 1.08); geo.translate(0, 0.5, 0);
  const mesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ roughness: 0.55 }), np);
  mesh.frustumCulled = false; s.scene.add(mesh);
  const m = new THREE.Matrix4(), low = new THREE.Color(0x4d46c9), high = new THREE.Color(0xb3aeff), kin = new THREE.Color(0xf4f3ff), c = new THREE.Color();
  let date = 0, now = new Float32Array(np), on = -1, run = 0;
  const base = k => { const p = ev.p[date][k]; return same[k] ? c.copy(kin) : c.copy(low).lerp(high, p === null ? 0 : Math.min(1, -Math.log10(p) / 3)); };
  function put(h) {
    for (let k = 0; k < np; k++) { const [i, j] = ij[k]; m.makeScale(h[k] ? 1 : 0, Math.max(h[k], 1e-4), h[k] ? 1 : 0); m.setPosition(at(j), 0, at(i)); mesh.setMatrixAt(k, m); }
    mesh.instanceMatrix.needsUpdate = true; mesh.boundingSphere = null;
  }
  function paint() { for (let k = 0; k < np; k++) mesh.setColorAt(k, k === on ? c.set(0xf7a600) : base(k)); mesh.instanceColor.needsUpdate = true; }

  // The luck line covers the same triangle as the towers.
  const lo = at(-1.2), hi = at(n + 0.2), group = new THREE.Group(), line = 0xffc247;
  const tri = new THREE.BufferGeometry(); tri.setAttribute('position', new THREE.Float32BufferAttribute([lo, 0, lo, hi, 0, lo, hi, 0, hi], 3));
  group.add(new THREE.Mesh(tri, new THREE.MeshBasicMaterial({ color: 0xf7a600, transparent: true, opacity: 0.1, side: THREE.DoubleSide, depthWrite: false, blending: THREE.AdditiveBlending })));
  const net = []; for (let q = 1; q < 14; q++) { const v = lo + (hi - lo) * q / 14; net.push(v, 0, lo, v, 0, v, v, 0, v, hi, 0, v); }
  const ng = new THREE.BufferGeometry(); ng.setAttribute('position', new THREE.Float32BufferAttribute(net, 3));
  group.add(new THREE.LineSegments(ng, new THREE.LineBasicMaterial({ color: 0xf7a600, transparent: true, opacity: 0.4 })));
  group.add(new THREE.LineLoop(tri, new THREE.LineBasicMaterial({ color: line })));
  s.scene.add(group);

  const v = new THREE.Vector3();
  function frame(st, w, h) {
    v.set(hi, group.position.y, lo).project(st.camera);
    label.hidden = false;
    label.style.left = Math.max(12, Math.min(w - label.offsetWidth - 12, (v.x + 1) / 2 * w - label.offsetWidth / 2)) + 'px';
    label.style.top = canvas.offsetTop + (1 - v.y) / 2 * h + 'px';
  }
  s.onresize = () => { const w = canvas.clientWidth, wide = w > 900; s.shift = wide ? [0.235, 0.05] : [0, 0.03]; s.dist = wide ? 196 : 178; };
  s.onresize();

  function show(d, ms = 550) {
    date = d; const from = now.slice(), to = Float32Array.from(ev.p[d], height), y0 = group.position.y, y1 = -Math.log10(ev.lone[d]) * UNIT, id = ++run;
    paint();
    animate(ms, k => { if (id !== run) return; for (let q = 0; q < np; q++) now[q] = from[q] + (to[q] - from[q]) * k; put(now); group.position.y = y0 + (y1 - y0) * k; s.draw(); });
  }
  function light(k) { if (k === on) return; on = k; paint(); if (k >= 0) onPick(date, k); s.draw(); }
  const ray = new THREE.Raycaster(), pt = new THREE.Vector2(); let pending = null;
  function hit(e) {
    if (s.dragging()) return;
    const b = canvas.getBoundingClientRect();
    pt.set((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2);
    ray.setFromCamera(pt, s.camera);
    const got = ray.intersectObject(mesh)[0]; if (got) light(got.instanceId);
  }
  canvas.addEventListener('pointermove', e => { if (e.pointerType !== 'mouse') return; if (!pending) requestAnimationFrame(() => { const q = pending; pending = null; hit(q); }); pending = e; });
  canvas.addEventListener('click', e => { if (!s.dragged) hit(e); });
  return {
    start(d, k) { group.position.y = -Math.log10(ev.lone[d]) * UNIT; show(d, 1800); light(k); if (!still) { const az = s.az; animate(1800, q => { if (!s.dragged && !s.dragging()) s.az = az - 0.25 * (1 - q); }); } },
    date(d) { on = -1; show(d); },
    focus(d, k) { on = -1; show(d); light(k); },
  };
}
