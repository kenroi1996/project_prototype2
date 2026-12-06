"""
School Years page (MIS Office)
==============================
Open a new school year or remove one that holds no data. The year pickers
on the Prediction page and in Settings list these years.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from services.auth_service import AuthService
from services.data_store import DataStore
from services.school_year_service import SchoolYearService, normalize, suggest_next
from ui.components.banner_title import BannerTitle

_OK, _WARN, _MUTED, _BAD = "#16A34A", "#D97706", "#6B7280", "#DC2626"


def _when(ts) -> str:
    try:
        return ts.strftime("%b %d, %Y")
    except Exception:
        return "—"


class SchoolYearsPage(QWidget):

    def __init__(self):
        super().__init__()
        self._years = []
        self._loaded_once = False
        self._build()
        self.setStyleSheet(_QSS)
        DataStore.get().add_listener(self._on_store)

    # ── UI ────────────────────────────────────────────────────────────

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 24)
        root.setSpacing(16)

        root.addWidget(BannerTitle("School Years"))
        sub = QLabel("Open a school year before offices upload or the Guidance Office "
                     "predicts for it. A year can be removed only while nothing is saved "
                     "under it.")
        sub.setObjectName("syHint"); sub.setWordWrap(True)
        root.addWidget(sub)

        # Add card
        add = QFrame(); add.setObjectName("syCard")
        al = QVBoxLayout(add); al.setContentsMargins(22, 18, 22, 18); al.setSpacing(10)
        t = QLabel("OPEN A NEW SCHOOL YEAR"); t.setObjectName("sySection")
        al.addWidget(t)
        row = QHBoxLayout(); row.setSpacing(10)
        self._input = QLineEdit(); self._input.setObjectName("syInput")
        self._input.setPlaceholderText("e.g. 2027-2028")
        self._input.setFixedWidth(220)
        self._input.returnPressed.connect(self._add)
        self._input.textChanged.connect(lambda _: self._set_msg(""))
        self._add_btn = QPushButton("＋  Add School Year")
        self._add_btn.setObjectName("syPrimaryBtn")
        self._add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_btn.clicked.connect(self._add)
        self._next_btn = QPushButton("Use next year")
        self._next_btn.setObjectName("syGhostBtn")
        self._next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_btn.clicked.connect(
            lambda: self._input.setText(suggest_next([y.academic_year for y in self._years])))
        row.addWidget(self._input); row.addWidget(self._add_btn)
        row.addWidget(self._next_btn); row.addStretch()
        al.addLayout(row)
        self._msg = QLabel(""); self._msg.setObjectName("syHint"); self._msg.setWordWrap(True)
        al.addWidget(self._msg)
        root.addWidget(add)

        # List
        lst = QLabel("SCHOOL YEARS"); lst.setObjectName("sySection")
        root.addWidget(lst)
        self._table = QTableWidget(0, 6); self._table.setObjectName("syTable")
        self._table.setHorizontalHeaderLabels(
            ["School Year", "Status", "Predictions", "Uploaded records", "Opened", ""])
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(46)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(5, 130)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        self._table.setMinimumHeight(320)
        root.addWidget(self._table, 1)

        self._status = QLabel(""); self._status.setObjectName("syHint")
        root.addWidget(self._status)

    # ── data ──────────────────────────────────────────────────────────

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def _on_store(self, key: str):
        if key in ("school_years", "predictions", "system_config") and self.isVisible():
            self.refresh()

    def refresh(self):
        conn = DataStore.get().db_conn
        if not AuthService.is_mis():
            self._status.setText("Only the MIS Office can manage school years.")
            self._add_btn.setEnabled(False)
            return
        if conn is None:
            self._status.setText("Not connected to the database.")
            return
        try:
            self._years = SchoolYearService.list(conn)
        except Exception as exc:
            self._status.setText(f"Could not load school years: {exc}")
            return
        self._fill()
        cur = next((y.academic_year for y in self._years if y.is_current), None)
        self._status.setText(f"{len(self._years)} school year(s)"
                             + (f"  ·  current: {cur}" if cur else ""))
        if not self._input.text():
            self._input.setPlaceholderText(
                f"e.g. {suggest_next([y.academic_year for y in self._years])}")

    def _fill(self):
        t = self._table
        for r in range(t.rowCount()):
            w = t.cellWidget(r, 5)
            if w is not None:
                w.hide(); t.removeCellWidget(r, 5)
        t.setRowCount(len(self._years))
        for r, y in enumerate(self._years):
            if y.is_current:
                status, colour = "● Current year", _OK
            elif y.in_use:
                status, colour = "In use", _WARN
            else:
                status, colour = "Not used yet", _MUTED
            cells = [y.academic_year, status, f"{y.predictions:,}", f"{y.uploads:,}",
                     (_when(y.added_at) + (f" · {y.added_by}" if y.added_by else ""))
                     if y.added_at else "Already in use"]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 0:
                    f = it.font(); f.setBold(True); it.setFont(f)
                if c == 1:
                    from PyQt6.QtGui import QColor
                    it.setForeground(QColor(colour))
                    f = it.font(); f.setBold(True); it.setFont(f)
                t.setItem(r, c, it)
            btn = QPushButton("Remove"); btn.setObjectName("syDangerBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setEnabled(y.can_remove)
            btn.setToolTip("Remove this school year" if y.can_remove
                           else f"Cannot remove. {y.why_not_removable}")
            btn.clicked.connect(lambda _, ay=y.academic_year: self._remove(ay))
            holder = QWidget(); hl = QHBoxLayout(holder)
            hl.setContentsMargins(14, 6, 14, 6); hl.addWidget(btn)
            t.setCellWidget(r, 5, holder)

    # ── actions ───────────────────────────────────────────────────────

    def _set_msg(self, text: str, colour: str = _MUTED):
        self._msg.setText(text)
        self._msg.setStyleSheet(f"color:{colour}; font-size:12px; background:transparent;")

    def _add(self):
        conn = DataStore.get().db_conn
        text = self._input.text().strip()
        if not text:
            self._set_msg("Type a school year, e.g. "
                          f"{suggest_next([y.academic_year for y in self._years])}.", _BAD)
            return
        try:
            ay = SchoolYearService.add(conn, text)
        except (ValueError, PermissionError) as exc:
            self._set_msg(str(exc), _BAD)
            return
        except Exception as exc:
            self._set_msg(f"Could not add the school year: {exc}", _BAD)
            return
        self._input.clear()
        self.refresh()
        self._set_msg(f"✓  {ay} added. It now appears in the school-year lists.", _OK)

    def _remove(self, ay: str):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Remove School Year")
        box.setText(f"Remove school year {ay}?")
        box.setInformativeText("Nothing is saved under this year. It will no longer "
                               "be offered in the school-year lists.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.setStyleSheet("QLabel { color:#111827; } QMessageBox { background:#FFFFFF; } "
                          "QPushButton { color:#111827; padding:6px 16px; }")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            SchoolYearService.remove(DataStore.get().db_conn, ay)
        except (ValueError, PermissionError) as exc:
            self._set_msg(str(exc), _BAD)
            self.refresh()
            return
        except Exception as exc:
            self._set_msg(f"Could not remove {ay}: {exc}", _BAD)
            return
        self.refresh()
        self._set_msg(f"✓  {ay} removed.", _OK)

    def closeEvent(self, event):
        DataStore.get().remove_listener(self._on_store)
        super().closeEvent(event)


_QSS = """
    #syHint { color:#6B7280; font-size:12px; background:transparent; }
    #sySection { color:#374151; font-size:11px; font-weight:bold; letter-spacing:1px;
                 background:transparent; }
    #syCard { background:#FFFFFF; border:1px solid #C7CDEB; border-left:4px solid #4F46E5;
              border-radius:12px; }
    #syInput { background:#FFFFFF; border:1px solid #C3C8DA; border-radius:8px;
               color:#111827; font-size:13px; padding:8px 12px; }
    #syInput:focus { border:1px solid #4F46E5; }
    #syPrimaryBtn { background:#4F46E5; color:#FFFFFF; border:none; border-radius:8px;
                    font-size:12px; font-weight:600; padding:9px 18px; }
    #syPrimaryBtn:hover { background:#4338CA; }
    #syPrimaryBtn:disabled { background:#C7CAE0; }
    #syGhostBtn { background:#FFFFFF; color:#4338CA; border:1px solid rgba(79,70,229,0.45);
                  border-radius:8px; font-size:12px; font-weight:600; padding:8px 14px; }
    #syGhostBtn:hover { background:rgba(79,70,229,0.08); }
    #syDangerBtn { background:rgba(220,38,38,0.08); color:#B91C1C;
                   border:1px solid rgba(220,38,38,0.45); border-radius:7px;
                   font-size:12px; font-weight:600; padding:5px 12px; }
    #syDangerBtn:hover { background:rgba(220,38,38,0.18); }
    #syDangerBtn:disabled { background:#F3F4F6; color:#9CA3AF; border-color:#E5E7EB; }
    #syTable { background:#FFFFFF; border:1px solid #D7DBE8; border-radius:10px;
               color:#111827; font-size:13px; alternate-background-color:#F7F7FD; }
    #syTable QHeaderView::section { background:#4F46E5; color:#FFFFFF; font-weight:bold;
               font-size:12px; border:none; padding:10px 8px; }
"""
