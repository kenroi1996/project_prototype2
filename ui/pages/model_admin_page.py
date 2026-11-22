"""
Model Administration Page (Guidance admin only)
===============================================
Register the prediction model built in the study notebooks, see which
version is active, and switch between versions.

The model is never trained here. The admin picks a bundle file; the app
checks it, shows the result of every check, and registers it only if all
checks pass. Earlier versions are kept so past scores can be reproduced.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from services import model_bundle
from services.auth_service import AuthService
from services.data_store import DataStore

_OK, _BAD, _MUTED, _BLUE = "#34d399", "#f87171", "rgba(255,255,255,0.45)", "#4f8cff"


def _fmt_auc(v) -> str:
    return f"{v:.3f}" if isinstance(v, (int, float)) else "—"


def _when(ts) -> str:
    try:
        return ts.strftime("%b %d, %Y %I:%M %p")
    except Exception:
        return str(ts or "—")


# ── Check-result dialog ─────────────────────────────────────────────────────

class BundleCheckDialog(QDialog):
    """Shows every check for a chosen file; registers only if all pass."""
    REGISTER_ACTIVATE, REGISTER_ONLY = 1, 2

    def __init__(self, rep: model_bundle.BundleReport, has_active: bool, parent=None):
        super().__init__(parent)
        self.choice = 0
        self.setWindowTitle("Check Model Bundle")
        self.setMinimumWidth(620)
        self.setStyleSheet("QDialog { background-color:#0e1120; } "
                           "QLabel { background:transparent; }")
        lo = QVBoxLayout(self); lo.setContentsMargins(26, 22, 26, 20); lo.setSpacing(12)

        title = QLabel(rep.meta.get("file_name") or rep.path)
        title.setStyleSheet("color:#e8eaf0; font-size:15px; font-weight:bold;")
        lo.addWidget(title)
        verdict = QLabel("All checks passed. This bundle can be registered."
                         if rep.ok else
                         "This bundle cannot be registered. The active model is unchanged.")
        verdict.setWordWrap(True)
        verdict.setStyleSheet(f"color:{_OK if rep.ok else _BAD}; font-size:12px;")
        lo.addWidget(verdict)

        box = QFrame(); box.setStyleSheet(
            "QFrame { background:#13172a; border:1px solid rgba(255,255,255,0.10);"
            " border-radius:12px; }")
        grid = QGridLayout(box); grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(12); grid.setVerticalSpacing(8)
        for r, c in enumerate(rep.checks):
            mark = QLabel("✓" if c.ok else "✕")
            mark.setStyleSheet(f"color:{_OK if c.ok else _BAD}; font-size:14px;"
                               " font-weight:bold; border:none;")
            name = QLabel(c.label)
            name.setStyleSheet("color:#e8eaf0; font-size:12px; border:none;")
            det = QLabel(c.detail); det.setWordWrap(True)
            det.setStyleSheet(f"color:{_MUTED}; font-size:11px; border:none;")
            grid.addWidget(mark, r, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(name, r, 1, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(det, r, 2)
        grid.setColumnStretch(2, 1)
        lo.addWidget(box)

        if rep.ok:
            m = rep.meta
            facts = [
                ("Model", m["model_name"]),
                ("Inputs", ", ".join(m["feature_labels"])),
                ("Validation AUC", _fmt_auc(m["val_auc"])),
                ("Test AUC", _fmt_auc(m["test_auc"])),
                ("Trained on", m.get("training_cohorts") or "—"),
                ("Prediction moment", m.get("prediction_moment") or "—"),
                ("Note", m.get("score_note") or "—"),
                ("Thresholds", f"High ≥ {m['thresholds']['high']:.3f} · "
                               f"Moderate ≥ {m['thresholds']['moderate']:.3f}"),
            ]
            for k, v in facts:
                row = QLabel(f"<span style='color:{_MUTED}'>{k}:</span> "
                             f"<span style='color:#e8eaf0'>{v}</span>")
                row.setWordWrap(True); row.setStyleSheet("font-size:12px;")
                lo.addWidget(row)

        note = QLabel("Only register bundles saved from the study notebooks: "
                      "opening a model file runs the code inside it.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lo.addWidget(note)

        btns = QHBoxLayout(); btns.addStretch()
        cancel = QPushButton("Close" if not rep.ok else "Cancel")
        cancel.setObjectName("maGhostBtn"); cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        if rep.ok:
            only = QPushButton("Register only")
            only.setObjectName("maGhostBtn")
            only.setToolTip("Keep the current model active; switch later.")
            only.clicked.connect(lambda: self._pick(self.REGISTER_ONLY))
            act = QPushButton("Register and activate")
            act.setObjectName("maPrimaryBtn")
            act.clicked.connect(lambda: self._pick(self.REGISTER_ACTIVATE))
            btns.addWidget(only); btns.addWidget(act)
            if not has_active:
                only.setVisible(False)
        lo.addLayout(btns)
        self.setStyleSheet(self.styleSheet() + _BUTTON_QSS)

    def _pick(self, choice):
        self.choice = choice
        self.accept()


# ── The page ────────────────────────────────────────────────────────────────

class ModelAdminPage(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._versions: list[dict] = []
        self._loaded_once = False
        self._setup_ui()
        self.setStyleSheet(_PAGE_QSS + _BUTTON_QSS)

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24); root.setSpacing(18)

        header = QFrame(); header.setObjectName("maCard")
        hl = QHBoxLayout(header); hl.setContentsMargins(24, 18, 24, 18)
        t = QVBoxLayout(); t.setSpacing(4)
        title = QLabel("Model Administration"); title.setObjectName("maTitle")
        sub = QLabel("The prediction model is built in the study notebooks and "
                     "registered here. The app never trains a model.")
        sub.setObjectName("maSub"); sub.setWordWrap(True)
        t.addWidget(title); t.addWidget(sub)
        hl.addLayout(t, 1)
        self._reg_btn = QPushButton("＋  Register Model Bundle…")
        self._reg_btn.setObjectName("maPrimaryBtn")
        self._reg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reg_btn.setFixedHeight(36)
        self._reg_btn.clicked.connect(self._choose_file)
        hl.addWidget(self._reg_btn)
        root.addWidget(header)

        root.addWidget(self._section("ACTIVE MODEL"))
        self._active_card = QFrame(); self._active_card.setObjectName("maCard")
        self._active_lo = QVBoxLayout(self._active_card)
        self._active_lo.setContentsMargins(24, 18, 24, 18); self._active_lo.setSpacing(10)
        root.addWidget(self._active_card)

        root.addWidget(self._section("ALL VERSIONS"))
        self._table = QTableWidget(0, 7); self._table.setObjectName("maTable")
        self._table.setHorizontalHeaderLabels(
            ["Version", "Model", "Registered", "By", "Val. AUC", "Test AUC", "Status"])
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(44)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setStyleSheet(_HEADER_QSS)
        self._table.setMinimumHeight(260)
        frame = QFrame(); frame.setObjectName("maTableFrame")
        fl = QVBoxLayout(frame); fl.setContentsMargins(0, 0, 0, 0); fl.addWidget(self._table)
        root.addWidget(frame, 1)

        self._status = QLabel(""); self._status.setObjectName("maSub")
        root.addWidget(self._status)

    @staticmethod
    def _section(text):
        lbl = QLabel(text); lbl.setObjectName("maSection"); return lbl

    # ── data ──────────────────────────────────────────────────────────

    def showEvent(self, event):
        super().showEvent(event)
        if not self._loaded_once:
            self._loaded_once = True
            self.refresh()

    def refresh(self):
        conn = DataStore.get().db_conn
        if not AuthService.is_admin():
            self._status.setText("Only the Guidance admin can manage the model.")
            return
        if conn is None:
            self._status.setText("Not connected to the database.")
            return
        try:
            self._versions = model_bundle.list_versions(conn)
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            self._status.setText(f"Could not load model versions: {exc}")
            return
        self._fill_active()
        self._fill_table()

    def _clear_active(self):
        while self._active_lo.count():
            item = self._active_lo.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide(); w.setParent(None); w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            if it.widget() is not None:
                w = it.widget(); w.hide(); w.setParent(None); w.deleteLater()
            elif it.layout() is not None:
                self._clear_layout(it.layout())

    def _fill_active(self):
        self._clear_active()
        act = next((v for v in self._versions if v["is_active"] and not v["legacy"]), None)
        legacy_active = next((v for v in self._versions if v["is_active"] and v["legacy"]), None)
        if act is None:
            msg = QLabel("No model is registered yet." if not legacy_active else
                         "The active model is the old in-app random forest, which this "
                         "version no longer uses.")
            msg.setObjectName("maBig")
            hint = QLabel("Register the bundle saved from the study notebook. "
                          "Predictions use the active model only.")
            hint.setObjectName("maSub"); hint.setWordWrap(True)
            self._active_lo.addWidget(msg); self._active_lo.addWidget(hint)
            return
        m = act["meta"]
        top = QHBoxLayout()
        name = QLabel(f"{m.get('model_name', act['model_name'])}")
        name.setObjectName("maBig")
        pill = QLabel(f"● Active · Version {act['id']}"); pill.setObjectName("maPill")
        top.addWidget(name); top.addStretch(); top.addWidget(pill)
        self._active_lo.addLayout(top)

        stats = QHBoxLayout(); stats.setSpacing(12)
        thr = m.get("thresholds") or {}
        for value, label in (
            (_fmt_auc(m.get("val_auc")), "Validation AUC"),
            (_fmt_auc(m.get("test_auc")),
             "Test AUC" + (f" ({m['test_cohort']})" if m.get("test_cohort") else "")
             + (f" · 95% CI {m['test_ci95'][0]:.3f}–{m['test_ci95'][1]:.3f}"
                if m.get("test_ci95") and None not in m["test_ci95"] else "")),
            (f"{thr.get('high', 0):.3f}", "High risk at or above"),
            (f"{thr.get('moderate', 0):.3f}", "Moderate risk at or above"),
        ):
            tile = QFrame(); tile.setObjectName("maTile")
            tl = QVBoxLayout(tile); tl.setContentsMargins(14, 10, 14, 10); tl.setSpacing(2)
            v = QLabel(value); v.setObjectName("maTileVal")
            lab = QLabel(label); lab.setObjectName("maSub")
            tl.addWidget(v); tl.addWidget(lab)
            stats.addWidget(tile)
        self._active_lo.addLayout(stats)

        inputs = QLabel("Inputs:  " + "  ·  ".join(m.get("feature_labels") or m.get("features") or []))
        inputs.setObjectName("maText"); inputs.setWordWrap(True)
        meta = QLabel(f"Trained on {m.get('training_cohorts') or '—'}  ·  "
                      f"registered {_when(act['created_at'])} by {m.get('registered_by') or '—'}  ·  "
                      f"file {m.get('file_name') or '—'}")
        meta.setObjectName("maSub"); meta.setWordWrap(True)
        self._active_lo.addWidget(inputs); self._active_lo.addWidget(meta)

    def _fill_table(self):
        t = self._table
        # Remove old cell widgets right away so they never draw over new rows.
        for r in range(t.rowCount()):
            for c in range(t.columnCount()):
                w = t.cellWidget(r, c)
                if w is not None:
                    w.hide(); t.removeCellWidget(r, c)
        t.setRowCount(0)
        t.setRowCount(len(self._versions))
        for r, v in enumerate(self._versions):
            m = v["meta"]
            cells = [
                f"#{v['id']}",
                ("Random forest (old format)" if v["legacy"]
                 else m.get("model_name", v["model_name"])),
                _when(v["created_at"]),
                (m.get("registered_by") or "—") if not v["legacy"] else "In-app training",
                _fmt_auc(m.get("val_auc")) if not v["legacy"] else "—",
                _fmt_auc(m.get("test_auc")) if not v["legacy"] else "—",
            ]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if v["legacy"]:
                    it.setForeground(QColor(255, 255, 255, 90))
                t.setItem(r, c, it)
            if v["is_active"] and not v["legacy"]:
                lbl = QLabel("Active"); lbl.setStyleSheet(f"color:{_OK}; font-weight:bold;")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setCellWidget(r, 6, lbl)
            elif v["legacy"]:
                lbl = QLabel("Legacy · cannot be used")
                lbl.setStyleSheet("color: rgba(255,255,255,0.35);")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setCellWidget(r, 6, lbl)
            else:
                btn = QPushButton("Activate"); btn.setObjectName("maGhostBtn")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _, vid=v["id"]: self._activate(vid))
                holder = QWidget(); hl = QHBoxLayout(holder)
                hl.setContentsMargins(10, 4, 10, 4); hl.addWidget(btn)
                t.setCellWidget(r, 6, holder)
        n = sum(1 for v in self._versions if not v["legacy"])
        self._status.setText(f"{n} registered version(s)." if n else "")

    # ── actions ───────────────────────────────────────────────────────

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose model bundle", "",
            "Model bundle (*.joblib *.pkl);;All files (*)")
        if path:
            self.check_and_register(path)

    def check_and_register(self, path: str):
        rep = model_bundle.inspect_bundle(path)
        has_active = any(v["is_active"] and not v["legacy"] for v in self._versions)
        dlg = BundleCheckDialog(rep, has_active, parent=self)
        if not dlg.exec() or not rep.ok:
            return
        try:
            vid = model_bundle.register(
                DataStore.get().db_conn, rep,
                activate=(dlg.choice == BundleCheckDialog.REGISTER_ACTIVATE))
        except Exception as exc:
            QMessageBox.warning(self, "Not registered", str(exc))
            return
        from services import bundle_predictor
        bundle_predictor.refresh_store()
        self.refresh()
        self._status.setText(f"Registered as version {vid}.")

    def _activate(self, vid: int):
        reply = QMessageBox.question(
            self, "Activate model",
            f"Make version {vid} the active model?\n\n"
            "New predictions will use it. Earlier predictions keep the "
            "version that produced them.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            model_bundle.activate(DataStore.get().db_conn, vid)
        except Exception as exc:
            QMessageBox.warning(self, "Not activated", str(exc))
            return
        from services import bundle_predictor
        bundle_predictor.refresh_store()
        self.refresh()
        self._status.setText(f"Version {vid} is now active.")


_HEADER_QSS = """
    QHeaderView { background-color: #1a1f35; border: none; }
    QHeaderView::section {
        background-color: #1a1f35; color: rgba(255,255,255,0.55);
        font-size: 11px; font-weight: bold; border: none;
        border-bottom: 1px solid rgba(255,255,255,0.08); padding: 10px 12px;
    }
"""

_BUTTON_QSS = """
    QPushButton#maPrimaryBtn {
        background-color:#4f8cff; border:none; border-radius:8px; color:white;
        font-size:12px; font-weight:600; padding:8px 18px;
    }
    QPushButton#maPrimaryBtn:hover { background-color: rgba(79,140,255,0.85); }
    QPushButton#maGhostBtn {
        background-color: rgba(79,140,255,0.10); border:1px solid rgba(79,140,255,0.35);
        border-radius:8px; color:#4f8cff; font-size:12px; font-weight:600; padding:6px 14px;
    }
    QPushButton#maGhostBtn:hover { background-color: rgba(79,140,255,0.20); }
