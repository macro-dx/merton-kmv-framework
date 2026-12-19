"""FastAPI entrypoint for the Merton & KMV Structural Default Framework."""

from __future__ import annotations

import json
import re
from typing import Any, Dict

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.schemas import StressOverrideRequest
from app.config import CURATED_UNIVERSE, PROJECT_ROOT, get_settings
from app.data.service import TickerNotAllowedError, run_structural_analysis
from app.quant.merton_kmv import SolverParams

settings = get_settings()

app = FastAPI(
    title="Merton & KMV Structural Default Framework API",
    version="0.1.0",
    description=(
        "Institutional structural credit risk engine restricted to a curated, "
        "conflict-free universe (Top 5 by weight across XLP, XLI, and XLB)."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "universe_size": str(len(CURATED_UNIVERSE))}


@app.get("/api/v1/universe")
def get_universe() -> Dict[str, Any]:
    grouped: Dict[str, list] = {"XLP": [], "XLI": [], "XLB": []}
    for m in CURATED_UNIVERSE.values():
        grouped[m.etf].append(
            {
                "ticker": m.ticker,
                "name": m.name,
                "etf": m.etf,
                "sector": m.sector,
                "cik": m.cik,
            }
        )
    return {
        "policy": "Restricted to Top 5 by weighting across XLP, XLI, and XLB (excludes Energy and Financials).",
        "etfs": grouped,
    }


@app.get("/api/v1/merton/{ticker}")
def analyze_ticker(
    ticker: str,
    model_mode: str = Query("kmv_iterative", pattern="^(kmv_iterative|classic_merton)$"),
    horizon_years: float = Query(1.0, ge=0.5, le=10.0),
    ltd_weight: float = Query(0.50, ge=0.25, le=1.00),
    vol_method: str = Query("ewma", pattern="^(sample|ewma)$"),
    force_refresh: bool = Query(False),
) -> Dict[str, Any]:
    params = SolverParams(
        horizon_years=horizon_years,
        ltd_weight=ltd_weight,
        vol_method=vol_method,  # type: ignore[arg-type]
    )
    try:
        return run_structural_analysis(
            ticker=ticker,
            model_mode=model_mode,  # type: ignore[arg-type]
            params=params,
            force_refresh=force_refresh,
        )
    except TickerNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Model execution failed: {exc}") from exc


@app.post("/api/v1/merton/stress")
def run_custom_stress(req: StressOverrideRequest) -> Dict[str, Any]:
    params = SolverParams(
        horizon_years=req.horizon_years,
        ltd_weight=req.ltd_weight,
        include_leases=req.include_leases,
        use_net_debt=req.use_net_debt,
        vol_method=req.vol_method,
        tail_df=req.tail_df,
        drift_override=req.drift_override,
    )
    try:
        return run_structural_analysis(
            ticker=req.ticker,
            model_mode=req.model_mode,
            params=params,
            force_refresh=False,
        )
    except TickerNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Stress run failed: {exc}") from exc


@app.post("/api/v1/merton/{ticker}/brief")
def generate_verified_credit_brief(ticker: str) -> Dict[str, Any]:
    """Generate an executive credit brief via OpenAI with automated numeric verification."""
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured.")

    try:
        result = run_structural_analysis(ticker=ticker, model_mode="kmv_iterative")
    except TickerNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    m = result["model"]
    c = result["company"]
    ground_truth = {
        "ticker": c["ticker"],
        "company_name": c["name"],
        "sector": c["sector"],
        "distance_to_default": round(m["distance_to_default"], 2),
        "fat_tail_edf_pct": round(m["fat_tail_edf"] * 100.0, 4),
        "implied_rating": m["implied_rating"],
        "asset_value_b": round(m["asset_value"] / 1e9, 2),
        "default_barrier_b": round(m["default_barrier"] / 1e9, 2),
        "asset_vol_pct": round(m["asset_vol"] * 100.0, 2),
        "implied_spread_bps": round(m["implied_spread_bps"], 1),
        "leverage_pct": round(m["leverage_ratio"] * 100.0, 1),
    }

    prompt = (
        "You are a senior institutional credit risk officer. Using ONLY the verified JSON metrics below, "
        "return a strict JSON object with keys: `headline` (1 sentence), `bullets` (array of 3 concise "
        "institutional credit takeaways), and `key_risk` (1 sentence). Do not invent any numbers outside "
        f"the provided JSON.\n\nMetrics:\n{json.dumps(ground_truth, indent=2)}"
    )

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "gpt-4o-mini",
                    "response_format": {"type": "json_object"},
                    "temperature": 0.1,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            brief = json.loads(resp.json()["choices"][0]["message"]["content"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OpenAI brief generation failed: {exc}") from exc

    # Lightweight automated numeric audit check against ground truth
    text_blob = json.dumps(brief)
    dd_str = f"{ground_truth['distance_to_default']:.2f}"
    cited_numbers = re.findall(r"\d+\.\d+", text_blob)
    allowed_vals = {
        round(float(v), 2)
        for v in ground_truth.values()
        if isinstance(v, (int, float))
    } | {round(float(v), 4) for v in ground_truth.values() if isinstance(v, (int, float))}
    unverified = [n for n in cited_numbers if round(float(n), 2) not in allowed_vals and round(float(n), 4) not in allowed_vals]

    return {
        "ticker": c["ticker"],
        "run_id": result["run_id"],
        "brief": brief,
        "verification": {
            "dd_cited_accurately": dd_str in text_blob,
            "unverified_floats": unverified,
            "passed": len(unverified) == 0,
        },
        "ground_truth": ground_truth,
    }


# Serve pre-computed nightly snapshots and editorial monochrome frontend
_snapshots_dir = PROJECT_ROOT / "data" / "snapshots"
_frontend_dir = PROJECT_ROOT / "frontend"
if _snapshots_dir.exists():
    app.mount("/snapshots", StaticFiles(directory=str(_snapshots_dir)), name="snapshots")
if _frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")

