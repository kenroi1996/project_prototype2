"""FR3: office uploads are checked for the columns the system needs."""
from services.database_service import check_upload_columns


def test_full_mis_file_passes():
    headers = ["ID_NO", "SYSTEMCODE", "PROGRAM", "COLLEGE", "DEPARTMENT",
               "SECCODE", "YEAR",
               "SEX_CODE", "HOME_ADDRESS", "CIVIL_STATUS", "RELIGION",
               "FINAL_AVG_GRD"]
    r = check_upload_columns("mis", headers)
    assert r["has_id"] and r["missing"] == []


def test_header_case_and_spaces_are_ignored():
    r = check_upload_columns("mis", ["id no", "program"])
    assert r["has_id"]
    assert "PROGRAM" not in r["missing"]


def test_missing_student_id_is_refused():
    r = check_upload_columns("registrar", ["lastname", "firstname"])
    assert not r["has_id"]
    assert r["id_column"] == "student_id"


def test_sao_alias_counts_as_id():
    r = check_upload_columns("sao", ["IDNO", "gender"])
    assert r["has_id"]


def test_mis_file_without_department_is_flagged():
    r = check_upload_columns("mis", ["ID_NO", "PROGRAM", "COLLEGE"])
    assert r["has_id"] and "DEPARTMENT" in r["missing"]
