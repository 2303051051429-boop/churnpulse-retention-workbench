-- ChurnPulse DuckDB local execution schema (mirrors sql/postgres/001_schema.sql)

CREATE TABLE IF NOT EXISTS accounts (
    account_id          VARCHAR PRIMARY KEY,
    account_name        VARCHAR NOT NULL,
    tier                VARCHAR NOT NULL,
    region              VARCHAR NOT NULL,
    segment_type        VARCHAR NOT NULL,
    acquisition_channel VARCHAR NOT NULL,
    csm_owner           VARCHAR NOT NULL,
    signup_date         DATE NOT NULL,
    cohort_month        DATE NOT NULL,
    initial_seats       INTEGER NOT NULL,
    current_seats       INTEGER NOT NULL,
    initial_mrr         DOUBLE NOT NULL,
    current_mrr         DOUBLE NOT NULL,
    contract_months     INTEGER NOT NULL,
    lms_integrated      BOOLEAN NOT NULL,
    sso_enabled         BOOLEAN NOT NULL,
    status              VARCHAR NOT NULL,
    churn_date          DATE,
    churn_reason        VARCHAR,
    observed_days       INTEGER NOT NULL,
    is_event            INTEGER NOT NULL,
    true_archetype      VARCHAR
);

CREATE TABLE IF NOT EXISTS usage_monthly (
    account_id          VARCHAR NOT NULL,
    usage_month         DATE NOT NULL,
    tenure_month        INTEGER NOT NULL,
    active_users        INTEGER NOT NULL,
    seat_utilization    DOUBLE NOT NULL,
    weekly_logins       DOUBLE NOT NULL,
    core_feature_ratio  DOUBLE NOT NULL,
    support_tickets     INTEGER NOT NULL,
    sev1_tickets        INTEGER NOT NULL,
    nps_score           INTEGER,
    mrr                 DOUBLE NOT NULL,
    active_seats        INTEGER NOT NULL,
    PRIMARY KEY (account_id, usage_month)
);

CREATE TABLE IF NOT EXISTS billing_events (
    event_id            BIGINT PRIMARY KEY,
    account_id          VARCHAR NOT NULL,
    invoice_date        DATE NOT NULL,
    due_date            DATE NOT NULL,
    paid_date           DATE,
    amount              DOUBLE NOT NULL,
    event_type          VARCHAR NOT NULL,
    status              VARCHAR NOT NULL,
    days_past_due       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS interventions (
    intervention_id     BIGINT PRIMARY KEY,
    account_id          VARCHAR NOT NULL,
    intervention_date   DATE NOT NULL,
    channel             VARCHAR NOT NULL,
    treated             INTEGER NOT NULL,
    offer_cost          DOUBLE NOT NULL,
    propensity_score    DOUBLE,
    outcome_churn_90d   INTEGER,
    eval_split          VARCHAR NOT NULL,
    true_ite            DOUBLE
);

CREATE TABLE IF NOT EXISTS telemetry_events (
    event_id            VARCHAR PRIMARY KEY,
    account_id          VARCHAR NOT NULL,
    event_ts            TIMESTAMP NOT NULL,
    event_kind          VARCHAR NOT NULL,
    severity            VARCHAR NOT NULL,
    summary             VARCHAR NOT NULL,
    delta_utilization   DOUBLE NOT NULL,
    delta_dpd           INTEGER NOT NULL,
    prev_churn_90d      DOUBLE,
    new_churn_90d       DOUBLE,
    uplift_delta        DOUBLE
);
