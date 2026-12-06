"""
Data Submissions Page (Guidance admin only)
===========================================
Shows what each office has submitted: the latest file, row count, who
submitted it and when, plus a log of every submission. Guidance can
preview any office's saved data, delete an office's upload for the
current term (so it can resubmit), and go straight to Prediction, where
the merge happens.

Only the Guidance admin's window contains this page, and the services it
calls refuse every other account.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)
from ui.components.banner_title import BannerTitle

from services.auth_service import AuthService
from services.data_store import DataStore
from services.submission_service import (
    PORTAL_LABELS, SUBMISSION_PORTALS, SubmissionService,
)

_OK = "#16A34A"
_WAIT = "#D97706"
_DEL = "#DC2626"


def _when(ts) -> str:
    return ts.strftime("%b %d, %Y %I:%M %p") if ts else "—"


def _item(text, color=None, bold=False, align_center=False) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if color:
        from PyQt6.QtGui import QColor
        it.setForeground(QColor(color))
    if bold:
        f = it.font(); f.setBold(True); it.setFont(f)
    if align_center:
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    return it


class DataSubmissionsPage(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on_go_to_merge = None          # set by the main window
        self._preview_loader = None
        self._loaded_once = False
        self._setup_ui()
        self._apply_styles()

    # ── Layout ────────────────────────────────────────────────────────

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(18)

        header = QFrame(); header.setObjectName("subHeaderCard")
        hl = QHBoxLayout(header); hl.setContentsMargins(24, 18, 24, 18)
        titles = QVBoxLayout(); titles.setSpacing(4)
        title = BannerTitle("Data Submissions")
        sub = QLabel("What each office has submitted for the merge. "
                     "Only Guidance accounts can open other offices' data.")
        sub.setObjectName("subSubtitle"); sub.setWordWrap(True)
        titles.addWidget(title); titles.addWidget(sub)
        hl.addLayout(titles, 1)
        self._refresh_btn = QPushButton("⟳  Refresh")
        self._refresh_btn.setObjectName("subGhostBtn")
        self._refresh_btn.clicked.connect(self.refresh)
        self._merge_btn = QPushButton("Go to Prediction  →")
        self._merge_btn.setObjectName("subPrimaryBtn")
        self._merge_btn.clicked.connect(self._go_to_merge)
        for b in (self._refresh_btn, self._merge_btn):
            b.setCursor(Qt.CursorShape.PointingHandCursor); b.setFixedHeight(34)
            hl.addWidget(b)
        root.addWidget(header)

        # Latest submission per office
        root.addWidget(self._section_label("LATEST SUBMISSION BY OFFICE"))
        self._latest = self._table(
            ["Office", "Status", "Last file", "Rows", "Submitted by", "When", "", ""])
        self._latest.setRowCount(len(SUBMISSION_PORTALS))
        self._latest.setFixedHeight(44 + 44 * len(SUBMISSION_PORTALS))
        root.addWidget(self._framed(self._latest))

        self._summary = QLabel(""); self._summary.setObjectName("subSummary")
        root.addWidget(self._summary)

        # Full log
        root.addWidget(self._section_label("SUBMISSION LOG (LATEST 50)"))
        self._log = self._table(["When", "Office", "File", "Rows", "Submitted by"])
        self._log.setMinimumHeight(280)
        root.addWidget(self._framed(self._log), 1)

    @staticmethod
    def _section_label(text) -> QLabel:
        lbl = QLabel(text); lbl.setObjectName("subSection"); return lbl

    @staticmethod
    def _framed(w) -> QFrame:
        f = QFrame(); f.setObjectName("subTableFrame")
        lo = QVBoxLayout(f); lo.setContentsMargins(0, 0, 0, 0); lo.addWidget(w)
        return f

    @staticmethod
    def _table(headers) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setObjectName("subTable")
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(44)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setShowGrid(False)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)
        # Set on the header itself so the app-wide header style cannot override it.
        hh.setStyleSheet("""
            QHeaderView { background-color: #FFFFFF; border: none; }
            QHeaderView::section {
                background-color: #FFFFFF; color: #4B5563;
                font-size: 11px; font-weight: bold; border: none;
                border-bottom: 1px solid #E5E7EF;
                padding: 10px 12px;
            }
        """)
        return t

    # ── Data ──────────────────────────────────────────────────────────

    def showEvent(self, event):
        # Reload every time the page is opened, so a submission made since
        # (including Guidance's own Save to DB) shows up straight away.
        super().showEvent(event)
        self._loaded_once = True
        self.refresh()

    def refresh(self):
        if not AuthService.is_guidance():
            self._summary.setText("Only Guidance accounts can view submissions.")
            return
        conn = DataStore.get().db_conn
        if conn is None:
            self._summary.setText("Not connected to the database.")
            return
        try:
            latest = SubmissionService.latest_by_portal(conn)
            log = SubmissionService.all_history(conn, limit=50)
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            self._summary.setText(f"Could not load submissions: {exc}")
            return
        self._fill_latest(latest)
        self._fill_log(log)

    def _fill_latest(self, latest: dict):
        t = self._latest
        waiting = []
        for r, key in enumerate(SUBMISSION_PORTALS):
            sub = latest.get(key)
            t.setItem(r, 0, _item(PORTAL_LABELS[key], bold=True))
            if sub:
                t.setItem(r, 1, _item("Submitted", _OK))
                t.setItem(r, 2, _item(sub["file_name"] or "—"))
                t.setItem(r, 3, _item(f"{sub['rows_submitted']:,}", align_center=True))
                t.setItem(r, 4, _item(sub["submitter_name"] or sub["submitted_by"] or "—"))
                t.setItem(r, 5, _item(_when(sub["submitted_at"])))
            else:
                waiting.append(PORTAL_LABELS[key])
                t.setItem(r, 1, _item("Not submitted yet", _WAIT))
                for c in range(2, 6):
                    t.setItem(r, c, _item("—", align_center=(c == 3)))
            btn = QPushButton("Preview")
            btn.setObjectName("subGhostBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setEnabled(sub is not None)
            btn.clicked.connect(lambda _, k=key: self._preview(k))
            holder = QWidget(); hl = QHBoxLayout(holder)
            hl.setContentsMargins(8, 4, 8, 4); hl.addWidget(btn)
            t.setCellWidget(r, 6, holder)

            del_btn = QPushButton("Delete")
            del_btn.setObjectName("subDangerBtn")
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setEnabled(sub is not None)
            del_btn.setToolTip("Delete this office's uploaded data for the "
                               "current term from the database")
            del_btn.clicked.connect(lambda _, k=key, s=sub: self._delete(k, s))
            holder = QWidget(); hl = QHBoxLayout(holder)
            hl.setContentsMargins(8, 4, 8, 4); hl.addWidget(del_btn)
            t.setCellWidget(r, 7, holder)
        if waiting:
            self._summary.setText("Waiting for: " + ", ".join(waiting) +
                                  ". The merge needs data from all four offices.")
            self._summary.setStyleSheet(f"color:{_WAIT};")
        else:
            self._summary.setText("All four offices have submitted. "
                                  "You can run the merge.")
            self._summary.setStyleSheet(f"color:{_OK};")

    def _fill_log(self, log: list):
        t = self._log
        t.setRowCount(len(log))
        for r, sub in enumerate(log):
            deleted = sub.get("action") == "DELETE_UPLOAD"
            t.setItem(r, 0, _item(_when(sub["submitted_at"])))
            t.setItem(r, 1, _item(PORTAL_LABELS.get(sub["portal_key"], sub["portal_key"])))
            t.setItem(r, 2, _item(f"Deleted ({sub['rows_submitted']:,} rows removed)"
                                  if deleted else (sub["file_name"] or "—"),
                                  _DEL if deleted else None))
            t.setItem(r, 3, _item(f"{sub['rows_submitted']:,}", align_center=True))
            t.setItem(r, 4, _item(sub["submitter_name"] or sub["submitted_by"] or "—"))

    # ── Preview (read-only) ───────────────────────────────────────────

    def _preview(self, key: str):
        from workers.data_merge_workers import _OfficeDataLoader
        if self._preview_loader is not None and self._preview_loader.isRunning():
            return
        self._summary.setText(f"Loading {PORTAL_LABELS[key]} data…")
        self._preview_loader = _OfficeDataLoader(keys=(key,))
        self._preview_loader.finished.connect(lambda d, k=key: self._show_preview(k, d))
        self._preview_loader.error.connect(
            lambda m: QMessageBox.warning(self, "Preview", m))
        self._preview_loader.start()

    def _show_preview(self, key: str, data: dict):
        self.refresh()
        part = data.get(key)
        if not part:
            QMessageBox.information(self, "Preview",
                                    f"{PORTAL_LABELS[key]} has no saved data.")
            return
        from ui.dialogs.portal_dataset_dialog import PortalDatasetDialog
        PortalDatasetDialog(
            portal_title=PORTAL_LABELS[key],
            headers=part["headers"], rows=part["rows"],
            readonly=True, parent=self,
        ).exec()

    # ── Delete an office's upload ─────────────────────────────────────

    def _delete(self, key: str, sub: dict | None):
        from services.system_config import SystemConfig
        label = PORTAL_LABELS[key]
        rows = (sub or {}).get("rows_in_term") or 0
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Delete Uploaded Data")
        box.setText(f"Delete {label}'s uploaded data for "
                    f"{SystemConfig.term_label()}?")
        box.setInformativeText(
            f"{rows:,} student rows will be permanently removed from the "
            f"database. This cannot be undone.\n\n{label} will need to "
            "upload its file again before the next prediction. Predictions "
            "already saved are not affected.")
        box.setStandardButtons(QMessageBox.StandardButton.Yes |
                               QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText("Delete")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        conn = DataStore.get().db_conn
        try:
            deleted = SubmissionService.delete_upload(conn, key)
        except Exception as exc:
            QMessageBox.critical(self, "Delete Failed",
                                 f"Nothing was deleted.\n\n{exc}")
            return
        self.refresh()
        QMessageBox.information(self, "Deleted",
                                f"{label}: {deleted:,} rows deleted from the database.")

    def _go_to_merge(self):
        if callable(self._on_go_to_merge):
            self._on_go_to_merge()

    def closeEvent(self, event):
        if self._preview_loader is not None and self._preview_loader.isRunning():
            self._preview_loader.wait(3000)
        super().closeEvent(event)

    # ── Styles ────────────────────────────────────────────────────────

    def _apply_styles(self):
        self.setStyleSheet("""
            #subHeaderCard {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 16px;
            }
            #subTitle { color:#374151; font-size:18px; font-weight:bold; background:transparent; }
            #subSubtitle { color:#6B7280; font-size:12px; background:transparent; }
            #subSection {
                color: #6B7280; font-size:11px; font-weight:bold;
                letter-spacing: 1px; background:transparent;
            }
            #subSummary { font-size:12px; background:transparent; }
            QPushButton#subPrimaryBtn {
                background-color:#4F46E5; border:none; border-radius:8px;
                color:white; font-size:12px; font-weight:600; padding:0 18px;
            }
            QPushButton#subPrimaryBtn:hover { background-color: rgba(79, 70, 229, 0.85); }
            QPushButton#subGhostBtn {
                background-color: rgba(79, 70, 229, 0.1);
                border: 1px solid rgba(79, 70, 229, 0.35); border-radius:8px;
                color:#4F46E5; font-size:12px; font-weight:600; padding:4px 14px;
            }
            QPushButton#subGhostBtn:hover { background-color: rgba(79, 70, 229, 0.2); }
            QPushButton#subDangerBtn {
                background-color: rgba(220, 38, 38, 0.08);
                border: 1px solid rgba(220, 38, 38, 0.35); border-radius:8px;
                color:#DC2626; font-size:12px; font-weight:600; padding:4px 14px;
            }
            QPushButton#subDangerBtn:hover { background-color: rgba(220, 38, 38, 0.18); }
            QPushButton#subDangerBtn:disabled {
                color: #9CA3AF; border-color: #E5E7EF;
                background-color: transparent;
            }
            QPushButton#subGhostBtn:disabled {
                color: #9CA3AF; border-color: #E5E7EF;
                background-color: transparent;
            }
            #subTableFrame {
                background-color:#FFFFFF;
                border: 1px solid #E5E7EF; border-radius:14px;
            }
            QTableWidget#subTable {
                background-color: transparent; border:none;
                color: #111827; font-size:12px;
                alternate-background-color: #FFFFFF;
                selection-background-color: rgba(79, 70, 229, 0.15);
                selection-color: #111827; gridline-color: transparent;
            }
            QTableWidget#subTable QHeaderView::section {
                background-color: #FFFFFF;
                color: #6B7280;
                font-size:11px; font-weight:bold; border:none;
                padding: 10px 12px;
            }
        """)
