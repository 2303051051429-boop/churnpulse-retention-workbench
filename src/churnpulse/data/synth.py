from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import calendar

import numpy as np
import pandas as pd


NAME_PREFIXES = [
    "Oakridge", "Riverbend", "St. Xavier", "Northgate", "Crestview", "Alderbrook",
    "Meadowbrook", "Pinecrest", "Redwood", "Harborview", "Maplewood", "Westlake",
    "Briarwood", "Silverado", "Cedar Ridge", "Clearwater", "Sunridge", "Brookside",
    "Laurelwood", "Windermere", "Glenview", "Fairmont", "Hillcrest", "Eastbrook",
    "Stonebridge", "Greenfield", "Kingsley", "Millbrook", "Hawthorne", "Kensington",
    "Bayview", "Ashford", "Woodhaven", "Lakefront", "Summit", "Beacon", "Vanguard",
    "Meridian", "Veritas", "Solstice", "Cypress", "Sienna", "Corvallis", "Bellingham",
    "Haverford", "Brampton", "Thornton", "Waverly", "Marlow", "Sutter",
]

NAME_SUFFIXES = {
    "K-12 Public": [
        "Unified School District", "Public Schools", "County District",
        "Charter Network", "ISD", "Elementary District",
    ],
    "Private Academy": [
        "Preparatory", "Day School", "Academy", "Collegiate", "Montessori", "Grammar School",
    ],
    "Higher Ed": [
        "Community College", "Polytechnic", "State College", "Institute", "Seminary", "University Ext.",
    ],
}

CSM_OWNERS = [
    "Meera Nair", "Daniel Brooks", "Priya Kulkarni", "Hannah Okafor",
    "Rohan Mehta", "Claire Gallagher", "Tomasz Nowak", "David Chen",
]

CHURN_REASONS = [
    "budget_freeze", "low_adoption", "competitor_switch", "champion_left",
    "billing_delinquency", "consolidation",
]


@dataclass(frozen=True)
class SyntheticDataset:
    accounts: pd.DataFrame
    usage_monthly: pd.DataFrame
    billing_events: pd.DataFrame
    interventions: pd.DataFrame


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, last_day))


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -20, 20)))


