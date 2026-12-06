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


def test_columns_without_any_data_are_left_out():
    """Only columns some office filled reach the Clean Data Center."""
    mis = _portal(["ID_NO", "PROGRAM", "RELIGION"], [["2024-001", "BSIT", ""],
                                                     ["2024-002", "BSHM", ""]])
    sao = _portal(["STUDENT_ID"], [["2024-001"], ["2024-002"]])
    guidance = _portal(["student_id", "residence_type"], [["2024-001", ""], ["2024-002", "Own"]])
    registrar = _portal(["student_id"], [["2024-001"], ["2024-002"]])

    result = MergeEngine.merge({
        "mis": mis, "sao": sao, "guidance": guidance, "registrar": registrar,
    })

    assert result.headers[0] == "Student_ID"
    assert "Program" in result.headers and "residence_type" in result.headers
    assert "Religion" not in result.headers and "HS_GPA" not in result.headers
    assert "Religion" in result.report.empty_columns
    assert all(len(r) == len(result.headers) for r in result.rows)
    assert set(result.headers) <= set(UNIFIED_COLUMNS) | {"residence_type"}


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


def test_columns_already_named_like_unified_columns_keep_their_data():
    """Regression: 'Program', 'Sex_code', 'Internet_Access'... (the unified
    names themselves) used to come out empty because only aliases matched."""
    mis = _portal(["Student_ID", "Program", "Sex_code", "program"],
                  [["23-01", "BSIT", "Male", "BSIT"]])
    sao = _portal(["Student_ID", "TES_Award_No"], [["23-01", "07032-2022"]])
    guidance = _portal(["Student_ID", "Internet_Access"], [["23-01", "Yes"]])
    registrar = _portal(["Student_ID", "Entrance_Exam_Score"], [["23-01", "76"]])
    result = MergeEngine.merge({"mis": mis, "sao": sao,
                                "guidance": guidance, "registrar": registrar})
    row = dict(zip(result.headers, result.rows[0]))
    assert (row["Program"], row["Sex_code"], row["Internet_Access"],
            row["Entrance_Exam_Score"], row["TES_Award_No"], row["TES_Grantee"]) == \
           ("BSIT", "Male", "Yes", "76", "07032-2022", "Yes")
    assert "program" not in result.headers          # folded into Program
