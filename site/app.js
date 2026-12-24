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
const pval = p => p < 0.001 ? p.toFixed(5) : p.toFixed(p < 0.1 ? 4 : 2);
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
    if (fs.reduce((a, f) => a + f.size, 0) > 20 * 1048576) { err.textContent = 'These files are over 20 MB. The installed version handles larger data.'; return; }
    msg.files = Object.fromEntries(await Promise.all(fs.map(async f => [f.name, await f.text()])));
  } else settings.seed = v('seed');
  $('run-bar').value = 0; $('run-step').textContent = 'Starting'; setBusy(true); $('run-status').textContent = 'Running';
  ensure().postMessage(msg);
});

/* ---------- pair lookup ---------- */
function pairs(ev, cityRef) {
  const N = ev.names, ids = Object.keys(N).sort((a, b) => N[a].localeCompare(N[b])), np = ev.pairs.length;
  const nice = k => ev.pairs[k].split('|').map(s => N[s]).join(' and ');
  const info = ev.pairs.map((_, k) => { const ps = ev.grid.p.map(r => r[k]); return { k, best: Math.min(...ps), under: ps.filter(p => p <= 0.05).length, latest: ev.latest.rows[k] }; });
  for (const id of ['pa', 'pb']) $(id).append(...ids.map(s => h('option', { value: s }, N[s])));
  function show(k) {
    const ps = ev.grid.p.map(r => r[k]), W = 760, H = 250, B = 34, T = 22, L = 8, top = 4.1, y = v => T + (top - v) / top * (H - T - B), bw = (W - L) / ps.length;
    const svg = h('svg:svg', { viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img', 'aria-label': `Strength of evidence at ${ps.length} dates. The best p-value was ${pval(info[k].best)}; a lone pair needs ${ev.lone_p.toFixed(5)}.` });
    ps.forEach((p, i) => svg.append(h('svg:rect', { x: L + i * bw + 3, width: bw - 6, y: y(-Math.log10(p)), height: Math.max(1, y(0) - y(-Math.log10(p))), rx: 2, fill: ev.phase[i] === 'holdout' ? '#b8145a' : '#3a33a8' }, h('svg:title', {}, `${day(ev.dates[i])}: p = ${pval(p)}`))));
    const need = y(-Math.log10(ev.lone_p));
    svg.append(h('svg:line', { x1: 0, x2: W, y1: need, y2: need, stroke: '#17143f', 'stroke-width': 2, 'stroke-dasharray': '7 5' }), h('svg:text', { x: W, y: need - 7, 'text-anchor': 'end' }, 'Needed to pass'));
    for (const i of [0, 8, 15, 22]) svg.append(h('svg:text', { x: L + (i + 0.5) * bw, y: H - 8, 'text-anchor': i === 0 ? 'start' : i === 22 ? 'end' : 'middle' }, day(ev.dates[i])));
    const [lp, lb, lh, lc] = info[k].latest, counts = {};
    ev.grid.why.forEach(r => new Set(r[k].map(c => WHY[ev.codes[c]])).forEach(t => { counts[t] = (counts[t] ?? 0) + 1; }));
    const row = (a, b) => h('div', {}, h('dt', {}, a), h('dd', {}, b));
    $('pair-view').replaceChildren(h('div', { class: 'pair-grid' },
      h('div', {}, h('p', { class: 'pair-say' }, `${nice(k)} failed at all ${ps.length} dates.`),
        h('dl', {}, row('Best p-value', pval(info[k].best)), row('Dates under 0.05 before correction', `${info[k].under} of ${ps.length}`), row('Latest p-value', pval(lp)), row('Latest hedge ratio', num(lb)), row('Latest half-life', lh === null ? 'N/A' : `${num(lh, 0)} sessions`), row('Latest daily correlation', num(lc)))),
      h('div', {}, h('div', { class: 'key' }, h('span', {}, h('i', { style: 'border-color:#3a33a8' }), 'Development'), h('span', {}, h('i', { style: 'border-color:#b8145a' }), 'Final test')), svg,
        h('p', { class: 'note' }, 'Taller bars mean stronger evidence. Most common reasons it failed: ' + Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([t, n]) => `${t} (${n} dates)`).join('; ') + '.'))));
    const [a, b] = ev.pairs[k].split('|'); if (![$('pa').value, $('pb').value].includes(a) || ![$('pa').value, $('pb').value].includes(b)) { $('pa').value = a; $('pb').value = b; }
    for (const tr of $('pair-table').tBodies[0].rows) tr.toggleAttribute('aria-selected', false), Number(tr.dataset.k) === k && tr.setAttribute('aria-selected', 'true');
    cityRef.current?.focus(ps.indexOf(info[k].best), k);
  }
  const choose = () => {
    const a = $('pa').value, b = $('pb').value;
    if (a === b) { $('pair-view').replaceChildren(h('p', { class: 'pair-say' }, 'Choose two different stocks.')); return; }
    show(ev.pairs.indexOf([a, b].sort().join('|')));
  };
  $('pa').onchange = choose; $('pb').onchange = choose;
  const cols = [['Pair', i => nice(i.k), t => t], ['Best p-value', i => i.best, pval], ['Dates under 0.05', i => i.under, String], ['Latest p-value', i => i.latest[0], pval], ['Hedge ratio', i => i.latest[1], num], ['Half-life, sessions', i => i.latest[2], v => num(v, 0)], ['Correlation', i => i.latest[3], num]];
  let sort = 1, up = true;
  function rows() {
    const q = $('q').value.trim().toLowerCase(), f = cols[sort][1];
    const list = info.filter(i => !q || (nice(i.k) + ' ' + ev.pairs[i.k]).toLowerCase().includes(q)).sort((a, b) => { const x = f(a) ?? Infinity, y = f(b) ?? Infinity; return (x < y ? -1 : x > y ? 1 : 0) * (up ? 1 : -1); });
    $('pair-table').tBodies[0].replaceChildren(...(list.length ? list.map(i => h('tr', { 'data-k': i.k }, cols.map(([, g, fm], c) => h('td', {}, c ? fm(g(i)) : h('button', { type: 'button', onclick: () => { show(i.k); $('pairs').scrollIntoView(); } }, g(i)))))) : [h('tr', {}, h('td', { colspan: cols.length }, 'No stock matches. Try Infosys, SBI (as State Bank) or Cipla.'))]));
  }
  $('pair-table').tHead.append(h('tr', {}, cols.map(([t], c) => h('th', { scope: 'col', 'aria-sort': c === sort ? 'ascending' : null }, h('button', { type: 'button', onclick: e => { up = sort === c ? !up : true; sort = c; for (const th of $('pair-table').tHead.rows[0].cells) th.removeAttribute('aria-sort'); e.target.closest('th').setAttribute('aria-sort', up ? 'ascending' : 'descending'); rows(); } }, t)))));
  $('q').oninput = rows; rows();
  $('pa').value = 'INFY'; $('pb').value = 'TCS'; choose();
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

async function main() {
  $('words').append(...WORDS.map(([a, b]) => h('div', {}, h('dt', {}, a), h('dd', {}, b))));
  costs();
  const get = async f => { const r = await fetch(f); if (!r.ok) throw new Error(f); return r.json(); };
  const cityRef = {}, rib = {}, [ev, demo] = await Promise.all([get('data/evidence.json'), get('data/demo.json')]);
  $('run-id').textContent = ev.run_id;
  $('limitations').append(...ev.limitations.map(t => h('li', {}, t)));
  render(demo, 'This is a stored example, made with the settings shown. Run it yourself to check it.');
  pairs(ev, cityRef);
  try {
    const [{ city }, { ribbon }] = await Promise.all([import('./city.js'), import('./ribbon.js')]);
    cityRef.current = city($('city'), ev, $('plane-label'), (d, k) => {
      $('ro-pair').textContent = ev.pairs[k].split('|').map(s => ev.names[s]).join(' and ');
      const why = ev.grid.why[d][k].map(c => WHY[ev.codes[c]]);
      $('ro-text').textContent = `Tested ${day(ev.dates[d])}${ev.phase[d] === 'holdout' ? ' in the final test' : ''}. P-value ${pval(ev.grid.p[d][k])}; a lone pair needs ${ev.lone_p.toFixed(5)}. It failed because ${why[0]}.`;
    });
    rib.current = ribbon($('ribbon'), demo.ribbon);
  } catch (e) { // no WebGL: the same data is in the pair lookup and the step text
    console.warn('3D view unavailable', e); document.body.classList.add('nogl'); $('plane-label').hidden = true;
    $('ro-pair').textContent = '3D is not available in this browser'; $('ro-text').textContent = 'The pair lookup below has the same results.';
  }
  steps(demo, rib);
}
main().catch(e => { console.error(e); $('result-body').replaceChildren(h('p', { class: 'error' }, 'Part of the page did not load. Refresh to try again.')); });
