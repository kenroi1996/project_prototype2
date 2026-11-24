
import pandas as pd
from pathlib import Path


def read_excel_file(path: str | Path, **kwargs) -> pd.DataFrame:
    """Read an Excel file into a pandas DataFrame."""
    path = Path(path)
    
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    
    try:
        if path.suffix.lower() in ['.xlsx', '.xls']:
            df = pd.read_excel(path, **kwargs)
        else:
            # Comma, tab or semicolon: let pandas detect the separator.
            # Read every cell as text so IDs and award numbers keep their
            # exact form (leading zeros), and blank cells stay blank.
            kwargs.setdefault("sep", None)
            kwargs.setdefault("engine", "python")
            kwargs.setdefault("dtype", str)
            kwargs.setdefault("keep_default_na", False)
            kwargs.setdefault("encoding", "utf-8-sig")
            df = pd.read_csv(path, **kwargs)
    except Exception as e:
        raise ValueError(f"Failed to read file: {e}")
    
    if df.empty:
        raise ValueError("File is empty (no rows)")
    
    df.columns = df.columns.astype(str).str.strip()
    return df


def dataframe_to_rows(df: pd.DataFrame) -> tuple[list, list]:
    """Convert DataFrame to headers + rows for UI."""
    headers = list(df.columns)
    # Blank first: astype(str) would turn empty cells into the text "nan".
    rows = df.fillna("").astype(str).values.tolist()
    return headers, rows


def rows_to_dataframe(headers: list, rows: list) -> pd.DataFrame:
    """Convert headers + rows back to DataFrame."""
    return pd.DataFrame(rows, columns=headers)