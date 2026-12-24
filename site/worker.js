// Runs the same Python engine as the installed version, on the visitor's device.
const BASE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/';
let ready;
const say = (p, m) => postMessage({ type: 'progress', p, m });

async function start() {
  say(0.02, 'Downloading Python');
  const { loadPyodide } = await import(BASE + 'pyodide.mjs');
  const py = await loadPyodide({ indexURL: BASE });
  say(0.12, 'Downloading the statistics packages');
  await py.loadPackage(['numpy', 'pandas', 'scipy', 'statsmodels'], { messageCallback: () => {} });
  say(0.26, 'Loading the engine');
  const r = await fetch('data/engine.zip');
  if (!r.ok) throw new Error('The engine file could not be downloaded.');
  py.unpackArchive(await r.arrayBuffer(), 'zip', { extractDir: '/engine' });
  py.runPython('import sys, warnings\nsys.path.insert(0, "/engine")\nwarnings.simplefilter("ignore")\nfrom quantlab_pairs import web');
  return py;
}

const STEPS = { development: 'Development period', holdout: 'Final test' };
onmessage = async ({ data }) => {
  const fresh = !ready;
  try {
    ready ??= start();
    const py = await ready, base = fresh ? 0.3 : 0;
    const progress = (p, m) => { const x = /^(\w+): block (\d+) of (\d+)/.exec(m); say(base + (1 - base) * p, x ? `${STEPS[x[1]] ?? x[1]}, block ${x[2]} of ${x[3]}` : m); };
    const web = py.globals.get('web'), t0 = performance.now();
    const out = data.files ? web.run_files(JSON.stringify(data.files), JSON.stringify(data.settings), progress) : web.run_demo(JSON.stringify(data.settings), progress);
    postMessage({ type: 'done', result: JSON.parse(out), seconds: (performance.now() - t0) / 1000 });
  } catch (e) {
    if (!(e?.type)) ready = undefined; // a download failure can be retried; Python errors keep the engine
    const last = String(e?.message ?? e).trim().split('\n').pop();
    const user = /^ValueError: (.*)$/.exec(last);
    postMessage({ type: 'error', message: user ? user[1].replace(/^Invalid configuration: /, 'Check your settings: ').replace(/\[([^\]]*)\]/g, (_, x) => x.replaceAll("'", '')) + (/[.]$/.test(user[1]) ? '' : '.') : e?.type ? `The run stopped: ${last}` : 'The engine could not be downloaded. Check your connection and try again.' });
  }
};
