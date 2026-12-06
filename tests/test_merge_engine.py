from __future__ import annotations

from services.merge_engine import MergeEngine, UNIFIED_COLUMNS


def _portal(headers, rows):
    return {"headers": headers, "rows": rows}


def test_municipality_and_home_address_both_survive_merge():
    """
    Regression test for the Municipality/Home_Address collision bug.
    A student record with BOTH fields populated must retain both in the
    merged output — neither should silently overwrite the other.
    """
    mis = _portal(
        ["ID_NO", "PROGRAM", "MUNICIPALITY", "HOME_ADDRESS"],
        [["2024-001", "BSIT", "Daanbantayan", "Purok 3, Poblacion"]],
    )
    sao = _portal(["STUDENT_ID"], [["2024-001"]])
    guidance = _portal(["student_id"], [["2024-001"]])
    registrar = _portal(["student_id"], [["2024-001"]])

    result = MergeEngine.merge({
        "mis": mis, "sao": sao, "guidance": guidance, "registrar": registrar,
    })

    assert result.report.success, result.report.errors
    assert len(result.rows) == 1

    row = dict(zip(result.headers, result.rows[0]))
    assert row["Municipality"] == "Daanbantayan"
    assert row["Home_Address"] == "Purok 3, Poblacion"


def test_merge_requires_all_four_portals():
    result = MergeEngine.merge({
        "mis": _portal(["ID_NO"], [["1"]]),
        "sao": None,
        "guidance": _portal(["student_id"], [["1"]]),
        "registrar": _portal(["student_id"], [["1"]]),
    })
    assert not result.report.success
    assert any("sao" in e for e in result.report.errors)


def test_merge_matches_ids_across_different_dash_formats():
    """
    _normalize_id strips whitespace/dashes/case so '2024-001' (MIS) and
    '2024001' (another portal's export format) are treated as the same
    student rather than silently failing to match.
    """
    mis = _portal(["ID_NO", "PROGRAM"], [["2024-001", "BSIT"]])
    sao = _portal(["STUDENT_ID", "FAMILY_INCOME"], [["2024001", "Low"]])
    guidance = _portal(["student_id"], [[]])
    registrar = _portal(["student_id"], [[]])

    result = MergeEngine.merge({
        "mis": mis, "sao": sao, "guidance": guidance, "registrar": registrar,
    })

    assert result.report.success
    row = dict(zip(result.headers, result.rows[0]))
    assert row["Family_Income"] == "Low"
    assert row["Student_ID"] == "2024001"


def test_mis_master_data_is_never_overwritten_by_other_portals():
    """
    MIS is the master source. If another portal's export happens to
    include a column matching a unified field MIS already populated,
    MIS's value must win — the merge only fills genuinely empty fields.
    """
    mis = _portal(["ID_NO", "PROGRAM"], [["2024-001", "BSIT"]])
    sao = _portal(["STUDENT_ID", "PROGRAM"], [["2024-001", "WRONG-PROGRAM"]])
    guidance = _portal(["student_id"], [[]])
    registrar = _portal(["student_id"], [[]])

    result = MergeEngine.merge({
        "mis": mis, "sao": sao, "guidance": guidance, "registrar": registrar,
    })

    row = dict(zip(result.headers, result.rows[0]))
    assert row["Program"] == "BSIT"


def test_unified_columns_are_all_present_in_every_row():
    mis = _portal(["ID_NO"], [["2024-001"]])
    sao = _portal(["STUDENT_ID"], [["2024-001"]])
    guidance = _portal(["student_id"], [["2024-001"]])
    registrar = _portal(["student_id"], [["2024-001"]])

    result = MergeEngine.merge({
        "mis": mis, "sao": sao, "guidance": guidance, "registrar": registrar,
    })

    assert result.headers == UNIFIED_COLUMNS
    assert len(result.rows[0]) == len(UNIFIED_COLUMNS)

def test_extra_columns_are_kept_for_the_prediction():
    """A column no unified column uses (e.g. a new model input) is carried
    through under its own name, so the prediction can pick it."""
    portals = {
        "mis": {"headers": ["ID_NO", "PROGRAM"], "rows": [["23-01", "BSIT"]]},
        "sao": {"headers": ["STUDENT_ID"], "rows": [["23-01"]]},
        "guidance": {"headers": ["student_id", "residence_type"],
                     "rows": [["23-01", "Boarding house"]]},
        "registrar": {"headers": ["student_id"], "rows": [["23-01"]]},
    }
    result = MergeEngine.merge(portals)
    assert result.headers[-1] == "residence_type"
    assert result.rows[0][-1] == "Boarding house"
