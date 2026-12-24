// 1,518 towers. Height is -log10(p), so ten times stronger evidence adds one step of height.
import { THREE, stage, animate, still } from './scene.js';
const UNIT = 4.4, GAPX = 1, GAPZ = 1.75;

export function city(canvas, ev, label, onPick) {
  const nd = ev.dates.length, np = ev.pairs.length;
  const height = p => Math.max(0.06, -Math.log10(p) * UNIT);
  // Pair order carries no meaning, so the strongest are placed mid-row where they are easiest to see.
  const best = ev.pairs.map((_, k) => Math.min(...ev.grid.p.map(r => r[k])));
  const order = [...best.keys()].sort((a, b) => best[a] - best[b]);
  const slot = []; order.forEach((k, i) => { slot[k] = (np >> 1) + (i % 2 ? (i + 1) >> 1 : -(i >> 1)); });
  const pass = -Math.log10(ev.lone_p) * UNIT;
  const s = stage(canvas, { fov: 28, az: 1.02, pol: 1.3, dist: 104, target: [0, 7, 0], azRange: 1.0 }, frame);
  s.scene.fog = new THREE.Fog(0x221c72, 110, 215);
  s.scene.add(new THREE.HemisphereLight(0xdcd9ff, 0x1a155c, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 2.3); sun.position.set(40, 60, 30); s.scene.add(sun);
  const geo = new THREE.BoxGeometry(0.76, 1, 1.05); geo.translate(0, 0.5, 0);
  const mesh = new THREE.InstancedMesh(geo, new THREE.MeshStandardMaterial({ roughness: 0.55 }), nd * np);
  mesh.frustumCulled = false;
  const m = new THREE.Matrix4(), low = new THREE.Color(0x4d46c9), high = new THREE.Color(0xa9a4ff), fin = new THREE.Color(0xf4f3ff), c = new THREE.Color();
  const pos = (d, k) => [(slot[k] - np / 2) * GAPX, (d - (nd - 1) / 2) * GAPZ];
  const base = i => { const d = Math.floor(i / np), p = ev.grid.p[d][i % np]; return ev.phase[d] === 'holdout' ? c.copy(fin) : c.copy(low).lerp(high, Math.min(1, -Math.log10(p) / 2.4)); };
  function grow(k) {
    for (let d = 0; d < nd; d++) for (let q = 0; q < np; q++) {
      const [x, z] = pos(d, q), wave = Math.max(0, Math.min(1, k * 1.8 - 0.8 * d / nd));
      m.makeScale(1, Math.max(0.05, height(ev.grid.p[d][q]) * wave), 1); m.setPosition(x, 0, z);
      mesh.setMatrixAt(d * np + q, m);
    }
    mesh.instanceMatrix.needsUpdate = true; s.draw();
  }
  for (let i = 0; i < nd * np; i++) mesh.setColorAt(i, base(i));
  s.scene.add(mesh);
  const W = np * GAPX + 5, D = nd * GAPZ + 4;
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(W, D), new THREE.MeshBasicMaterial({ color: 0xf7a600, transparent: true, opacity: 0.1, side: THREE.DoubleSide, depthWrite: false, blending: THREE.AdditiveBlending }));
  plane.rotation.x = -Math.PI / 2; plane.position.y = pass; s.scene.add(plane);
  const net = [];
  for (let i = 0; i <= 14; i++) { const x = (i / 14 - 0.5) * W; net.push(x, pass, -D / 2, x, pass, D / 2); }
  for (let i = 0; i <= 8; i++) { const z = (i / 8 - 0.5) * D; net.push(-W / 2, pass, z, W / 2, pass, z); }
  const netGeo = new THREE.BufferGeometry(); netGeo.setAttribute('position', new THREE.Float32BufferAttribute(net, 3));
  s.scene.add(new THREE.LineSegments(netGeo, new THREE.LineBasicMaterial({ color: 0xf7a600, transparent: true, opacity: 0.42 })));
  const rim = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints([[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => new THREE.Vector3(a * W / 2, pass, b * D / 2))), new THREE.LineBasicMaterial({ color: 0xffc247 }));
  s.scene.add(rim);
  const v = new THREE.Vector3();
  function frame(st, w, h) {
    v.set(-W / 2, pass, D / 2).project(st.camera);
    label.hidden = false;
    const wide = w > 900, x = wide ? (v.x + 1) / 2 * w + label.offsetWidth : Math.min(w - 12, Math.max(label.offsetWidth + 12, (v.x + 1) / 2 * w + label.offsetWidth / 2));
    label.style.left = x + 'px'; label.style.top = canvas.offsetTop + (1 - v.y) / 2 * h + 'px';
  }
  s.onresize = () => {
    const wide = canvas.clientWidth > 900;
    s.shift = wide ? [0.215, 0.06] : [0, 0.03]; s.dist = wide ? 128 : 150;
  };
  s.onresize();
  const ray = new THREE.Raycaster(), pt = new THREE.Vector2(); let on = -1;
  function light(i) {
    if (i === on) return;
    if (on >= 0) mesh.setColorAt(on, base(on));
    on = i;
    if (i >= 0) { mesh.setColorAt(i, c.set(0xf7a600)); onPick(Math.floor(i / np), i % np); }
    mesh.instanceColor.needsUpdate = true; s.draw();
  }
  function at(e) {
    if (s.dragging()) return;
    const b = canvas.getBoundingClientRect();
    pt.set((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2);
    ray.setFromCamera(pt, s.camera);
    const hit = ray.intersectObject(mesh)[0]; if (hit) light(hit.instanceId);
  }
  canvas.addEventListener('pointermove', e => { if (e.pointerType === 'mouse') at(e); });
  canvas.addEventListener('click', e => { if (!s.dragged) at(e); });
  const az = s.az;
  animate(2200, k => { if (!s.dragged && !s.dragging() && !still) s.az = az + 0.35 * (1 - k); grow(k); if (k === 1) mesh.computeBoundingSphere(); });
  return { focus: (d, k) => light(d * np + k) };
}
