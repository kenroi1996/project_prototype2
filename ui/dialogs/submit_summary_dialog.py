"""
Submit Summary Dialog
=====================
Shown when an office (or Guidance) clicks Submit: a summary of the dataset
about to be saved, so the person can check it before it goes to the
database. Submit saves it; Cancel saves nothing.

The summary lists the file, the term it goes to, rows and columns, the
student ID column and any rows without an ID or with a repeated ID, how
many rows of this office are already saved for the term (they are
replaced student by student), columns with empty cells, and the first
rows of the data.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

PREVIEW_ROWS = 5


def summarize(portal_key: str, headers: list, rows: list) -> dict:
    """Numbers shown in the dialog (also used by tests)."""
    from services.merge_engine import MergeEngine
    # The ID column's position, matched the same way the save does.
    from services.database_service import PORTAL_SOURCE_CONFIGS, match_columns
    cfg = PORTAL_SOURCE_CONFIGS.get(portal_key) or {}
    id_idx = match_columns(cfg, headers).get(cfg.get("id_field")) if cfg else None

    no_id, seen, dupes = 0, set(), set()
    if id_idx is not None:
        for r in rows:
            sid = MergeEngine._normalize_id(str(r[id_idx]) if id_idx < len(r) else "")
            if not sid:
                no_id += 1
            elif sid in seen:
                dupes.add(sid)
            else:
                seen.add(sid)
    blanks = []
    for i, h in enumerate(headers):
        n = sum(1 for r in rows if i >= len(r) or not str(r[i]).strip())
        if n:
            blanks.append((str(h), n))
    blanks.sort(key=lambda x: -x[1])
    return {
        "rows": len(rows), "columns": len(headers),
        "id_column": headers[id_idx] if id_idx is not None else None,
        "students": len(seen), "no_id": no_id, "duplicates": len(dupes),
        "blanks": blanks,
    }


class SubmitSummaryDialog(QDialog):
    def __init__(self, portal_key: str, office_label: str, file_name: str,
                 headers: list, rows: list, term_label: str,
                 already_saved: int = 0, accent: str = "#4F46E5", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Review Before Submitting")
        self.setModal(True)
        self.resize(760, 640)
        self._s = summarize(portal_key, headers, rows)
        self._build(office_label, file_name, headers, rows, term_label,
                    already_saved, accent)

    # ── Layout ────────────────────────────────────────────────────────

    def _build(self, office, file_name, headers, rows, term, already, accent):
        s = self._s
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 20)
        root.setSpacing(12)

        title = QLabel("Review your dataset before submitting")
        title.setObjectName("ssTitle")
        sub = QLabel(f"{office}  ·  {file_name or 'dataset'}  ·  goes to {term}")
        sub.setObjectName("ssSub"); sub.setWordWrap(True)
        root.addWidget(title); root.addWidget(sub)

        # Key numbers
        tiles = QHBoxLayout(); tiles.setSpacing(10)
        for value, label, warn in (
            (f"{s['rows']:,}", "Rows", False),
            (f"{s['students']:,}", "Students (unique IDs)", False),
            (f"{s['columns']:,}", "Columns", False),
            (f"{s['no_id'] + s['duplicates']:,}", "ID problems",
             bool(s['no_id'] or s['duplicates'])),
        ):
            tiles.addWidget(self._tile(value, label, accent, warn))
        root.addLayout(tiles)

        # Details
        box = QFrame(); box.setObjectName("ssBox")
        grid = QGridLayout(box); grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(18); grid.setVerticalSpacing(6)
        details = [
            ("Student ID column", s["id_column"] or "Not found", not s["id_column"]),
            ("Rows without an ID",
             f"{s['no_id']:,} (will not be saved)" if s["no_id"] else "None", bool(s["no_id"])),
            ("Repeated IDs",
             f"{s['duplicates']:,} (the last row for each is kept)" if s["duplicates"]
             else "None", bool(s["duplicates"])),
            ("Already saved this term",
             f"{already:,} rows (students in this file are replaced; others stay)"
             if already else "Nothing yet", False),
            ("Columns with empty cells",
             ", ".join(f"{h} ({n:,})" for h, n in s["blanks"][:6])
             + (f", and {len(s['blanks']) - 6} more" if len(s["blanks"]) > 6 else "")
             if s["blanks"] else "None", False),
        ]
        for r, (k, v, warn) in enumerate(details):
            kl = QLabel(k); kl.setObjectName("ssKey")
            vl = QLabel(v); vl.setObjectName("ssWarn" if warn else "ssVal")
            vl.setWordWrap(True)
            grid.addWidget(kl, r, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(vl, r, 1)
        grid.setColumnStretch(1, 1)
        root.addWidget(box)

        # First rows
        pl = QLabel(f"FIRST {min(PREVIEW_ROWS, len(rows))} OF {len(rows):,} ROWS")
        pl.setObjectName("ssSection")
        root.addWidget(pl)
        t = QTableWidget(min(PREVIEW_ROWS, len(rows)), len(headers))
        t.setObjectName("ssTable")
        t.setHorizontalHeaderLabels([str(h) for h in headers])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for r, row in enumerate(rows[:PREVIEW_ROWS]):
            for c in range(len(headers)):
                t.setItem(r, c, QTableWidgetItem(str(row[c]) if c < len(row) else ""))
        root.addWidget(t, 1)

        note = QLabel("Nothing is changed or cleaned: the data is saved exactly as "
                      "it is in the file. The Guidance Office picks the columns it "
                      "needs when it runs the prediction.")
        note.setObjectName("ssNote"); note.setWordWrap(True)
        root.addWidget(note)

        btns = QHBoxLayout(); btns.addStretch()
        cancel = QPushButton("Cancel"); cancel.setObjectName("ssCancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("📤  Submit"); ok.setObjectName("ssSubmit")
        ok.clicked.connect(self.accept)
        ok.setEnabled(bool(s["id_column"]) and s["students"] > 0)
        for b in (cancel, ok):
            b.setCursor(Qt.CursorShape.PointingHandCursor); b.setFixedHeight(36)
            btns.addWidget(b)
        cancel.setDefault(True)
        root.addLayout(btns)

        self.setStyleSheet(f"""
            QDialog {{ background:#FFFFFF; }}
            #ssTitle {{ color:#111827; font-size:17px; font-weight:700; }}
            #ssSub {{ color:#6B7280; font-size:12px; }}
            #ssBox {{ background:#F9FAFB; border:1px solid #E5E7EF; border-radius:10px; }}
            #ssKey {{ color:#6B7280; font-size:12px; }}
            #ssVal {{ color:#111827; font-size:12px; }}
            #ssWarn {{ color:#B45309; font-size:12px; font-weight:600; }}
            #ssSection {{ color:#6B7280; font-size:11px; font-weight:700; letter-spacing:1px; }}
            #ssNote {{ color:#6B7280; font-size:11px; }}
            QTableWidget#ssTable {{ border:1px solid #E5E7EF; border-radius:8px;
                color:#111827; font-size:11px; gridline-color:#F0F1F5; }}
            QPushButton#ssCancel {{ background:#FFFFFF; border:1px solid #E5E7EF;
                border-radius:8px; color:#374151; font-weight:600; padding:0 22px; }}
            QPushButton#ssCancel:hover {{ background:#F3F4F8; }}
            QPushButton#ssSubmit {{ background:{accent}; border:none; border-radius:8px;
                color:white; font-weight:700; padding:0 22px; }}
            QPushButton#ssSubmit:disabled {{ background:#E5E7EF; color:#9CA3AF; }}
        """)

    @staticmethod
    def _tile(value, label, accent, warn) -> QFrame:
        f = QFrame()
        f.setStyleSheet("QFrame { background:#FFFFFF; border:1px solid #E5E7EF;"
                        " border-radius:10px; }")
        lo = QVBoxLayout(f); lo.setContentsMargins(14, 10, 14, 10); lo.setSpacing(2)
        v = QLabel(value)
        v.setStyleSheet(f"color:{'#B45309' if warn else accent}; font-size:22px;"
                        " font-weight:700; border:none;")
        lbl = QLabel(label)
        lbl.setStyleSheet("color:#6B7280; font-size:11px; border:none;")
        lo.addWidget(v); lo.addWidget(lbl)
        return f