def generate_dataset(
    n_accounts: int = 1200,
    seed: int = 20260417,
    as_of_date: date = date(2026, 6, 30),
    oot_cutoff: date = date(2026, 1, 31),
) -> SyntheticDataset:
    """
    Generate a deterministic B2B EdTech SaaS cohort dataset with:
      - Right-censored active subscriptions as of `as_of_date`
      - Weibull baseline hazard modulated by real product, billing & contract covariates
      - Non-proportional time-varying delinquency bump (surfaces cleanly in Schoenfeld checks)
      - Summer K-12 engagement seasonality (June/July trough that is NOT churn)
      - Upgrades & contractions so NRR diverges meaningfully from logo retention
      - Observational confounding & heterogeneous treatment effects incl. Sleeping Dogs
    """
    rng = np.random.default_rng(seed)
    start_window = date(2024, 1, 1)
    max_signup_date = date(2026, 4, 15)
    window_days = (max_signup_date - start_window).days

    tier_choices = np.array(["Starter", "Campus", "District"])
    tier_probs = [0.44, 0.38, 0.18]
    regions = np.array(["North", "South", "East", "West", "Midwest"])
    region_probs = [0.22, 0.21, 0.23, 0.19, 0.15]
    segments = np.array(["K-12 Public", "Private Academy", "Higher Ed"])
    seg_probs = [0.52, 0.30, 0.18]
    channels = np.array(["Inbound", "Outbound", "Partner", "Referral"])
    channel_probs = [0.34, 0.28, 0.20, 0.18]

    used_names: dict[str, int] = {}
    account_rows: list[dict] = []
    usage_rows: list[dict] = []
    billing_rows: list[dict] = []
    intervention_rows: list[dict] = []

    billing_id = 1
    intervention_id = 1

    # Latent baseline traits determine both survival hazard and treatment response.
    for idx in range(n_accounts):
        account_id = f"ACC-{10001 + idx}"
        tier = str(rng.choice(tier_choices, p=tier_probs))
        region = str(rng.choice(regions, p=region_probs))
        segment = str(rng.choice(segments, p=seg_probs))
        channel = str(rng.choice(channels, p=channel_probs))
        csm = str(rng.choice(CSM_OWNERS))

        base_name = f"{rng.choice(NAME_PREFIXES)} {rng.choice(NAME_SUFFIXES[segment])}"
        seen = used_names.get(base_name, 0) + 1
        used_names[base_name] = seen
        account_name = base_name if seen == 1 else f"{base_name} #{seen}"

        # Staggered cohorts across 27+ months (more recent cohorts are heavily right-censored)
        signup_offset = int(rng.integers(0, window_days + 1))
        signup_date = start_window + timedelta(days=signup_offset)
        cohort_month = _month_start(signup_date)

        if tier == "Starter":
            seats = int(rng.integers(25, 110))
            price_per_seat = float(rng.uniform(4.6, 6.2))
            contract_months = int(rng.choice([1, 12], p=[0.42, 0.58]))
            lms_prob, sso_prob = 0.28, 0.18
        elif tier == "Campus":
            seats = int(rng.integers(120, 420))
            price_per_seat = float(rng.uniform(3.9, 5.2))
            contract_months = int(rng.choice([12, 24], p=[0.74, 0.26]))
            lms_prob, sso_prob = 0.62, 0.48
        else:
            seats = int(rng.integers(480, 1450))
            price_per_seat = float(rng.uniform(3.1, 4.3))
            contract_months = int(rng.choice([12, 24], p=[0.46, 0.54]))
            lms_prob, sso_prob = 0.84, 0.78

        initial_mrr = round(seats * price_per_seat, 2)
        lms_integrated = bool(rng.random() < lms_prob)
        sso_enabled = bool(rng.random() < sso_prob)

        # Latent account health & uplift archetype
        health_latent = float(rng.normal(0.0, 1.0))
        if lms_integrated:
            health_latent += 0.42
        if sso_enabled:
            health_latent += 0.28
        if tier == "District":
            health_latent += 0.35
        elif tier == "Starter":
            health_latent -= 0.25

        # Baseline engagement & decay rate
        base_util = float(np.clip(0.62 + 0.14 * health_latent + rng.normal(0, 0.08), 0.14, 0.96))
        decay_per_month = float(np.clip(rng.normal(-0.008 + 0.009 * (-health_latent), 0.012), -0.055, 0.018))
        base_core_ratio = float(np.clip(0.55 + 0.15 * health_latent + rng.normal(0, 0.10), 0.12, 0.96))
        base_nps = float(np.clip(7.1 + 1.45 * health_latent + rng.normal(0, 1.1), 1, 10))
        delinquency_prone = bool(rng.random() < _sigmoid(-1.55 - 0.85 * health_latent + (0.45 if tier == "Starter" else 0.0)))

        # Decide latent uplift archetype (used to simulate causal intervention outcomes only)
        # Note: Sleeping dogs represent mature/healthy self-serve or skeptical accounts
        # annoyed by unsolicited discount/outreach pings reminding them to re-evaluate budget.
        arch_draw = rng.random()
        if health_latent > 0.75 and contract_months >= 12 and arch_draw < 0.22:
            archetype = "sleeping_dog"
        elif -0.9 <= health_latent <= 0.7 and arch_draw < 0.62:
            archetype = "persuadable"
        elif health_latent > 0.35:
            archetype = "sure_thing"
        else:
            archetype = "lost_cause"

        # Log-hazard linear predictor for Weibull survival time (in days)
        # Stronger negative predictors -> shorter time to churn
        tier_effect = {"Starter": 0.48, "Campus": 0.05, "District": -0.45}[tier]
        channel_effect = {"Referral": -0.25, "Inbound": -0.08, "Partner": 0.06, "Outbound": 0.22}[channel]
        region_effect = {"East": -0.06, "West": -0.02, "North": 0.0, "Midwest": 0.08, "South": 0.12}[region]
        contract_effect = 0.38 if contract_months == 1 else (-0.28 if contract_months == 24 else 0.0)

        risk_score = (
            tier_effect
            + channel_effect
            + region_effect
            + contract_effect
            + (-0.48 if lms_integrated else 0.24)
            + (-0.22 if sso_enabled else 0.10)
            + (-2.15 * (base_util - 0.58))
            + (18.0 * max(-decay_per_month, 0.0))
            + (0.72 if delinquency_prone else -0.15)
            + (-0.16 * (base_nps - 7.0))
            + rng.normal(0.0, 0.28)
        )

        # Weibull accelerated failure time draw with shape k=1.22 (mildly increasing hazard)
        shape = 1.22
        scale_days = 690.0 * np.exp(-0.56 * risk_score)
        u_rand = float(np.clip(rng.random(), 1e-6, 1 - 1e-6))
        raw_survival_days = scale_days * ((-np.log(u_rand)) ** (1.0 / shape))
        # Early month-1-3 churn cliff for poor-onboarding Starter accounts
        if tier == "Starter" and not lms_integrated and rng.random() < 0.14:
            raw_survival_days *= float(rng.uniform(0.28, 0.58))

        max_observable_days = max(1, (as_of_date - signup_date).days)
        churn_day_candidate = int(max(18, round(raw_survival_days)))

        # Decide whether account received an intervention during its active lifecycle
        # Moderate observational tilt (CSM pilot favors at-risk/enterprise, with healthy overlap)
        treatment_logit = (
            -0.18
            + (0.42 if delinquency_prone else 0.0)
            + (-1.15 * (base_util - 0.55))
            + (0.24 if tier == "District" else (0.10 if tier == "Campus" else -0.14))
        )
        propensity = float(np.clip(_sigmoid(treatment_logit), 0.18, 0.82))
        treated = int(rng.random() < propensity)

        if treated:
            if tier == "District":
                intervention_channel = str(rng.choice(["exec_qbr", "renewal_discount"], p=[0.60, 0.40]))
                offer_cost = 480.0 if intervention_channel == "exec_qbr" else round(initial_mrr * 0.15, 2)
            elif base_util < 0.45:
                intervention_channel = str(rng.choice(["onboarding_call", "renewal_discount"], p=[0.62, 0.38]))
                offer_cost = 185.0 if intervention_channel == "onboarding_call" else round(initial_mrr * 0.15, 2)
            else:
                intervention_channel = str(rng.choice(["onboarding_call", "renewal_discount", "exec_qbr"], p=[0.42, 0.40, 0.18]))
                offer_cost = {"onboarding_call": 185.0, "renewal_discount": round(initial_mrr * 0.15, 2), "exec_qbr": 480.0}[intervention_channel]
        else:
            intervention_channel = "none"
            offer_cost = 0.0

        # True heterogeneous treatment effect (reduction in 90-day churn probability: P(churn|C) - P(churn|T))
        # Positive = intervention saves the account; Negative = Sleeping Dog backlash.
        if archetype == "persuadable":
            true_ite = float(np.clip(0.30 + 0.22 * max(0.0, 0.66 - base_util) + (0.07 if delinquency_prone else 0.0) + rng.normal(0, 0.04), 0.14, 0.54))
        elif archetype == "sleeping_dog":
            true_ite = float(np.clip(-0.18 - 0.06 * (intervention_channel == "renewal_discount") + rng.normal(0, 0.03), -0.36, -0.08))
        elif archetype == "sure_thing":
            true_ite = float(np.clip(0.015 + rng.normal(0, 0.02), -0.02, 0.05))
        else:
            true_ite = float(np.clip(0.01 + rng.normal(0, 0.025), -0.03, 0.05))

        # Apply intervention effect to observed survival time gently so survival & uplift agree
        if treated and true_ite > 0.12 and rng.random() < true_ite:
            churn_day_candidate = int(churn_day_candidate * rng.uniform(1.38, 2.05))
        elif treated and true_ite < -0.06 and rng.random() < abs(true_ite):
            churn_day_candidate = max(25, int(churn_day_candidate * rng.uniform(0.55, 0.78)))

        is_event = 1 if churn_day_candidate <= max_observable_days else 0
        if is_event:
            observed_days = churn_day_candidate
            churn_date = signup_date + timedelta(days=observed_days)
            status = "churned"
            reason_weights = [0.20, 0.28, 0.16, 0.12, 0.16 if delinquency_prone else 0.06, 0.08]
            reason_weights = np.array(reason_weights) / sum(reason_weights)
            churn_reason = str(rng.choice(CHURN_REASONS, p=reason_weights))
        else:
            observed_days = max_observable_days
            churn_date = None
            status = "active"
            churn_reason = None

        # Walk month by month to emit realistic usage + billing + NRR expansion/contraction
        end_month = _month_start(churn_date if churn_date else as_of_date)
        current_mrr = initial_mrr
        current_seats = seats
        month_cursor = cohort_month
        tenure = 0

        while month_cursor <= end_month:
            # K-12 summer dip (June & July) does not indicate churn on its own
            seasonal_adj = -0.14 if (segment == "K-12 Public" and month_cursor.month in (6, 7)) else (
                -0.08 if (segment == "Private Academy" and month_cursor.month in (6, 7)) else 0.0
            )
            # Accounts nearing churn exhibit sharper trailing decay
            pre_churn_drag = 0.0
            if is_event and churn_date is not None:
                days_left = (churn_date - month_cursor).days
                if 0 <= days_left <= 95:
                    pre_churn_drag = -0.18 * (1.0 - days_left / 95.0)

            util = float(np.clip(
                base_util + decay_per_month * tenure + seasonal_adj + pre_churn_drag + rng.normal(0, 0.045),
                0.04, 0.99,
            ))
            active_users = max(1, int(round(current_seats * util)))
            weekly_logins = round(max(0.5, active_users * rng.uniform(1.8, 5.4) * (0.7 + 0.5 * util)), 2)
            core_ratio = float(np.clip(base_core_ratio + 0.22 * (util - base_util) + rng.normal(0, 0.05), 0.05, 0.99))

            # Tickets rise when utilization falls or before churn
            ticket_lam = max(0.35, 1.35 + (0.012 * current_seats / 10.0) + (2.0 if pre_churn_drag < -0.05 else 0.0))
            tickets = int(rng.poisson(ticket_lam))
            sev1 = int(rng.binomial(tickets, 0.12 if pre_churn_drag < -0.05 else 0.03)) if tickets > 0 else 0
            nps_val = int(np.clip(round(base_nps + 2.2 * (util - base_util) - 0.8 * sev1 + rng.normal(0, 0.8)), 0, 10))

            # Expansion / contraction (keeps NRR distinct from logo retention!)
            event_type = "invoice"
            invoice_amount = current_mrr
            if tenure >= 4 and tenure % 6 == 0 and util > 0.72 and not delinquency_prone and rng.random() < 0.28:
                expand_pct = float(rng.uniform(0.10, 0.24))
                new_seats = max(current_seats + 5, int(round(current_seats * (1.0 + expand_pct))))
                delta_mrr = round((new_seats - current_seats) * (current_mrr / current_seats), 2)
                current_seats = new_seats
                current_mrr = round(current_mrr + delta_mrr, 2)
                event_type = "upgrade"
                invoice_amount = current_mrr
            elif tenure >= 5 and util < 0.34 and rng.random() < 0.18:
                shrink_pct = float(rng.uniform(0.08, 0.20))
                new_seats = max(15, int(round(current_seats * (1.0 - shrink_pct))))
                current_mrr = round(new_seats * (current_mrr / current_seats), 2)
                current_seats = new_seats
                event_type = "contraction"
                invoice_amount = current_mrr

            usage_rows.append({
                "account_id": account_id,
                "usage_month": month_cursor,
                "tenure_month": tenure,
                "active_users": active_users,
                "seat_utilization": round(util, 4),
                "weekly_logins": weekly_logins,
                "core_feature_ratio": round(core_ratio, 4),
                "support_tickets": tickets,
                "sev1_tickets": sev1,
                "nps_score": nps_val,
                "mrr": current_mrr,
                "active_seats": current_seats,
            })

            # Billing invoice row
            inv_day = min(signup_date.day, calendar.monthrange(month_cursor.year, month_cursor.month)[1])
            invoice_date = date(month_cursor.year, month_cursor.month, inv_day)
            if invoice_date <= (churn_date if churn_date else as_of_date):
                due_date = invoice_date + timedelta(days=30 if tier == "District" else 15)
                late_prob = 0.30 if delinquency_prone else 0.04
                if pre_churn_drag < -0.05:
                    late_prob += 0.32
                is_late = rng.random() < min(0.85, late_prob)
                if is_late:
                    dpd = int(rng.integers(10, 68))
                    if is_event and churn_date and (churn_date - invoice_date).days <= 65 and rng.random() < 0.55:
                        b_status = "failed"
                        paid_date = None
                    elif due_date + timedelta(days=dpd) > as_of_date:
                        b_status = "past_due"
                        dpd = max(1, (as_of_date - due_date).days)
                        paid_date = None
                    else:
                        b_status = "paid"
                        paid_date = due_date + timedelta(days=dpd)
                else:
                    dpd = 0
                    b_status = "paid"
                    paid_date = min(due_date, invoice_date + timedelta(days=int(rng.integers(1, 14))))

                billing_rows.append({
                    "event_id": billing_id,
                    "account_id": account_id,
                    "invoice_date": invoice_date,
                    "due_date": due_date,
                    "paid_date": paid_date,
                    "amount": invoice_amount,
                    "event_type": event_type,
                    "status": b_status,
                    "days_past_due": dpd,
                })
                billing_id += 1

            month_cursor = _add_months(month_cursor, 1)
            tenure += 1

        # Emit one experimental/observational intervention snapshot per account
        # placed strictly inside the account's observed pre-outcome lifecycle.
        if observed_days >= 120:
            int_day = int(rng.integers(45, min(observed_days - 30, 520)))
            int_date = signup_date + timedelta(days=int_day)
            # Ensure out-of-time evaluation window (post oot_cutoff) has clean future labels
            eval_split = "oot" if int_date > oot_cutoff else "train"
            base_churn_90d = float(_sigmoid(-1.35 + 0.92 * risk_score + (0.65 if delinquency_prone else 0.0)))
            obs_churn_prob = float(np.clip(base_churn_90d - (true_ite if treated else 0.0), 0.02, 0.96))
            outcome_churn_90d = int(rng.random() < obs_churn_prob)

            intervention_rows.append({
                "intervention_id": intervention_id,
                "account_id": account_id,
                "intervention_date": int_date,
                "channel": intervention_channel,
                "treated": treated,
                "offer_cost": offer_cost,
                "propensity_score": round(propensity, 4),
                "outcome_churn_90d": outcome_churn_90d,
                "eval_split": eval_split,
                "true_ite": round(true_ite, 5),
            })
            intervention_id += 1

        account_rows.append({
            "account_id": account_id,
            "account_name": account_name,
            "tier": tier,
            "region": region,
            "segment_type": segment,
            "acquisition_channel": channel,
            "csm_owner": csm,
            "signup_date": signup_date,
            "cohort_month": cohort_month,
            "initial_seats": seats,
            "current_seats": current_seats,
            "initial_mrr": initial_mrr,
            "current_mrr": current_mrr,
            "contract_months": contract_months,
            "lms_integrated": lms_integrated,
            "sso_enabled": sso_enabled,
            "status": status,
            "churn_date": churn_date,
            "churn_reason": churn_reason,
            "observed_days": observed_days,
            "is_event": is_event,
            "true_archetype": archetype,
        })

    return SyntheticDataset(
        accounts=pd.DataFrame(account_rows),
        usage_monthly=pd.DataFrame(usage_rows),
        billing_events=pd.DataFrame(billing_rows),
        interventions=pd.DataFrame(intervention_rows),
    )
