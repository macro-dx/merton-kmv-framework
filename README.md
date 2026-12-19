# Merton & KMV Structural Default Framework

An institutional-grade structural credit risk engine implementing both the **Classic Merton (1974)** simultaneous nonlinear solver and the **Moody's KMV / Vassalou-Xing iterative asset volatility estimator**, paired with automated SEC EDGAR XBRL balance-sheet ingestion, fat-tail EDF calibration, and 2D macro stress testing.

## Architecture

```text
merton-kmv-framework/
├── backend/
│   └── app/
│       ├── api/        # FastAPI routes & Pydantic schemas
│       ├── data/       # SEC EDGAR XBRL, market data, FRED Treasury curve, SQL cache
│       └── quant/      # Merton solver, KMV iterative engine, EDF mapping, stress matrix
├── frontend/           # Editorial monochrome web UI (Next.js / React + Tailwind)
├── data/               # Local SQLite cache & pre-warmed ticker snapshots
├── tests/              # pytest numerical validation & boundary tests
├── pyproject.toml
└── requirements.txt
```

## Quickstart

```bash
# Activate virtual environment
source .venv/bin/activate

# Copy environment template
cp .env.example .env

# Run tests
pytest
```

## Author
**Fernando Nuño, CFA** — [github.com/macro-dx](https://github.com/macro-dx)
