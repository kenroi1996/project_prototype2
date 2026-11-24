"""Reading office files: separators and blank cells."""
from services.excel_service import read_excel_file, dataframe_to_rows


def _rows(tmp_path, text):
    f = tmp_path / "f.csv"
    f.write_text(text, encoding="utf-8")
    return dataframe_to_rows(read_excel_file(f))


def test_tab_separated(tmp_path):
    h, r = _rows(tmp_path, "idno\ttes_award_no\n001\tTES-1\n002\t\n")
    assert h == ["idno", "tes_award_no"]
    assert r == [["001", "TES-1"], ["002", ""]]   # leading zeros kept, blank stays blank


def test_comma_separated_blank_is_not_nan(tmp_path):
    h, r = _rows(tmp_path, "idno,tes_award_no\nS1,\n")
    assert r == [["S1", ""]]
