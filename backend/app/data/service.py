"""High-level orchestration service enforcing the curated 15-ticker allowlist."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, Literal

import numpy as np

from app.config import CURATED_UNIVERSE, get_settings
from app.data.clients import (
    fetch_balance_sheet,
    fetch_equity_market_data,
    fetch_treasury_yield,
)
from app.data.store import load_market_cache, log_model_run, save_market_cache
from app.quant.merton_kmv import (
    SolverParams,
    compute_annualized_vol,
    compute_default_barrier,
    compute_rolling_history,
    compute_stress_matrix,
    solve_classic_merton,
    solve_kmv_iterative,
)


class TickerNotAllowedError(ValueError):
    """Raised when a requested ticker is outside the conflict-free curated universe."""


def validate_ticker(ticker: str) -> str:
    sym = ticker.strip().upper()
    if sym not in CURATED_UNIVERSE:
        raise TickerNotAllowedError(
            f"Ticker '{sym}' is not in the curated XLP/XLI/XLB universe."
        )
    return sym


def get_or_fetch_inputs(ticker: str, horizon_years: float, force_refresh: bool = False) -> Dict[str, Any]:
    sym = validate_ticker(ticker)
    if not force_refresh:
        cached = load_market_cache(sym, max_age_hours=24)
        if cached is not None:
            return cached

    settings = get_settings()
    member = CURATED_UNIVERSE[sym]

    market = fetch_equity_market_data(sym, massive_api_key=settings.massive_api_key)
    bs = fetch_balance_sheet(
        ticker=sym,
        cik=member.cik,
        sec_user_agent=settings.sec_user_agent,
        massive_api_key=settings.massive_api_key,
        fallback_shares=market.shares_outstanding,
    )
    rf_rate, rf_source = fetch_treasury_yield(horizon_years, fred_api_key=settings.fred_api_key)
    treasury = {"rate": rf_rate, "source": rf_source, "horizon_years": horizon_years}

    save_market_cache(sym, market.to_dict(), bs.to_dict(), treasury)
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "market": market.to_dict(),
        "balance_sheet": bs.to_dict(),
        "treasury": treasury,
    }


def run_structural_analysis(
    ticker: str,
    model_mode: Literal["kmv_iterative", "classic_merton"] = "kmv_iterative",
    params: SolverParams = SolverParams(),
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Execute full structural credit analysis and return institutional JSON payload."""
    sym = validate_ticker(ticker)
    member = CURATED_UNIVERSE[sym]
    bundle = get_or_fetch_inputs(sym, params.horizon_years, force_refresh=force_refresh)

    market = bundle["market"]
    bs = bundle["balance_sheet"]
    rf_rate = float(bundle["treasury"]["rate"])

    # If horizon differs from cached treasury tenor, re-fetch quickly
    if abs(float(bundle["treasury"].get("horizon_years", 1.0)) - params.horizon_years) > 0.25:
        settings = get_settings()
        rf_rate, rf_source = fetch_treasury_yield(params.horizon_years, settings.fred_api_key)
        bundle["treasury"] = {"rate": rf_rate, "source": rf_source, "horizon_years": params.horizon_years}

    barrier = compute_default_barrier(
        short_term_debt=bs["short_term_debt"],
        long_term_debt=bs["long_term_debt"],
        ltd_weight=params.ltd_weight,
        operating_leases=bs["operating_leases"],
        include_leases=params.include_leases,
        cash=bs["cash"],
        use_net_debt=params.use_net_debt,
    )

    shares = float(market["shares_outstanding"])
    eq_series = [float(p) * shares for p in market["closes"]]
    dates = market["dates"]

    # Always compute KMV asset series for rolling history visualization
    kmv_out, va_series = solve_kmv_iterative(
        equity_cap_series=eq_series,
        debt_barrier=barrier,
        risk_free_rate=rf_rate,
        params=params,
    )

    if model_mode == "classic_merton":
        eq_vol = compute_annualized_vol(eq_series, method=params.vol_method, ewma_lambda=params.ewma_lambda)
        primary_out = solve_classic_merton(
            equity_value=float(eq_series[-1]),
            equity_vol=eq_vol,
            debt_barrier=barrier,
            risk_free_rate=rf_rate,
            params=params,
        )
    else:
        primary_out = kmv_out

    stress_matrix = compute_stress_matrix(primary_out, params=params)
    history = compute_rolling_history(
        dates=dates,
        va_series=va_series,
        debt_barrier=barrier,
        asset_vol=primary_out.asset_vol,
        asset_drift=primary_out.asset_drift,
        params=params,
        sample_every=5,
    )

    # 90-day DD change for executive KPI badge
    dd_90d_delta = 0.0
    if len(history) >= 12:
        dd_90d_delta = round(history[-1]["distance_to_default"] - history[-12]["distance_to_default"], 2)

    run_id = log_model_run(sym, asdict(params), primary_out.to_dict())

    return {
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "company": {
            "ticker": member.ticker,
            "name": member.name,
            "etf": member.etf,
            "sector": member.sector,
            "cik": member.cik,
            "latest_price": round(float(market["latest_price"]), 2),
            "market_cap_b": round(float(market["market_cap"]) / 1e9, 2),
        },
        "model": primary_out.to_dict(),
        "dd_90d_delta": dd_90d_delta,
        "stress_matrix": stress_matrix,
        "history": history,
        "audit": {
            "market_source": market["source"],
            "balance_sheet_source": bs["source"],
            "filing_date": bs["filing_date"],
            "form_type": bs["form_type"],
            "xbrl_tags_used": bs["tags_used"],
            "treasury_source": bundle["treasury"]["source"],
            "balance_sheet_raw": {
                "short_term_debt_b": round(bs["short_term_debt"] / 1e9, 3),
                "long_term_debt_b": round(bs["long_term_debt"] / 1e9, 3),
                "cash_b": round(bs["cash"] / 1e9, 3),
                "operating_leases_b": round(bs["operating_leases"] / 1e9, 3),
            },
        },
        "params": asdict(params),
    }
