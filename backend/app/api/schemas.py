"""Pydantic request and response schemas for the Merton & KMV API."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class StressOverrideRequest(BaseModel):
    ticker: str = Field(..., description="Must be in the curated XLP/XLI/XLB universe.")
    model_mode: Literal["kmv_iterative", "classic_merton"] = "kmv_iterative"
    horizon_years: float = Field(1.0, ge=0.5, le=10.0)
    ltd_weight: float = Field(0.50, ge=0.25, le=1.00)
    include_leases: bool = False
    use_net_debt: bool = False
    vol_method: Literal["sample", "ewma"] = "ewma"
    tail_df: float = Field(5.0, ge=3.0, le=30.0)
    drift_override: Optional[float] = Field(None, ge=-0.10, le=0.25)


class BriefRequest(BaseModel):
    access_code: str = Field(..., min_length=1, max_length=128)

