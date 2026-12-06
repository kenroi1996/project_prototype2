"""
School Years
============
The MIS Office opens and removes school years (Settings > School Years in
the MIS window). Every year picker in the app (Prediction, Settings) lists
the years kept in public.school_year.

Rules
-----
- A school year is written "2027-2028": two consecutive years.
- Opening a year does not change the current term. The current term is the
  latest term that has been used (dim_academic_term), and it moves forward
  when a prediction or upload is made for a later term, or when it is
  changed in Settings.
- A year cannot be removed while it is the current school year, or while
  any prediction, upload or intervention is saved under it: removing it
  would hide that data from the year pickers. Unused terms of a removed
  year are deleted with it.
- Only the MIS Office can add or remove years; each change is written to
  the activity log.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from services.auth_service import AuthService

_PATTERN = re.compile(r"^\s*(\d{4})\s*[-–—/]\s*(\d{4})\s*$")
FALLBACK_YEARS = ("2022-2023", "2023-2024", "2024-2025", "2025-2026", "2026-2027")


@dataclass
class SchoolYear:
    academic_year: str
    added_at: Optional[datetime]
    added_by: str
    is_current: bool
    predictions: int
    uploads: int
    interventions: int

    @property
    def in_use(self) -> bool:
        return bool(self.predictions or self.uploads or self.interventions)

    @property
    def can_remove(self) -> bool:
        return not self.is_current and not self.in_use

    @property
    def why_not_removable(self) -> str:
        if self.is_current:
            return "This is the current school year."
        parts = []
        if self.predictions:
            parts.append(f"{self.predictions:,} prediction(s)")
        if self.uploads:
            parts.append(f"{self.uploads:,} uploaded record(s)")
        if self.interventions:
            parts.append(f"{self.interventions:,} intervention(s)")
        return ("Saved under this year: " + ", ".join(parts) + ".") if parts else ""


def normalize(text: str) -> str:
    """'2027 - 2028' -> '2027-2028'. Raises ValueError if it is not a valid
    school year."""
    m = _PATTERN.match(str(text or ""))
    if not m:
        raise ValueError("Write the school year as two years, e.g. 2027-2028.")
    a, b = int(m.group(1)), int(m.group(2))
    if b != a + 1:
        raise ValueError(f"The second year must follow the first: {a}-{a + 1}.")
    if not 2000 <= a <= 2099:
        raise ValueError("The school year must be between 2000-2001 and 2099-2100.")
    return f"{a}-{b}"


def suggest_next(years: list[str]) -> str:
    """The year after the latest one listed (or after this calendar year)."""
    starts = []
    for y in years:
        try:
            starts.append(int(normalize(y)[:4]))
        except ValueError:
            pass
    a = (max(starts) + 1) if starts else datetime.now().year
    return f"{a}-{a + 1}"


def _ready(conn) -> None:
    try:
        import psycopg2.extensions as ext
        if conn.get_transaction_status() == ext.TRANSACTION_STATUS_INERROR:
            conn.rollback()
    except Exception:
        pass


def _require_mis() -> None:
    if not AuthService.is_mis():
        raise PermissionError("Only the MIS Office can manage school years.")


def _notify() -> None:
    try:
        from services.data_store import DataStore
        DataStore.get()._notify("school_years")
    except Exception:
        pass


class SchoolYearService:

    @staticmethod
    def years(conn) -> list[str]:
        """Every open school year, oldest first. Used by the year pickers;
        never raises (falls back to the default list)."""
        if conn is None:
            return list(FALLBACK_YEARS)
        _ready(conn)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT academic_year FROM public.school_year "
                            "UNION SELECT academic_year FROM public.dim_academic_term "
                            "ORDER BY 1")
                out = [r[0] for r in cur.fetchall()]
            conn.commit()
            return out or list(FALLBACK_YEARS)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return list(FALLBACK_YEARS)

    @staticmethod
    def list(conn) -> list[SchoolYear]:
        """Open school years, newest first, with how much data each holds."""
        from services.system_config import SystemConfig
        _ready(conn)
        current = SystemConfig.academic_year()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    WITH terms AS (
                        SELECT academic_year, term_key FROM public.dim_academic_term
                    )
                    SELECT y.academic_year, y.added_at,
                           COALESCE(u.full_name, u.username, ''),
                           (SELECT COUNT(*) FROM public.fact_prediction_result f
                             JOIN terms t USING (term_key)
                            WHERE t.academic_year = y.academic_year),
                           (SELECT COUNT(*) FROM public.stg_office_upload s
                             JOIN terms t USING (term_key)
                            WHERE t.academic_year = y.academic_year),
                           (SELECT COUNT(*) FROM public.interventions i
                             JOIN terms t USING (term_key)
                            WHERE t.academic_year = y.academic_year)
                    FROM (SELECT academic_year, MIN(added_at) AS added_at,
                                 MIN(added_by) AS added_by
                            FROM (SELECT academic_year, added_at, added_by
                                    FROM public.school_year
                                  UNION ALL
                                  SELECT DISTINCT academic_year, NULL::timestamp, NULL::int
                                    FROM public.dim_academic_term) a
                           GROUP BY academic_year) y
                    LEFT JOIN public.users u ON u.user_id = y.added_by
                    ORDER BY y.academic_year DESC
                """)
                rows = cur.fetchall()
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return [SchoolYear(ay, at, who or "", ay == current, int(p), int(up), int(iv))
                for ay, at, who, p, up, iv in rows]

    @staticmethod
    def add(conn, text: str) -> str:
        """Open a school year. Returns the stored form ("2027-2028")."""
        _require_mis()
        ay = normalize(text)
        _ready(conn)
        user = AuthService.current_user() or {}
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM public.school_year WHERE academic_year = %s "
                            "UNION SELECT 1 FROM public.dim_academic_term "
                            "WHERE academic_year = %s", (ay, ay))
                if cur.fetchone():
                    raise ValueError(f"{ay} is already on the list.")
                cur.execute("INSERT INTO public.school_year (academic_year, added_by) "
                            "VALUES (%s, %s)", (ay, user.get("user_id")))
            from services.activity_logger import ActivityLogger
            ActivityLogger.log(conn, action="ADD_SCHOOL_YEAR", entity_type="SCHOOL_YEAR",
                               entity_id=ay, description=f"Opened school year {ay}",
                               new_values={"academic_year": ay})
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        _notify()
        return ay

    @staticmethod
    def remove(conn, academic_year: str) -> None:
        """Remove an unused school year (and its unused terms)."""
        _require_mis()
        ay = normalize(academic_year)
        item = next((y for y in SchoolYearService.list(conn) if y.academic_year == ay), None)
        if item is None:
            raise ValueError(f"{ay} is not on the list.")
        if not item.can_remove:
            raise ValueError(f"{ay} cannot be removed. {item.why_not_removable}")
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM public.dim_academic_term WHERE academic_year = %s", (ay,))
                cur.execute("DELETE FROM public.school_year WHERE academic_year = %s", (ay,))
            from services.activity_logger import ActivityLogger
            ActivityLogger.log(conn, action="REMOVE_SCHOOL_YEAR", entity_type="SCHOOL_YEAR",
                               entity_id=ay, description=f"Removed school year {ay}",
                               old_values={"academic_year": ay})
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        _notify()
