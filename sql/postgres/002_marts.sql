-- ChurnPulse PostgreSQL analytics marts using window functions.
-- Separates logo retention (account survival) from NRR (revenue-weighted cohort retention).

CREATE OR REPLACE VIEW v_cohort_retention AS
WITH cohort_base AS (
    SELECT
        cohort_month,
        COUNT(*) AS cohort_accounts,
        SUM(initial_mrr) AS cohort_initial_mrr
    FROM accounts
    GROUP BY cohort_month
),
monthly_rollup AS (
    SELECT
        a.cohort_month,
        u.tenure_month,
        COUNT(DISTINCT u.account_id) AS active_accounts,
        SUM(u.mrr) AS cohort_mrr,
        AVG(u.seat_utilization) AS avg_seat_utilization,
        AVG(u.core_feature_ratio) AS avg_core_feature_ratio
    FROM usage_monthly u
    JOIN accounts a ON a.account_id = u.account_id
    GROUP BY a.cohort_month, u.tenure_month
),
with_mom AS (
    SELECT
        m.cohort_month,
        m.tenure_month,
        b.cohort_accounts,
        m.active_accounts,
        b.cohort_initial_mrr,
        m.cohort_mrr,
        ROUND((m.active_accounts::numeric / NULLIF(b.cohort_accounts, 0))::numeric, 4) AS logo_retention,
        ROUND((m.cohort_mrr / NULLIF(b.cohort_initial_mrr, 0))::numeric, 4) AS nrr_retention,
        LAG(m.cohort_mrr) OVER (PARTITION BY m.cohort_month ORDER BY m.tenure_month) AS prev_month_mrr,
        LAG(m.active_accounts) OVER (PARTITION BY m.cohort_month ORDER BY m.tenure_month) AS prev_active_accounts,
        m.avg_seat_utilization,
        m.avg_core_feature_ratio
    FROM monthly_rollup m
    JOIN cohort_base b ON b.cohort_month = m.cohort_month
)
SELECT
    cohort_month,
    tenure_month,
    cohort_accounts,
    active_accounts,
    ROUND(cohort_initial_mrr, 2) AS cohort_initial_mrr,
    ROUND(cohort_mrr, 2) AS cohort_mrr,
    logo_retention,
    nrr_retention,
    ROUND(
        CASE
            WHEN prev_month_mrr IS NULL OR prev_month_mrr = 0 THEN 1.0
            ELSE cohort_mrr / prev_month_mrr
        END::numeric,
        4
    ) AS mom_nrr,
    ROUND(
        CASE
            WHEN prev_active_accounts IS NULL OR prev_active_accounts = 0 THEN 0.0
            ELSE 1.0 - (active_accounts::numeric / prev_active_accounts)
        END::numeric,
        4
    ) AS monthly_hazard_rate,
    ROUND(avg_seat_utilization::numeric, 4) AS avg_seat_utilization,
    ROUND(avg_core_feature_ratio::numeric, 4) AS avg_core_feature_ratio
FROM with_mom
ORDER BY cohort_month, tenure_month;


