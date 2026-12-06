-- EarlyAlert schema (generated from database/schema.py; the app creates
-- these tables itself at sign-in, so running this by hand is optional).
BEGIN;
CREATE TABLE IF NOT EXISTS public.roles (
    role_id     SMALLINT    PRIMARY KEY,
    role_name   VARCHAR(30) NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS public.users (
    user_id               SERIAL       PRIMARY KEY,
    role_id               SMALLINT     NOT NULL REFERENCES public.roles (role_id),
    username              VARCHAR(50)  NOT NULL UNIQUE,
    password_hash         VARCHAR(255) NOT NULL,
    full_name             VARCHAR(100) NOT NULL,
    email                 VARCHAR(150),
    office                VARCHAR(100),
    is_active             BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_login            TIMESTAMP,
    security_question     VARCHAR(255),
    security_answer_hash  VARCHAR(255),
    force_password_change BOOLEAN      DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_users_role ON public.users (role_id);

CREATE TABLE IF NOT EXISTS public.dim_college (
    college_key  SERIAL       PRIMARY KEY,
    college_code VARCHAR(20)  NOT NULL UNIQUE,
    college_name VARCHAR(150)
);

CREATE TABLE IF NOT EXISTS public.dim_department (
    department_key  SERIAL       PRIMARY KEY,
    college_key     INT          REFERENCES public.dim_college (college_key)
                                 ON UPDATE CASCADE ON DELETE SET NULL,
    department_code VARCHAR(20)  NOT NULL UNIQUE,
    department_name VARCHAR(150)
);
CREATE INDEX IF NOT EXISTS idx_department_college ON public.dim_department (college_key);

CREATE TABLE IF NOT EXISTS public.dim_program (
    program_key    SERIAL       PRIMARY KEY,
    department_key INT          REFERENCES public.dim_department (department_key)
                                ON UPDATE CASCADE ON DELETE SET NULL,
    program_code   VARCHAR(50)  NOT NULL UNIQUE,
    program_name   VARCHAR(255)
);
CREATE INDEX IF NOT EXISTS idx_program_department ON public.dim_program (department_key);

CREATE TABLE IF NOT EXISTS public.dim_section (
    section_key  SERIAL      PRIMARY KEY,
    program_key  INT         REFERENCES public.dim_program (program_key)
                             ON UPDATE CASCADE ON DELETE CASCADE,
    section_name VARCHAR(50) NOT NULL,
    year_level   SMALLINT,
    CONSTRAINT uq_section UNIQUE (program_key, section_name, year_level)
);

CREATE TABLE IF NOT EXISTS public.dim_student (
    student_key              SERIAL       PRIMARY KEY,
    student_id               VARCHAR(50)  NOT NULL UNIQUE,
    first_name               TEXT,
    last_name                TEXT,
    sex_code                 VARCHAR(10),
    birthdate                DATE,
    civil_status             VARCHAR(50),
    home_address             TEXT,
    home_municipality        VARCHAR(100),
    family_income_bracket    VARCHAR(100),
    parent_highest_education VARCHAR(150),
    hs_school_name           VARCHAR(255),
    hs_type                  VARCHAR(50),
    shs_strand               VARCHAR(100),
    graduation_honors        VARCHAR(100),
    scholarship_type         VARCHAR(100),
    religion                 VARCHAR(100)
);

CREATE TABLE IF NOT EXISTS public.dim_academic_term (
    term_key      SERIAL      PRIMARY KEY,
    academic_year VARCHAR(20) NOT NULL,
    semester      SMALLINT    NOT NULL,
    term_label    VARCHAR(50),
    CONSTRAINT uq_academic_term UNIQUE (academic_year, semester)
);

CREATE TABLE IF NOT EXISTS public.dim_risk_level (
    risk_level_id SMALLINT     PRIMARY KEY,
    risk_label    VARCHAR(20)  NOT NULL UNIQUE,
    min_score     NUMERIC(5,4),
    max_score     NUMERIC(5,4),
    description   TEXT,
    color_hex     VARCHAR(7)
);

CREATE TABLE IF NOT EXISTS public.model_registry (
    model_id    SERIAL       PRIMARY KEY,
    model_name  VARCHAR(100) NOT NULL,
    model_type  VARCHAR(50)  NOT NULL,
    version     VARCHAR(20),
    created_at  TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
    is_active   BOOLEAN      DEFAULT FALSE,
    metadata    JSONB,
    model_blob  BYTEA
);

CREATE TABLE IF NOT EXISTS public.fact_prediction_result (
    prediction_id         SERIAL       PRIMARY KEY,
    student_key           INT          NOT NULL REFERENCES public.dim_student (student_key)
                                       ON UPDATE CASCADE ON DELETE RESTRICT,
    program_key           INT          REFERENCES public.dim_program (program_key)
                                       ON UPDATE CASCADE ON DELETE SET NULL,
    section_key           INT          REFERENCES public.dim_section (section_key)
                                       ON UPDATE CASCADE ON DELETE SET NULL,
    term_key              INT          NOT NULL REFERENCES public.dim_academic_term (term_key)
                                       ON UPDATE CASCADE ON DELETE RESTRICT,
    risk_level_id         SMALLINT     REFERENCES public.dim_risk_level (risk_level_id)
                                       ON UPDATE CASCADE ON DELETE SET NULL,
    model_id              INT          REFERENCES public.model_registry (model_id)
                                       ON UPDATE CASCADE ON DELETE SET NULL,
    predicted_at          TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
    year_level            INT,
    predicted_risk_score  NUMERIC(5,4),
    prediction_confidence NUMERIC(5,4),
    primary_factor        VARCHAR(120),
    shap_factors_json     JSONB,
    CONSTRAINT uq_prediction_student_term UNIQUE (student_key, term_key)
);
CREATE INDEX IF NOT EXISTS idx_fpr_program    ON public.fact_prediction_result (program_key);
CREATE INDEX IF NOT EXISTS idx_fpr_section    ON public.fact_prediction_result (section_key);
CREATE INDEX IF NOT EXISTS idx_fpr_term       ON public.fact_prediction_result (term_key);
CREATE INDEX IF NOT EXISTS idx_fpr_risk_level ON public.fact_prediction_result (risk_level_id);
CREATE INDEX IF NOT EXISTS idx_fpr_model      ON public.fact_prediction_result (model_id);

CREATE TABLE IF NOT EXISTS public.interventions (
    intervention_id SERIAL      PRIMARY KEY,
    student_key     INT         REFERENCES public.dim_student (student_key)
                                ON UPDATE CASCADE ON DELETE CASCADE,
    term_key        INT         NOT NULL REFERENCES public.dim_academic_term (term_key)
                                ON UPDATE CASCADE ON DELETE RESTRICT,
    prediction_id   INT         REFERENCES public.fact_prediction_result (prediction_id)
                                ON UPDATE CASCADE ON DELETE SET NULL,
    counselor_id    INT         REFERENCES public.users (user_id)
                                ON UPDATE CASCADE ON DELETE SET NULL,
    mode            VARCHAR(20) DEFAULT 'per_student',
    risk_factors    TEXT,
    recommendations JSONB,
    review_decision VARCHAR(10),
    notes           TEXT,
    logged_at       TIMESTAMP   DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_interventions_student   ON public.interventions (student_key);
CREATE INDEX IF NOT EXISTS idx_interventions_term      ON public.interventions (term_key);
CREATE INDEX IF NOT EXISTS idx_interventions_counselor ON public.interventions (counselor_id);

CREATE TABLE IF NOT EXISTS public.activity_log (
    log_id        SERIAL      PRIMARY KEY,
    user_id       INT         REFERENCES public.users (user_id)
                              ON UPDATE CASCADE ON DELETE SET NULL,
    log_timestamp TIMESTAMP   DEFAULT CURRENT_TIMESTAMP,
    action        VARCHAR(50) NOT NULL,
    entity_type   VARCHAR(50) NOT NULL,
    entity_id     VARCHAR(50),
    description   TEXT,
    old_values    JSONB,
    new_values    JSONB,
    ip_address    INET,
    session_id    VARCHAR(100),
    status        VARCHAR(20) DEFAULT 'SUCCESS',
    error_message TEXT,
    metadata      JSONB
);
CREATE INDEX IF NOT EXISTS idx_activity_time   ON public.activity_log (log_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_activity_user   ON public.activity_log (user_id);
CREATE INDEX IF NOT EXISTS idx_activity_action ON public.activity_log (action, log_timestamp DESC);

CREATE TABLE IF NOT EXISTS public.stg_office_upload (
    staging_id  SERIAL      PRIMARY KEY,
    office      VARCHAR(20) NOT NULL,
    term_key    INT         NOT NULL REFERENCES public.dim_academic_term (term_key)
                            ON UPDATE CASCADE ON DELETE CASCADE,
    student_id  VARCHAR(50) NOT NULL,
    row_data    JSONB       NOT NULL,
    uploaded_by INT         REFERENCES public.users (user_id)
                            ON UPDATE CASCADE ON DELETE SET NULL,
    uploaded_at TIMESTAMP   NOT NULL DEFAULT now(),
    CONSTRAINT uq_stg_office_term_student UNIQUE (office, term_key, student_id)
);

-- School years the MIS Office has opened (Settings > School Years). The
-- year pickers list these. Kept apart from dim_academic_term on purpose:
-- the current term is the latest dim_academic_term row, so opening a
-- future year here must not move it.
CREATE TABLE IF NOT EXISTS public.school_year (
    academic_year VARCHAR(20) PRIMARY KEY,
    added_by      INT         REFERENCES public.users (user_id)
                              ON UPDATE CASCADE ON DELETE SET NULL,
    added_at      TIMESTAMP   NOT NULL DEFAULT now()
);


INSERT INTO public.roles VALUES (1, 'admin', 'Guidance Admin: prediction, dashboard, interventions') ON CONFLICT DO NOTHING;
INSERT INTO public.roles VALUES (2, 'counselor', 'Guidance Counselor: same features as the Guidance Admin') ON CONFLICT DO NOTHING;
INSERT INTO public.roles VALUES (3, 'mis', 'MIS Office: uploads, user accounts, activity log, model bundles') ON CONFLICT DO NOTHING;
INSERT INTO public.roles VALUES (4, 'sao', 'Student Affairs Office: uploads its own data') ON CONFLICT DO NOTHING;
INSERT INTO public.roles VALUES (5, 'registrar', 'Office of the Registrar: uploads its own data') ON CONFLICT DO NOTHING;
INSERT INTO public.dim_risk_level VALUES (1, 'Low', 0.0, 0.503, 'Below the Moderate cut-off', '#16A34A') ON CONFLICT DO NOTHING;
INSERT INTO public.dim_risk_level VALUES (2, 'Moderate', 0.503, 0.59, 'Between the Moderate and High cut-offs', '#D97706') ON CONFLICT DO NOTHING;
INSERT INTO public.dim_risk_level VALUES (3, 'High', 0.59, 1.0, 'At or above the High cut-off', '#DC2626') ON CONFLICT DO NOTHING;
INSERT INTO public.school_year (academic_year) VALUES ('2022-2023') ON CONFLICT DO NOTHING;
INSERT INTO public.school_year (academic_year) VALUES ('2023-2024') ON CONFLICT DO NOTHING;
INSERT INTO public.school_year (academic_year) VALUES ('2024-2025') ON CONFLICT DO NOTHING;
INSERT INTO public.school_year (academic_year) VALUES ('2025-2026') ON CONFLICT DO NOTHING;
INSERT INTO public.school_year (academic_year) VALUES ('2026-2027') ON CONFLICT DO NOTHING;
COMMIT;
