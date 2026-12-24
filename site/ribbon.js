// The gap between two linked stocks as a surface. Both lines are exact index values; height is scaled to fit.
import { THREE, stage, animate } from './scene.js';

export function ribbon(canvas, r) {
  const n = r.sessions.length, all = [...r.actual, ...r.implied], lo = Math.min(...all), hi = Math.max(...all);
  const X = i => (i - (n - 1) / 2) * 1.7, Y = v => (v - lo) / (hi - lo) * 13;
  const s = stage(canvas, { fov: 30, az: 0.28, pol: 1.22, dist: 62, target: [0, 6, 0], azRange: 0.9 });
  s.scene.add(new THREE.HemisphereLight(0xffffff, 0x3a33a8, 2.2));
  const sun = new THREE.DirectionalLight(0xffffff, 1.8); sun.position.set(10, 30, 30); s.scene.add(sun);
  const line = (vals, z, color) => {
    const path = new THREE.CurvePath(), p = vals.map((v, i) => new THREE.Vector3(X(i), Y(v), z));
    for (let i = 1; i < n; i++) path.add(new THREE.LineCurve3(p[i - 1], p[i]));
    s.scene.add(new THREE.Mesh(new THREE.TubeGeometry(path, n * 8, 0.2, 10), new THREE.MeshStandardMaterial({ color, roughness: 0.4 })));
  };
  const Z = 2.6; line(r.actual, Z, 0xffffff); line(r.implied, -Z, 0xf7a600);
  const pos = [], col = [], idx = [], calm = new THREE.Color(0x6d67e4), far = new THREE.Color(0xff4f93), c = new THREE.Color();
  for (let i = 0; i < n; i++) {
    c.copy(calm).lerp(far, Math.min(1, Math.abs(r.z[i]) / 2.2) ** 1.6);
    pos.push(X(i), Y(r.actual[i]), Z, X(i), Y(r.implied[i]), -Z); col.push(c.r, c.g, c.b, c.r, c.g, c.b);
    if (i) { const a = 2 * i; idx.push(a - 2, a - 1, a, a - 1, a + 1, a); }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3)); g.setIndex(idx); g.computeVertexNormals();
  s.scene.add(new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.7, transparent: true, opacity: 0.88 })));
  const grid = new THREE.GridHelper(X(n - 1) * 2 + 4, 26, 0x5a54c4, 0x3f39ad); grid.scale.z = 0.24; grid.position.y = -1; s.scene.add(grid);
  const gate = new THREE.Mesh(new THREE.PlaneGeometry(Z * 2 + 2.4, 16), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.24, side: THREE.DoubleSide, depthWrite: false }));
  gate.rotation.y = Math.PI / 2; gate.position.y = 6.5; s.scene.add(gate);
  const balls = [Z, -Z].map((z, k) => { const b = new THREE.Mesh(new THREE.SphereGeometry(0.55, 24, 16), new THREE.MeshStandardMaterial({ color: k ? 0xf7a600 : 0xffffff })); s.scene.add(b); return b; });
  let cur = 0;
  const place = t => {
    const i = Math.min(n - 2, Math.floor(t)), f = t - i, mix = a => a[i] + (a[i + 1] - a[i]) * f;
    gate.position.x = X(t); balls[0].position.set(X(t), Y(mix(r.actual)), Z); balls[1].position.set(X(t), Y(mix(r.implied)), -Z); s.draw();
  };
  s.onresize = () => { s.dist = canvas.clientWidth > 900 ? 50 : canvas.clientWidth > 600 ? 66 : 98; };
  s.onresize(); place(0);
  return { go(to) { const from = cur; cur = to; animate(700, k => place(from + (to - from) * k)); } };
}
