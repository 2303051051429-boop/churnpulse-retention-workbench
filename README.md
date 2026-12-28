# ChurnPulse

Cohort survival modeling, causal uplift attribution, and a live retention ROI simulator for B2B EdTech SaaS accounts.

Built with **PostgreSQL 16** (plus zero-config **DuckDB** local mode), **Lifelines**, **scikit-survival**, **LightGBM**, **FastAPI** (SSE live stream), and **React + Recharts**.

---

## What's Inside

- **Cohort & Health SQL Mart** (`sql/postgres/002_marts.sql`, mirrored in `sql/duckdb/002_marts.sql`) — Window-function views separating revenue-weighted **NRR** from **logo retention**, discrete monthly hazard rates, 6-month engagement decay slopes (`REGR_SLOPE`), and `15+ DPD` billing delinquency flags.
- **Right-Censored Survival Engine** (`src/churnpulse/models/survival.py`) — Segment Kaplan-Meier curves with Greenwood CIs, L2-regularized CoxPH model, Schoenfeld proportional-hazards check, **C-index**, and IPCW **time-dependent Brier / Integrated Brier score** on a chronological out-of-time split.
- **Causal Uplift Scorer** (`src/churnpulse/models/uplift.py`) — LightGBM **T-Learner** (plus **X-Learner** benchmark) evaluated on OOT **Qini curves / AUUC / Uplift@Top-k%**. Separates *Persuadables*, *Sure Things*, *Lost Causes*, and *Sleeping Dogs*.
- **Real-Time Telemetry Stream** (`src/churnpulse/api/stream.py`) — SSE feed emitting usage drops, invoice failures, Sev-1 tickets, and LMS activations. Each event writes through to SQL, incrementally re-scores the affected account, and pushes live deltas to the UI.
- **Interactive Workbench UI** (`frontend/`) — Six views: Briefing, Cohorts Heatmap, Survival Diagnostics, Uplift Curves, What-If ROI Simulator, and Priority Accounts Registry with slide-over Account Dossier & CSV export.

---

## Quick Start (Local, Zero Docker Required)

Uses Python 3.11 + DuckDB (running identical window-function SQL as PostgreSQL) and Node/Vite.

```powershell
# 1. Start both FastAPI (port 8000) and React UI (port 5173)
.\start_local.ps1
```

Or run manually in two terminals:

```powershell
# Terminal 1 — API + live SSE telemetry (auto-seeds & trains on first boot)
.\.venv\Scripts\python.exe -m uvicorn churnpulse.api.app:app --reload --port 8000

# Terminal 2 — React workbench
cd frontend
npm run dev
```

Open `http://127.0.0.1:5173`. API docs live at `http://127.0.0.1:8000/docs`.

---

## Quick Start (Docker Compose + PostgreSQL 16)

```bash
cp .env.example .env
docker compose up --build
```

- Web UI (Nginx reverse proxy incl. unbuffered SSE): `http://localhost:8080`
- FastAPI: `http://localhost:8000`
- PostgreSQL 16 (auto-initialized from `sql/postgres/`): `localhost:5432`

---

## Tests, Pipeline CLI & Evaluation Notebook

```powershell
# Re-seed deterministic dataset & print OOT metrics
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m churnpulse.pipeline

# Run Pytest data-contract, modeling & API smoke tests
.\.venv\Scripts\pytest.exe

# Build & execute the statistical evaluation notebook
.\.venv\Scripts\python.exe scripts\build_notebook.py
```

Methodology details, assumptions, PH violation notes, and SLOs are documented in [docs/METHODOLOGY.md](docs/METHODOLOGY.md).
