from pathlib import Path
from typing import Optional

from ui.components.card_header import CardHeader
from PyQt6.QtWidgets import (
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QFrame,
    QProgressBar,
    QGraphicsOpacityEffect,
    QFileDialog,
    QGridLayout,
    QMessageBox,
    QTextEdit,
)
from ui.components.banner_title import BannerTitle
from PyQt6.QtCore import Qt, QPropertyAnimation, QEasingCurve

from ui.dialogs.portal_dataset_dialog import PortalDatasetDialog
from services.data_store import DataStore
from services.system_config import SystemConfig
from services.excel_service import read_excel_file, dataframe_to_rows, rows_to_dataframe
from services.database_service import DatabaseService, PORTAL_SOURCE_CONFIGS

from ui.pages.portal_upload_configs import PORTAL_CONFIGS
from ui.styles.portal_upload_styles import build_portal_upload_stylesheet


class PortalUploadPage(QWidget):
    """Data upload portal for office record uploads (MIS, SAO, Guidance, Registrar)."""

    # Total expected records across all portals (used for completeness calc)
    def __init__(self, portal_key="mis"):
        super().__init__()
        self._portal_key = portal_key
        self.config = PORTAL_CONFIGS[portal_key]
        self.setAcceptDrops(True)          # files can be dropped on the page
        # Every office, Guidance included, uploads its file as it is: no
        # preview or cleaning windows. Cleaning happens once, on the merged
        # data, in the Guidance prediction step (FR10).
        self._upload_only = True
        self._selected_file = None
        self._cleaned_headers = None
        self._cleaned_rows = None

        # Dynamic state
        # List of (filename, meta, level, action, view) where view is
        # None or (term_key, term label) of saved data the entry can show.
        self._upload_history = []
        self._last_updated = None
        
        self.setup_ui()
        self._apply_page_styles()
        self._refresh_from_datastore()
        DataStore.get().add_listener(self._on_system_config_updated)

    # ── DYNAMIC STATE HELPERS ─────────────────────────────────────

    def _get_records(self):
        """Get current record count from DataStore or cleaned rows."""
        store = DataStore.get()
        portal_data = store.get_portal(self._portal_key)
        if portal_data and "rows" in portal_data:
            return len(portal_data["rows"])
        if self._cleaned_rows is not None:
            return len(self._cleaned_rows)
        # Nothing loaded on this computer: count what is saved this term.
        return getattr(self, "_saved_count", 0)

    def _get_total(self):
        """Get total expected records for THIS portal only."""
        store = DataStore.get()
        
        # Use this portal's stored data as the "expected" total
        portal_data = store.get_portal(self._portal_key)
        if portal_data and "rows" in portal_data:
            return len(portal_data["rows"])
        
        # Fallback to local cleaned rows if not yet saved to store
        if self._cleaned_rows:
            return len(self._cleaned_rows)
        if getattr(self, "_saved_count", 0):
            return self._saved_count
        
        # No data yet — return 1 to avoid division by zero
        return 1

    def _get_completeness(self):
        """Calculate completeness percentage based on records vs expected total."""
        total = self._get_total()
        records = self._get_records()
        if total == 0:
            return 0
        # If total equals records (same source), show 100%
        # This happens when we only have this portal's own data
        return min(int((records / total) * 100), 100)


    def _get_status(self):
        """Determine status based on record completeness."""
        completeness = self._get_completeness()
        if completeness == 0:
            return "Pending"
        elif completeness >= 95:
            return "Complete"
        else:
            return "Partial"

    def _get_status_detail(self):
        """Generate dynamic status detail text."""
        records = self._get_records()
        status = self._get_status()
        
        if (getattr(self, "_saved_count", 0) and self._cleaned_rows is None
                and not DataStore.get().get_portal(self._portal_key)):
            return (f"{self._saved_count:,} students saved for "
                    f"{SystemConfig.term_label()} · View Dataset to see them")
        if status == "Pending":
            return "Upload pending · No data loaded"
        elif status == "Complete":
            ts = self._last_updated.strftime("%b %d, %Y") if self._last_updated else "Recently"
            return f"Last updated: {ts}"
        else:
            ts = self._last_updated.strftime("%b %d, %Y") if self._last_updated else "Recently"
            return f"Data loaded · Last updated: {ts}"

    def _get_bar_color(self):
        """Get progress bar color based on completeness."""
        comp = self._get_completeness()
        if comp >= 95:
            return "#16A34A"
        elif comp >= 80:
            return "#4F46E5"
        else:
            return "#D97706"

    def _add_history_entry(self, filename, row_count, level="success", action="Uploaded"):
        """
        Add an entry to upload history.

        action is the display label shown in the history panel — e.g.
        "Uploaded" (a file was loaded) or "Submitted" (saved to the
        database). level controls the
        pill color only (success = green, anything else = amber warning),
        independent of which action produced the entry.
        """
        from datetime import datetime
        now = datetime.now()
        self._last_updated = now
        meta = f"{now.strftime('%b %d, %Y')} · {row_count:,} rows"
        self._upload_history.insert(0, (filename, meta, level, action, None))
        # Keep only last 10 entries
        self._upload_history = self._upload_history[:10]
        self._refresh_history_ui()
        self._persist_history()

    # ── History persistence (DataStore-backed) ────────────────────

    def _persist_history(self):
        """
        Save this portal's upload history onto the DataStore singleton so
        it survives page reloads. Uses a plain dynamic attribute rather
        than a formal DataStore method, matching the pattern already used
        elsewhere in this codebase (e.g. prediction_page.py setting
        store.trained_model / store.model_ready directly).
        """
        store = DataStore.get()
        if not hasattr(store, "portal_upload_history"):
            store.portal_upload_history = {}
        store.portal_upload_history[self._portal_key] = list(self._upload_history)

    def _load_persisted_history(self):
        """
        Restore this portal's upload history. Submissions come from the
        database (so they survive signing out); if it cannot be reached,
        fall back to this session's in-memory history.
        """
        from services.submission_service import SubmissionService
        conn = DataStore.get().db_conn
        if conn is not None:
            try:
                rows = SubmissionService.history(conn, self._portal_key, limit=10)
                # The newest submission of each term can be viewed: the
                # database keeps the current data per term, not a copy of
                # every file. Not after Guidance deleted that term's data.
                seen_terms = set()
                history = []
                for r in rows:
                    deleted = r.get("action") == "DELETE_UPLOAD"
                    term = r.get("term_key")
                    view = None
                    if term is not None and term not in seen_terms:
                        seen_terms.add(term)
                        if not deleted:
                            sem = r.get("semester")
                            view = (term, f"{'1st' if sem == 1 else '2nd'} Semester "
                                          f"{r.get('academic_year') or ''}".strip())
                    history.append((
                        r["file_name"] or "—",
                        f"{r['submitted_at'].strftime('%b %d, %Y %I:%M %p')} · "
                        f"{r['rows_submitted']:,} rows · "
                        f"{r['submitter_name'] or r['submitted_by'] or '—'}",
                        # A deletion by the Guidance Office shows as a warning.
                        *(("warning", "Deleted") if deleted
                          else ("success", self._submit_action_label())),
                        view,
                    ))
                self._upload_history = history
                return
            except Exception as exc:
                try:
                    conn.rollback()
                except Exception:
                    pass
                print(f"[PortalUpload] history from DB unavailable: {exc}")
        store = DataStore.get()
        saved = getattr(store, "portal_upload_history", {}).get(self._portal_key)
        if saved:
            self._upload_history = list(saved)

    def _refresh_from_datastore(self):
        """Refresh UI state from DataStore on init."""
        store = DataStore.get()
        portal_data = store.get_portal(self._portal_key)
        
        if portal_data:
            self._cleaned_headers = portal_data.get("headers")
            self._cleaned_rows = portal_data.get("rows")
            self._selected_file = portal_data.get("file_path")
            
            if self._selected_file:
                name = self._selected_file.replace("\\", "/").split("/")[-1]
                row_count = len(self._cleaned_rows) if self._cleaned_rows else 0
                done = "loaded"
                self.file_label.setText(f"✓  {name}  ·  {row_count:,} rows {done}")
                self.file_label.setStyleSheet("color: #16A34A; font-size: 12px;")
                self._save_db_btn.setEnabled(True)

        self._load_persisted_history()
        self._refresh_stats_ui()
        self._refresh_history_ui()
        self._update_dataset_action_buttons()

    def _refresh_stats_ui(self):
        """Update all stat widgets with current dynamic values."""
        self._saved_count = self._saved_rows()
        records = self._get_records()
        total = self._get_total()
        completeness = self._get_completeness()
        status = self._get_status()
        
        # Update stat tiles
        self._records_tile_val.setText(f"{records:,} / {total:,}")
        self._completeness_tile_val.setText(f"{completeness}%")
        self._status_tile_val.setText(status)
        
        # Update progress bar
        self._completeness_bar.setValue(completeness)
        bar_color = self._get_bar_color()
        self._completeness_bar.setStyleSheet(f"""
            QProgressBar {{
                background-color: #F3F4F8;
                border-radius: 5px;
                border: none;
            }}
            QProgressBar::chunk {{
                background-color: {bar_color};
                border-radius: 5px;
            }}
        """)
        
        # Update status note
        self._status_note.setText(self._get_status_detail())
        
        # Update status badge
        self._status_badge.setText(status)
        accent = self.config["accent"]
        if status == "Complete":
            badge_color = "#16A34A"
        elif status == "Partial":
            badge_color = accent
        else:
            badge_color = "#D97706"
        self._status_badge.setStyleSheet(f"""
            #portalStatusBadge {{
                background-color: #FFFFFF;
                border: 1px solid {badge_color};
                border-radius: 12px;
                color: {badge_color};
                font-size: 11px;
                font-weight: 600;
                padding: 5px 12px;
            }}
        """)

    def _refresh_history_ui(self):
        """Rebuild the upload history section dynamically."""
        # Clear existing widgets (except title)
        while self._history_layout.count() > 2:  # title + spacing
            item = self._history_layout.takeAt(2)
            if item.widget():
                item.widget().hide(); item.widget().deleteLater()
        
        if not self._upload_history:
            empty = QLabel("No uploads yet")
            empty.setStyleSheet("color: #6B7280; font-size: 12px; padding: 20px;")
            self._history_layout.addWidget(empty)
            return
        
        for entry in self._upload_history:
            filename, meta, level, action = entry[:4]
            view = entry[4] if len(entry) > 4 else None
            row = QFrame()
            row.setObjectName("portalHistoryRow")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 12, 0, 12)

            left = QVBoxLayout()
            left.setSpacing(2)

            name_lbl = QLabel(filename)
            name_lbl.setObjectName("portalHistoryName")

            meta_lbl = QLabel(meta)
            meta_lbl.setObjectName("portalHistoryMeta")

            left.addWidget(name_lbl)
            left.addWidget(meta_lbl)

            status_lbl = QLabel(action)
            status_lbl.setObjectName(
                "portalHistorySuccess" if level == "success" else "portalHistoryWarning"
            )

            row_layout.addLayout(left, 1)
            if view:
                vb = QPushButton("View")
                vb.setObjectName("portalHistoryViewBtn")
                vb.setCursor(Qt.CursorShape.PointingHandCursor)
                vb.setToolTip(f"View the data saved for {view[1]}")
                vb.clicked.connect(lambda _, v=view: self._view_saved(*v))
                row_layout.addWidget(vb, 0, Qt.AlignmentFlag.AlignVCenter)
            row_layout.addWidget(status_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
            self._history_layout.addWidget(row)

    def _get_loaded_dataset(self) -> tuple[list, list] | None:
        """Return (headers, rows) from memory or DataStore, or None if empty."""
        if self._cleaned_headers and self._cleaned_rows is not None:
            return (
                list(self._cleaned_headers),
                [list(r) for r in self._cleaned_rows],
            )
        portal_data = DataStore.get().get_portal(self._portal_key)
        if portal_data and portal_data.get("headers") and portal_data.get("rows") is not None:
            return (
                list(portal_data["headers"]),
                [list(r) for r in portal_data["rows"]],
            )
        return None

    def _update_dataset_action_buttons(self):
        # View works for a file loaded now, or for data already saved in
        # the database for the current term (e.g. after signing in again).
        has_data = self._get_loaded_dataset() is not None or self._saved_rows() > 0
        self._view_dataset_btn.setEnabled(has_data)

    def _saved_rows(self) -> int:
        """Students saved in the database for this office this term."""
        from services.submission_service import SubmissionService
        conn = DataStore.get().db_conn
        if conn is None:
            return 0
        try:
            return SubmissionService.rows_in_term(conn, self._portal_key)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return 0

    def _view_saved(self, term_key: int | None = None, term_label: str = "") -> None:
        """Show the data saved in the database for this office and term
        (the current term when term_key is None), read-only."""
        try:
            with self._get_db_service() as db:
                data = db.pull_data(self._portal_key, term_key=term_key)
        except Exception as exc:
            QMessageBox.warning(self, "Could Not Load", f"The saved data could not be read.\n\n{exc}")
            return
        if not data.get("success") or not data.get("rows"):
            QMessageBox.information(
                self, "No Saved Data",
                f"Nothing is saved for {term_label or SystemConfig.term_label()}.")
            return
        PortalDatasetDialog(
            portal_title=f"{self.config['title']} · saved data, "
                         f"{term_label or SystemConfig.term_label()}",
            headers=data["headers"],
            rows=data["rows"],
            accent=self.config["accent"],
            readonly=True,
            parent=self,
        ).exec()

    def _sync_dataset_state(self, headers: list, rows: list):
        """Update in-memory state, DataStore, and portal UI labels."""
        self._cleaned_headers = list(headers)
        self._cleaned_rows = [list(r) for r in rows]
        DataStore.get().set_portal(
            self._portal_key,
            self._cleaned_headers,
            self._cleaned_rows,
        )
        row_count = len(self._cleaned_rows)
        if self._selected_file:
            name = self._selected_file.replace("\\", "/").split("/")[-1]
            if name.startswith("database://"):
                self.file_label.setText(f"✓  DB  ·  {row_count:,} rows")
            else:
                self.file_label.setText(
                    f"✓  {name}  ·  {row_count:,} rows"
                )
        else:
            self.file_label.setText(f"✓  {row_count:,} rows loaded")
        self.file_label.setStyleSheet("color: #16A34A; font-size: 12px;")
        self._save_db_btn.setEnabled(True)
        self._refresh_stats_ui()
        self._update_dataset_action_buttons()

        DataStore.get().add_activity(
            f"{self._portal_key.upper()} dataset loaded — {row_count:,} records",
            icon="📤",
            color="#4F46E5",
        )

    def _push_dataset_to_database(self, headers: list, rows: list) -> bool:
        """Upsert headers/rows to the portal PostgreSQL table. Returns success."""
        self._pipeline_log.append(
            f"💾 Saving {self._portal_key.upper()} to PostgreSQL..."
        )
        try:
            with self._get_db_service() as db:
                result = db.push_data(self._portal_key, headers, rows)

                if result["success"]:
                    self._pipeline_log.append(
                        f"✅ Saved to {result['table']}: "
                        f"{result['inserted']}/{result['total']} rows"
                    )
                    if result.get("errors"):
                        self._pipeline_log.append(
                            f"⚠️ {len(result['errors'])} row errors"
                        )
                    stats = db.get_stats(self._portal_key)
                    self._pipeline_log.append(
                        f"📊 Total in {stats['table']}: {stats['total_records']}"
                    )
                    self._record_submission(len(rows), stats.get("total_records"))
                    return True

                self._pipeline_log.append(f"❌ {result['error']}")
                QMessageBox.critical(self, "Database Error", result["error"])
                return False
        except Exception as e:
            self._pipeline_log.append(f"❌ {e}")
            QMessageBox.critical(self, "Database Error", str(e))
            return False

    def _record_submission(self, rows_submitted: int, rows_in_table):
        """Log this save so Guidance sees who submitted what and when."""
        from services.submission_service import SubmissionService
        conn = DataStore.get().db_conn
        if conn is None:
            return
        src = self._selected_file or ""
        name = src.replace("\\", "/").split("/")[-1] if src else "edited dataset"
        ok, err = SubmissionService.record(
            conn, self._portal_key, name, rows_submitted, rows_in_table)
        if ok:
            from datetime import datetime
            self._last_updated = datetime.now()
            self._load_persisted_history()      # same format as after sign-in
            self._refresh_history_ui()
            self._persist_history()
        else:
            self._pipeline_log.append(f"⚠️ Submission not logged: {err}")

    def _submit_action_label(self) -> str:
        return "Submitted"

    def _on_view_dataset(self):
        data = self._get_loaded_dataset()
        if not data:
            # Nothing loaded on this computer: show what is saved.
            self._view_saved()
            return

        headers, rows = data
        PortalDatasetDialog(
            portal_title=self.config["title"],
            headers=headers,
            rows=rows,
            accent=self.config["accent"],
            readonly=True,
            parent=self,
        ).exec()

    def _get_db_service(self):
        # No connection params here — DatabaseService() falls back to
        # config.py, which loads everything from .env. Never hardcode
        # credentials in a UI page.
        return DatabaseService()

    def _save_to_database(self):
        data = self._get_loaded_dataset()
        if not data:
            QMessageBox.warning(self, "No Data", "Please upload a file first.")
            return

        headers, rows = data
        # Summary first: nothing is saved unless the person confirms.
        from ui.dialogs.submit_summary_dialog import SubmitSummaryDialog
        already = 0
        try:
            from services.submission_service import SubmissionService
            conn = DataStore.get().db_conn
            if conn is not None:
                already = SubmissionService.rows_in_term(conn, self._portal_key)
        except Exception:
            try:
                DataStore.get().db_conn.rollback()
            except Exception:
                pass
        src = self._selected_file or ""
        dlg = SubmitSummaryDialog(
            self._portal_key, self.config.get("office") or self.config["title"],
            src.replace("\\", "/").split("/")[-1], headers, rows,
            SystemConfig.term_label(), already, self.config["accent"], parent=self)
        if dlg.exec() != SubmitSummaryDialog.DialogCode.Accepted:
            return

        self._save_db_btn.setEnabled(False)
        try:
            if self._push_dataset_to_database(headers, rows):
                with self._get_db_service() as db:
                    stats = db.get_stats(self._portal_key)
                QMessageBox.information(
                    self, "Submitted Successfully",
                    f"✓  {stats.get('total_records', 0):,} students are saved for "
                    f"{SystemConfig.term_label()}.\n\n"
                    + ("Your data now shows in Data Submissions and will be "
                       "included in the merge." if self._portal_key == "guidance" else
                       "The Guidance Office can now include this data in the merge."),
                )
        finally:
            self._save_db_btn.setEnabled(True)

    def _on_clear_dataset(self):
        reply = QMessageBox.question(
            self,
            "Clear Dataset",
            "Are you sure you want to remove the uploaded dataset?\nThis action cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        store = DataStore.get()
        store.clear_portal(self._portal_key)
        store._notify(self._portal_key)

        self._selected_file = None
        self._cleaned_headers = None
        self._cleaned_rows = None
        self._last_updated = None

        self._upload_lbl.setText("Drag & drop a CSV or Excel file here")
        self._hint_lbl.setText(f"or browse for {self.config['file_hint']}")
        self.file_label.setText("No file selected")
        self.file_label.setStyleSheet("color: #6B7280; font-size: 12px;")

        self._refresh_stats_ui()
        self._save_db_btn.setEnabled(False)
        self._update_dataset_action_buttons()

        print(f"[{self._portal_key}] Dataset cleared")

    def _create_stat_tile(self, value, label, value_ref=None):
        """Create a stat tile. value_ref is a QLabel reference to update later."""
        tile = QFrame()
        tile.setObjectName("portalCard")
        layout = QVBoxLayout(tile)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)

        val = QLabel(str(value))
        val.setObjectName("portalStatValue")
        if value_ref is not None:
            # Allow external reference for dynamic updates
            pass

        lbl = QLabel(label)
        lbl.setObjectName("portalStatLabel")

        layout.addWidget(lbl)      # label on top, number below (as on the Dashboard)
        layout.addWidget(val)
        return tile, val

    # ── Drag and drop onto the page ──────────────────────────────
    # The upload box says "Drag & drop"; a dropped file goes through the
    # same checks as Browse Files (type, empty, ID column, model columns).

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls and urls[0].isLocalFile():
            event.acceptProposedAction()
            self._upload_csv(urls[0].toLocalFile())

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select data file", "",
            "CSV or Excel (*.csv *.xlsx *.xls);;CSV Files (*.csv);;"
            "Excel Files (*.xlsx *.xls)")
        if path:
            self._upload_csv(path)

    # ── Office upload (no cleaning) ──────────────────────────────

    @staticmethod
    def _read_csv(path: str) -> tuple[list, list]:
        """Read a CSV as text. Tries UTF-8 first, then Windows-1252 (Excel's
        default 'CSV' on Windows). Only fully empty lines are skipped, and
        short rows are padded so every row has one cell per column; no
        values are changed."""
        import csv
        last_err = None
        for enc in ("utf-8-sig", "cp1252"):
            try:
                with open(path, newline="", encoding=enc) as f:
                    reader = csv.reader(f)
                    headers = [h.strip() for h in next(reader, [])]
                    rows = []
                    for row in reader:
                        if not any(cell.strip() for cell in row):
                            continue
                        if len(row) < len(headers):
                            row = row + [""] * (len(headers) - len(row))
                        rows.append(row[:len(headers)] if headers else row)
                return headers, rows
            except UnicodeDecodeError as exc:
                last_err = exc
        raise ValueError(f"The file's text encoding could not be read ({last_err}).")

    @staticmethod
    def _read_excel(path: str) -> tuple[list, list]:
        """Read the first sheet of an Excel file as text, the same way as a
        CSV: blank cells stay blank and IDs keep their exact form. Only
        fully empty rows are skipped; no values are changed."""
        import pandas as pd
        try:
            df = pd.read_excel(path, dtype=str, keep_default_na=False)
        except ImportError as exc:
            raise ValueError(
                "This older .xls format needs an extra package that is not "
                "installed. Save the file as .xlsx or CSV and upload again."
            ) from exc
        headers = [str(c).strip() for c in df.columns]
        rows = [list(r) for r in df.astype(str).itertuples(index=False, name=None)
                if any(str(v).strip() for v in r)]
        return headers, rows

    def _upload_csv(self, path: str) -> None:
        """FR3: load the office's CSV or Excel file, check its columns, keep
        it ready to submit. The data is not cleaned or changed."""
        from services.database_service import check_upload_columns, active_model_features
        name = path.replace("\\", "/").split("/")[-1]
        # TC-09: only CSV and Excel files; say so before trying to read it.
        if not path.lower().endswith((".csv", ".xlsx", ".xls")):
            ext = ("." + name.rsplit(".", 1)[-1]) if "." in name else "no extension"
            QMessageBox.critical(
                self, "Unsupported File Type",
                f"{name} is not a CSV or Excel file ({ext}).\n\n"
                "Only CSV or Excel (.csv, .xlsx, .xls) files are accepted. "
                "Save the data in one of these formats and upload it again.")
            return
        try:
            if path.lower().endswith((".xlsx", ".xls")):
                headers, rows = self._read_excel(path)
            else:
                headers, rows = self._read_csv(path)
        except Exception as exc:
            QMessageBox.critical(self, "Could Not Read File", f"{name}\n\n{exc}")
            return
        if not headers or not rows:
            QMessageBox.warning(self, "Empty File",
                                f"{name} has no data rows to upload.")
            return

        check = check_upload_columns(self._portal_key, headers,
                                     active_model_features(DataStore.get().db_conn))
        if not check["has_id"]:
            QMessageBox.critical(
                self, "Required Column Missing",
                f"{name} has no student ID column "
                f"(expected \"{check['id_column']}\").\n\n"
                "Every row needs the student ID so the Guidance Office can "
                "match it with the other offices' data. Fix the file and "
                "upload it again.")
            return
        # TC-07: columns the active model needs from this office are named
        # here. The upload may still go ahead (the Guidance Admin decides at
        # prediction time); those students will show as incomplete.
        if check["missing_required"]:
            cols = "\n".join(f"  •  {c}" for c in check["missing_required"])
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Required Columns Missing")
            box.setText(f"{name} is missing column(s) the prediction model needs:")
            box.setInformativeText(
                f"{cols}\n\nStudents in this file cannot be scored until these "
                "columns are uploaded. Upload the file anyway?")
            box.setStandardButtons(QMessageBox.StandardButton.Yes
                                   | QMessageBox.StandardButton.No)
            box.setDefaultButton(QMessageBox.StandardButton.No)
            box.button(QMessageBox.StandardButton.Yes).setText("Upload anyway")
            box.button(QMessageBox.StandardButton.No).setText("Cancel")
            box.setStyleSheet("QLabel { color:#111827; } QMessageBox { background:#FFFFFF; }"
                              " QPushButton { color:#111827; padding:6px 14px; }")
            if box.exec() != QMessageBox.StandardButton.Yes:
                return

        self._cleaned_headers = headers
        self._cleaned_rows = rows
        self._selected_file = path
        DataStore.get().set_portal(self._portal_key, headers, rows)

        self.file_label.setText(
            f"✓  {name}  ·  {len(rows):,} row{'s' if len(rows) != 1 else ''} "
            "ready to submit")
        self.file_label.setStyleSheet("color: #16A34A; font-size: 12px;")
        self._add_history_entry(name, len(rows), level="success", action="Uploaded")
        self._save_db_btn.setEnabled(True)
        self._update_dataset_action_buttons()
        self._refresh_stats_ui()

    def _on_system_config_updated(self, key: str):
        """Update header labels when system config changes in Settings."""
        if key in ("system_config", "all"):
            if hasattr(self, "_ay_sub_lbl"):
                self._ay_sub_lbl.setText(
                    f"Academic Year {SystemConfig.academic_year()}"
                )
            if hasattr(self, "_sem_pill_lbl"):
                self._sem_pill_lbl.setText(
                    f"{SystemConfig.term_label()}  ▾"
                )

    def _apply_page_styles(self):
        accent = self.config["accent"]
        self.setStyleSheet(build_portal_upload_stylesheet(accent))



    # ── UI SETUP ────────────────────────────────────────────────

    def setup_ui(self):
        cfg = self.config

        self.main_layout = QVBoxLayout()
        self.main_layout.setContentsMargins(30, 30, 30, 30)
        self.main_layout.setSpacing(20)

        # =====================================
        # FIXED HEADER
        # =====================================

        self.fixed_header_container = QFrame()
        self.fixed_header_container.setObjectName("fixedHeaderContainer")
        fixed_header_layout = QVBoxLayout()
        fixed_header_layout.setContentsMargins(20, 20, 20, 20)
        fixed_header_layout.setSpacing(0)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(15)

        header_text_layout = QVBoxLayout()
        header_text_layout.setSpacing(5)

        header = BannerTitle(cfg["title"])
        header.setObjectName("header")

        self._ay_sub_lbl = QLabel(f"Academic Year {SystemConfig.academic_year()}")
        self._ay_sub_lbl.setObjectName("subHeader")

        header_text_layout.addWidget(header)
        header_text_layout.addWidget(self._ay_sub_lbl)

        header_layout.addLayout(header_text_layout)
        header_layout.addStretch()

        model_card = QFrame()
        model_card.setObjectName("portalModelCard")

        model_layout = QHBoxLayout()
        model_layout.setContentsMargins(20, 15, 20, 15)
        model_layout.setSpacing(12)

        model_status = QLabel("● Model Active")
        model_status.setObjectName("portalModelStatus")

        opacity_effect = QGraphicsOpacityEffect(model_status)
        model_status.setGraphicsEffect(opacity_effect)

        status_animation = QPropertyAnimation(opacity_effect, b"opacity")
        status_animation.setDuration(1200)
        status_animation.setStartValue(1.0)
        status_animation.setKeyValueAt(0.5, 0.3)
        status_animation.setEndValue(1.0)
        status_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        status_animation.setLoopCount(-1)
        status_animation.start()

        self._sem_pill_lbl = QLabel(f"{SystemConfig.term_label()}  ▾")
        self._sem_pill_lbl.setObjectName("portalSemesterPill")

        self._save_db_btn = QPushButton(
            "📤 Submit")
        self._save_db_btn.setObjectName("runButton")
        self._save_db_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_db_btn.clicked.connect(self._save_to_database)
        self._save_db_btn.setFixedWidth(130)
        self._save_db_btn.setEnabled(False)

        # The old "Model Active" badge was static text, so it is no longer shown.
        status_animation.stop()
        model_status.hide()
        model_layout.addWidget(self._sem_pill_lbl)
        model_layout.addWidget(self._save_db_btn)

        model_card.setLayout(model_layout)
        header_layout.addWidget(model_card)

        fixed_header_layout.addLayout(header_layout)
        self.fixed_header_container.setLayout(fixed_header_layout)
        self.main_layout.addWidget(self.fixed_header_container)




        # =====================================
        # OFFICE INFO
        # =====================================

        info_card = QFrame()
        info_card.setObjectName("portalCard")
        info_layout = QHBoxLayout(info_card)
        info_layout.setContentsMargins(24, 20, 24, 20)
        info_layout.setSpacing(16)

        info_left = QVBoxLayout()
        info_left.setSpacing(6)

        office = QLabel(cfg["office"])
        office.setObjectName("portalOfficeName")

        office_sub = QLabel(cfg["subtitle"])
        office_sub.setObjectName("portalOfficeDesc")

        office_desc = QLabel(cfg["description"])
        office_desc.setObjectName("portalOfficeDesc")
        office_desc.setWordWrap(True)

        info_left.addWidget(office)
        info_left.addWidget(office_sub)
        info_left.addWidget(office_desc)

        self._status_badge = QLabel("Pending")  # Will be updated dynamically
        self._status_badge.setObjectName("portalStatusBadge")
        self._status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        info_layout.addLayout(info_left, 1)
        info_layout.addWidget(self._status_badge, 0, Qt.AlignmentFlag.AlignTop)

        self.main_layout.addWidget(info_card)

        # =====================================
        # STATS ROW (DYNAMIC)
        # =====================================

        stats_row = QHBoxLayout()
        stats_row.setSpacing(16)

        # Records tile - store reference to value label for updates
        records_tile, self._records_tile_val = self._create_stat_tile("0 / 0", "Records Uploaded")
        stats_row.addWidget(records_tile, 1)
        
        # Completeness tile
        completeness_tile, self._completeness_tile_val = self._create_stat_tile("0%", "Completeness")
        stats_row.addWidget(completeness_tile, 1)
        
        # Status tile
        status_tile, self._status_tile_val = self._create_stat_tile("Pending", "Sync Status")
        stats_row.addWidget(status_tile, 1)

        self.main_layout.addLayout(stats_row)

        # Progress bar
        self._completeness_bar = QProgressBar()
        self._completeness_bar.setValue(0)
        self._completeness_bar.setTextVisible(False)
        self._completeness_bar.setFixedHeight(10)
        self._completeness_bar.setStyleSheet("""
            QProgressBar {
                background-color: #F3F4F8;
                border-radius: 5px;
                border: none;
            }
            QProgressBar::chunk {
                background-color: #D97706;
                border-radius: 5px;
            }
        """)

        self._status_note = QLabel("Upload pending")
        self._status_note.setStyleSheet("color: #6B7280; font-size: 12px;")

        self.main_layout.addWidget(self._completeness_bar)
        self.main_layout.addWidget(self._status_note)

        # =====================================
        # UPLOAD + FIELDS ROW
        # =====================================

        content_row = QHBoxLayout()
        content_row.setSpacing(20)

        # Upload zone
        upload_card = QFrame()
        upload_card.setObjectName("portalCard")
        upload_layout = QVBoxLayout(upload_card)
        upload_layout.setContentsMargins(24, 20, 24, 20)
        upload_layout.setSpacing(16)

        upload_title = CardHeader("UPLOAD DATA")
        upload_layout.addWidget(upload_title)

        upload_zone = QFrame()
        upload_zone.setObjectName("portalUploadZone")
        zone_layout = QVBoxLayout(upload_zone)
        zone_layout.setContentsMargins(32, 28, 32, 28)
        zone_layout.setSpacing(10)
        zone_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon = QLabel("📂")
        icon.setObjectName("portalUploadIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._upload_lbl = QLabel("Drag & drop a CSV or Excel file here")
        self._upload_lbl.setObjectName("portalUploadTitle")
        self._upload_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._hint_lbl = QLabel(f"or browse for {cfg['file_hint']}")
        self._hint_lbl.setObjectName("portalUploadHint")
        self._hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.file_label = QLabel("No file selected")
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_label.setStyleSheet("color: #6B7280; font-size: 12px;")

        zone_layout.addWidget(icon)
        zone_layout.addWidget(self._upload_lbl)
        zone_layout.addWidget(self._hint_lbl)
        zone_layout.addWidget(self.file_label)

        upload_layout.addWidget(upload_zone)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        browse_btn = QPushButton("Browse Files")
        browse_btn.setObjectName("portalBrowseBtn")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self._browse_file)

        self._view_dataset_btn = QPushButton("👁  View Dataset")
        self._view_dataset_btn.setObjectName("portalViewBtn")
        self._view_dataset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._view_dataset_btn.clicked.connect(self._on_view_dataset)
        self._view_dataset_btn.setEnabled(False)

        clear_btn = QPushButton("🗑  Clear Dataset")
        clear_btn.setObjectName("portalClearBtn")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._on_clear_dataset)

        btn_row.addWidget(browse_btn)
        btn_row.addWidget(self._view_dataset_btn)
        btn_row.addWidget(clear_btn)
        upload_layout.addLayout(btn_row)

        content_row.addWidget(upload_card, 1)

        self.main_layout.addLayout(content_row)

        # =====================================
        # ACTIVITY LOG (DB / upload actions)
        # =====================================

        pipeline_card = QFrame()
        pipeline_card.setObjectName("portalCard")
        pipeline_layout = QVBoxLayout(pipeline_card)
        pipeline_layout.setContentsMargins(24, 20, 24, 20)
        pipeline_layout.setSpacing(12)

        pipeline_title = CardHeader("ACTIVITY LOG")
        pipeline_layout.addWidget(pipeline_title)

        self._pipeline_log = QTextEdit()
        self._pipeline_log.setReadOnly(True)
        self._pipeline_log.setPlaceholderText("Upload and database actions will appear here...")
        self._pipeline_log.setMaximumHeight(150)
        self._pipeline_log.setStyleSheet("""
            QTextEdit {
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px;
                color: #374151;
                font-family: 'Consolas', monospace;
                font-size: 12px;
                padding: 10px;
            }
        """)
        pipeline_layout.addWidget(self._pipeline_log)

        self.main_layout.addWidget(pipeline_card)

        # =====================================
        # UPLOAD HISTORY (DYNAMIC)
        # =====================================

        history_card = QFrame()
        history_card.setObjectName("portalCard")
        self._history_layout = QVBoxLayout(history_card)
        self._history_layout.setContentsMargins(24, 20, 24, 12)
        self._history_layout.setSpacing(0)

        history_title = CardHeader("UPLOAD HISTORY")
        self._history_layout.addWidget(history_title)
        self._history_layout.addSpacing(12)

        # Empty state initially
        empty_history = QLabel("No uploads yet")
        empty_history.setStyleSheet("color: #6B7280; font-size: 12px; padding: 20px;")
        self._history_layout.addWidget(empty_history)

        self.main_layout.addWidget(history_card)
        self.main_layout.addStretch()
        self.setLayout(self.main_layout)


class MisPortalPage(PortalUploadPage):
    def __init__(self):
        super().__init__("mis")


class SaoPortalPage(PortalUploadPage):
    def __init__(self):
        super().__init__("sao")


class GuidancePortalPage(PortalUploadPage):
    def __init__(self):
        super().__init__("guidance")


class RegistrarPortalPage(PortalUploadPage):
    def __init__(self):
        super().__init__("registrar")