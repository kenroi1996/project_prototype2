from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout, QDoubleSpinBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QPushButton,
)

from services.data_store import DataStore
from services.system_config import SystemConfig
from services.auth_service import AuthService
from workers.settings_workers import _ConfigLoader
from ui.helpers.settings_render import (
    _DEFAULT_INSTITUTION, _DEFAULT_AY,
    _section_title, _card, _field_label, _input, _combo,
    _primary_btn, _divider, _feedback,
)


class _SystemConfigTab(QWidget):
    def __init__(self):
        super().__init__()
        self._loader: _ConfigLoader | None = None
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(20)

        inst_card, inst_lo = _card()
        inst_lo.addWidget(_section_title("INSTITUTION"))
        inst_lo.addSpacing(4)

        grid = QGridLayout()
        grid.setSpacing(12)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)

        self._inst_name = _input("Institution name")
        self._inst_name.setText(_DEFAULT_INSTITUTION)
        self._def_ay = _combo(
            ["2022-2023", "2023-2024", "2024-2025", "2025-2026", "2026-2027"]
        )
        self._def_ay.setCurrentText(_DEFAULT_AY)
        self._def_sem = _combo(["1st Semester", "2nd Semester"])

        for col, (lbl, w) in enumerate([
            ("Institution Name",       self._inst_name),
            ("Default Academic Year",  self._def_ay),
            ("Default Semester",       self._def_sem),
        ]):
            cl = QVBoxLayout()
            cl.setSpacing(4)
            cl.addWidget(_field_label(lbl))
            cl.addWidget(w)
            grid.addLayout(cl, 0, col)

        inst_lo.addLayout(grid)
        self._inst_feedback = _feedback()
        inst_lo.addWidget(self._inst_feedback)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        save_inst_btn = _primary_btn("💾  Save")
        save_inst_btn.clicked.connect(self._save_institution)
        btn_row.addWidget(save_inst_btn)
        inst_lo.addLayout(btn_row)
        root.addWidget(inst_card)

        self._build_risk_card(root)

        ollama_card, ollama_lo = _card()
        ollama_lo.addWidget(_section_title("AI ADVISOR (OLLAMA)"))
        hint_ai = QLabel(
            "Configure the local Ollama server used for AI intervention "
            "recommendations. Ollama must be running on this machine. "
            "Default model: qwen3:4b"
        )
        hint_ai.setWordWrap(True)
        hint_ai.setStyleSheet(
            "color: rgba(255,255,255,0.40); font-size:11px; background:transparent;"
        )
        ollama_lo.addWidget(hint_ai)
        ollama_lo.addWidget(_divider())

        ai_grid = QGridLayout()
        ai_grid.setSpacing(12)
        ai_grid.setColumnStretch(0, 2)
        ai_grid.setColumnStretch(1, 1)

        self._ollama_url   = _input("http://localhost:11434")
        self._ollama_url.setText("http://localhost:11434")
        self._ollama_model = _input("e.g. qwen3:4b")
        self._ollama_model.setText("qwen3:4b")

        for col, (lbl, w) in enumerate([
            ("Ollama Server URL", self._ollama_url),
            ("Model Name",        self._ollama_model),
        ]):
            cl = QVBoxLayout()
            cl.setSpacing(4)
            cl.addWidget(_field_label(lbl))
            cl.addWidget(w)
            ai_grid.addLayout(cl, 0, col)

        ollama_lo.addLayout(ai_grid)
        self._ollama_feedback = _feedback()
        ollama_lo.addWidget(self._ollama_feedback)

        ai_btn_row = QHBoxLayout()
        ai_btn_row.setSpacing(10)
        test_ollama_btn = _primary_btn("⚡  Test Connection", color="#4f8cff")
        test_ollama_btn.clicked.connect(self._test_ollama)
        ai_btn_row.addWidget(test_ollama_btn)
        ai_btn_row.addStretch()
        save_ai_btn = _primary_btn("💾  Save")
        save_ai_btn.clicked.connect(self._save_ollama)
        ai_btn_row.addWidget(save_ai_btn)
        ollama_lo.addLayout(ai_btn_row)
        root.addWidget(ollama_card)
        root.addStretch()

        self._load_config()

    def _load_config(self):
        self._loader = _ConfigLoader()
        self._loader.finished.connect(self._on_config_loaded)
        self._loader.error.connect(lambda _: None)
        self._loader.finished.connect(self._loader.deleteLater)
        self._loader.error.connect(self._loader.deleteLater)
        self._loader.start()

    def _on_config_loaded(self, cfg: dict):
        if "institution_name"       in cfg: self._inst_name.setText(cfg["institution_name"])
        if "default_academic_year"  in cfg: self._def_ay.setCurrentText(cfg["default_academic_year"])
        if "default_semester"       in cfg:
            self._def_sem.setCurrentIndex(0 if cfg["default_semester"] == "1" else 1)
        # The loader also refreshes SystemConfig's cache; read the cutoffs
        # through it so old whole-percent values fall back to the defaults.
        for k in ("risk_high_threshold", "risk_moderate_threshold"):
            if k in cfg:
                SystemConfig.set_cache(k, cfg[k])
        self._high_spin.setValue(SystemConfig.risk_high_cutoff())
        self._mod_spin.setValue(SystemConfig.risk_moderate_cutoff())
        self._load_operating_points()
        if "ollama_url"             in cfg: self._ollama_url.setText(cfg["ollama_url"])
        if "ollama_model"           in cfg: self._ollama_model.setText(cfg["ollama_model"])

    def _upsert_config(self, key: str, value: str):
        conn = DataStore.get().db_conn
        user = AuthService.current_username() or "system"
        # Clear a failed transaction left on the shared connection by
        # another page's query, or this save would be refused.
        try:
            import psycopg2.extensions as ext
            if conn.get_transaction_status() == ext.TRANSACTION_STATUS_INERROR:
                conn.rollback()
        except Exception:
            pass
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO public.system_config (key, value, updated_at, updated_by)
                VALUES (%s, %s, NOW(), %s)
                ON CONFLICT (key) DO UPDATE
                    SET value=EXCLUDED.value,
                        updated_at=NOW(),
                        updated_by=EXCLUDED.updated_by
            """, (key, value, user))
        conn.commit()

    def _save_institution(self):
        name = self._inst_name.text().strip()
        if not name:
            self._set_inst_feedback("Institution name cannot be empty.", error=True)
            return
        ay  = self._def_ay.currentText()
        sem = "1" if self._def_sem.currentIndex() == 0 else "2"
        try:
            self._upsert_config("institution_name",      name)
            self._upsert_config("default_academic_year", ay)
            self._upsert_config("default_semester",      sem)
            SystemConfig.reload(DataStore.get().db_conn)
            self._set_inst_feedback("✓  Settings saved.", error=False)
        except Exception as e:
            self._set_inst_feedback(str(e), error=True)

    def _save_thresholds(self):
        if not AuthService.is_admin():
            self._set_thresh_feedback("Only the Guidance admin can change thresholds.", error=True)
            return
        high = round(self._high_spin.value(), 3)
        mod  = round(self._mod_spin.value(), 3)
        if not 0 < mod < high < 1:
            self._set_thresh_feedback(
                "Moderate Risk threshold must be below High Risk threshold.",
                error=True)
            return
        try:
            self._upsert_config("risk_high_threshold",     f"{high:.3f}")
            self._upsert_config("risk_moderate_threshold", f"{mod:.3f}")
            SystemConfig.set_cache("risk_high_threshold",     f"{high:.3f}")
            SystemConfig.set_cache("risk_moderate_threshold", f"{mod:.3f}")
            self._set_thresh_feedback(
                "✓  Thresholds saved. New predictions use them; existing "
                "results keep the levels they were given.", error=False)
            self._mark_rows()
        except Exception as e:
            try:
                DataStore.get().db_conn.rollback()
            except Exception:
                pass
            self._set_thresh_feedback(str(e), error=True)

    # ── Risk thresholds card ────────────────────────────────────────────

    def _build_risk_card(self, root):
        risk_card, risk_lo = _card()
        risk_lo.addWidget(_section_title("RISK THRESHOLDS"))
        hint = QLabel(
            "Students are placed in a risk level by their risk score from the "
            "active model (0 to 1). A score at or above the High threshold is "
            "High Risk; at or above the Moderate threshold, Moderate Risk; "
            "below it, Low Risk. Scores come from a class-weighted model, so "
            "they rank students and are not probabilities."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(
            "color: rgba(255,255,255,0.40); font-size:11px; background:transparent;")
        risk_lo.addWidget(hint)
        risk_lo.addWidget(_divider())

        grid = QGridLayout(); grid.setHorizontalSpacing(16); grid.setVerticalSpacing(4)
        self._high_spin = self._cutoff_spin("#ff5b5b")
        self._mod_spin = self._cutoff_spin("#f5b335")
        self._high_spin.setValue(SystemConfig.risk_high_cutoff())
        self._mod_spin.setValue(SystemConfig.risk_moderate_cutoff())
        self._high_spin.valueChanged.connect(self._mark_rows)
        self._mod_spin.valueChanged.connect(self._mark_rows)
        grid.addWidget(_field_label("High Risk at or above"), 0, 0)
        grid.addWidget(_field_label("Moderate Risk at or above"), 0, 1)
        grid.addWidget(self._high_spin, 1, 0)
        grid.addWidget(self._mod_spin, 1, 1)
        self._defaults_btn = _primary_btn("↺  Use model defaults", color="#4f8cff")
        self._defaults_btn.clicked.connect(self._use_model_defaults)
        grid.addWidget(self._defaults_btn, 1, 2)
        grid.setColumnStretch(3, 1)
        risk_lo.addLayout(grid)

        risk_lo.addSpacing(6)
        risk_lo.addWidget(_section_title("OPERATING POINTS OF THE ACTIVE MODEL"))
        self._op_note = QLabel("")
        self._op_note.setWordWrap(True)
        self._op_note.setStyleSheet(
            "color: rgba(255,255,255,0.40); font-size:11px; background:transparent;")
        risk_lo.addWidget(self._op_note)

        self._op_table = QTableWidget(0, 8)
        self._op_table.setHorizontalHeaderLabels([
            "Flags", "Threshold", "Recall", "Precision",
            "Test recall", "Test precision", "", ""])
        self._op_table.verticalHeader().setVisible(False)
        self._op_table.verticalHeader().setDefaultSectionSize(38)
        self._op_table.setShowGrid(False)
        self._op_table.setAlternatingRowColors(True)
        self._op_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._op_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        hh = self._op_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setStyleSheet("""
            QHeaderView { background-color: #1a1f35; border: none; }
            QHeaderView::section {
                background-color: #1a1f35; color: rgba(255,255,255,0.55);
                font-size: 11px; font-weight: bold; border: none;
                border-bottom: 1px solid rgba(255,255,255,0.08); padding: 8px 10px;
            }""")
        self._op_table.setStyleSheet("""
            QTableWidget {
                background: transparent; border: 1px solid rgba(255,255,255,0.08);
                border-radius: 10px; color: rgba(255,255,255,0.85); font-size: 12px;
                alternate-background-color: rgba(255,255,255,0.025);
            }""")
        risk_lo.addWidget(self._op_table)
        self._op_rows: list[dict] = []
        self._model_defaults: tuple[float, float] | None = None

        self._thresh_feedback = _feedback()
        risk_lo.addWidget(self._thresh_feedback)
        btn_row2 = QHBoxLayout()
        btn_row2.addStretch()
        save_thresh_btn = _primary_btn("💾  Save Thresholds", color="#f5b335")
        save_thresh_btn.clicked.connect(self._save_thresholds)
        btn_row2.addWidget(save_thresh_btn)
        risk_lo.addLayout(btn_row2)
        root.addWidget(risk_card)
        self._load_operating_points()

    @staticmethod
    def _cutoff_spin(color: str) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(0.001, 0.999)
        sp.setDecimals(3)
        sp.setSingleStep(0.001)
        sp.setFixedHeight(36)
        sp.setMinimumWidth(160)
        sp.setStyleSheet(f"""
            QDoubleSpinBox {{
                background: rgba(255,255,255,0.05); color: #e8eaf0;
                border: 1px solid {color}; border-radius: 8px;
                padding: 4px 10px; font-size: 14px; font-weight: bold;
            }}""")
        return sp

    def _load_operating_points(self):
        """Fill the table from the active model's threshold table, if any."""
        self._op_rows = []
        self._model_defaults = None
        conn = DataStore.get().db_conn
        act = None
        if conn is not None and AuthService.is_admin():
            try:
                from services import model_bundle
                act = model_bundle.active_version(conn)
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
        if act:
            m = act["meta"]
            self._op_rows = [r for r in (m.get("threshold_table") or [])
                             if isinstance(r, dict) and "threshold" in r]
            thr = m.get("thresholds") or {}
            if "high" in thr and "moderate" in thr:
                self._model_defaults = (float(thr["high"]), float(thr["moderate"]))
            self._op_note.setText(
                f"From {m.get('model_name', 'the active model')}. Recall is the share of "
                "non-completers a threshold catches; precision is the share of flagged "
                "students who did not complete. Columns without “Test” come from "
                "validation on 2019–2022; “Test” is the 2023 cohort. Use a row's "
                "buttons to set that cutoff.")
        else:
            self._op_note.setText(
                "No model is active. Register one in Model Administration to see how "
                "many students each threshold flags.")
        self._defaults_btn.setEnabled(self._model_defaults is not None)
        self._fill_op_table()

    def _fill_op_table(self):
        t = self._op_table
        for r in range(t.rowCount()):
            for c in (6, 7):
                w = t.cellWidget(r, c)
                if w is not None:
                    w.hide(); t.removeCellWidget(r, c)
        t.setRowCount(len(self._op_rows))
        t.setFixedHeight(40 + 38 * max(len(self._op_rows), 1))
        pct = lambda v: f"{float(v) * 100:.1f}%" if v is not None else "—"
        for i, row in enumerate(self._op_rows):
            flags = row.get("flag_%")
            cells = [
                f"Top {float(flags):.0f}%" if flags is not None else "—",
                f"{float(row['threshold']):.3f}",
                pct(row.get("recall")), pct(row.get("precision")),
                pct(row.get("test_recall")), pct(row.get("test_precision")),
            ]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setItem(i, c, it)
            for c, (label, color, target) in enumerate(
                    (("High", "#ff5b5b", "high"), ("Moderate", "#f5b335", "mod")), start=6):
                b = QPushButton(label)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {color};"
                    f" border: 1px solid {color}; border-radius: 6px; font-size: 11px;"
                    f" padding: 3px 8px; }}"
                    f"QPushButton:hover {{ background: rgba(255,255,255,0.06); }}")
                b.clicked.connect(lambda _, v=float(row["threshold"]), tg=target: self._set_from_row(tg, v))
                holder = QWidget(); hl = QHBoxLayout(holder)
                hl.setContentsMargins(6, 3, 6, 3); hl.addWidget(b)
                t.setCellWidget(i, c, holder)
        self._mark_rows()

    def _set_from_row(self, target: str, value: float):
        (self._high_spin if target == "high" else self._mod_spin).setValue(value)

    def _use_model_defaults(self):
        if self._model_defaults:
            self._high_spin.setValue(self._model_defaults[0])
            self._mod_spin.setValue(self._model_defaults[1])

    def _mark_rows(self, *_):
        """Colour the rows that match the current High and Moderate cutoffs."""
        t = getattr(self, "_op_table", None)
        if t is None:
            return
        hi, mod = round(self._high_spin.value(), 3), round(self._mod_spin.value(), 3)
        for i, row in enumerate(self._op_rows):
            v = round(float(row["threshold"]), 3)
            color = "#ff5b5b" if v == hi else "#f5b335" if v == mod else None
            for c in range(6):
                it = t.item(i, c)
                if it is None:
                    continue
                it.setForeground(QColor(color) if color else QColor(255, 255, 255, 215))
                f = it.font(); f.setBold(color is not None); it.setFont(f)

    def _save_ollama(self):
        url   = self._ollama_url.text().strip()
        model = self._ollama_model.text().strip()
        if not url:
            self._set_ollama_feedback("Ollama URL cannot be empty.", error=True)
            return
        if not model:
            self._set_ollama_feedback("Model name cannot be empty.", error=True)
            return
        try:
            self._upsert_config("ollama_url",   url)
            self._upsert_config("ollama_model", model)
            SystemConfig.reload(DataStore.get().db_conn)
            self._set_ollama_feedback("✓  Ollama settings saved.", error=False)
        except Exception as e:
            self._set_ollama_feedback(str(e), error=True)

    def _test_ollama(self):
        url   = self._ollama_url.text().strip()
        model = self._ollama_model.text().strip()
        self._set_ollama_feedback("Testing connection…", error=False)
        try:
            import requests
            resp = requests.post(
                f"{url}/api/generate",
                json={"model": model, "prompt": "Say OK", "stream": False},
                timeout=10,
            )
            if resp.status_code == 200:
                self._set_ollama_feedback(
                    f"✓  Connected — {model} responded.", error=False)
            else:
                self._set_ollama_feedback(
                    f"⚠ HTTP {resp.status_code}: {resp.text[:80]}", error=True)
        except Exception as e:
            self._set_ollama_feedback(f"⚠ {e}", error=True)

    def _set_ollama_feedback(self, text: str, error: bool = False):
        self._ollama_feedback.setText(text)
        self._ollama_feedback.setStyleSheet(
            f"color:{'#ff5b5b' if error else '#34d399'}; font-size:11px; background:transparent;")
        if not error:
            QTimer.singleShot(4000, lambda: self._ollama_feedback.setText(""))

    def _set_inst_feedback(self, text: str, error: bool = False):
        self._inst_feedback.setText(text)
        self._inst_feedback.setStyleSheet(
            f"color:{'#ff5b5b' if error else '#34d399'}; font-size:11px; background:transparent;")
        QTimer.singleShot(4000, lambda: self._inst_feedback.setText(""))

    def _set_thresh_feedback(self, text: str, error: bool = False):
        self._thresh_feedback.setText(text)
        self._thresh_feedback.setStyleSheet(
            f"color:{'#ff5b5b' if error else '#34d399'}; font-size:11px; background:transparent;")
        QTimer.singleShot(4000, lambda: self._thresh_feedback.setText(""))