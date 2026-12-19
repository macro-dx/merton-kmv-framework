"""Numerical validation and compliance guardrail tests for the Merton-KMV engine."""

import numpy as np
import pytest
from scipy.stats import norm

from app.config import ALLOWED_TICKERS
from app.data.service import TickerNotAllowedError, validate_ticker
from app.quant.merton_kmv import (
    SolverParams,
    bs_d1_d2,
    bs_equity_value,
    compute_default_barrier,
    compute_stress_matrix,
    solve_classic_merton,
    solve_kmv_iterative,
)


def test_black_scholes_equity_parity():
    va, d, r, T, sa = 150e9, 40e9, 0.045, 1.0, 0.22
    eq = bs_equity_value(va, d, r, T, sa)
    pv_d = d * np.exp(-r * T)
    # Equity must exceed intrinsic value V_A - PV(D) and remain strictly below V_A
    assert eq > va - pv_d
    assert eq < va


def test_classic_merton_exact_roundtrip():
    """Verify simultaneous nonlinear solver recovers exact synthetic (V_A, sigma_A)."""
    true_va = 120e9
    true_sa = 0.25
    d = 45e9
    r = 0.0425
    T = 1.0

    d1, _ = bs_d1_d2(true_va, d, r, T, true_sa)
    e_obs = bs_equity_value(true_va, d, r, T, true_sa)
    sigma_e_obs = (true_va / e_obs) * norm.cdf(d1) * true_sa

    res = solve_classic_merton(
        equity_value=e_obs,
        equity_vol=sigma_e_obs,
        debt_barrier=d,
        risk_free_rate=r,
        params=SolverParams(horizon_years=T),
    )

    assert res.converged is True
    assert res.residual_error < 1e-6
    assert np.isclose(res.asset_value, true_va, rtol=1e-4)
    assert np.isclose(res.asset_vol, true_sa, rtol=1e-4)
    assert res.fat_tail_edf > res.gaussian_edf
    assert res.credit_delta_1pct_eq >= 0.0
    assert res.credit_vega_1pct_vol >= 0.0


def test_kmv_iterative_solver_converges():
    """Simulate a 252-day asset path, map to equity, and verify KMV recovery."""
    rng = np.random.default_rng(42)
    true_sa = 0.20
    d = 35e9
    r = 0.04
    T = 1.0
    dt = 1.0 / 252.0

    shocks = rng.normal((0.06 - 0.5 * true_sa**2) * dt, true_sa * np.sqrt(dt), size=251)
    va_path = 100e9 * np.exp(np.concatenate([[0.0], np.cumsum(shocks)]))
    eq_path = [bs_equity_value(v, d, r, T, true_sa) for v in va_path]

    out, recovered_va = solve_kmv_iterative(
        equity_cap_series=eq_path,
        debt_barrier=d,
        risk_free_rate=r,
        params=SolverParams(horizon_years=T, vol_method="sample"),
    )

    assert out.converged is True
    assert out.iterations < 25
    assert out.residual_error < 1e-6
    assert len(recovered_va) == len(eq_path)
    assert out.asset_value > eq_path[-1]
    assert out.distance_to_default > 2.0


def test_stress_matrix_monotonicity():
    base = solve_classic_merton(
        equity_value=80e9,
        equity_vol=0.28,
        debt_barrier=35e9,
        risk_free_rate=0.0425,
    )
    cells = compute_stress_matrix(base)
    assert len(cells) == 30  # 6 equity shocks x 5 vol shocks

    # Base cell (0%, 0%) vs severe stress (-50%, +100%)
    base_cell = next(c for c in cells if c["equity_shock_pct"] == 0.0 and c["vol_shock_pct"] == 0.0)
    severe_cell = next(
        c for c in cells if c["equity_shock_pct"] == -50.0 and c["vol_shock_pct"] == 100.0
    )
    assert severe_cell["distance_to_default"] < base_cell["distance_to_default"]
    assert severe_cell["fat_tail_edf_pct"] > base_cell["fat_tail_edf_pct"]


def test_default_barrier_calculation():
    d = compute_default_barrier(short_term_debt=5e9, long_term_debt=20e9, ltd_weight=0.50)
    assert np.isclose(d, 15e9)

    d_net = compute_default_barrier(
        short_term_debt=5e9, long_term_debt=20e9, ltd_weight=0.50, cash=4e9, use_net_debt=True
    )
    assert np.isclose(d_net, 11e9)


def test_conflict_free_universe_allowlist():
    assert len(ALLOWED_TICKERS) == 15
    assert validate_ticker("wmt") == "WMT"
    assert validate_ticker("CAT") == "CAT"
    assert validate_ticker("LIN") == "LIN"

    # Energy, Utilities, and Financials must be rejected
    for forbidden in ("XOM", "CVX", "VST", "NRG", "EIX", "GEV", "JPM", "GS", "PUMP"):
        with pytest.raises(TickerNotAllowedError):
            validate_ticker(forbidden)


def test_brief_usage_quota_enforces_two_per_user():
    import uuid
    from app.data.store import check_brief_quota, record_brief_usage

    test_hash = f"pytest-user-{uuid.uuid4().hex}"
    q0 = check_brief_quota(test_hash, max_per_user=2, daily_global_cap=500)
    assert q0["allowed"] is True
    assert q0["remaining"] == 2

    record_brief_usage(test_hash, "CAT")
    q1 = check_brief_quota(test_hash, max_per_user=2, daily_global_cap=500)
    assert q1["allowed"] is True
    assert q1["remaining"] == 1

    record_brief_usage(test_hash, "DE")
    q2 = check_brief_quota(test_hash, max_per_user=2, daily_global_cap=500)
    assert q2["allowed"] is False
    assert q2["remaining"] == 0

