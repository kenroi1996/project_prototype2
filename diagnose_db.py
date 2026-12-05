#!/usr/bin/env python
"""
Database check for the EarlyAlert schema (database/schema.py).

    python diagnose_db.py

Connects with the settings in .env, says whether the database still has
the previous design, and prints how many rows each table holds.
"""
import sys

from database.connection import get_connection
from database.schema import old_schema_tables

TABLES = [
    "roles", "users", "dim_college", "dim_department", "dim_program",
    "dim_section", "dim_student", "dim_academic_term", "dim_risk_level",
    "model_registry", "fact_prediction_result", "interventions",
    "activity_log", "stg_office_upload",
]


def main() -> int:
    conn = get_connection()
    if conn is None:
        print("Could not connect. Check DB_HOST, DB_NAME, DB_USER and DB_PASSWORD in .env.")
        return 1
    old = old_schema_tables(conn)
    if old:
        print("This database still has the previous design:")
        print("  " + ", ".join(old))
        print("Run: python scripts/start_over.py")
        return 1
    with conn.cursor() as cur:
        for t in TABLES:
            try:
                cur.execute(f"SELECT COUNT(*) FROM public.{t}")
                print(f"  {t:<24} {cur.fetchone()[0]:>8,} rows")
            except Exception as exc:
                conn.rollback()
                print(f"  {t:<24} MISSING ({str(exc).splitlines()[0]})")
        cur.execute("SELECT risk_label, min_score, max_score FROM public.dim_risk_level "
                    "ORDER BY risk_level_id")
        print("\nRisk levels:")
        for label, lo, hi in cur.fetchall():
            print(f"  {label:<10} {lo} – {hi}")
        cur.execute("SELECT academic_year, semester FROM public.dim_academic_term "
                    "ORDER BY academic_year DESC, semester DESC LIMIT 1")
        row = cur.fetchone()
        print("\nCurrent term:", f"{row[0]}, semester {row[1]}" if row else "none yet")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
