"""Institutional Merton (1974) & Moody's KMV Structural Default Engine.

Implements:
1. Classic Merton simultaneous nonlinear solver (E, sigma_E -> V_A, sigma_A).
2. Moody's KMV / Vassalou-Xing iterative fixed-point solver over a rolling
   equity time series, supporting both Sample and EWMA (lambda=0.94) volatility.
3. Physical Distance-to-Default (DD), Risk-Neutral PD, Gaussian EDF, Student-t
   fat-tail EDF, empirical rating bucket mapping, implied credit spreads,
   credit sensitivity Greeks, 2D macro stress matrix, and rolling DD history.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, List, Literal, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import brentq, root
from scipy.stats import norm, t as student_t

TRADING_DAYS_PER_YEAR = 252.0


@dataclass(frozen=True)
class SolverParams:
    horizon_years: float = 1.0
    ltd_weight: float = 0.50  # KMV standard: D = STD + 0.5 * LTD
    include_leases: bool = False
    use_net_debt: bool = False
    vol_method: Literal["sample", "ewma"] = "ewma"
    ewma_lambda: float = 0.94
    tail_df: float = 5.0  # Student-t degrees of freedom for fat-tail EDF
    drift_override: Optional[float] = None  # If None, estimated from asset returns (floored at r)


@dataclass
class StructuralOutput:
    model_mode: Literal["kmv_iterative", "classic_merton"]
    horizon_years: float
    equity_value: float
    equity_vol: float
    default_barrier: float
    risk_free_rate: float
    asset_value: float
    asset_vol: float
    asset_drift: float
    d1: float
    d2: float
    distance_to_default: float
    risk_neutral_pd: float
    gaussian_edf: float
    fat_tail_edf: float
    implied_rating: str
    implied_debt_value: float
    implied_yield: float
    implied_spread_bps: float
    leverage_ratio: float
    credit_delta_1pct_eq: float  # Change in fat-tail EDF (bps) for -1% equity drop
    credit_vega_1pct_vol: float  # Change in fat-tail EDF (bps) for +1% abs asset vol rise
    converged: bool
    iterations: int
    residual_error: float

    def to_dict(self) -> Dict:
        return asdict(self)


def bs_d1_d2(
    asset_value: float,
    debt_barrier: float,
    risk_free_rate: float,
    horizon_years: float,
    asset_vol: float,
) -> Tuple[float, float]:
    """Compute Black-Scholes-Merton d1 and d2."""
    if asset_value <= 0 or debt_barrier <= 0 or asset_vol <= 0 or horizon_years <= 0:
        raise ValueError("Inputs V_A, D, sigma_A, and T must be strictly positive.")
    sqrt_t = np.sqrt(horizon_years)
    d1 = (
        np.log(asset_value / debt_barrier)
        + (risk_free_rate + 0.5 * asset_vol**2) * horizon_years
    ) / (asset_vol * sqrt_t)
    d2 = d1 - asset_vol * sqrt_t
    return float(d1), float(d2)


def bs_equity_value(
    asset_value: float,
    debt_barrier: float,
    risk_free_rate: float,
    horizon_years: float,
    asset_vol: float,
) -> float:
    """Equity modeled as a European call option on firm assets."""
    d1, d2 = bs_d1_d2(asset_value, debt_barrier, risk_free_rate, horizon_years, asset_vol)
    return float(
        asset_value * norm.cdf(d1)
        - debt_barrier * np.exp(-risk_free_rate * horizon_years) * norm.cdf(d2)
    )


def compute_default_barrier(
    short_term_debt: float,
    long_term_debt: float,
    ltd_weight: float = 0.50,
    operating_leases: float = 0.0,
    include_leases: bool = False,
    cash: float = 0.0,
    use_net_debt: bool = False,
) -> float:
    """Compute KMV liability default barrier D with institutional safeguards."""
    raw_barrier = max(0.0, short_term_debt) + ltd_weight * max(0.0, long_term_debt)
    if include_leases:
        raw_barrier += 0.5 * max(0.0, operating_leases)
    if use_net_debt:
        # Never allow cash to eliminate more than 80% of gross debt barrier
        raw_barrier = max(raw_barrier * 0.20, raw_barrier - max(0.0, cash))
    # Floor at $1M to prevent division-by-zero for virtually debt-free balance sheets
    return float(max(raw_barrier, 1e6))


def compute_annualized_vol(
    prices: Sequence[float],
    method: Literal["sample", "ewma"] = "ewma",
    ewma_lambda: float = 0.94,
) -> float:
    """Estimate annualized volatility from a price or asset-value series."""
    arr = np.asarray(prices, dtype=float)
    arr = arr[np.isfinite(arr) & (arr > 0)]
    if len(arr) < 10:
        raise ValueError("At least 10 positive observations are required to estimate volatility.")
    log_ret = np.diff(np.log(arr))
    if method == "sample":
        daily_vol = float(np.std(log_ret, ddof=1))
    else:
        # RiskMetrics EWMA variance recursion
        var = float(np.var(log_ret[: min(20, len(log_ret))], ddof=1))
        for r_t in log_ret:
            var = ewma_lambda * var + (1.0 - ewma_lambda) * (r_t**2)
        daily_vol = float(np.sqrt(max(var, 1e-12)))
    return float(max(daily_vol * np.sqrt(TRADING_DAYS_PER_YEAR), 1e-4))


def map_dd_to_rating(dd: float) -> str:
    """Map physical Distance-to-Default (DD) to an institutional implied rating bucket."""
    if dd >= 7.5:
        return "AAA / AA+"
    if dd >= 6.0:
        return "AA / AA-"
    if dd >= 4.75:
        return "A+ / A"
    if dd >= 3.75:
        return "A- / BBB+"
    if dd >= 2.85:
        return "BBB / BBB-"
    if dd >= 2.00:
        return "BB+ / BB"
    if dd >= 1.35:
        return "BB- / B+"
    if dd >= 0.75:
        return "B / B-"
    return "CCC / Distressed"


def invert_asset_value(
    equity_value: float,
    debt_barrier: float,
    risk_free_rate: float,
    horizon_years: float,
    asset_vol: float,
) -> float:
    """Invert Black-Scholes equity equation for V_A given known E and sigma_A."""
    pv_debt = debt_barrier * np.exp(-risk_free_rate * horizon_years)
    # Lower bound: intrinsic asset value; upper bound: generous multiple
    low = max(equity_value * 1.000001, 1e3)
    high = max((equity_value + pv_debt) * 2.5, low * 10.0)

    def f(va: float) -> float:
        return bs_equity_value(va, debt_barrier, risk_free_rate, horizon_years, asset_vol) - equity_value

    # Expand upper bound if needed
    while f(high) < 0:
        high *= 2.0
    if f(low) > 0:
        return low
    return float(brentq(f, low, high, xtol=1e-9, maxiter=200))


def solve_classic_merton(
    equity_value: float,
    equity_vol: float,
    debt_barrier: float,
    risk_free_rate: float,
    params: SolverParams = SolverParams(),
) -> StructuralOutput:
    """Solve the 2-equation Merton (1974) system for (V_A, sigma_A)."""
    T = params.horizon_years
    pv_debt = debt_barrier * np.exp(-risk_free_rate * T)

    # Smart initial guess from leverage scaling
    v0 = equity_value + pv_debt
    s0 = max(equity_vol * (equity_value / v0), 0.02)

    # Solve in log space (log V_A, log sigma_A) to guarantee positivity
    def residuals(x: np.ndarray) -> np.ndarray:
        va = float(np.exp(x[0]))
        sa = float(np.exp(x[1]))
        d1, d2 = bs_d1_d2(va, debt_barrier, risk_free_rate, T, sa)
        eq_est = va * norm.cdf(d1) - pv_debt * norm.cdf(d2)
        vol_est = (va / equity_value) * norm.cdf(d1) * sa
        return np.array(
            [
                (eq_est - equity_value) / equity_value,
                (vol_est - equity_vol) / max(equity_vol, 1e-4),
            ],
            dtype=float,
        )

    sol = root(residuals, x0=np.array([np.log(v0), np.log(s0)]), method="hybr", tol=1e-10)
    if not sol.success:
        sol = root(residuals, x0=np.array([np.log(v0), np.log(s0)]), method="lm", tol=1e-10)

    va_hat = float(np.exp(sol.x[0]))
    sa_hat = float(np.exp(sol.x[1]))
    res_norm = float(np.linalg.norm(residuals(sol.x)))
    drift = params.drift_override if params.drift_override is not None else risk_free_rate + 0.03

    return _build_output(
        model_mode="classic_merton",
        equity_value=equity_value,
        equity_vol=equity_vol,
        debt_barrier=debt_barrier,
        risk_free_rate=risk_free_rate,
        asset_value=va_hat,
        asset_vol=sa_hat,
        asset_drift=drift,
        params=params,
        converged=bool(sol.success and res_norm < 1e-5),
        iterations=int(getattr(sol, "nfev", 1)),
        residual_error=res_norm,
    )


def solve_kmv_iterative(
    equity_cap_series: Sequence[float],
    debt_barrier: float,
    risk_free_rate: float,
    params: SolverParams = SolverParams(),
    max_iter: int = 100,
    tol: float = 1e-6,
) -> Tuple[StructuralOutput, np.ndarray]:
    """Moody's KMV / Vassalou-Xing iterative fixed-point asset volatility solver.

    Returns (StructuralOutput, implied_asset_value_series).
    """
    eq_arr = np.asarray(equity_cap_series, dtype=float)
    eq_arr = eq_arr[np.isfinite(eq_arr) & (eq_arr > 0)]
    if len(eq_arr) < 30:
        raise ValueError("At least 30 daily market-cap observations required for KMV iteration.")

    T = params.horizon_years
    current_eq = float(eq_arr[-1])
    eq_vol = compute_annualized_vol(eq_arr, method=params.vol_method, ewma_lambda=params.ewma_lambda)

    # Initial asset vol guess
    sigma_a = max(eq_vol * (current_eq / (current_eq + debt_barrier)), 0.02)
    converged = False
    residual = 1.0
    iterations = 0
    va_series = np.empty_like(eq_arr)

    for it in range(1, max_iter + 1):
        iterations = it
        for idx, eq_t in enumerate(eq_arr):
            va_series[idx] = invert_asset_value(eq_t, debt_barrier, risk_free_rate, T, sigma_a)

        new_sigma_a = compute_annualized_vol(
            va_series, method=params.vol_method, ewma_lambda=params.ewma_lambda
        )
        residual = abs(new_sigma_a - sigma_a)
        sigma_a = new_sigma_a
        if residual < tol:
            converged = True
            break

    # Final asset series with converged sigma_a
    for idx, eq_t in enumerate(eq_arr):
        va_series[idx] = invert_asset_value(eq_t, debt_barrier, risk_free_rate, T, sigma_a)

    # Estimate physical asset drift mu_A (annualized log return + 0.5*sigma^2),
    # winsorized to [risk_free_rate, risk_free_rate + 12%] per institutional practice
    if params.drift_override is not None:
        mu_a = float(params.drift_override)
    else:
        log_ret_a = np.diff(np.log(va_series))
        raw_mu = float(np.mean(log_ret_a) * TRADING_DAYS_PER_YEAR + 0.5 * sigma_a**2)
        mu_a = float(np.clip(raw_mu, risk_free_rate, risk_free_rate + 0.12))

    output = _build_output(
        model_mode="kmv_iterative",
        equity_value=current_eq,
        equity_vol=eq_vol,
        debt_barrier=debt_barrier,
        risk_free_rate=risk_free_rate,
        asset_value=float(va_series[-1]),
        asset_vol=sigma_a,
        asset_drift=mu_a,
        params=params,
        converged=converged,
        iterations=iterations,
        residual_error=residual,
    )
    return output, va_series


def _build_output(
    model_mode: Literal["kmv_iterative", "classic_merton"],
    equity_value: float,
    equity_vol: float,
    debt_barrier: float,
    risk_free_rate: float,
    asset_value: float,
    asset_vol: float,
    asset_drift: float,
    params: SolverParams,
    converged: bool,
    iterations: int,
    residual_error: float,
) -> StructuralOutput:
    T = params.horizon_years
    d1, d2 = bs_d1_d2(asset_value, debt_barrier, risk_free_rate, T, asset_vol)

    # Physical Distance-to-Default
    dd = float(
        (np.log(asset_value / debt_barrier) + (asset_drift - 0.5 * asset_vol**2) * T)
        / (asset_vol * np.sqrt(T))
    )
    risk_neutral_pd = float(norm.cdf(-d2))
    gaussian_edf = float(norm.cdf(-dd))

    # Fat-tail Student-t EDF (standardized to unit variance so scale matches DD)
    df = max(params.tail_df, 2.5)
    t_scale = np.sqrt((df - 2.0) / df)
    fat_tail_edf = float(student_t.cdf(-dd / t_scale, df=df))

    # Implied risky debt value, yield, and credit spread
    implied_debt = max(asset_value - equity_value, 1.0)
    implied_yield = float(-np.log(implied_debt / debt_barrier) / T)
    implied_spread_bps = float(max((implied_yield - risk_free_rate) * 10_000.0, 0.0))
    leverage_ratio = float(debt_barrier / asset_value)

    # Credit Greeks (finite-difference shocks in basis points of fat-tail EDF)
    va_eq_down = invert_asset_value(equity_value * 0.99, debt_barrier, risk_free_rate, T, asset_vol)
    dd_eq_down = (
        np.log(va_eq_down / debt_barrier) + (asset_drift - 0.5 * asset_vol**2) * T
    ) / (asset_vol * np.sqrt(T))
    edf_eq_down = float(student_t.cdf(-dd_eq_down / t_scale, df=df))
    credit_delta_1pct_eq = float((edf_eq_down - fat_tail_edf) * 10_000.0)

    vol_up = asset_vol + 0.01
    dd_vol_up = (
        np.log(asset_value / debt_barrier) + (asset_drift - 0.5 * vol_up**2) * T
    ) / (vol_up * np.sqrt(T))
    edf_vol_up = float(student_t.cdf(-dd_vol_up / t_scale, df=df))
    credit_vega_1pct_vol = float((edf_vol_up - fat_tail_edf) * 10_000.0)

    return StructuralOutput(
        model_mode=model_mode,
        horizon_years=T,
        equity_value=equity_value,
        equity_vol=equity_vol,
        default_barrier=debt_barrier,
        risk_free_rate=risk_free_rate,
        asset_value=asset_value,
        asset_vol=asset_vol,
        asset_drift=asset_drift,
        d1=d1,
        d2=d2,
        distance_to_default=dd,
        risk_neutral_pd=risk_neutral_pd,
        gaussian_edf=gaussian_edf,
        fat_tail_edf=fat_tail_edf,
        implied_rating=map_dd_to_rating(dd),
        implied_debt_value=implied_debt,
        implied_yield=implied_yield,
        implied_spread_bps=implied_spread_bps,
        leverage_ratio=leverage_ratio,
        credit_delta_1pct_eq=credit_delta_1pct_eq,
        credit_vega_1pct_vol=credit_vega_1pct_vol,
        converged=converged,
        iterations=iterations,
        residual_error=residual_error,
    )


def compute_stress_matrix(
    base_output: StructuralOutput,
    params: SolverParams = SolverParams(),
    equity_shocks: Sequence[float] = (-0.50, -0.35, -0.20, -0.10, 0.0, 0.15),
    vol_shocks: Sequence[float] = (-0.25, 0.0, 0.25, 0.50, 1.00),
) -> List[Dict]:
    """Generate 2D macro stress heatmap (Equity Drawdown x Asset Vol Shock)."""
    T = params.horizon_years
    df = max(params.tail_df, 2.5)
    t_scale = np.sqrt((df - 2.0) / df)
    cells: List[Dict] = []

    for eq_shock in equity_shocks:
        shocked_eq = max(base_output.equity_value * (1.0 + eq_shock), 1e5)
        for v_shock in vol_shocks:
            shocked_vol = max(base_output.asset_vol * (1.0 + v_shock), 0.02)
            va_s = invert_asset_value(
                shocked_eq,
                base_output.default_barrier,
                base_output.risk_free_rate,
                T,
                shocked_vol,
            )
            dd_s = float(
                (
                    np.log(va_s / base_output.default_barrier)
                    + (base_output.asset_drift - 0.5 * shocked_vol**2) * T
                )
                / (shocked_vol * np.sqrt(T))
            )
            edf_s = float(student_t.cdf(-dd_s / t_scale, df=df))
            cells.append(
                {
                    "equity_shock_pct": round(eq_shock * 100, 1),
                    "vol_shock_pct": round(v_shock * 100, 1),
                    "distance_to_default": round(dd_s, 2),
                    "fat_tail_edf_pct": round(edf_s * 100, 4),
                    "implied_rating": map_dd_to_rating(dd_s),
                }
            )
    return cells


def compute_rolling_history(
    dates: Sequence[str],
    va_series: np.ndarray,
    debt_barrier: float,
    asset_vol: float,
    asset_drift: float,
    params: SolverParams = SolverParams(),
    sample_every: int = 5,
) -> List[Dict]:
    """Downsample daily implied asset path into clean time-series points for charting."""
    T = params.horizon_years
    df = max(params.tail_df, 2.5)
    t_scale = np.sqrt((df - 2.0) / df)
    n = min(len(dates), len(va_series))
    indices = list(range(0, n, max(1, sample_every)))
    if n > 0 and indices[-1] != n - 1:
        indices.append(n - 1)

    history: List[Dict] = []
    for idx in indices:
        va_t = float(va_series[idx])
        dd_t = float(
            (np.log(va_t / debt_barrier) + (asset_drift - 0.5 * asset_vol**2) * T)
            / (asset_vol * np.sqrt(T))
        )
        edf_t = float(student_t.cdf(-dd_t / t_scale, df=df))
        history.append(
            {
                "date": dates[idx],
                "asset_value_b": round(va_t / 1e9, 3),
                "default_barrier_b": round(debt_barrier / 1e9, 3),
                "distance_to_default": round(dd_t, 2),
                "fat_tail_edf_pct": round(edf_t * 100, 4),
            }
        )
    return history
