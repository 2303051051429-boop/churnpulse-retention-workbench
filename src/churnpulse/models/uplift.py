from __future__ import annotations

from dataclasses import dataclass
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


UPLIFT_FEATURES = [
    "seat_utilization",
    "util_ma_3m",
    "util_delta_3m",
    "engagement_decay_slope_6m",
    "core_feature_ratio",
    "tickets_90d",
    "sev1_90d",
    "latest_nps",
    "recent_dpd_max",
    "is_delinquent",
    "lms_integrated",
    "sso_enabled",
    "contract_months",
    "current_tenure_month",
    "log_mrr",
    "tier_starter",
    "tier_campus",
    "tier_district",
]


def prepare_uplift_matrix(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    out["seat_utilization"] = df["seat_utilization"].fillna(0.5).astype(float)
    out["util_ma_3m"] = df["util_ma_3m"].fillna(out["seat_utilization"]).astype(float)
    out["util_delta_3m"] = df["util_delta_3m"].fillna(0.0).astype(float)
    out["engagement_decay_slope_6m"] = df["engagement_decay_slope_6m"].fillna(0.0).astype(float).clip(-0.2, 0.2)
    out["core_feature_ratio"] = df["core_feature_ratio"].fillna(0.5).astype(float)
    out["tickets_90d"] = df["tickets_90d"].fillna(0).astype(float)
    out["sev1_90d"] = df["sev1_90d"].fillna(0).astype(float)
    out["latest_nps"] = df["latest_nps"].fillna(7.0).astype(float)
    out["recent_dpd_max"] = df["recent_dpd_max"].fillna(0.0).astype(float)
    out["is_delinquent"] = df["is_delinquent"].fillna(0).astype(float)
    out["lms_integrated"] = df["lms_integrated"].astype(float)
    out["sso_enabled"] = df["sso_enabled"].astype(float)
    out["contract_months"] = df["contract_months"].fillna(12).astype(float)
    out["current_tenure_month"] = df["current_tenure_month"].fillna(6).astype(float)
    out["log_mrr"] = np.log1p(df["current_mrr"].fillna(500.0).astype(float).clip(lower=0))
    out["tier_starter"] = (df["tier"] == "Starter").astype(float)
    out["tier_campus"] = (df["tier"] == "Campus").astype(float)
    out["tier_district"] = (df["tier"] == "District").astype(float)
    return out[UPLIFT_FEATURES]


def _make_lgbm_classifier(seed: int) -> lgb.LGBMClassifier:
    return lgb.LGBMClassifier(
        n_estimators=110,
        learning_rate=0.035,
        max_depth=3,
        num_leaves=7,
        min_child_samples=32,
        subsample=0.80,
        colsample_bytree=0.78,
        reg_alpha=1.4,
        reg_lambda=4.0,
        random_state=seed,
        verbose=-1,
    )


def _make_lgbm_regressor(seed: int) -> lgb.LGBMRegressor:
    return lgb.LGBMRegressor(
        n_estimators=95,
        learning_rate=0.035,
        max_depth=3,
        num_leaves=7,
        min_child_samples=32,
        subsample=0.80,
        colsample_bytree=0.78,
        reg_alpha=1.5,
        reg_lambda=4.5,
        random_state=seed,
        verbose=-1,
    )


def compute_qini_curve(
    y_churn: np.ndarray,
    treated: np.ndarray,
    uplift_scores: np.ndarray,
    n_bins: int = 12,
) -> tuple[list[dict], float, float, dict[str, float]]:
    """
    Computes empirical cumulative uplift / Qini curve for churn REDUCTION.
    Positive uplift = fewer churn events in treated arm relative to control.
    """
    # Convert churn outcome to retention outcome (1 = retained, 0 = churned) so positive = good
    y_ret = 1.0 - y_churn.astype(float)
    order = np.argsort(-uplift_scores)
    y_sorted = y_ret[order]
    t_sorted = treated[order].astype(float)

    n = len(y_sorted)
    n_t_total = max(1.0, float(t_sorted.sum()))
    n_c_total = max(1.0, float(n - t_sorted.sum()))
    overall_ate = float(y_sorted[t_sorted == 1].mean() - y_sorted[t_sorted == 0].mean()) if (n_t_total > 0 and n_c_total > 0) else 0.0
    total_inc_gain = overall_ate * n_t_total

    fracs = np.linspace(0.0, 1.0, n_bins + 1)
    curve: list[dict] = []
    qini_vals = []
    rand_vals = []

    for f in fracs:
        k = int(round(f * n))
        if k == 0:
            gain = 0.0
        else:
            ys = y_sorted[:k]
            ts = t_sorted[:k]
            nt = float(ts.sum())
            nc = float(k - nt)
            sum_yt = float(ys[ts == 1].sum()) if nt > 0 else 0.0
            sum_yc = float(ys[ts == 0].sum()) if nc > 0 else 0.0
            gain = sum_yt - sum_yc * (nt / nc) if nc > 0 else 0.0
        baseline = total_inc_gain * f
        qini_vals.append(gain)
        rand_vals.append(baseline)
        curve.append({
            "pct_targeted": round(float(f * 100), 1),
            "qini_gain": round(float(gain), 2),
            "random_gain": round(float(baseline), 2),
        })

    # Qini coefficient = area between model Qini curve and random diagonal (normalized by n_t_total)
    area_model = float(np.trapezoid(qini_vals, fracs)) if hasattr(np, "trapezoid") else float(np.trapz(qini_vals, fracs))
    area_random = float(np.trapezoid(rand_vals, fracs)) if hasattr(np, "trapezoid") else float(np.trapz(rand_vals, fracs))
    qini_coef = (area_model - area_random) / n_t_total if n_t_total > 0 else 0.0
    auuc = area_model / n_t_total if n_t_total > 0 else 0.0

    uplift_at_k: dict[str, float] = {}
    for pct in (10, 20, 30):
        k = max(20, int(round(n * pct / 100.0)))
        ys, ts = y_sorted[:k], t_sorted[:k]
        if (ts == 1).sum() >= 5 and (ts == 0).sum() >= 5:
            uplift_at_k[f"top_{pct}pct"] = round(float(ys[ts == 1].mean() - ys[ts == 0].mean()), 4)
        else:
            uplift_at_k[f"top_{pct}pct"] = 0.0

    return curve, round(qini_coef, 4), round(auuc, 4), uplift_at_k


def classify_quadrant(uplift_score: float, base_churn_prob: float) -> str:
    """
    Standard 4-quadrant causal marketing segmentation:
      - Sleeping Dog: negative uplift (intervention provokes backlash/churn)
      - Persuadable: meaningful positive lift (> +0.06 reduction in 90d churn prob)
      - Sure Thing: low baseline churn (< 0.28) and flat uplift
      - Lost Cause: high baseline churn and flat uplift
    """
    if uplift_score <= -0.02:
        return "Sleeping Dog"
    if uplift_score >= 0.06:
        return "Persuadable"
    if base_churn_prob < 0.28:
        return "Sure Thing"
    return "Lost Cause"


def recommend_channel(quadrant: str, tier: str, util: float, is_delinquent: int) -> str:
    if quadrant == "Sleeping Dog":
        return "Holdout (Do Not Contact)"
    if quadrant == "Sure Thing":
        return "Automated In-App"
    if quadrant == "Lost Cause":
        return "Low-Touch Check-in"
    if is_delinquent:
        return "Renewal Discount (15%)"
    if tier == "District":
        return "Executive QBR"
    if util < 0.48:
        return "Onboarding Call"
    return "Renewal Discount (15%)"


def default_channel_cost(channel: str, current_mrr: float) -> float:
    if "Holdout" in channel:
        return 0.0
    if "Automated" in channel:
        return 12.0
    if "Low-Touch" in channel:
        return 45.0
    if "Executive QBR" in channel:
        return 480.0
    if "Onboarding" in channel:
        return 185.0
    # 15% discount for one billing cycle equivalent (amortized)
    return round(max(90.0, current_mrr * 0.15 * 2.0), 2)


@dataclass
class UpliftBundle:
    m0: lgb.LGBMClassifier
    m1: lgb.LGBMClassifier
    tau0_reg: lgb.LGBMRegressor
    tau1_reg: lgb.LGBMRegressor
    prop_scaler: StandardScaler
    prop_model: LogisticRegression
    metrics: dict
    qini_curve_t: list[dict]
    qini_curve_x: list[dict]
    feature_importance: list[dict]


def fit_uplift_engine(interventions_df: pd.DataFrame, seed: int = 20260417) -> UpliftBundle:
    """
    Fits both:
      1. LightGBM T-Learner (primary scorer required by spec):
         tau(x) = P(churn=1 | do(T=0), x) - P(churn=1 | do(T=1), x)
      2. LightGBM X-Learner (comparison benchmark for imbalanced treatment/control arms).
    Strictly trained on eval_split == 'train' and evaluated on eval_split == 'oot'.
    """
    df = interventions_df.dropna(subset=["outcome_churn_90d"]).copy()
    X_all = prepare_uplift_matrix(df)
    t_all = df["treated"].astype(int).values
    y_all = df["outcome_churn_90d"].astype(int).values

    train_mask = (df["eval_split"] == "train").values
    oot_mask = (df["eval_split"] == "oot").values

    # Safety fallback if synthetic window is narrow
    if oot_mask.sum() < 120 or t_all[oot_mask].sum() < 25:
        n_train = int(len(df) * 0.72)
        train_mask = np.zeros(len(df), dtype=bool)
        train_mask[:n_train] = True
        oot_mask = ~train_mask

    X_tr, t_tr, y_tr = X_all.iloc[train_mask], t_all[train_mask], y_all[train_mask]
    X_oo, t_oo, y_oo = X_all.iloc[oot_mask], t_all[oot_mask], y_all[oot_mask]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # T-Learner base learners (model P(churn_90d = 1 | x, T))
        m0 = _make_lgbm_classifier(seed)
        m1 = _make_lgbm_classifier(seed + 11)
        m0.fit(X_tr[t_tr == 0], y_tr[t_tr == 0])
        m1.fit(X_tr[t_tr == 1], y_tr[t_tr == 1])

        # Propensity model e(x) = P(T=1 | x) for X-Learner weighting
        prop_scaler = StandardScaler()
        X_tr_sc = prop_scaler.fit_transform(X_tr)
        prop_model = LogisticRegression(C=0.6, max_iter=500, random_state=seed)
        prop_model.fit(X_tr_sc, t_tr)

        # X-Learner imputed treatment effects (churn reduction scale: positive = saves account)
        d1 = m0.predict_proba(X_tr[t_tr == 1])[:, 1] - y_tr[t_tr == 1]
        d0 = y_tr[t_tr == 0] - m1.predict_proba(X_tr[t_tr == 0])[:, 1]
        tau1_reg = _make_lgbm_regressor(seed + 23)
        tau0_reg = _make_lgbm_regressor(seed + 37)
        tau1_reg.fit(X_tr[t_tr == 1], d1)
        tau0_reg.fit(X_tr[t_tr == 0], d0)

    # Evaluate on OOT holdout
    p0_oo = m0.predict_proba(X_oo)[:, 1]
    p1_oo = m1.predict_proba(X_oo)[:, 1]
    tau_t_oo = p0_oo - p1_oo

    e_oo = np.clip(prop_model.predict_proba(prop_scaler.transform(X_oo))[:, 1], 0.05, 0.95)
    tau_x_oo = e_oo * tau0_reg.predict(X_oo) + (1.0 - e_oo) * tau1_reg.predict(X_oo)

    qini_t, qini_coef_t, auuc_t, topk_t = compute_qini_curve(y_oo, t_oo, tau_t_oo)
    qini_x, qini_coef_x, auuc_x, topk_x = compute_qini_curve(y_oo, t_oo, tau_x_oo)

    # Average importances across T-Learner arms
    imp = 0.5 * (m0.feature_importances_.astype(float) + m1.feature_importances_.astype(float))
    imp_sum = max(1.0, float(imp.sum()))
    feat_imp = [
        {"feature": f, "importance": round(float(v / imp_sum), 4)}
        for f, v in sorted(zip(UPLIFT_FEATURES, imp), key=lambda kv: kv[1], reverse=True)[:10]
    ]

    metrics = {
        "t_learner": {
            "qini_coefficient": qini_coef_t,
            "auuc": auuc_t,
            "uplift_at_k": topk_t,
        },
        "x_learner": {
            "qini_coefficient": qini_coef_x,
            "auuc": auuc_x,
            "uplift_at_k": topk_x,
        },
        "n_train": int(train_mask.sum()),
        "n_oot": int(oot_mask.sum()),
        "treated_share_train": round(float(t_tr.mean()), 4),
        "treated_share_oot": round(float(t_oo.mean()), 4),
        "avg_churn_90d_treated_oot": round(float(y_oo[t_oo == 1].mean()), 4) if (t_oo == 1).any() else 0.0,
        "avg_churn_90d_control_oot": round(float(y_oo[t_oo == 0].mean()), 4) if (t_oo == 0).any() else 0.0,
    }

    return UpliftBundle(
        m0=m0,
        m1=m1,
        tau0_reg=tau0_reg,
        tau1_reg=tau1_reg,
        prop_scaler=prop_scaler,
        prop_model=prop_model,
        metrics=metrics,
        qini_curve_t=qini_t,
        qini_curve_x=qini_x,
        feature_importance=feat_imp,
    )


def score_accounts_uplift(bundle: UpliftBundle, health_df: pd.DataFrame) -> pd.DataFrame:
    X = prepare_uplift_matrix(health_df)
    p0 = bundle.m0.predict_proba(X)[:, 1]
    p1 = bundle.m1.predict_proba(X)[:, 1]
    tau_t = p0 - p1

    e_hat = np.clip(bundle.prop_model.predict_proba(bundle.prop_scaler.transform(X))[:, 1], 0.05, 0.95)
    tau_x = e_hat * bundle.tau0_reg.predict(X) + (1.0 - e_hat) * bundle.tau1_reg.predict(X)

    quadrants = [classify_quadrant(float(u), float(b)) for u, b in zip(tau_t, p0)]
    channels = [
        recommend_channel(q, str(tier), float(util), int(delinq))
        for q, tier, util, delinq in zip(
            quadrants,
            health_df["tier"].values,
            health_df["seat_utilization"].fillna(0.5).values,
            health_df["is_delinquent"].fillna(0).values,
        )
    ]
    costs = [
        default_channel_cost(ch, float(mrr))
        for ch, mrr in zip(channels, health_df["current_mrr"].fillna(500.0).values)
    ]
    expected_arr_saved = np.maximum(0.0, tau_t) * health_df["current_arr"].fillna(0.0).values
    roi_multiple = np.where(np.array(costs) > 0, expected_arr_saved / np.maximum(costs, 1.0), 0.0)

    return pd.DataFrame({
        "account_id": health_df["account_id"].values,
        "base_churn_90d": np.round(p0, 4),
        "treated_churn_90d": np.round(p1, 4),
        "uplift_t": np.round(tau_t, 4),
        "uplift_x": np.round(tau_x, 4),
        "propensity": np.round(e_hat, 4),
        "quadrant": quadrants,
        "recommended_channel": channels,
        "est_intervention_cost": np.round(costs, 2),
        "est_arr_saved": np.round(expected_arr_saved, 2),
        "est_roi_x": np.round(roi_multiple, 2),
    })


def simulate_retention_campaign(
    scored_active_df: pd.DataFrame,
    budget: float = 50000.0,
    target_pct: float = 25.0,
    cost_per_outreach: float | None = None,
    gross_margin: float = 0.78,
    min_uplift: float = 0.02,
    exclude_sleeping_dogs: bool = True,
) -> dict:
    """
    Computes expected campaign economics directly from ranked account-level uplift scores.
    Compares model-targeted outreach against naive risk-only targeting & random targeting.
    """
    df = scored_active_df.copy()
    if exclude_sleeping_dogs:
        eligible = df[df["quadrant"] != "Sleeping Dog"].copy()
    else:
        eligible = df.copy()

    eligible["sim_cost"] = float(cost_per_outreach) if cost_per_outreach is not None else eligible["est_intervention_cost"].astype(float)
    eligible["gross_arr_lift"] = eligible["uplift_t"].astype(float) * eligible["current_arr"].astype(float) * gross_margin
    eligible["lift_per_dollar"] = eligible["gross_arr_lift"] / np.maximum(eligible["sim_cost"], 1.0)

    # Sort by expected gross ARR saved per intervention dollar
    eligible = eligible.sort_values("lift_per_dollar", ascending=False)
    max_accounts = max(1, int(round(len(df) * (target_pct / 100.0))))

    selected_rows = []
    spend = 0.0
    for row in eligible.itertuples(index=False):
        if len(selected_rows) >= max_accounts:
            break
        if row.uplift_t < min_uplift:
            continue
        if spend + row.sim_cost > budget:
            continue
        spend += row.sim_cost
        selected_rows.append(row)

    n_sel = len(selected_rows)
    arr_saved = float(sum(r.uplift_t * r.current_arr for r in selected_rows))
    gp_saved = float(sum(r.gross_arr_lift for r in selected_rows))
    net_impact = gp_saved - spend
    roi_pct = (net_impact / spend * 100.0) if spend > 0 else 0.0
    accounts_saved = float(sum(r.uplift_t for r in selected_rows))

    # Naive comparison: target highest churn risk accounts ignoring uplift
    naive_pool = df.sort_values("churn_90d", ascending=False).head(n_sel) if n_sel > 0 else df.head(0)
    naive_cost = float(
        (float(cost_per_outreach) * len(naive_pool)) if cost_per_outreach is not None
        else naive_pool["est_intervention_cost"].sum()
    )
    naive_arr_saved = float((naive_pool["uplift_t"] * naive_pool["current_arr"]).sum())
    naive_gp_saved = naive_arr_saved * gross_margin

    # Build spend-vs-ARR frontier curve (deciles of lift_per_dollar)
    frontier: list[dict] = []
    cum_spend = 0.0
    cum_arr = 0.0
    cum_gp = 0.0
    cum_n = 0
    step = max(1, len(eligible) // 16)
    for idx, row in enumerate(eligible.itertuples(index=False), start=1):
        cum_spend += row.sim_cost
        cum_arr += row.uplift_t * row.current_arr
        cum_gp += row.gross_arr_lift
        cum_n = idx
        if idx % step == 0 or idx == len(eligible):
            frontier.append({
                "accounts": cum_n,
                "spend": round(cum_spend, 2),
                "arr_saved": round(cum_arr, 2),
                "net_gp": round(cum_gp - cum_spend, 2),
            })

    # Breakdown by tier among selected accounts
    tier_breakdown = {}
    for tier in ("Starter", "Campus", "District"):
        sub = [r for r in selected_rows if r.tier == tier]
        tier_breakdown[tier] = {
            "accounts": len(sub),
            "spend": round(float(sum(r.sim_cost for r in sub)), 2),
            "arr_saved": round(float(sum(r.uplift_t * r.current_arr for r in sub)), 2),
        }

    sleeping_dogs_avoided = int((df["quadrant"] == "Sleeping Dog").sum()) if exclude_sleeping_dogs else 0

    return {
        "targeted_accounts": n_sel,
        "total_active_accounts": int(len(df)),
        "total_spend": round(spend, 2),
        "projected_arr_saved": round(arr_saved, 2),
        "projected_gross_profit_saved": round(gp_saved, 2),
        "net_economic_impact": round(net_impact, 2),
        "roi_pct": round(roi_pct, 1),
        "expected_accounts_saved": round(accounts_saved, 1),
        "sleeping_dogs_avoided": sleeping_dogs_avoided,
        "naive_risk_only": {
            "accounts": int(len(naive_pool)),
            "spend": round(naive_cost, 2),
            "projected_arr_saved": round(naive_arr_saved, 2),
            "net_economic_impact": round(naive_gp_saved - naive_cost, 2),
        },
        "tier_breakdown": tier_breakdown,
        "frontier": frontier,
    }
