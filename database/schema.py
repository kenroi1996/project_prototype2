"""
Database schema (EarlyAlert ERD, December 2026)
================================================
The whole schema in one place. ensure_schema() runs at every sign-in and
creates anything missing; it never drops or rewrites existing data.

Tables follow the ERD:
  dim_college -> dim_department -> dim_program -> dim_section
  dim_student, dim_academic_term, dim_risk_level, model_registry
  fact_prediction_result  (one row per student per term)
  roles, users, interventions, activity_log

Plus one table that is not on the ERD:
  stg_office_upload  - each office's uploaded rows (JSONB), one row per
                       office + term + student, waiting to be merged and
                       scored by the Guidance Admin.

Small differences from the ERD drawing, all needed for the app to work:
  - dim_student.first_name / last_name are TEXT, not VARCHAR(100):
    names are stored encrypted, and an encrypted 16-character name is
    already 120 characters long.
  - dim_section has UNIQUE (program_key, section_name, year_level) so the
    same section is not added twice.
  - interventions.student_key may be NULL for cohort-wide interventions.

Settings that used to live in system_config:
  - risk cut-offs      -> dim_risk_level.min_score / max_score
  - current term       -> the latest row of dim_academic_term
  - institution name, Ollama URL/model -> local settings file
    (services/system_config.py)
Submissions (FR3/FR4/FR8) are activity_log rows with action 'UPLOAD'.
"""
from __future__ import annotations

# Role ids are fixed so they can be relied on everywhere.
ROLE_ROWS = [
    (1, "admin",     "Guidance Admin: prediction, dashboard, interventions"),
    (2, "counselor", "Guidance Counselor: same features as the Guidance Admin"),
    (3, "mis",       "MIS Office: uploads, user accounts, activity log, model bundles"),
    (4, "sao",       "Student Affairs Office: uploads its own data"),
    (5, "registrar", "Office of the Registrar: uploads its own data"),
]

# Default cut-offs on the 0-1 score scale (six-feature model).
DEFAULT_HIGH     = 0.590
DEFAULT_MODERATE = 0.503

RISK_LEVEL_ROWS = [
    # id, label, min, max, description, colour
    (1, "Low",      0.0,              DEFAULT_MODERATE,
     "Below the Moderate cut-off", "#16A34A"),
    (2, "Moderate", DEFAULT_MODERATE, DEFAULT_HIGH,
     "Between the Moderate and High cut-offs", "#D97706"),
    (3, "High",     DEFAULT_HIGH,     1.0,
     "At or above the High cut-off", "#DC2626"),
]

SCHEMA_SQL = """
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
"""

# Years offered before the list could be managed; seeded once so the
# pickers are never empty on an existing database.
DEFAULT_SCHOOL_YEARS = ("2022-2023", "2023-2024", "2024-2025", "2025-2026", "2026-2027")

# Tables from the previous schema. If any of these exist, the database has
# not been moved to the new design yet.
OLD_TABLES = (
    "fact_student_academic_risk", "portal_submissions", "system_config",
    "merge_log", "geo_cache", "mis_students", "sao_student_profile",
    "registrar_student_profile", "guidance_student_profile",
)


class OldSchemaError(RuntimeError):
    """The database still has the previous schema."""


def old_schema_tables(conn) -> list[str]:
    """Old-design tables still in the public schema (empty when migrated)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ANY(%s)",
            (list(OLD_TABLES),))
        found = [r[0] for r in cur.fetchall()]
        # users with a text "role" column is the old users table.
        cur.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
            "AND table_name='users' AND column_name='role'")
        if cur.fetchone():
            found.append("users (old 'role' column)")
    return found


def ensure_schema(conn) -> None:
    """Create every table, seed roles and risk levels. Safe to run often.
    Raises OldSchemaError if the database still has the old design."""
    old = old_schema_tables(conn)
    if old:
        conn.rollback()
        raise OldSchemaError(
            "This database still uses the previous design ("
            + ", ".join(old) + "). Run scripts/start_over.py once "
            "to move to the new design (user accounts are kept).")
    try:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
            for rid, name, desc in ROLE_ROWS:
                cur.execute(
                    "INSERT INTO public.roles (role_id, role_name, description) "
                    "VALUES (%s, %s, %s) ON CONFLICT (role_id) DO NOTHING",
                    (rid, name, desc))
            for rid, label, lo, hi, desc, colour in RISK_LEVEL_ROWS:
                # Existing cut-offs are kept; only missing levels are added.
                cur.execute(
                    "INSERT INTO public.dim_risk_level "
                    "(risk_level_id, risk_label, min_score, max_score, description, color_hex) "
                    "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (risk_level_id) DO NOTHING",
                    (rid, label, lo, hi, desc, colour))
            # First run only: start the school-year list from the years
            # already used plus the ones the pickers used to offer.
            cur.execute("SELECT COUNT(*) FROM public.school_year")
            if cur.fetchone()[0] == 0:
                cur.execute(
                    "INSERT INTO public.school_year (academic_year) "
                    "SELECT DISTINCT academic_year FROM public.dim_academic_term "
                    "UNION SELECT unnest(%s::text[]) "
                    "ON CONFLICT DO NOTHING", (list(DEFAULT_SCHOOL_YEARS),))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
