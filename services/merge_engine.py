from __future__ import annotations


STUDENT_ID_ALIASES: dict[str, list[str]] = {
    "mis":       ["ID_NO", "KEYID", "SYSTEMCODE", "student_id", "STUDENT_ID"],
    "sao":       ["STUDENT_ID", "student_id", "ID_NO", "KEYID"],
    "guidance":  ["student_id", "systemcode", "STUDENT_ID", "ID_NO"],
    "registrar": ["student_id", "STUDENT_ID", "ID_NO", "KEYID"],
}

# =====================================
# UNIFIED FEATURE MAP
# Maps unified column name → list of
# possible source column names across portals.
# First match wins.
# =====================================

UNIFIED_FEATURE_MAP: dict[str, list[str]] = {
    "Student_ID":                ["ID_NO", "KEYID", "SYSTEMCODE", "student_id", "STUDENT_ID"],
        # ── Name columns — MIS portal typically provides these ────────────
    "First_Name":               ["FIRSTNAME", "FIRST_NAME", "first_name", "fname", "FNAME", "GIVEN_NAME", "given_name"],
    "Last_Name":                 ["LASTNAME", "LAST_NAME", "last_name", "lname","LNAME", "SURNAME", "surname"],
    "Full_Name":                 ["FULL_NAME", "full_name", "STUDENT_NAME","student_name", "NAME", "name"],
    "Program":                   ["PROGRAM", "program_code", "PROGRAM_CODE"],
    "College":                   ["COLLEGE", "college"],
    "Department":                ["DEPARTMENT", "department"],
    "SecCode":                   ["SECCODE", "SEC_CODE"],
    "Year":                      ["YEAR", "year"],
    "Sex_code":                  ["SEX_CODE", "GENDER", "gender", "SEX"],
    "Home_Address":              ["HOME_ADDRESS", "home_address"],
    "Municipality":              ["MUNICIPALITY", "municipality", "HOME_MUNICIPALITY", "home_municipality"],
    "Civil_Status":              ["CIVIL_STATUS", "civil_status"],
    "Entrance_Exam_Score":       ["entrance_exam_score", "ENTRANCE_EXAM_SCORE"],
    "Family_Income":             ["family_income_bracket", "FAMILY_INCOME", "family_income"],
    "Parent_Highest_Education":  ["parent_highest_education", "PARENT_HIGHEST_EDUCATION"],
    "HS_GPA":                    ["hs_gpa", "HS_GPA"],
    "Year_Graduated":            ["year_graduated", "YEAR_GRADUATED"],
    "SHS_Strand":                ["shs_strand", "SHS_STRAND"],
    "HS_Type":                   ["hs_type", "HS_TYPE"],
    "Graduation_Honors":         ["graduation_honors", "GRADUATION_HONORS"],
    "HS_School":                 ["hs_school", "HS_SCHOOL", "HS_SCHOOLNAME"],
    "Year_Enrolled":             ["year_enrolled", "YEAR_ENROLLED"],
    "Scholarship_Applicant":     ["SCHOLARSHIP_APPLICANT", "scholarship_applicant"],
    "Scholarship_Type":          ["SCHOLARSHIP_TYPE", "scholarship_type"],
    "Birthdate":                 ["BIRTHDATE", "birthdate"],
    "Final_Avg_GRD":             ["FINAL_AVG_GRD", "final_avg_grd", "FINAL_GRADE"],
    "Religion":                  ["RELIGION", "religion"],
    # SAO: TES award number and the model's TES input derived from it
    "TES_Award_No":              ["TES_AWARD_NO", "tes_award_no"],
    "TES_Grantee":               ["TES_Grantee"],
    # Registrar: model input (first-year, first-semester average)
    "First_Yr_1st_Sem":          ["first_yr_1st_sem", "FIRST_YR_1ST_SEM"],
    # Guidance: model inputs (Yes/No)
    "Internet_Access":           ["internet_access", "INTERNET_ACCESS"],
    "Dedicated_Device":          ["dedicated_device", "DEDICATED_DEVICE", "device_dedicated"],
}

UNIFIED_COLUMNS = list(UNIFIED_FEATURE_MAP.keys())


def _key(name) -> str:
    """Column name compared ignoring case, spaces, dashes and underscores."""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


# =====================================
# MERGE ENGINE
# =====================================

