// Pure arithmetic shared by the cost tool and its test. Mirrors four_fill_cost_estimate in costs.py.
export function tradeCost({ size, beta, fee, slip, borrow, nights }) {
  const turnover = 2 * size, shortShare = Math.max(beta, 1) / (1 + beta);
  const execution = turnover * slip / 1e4, fees = turnover * fee / 1e4, lending = size * shortShare * borrow / 100 * nights / 365;
  const total = execution + fees + lending;
  return { execution, fees, lending, total, gapNeeded: total / (size / (1 + beta)) };
}