"""

_PAGE_QSS = """
    #maCard { background-color:#13172a; border:1px solid rgba(255,255,255,0.10); border-radius:16px; }
    #maTitle { color:#e8eaf0; font-size:18px; font-weight:bold; background:transparent; }
    #maBig { color:#e8eaf0; font-size:15px; font-weight:bold; background:transparent; }
    #maSub { color:rgba(255,255,255,0.45); font-size:12px; background:transparent; }
    #maText { color:rgba(255,255,255,0.80); font-size:12px; background:transparent; }
    #maSection { color:rgba(255,255,255,0.45); font-size:11px; font-weight:bold;
                 letter-spacing:1px; background:transparent; }
    #maPill { color:#34d399; background:rgba(52,211,153,0.10);
              border:1px solid rgba(52,211,153,0.30); border-radius:8px;
              padding:3px 10px; font-size:11px; font-weight:bold; }
    #maTile { background:rgba(255,255,255,0.04); border:1px solid rgba(255,255,255,0.08);
              border-radius:10px; }
    #maTileVal { color:#e8eaf0; font-size:18px; font-weight:bold; background:transparent; }
    #maTableFrame { background-color:#13172a; border:1px solid rgba(255,255,255,0.10);
                    border-radius:14px; }
    QTableWidget#maTable {
        background-color: transparent; border:none; color: rgba(255,255,255,0.85);
        font-size:12px; alternate-background-color: rgba(255,255,255,0.025);
        selection-background-color: rgba(79,140,255,0.15); selection-color: white;
    }
"""
