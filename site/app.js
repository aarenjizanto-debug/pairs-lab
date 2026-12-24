import { tradeCost } from './calc.js';

const $ = id => document.getElementById(id);
const NS = 'http://www.w3.org/2000/svg';
// Text always goes in as text nodes: file contents and stock names never become markup.
function h(tag, attrs = {}, ...kids) {
  const svg = tag.startsWith('svg:'), e = svg ? document.createElementNS(NS, tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? '' : v);
  e.append(...kids.flat().filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
const inr = (v, dp = 0, sign = false) => { const a = Math.abs(v), t = a.toLocaleString('en-IN', { minimumFractionDigits: dp, maximumFractionDigits: dp }); const zero = !/[1-9]/.test(t); return (zero ? '' : v < 0 ? '−' : sign ? '+' : '') + '₹' + t; };
const pct = (v, dp = 2, sign = false) => v === null || v === undefined ? 'N/A' : `${!/[1-9]/.test((100 * v).toFixed(dp)) ? '' : v < 0 ? '−' : sign ? '+' : ''}${Math.abs(100 * v).toFixed(dp)}%`;
const num = (v, dp = 2) => v === null || v === undefined ? 'N/A' : (v < 0 ? '−' : '') + Math.abs(v).toFixed(dp);
const pval = p => p < 0.0001 ? p.toFixed(6) : p < 0.001 ? p.toFixed(5) : p.toFixed(p < 0.1 ? 4 : 2);
const day = s => s ? new Date(s + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : 'N/A';
const tone = v => v > 0.005 ? 'up' : v < -0.005 ? 'down' : '';
const many = (n, w) => `${n.toLocaleString('en-IN')} ${w}${n === 1 ? '' : 's'}`;

const WHY = {
  adjusted_p_above_alpha: 'the evidence was too weak once luck was accounted for',
  hedge_ratio_unstable: 'the link changed too much between the first and second half',
  half_life_out_of_range: 'the gap closed too fast or too slowly to trade',
  half_window_beta_not_positive: 'the stocks did not move the same way in both halves',
  beta_out_of_range: 'the hedge ratio was too extreme',
  X_level_looks_stationary: 'one price series did not wander the way the test needs',
  Y_level_looks_stationary: 'one price series did not wander the way the test needs',
};
const EXIT = { convergence: 'the gap closed', stop: 'the gap hit the stop', time_exit: 'it reached the 20-session limit', block_exit: 'its 63-session trading block ended',
  drawdown_halt: 'the 5% drawdown rule stopped trading', exposure_breach: 'an exposure limit was passed', margin_shortfall: 'free cash ran short', missing_leg: 'one side could not be filled', delisting: 'a stock was delisted', quarantined_data: 'the price data became unreliable' };

/* ---------- line chart ---------- */
function lineChart({ days, series, base, label, fmt }) {
  const W = 760, H = 300, L = 86, R = 10, T = 12, B = 30, all = [...series.flatMap(s => s.v), base];
  let lo = Math.min(...all), hi = Math.max(...all); if (hi - lo < 1) { lo -= 10000; hi += 10000; }
  const raw = (hi - lo) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map(m => m * mag).find(v => v >= raw);
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const x = i => L + i / (days.length - 1) * (W - L - R), y = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const svg = h('svg:svg', { viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img', 'aria-label': label });
  for (let v = lo; v <= hi + step / 2; v += step) svg.append(h('svg:line', { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: '#d9d8ec' }), h('svg:text', { x: L - 10, y: y(v) + 4, 'text-anchor': 'end' }, fmt(v)));
  for (let k = 0; k < 4; k++) { const i = Math.round(k / 3 * (days.length - 1)); svg.append(h('svg:text', { x: x(i), y: H - 6, 'text-anchor': k === 0 ? 'start' : k === 3 ? 'end' : 'middle' }, day(days[i]))); }
  svg.append(h('svg:line', { x1: L, x2: W - R, y1: y(base), y2: y(base), stroke: '#8d8ab5', 'stroke-dasharray': '6 5', 'stroke-width': 1.5 }));
  for (const s of series) svg.append(h('svg:polyline', { points: s.v.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' '), fill: 'none', stroke: s.color, 'stroke-width': s.w ?? 2.5, 'stroke-dasharray': s.dash, 'stroke-linejoin': 'round' }));
  const cur = h('svg:line', { y1: T, y2: H - B, stroke: '#17143f', opacity: 0 }), out = h('p', { class: 'note' }, 'Point at the chart to read a day.');
  svg.append(cur);
  svg.addEventListener('pointermove', e => {
    const b = svg.getBoundingClientRect(), i = Math.max(0, Math.min(days.length - 1, Math.round(((e.clientX - b.left) / b.width * W - L) / (W - L - R) * (days.length - 1))));
    cur.setAttribute('x1', x(i)); cur.setAttribute('x2', x(i)); cur.setAttribute('opacity', 0.5);
    out.textContent = `${day(days[i])}: ` + series.map(s => `${s.name.toLowerCase()} ${fmt(s.v[i])}`).join(', ');
  });
  return h('div', {}, h('div', { class: 'key' }, series.map(s => h('span', {}, h('i', { style: `border-color:${s.color};border-top-style:${s.dash ? 'dotted' : 'solid'}` }), s.name)), h('span', {}, h('i', { style: 'border-color:#8d8ab5;border-top-style:dashed' }), 'Cash')), svg, out);
}

/* ---------- backtest results ---------- */
const HEAD = { positive_both: 'Yes. It made money, even with costs doubled.', positive_cost_sensitive: 'Only just. It made money, but not with costs doubled.', negative_after_costs: 'No. It lost money after costs.',
  no_qualifying_pairs: 'No answer. No pair passed the test, so nothing was traded.', no_signals: 'No answer. Pairs passed, but no gap was wide enough to trade.', blocked_transactions: 'No answer. Every trade was blocked by a limit.',
  incomplete: 'No clean answer. A position could not be closed.', no_final_test: 'No final test. This history is too short, so only a trial run was possible.' };

function explain(t, fills) {
  const long = t.direction === 'long_spread', [buy, qb, sell, qs] = long ? [t.y, t.qty_y, t.x, t.qty_x] : [t.x, t.qty_x, t.y, t.qty_y];
  return h('div', { class: 'explain' },
    h('p', {}, h('strong', {}, `Trade ${t.trade_id}: ${t.y} and ${t.x}`)),
    h('p', {}, `The pair passed on ${day(t.formation_cutoff)} with an adjusted p-value of ${t.p_adjusted.toPrecision(2)}, from ${many(t.family_size, 'pair')} tested.`),
    h('p', {}, `At the close on ${day(t.decision_session)} the gap was ${num(t.entry_z)}. The next morning it bought ${Math.abs(qb).toLocaleString('en-IN')} ${buy} and shorted ${Math.abs(qs).toLocaleString('en-IN')} ${sell}.`),
    fills.map(f => h('p', {}, `${day(f.session)}: ${f.side === 'BUY' ? 'bought' : 'sold'} ${f.qty.toLocaleString('en-IN')} ${f.security_id} at ${inr(f.exec_price, 2)} (open ${inr(f.ref_price, 2)}), fee ${inr(f.fee_total, 2)}.`)),
    h('p', {}, `It closed because ${EXIT[t.exit_reason] ?? String(t.exit_reason).replaceAll('_', ' ')}.`),
    h('p', {}, `${inr(t.gross_pnl, 2, true)} before costs, less slippage ${inr(t.execution_drag, 2)}, fees ${inr(t.explicit_fees, 2)} and borrowing ${inr(t.borrow_cost, 2)}, leaves `, h('strong', { class: tone(t.net_pnl) }, inr(t.net_pnl, 2, true)), '.'));
}

function csv(rows) {
  const cols = Object.keys(rows[0]), cell = v => { let s = v === null ? '' : String(v); if (/^[=+@\t]/.test(s) || (/^-/.test(s) && isNaN(s))) s = "'" + s; return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s; };
  return [cols.join(','), ...rows.map(r => cols.map(c => cell(r[c])).join(','))].join('\n');
}
function save(name, text) { const u = URL.createObjectURL(new Blob([text], { type: 'text/csv' })), a = h('a', { href: u, download: name }); a.click(); setTimeout(() => URL.revokeObjectURL(u), 1000); }

function render(r, note) {
  const p = r.holdout ?? r.development, m = p.metrics, demo = r.mode === 'Synthetic demo', trades = p.trades ?? [], body = [];
  body.push(h('p', { class: demo ? 'tag' : 'tag real' }, demo ? `Fictional market ${r.seed}. Links were planted in it, so a profit here proves only that the software works.` : 'Your files. Borrowing, fees and slippage are assumptions.'));
  body.push(h('p', { class: 'verdict' }, (demo ? 'On made-up prices: ' + HEAD[r.verdict.code][0].toLowerCase() + HEAD[r.verdict.code].slice(1) : HEAD[r.verdict.code])));
  if (r.verdict.limited_evidence.length && m.round_trips) body.push(h('p', { class: 'hint' }, `Weak evidence: ${r.verdict.limited_evidence.join('; ')}.`));
  if (note) body.push(h('p', { class: 'hint' }, note));
  const fig = (a, b, c = '') => h('div', {}, h('dt', {}, a), h('dd', { class: c }, b));
  body.push(h('dl', { class: 'figures' },
    fig('Result after costs', inr(m.net_pnl, 0, true), tone(m.net_pnl)), fig('Return', pct(m.total_return, 2, true), tone(m.net_pnl)),
    fig('Before costs', inr(m.gross_pnl, 0, true)), fig('Costs', inr(m.total_cost)), fig('With costs doubled', inr(p.doubled_costs_net, 0, true), tone(p.doubled_costs_net)),
    fig('Trades', String(m.round_trips)), fig('Worst fall', pct(m.max_drawdown)), fig('Sharpe ratio', num(m.sharpe)), fig('Trades that made money', pct(m.win_rate, 0))));
  body.push(h('h3', {}, r.holdout ? `Final test, ${day(m.start)} to ${day(m.end)}` : `Trial run, ${day(m.start)} to ${day(m.end)}`),
    lineChart({ days: p.daily.session, base: m.starting_capital, fmt: v => inr(v), label: `Portfolio value from ${inr(m.starting_capital)} to ${inr(m.ending_equity)} after costs`,
      series: [{ name: 'Before costs', v: p.daily.gross_equity, color: '#b8145a', dash: '2 5' }, { name: 'After costs', v: p.daily.equity, color: '#221c72' }] }));
  if (trades.length) {
    const slot = h('div', { 'aria-live': 'polite' }), rows = trades.map(t => { const tr = h('tr', {}, h('td', {}, h('button', { type: 'button', onclick: () => pick(t, tr) }, t.trade_id)), h('td', { class: 'l' }, `${t.y} / ${t.x}`), h('td', {}, day(t.entry_session)), h('td', {}, day(t.exit_session)), h('td', {}, String(t.held_sessions)), h('td', {}, inr(t.gross_pnl, 0, true)), h('td', { class: tone(t.net_pnl) }, inr(t.net_pnl, 0, true))); return tr; });
    const pick = (t, tr) => { rows.forEach(x => x.removeAttribute('aria-selected')); tr.setAttribute('aria-selected', 'true'); slot.replaceChildren(explain(t, p.fills.filter(f => f.trade_id === t.trade_id))); };
    body.push(h('h3', {}, 'Trades'), h('p', { class: 'hint' }, 'Select a trade to see exactly what it did.'),
      h('div', { class: 'scroll tall', tabindex: 0, role: 'region', 'aria-label': 'Trades' }, h('table', {}, h('thead', {}, h('tr', {}, ['Trade', 'Pair', 'Opened', 'Closed', 'Sessions', 'Before costs', 'After costs'].map(t => h('th', { scope: 'col', class: t === 'Pair' ? 'l' : null }, t)))), h('tbody', {}, rows))), slot,
      h('div', { class: 'more' }, h('button', { type: 'button', class: 'btn quiet', onclick: () => save('trades.csv', csv(trades)) }, 'Download trades'), h('button', { type: 'button', class: 'btn quiet', onclick: () => save('fills.csv', csv(p.fills)) }, 'Download fills')));
  }
  const issues = Object.entries(r.data_issues ?? {});
  if (issues.length) body.push(h('h3', {}, 'Problems found in the prices'), h('p', {}, issues.map(([k, n]) => `${k.replaceAll('_', ' ')}: ${n}`).join(', ') + '. Affected rows were left out, never filled in.'));
  if (r.holdout) { const d = r.development.metrics; body.push(h('p', { class: 'note' }, `Development period: ${inr(d.net_pnl, 0, true)} over ${many(d.round_trips, 'trade')}. It is shown for context and is not evidence.`)); }
  $('result-body').replaceChildren(...body);
}

let worker, busy = false;
function setBusy(on) { busy = on; $('run-progress').hidden = !on; $('run').textContent = on ? 'Running' : 'Run backtest'; $('run').setAttribute('aria-disabled', on); $('result-body').style.opacity = on ? 0.35 : 1; }
function ensure() {
  if (worker) return worker;
  worker = new Worker('worker.js', { type: 'module' });
  worker.onmessage = ({ data: d }) => {
    if (d.type === 'progress') { $('run-bar').value = d.p; $('run-step').textContent = d.m; return; }
    setBusy(false);
    if (d.type === 'error') { $('run-error').textContent = d.message; return; }
    $('first-note').hidden = true; render(d.result, `Calculated on this device in ${d.seconds.toFixed(0)} seconds.`);
    $('run-status').textContent = `Finished. ${HEAD[d.result.verdict.code]}`; $('result').scrollIntoView({ block: 'start' });
  };
  worker.onerror = () => { setBusy(false); worker = null; $('run-error').textContent = 'This browser could not start the engine. Try a current version of Chrome, Edge, Firefox or Safari.'; };
  return worker;
}
$('cancel').onclick = () => { worker?.terminate(); worker = null; setBusy(false); $('run-status').textContent = 'Stopped'; };
for (const r of document.querySelectorAll('[name=src]')) r.onchange = () => { $('f-demo').hidden = r.value !== 'demo'; $('f-files').hidden = r.value === 'demo'; };
$('run-form').addEventListener('submit', async e => {
  e.preventDefault(); if (busy) return;
  const err = $('run-error'); err.textContent = '';
  const bad = [...e.target.querySelectorAll('input[type=number]')].find(i => !i.closest('[hidden]') && !i.validity.valid && !i.validity.stepMismatch || i.value === '');
  if (bad) { err.textContent = `${document.querySelector(`label[for=${bad.id}]`).textContent}: enter a number from ${bad.min} ${bad.max ? 'to ' + bad.max : 'up'}.`; bad.focus(); return; }
  const v = id => Number($(id).value), settings = { capital: v('capital'), entry_z: v('entry_z'), exit_z: v('exit_z'), fee_bps: v('fee_bps'), slippage_bps: v('slippage_bps'), borrow_rate: v('borrow_rate') / 100 };
  const msg = { settings };
  if (e.target.src.value === 'files') {
    const fs = [...$('files').files];
    if (!fs.some(f => f.name === 'prices.csv')) { err.textContent = 'Choose a file named prices.csv.'; $('files').focus(); return; }
    if (fs.reduce((a, f) => a + f.size, 0) > 20 * 1048576) { err.textContent = 'These files are over 20 MB. Try fewer stocks or a shorter history.'; return; }
    msg.files = Object.fromEntries(await Promise.all(fs.map(async f => [f.name, await f.text()])));
  } else settings.seed = v('seed');
  $('run-bar').value = 0; $('run-step').textContent = 'Starting'; setBusy(true); $('run-status').textContent = 'Running';
  ensure().postMessage(msg);
});

/* ---------- stocks and pairs ---------- */
const swap = (list, up) => list.sort((a, b) => { const [x, y] = [a.key, b.key]; if (x === null || y === null) return (x === null) - (y === null); return (x < y ? -1 : x > y ? 1 : 0) * (up ? 1 : -1); });
// A sortable table. cols: [title, value for sorting, cell contents, css class, start descending]
function sortable(table, cols, rows, first, up) {
  let col = first, asc = up;
  const heads = cols.map(([t, , , cls, desc], c) => h('th', { scope: 'col', class: cls }, h('button', { type: 'button', onclick: () => { asc = col === c ? !asc : !desc; col = c; draw(); } }, t)));
  table.tHead.append(h('tr', {}, heads));
  function draw() {
    heads.forEach((th, c) => { if (c === col) th.setAttribute('aria-sort', asc ? 'ascending' : 'descending'); else th.removeAttribute('aria-sort'); });
    const { list, limit = Infinity, empty } = rows(), sorted = swap(list.map(r => ({ r, key: cols[col][1](r) })), asc).slice(0, limit);
    table.tBodies[0].replaceChildren(...(sorted.length ? sorted.map(({ r }) => h('tr', { 'data-k': r.k }, cols.map(([, , cell, cls]) => h('td', { class: cls }, cell(r))))) : [h('tr', {}, h('td', { colspan: cols.length }, empty))]));
  }
  draw(); return draw;
}
const pairIndex = n => (a, b) => { const [i, j] = a < b ? [a, b] : [b, a]; return i * n - i * (i + 1) / 2 + j - i - 1; };
const reasons = (ev, det, d, k) => [...new Set(det.codes.filter((_, b) => det.why[d][k] >> b & 1).map(c => WHY[c]))];
const lead = (ev, det, d, k) => det.why[d][k] & 1 << det.codes.indexOf('adjusted_p_above_alpha') ? `It failed because ${reasons(ev, det, d, k)[0]}.` : `It crossed the luck line, then failed because ${reasons(ev, det, d, k)[0]}.`;
const sectorSelect = (ev, sel) => { for (const g of [...new Set(ev.stocks.map(s => s.sector))]) sel.append(h('optgroup', { label: g }, ev.stocks.map((s, i) => s.sector === g ? h('option', { value: i }, s.name) : null))); };

function stocks(ev, prof) {
  const all = ev.stocks.map((s, k) => ({ k, ...s, ...prof.stocks[s.id] })), sec = $('ssec');
  sec.append(...[...new Set(ev.stocks.map(s => s.sector))].map(g => h('option', { value: g }, g)));
  const draw = sortable($('stock-table'), [
    ['Stock', r => r.name.toLowerCase(), r => h('a', { href: `stocks/${r.slug}.html` }, r.name)], ['Sector', r => r.sector, r => r.sector, 'l'],
    ['Last 252 sessions', r => r.r12, r => h('span', { class: tone(r.r12) }, pct(r.r12, 1, true)), null, true], ['Yearly volatility', r => r.vol, r => pct(r.vol, 0)],
    ['Worst fall', r => r.mdd, r => pct(r.mdd, 0)], ['Moves most like', r => r.alike.length ? ev.stocks[r.alike[0][0]].name : null, r => r.alike.length ? ev.stocks[r.alike[0][0]].name : 'N/A', 'l'], ['Best p-value', r => r.closest[0][2], r => pval(r.closest[0][2])],
  ], () => { const q = $('sq').value.trim().toLowerCase(); return { list: all.filter(r => (!sec.value || r.sector === sec.value) && (!q || `${r.name} ${r.id} ${r.about}`.toLowerCase().includes(q))), empty: ev.excluded.some(x => q && x.toLowerCase().includes(q)) ? 'That stock is left out because its true past prices could not be rebuilt from our source.' : 'No stock matches. Try a name like Cipla, or choose All sectors.' }; }, 0, true);
  $('sq').oninput = draw; sec.onchange = draw;
  $('stock-note').textContent = `Figures to ${day(prof.as_of)}, dividends included. Worst fall is since December 2018. Past returns say nothing about future ones.`;
}

function pairs(ev, det, cityRef) {
  const n = ev.stocks.length, idx = pairIndex(n), info = [];
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
    const k = info.length, ps = ev.p.map(r => r[k]), got = ps.filter(p => p !== null), best = got.length ? Math.min(...got) : null;
    info.push({ k, i, j, name: `${ev.stocks[i].name} and ${ev.stocks[j].name}`, find: `${ev.stocks[i].name} ${ev.stocks[i].id} ${ev.stocks[j].name} ${ev.stocks[j].id}`.toLowerCase(), same: ev.stocks[i].sector === ev.stocks[j].sector, best, tested: got.length, under: got.filter(p => p <= 0.05).length, latest: det.latest[k] });
  }
  sectorSelect(ev, $('pa')); sectorSelect(ev, $('pb'));
  function show(k, turn = true) {
    const it = info[k], ps = ev.p.map(r => r[k]), W = 760, H = 270, B = 34, T = 24, top = 5.7, y = v => T + (top - v) / top * (H - T - B), bw = W / ps.length;
    const svg = h('svg:svg', { viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img', 'aria-label': it.tested ? `Strength of evidence at ${it.tested} dates. The best p-value was ${pval(it.best)}.` : 'Never tested' });
    ps.forEach((p, d) => { if (p !== null) svg.append(h('svg:rect', { x: d * bw + 3, width: bw - 6, y: y(-Math.log10(p)), height: Math.max(1, y(0) - y(-Math.log10(p))), rx: 2, fill: ev.phase[d] === 'holdout' ? '#b8145a' : '#3a33a8' }, h('svg:title', {}, `${day(ev.dates[d])}: p = ${pval(p)}`))); });
    svg.append(h('svg:polyline', { points: ev.lone.flatMap((l, d) => [`${d * bw},${y(-Math.log10(l))}`, `${(d + 1) * bw},${y(-Math.log10(l))}`]).join(' '), fill: 'none', stroke: '#17143f', 'stroke-width': 2, 'stroke-dasharray': '7 5' }), h('svg:text', { x: W, y: y(-Math.log10(ev.lone.at(-1))) - 9, 'text-anchor': 'end' }, 'Luck line'));
    for (const d of [0, 8, 15, 22]) svg.append(h('svg:text', { x: (d + 0.5) * bw, y: H - 8, 'text-anchor': d === 0 ? 'start' : d === 22 ? 'end' : 'middle' }, day(ev.dates[d])));
    const [lp, lb, lh, lc] = it.latest, counts = {}, row = (a, b) => h('div', {}, h('dt', {}, a), h('dd', {}, b));
    ps.forEach((p, d) => { if (p !== null) reasons(ev, det, d, k).forEach(t => { counts[t] = (counts[t] ?? 0) + 1; }); });
    const star = ev.luck_pass.find(x => x[1] === k);
    $('pair-view').replaceChildren(!it.tested ? h('p', { class: 'pair-say' }, `${it.name} could not be tested. One of them had missing or unreliable prices.`) : h('div', { class: 'pair-grid' },
      h('div', {}, h('p', { class: 'pair-say' }, `${it.name} failed at all ${it.tested} dates.`), star ? h('p', { class: 'note' }, `On ${day(star[0])} this was the only pair in the whole study to cross the luck line. It still failed, because ${WHY.hedge_ratio_unstable}.`) : null,
        h('dl', {}, row('Best p-value', pval(it.best)), row('Dates under 0.05 before correction', `${it.under} of ${it.tested}`), row('Latest p-value', lp === null ? 'Not tested' : pval(lp)), row('Latest hedge ratio', num(lb)), row('Latest half-life', lh === null ? 'N/A' : `${num(lh, 0)} sessions`), row('Latest daily correlation', num(lc)))),
      h('div', {}, h('div', { class: 'key' }, h('span', {}, h('i', { style: 'border-color:#3a33a8' }), 'Development'), h('span', {}, h('i', { style: 'border-color:#b8145a' }), 'Final test')), svg,
        h('p', { class: 'note' }, 'Taller bars mean stronger evidence. Most common reasons it failed: ' + Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([t, c]) => `${t} (${many(c, 'date')})`).join('; ') + '.'),
        h('p', { class: 'note' }, 'More about ', h('a', { href: `stocks/${ev.stocks[it.i].slug}.html` }, ev.stocks[it.i].name), ' and ', h('a', { href: `stocks/${ev.stocks[it.j].slug}.html` }, ev.stocks[it.j].name), '.'))));
    $('pa').value = it.i; $('pb').value = it.j;
    if (turn && it.tested) cityRef.focus?.(ps.indexOf(it.best), k);
  }
  const choose = () => { const a = Number($('pa').value), b = Number($('pb').value); if (a === b) $('pair-view').replaceChildren(h('p', { class: 'pair-say' }, 'Choose two different stocks.')); else { show(idx(a, b)); $('pa').value = a; $('pb').value = b; } };
  $('pa').onchange = choose; $('pb').onchange = choose;
  const LIMIT = 60, draw = sortable($('pair-table'), [
    ['Pair', r => r.name.toLowerCase(), r => h('button', { type: 'button', onclick: () => { show(r.k); $('pairs').scrollIntoView(); } }, r.name)], ['Best p-value', r => r.best, r => r.best === null ? 'N/A' : pval(r.best)], ['Dates under 0.05', r => r.under, r => `${r.under} of ${r.tested}`, null, true],
    ['Latest p-value', r => r.latest[0], r => r.latest[0] === null ? 'N/A' : pval(r.latest[0])], ['Hedge ratio', r => r.latest[1], r => num(r.latest[1])], ['Half-life, sessions', r => r.latest[2], r => num(r.latest[2], 0)], ['Correlation', r => r.latest[3], r => num(r.latest[3]), null, true],
  ], () => {
    const q = $('q').value.trim().toLowerCase().split(/\s+/).filter(Boolean), list = info.filter(r => (!$('same').checked || r.same) && q.every(w => r.find.includes(w)));
    $('pair-count').textContent = `${list.length > LIMIT ? `Showing ${LIMIT} of ${list.length.toLocaleString('en-IN')} pairs. Search or sort to see others.` : many(list.length, 'pair') + '.'} Latest figures use the 504 sessions to ${day(det.as_of)}. These are statistics, not trading signals.`;
    return { list, limit: LIMIT, empty: 'No pair matches. Try one stock name, such as Cipla.' };
  }, 1, true);
  $('q').oninput = draw; $('same').onchange = draw;
  const [sd, sk] = ev.luck_pass.length ? [ev.dates.indexOf(ev.luck_pass[0][0]), ev.luck_pass[0][1]] : [ev.dates.length - 1, 0];
  show(sk, false); return [sd, sk];
}

function sectors(ev) {
  const [a, b] = ev.same_sector, [c, d] = ev.cross_sector;
  $('sector-say').textContent = `A little more than others do. ${pct(a / b, 1)} of same-sector tests looked promising, against ${pct(c / d, 1)} across sectors. Luck alone would give about 5%.`;
  const rows = [...ev.by_sector].sort((x, y) => y.promising / y.tests - x.promising / x.tests), max = Math.max(...rows.map(r => r.promising / r.tests));
  $('sector-bars').style.setProperty('--luck', `${0.05 / max * 100}%`);
  $('sector-bars').append(...rows.map(r => h('div', {}, h('span', {}, r.sector), h('span', { class: 'track' }, h('i', { style: `width:${r.promising / r.tests / max * 100}%` })), h('strong', {}, pct(r.promising / r.tests, 1)), h('small', {}, many(r.tests, 'test')))), h('p', { class: 'luck-key' }, 'The dashed line marks 5%, about what luck alone would give.'));
}

function skyline(ev, det, make, start) {
  const c = make($('city'), ev, $('plane-label'), (d, k) => {
    const n = ev.stocks.length; let i = 0, q = k; while (q >= n - 1 - i) { q -= n - 1 - i; i++; }
    $('ro-pair').textContent = `${ev.stocks[i].name} and ${ev.stocks[i + 1 + q].name}`;
    $('ro-text').textContent = `P-value ${pval(ev.p[d][k])}. ${lead(ev, det, d, k)}`;
  });
  const sl = $('city-date'), btn = $('city-play'); let timer = null;
  const say = d => { $('city-when').textContent = `${day(ev.dates[d])}${ev.phase[d] === 'holdout' ? ', final test' : ''}`; sl.setAttribute('aria-valuetext', $('city-when').textContent); };
  const clear = () => { $('ro-pair').textContent = `${ev.p[sl.value].filter(p => p !== null).length.toLocaleString('en-IN')} pairs tested`; $('ro-text').textContent = 'Point at a tower to see its pair. White towers in front are pairs from the same sector.'; };
  const stop = () => { clearInterval(timer); timer = null; btn.textContent = 'Play'; btn.setAttribute('aria-label', 'Play through all test dates'); };
  sl.max = ev.dates.length - 1; sl.value = start[0]; say(start[0]);
  sl.oninput = () => { stop(); say(+sl.value); clear(); c.date(+sl.value); };
  btn.onclick = () => {
    if (timer) { stop(); return; }
    if (+sl.value === +sl.max) sl.value = -1;
    const step = () => { sl.value = +sl.value + 1; say(+sl.value); clear(); c.date(+sl.value); if (+sl.value === +sl.max) stop(); };
    btn.textContent = 'Pause'; btn.setAttribute('aria-label', 'Pause'); timer = setInterval(step, 1100);
  };
  c.start(...start);
  return { focus(d, k) { stop(); sl.value = d; say(d); c.focus(d, k); } };
}

/* ---------- one trade ---------- */
function steps(demo, rib) {
  const r = demo.ribbon, t = demo.holdout.trades[0], fl = demo.holdout.fills.filter(f => f.trade_id === t.trade_id), at = s => r.sessions.indexOf(s), z = i => num(r.z[i]);
  const long = t.direction === 'long_spread', legs = k => fl.filter(f => f.purpose === k).map(f => `${f.side === 'BUY' ? 'bought' : 'sold'} ${f.qty} ${f.security_id} at ${inr(f.exec_price, 2)}`).join(' and ');
  const d = at(t.decision_session), e = at(t.entry_session), xd = at(t.exit_session) - 1, x = at(t.exit_session);
  const S = [
    ['Ordinary days', d - 7, `The gap was ${z(d - 7)} on ${day(r.sessions[d - 7])}.`, `${t.y} usually stays close to the level ${t.x} implies. Small gaps are noise, so nothing happens.`],
    ['The gap opens', d, `The gap reached ${z(d)} on ${day(t.decision_session)}.`, `That is past the entry level of ${long ? '−' : ''}2. ${t.y} looks ${long ? 'cheap' : 'expensive'} next to ${t.x}. The order is written after the close, before anyone knows the next price.`],
    ['Both sides fill', e, 'The trade opened the next morning.', `It ${legs('entry')}. Slippage is already in those prices.`],
    ['The gap closes', xd, `The gap shrank to ${z(xd)} on ${day(r.sessions[xd])}.`, 'That is inside the exit level of 0.5, so an exit is ordered for the next open.'],
    ['Count the money', x, `${inr(t.net_pnl, 2, true)} after costs.`, `It ${legs('exit')}. The trade made ${inr(t.gross_pnl, 2)} before costs. Slippage took ${inr(t.execution_drag, 2)}, fees ${inr(t.explicit_fees, 2)} and borrowing ${inr(t.borrow_cost, 2)}.`],
  ];
  const btn = S.map(([name], i) => h('button', { type: 'button', 'aria-pressed': 'false', onclick: () => go(i) }, name));
  $('step-buttons').append(...btn);
  function go(i) { btn.forEach((b, k) => b.setAttribute('aria-pressed', k === i)); $('step-text').replaceChildren(h('p', {}, h('strong', {}, S[i][2]), S[i][3])); rib.current?.go(S[i][1]); }
  go(0);
}

/* ---------- costs ---------- */
function costs() {
  const F = [['size', 'Pair size', 20000, 1000000, 10000, 200000, v => inr(v)], ['beta', 'Hedge ratio', 0.2, 5, 0.1, 1, v => v.toFixed(1)], ['fee', 'Fees per fill', 0, 50, 1, 15, v => `${v} bp`], ['slip', 'Spread and slippage per fill', 0, 50, 1, 5, v => `${v} bp`], ['borrow', 'Borrowing a year', 0, 30, 0.5, 8, v => `${v}%`], ['nights', 'Nights held', 1, 60, 1, 14, v => String(v)]];
  const PARTS = [['Fees', 'fees', '#3a33a8'], ['Borrowing', 'lending', '#b8145a'], ['Spread and slippage', 'execution', '#f7a600']];
  $('cost-form').append(...F.map(([id, l, min, max, step, value, f]) => h('div', {}, h('label', { for: 'c-' + id }, l, h('output', { for: 'c-' + id, id: 'o-' + id }, f(value))), h('input', { id: 'c-' + id, type: 'range', min, max, step, value }))));
  function up() {
    const v = Object.fromEntries(F.map(([id, , , , , , f]) => { const x = Number($('c-' + id).value); $('o-' + id).textContent = f(x); return [id, x]; })), c = tradeCost(v);
    $('cost-total').textContent = inr(c.total);
    $('cost-need').textContent = `That is ${pct(c.total / v.size)} of the pair. The gap between the two stocks must close by about ${pct(c.gapNeeded)} just to break even.`;
    $('cost-bar').replaceChildren(...PARTS.filter(p => c[p[1]] > 0).map(([, k, col]) => h('i', { style: `background:${col};flex:${c[k]}` }))); $('cost-bar').setAttribute('aria-label', PARTS.map(([n, k]) => `${n} ${inr(c[k])}`).join(', '));
    $('cost-parts').replaceChildren(...PARTS.map(([n, k, col]) => h('div', {}, h('i', { style: `background:${col}` }), h('dt', {}, n), h('dd', {}, inr(c[k])))));
  }
  $('cost-form').addEventListener('input', up); up();
}

const WORDS = [
  ['Pairs trading', 'Buying one stock and shorting a linked one when the gap between them is unusually wide, hoping it closes.'],
  ['Short selling', 'Selling borrowed shares, then buying them back later. Holding a short overnight in India needs borrowed shares.'],
  ['Cointegration', 'Two prices that each wander, but whose gap keeps returning to a normal level. It is stronger than correlation.'],
  ['Correlation', 'How alike two stocks’ daily moves are. Highly correlated stocks can still drift apart for good.'],
  ['P-value', 'How often a result this strong would appear if there were no link. Smaller is stronger evidence.'],
  ['Multiple testing', 'Try enough pairs and some will look good by luck. The correction raises the bar as you test more.'],
  ['Hedge ratio', 'How many rupees of one stock balance one rupee of the other. It is also called beta.'],
  ['Z-score', 'How wide the gap is, measured in its own usual wobble. Beyond 2 is uncommon.'],
  ['Half-life', 'How many sessions a gap usually takes to shrink by half.'],
  ['Basis point', 'One hundredth of 1%, written bp. Fifteen bp on ₹1,00,000 is ₹150.'],
  ['Slippage', 'The difference between the price you expected and the price you got.'],
  ['Drawdown', 'The fall from the highest value so far. At 5%, this engine closes everything and stops.'],
  ['Sharpe ratio', 'Average return divided by how much returns bounce around, scaled to a year.'],
  ['Survivorship bias', 'Testing only companies that are still around makes the past look easier than it was.'],
];

const FAQ = [
  ['Is this telling me what to buy?', 'No. It tests an idea on past prices. It does not know your situation, and past results do not predict future ones.'],
  ['If nothing passed, what use is it?', 'It shows how hard the idea is to prove. Many backtests look good only because someone kept trying until one did. Here you can see every attempt.'],
  ['Does this prove pairs trading does not work in India?', 'No. It covers large stocks, daily prices and one strict set of rules. Other stocks, shorter time frames or looser rules could give other answers, and more false alarms.'],
  ['Why did one pair cross the luck line and still fail?', 'The luck line is only one check. Mahindra & Mahindra and Tata Steel crossed it in June 2024, but the ratio between them had shifted between the two halves of the window. A shifting ratio makes a hedge unreliable.'],
  ['Why are Reliance, ITC and Bharti Airtel missing?', 'Our price source rewrites their older prices after spin-offs or rights issues, and the prices people really traded at cannot be rebuilt from it. Leaving them out is safer than testing wrong prices.'],
  ['Can I test other stocks?', 'Yes. Choose “My own CSV files” in the backtester. It needs dates and unadjusted daily prices, and the sample files show the format.'],
  ['Is my data sent anywhere?', 'No. The backtest runs inside your browser, and your files stay on your device.'],
  ['Where are the company accounts and valuation ratios?', 'Not here. This site studies how prices move together. Look up accounts on the exchange or company website.'],
];

// The page is short until its tables are drawn, so the browser cannot reach a #section on its own.
function goToHash() { const t = location.hash.length > 1 && document.getElementById(location.hash.slice(1)); if (t) t.scrollIntoView({ behavior: 'instant' }); return scrollY; }

async function main() {
  $('words').append(...WORDS.map(([a, b]) => h('div', {}, h('dt', {}, a), h('dd', {}, b))));
  $('faq').append(...FAQ.map(([q, a]) => h('details', {}, h('summary', {}, q), h('p', {}, a))));
  costs();
  const get = async f => { const r = await fetch(f); if (!r.ok) throw new Error(f); return r.json(); };
  const cityRef = {}, rib = {}, [ev, det, prof, demo] = await Promise.all(['evidence', 'detail', 'profiles', 'demo'].map(f => get(`data/${f}.json`)));
  $('run-id').textContent = ev.run_id;
  $('excluded').textContent = `${ev.excluded.slice(0, -1).join(', ')} and ${ev.excluded.at(-1)} are left out, because their true past prices could not be rebuilt from our source.`;
  $('limitations').append(...ev.limitations.map(t => h('li', {}, t)));
  render(demo, 'This is a stored example, made with the settings shown. Run it yourself to check it.');
  stocks(ev, prof); const start = pairs(ev, det, cityRef); sectors(ev);
  const landed = goToHash();
  try {
    const [{ city }, { ribbon }] = await Promise.all([import('./city.js'), import('./ribbon.js')]);
    Object.assign(cityRef, skyline(ev, det, city, start));
    rib.current = ribbon($('ribbon'), demo.ribbon);
  } catch (e) { // no WebGL: the same data is in the pair lookup and the step text
    console.warn('3D view unavailable', e); document.body.classList.add('nogl'); $('plane-label').hidden = true;
    $('ro-pair').textContent = '3D is not available in this browser'; $('ro-text').textContent = 'The pair lookup below has the same results.';
  }
  steps(demo, rib);
  if (location.hash && Math.abs(scrollY - landed) < 4) goToHash(); // unless the visitor has already moved
}
main().catch(e => { console.error(e); $('result-body').replaceChildren(h('p', { class: 'error' }, 'Part of the page did not load. Refresh to try again.')); });
