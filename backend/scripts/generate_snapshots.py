"""Nightly snapshot generator for the curated 15-ticker XLP/XLI/XLB universe.

Writes static JSON files to `data/snapshots/` so the personal webpage loads in <150ms
even when the live FastAPI backend is scaled to zero.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Allow running directly as `python backend/scripts/generate_snapshots.py`
BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.config import ALLOWED_TICKERS, CURATED_UNIVERSE, get_settings  # noqa: E402
from app.data.service import run_structural_analysis  # noqa: E402
from app.quant.merton_kmv import SolverParams  # noqa: E402


def main() -> None:
    out_dir = PROJECT_ROOT / "data" / "snapshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = get_settings()

    summary_rows = []
    failures = []

    print(f"Generating Merton-KMV snapshots for {len(ALLOWED_TICKERS)} curated tickers...")
    for idx, ticker in enumerate(ALLOWED_TICKERS, start=1):
        member = CURATED_UNIVERSE[ticker]
        try:
            payload = run_structural_analysis(
                ticker=ticker,
                model_mode="kmv_iterative",
                params=SolverParams(horizon_years=1.0, ltd_weight=0.50, vol_method="ewma"),
                force_refresh=True,
            )
            (out_dir / f"{ticker}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

            m = payload["model"]
            summary_rows.append(
                {
                    "ticker": ticker,
                    "name": member.name,
                    "etf": member.etf,
                    "sector": member.sector,
                    "market_cap_b": payload["company"]["market_cap_b"],
                    "asset_value_b": round(m["asset_value"] / 1e9, 2),
                    "default_barrier_b": round(m["default_barrier"] / 1e9, 2),
                    "asset_vol_pct": round(m["asset_vol"] * 100.0, 2),
                    "distance_to_default": round(m["distance_to_default"], 2),
                    "dd_90d_delta": payload["dd_90d_delta"],
                    "fat_tail_edf_pct": round(m["fat_tail_edf"] * 100.0, 4),
                    "implied_rating": m["implied_rating"],
                    "implied_spread_bps": round(m["implied_spread_bps"], 1),
                    "leverage_pct": round(m["leverage_ratio"] * 100.0, 1),
                    "converged": m["converged"],
                }
            )
            print(
                f"  [{idx:02d}/{len(ALLOWED_TICKERS)}] {ticker:4s} ({member.etf}) -> "
                f"DD={m['distance_to_default']:.2f}, EDF={m['fat_tail_edf']*100:.4f}%, "
                f"Rating={m['implied_rating']} [{payload['audit']['balance_sheet_source']}]"
            )
        except Exception as exc:
            failures.append({"ticker": ticker, "error": str(exc)})
            print(f"  [{idx:02d}/{len(ALLOWED_TICKERS)}] {ticker:4s} FAILED: {exc}")

        # Polite spacing for SEC EDGAR + Massive free tier (5 req/min)
        if settings.massive_api_key and idx < len(ALLOWED_TICKERS):
            time.sleep(1.5)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "universe_policy": "Top 5 by weighting across XLP, XLI, and XLB (conflict-free).",
        "count": len(summary_rows),
        "failures": failures,
        "tickers": summary_rows,
    }
    (out_dir / "universe_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Done! {len(summary_rows)}/{len(ALLOWED_TICKERS)} snapshots saved to {out_dir}")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