class MergeEngine:
    """
    Merges the four portal datasets into one unified dataset
    via left join on Student ID (MIS is the master source).

    Usage
    -----
        from ui.services.data_store import DataStore
        from ui.services.merge_engine import MergeEngine

        store   = DataStore.get()
        result  = MergeEngine.merge(store.portals)

        result.headers        # list[str]
        result.rows           # list[list[str]]
        result.report         # MergeReport
    """

    @classmethod
    def merge(cls, portals: dict) -> "MergeResult":
        """
        Parameters
        ----------
        portals : dict
            {"mis": {"headers": [...], "rows": [...]}, ...}

        Returns
        -------
        MergeResult
        """
        errors = []

        # ── Validate all portals present ─────────────────────────────
        for key in ("mis", "sao", "guidance", "registrar"):
            if portals.get(key) is None:
                errors.append(f"Portal '{key}' has no data.")

        if errors:
            return MergeResult([], [], MergeReport(errors=errors))

        # ── Find ID columns ──────────────────────────────────────────
        id_cols: dict[str, str] = {}
        for key in ("mis", "sao", "guidance", "registrar"):
            col = cls._find_id_column(portals[key]["headers"], key)
            if col is None:
                errors.append(
                    f"Cannot find student ID column in '{key}' portal. "
                    f"Headers: {portals[key]['headers']}"
                )
            else:
                id_cols[key] = col

        if errors:
            return MergeResult([], [], MergeReport(errors=errors))

        # ── Normalize IDs and build lookup dicts ─────────────────────
        lookups: dict[str, dict] = {}
        for key in ("mis", "sao", "guidance", "registrar"):
            lookups[key] = cls._build_lookup(
                portals[key]["headers"],
                portals[key]["rows"],
                id_cols[key],
            )

        # ── Master ID set from MIS ────────────────────────────────────
        master_ids = sorted(lookups["mis"].keys())

        # ── Extra columns ─────────────────────────────────────────────
        # Columns no unified column uses (e.g. a new model input such as
        # residence type) are carried through under their own names, so
        # the prediction can pick whatever the active model needs.
        # (Matched ignoring case, spaces and underscores, so "program" and
        # "PROGRAM" both feed Program instead of showing up twice.)
        known = {_key(a) for u, aliases in UNIFIED_FEATURE_MAP.items()
                 for a in (u, *aliases)}
        extras: list[str] = []
        for key in ("mis", "sao", "guidance", "registrar"):
            for h in portals[key]["headers"]:
                if (_key(h) not in known and h != id_cols[key]
                        and _key(h) not in {_key(e) for e in extras}):
                    extras.append(h)

        # ── Merge rows ───────────────────────────────────────────────
        unified_rows        = []
        unmatched: dict     = {k: 0 for k in ("sao", "guidance", "registrar")}
        matched_count       = 0

        for sid in master_ids:
            merged: dict[str, str] = {}

            # Start with MIS (master)
            merged.update(lookups["mis"].get(sid, {}))

            # Fill from other portals
            for key in ("sao", "guidance", "registrar"):
                record = lookups[key].get(sid)
                if record:
                    # Only fill empty fields — don't overwrite MIS data
                    for col, val in record.items():
                        if col not in merged or not merged[col].strip():
                            merged[col] = val
                    matched_count += 1
                else:
                    unmatched[key] += 1

            # TES grantee: Yes when SAO lists an award number, No when SAO
            # has the student without one, blank (unknown -> the student is
            # listed as incomplete) when SAO has no record of the student.
            sao = lookups["sao"].get(sid)
            if sao:
                award = next((v for c, v in sao.items()
                              if c.lower() == "tes_award_no"), "")
                merged["TES_Grantee"] = "Yes" if str(award).strip() else "No"
            else:
                merged["TES_Grantee"] = ""

            # Build unified row in UNIFIED_COLUMNS order
            row = cls._map_to_unified(merged)
            row[0] = sid   # ensure Student_ID is always the normalized ID
            row += [str(merged.get(c, "") or "").strip() for c in extras]
            unified_rows.append(row)

        headers = UNIFIED_COLUMNS + extras
        headers, unified_rows, dropped = cls._drop_empty_columns(headers, unified_rows)

        report = MergeReport(
            total_master    = len(master_ids),
            total_merged    = len(unified_rows),
            unmatched       = unmatched,
            id_columns      = id_cols,
            errors          = [],
            empty_columns   = dropped,
        )

        return MergeResult(headers, unified_rows, report)

    @staticmethod
    def _drop_empty_columns(headers: list[str], rows: list[list[str]]):
        """Leave out columns no office filled for any student (e.g. HS_GPA
        when no upload has it), so the Clean Data Center and the merged view
        show only columns with data. Student_ID always stays. Returns
        (headers, rows, dropped_names)."""
        keep = [i for i, h in enumerate(headers)
                if i == 0 or h == "Student_ID"
                or any(i < len(r) and str(r[i] or "").strip() for r in rows)]
        dropped = [h for i, h in enumerate(headers) if i not in set(keep)]
        if not dropped:
            return headers, rows, []
        return ([headers[i] for i in keep],
                [[r[i] if i < len(r) else "" for i in keep] for r in rows],
                dropped)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_id_column(headers: list[str], portal_key: str) -> str | None:
        """Find the student ID column by checking aliases first, then fuzzy."""
        aliases = STUDENT_ID_ALIASES.get(portal_key, [])
        for alias in aliases:
            if alias in headers:
                return alias
        # Fuzzy fallback
        for h in headers:
            if "id" in h.lower() and "student" in h.lower():
                return h
        for h in headers:
            if h.lower() in ("id_no", "student_id", "keyid", "systemcode"):
                return h
        return None

    @staticmethod
    def _normalize_id(raw_id: str) -> str:
        """
        Normalize student IDs so '2024-001' and '2024001' match.
        Strips whitespace, lowercases, removes dashes.
        """
        return raw_id.strip().lower().replace("-", "").replace(" ", "")

    @classmethod
    def _build_lookup(
        cls,
        headers: list[str],
        rows: list[list[str]],
        id_col: str,
    ) -> dict[str, dict[str, str]]:
        """Build {normalized_id: {col: value}} dict."""
        idx    = headers.index(id_col)
        result = {}
        for row in rows:
            if idx >= len(row):
                continue
            raw_id = row[idx]
            if not raw_id.strip():
                continue
            norm_id          = cls._normalize_id(raw_id)
            result[norm_id]  = dict(zip(headers, row))
        return result

    @staticmethod
    def _map_to_unified(merged: dict[str, str]) -> list[str]:
        """Map a merged record dict to a row in UNIFIED_COLUMNS order.

        A unified column takes its value from a column with its own name
        ("Program") or one of its aliases ("PROGRAM", "program_code"), tried
        exactly first, then ignoring case, spaces and underscores."""
        by_key: dict[str, str] = {}
        for col, val in merged.items():
            if str(val or "").strip():
                by_key.setdefault(_key(col), str(val).strip())
        row = []
        for unified_col, aliases in UNIFIED_FEATURE_MAP.items():
            names = [unified_col, *aliases]
            value = next((merged[n].strip() for n in names
                          if n in merged and str(merged[n] or "").strip()), "")
            if not value:
                value = next((by_key[_key(n)] for n in names if _key(n) in by_key), "")
            row.append(value)
        return row

    # ------------------------------------------------------------------
    # Column inspection utility
    # ------------------------------------------------------------------

    @staticmethod
    def detect_id_columns(portals: dict) -> dict[str, str | None]:
        """
        Return detected ID column for each portal without merging.
        Useful for previewing before merge.
        """
        result = {}
        for key in ("mis", "sao", "guidance", "registrar"):
            data = portals.get(key)
            if data:
                result[key] = MergeEngine._find_id_column(data["headers"], key)
            else:
                result[key] = None
        return result