CREATE OR REPLACE VIEW v_account_health_mart AS
WITH ranked_usage AS (
    SELECT
        u.*,
        ROW_NUMBER() OVER (PARTITION BY u.account_id ORDER BY u.usage_month DESC) AS rn_desc,
        LAG(u.seat_utilization, 1) OVER (PARTITION BY u.account_id ORDER BY u.usage_month) AS util_lag_1,
        LAG(u.seat_utilization, 3) OVER (PARTITION BY u.account_id ORDER BY u.usage_month) AS util_lag_3,
        AVG(u.seat_utilization) OVER (
            PARTITION BY u.account_id ORDER BY u.usage_month
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ) AS util_ma_3m,
        SUM(u.support_tickets) OVER (
            PARTITION BY u.account_id ORDER BY u.usage_month
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ) AS tickets_90d,
        SUM(u.sev1_tickets) OVER (
            PARTITION BY u.account_id ORDER BY u.usage_month
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ) AS sev1_90d,
        COUNT(*) OVER (PARTITION BY u.account_id) AS usage_months_observed,
        REGR_SLOPE(u.seat_utilization, u.tenure_month) OVER (
            PARTITION BY u.account_id ORDER BY u.usage_month
            ROWS BETWEEN 5 PRECEDING AND CURRENT ROW
        ) AS engagement_decay_slope_6m
    FROM usage_monthly u
),
latest_usage AS (
    SELECT * FROM ranked_usage WHERE rn_desc = 1
),
billing_agg AS (
    SELECT
        account_id,
        MAX(days_past_due) AS max_days_past_due,
        SUM(CASE WHEN status IN ('past_due', 'failed') THEN 1 ELSE 0 END) AS open_delinquent_invoices,
        SUM(CASE WHEN event_type = 'upgrade' THEN 1 ELSE 0 END) AS upgrade_count,
        SUM(CASE WHEN event_type = 'contraction' THEN 1 ELSE 0 END) AS contraction_count,
        MAX(CASE WHEN status IN ('past_due', 'failed') AND days_past_due >= 15 THEN 1 ELSE 0 END) AS is_delinquent,
        MAX(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS has_failed_payment
    FROM billing_events
    GROUP BY account_id
),
latest_billing_90d AS (
    SELECT
        account_id,
        MAX(days_past_due) AS recent_dpd_max,
        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS recent_failed_payments
    FROM billing_events
    WHERE invoice_date >= (SELECT MAX(usage_month) - INTERVAL '90 days' FROM usage_monthly)
    GROUP BY account_id
)
SELECT
    a.account_id,
    a.account_name,
    a.tier,
    a.region,
    a.segment_type,
    a.acquisition_channel,
    a.csm_owner,
    a.signup_date,
    a.cohort_month,
    a.initial_seats,
    a.current_seats,
    a.initial_mrr,
    a.current_mrr,
    ROUND((a.current_mrr * 12)::numeric, 2) AS current_arr,
    a.contract_months,
    a.lms_integrated,
    a.sso_enabled,
    a.status,
    a.churn_date,
    a.churn_reason,
    a.observed_days,
    a.is_event,
    lu.usage_month AS latest_usage_month,
    lu.tenure_month AS current_tenure_month,
    ROUND(lu.seat_utilization::numeric, 4) AS seat_utilization,
    ROUND(lu.util_ma_3m::numeric, 4) AS util_ma_3m,
    ROUND(COALESCE(lu.seat_utilization - lu.util_lag_3, lu.seat_utilization - lu.util_lag_1, 0)::numeric, 4) AS util_delta_3m,
    ROUND(COALESCE(lu.engagement_decay_slope_6m, 0)::numeric, 5) AS engagement_decay_slope_6m,
    ROUND(lu.weekly_logins::numeric, 2) AS weekly_logins,
    ROUND(lu.core_feature_ratio::numeric, 4) AS core_feature_ratio,
    COALESCE(lu.tickets_90d, 0) AS tickets_90d,
    COALESCE(lu.sev1_90d, 0) AS sev1_90d,
    COALESCE(lu.nps_score, 7) AS latest_nps,
    COALESCE(ba.max_days_past_due, 0) AS max_days_past_due,
    COALESCE(lb.recent_dpd_max, 0) AS recent_dpd_max,
    COALESCE(ba.open_delinquent_invoices, 0) AS open_delinquent_invoices,
    COALESCE(lb.recent_failed_payments, 0) AS recent_failed_payments,
    COALESCE(ba.is_delinquent, 0) AS is_delinquent,
    COALESCE(ba.has_failed_payment, 0) AS has_failed_payment,
    COALESCE(ba.upgrade_count, 0) AS upgrade_count,
    COALESCE(ba.contraction_count, 0) AS contraction_count
FROM accounts a
LEFT JOIN latest_usage lu ON lu.account_id = a.account_id
LEFT JOIN billing_agg ba ON ba.account_id = a.account_id
LEFT JOIN latest_billing_90d lb ON lb.account_id = a.account_id;
