// Shared 3D plumbing: draw only when something changed, turn by dragging, respect reduced motion.
import * as THREE from './vendor/three.module.min.js';
export { THREE };
export const still = matchMedia('(prefers-reduced-motion: reduce)').matches;

export function stage(canvas, { fov = 32, az = 0.6, pol = 1.05, dist = 60, target = [0, 0, 0], azRange = 1.1 }, onFrame = () => {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(fov, 1, 1, 600);
  const s = { az, pol, dist, target: new THREE.Vector3(...target), shift: [0, 0], scene, camera, renderer, canvas };
  let queued = false;
  s.draw = () => { if (!queued) { queued = true; requestAnimationFrame(render); } };
  function render() {
    queued = false;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const px = renderer.getPixelRatio();
    if (canvas.width !== Math.round(w * px) || canvas.height !== Math.round(h * px)) renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.setViewOffset(w, h, -s.shift[0] * w, -s.shift[1] * h, w, h);
    const r = s.dist;
    camera.position.set(s.target.x + r * Math.sin(s.pol) * Math.sin(s.az), s.target.y + r * Math.cos(s.pol), s.target.z + r * Math.sin(s.pol) * Math.cos(s.az));
    camera.lookAt(s.target);
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    onFrame(s, w, h);
  }
  let drag = null;
  canvas.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY, s.az, s.pol, false]; });
  addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = e.clientX - drag[0], dy = e.clientY - drag[1];
    if (Math.abs(dx) + Math.abs(dy) > 4) drag[4] = true;
    s.az = Math.max(az - azRange, Math.min(az + azRange, drag[2] - dx * 0.005));
    if (e.pointerType === 'mouse') s.pol = Math.max(0.5, Math.min(1.48, drag[3] - dy * 0.004));
    s.draw();
  });
  const end = () => { s.dragged = drag ? drag[4] : false; drag = null; };
  addEventListener('pointerup', end); addEventListener('pointercancel', end);
  s.dragging = () => !!(drag && drag[4]);
  new ResizeObserver(() => { s.onresize?.(); s.draw(); }).observe(canvas);
  return s;
}

export function animate(ms, step) {
  if (still) { step(1); return; }
  const t0 = performance.now();
  (function f(t) { const k = Math.min(1, Math.max(0, (t - t0) / ms)); step(1 - (1 - k) ** 3); if (k < 1) requestAnimationFrame(f); })(t0);
}