# =====================================
# RESULT + REPORT DATACLASSES
# =====================================

class MergeReport:
    def __init__(
        self,
        total_master:  int       = 0,
        total_merged:  int       = 0,
        unmatched:     dict      = None,
        id_columns:    dict      = None,
        errors:        list[str] = None,
        empty_columns: list[str] = None,
    ):
        self.empty_columns = empty_columns or []   # left out: no data at all
        self.total_master  = total_master
        self.total_merged  = total_merged
        self.unmatched     = unmatched or {}
        self.id_columns    = id_columns or {}
        self.errors        = errors or []

    @property
    def success(self) -> bool:
        return len(self.errors) == 0

    @property
    def coverage_pct(self) -> float:
        if self.total_master == 0:
            return 0.0
        matched = self.total_master - max(self.unmatched.values(), default=0)
        return round(matched / self.total_master * 100, 1)

    def summary(self) -> str:
        lines = [
            f"Merge Report",
            f"  Master (MIS) rows : {self.total_master:,}",
            f"  Merged rows       : {self.total_merged:,}",
            f"  Unified columns   : {len(UNIFIED_COLUMNS)}",
        ]
        for key, count in self.unmatched.items():
            lines.append(f"  Unmatched {key:10s}: {count:,}")
        if self.errors:
            lines.append("  Errors:")
            for e in self.errors:
                lines.append(f"    - {e}")
        return "\n".join(lines)


class MergeResult:
    def __init__(
        self,
        headers: list[str],
        rows:    list[list[str]],
        report:  MergeReport,
    ):
        self.headers = headers
        self.rows    = rows
        self.report  = report

    @property
    def success(self) -> bool:
        return self.report.success and len(self.rows) > 0