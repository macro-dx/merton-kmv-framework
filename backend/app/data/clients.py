"""External API clients: FRED Treasury Curve, Massive (Polygon), SEC EDGAR XBRL, and yfinance fallback."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

import httpx
import yfinance as yf

FRED_SERIES_MAP = {
    1: "DGS1",
    2: "DGS2",
    3: "DGS3",
    5: "DGS5",
    10: "DGS10",
}

FALLBACK_TREASURY_CURVE = {
    1: 0.0420,
    2: 0.0425,
    3: 0.0430,
    5: 0.0440,
    10: 0.0455,
}


@dataclass
class BalanceSheetSnapshot:
    ticker: str
    short_term_debt: float
    long_term_debt: float
    cash: float
    operating_leases: float
    shares_outstanding: float
    filing_date: str
    form_type: str
    source: str
    tags_used: Dict[str, str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class EquityMarketSnapshot:
    ticker: str
    dates: List[str]
    closes: List[float]
    latest_price: float
    shares_outstanding: float
    market_cap: float
    source: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def fetch_treasury_yield(horizon_years: float, fred_api_key: str) -> Tuple[float, str]:
    """Fetch latest US Treasury constant maturity yield from FRED API."""
    nearest = min(FRED_SERIES_MAP.keys(), key=lambda k: abs(k - horizon_years))
    series_id = FRED_SERIES_MAP[nearest]

    if fred_api_key:
        url = "https://api.stlouisfed.org/fred/series/observations"
        params = {
            "series_id": series_id,
            "api_key": fred_api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": 10,
        }
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                observations = resp.json().get("observations", [])
                for obs in observations:
                    val = obs.get("value")
                    if val and val != ".":
                        return float(val) / 100.0, f"FRED:{series_id} ({obs.get('date')})"
        except Exception:
            pass

    return FALLBACK_TREASURY_CURVE[nearest], f"Fallback:{series_id}"


def fetch_equity_market_data(
    ticker: str,
    massive_api_key: str = "",
    lookback_days: int = 380,
) -> EquityMarketSnapshot:
    """Fetch 1Y daily close series and shares outstanding.

    Tries Massive API (formerly Polygon.io) first; gracefully falls back to yfinance
    if Massive rate-limits (5 req/min on Basic tier) or omits shares.
    """
    end_dt = date.today()
    start_dt = end_dt - timedelta(days=lookback_days)

    dates: List[str] = []
    closes: List[float] = []
    shares: Optional[float] = None
    source = "massive"

    if massive_api_key:
        try:
            with httpx.Client(timeout=20.0) as client:
                aggs_url = (
                    f"https://api.massive.com/v2/aggs/ticker/{ticker}/range/1/day/"
                    f"{start_dt.isoformat()}/{end_dt.isoformat()}"
                )
                r_aggs = client.get(
                    aggs_url,
                    params={"adjusted": "true", "sort": "asc", "limit": 500, "apiKey": massive_api_key},
                )
                if r_aggs.status_code == 200:
                    results = r_aggs.json().get("results") or []
                    for bar in results:
                        ts_ms = bar.get("t")
                        c = bar.get("c")
                        if ts_ms and c and c > 0:
                            d_str = date.fromtimestamp(ts_ms / 1000.0).isoformat()
                            dates.append(d_str)
                            closes.append(float(c))

                ref_url = f"https://api.massive.com/v3/reference/tickers/{ticker}"
                r_ref = client.get(ref_url, params={"apiKey": massive_api_key})
                if r_ref.status_code == 200:
                    res = r_ref.json().get("results") or {}
                    shares = (
                        res.get("weighted_shares_outstanding")
                        or res.get("share_class_shares_outstanding")
                    )
                    if shares:
                        shares = float(shares)
        except Exception:
            pass

    # Fallback / supplement via yfinance
    if len(closes) < 60 or not shares:
        yt = yf.Ticker(ticker)
        if len(closes) < 60:
            hist = yt.history(period="15mo", auto_adjust=True)
            if hist is not None and not hist.empty:
                dates = [idx.strftime("%Y-%m-%d") for idx in hist.index]
                closes = [float(x) for x in hist["Close"].tolist()]
                source = "yfinance"
        if not shares:
            info = yt.fast_info
            shares = float(getattr(info, "shares", 0) or 0)
            if not shares:
                full_info = yt.info or {}
                shares = float(full_info.get("sharesOutstanding") or 0)
            if source == "massive":
                source = "massive+yfinance_shares"

    if len(closes) < 30 or not shares or shares <= 0:
        raise RuntimeError(f"Insufficient market data retrieved for {ticker}.")

    # Keep the trailing 252 trading days (~1Y)
    dates = dates[-252:]
    closes = closes[-252:]
    latest_price = closes[-1]
    market_cap = latest_price * shares

    return EquityMarketSnapshot(
        ticker=ticker,
        dates=dates,
        closes=closes,
        latest_price=latest_price,
        shares_outstanding=shares,
        market_cap=market_cap,
        source=source,
    )


def _extract_latest_xbrl_fact(
    us_gaap: Dict[str, Any],
    candidate_tags: List[str],
    unit: str = "USD",
) -> Tuple[Optional[float], Optional[str], Optional[str], Optional[str]]:
    """Return (value, filing_date, form_type, tag_name) for the newest 10-K/10-Q balance-sheet fact."""
    best: Optional[Tuple[str, float, str, str]] = None  # (end_date, val, form, tag)
    for tag in candidate_tags:
        concept = us_gaap.get(tag)
        if not concept:
            continue
        entries = (concept.get("units") or {}).get(unit) or []
        valid = [
            e
            for e in entries
            if e.get("form") in ("10-K", "10-Q", "20-F")
            and e.get("val") is not None
            and e.get("end")
        ]
        if not valid:
            continue
        newest = max(valid, key=lambda e: (e.get("end", ""), e.get("filed", "")))
        cand = (str(newest["end"]), float(newest["val"]), str(newest["form"]), tag)
        if best is None or cand[0] > best[0]:
            best = cand
    if best is None:
        return None, None, None, None
    return best[1], best[0], best[2], best[3]


def fetch_balance_sheet(
    ticker: str,
    cik: str,
    sec_user_agent: str,
    massive_api_key: str = "",
    fallback_shares: float = 0.0,
) -> BalanceSheetSnapshot:
    """Fetch authoritative balance-sheet debt structure via SEC EDGAR XBRL API.

    Falls back to Massive financials (if enabled on plan) or yfinance balance sheet
    if a specific tag is missing.
    """
    std_val: Optional[float] = None
    ltd_val: Optional[float] = None
    cash_val: Optional[float] = None
    lease_val: Optional[float] = None
    filing_date = ""
    form_type = ""
    tags_used: Dict[str, str] = {}
    source = "SEC_EDGAR_XBRL"

    # 1. Authoritative SEC EDGAR CompanyFacts API (100% free)
    edgar_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    headers = {"User-Agent": sec_user_agent, "Accept-Encoding": "gzip, deflate"}
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            resp = client.get(edgar_url)
            if resp.status_code == 200:
                facts = resp.json().get("facts", {})
                gaap = facts.get("us-gaap") or facts.get("ifrs-full") or {}

                std_val, d1, f1, t1 = _extract_latest_xbrl_fact(
                    gaap,
                    [
                        "DebtCurrent",
                        "ShortTermBorrowings",
                        "LongTermDebtCurrent",
                        "ShortTermDebtAndCurrentPortionOfLongTermDebt",
                        "CommercialPaper",
                    ],
                )
                if t1:
                    tags_used["short_term_debt"] = t1
                    filing_date, form_type = d1 or filing_date, f1 or form_type

                ltd_val, d2, f2, t2 = _extract_latest_xbrl_fact(
                    gaap,
                    [
                        "LongTermDebtNoncurrent",
                        "LongTermDebt",
                        "LongTermDebtAndCapitalLeaseObligations",
                        "LongTermBorrowings",
                    ],
                )
                if t2:
                    tags_used["long_term_debt"] = t2
                    if (d2 or "") >= filing_date:
                        filing_date, form_type = d2 or filing_date, f2 or form_type

                cash_val, _, _, t3 = _extract_latest_xbrl_fact(
                    gaap,
                    [
                        "CashAndCashEquivalentsAtCarryingValue",
                        "CashCashEquivalentsAndShortTermInvestments",
                        "CashAndCashEquivalents",
                    ],
                )
                if t3:
                    tags_used["cash"] = t3

                lease_val, _, _, t4 = _extract_latest_xbrl_fact(
                    gaap,
                    [
                        "OperatingLeaseLiabilityNoncurrent",
                        "OperatingLeaseLiability",
                    ],
                )
                if t4:
                    tags_used["operating_leases"] = t4
    except Exception:
        pass

    # 2. Optional Massive Financials endpoint check (if plan authorizes it and EDGAR missed debt)
    if massive_api_key and ltd_val is None:
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.get(
                    "https://api.massive.com/stocks/financials/v1/balance-sheets",
                    params={"ticker": ticker, "limit": 1, "apiKey": massive_api_key},
                )
                if r.status_code == 200:
                    rows = r.json().get("results") or []
                    if rows:
                        bs = rows[0]
                        std_val = std_val if std_val is not None else float(bs.get("short_term_debt") or 0.0)
                        ltd_val = float(bs.get("long_term_debt") or 0.0)
                        cash_val = cash_val if cash_val is not None else float(bs.get("cash_and_equivalents") or 0.0)
                        filing_date = bs.get("period_end") or filing_date
                        form_type = bs.get("timeframe", "10-Q").upper()
                        source = "MASSIVE_FINANCIALS"
        except Exception:
            pass

    # 3. yfinance quarterly balance-sheet fallback if still missing core debt
    if ltd_val is None:
        yt = yf.Ticker(ticker)
        bs_df = yt.quarterly_balance_sheet
        if bs_df is None or bs_df.empty:
            bs_df = yt.balance_sheet
        if bs_df is not None and not bs_df.empty:
            col = bs_df.columns[0]
            filing_date = str(col.date()) if hasattr(col, "date") else str(col)
            form_type = "10-Q/10-K"
            source = "YFINANCE_BS_FALLBACK"

            def _pick(keys: List[str]) -> float:
                for k in keys:
                    if k in bs_df.index:
                        val = bs_df.loc[k, col]
                        if val == val and val is not None:  # not NaN
                            return float(val)
                return 0.0

            std_val = std_val if std_val is not None else _pick(["Current Debt", "Current Debt And Capital Lease Obligation"])
            ltd_val = _pick(["Long Term Debt", "Long Term Debt And Capital Lease Obligation", "Total Debt"])
            cash_val = cash_val if cash_val is not None else _pick(["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"])
            lease_val = lease_val if lease_val is not None else _pick(["Long Term Capital Lease Obligation"])
            tags_used["fallback"] = "yfinance_balance_sheet"

    return BalanceSheetSnapshot(
        ticker=ticker,
        short_term_debt=float(max(std_val or 0.0, 0.0)),
        long_term_debt=float(max(ltd_val or 0.0, 0.0)),
        cash=float(max(cash_val or 0.0, 0.0)),
        operating_leases=float(max(lease_val or 0.0, 0.0)),
        shares_outstanding=float(fallback_shares),
        filing_date=filing_date or date.today().isoformat(),
        form_type=form_type or "10-Q",
        source=source,
        tags_used=tags_used,
    )
