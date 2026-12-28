from __future__ import annotations

from pathlib import Path
import nbformat as nbf
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
NB_PATH = ROOT / "notebooks" / "evaluation.ipynb"


def build_notebook() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.metadata = {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": "3.11"},
    }

    cells = [
        nbf.v4.new_markdown_cell(
            "# ChurnPulse — Statistical Evaluation Notebook\n\n"
            "End-to-end validation of the right-censored survival engine (Kaplan-Meier + CoxPH) "
            "and causal uplift scorer (LightGBM T-Learner vs X-Learner) using strict temporal out-of-time splits.\n\n"
            "- Seed: `20260417` (`n = 2,400` B2B EdTech accounts)\n"
            "- Evaluation date: `2026-06-30`\n"
            "- Metrics: C-index, Time-dependent Brier / IBS, Schoenfeld PH diagnostics, Qini & AUUC."
        ),
        nbf.v4.new_code_cell(
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, str(Path.cwd().parent / 'src') if (Path.cwd().parent / 'src').exists() else str(Path.cwd() / 'src'))\n\n"
            "import pandas as pd\n"
            "import matplotlib.pyplot as plt\n"
            "from churnpulse.config import get_settings\n"
            "from churnpulse.db.store import DataStore\n"
            "from churnpulse.models.survival import fit_survival_engine, score_accounts_survival\n"
            "from churnpulse.models.uplift import fit_uplift_engine, score_accounts_uplift, simulate_retention_campaign\n\n"
            "plt.rcParams.update({'figure.facecolor': '#faf9f6', 'axes.facecolor': '#ffffff', 'axes.edgecolor': '#c8c5b9'})\n"
            "settings = get_settings()\n"
            "store = DataStore(settings)\n"
            "store.seed_if_empty()\n"
            "health = store.get_account_health_mart()\n"
            "cohorts = store.get_cohort_retention()\n"
            "interventions = store.get_interventions_with_features()\n"
            "print(f'Accounts: {len(health)} | Censoring rate: {1 - health.is_event.mean():.1%} | Interventions: {len(interventions)}')"
        ),
        nbf.v4.new_markdown_cell("## 1. Cohort Retention Mart — NRR vs Logo Retention"),
        nbf.v4.new_code_cell(
            "avg_ret = cohorts[cohorts.tenure_month <= 12].groupby('tenure_month')[['nrr_retention', 'logo_retention']].mean()\n"
            "display(avg_ret.round(4))\n"
            "fig, ax = plt.subplots(figsize=(8, 3.6))\n"
            "ax.plot(avg_ret.index, avg_ret['nrr_retention'], marker='o', color='#1b5e48', label='Avg NRR')\n"
            "ax.plot(avg_ret.index, avg_ret['logo_retention'], marker='s', linestyle='--', color='#2b4e7d', label='Avg Logo Retention')\n"
            "ax.set_title('M0–M12 Cohort Retention: Revenue Expansion vs Logo Survival')\n"
            "ax.set_xlabel('Tenure Month'); ax.set_ylabel('Retention Ratio'); ax.grid(alpha=0.25); ax.legend()\n"
            "plt.tight_layout(); plt.show()"
        ),
        nbf.v4.new_markdown_cell("## 2. Survival Modeling — Kaplan-Meier, CoxPH, C-Index & Brier Score"),
        nbf.v4.new_code_cell(
            "surv = fit_survival_engine(health, oot_cutoff=settings.oot_cutoff)\n"
            "print('Survival metrics (OOT):')\n"
            "for k in ['c_index_train', 'c_index_oot', 'integrated_brier_oot', 'brier_90d', 'brier_180d', 'oot_split_date', 'ph_violations_count']:\n"
            "    print(f'  {k}: {surv.metrics[k]}')\n\n"
            "fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))\n"
            "for tier, col in [('Starter', '#b4412d'), ('Campus', '#2b4e7d'), ('District', '#1b5e48')]:\n"
            "    pts = pd.DataFrame(surv.km_curves['tier'][tier])\n"
            "    axes[0].step(pts['day'], pts['survival'], where='post', color=col, label=tier, lw=2)\n"
            "axes[0].set_title('Kaplan-Meier Survival by Tier')\n"
            "axes[0].set_xlabel('Days'); axes[0].set_ylabel('S(t)'); axes[0].grid(alpha=0.25); axes[0].legend()\n\n"
            "brier_df = pd.DataFrame(surv.metrics['brier_by_time'])\n"
            "if not brier_df.empty:\n"
            "    axes[1].bar(brier_df['day'], brier_df['brier_score'], width=18, color='#2b4e7d')\n"
            "axes[1].set_title('OOT Time-Dependent Brier Score')\n"
            "axes[1].set_xlabel('Follow-up Days'); axes[1].set_ylabel('Brier Score'); axes[1].grid(axis='y', alpha=0.25)\n"
            "plt.tight_layout(); plt.show()\n\n"
            "print('Top Schoenfeld PH assumption diagnostics:')\n"
            "display(pd.DataFrame(surv.ph_diagnostics).head(8))"
        ),
        nbf.v4.new_markdown_cell("## 3. Causal Uplift — LightGBM T-Learner vs X-Learner & Qini Curve"),
        nbf.v4.new_code_cell(
            "uplift = fit_uplift_engine(interventions, seed=settings.seed)\n"
            "print('T-Learner (OOT):', uplift.metrics['t_learner'])\n"
            "print('X-Learner (OOT):', uplift.metrics['x_learner'])\n\n"
            "qt = pd.DataFrame(uplift.qini_curve_t)\n"
            "qx = pd.DataFrame(uplift.qini_curve_x)\n"
            "fig, ax = plt.subplots(figsize=(8, 3.8))\n"
            "ax.plot(qt['pct_targeted'], qt['qini_gain'], marker='o', color='#1b5e48', label='LightGBM T-Learner')\n"
            "ax.plot(qx['pct_targeted'], qx['qini_gain'], color='#2b4e7d', lw=2, label='LightGBM X-Learner')\n"
            "ax.plot(qt['pct_targeted'], qt['random_gain'], linestyle='--', color='#767d88', label='Random Baseline')\n"
            "ax.set_title('Out-of-Time Cumulative Qini Curve (Churn Reduction)')\n"
            "ax.set_xlabel('% Accounts Targeted'); ax.set_ylabel('Incremental Retained Accounts')\n"
            "ax.grid(alpha=0.25); ax.legend(); plt.tight_layout(); plt.show()"
        ),
        nbf.v4.new_markdown_cell("## 4. Policy Economics — Uplift Targeting vs Naive Risk-Only"),
        nbf.v4.new_code_cell(
            "scored_s = score_accounts_survival(surv, health)\n"
            "scored_u = score_accounts_uplift(uplift, health)\n"
            "full = health.merge(scored_s, on='account_id').merge(scored_u, on='account_id')\n"
            "active = full[full.status == 'active']\n"
            "print('Active quadrant distribution:')\n"
            "display(active['quadrant'].value_counts().to_frame('accounts'))\n\n"
            "sim = simulate_retention_campaign(active, budget=65000, target_pct=30, gross_margin=0.78)\n"
            "print(f\"Uplift ROI: {sim['roi_pct']}% | Targeted: {sim['targeted_accounts']} | ARR saved: ${sim['projected_arr_saved']:,.0f}\")\n"
            "print(f\"Naive risk-only ARR saved (same n): ${sim['naive_risk_only']['projected_arr_saved']:,.0f}\")\n"
            "store.close()"
        ),
    ]
    nb.cells = cells
    return nb


def main() -> None:
    NB_PATH.parent.mkdir(parents=True, exist_ok=True)
    nb = build_notebook()
    client = NotebookClient(nb, timeout=180, kernel_name="python3", resources={"metadata": {"path": str(NB_PATH.parent)}})
    client.execute()
    nbf.write(nb, NB_PATH)
    print(f"Executed and saved {NB_PATH}")


if __name__ == "__main__":
    main()
