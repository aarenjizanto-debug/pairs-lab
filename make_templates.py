"""Regenerates templates/sample_bundle: small, valid, fictional input files for every table."""
from pathlib import Path

import pandas as pd

from quantlab_pairs.config import Config
from quantlab_pairs.data.synthetic import generate_prices

out = Path(__file__).parent / "templates" / "sample_bundle"
out.mkdir(parents=True, exist_ok=True)
prices, tables = generate_prices(seed=7, n=1008)
names = ["FXAMLA", "FXBAJRA"]
days = sorted(prices.session.unique())[-20:]
p = prices[prices.security_id.isin(names) & prices.session.isin(days)]
p.to_csv(out / "prices.csv", index=False, date_format="%Y-%m-%d")
d0, d1 = pd.Timestamp(days[0]), pd.Timestamp(days[-1])
T = {
    "symbols": [dict(security_id=n, symbol=n, effective_from=d0, effective_to=None) for n in names],
    "listings": [dict(security_id=n, listed_from=d0, delisted_on=None, settlement_price=None, known_at=d0) for n in names],
    "sectors": [dict(security_id=n, sector="Fictional Foods", effective_from=d0, effective_to=None, known_at=d0) for n in names],
    "eligibility": [dict(security_id=n, eligible=True, effective_from=d0, effective_to=None, known_at=d0) for n in names],
    "actions": [dict(security_id="FXAMLA", action_type="dividend", ex_date=days[10], pay_date=days[18], ratio=None, amount=0.5, known_at=days[3])],
    "tradability": [dict(security_id="FXBAJRA", session=days[5], tradable=False, reason="example halt", known_at=days[5])],
    "borrow": [dict(security_id=n, effective_from=d0, effective_to=d1, available_qty=5000, fee_per_share=1.5,
                    expiry=d1 + pd.Timedelta(days=30), recall_date=None, early_repayment=False, known_at=d0, source="fictional example") for n in names],
    "margin": [dict(effective_from=d0, effective_to=None, collateral_fraction=1.25, known_at=d0, source="fictional example")],
}
for k, rows in T.items():
    pd.DataFrame(rows).to_csv(out / f"{k}.csv", index=False, date_format="%Y-%m-%d")
(out / "bundle.json").write_text('{"price_basis": "raw", "synthetic": true, "source": "fictional sample input files"}\n')
Path("config").mkdir(exist_ok=True)
import json  # noqa: E402

Path("config/default.json").write_text(json.dumps(Config().to_dict(), indent=2) + "\n")
