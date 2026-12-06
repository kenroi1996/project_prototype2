import copy

from ui.components.card_header import CardHeader
from PyQt6.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QFrame,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QScrollArea,
    QSplitter,
    QComboBox,
    QTextEdit,
    QProgressBar,
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QMessageBox,
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor

from services.preprocessing_service import (
    CleaningEngine,
    compute_issues,
    compute_quality_score,
    get_unique_column_values,
    filter_rows_by_values,
    save_dataset,
)


def _divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet("color: #9CA3AF;")
    return line


def _section_header(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("cleanSectionHeader")
    return lbl


def _tint(hex_color: str, alpha: float) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def _section_card(title: str, color: str, hint: str = ""):
    """A white card with a solid coloured title bar, so each section of the
    window has a clear boundary. Returns (card, body_layout, hint_label)."""
    card = QFrame()
    card.setObjectName("cleanSecCard")
    card.setStyleSheet(
        f"#cleanSecCard {{ background: #FFFFFF; border: 1px solid {_tint(color, 0.45)};"
        f" border-radius: 12px; }}"
    )
    outer = QVBoxLayout(card)
    outer.setContentsMargins(1, 1, 1, 1)
    outer.setSpacing(0)

    head = QFrame()
    head.setObjectName("cleanSecHead")
    head.setStyleSheet(
        f"#cleanSecHead {{ background: {color}; border: none;"
        f" border-top-left-radius: 11px; border-top-right-radius: 11px; }}"
    )
    hl = QHBoxLayout(head)
    hl.setContentsMargins(14, 9, 14, 9)
    t = QLabel(title)
    t.setStyleSheet("color: #FFFFFF; font-size: 12px; font-weight: 700;"
                    " letter-spacing: 0.6px; background: transparent;")
    hl.addWidget(t)
    hl.addStretch(1)
    hint_lbl = QLabel(hint)
    hint_lbl.setStyleSheet("color: rgba(255,255,255,0.85); font-size: 11px;"
                           " font-weight: 600; background: transparent;")
    hl.addWidget(hint_lbl)
    outer.addWidget(head)

    body_w = QFrame()
    body_w.setObjectName("cleanSecBody")
    body_w.setStyleSheet(
        f"#cleanSecBody {{ background: {_tint(color, 0.04)}; border: none;"
        f" border-bottom-left-radius: 11px; border-bottom-right-radius: 11px; }}"
    )
    body = QVBoxLayout(body_w)
    body.setContentsMargins(12, 12, 12, 12)
    body.setSpacing(8)
    outer.addWidget(body_w, 1)
    return card, body, hint_lbl


ISSUES_COLOR = "#DC2626"
FILTER_COLOR = "#4F46E5"
ACTIONS_COLOR = "#0D9488"
LOG_COLOR = "#7C3AED"
STATUS_COLOR = "#16A34A"


# =====================================
# CLEAN DATA WINDOW
# =====================================

class CleanDataWindow(QDialog):
    """
    Power Query-inspired preprocessing window.

    exec() returns QDialog.Accepted on "Continue".
    Read results via:
        window.cleaned_headers
        window.cleaned_rows

    Removed actions
    ----------------
    "Normalize Column" and "Encode Categorical" were removed from this
    manual, per-portal cleaning window. Both permanently mutate the saved
    portal dataset *before* merge and *before* the automated training
    pipeline's own scaling/encoding step runs on the full unified dataset.
    Manually normalizing a column here would cause the pipeline to
    double-scale it later (or, worse, PredictionEngine's SHAP formatting
    — which assumes raw ranges like (60, 100) for HS_GPA — would silently
    misinterpret an already-[0,1]-scaled value). Manually encoding a
    categorical column here uses plain insertion-order integer labels
    with no saved mapping, inconsistent across runs and disconnected from
    the pipeline's own saved LabelEncoders. Scaling and encoding belong
    exclusively to DataPipeline, once, downstream, on the full dataset.

    Added action
    -------------
    "Drop Rows — Missing Value" performs listwise deletion on a specific
    column, e.g. Final_Avg_GRD. This is the correct way to handle a
    missing TARGET value — imputing a missing grade would fabricate the
    ground truth the model learns from. Also useful for any column you
    consider required, where you'd rather remove the row than guess a
    value with mean/median/mode.
    """

    def __init__(self, headers: list, rows: list, config: dict, parent=None):
        super().__init__(parent)

        self._orig_headers = list(headers)
        self._orig_rows = [list(r) for r in rows]
        self._headers = list(headers)
        self._rows = [list(r) for r in rows]
        self._config = config
        self._accent = config.get("accent", "#4F46E5")
        self._steps: list = []
        self._drag_pos = None
        self._filtered_rows: list = []
        self._filter_active: bool = False
        self._issue_data: dict = {}
        self._filter_col_combo = None

        self.cleaned_headers: list = []
        self.cleaned_rows: list = []

        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        # Opens full-screen (see showEvent) so the panels are not squeezed;
        # Cancel / ✕ / Esc close it and return to the main window.
        self.setMinimumSize(1100, 700)
        self.resize(1280, 800)

        self._build_ui()
        self._apply_styles()
        self._refresh_all()

    # ------------------------------------------------------------------
    # Drag
    # ------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, "_fitted", False):
            return
        self._fitted = True
        # Fill the screen the main window is on, leaving the taskbar visible.
        parent = self.parentWidget()
        screen = (parent.screen() if parent is not None else None) or self.screen()
        if screen is not None:
            self.setGeometry(screen.availableGeometry())
        # Share the width: actions left, log right, the table gets the rest.
        w = max(self.width(), 1100)
        left, right = int(w * 0.24), int(w * 0.20)
        self._splitter.setSizes([left, w - left - right, right])

    def mousePressEvent(self, event):
        if getattr(self, "_fitted", False):
            return      # full-screen: nothing to drag
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        event.accept()

    # ------------------------------------------------------------------
    # UI BUILD
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        card = QFrame()
        card.setObjectName("cleanCard")
        root.addWidget(card)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        card_layout.addWidget(self._build_title_bar())
        card_layout.addWidget(_divider())
        card_layout.addWidget(self._build_quality_bar())
        card_layout.addWidget(_divider())

        # Main splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("cleanSplitter")
        splitter.setHandleWidth(1)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_center_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setSizes([300, 680, 280])
        self._splitter = splitter

        card_layout.addWidget(splitter, 1)
        card_layout.addWidget(_divider())
        card_layout.addWidget(self._build_footer())

    # ── Title bar ────────────────────────────────────────────────────

    def _build_title_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("cleanTitleBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(12)

        icon = QLabel("🧹")
        icon.setStyleSheet("font-size: 20px;")

        col = QVBoxLayout()
        col.setSpacing(2)

        title = QLabel("Clean Data Center")
        title.setObjectName("cleanTitle")

        office = self._config.get("office", "")
        sub = QLabel(
            f"{office}  ·  {len(self._orig_rows):,} rows  ·  "
            f"{len(self._orig_headers)} columns loaded"
        )
        sub.setObjectName("cleanSubtitle")

        col.addWidget(title)
        col.addWidget(sub)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("cleanCloseBtn")
        close_btn.setFixedSize(32, 32)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)

        layout.addWidget(icon)
        layout.addLayout(col, 1)
        layout.addWidget(close_btn)
        return bar

    # ── Quality bar (4 QFrame cards + progress) ──────────────────────

    def _build_quality_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("cleanQualityBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(24, 14, 24, 14)
        layout.setSpacing(12)

        # Quality cards container
        self._qcard_layout = QHBoxLayout()
        self._qcard_layout.setSpacing(10)
        layout.addLayout(self._qcard_layout, 1)

        # Data quality progress
        prog_col = QVBoxLayout()
        prog_col.setSpacing(4)

        prog_header = CardHeader("DATA QUALITY SCORE")
        self._quality_pct = QLabel("—%")
        self._quality_pct.setStyleSheet(
            "color:#FFFFFF; font-size:15px; font-weight:700; background:transparent;")
        prog_header.add_widget(self._quality_pct)

        self._quality_bar = QProgressBar()
        self._quality_bar.setObjectName("cleanQualityProgress")
        self._quality_bar.setFixedHeight(8)
        self._quality_bar.setTextVisible(False)
        self._quality_bar.setRange(0, 100)

        prog_col.addWidget(prog_header)
        prog_col.addWidget(self._quality_bar)

        prog_wrap = QWidget()
        prog_wrap.setFixedWidth(220)
        prog_wrap.setLayout(prog_col)
        layout.addWidget(prog_wrap)

        return bar

    # ── Left panel: Issues + Actions ─────────────────────────────────

    def _build_left_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("cleanLeftPanel")

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("cleanLeftScroll")

        inner = QWidget()
        inner.setObjectName("cleanLeftInner")
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(14, 14, 10, 14)
        inner_layout.setSpacing(14)

        # CREATE these FIRST before using them
        self._filter_frame = QFrame()
        self._filter_frame.setObjectName("cleanFilterFrame")
        filter_layout = QVBoxLayout(self._filter_frame)
        filter_layout.setContentsMargins(0, 0, 0, 0)
        filter_layout.setSpacing(6)

        self._issues_layout = QGridLayout()
        self._issues_layout.setSpacing(8)

        # ── ISSUES PANEL ─────────────────────────────────────────────
        issues_card, issues_body, _ = _section_card("ISSUES PANEL", ISSUES_COLOR)
        issues_body.addLayout(self._issues_layout)
        issues_body.addWidget(self._filter_frame)
        inner_layout.addWidget(issues_card)

        # ── VALUE FILTER ─────────────────────────────────────────────
        filter_card, fb, _ = _section_card("FILTER BY VALUE", FILTER_COLOR)

        filter_col_row = QHBoxLayout()
        filter_col_lbl = QLabel("Column")
        filter_col_lbl.setObjectName("cleanConfigLabel")
        self._filter_col_combo = QComboBox()
        self._filter_col_combo.setObjectName("cleanCombo")
        self._filter_col_combo.addItem("(select column)")
        for h in self._headers:
            self._filter_col_combo.addItem(h)
        self._filter_col_combo.currentTextChanged.connect(self._on_filter_col_changed)
        filter_col_row.addWidget(filter_col_lbl)
        filter_col_row.addWidget(self._filter_col_combo, 1)
        fb.addLayout(filter_col_row)

        filter_val_lbl = QLabel("Values")
        filter_val_lbl.setObjectName("cleanConfigLabel")
        fb.addWidget(filter_val_lbl)

        self._filter_val_list = QListWidget()
        self._filter_val_list.setObjectName("cleanFilterList")
        self._filter_val_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self._filter_val_list.setMinimumHeight(110)
        self._filter_val_list.setMaximumHeight(140)
        self._filter_val_list.setEnabled(False)
        fb.addWidget(self._filter_val_list)

        filter_select_row = QHBoxLayout()
        filter_select_row.setSpacing(8)
        select_all_btn = QPushButton("Select All")
        select_all_btn.setObjectName("cleanSmallBtn")
        select_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        select_all_btn.clicked.connect(self._act_select_all_values)
        deselect_all_btn = QPushButton("Clear All")
        deselect_all_btn.setObjectName("cleanSmallBtn")
        deselect_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        deselect_all_btn.clicked.connect(self._act_deselect_all_values)
        filter_select_row.addWidget(select_all_btn)
        filter_select_row.addWidget(deselect_all_btn)
        filter_select_row.addStretch()
        fb.addLayout(filter_select_row)

        filter_btn_row = QHBoxLayout()
        filter_btn_row.setSpacing(8)
        apply_filter_btn = QPushButton("Apply Filter")
        apply_filter_btn.setObjectName("cleanFilterApplyBtn")
        apply_filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_filter_btn.clicked.connect(self._act_apply_value_filter)
        clear_filter_btn = QPushButton("Clear")
        clear_filter_btn.setObjectName("cleanUndoBtn")
        clear_filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_filter_btn.clicked.connect(self._show_all_rows)
        filter_btn_row.addWidget(apply_filter_btn, 1)
        filter_btn_row.addWidget(clear_filter_btn, 1)
        fb.addLayout(filter_btn_row)
        inner_layout.addWidget(filter_card)

        # ── CLEANING ACTIONS ─────────────────────────────────────────
        actions_card, ab, _ = _section_card("CLEANING ACTIONS", ACTIONS_COLOR)

        # Target columns: a checklist, so one action can hit many columns
        tc_row = QHBoxLayout()
        col_lbl = QLabel("Target Columns")
        col_lbl.setObjectName("cleanConfigLabel")
        self._col_count_lbl = QLabel("0 selected")
        self._col_count_lbl.setObjectName("cleanColCount")
        tc_row.addWidget(col_lbl)
        tc_row.addStretch(1)
        tc_row.addWidget(self._col_count_lbl)
        ab.addLayout(tc_row)

        self._col_search = QLineEdit()
        self._col_search.setObjectName("cleanSearch")
        self._col_search.setPlaceholderText("Search columns…")
        self._col_search.setClearButtonEnabled(True)
        self._col_search.textChanged.connect(self._filter_col_list)
        ab.addWidget(self._col_search)

        self._col_list = QListWidget()
        self._col_list.setObjectName("cleanFilterList")
        self._col_list.setMinimumHeight(150)
        self._col_list.setMaximumHeight(190)
        self._box_toggled = False
        self._col_list.itemChanged.connect(self._on_col_item_changed)
        self._col_list.itemPressed.connect(
            lambda _it: setattr(self, "_box_toggled", False))
        self._col_list.itemClicked.connect(
            lambda it: QTimer.singleShot(0, lambda: self._toggle_col_item(it)))
        ab.addWidget(self._col_list)
        self._fill_col_list(set())

        tc_btns = QHBoxLayout()
        tc_btns.setSpacing(8)
        for text, checked in (("Select All", True), ("Clear All", False)):
            b = QPushButton(text)
            b.setObjectName("cleanSmallBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, v=checked: self._set_all_cols(v))
            tc_btns.addWidget(b)
        tc_btns.addStretch()
        ab.addLayout(tc_btns)

        # NOTE: "Normalize Column" and "Encode Categorical" were removed —
        # see the class docstring for why. "Drop Rows — Missing Value" was
        # added: the correct listwise-deletion action for a missing target
        # (e.g. Final_Avg_GRD) or any other column you consider required.
        groups = [
            ("Fill missing values", [
                ("Fill Missing — Mean", self._act_fill_mean),
                ("Fill Missing — Median", self._act_fill_median),
                ("Fill Missing — Mode", self._act_fill_mode),
                ("Fill Missing — None", self._act_fill_none),
            ]),
            ("Remove rows / columns", [
                ("Drop Rows — Missing Value", self._act_drop_missing_rows),
                ("Remove Duplicates", self._act_remove_dupes),
                ("Remove Empty Rows", self._act_remove_empty),
                ("Remove Outliers (3σ)", self._act_outliers),
                ("Drop Column", self._act_drop_col),
            ]),
        ]
        for group_title, actions in groups:
            g = QLabel(group_title.upper())
            g.setObjectName("cleanGroupLabel")
            ab.addWidget(g)
            for label, slot in actions:
                btn = QPushButton(label)
                btn.setObjectName("cleanActionBtn")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(slot)
                ab.addWidget(btn)

        hist_row = QHBoxLayout()
        hist_row.setSpacing(8)
        undo_btn = QPushButton("↩  Undo Last Step")
        undo_btn.setObjectName("cleanUndoBtn")
        undo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        undo_btn.clicked.connect(self._act_undo)
        reset_btn = QPushButton("↺  Reset All")
        reset_btn.setObjectName("cleanResetBtn")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.clicked.connect(self._act_reset)
        hist_row.addWidget(undo_btn, 1)
        hist_row.addWidget(reset_btn, 1)
        ab.addSpacing(4)
        ab.addLayout(hist_row)
        inner_layout.addWidget(actions_card)

        inner_layout.addStretch()
        scroll.setWidget(inner)

        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        return panel

    # ── Center panel: Dataset Preview ────────────────────────────────

    def _build_center_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("cleanCenterPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        # Dataset summary (QGridLayout)
        summary_card = QFrame()
        summary_card.setObjectName("cleanSummaryCard")
        self._summary_grid = QGridLayout(summary_card)
        self._summary_grid.setContentsMargins(16, 12, 16, 12)
        self._summary_grid.setHorizontalSpacing(32)
        self._summary_grid.setVerticalSpacing(6)
        layout.addWidget(summary_card)

        # Table label
        tbl_header_row = CardHeader("DATASET PREVIEW")
        self._row_count_lbl = QLabel("")
        self._row_count_lbl.setObjectName("cardHeaderHint")
        tbl_header_row.add_widget(self._row_count_lbl)
        layout.addWidget(tbl_header_row)

        # Table
        self._table = QTableWidget()
        self._table.setObjectName("cleanTable")
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setHighlightSections(True)
        self._table.setShowGrid(False)
        self._table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self._table, 1)

        return panel

    # ── Right panel: Cleaning Log ─────────────────────────────────────

    def _build_right_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("cleanRightPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 14, 14, 14)
        layout.setSpacing(14)

        log_card, lb, _ = _section_card("CLEANING LOG", LOG_COLOR)
        self._log = QTextEdit()
        self._log.setObjectName("cleanLog")
        self._log.setReadOnly(True)
        self._log.setPlaceholderText("Cleaning steps will appear here...")
        lb.addWidget(self._log, 1)
        layout.addWidget(log_card, 1)

        status_card, sb, _ = _section_card("STATUS", STATUS_COLOR)
        self._status_indicator = QLabel("● Ready")
        self._status_indicator.setObjectName("cleanStatusReady")
        sb.addWidget(self._status_indicator)
        self._step_count_lbl = QLabel("0 steps applied")
        self._step_count_lbl.setObjectName("cleanMutedLabel")
        sb.addWidget(self._step_count_lbl)
        layout.addWidget(status_card)

        layout.addSpacing(4)

        return panel

    # ── Footer ───────────────────────────────────────────────────────

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("cleanFooter")
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(24, 12, 24, 16)
        layout.setSpacing(10)

        self._footer_note = QLabel("")
        self._footer_note.setObjectName("cleanFooterNote")

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("cleanCancelBtn")
        cancel_btn.setToolTip("Close the Clean Data Center and go back to the main window")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton("Save Clean Dataset")
        save_btn.setObjectName("cleanSaveBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._act_save)

        continue_btn = QPushButton("✓  Continue")
        continue_btn.setObjectName("cleanApplyBtn")
        continue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        continue_btn.clicked.connect(self._act_apply)

        layout.addWidget(self._footer_note)
        layout.addStretch()
        layout.addWidget(cancel_btn)
        layout.addWidget(save_btn)
        layout.addWidget(continue_btn)
        return footer

    # ------------------------------------------------------------------
    # REFRESH HELPERS
    # ------------------------------------------------------------------

    def _refresh_all(self):
        self._refresh_issues()
        self._refresh_quality_bar()
        self._refresh_summary()
        self._refresh_table()
        self._refresh_footer_note()

    def _refresh_issues(self):
        # Clear issues grid
        while self._issues_layout.count():
            item = self._issues_layout.takeAt(0)
            if item.widget():
                item.widget().hide(); item.widget().deleteLater()

        # Clear filter buttons
        layout = self._filter_frame.layout()
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide(); item.widget().deleteLater()

        issues = compute_issues(self._headers, self._rows)

        # Store issue data for filtering
        self._issue_data = issues

        rows_data = [
            ("Missing Values", issues["missing"], issues.get("missing_rows", []),
             "#DC2626" if issues["missing"] else "#16A34A"),
            ("Duplicate Rows", issues["duplicates"], issues.get("dupes_rows", []),
             "#D97706" if issues["duplicates"] else "#16A34A"),
            ("Empty Rows", issues["empty_rows"], issues.get("empty_rows_indices", []),
             "#D97706" if issues["empty_rows"] else "#16A34A"),
        ]

        for i, (label, count, row_indices, color) in enumerate(rows_data):
            row_frame = QFrame()
            row_frame.setObjectName("cleanIssueRow")
            row_frame.setStyleSheet(
                f"#cleanIssueRow {{ background: {_tint(color, 0.07)};"
                f" border: 1px solid {_tint(color, 0.35)};"
                f" border-left: 4px solid {color}; border-radius: 8px; }}"
            )
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(10, 6, 8, 6)
            rl.setSpacing(8)

            dot = QLabel("●")
            dot.setFixedWidth(14)
            dot.setStyleSheet(f"color: {color}; font-size: 10px; background: transparent;")

            lbl = QLabel(label)
            lbl.setObjectName("cleanIssueLabel")

            val = QLabel(str(count))
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val.setStyleSheet(
                f"color: {color}; font-size: 13px; font-weight: bold; background: transparent;"
            )

            # VIEW button
            view_btn = QPushButton("View")
            view_btn.setObjectName("cleanViewBtn")
            view_btn.setFixedWidth(50)
            view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            view_btn.setEnabled(count > 0)
            view_btn.clicked.connect(
                lambda checked, indices=row_indices, name=label: self._show_filtered_rows(indices, name)
            )

            rl.addWidget(dot)
            rl.addWidget(lbl, 1)
            rl.addWidget(val)
            rl.addWidget(view_btn)
            self._issues_layout.addWidget(row_frame, i, 0)

        # Add "Show All" filter button
        show_all_btn = QPushButton("↺  Show All Rows")
        show_all_btn.setObjectName("cleanShowAllBtn")
        show_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        show_all_btn.clicked.connect(self._show_all_rows)
        self._filter_frame.layout().addWidget(show_all_btn)

        self._issues_layout.setColumnStretch(0, 1)

    def _show_filtered_rows(self, row_indices: list, filter_name: str):
        """Temporarily preview specific rows without adding a pipeline step."""
        if not row_indices:
            return

        # This is a VIEW-only filter (preview), not a data transformation
        self._filtered_rows = row_indices
        self._filter_active = True

        self._row_count_lbl.setText(
            f"Showing {len(row_indices)} filtered rows · {filter_name}"
        )

        self._refresh_table()
        self._refresh_log(f"Preview: {filter_name} ({len(row_indices)} rows)", "info")

    def _show_all_rows(self):
        """Remove all filter_by_values steps and restore full dataset view."""
        # Remove all filter steps from the pipeline
        filter_steps = [s for s in self._steps if s["op"] == "filter_by_values"]
        for step in filter_steps:
            self._steps.remove(step)

        # Re-run pipeline without filters
        self._headers, self._rows = CleaningEngine.apply(
            self._orig_headers, self._orig_rows, self._steps
        )

        self._filtered_rows = []
        self._filter_active = False
        self._refresh_all()
        self._refresh_log("Cleared all filters — showing all rows", "info")

    def _on_filter_col_changed(self, col_name: str):
        """Populate value checklist when filter column changes."""
        self._filter_val_list.clear()

        if not col_name or col_name == "(select column)":
            self._filter_val_list.setEnabled(False)
            return

        if col_name not in self._headers:
            self._filter_val_list.setEnabled(False)
            return

        sorted_vals = get_unique_column_values(self._rows, self._headers, col_name)

        for val in sorted_vals:
            item = QListWidgetItem(val)
            item.setCheckState(Qt.CheckState.Unchecked)
            self._filter_val_list.addItem(item)

        self._filter_val_list.setEnabled(True)

    def _act_select_all_values(self):
        """Check all items in the filter value list."""
        for i in range(self._filter_val_list.count()):
            item = self._filter_val_list.item(i)
            item.setCheckState(Qt.CheckState.Checked)

    def _act_deselect_all_values(self):
        """Uncheck all items in the filter value list."""
        for i in range(self._filter_val_list.count()):
            item = self._filter_val_list.item(i)
            item.setCheckState(Qt.CheckState.Unchecked)

    def _act_apply_value_filter(self):
        """Filter rows where selected column matches any checked value — adds as a pipeline step."""
        col_name = self._filter_col_combo.currentText()

        if col_name == "(select column)":
            self._toast("Select a column to filter.")
            return

        if col_name not in self._headers:
            return

        # Collect checked values
        selected_values = set()
        for i in range(self._filter_val_list.count()):
            item = self._filter_val_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                selected_values.add(item.text())

        if not selected_values:
            self._toast("Select at least one value to filter.")
            return

        # Add as a pipeline step so it stacks with other filters/cleaning actions
        val_summary = ", ".join(sorted(selected_values)[:3])
        if len(selected_values) > 3:
            val_summary += f" (+{len(selected_values) - 3} more)"

        self._run_step({
            "op": "filter_by_values",
            "params": {
                "col": col_name,
                "values": list(selected_values),
            },
            "label": f"Filter {col_name} ∈ [{val_summary}]",
        })

        # Clear the filter UI selections after applying
        self._filter_val_list.clear()
        self._filter_col_combo.setCurrentIndex(0)
        self._on_filter_col_changed("(select column)")
    
    def _refresh_quality_bar(self):
        score = compute_quality_score(self._headers, self._rows)

        self._quality_bar.setValue(score)
        self._quality_pct.setText(f"{score}%")

        color = "#16A34A" if score >= 85 else "#D97706" if score >= 60 else "#DC2626"
        self._quality_bar.setStyleSheet(f"""
            QProgressBar {{
                background-color: #E2E5EF;
                border-radius: 4px;
                border: none;
            }}
            QProgressBar::chunk {{
                background-color: {color};
                border-radius: 4px;
            }}
        """)
        # on the blue header bar: always white (the bar below carries the colour)
        self._quality_pct.setStyleSheet(
            "color: #FFFFFF; font-size: 15px; font-weight: bold; background: transparent;"
        )

        # Refresh quality cards
        while self._qcard_layout.count():
            item = self._qcard_layout.takeAt(0)
            if item.widget():
                item.widget().hide(); item.widget().deleteLater()

        issues = compute_issues(self._headers, self._rows)
        removed = len(self._orig_rows) - len(self._rows)

        for value, label, color in [
            (f"{len(self._rows):,}", "Rows", self._accent),
            (str(len(self._headers)), "Columns", self._accent),
            (str(issues["missing"]), "Missing Values",
             "#DC2626" if issues["missing"] else "#16A34A"),
            (str(issues["duplicates"]), "Duplicates",
             "#D97706" if issues["duplicates"] else "#16A34A"),
            (f"-{removed}", "Rows Removed",
             "#D97706" if removed else "#16A34A"),
        ]:
            self._qcard_layout.addWidget(self._quality_card(value, label, color))

    def _refresh_summary(self):
        while self._summary_grid.count():
            item = self._summary_grid.takeAt(0)
            if item.widget():
                item.widget().hide(); item.widget().deleteLater()

        data = [
            ("Original Rows", f"{len(self._orig_rows):,}"),
            ("Current Rows", f"{len(self._rows):,}"),
            ("Columns", str(len(self._headers))),
            ("Steps Applied", str(len(self._steps))),
        ]

        for col, (label, value) in enumerate(data):
            lbl = QLabel(label)
            lbl.setObjectName("cleanSummaryLabel")
            val = QLabel(value)
            val.setObjectName("cleanSummaryValue")
            self._summary_grid.addWidget(lbl, 0, col)
            self._summary_grid.addWidget(val, 1, col)

    def _refresh_table(self):
        self._table.clear()

        if not self._headers:
            return

        # Priority: preview filter (issue view buttons) > pipeline-filtered data
        if self._filter_active and self._filtered_rows:
            display_rows = [(i, self._rows[i]) for i in self._filtered_rows if i < len(self._rows)]
            count_text = f"Showing {len(display_rows)} filtered rows (preview)"
        else:
            display_rows = list(enumerate(self._rows))
            count_text = f"Showing {len(self._rows):,} rows · {len(self._headers)} columns"

        # ── THIS WAS MISSING ──
        self._table.setColumnCount(len(self._headers))
        self._table.setRowCount(len(display_rows))
        self._table.setHorizontalHeaderLabels(self._headers)

        for new_i, (orig_i, row) in enumerate(display_rows):
            for col_i in range(len(self._headers)):
                cell = row[col_i] if col_i < len(row) else ""
                value = cell.strip()
                is_empty = value == ""

                item = QTableWidgetItem("—" if is_empty else value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                if is_empty:
                    item.setForeground(QColor("#DC2626"))

                if self._filter_active:
                    item.setToolTip(f"Original row: {orig_i + 1}")

                self._table.setItem(new_i, col_i, item)

        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setStretchLastSection(True)

        self._row_count_lbl.setText(count_text)

    def _refresh_log(self, message: str, level: str = "info"):
        colors = {"info": "#374151", "success": "#16A34A", "warning": "#D97706", "error": "#DC2626"}
        color = colors.get(level, "#374151")
        step_n = len(self._steps)
        self._log.append(
            f'<span style="color:#9CA3AF; font-size:11px;">'
            f'[{step_n:02d}]</span> '
            f'<span style="color:{color};">{message}</span>'
        )

    def _refresh_status(self, text: str, level: str = "ready"):
        styles = {
            "ready": ("● Ready", "#16A34A"),
            "working": ("● Working", "#D97706"),
            "done": ("● Done", "#4F46E5"),
            "error": ("● Error", "#DC2626"),
        }
        label, color = styles.get(level, styles["ready"])
        self._status_indicator.setText(f"{label}  {text}" if text else label)
        self._status_indicator.setStyleSheet(
            f"color: {color}; font-size: 13px; font-weight: 600; background: transparent;"
        )
        self._step_count_lbl.setText(f"{len(self._steps)} step(s) applied")

    def _refresh_footer_note(self):
        removed = len(self._orig_rows) - len(self._rows)
        self._footer_note.setText(
            f"{len(self._rows):,} rows  ·  {len(self._headers)} columns  ·  "
            f"-{removed} rows from original  ·  {len(self._steps)} step(s)"
        )

    # ── Target-column checklist ─────────────────────────────────────

    def _fill_col_list(self, checked: set):
        self._col_list.blockSignals(True)
        self._col_list.clear()
        for h in self._headers:
            item = QListWidgetItem(h)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if h in checked
                               else Qt.CheckState.Unchecked)
            self._col_list.addItem(item)
        self._col_list.blockSignals(False)
        self._filter_col_list(self._col_search.text())
        self._update_col_count()

    def _on_col_item_changed(self, _item):
        self._box_toggled = True
        self._update_col_count()

    def _toggle_col_item(self, item):
        # Clicking anywhere on the row (not only the box) toggles it.
        # If the click landed on the box itself, Qt has already toggled it.
        if self._box_toggled:
            self._box_toggled = False
            return
        item.setCheckState(Qt.CheckState.Unchecked
                           if item.checkState() == Qt.CheckState.Checked
                           else Qt.CheckState.Checked)
        self._box_toggled = False

    def _filter_col_list(self, text: str):
        t = (text or "").strip().lower()
        for i in range(self._col_list.count()):
            it = self._col_list.item(i)
            it.setHidden(bool(t) and t not in it.text().lower())

    def _set_all_cols(self, checked: bool):
        """Select/clear all columns currently visible (respects the search)."""
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self._col_list.blockSignals(True)
        for i in range(self._col_list.count()):
            it = self._col_list.item(i)
            if not it.isHidden():
                it.setCheckState(state)
        self._col_list.blockSignals(False)
        self._update_col_count()

    def _selected_cols(self) -> list:
        return [self._col_list.item(i).text()
                for i in range(self._col_list.count())
                if self._col_list.item(i).checkState() == Qt.CheckState.Checked]

    def _update_col_count(self):
        n = len(self._selected_cols())
        self._col_count_lbl.setText(f"{n} selected")

    def _refresh_col_combo(self):
        self._fill_col_list(set(self._selected_cols()) & set(self._headers))

        if self._filter_col_combo is not None:
            filter_current = self._filter_col_combo.currentText()
            self._filter_col_combo.clear()
            self._filter_col_combo.addItem("(select column)")
            for h in self._headers:
                self._filter_col_combo.addItem(h)
            f_idx = self._filter_col_combo.findText(filter_current)
            if f_idx >= 0:
                self._filter_col_combo.setCurrentIndex(f_idx)
            else:
                self._on_filter_col_changed("(select column)")

    @staticmethod
    def _quality_card(value: str, label: str, color: str) -> QFrame:
        card = QFrame()
        card.setObjectName("cleanQCard")
        card.setStyleSheet(
            f"#cleanQCard {{ background: {_tint(color, 0.06)};"
            f" border: 1px solid {_tint(color, 0.35)};"
            f" border-left: 4px solid {color}; border-radius: 10px; }}"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(2)

        val = QLabel(value)
        val.setStyleSheet(
            f"color: {color}; font-size: 16px; font-weight: bold; background: transparent;"
        )
        lbl = QLabel(label)
        lbl.setStyleSheet(
            "color: #374151; font-size: 11px; font-weight: 600; background: transparent;"
        )
        layout.addWidget(val)
        layout.addWidget(lbl)
        return card

    # ------------------------------------------------------------------
    # STEP RUNNER
    # ------------------------------------------------------------------

    def _run_step(self, step: dict):
        self._steps.append(step)
        self._headers, self._rows = CleaningEngine.apply(
            self._orig_headers, self._orig_rows, self._steps
        )
        self._refresh_log(step["label"], "success")
        self._refresh_status(step["label"], "done")
        self._refresh_all()
        self._refresh_col_combo()

    @staticmethod
    def _cols_label(cols: list) -> str:
        if len(cols) <= 3:
            return ", ".join(cols)
        return f"{', '.join(cols[:3])} +{len(cols) - 3} more"

    def _col_step(self, op: str, title: str):
        cols = self._selected_cols()
        if not cols:
            self._toast("Tick at least one target column first.")
            return
        self._run_step({"op": op, "params": {"cols": cols},
                        "label": f"{title} → {self._cols_label(cols)}"})

    # ------------------------------------------------------------------
    # ACTION SLOTS
    # ------------------------------------------------------------------

    def _act_fill_mean(self):
        self._col_step("fill_missing_mean", "Fill Missing (Mean)")

    def _act_fill_median(self):
        self._col_step("fill_missing_median", "Fill Missing (Median)")

    def _act_fill_mode(self):
        self._col_step("fill_missing_mode", "Fill Missing (Mode)")

    def _act_fill_none(self):
        self._col_step("fill_missing_none", "Fill Missing (None)")

    def _act_drop_missing_rows(self):
        self._col_step("drop_rows_missing", "Drop Rows — Missing")

    def _act_remove_dupes(self):
        self._run_step({"op": "remove_duplicates", "params": {},
                        "label": "Remove Duplicates"})

    def _act_remove_empty(self):
        self._run_step({"op": "remove_empty_rows", "params": {},
                        "label": "Remove Empty Rows"})

    def _act_outliers(self):
        self._col_step("remove_outliers", "Remove Outliers (3σ)")

    def _act_drop_col(self):
        cols = self._selected_cols()
        if not cols:
            self._toast("Tick the columns you want to drop first.")
            return
        if len(cols) >= len(self._headers):
            self._toast("You can't drop every column — leave at least one.")
            return
        if len(cols) > 1:
            shown = "\n".join(f"• {c}" for c in cols[:12])
            if len(cols) > 12:
                shown += f"\n… and {len(cols) - 12} more"
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("Drop Columns")
            box.setText(f"Drop these {len(cols)} columns?")
            box.setInformativeText(shown + "\n\nYou can bring them back with Undo Last Step.")
            box.setStandardButtons(QMessageBox.StandardButton.Yes
                                   | QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(QMessageBox.StandardButton.Yes)
            box.setStyleSheet("QLabel { color: #111827; } QMessageBox { background: #FFFFFF; }"
                              " QPushButton { color: #111827; padding: 6px 16px; }")
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
        label = "Drop Column" if len(cols) == 1 else f"Drop {len(cols)} Columns"
        self._run_step({"op": "drop_column", "params": {"cols": cols},
                        "label": f"{label} → {self._cols_label(cols)}"})

    def _act_undo(self):
        if not self._steps:
            return
        removed_step = self._steps.pop()
        self._headers, self._rows = CleaningEngine.apply(
            self._orig_headers, self._orig_rows, self._steps
        )
        self._refresh_log(f"Undone: {removed_step['label']}", "warning")
        self._refresh_status("Undo applied", "working")
        self._refresh_all()
        self._refresh_col_combo()

    def _act_reset(self):
        self._steps = []
        self._headers = list(self._orig_headers)
        self._rows = [list(r) for r in self._orig_rows]
        self._log.clear()
        self._refresh_log("All steps reset.", "warning")
        self._refresh_status("Reset", "ready")
        self._refresh_all()
        self._refresh_col_combo()

    def _act_save(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Clean Dataset", "cleaned_dataset.csv",
            "CSV Files (*.csv);;All Files (*)",
        )
        if not path:
            return
        try:
            save_dataset(path, self._headers, self._rows)
            self._toast(f"Saved: {path.replace(chr(92), '/').split('/')[-1]}")
            self._refresh_log("Dataset saved.", "success")
        except Exception as e:
            self._toast(f"Save failed: {e}")

    def _act_apply(self):
        self.cleaned_headers = list(self._headers)
        self.cleaned_rows = [list(r) for r in self._rows]
        self.accept()

    # ------------------------------------------------------------------
    # TOAST
    # ------------------------------------------------------------------

    def _toast(self, message: str):
        self._footer_note.setText(f"ℹ  {message}")
        QTimer.singleShot(3000, lambda: self._refresh_footer_note()
                          if not self.isHidden() else None)

    # ------------------------------------------------------------------
    # STYLES
    # ------------------------------------------------------------------

    def _apply_styles(self):
        accent = self._accent
        self.setStyleSheet(f"""
            * {{ font-family: 'Segoe UI'; color: #111827; }}

            #cleanCard {{
                background-color: #FFFFFF;
                border: none;
                border-radius: 0px;
            }}
            #cleanTitleBar, #cleanQualityBar, #cleanFooter {{
                background: transparent;
            }}
            #cleanTitle {{
                color: #374151;
                font-size: 16px;
                font-weight: bold;
                background: transparent;
            }}
            #cleanSubtitle {{
                color: #6B7280;
                font-size: 12px;
                background: transparent;
            }}
            #cleanCloseBtn {{
                background: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px;
                color: #4B5563;
                font-size: 13px;
                padding: 0;
            }}
            #cleanCloseBtn:hover {{
                background: #F3F4F8;
                color: #111827;
            }}

            /* Quality bar */
            #cleanQualityBar {{
                background: #FFFFFF;
                border-bottom: 1px solid #E5E7EF;
            }}

            #cleanQualityLabel {{
                color: #6B7280;
                font-size: 10px;
                font-weight: bold;
                letter-spacing: 1px;
                background: transparent;
            }}

            /* Splitter */
            #cleanSplitter::handle {{
                background: #D7DBE8;
                width: 1px;
            }}

            /* Left panel */
            #cleanLeftPanel {{
                background: #F4F5FA;
                border: none;
            }}
            #cleanLeftScroll, #cleanLeftInner {{
                background: transparent;
                border: none;
            }}
            #cleanSectionHeader {{
                color: #6B7280;
                font-size: 10px;
                font-weight: bold;
                letter-spacing: 1.2px;
                background: transparent;
            }}

            /* Issues card */
            #cleanIssuesCard {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 10px;
            }}
            #cleanIssueLabel {{
                color: #374151;
                font-size: 12px;
                background: transparent;
            }}

            /* Config */
            #cleanConfigLabel {{
                color: #374151;
                font-size: 11px;
                font-weight: 600;
                background: transparent;
                min-width: 90px;
            }}
            #cleanColCount {{
                color: #FFFFFF;
                background: #0D9488;
                border-radius: 9px;
                font-size: 10px;
                font-weight: 700;
                padding: 2px 9px;
            }}
            #cleanSearch {{
                background: #FFFFFF;
                border: 1px solid #C3C8DA;
                border-radius: 8px;
                color: #111827;
                font-size: 12px;
                padding: 6px 10px;
            }}
            #cleanSearch:focus {{ border-color: #0D9488; }}
            #cleanGroupLabel {{
                color: #0F766E;
                font-size: 10px;
                font-weight: 700;
                letter-spacing: 0.8px;
                background: transparent;
                padding-top: 4px;
            }}
            #cleanCombo {{
                background-color: #FFFFFF;
                border: 1px solid #C3C8DA;
                border-radius: 8px;
                color: #111827;
                font-size: 12px;
                padding: 7px 12px;
            }}
            #cleanCombo::drop-down {{ border: none; width: 20px; }}
            #cleanCombo QAbstractItemView {{
                background-color: #FFFFFF;
                color: #111827;
                border: 1px solid #E5E7EF;
                selection-background-color: rgba(79, 70, 229, 0.25);
            }}

            /* Action buttons */
            #cleanActionBtn {{
                background-color: #FFFFFF;
                border: 1px solid rgba(13, 148, 136, 0.40);
                border-left: 3px solid #0D9488;
                border-radius: 8px;
                color: #1F2937;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 12px;
                text-align: left;
            }}
            #cleanActionBtn:hover {{
                background-color: rgba(13, 148, 136, 0.12);
                border-color: #0D9488;
                color: #0F766E;
            }}
            #cleanFilterApplyBtn {{
                background-color: #4F46E5;
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 12px;
            }}
            #cleanFilterApplyBtn:hover {{ background-color: #4338CA; }}

            /* Undo / Reset */
            #cleanUndoBtn {{
                background-color: rgba(217, 119, 6, 0.10);
                border: 1px solid rgba(217, 119, 6, 0.55);
                border-radius: 8px;
                color: #B45309;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 12px;
            }}
            #cleanUndoBtn:hover {{ background-color: rgba(217, 119, 6, 0.18); }}
            #cleanResetBtn {{
                background-color: rgba(220, 38, 38, 0.10);
                border: 1px solid rgba(220, 38, 38, 0.55);
                border-radius: 8px;
                color: #B91C1C;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 12px;
            }}
            #cleanResetBtn:hover {{ background-color: rgba(220, 38, 38, 0.18); }}

            /* Center panel */
            #cleanCenterPanel {{ background: #F4F5FA; border: none; }}
            #cleanSummaryCard {{
                background-color: #FFFFFF;
                border: 1px solid #C7CDEB;
                border-left: 4px solid #4F46E5;
                border-radius: 10px;
            }}
            #cleanSummaryLabel {{
                color: #6B7280;
                font-size: 10px;
                font-weight: bold;
                letter-spacing: 0.5px;
                background: transparent;
            }}
            #cleanSummaryValue {{
                color: #374151;
                font-size: 15px;
                font-weight: bold;
                background: transparent;
            }}
            #cleanTableLabel {{
                color: #6B7280;
                font-size: 10px;
                font-weight: bold;
                letter-spacing: 1px;
                background: transparent;
            }}
            #cleanMutedLabel {{
                color: #6B7280;
                font-size: 11px;
                background: transparent;
            }}

            /* Table */
            #cleanTable {{
                background-color: #FFFFFF;
                border: 1px solid #D7DBE8;
                border-radius: 8px;
                gridline-color: #E5E7EF;
                color: #374151;
                font-size: 12px;
                alternate-background-color: #F7F7FD;
                selection-background-color: rgba(79, 70, 229, 0.18);
                selection-color: #111827;
            }}
            #cleanTable QHeaderView::section {{
                background-color: #EEF0FE;
                color: #3730A3;
                font-size: 11px;
                font-weight: bold;
                border: none;
                border-right: 1px solid #D9DCF7;
                border-bottom: 2px solid #A5B4FC;
                padding: 8px 10px;
            }}
            #cleanTable QScrollBar:vertical {{
                background: transparent; width: 8px;
            }}
            #cleanTable QScrollBar::handle:vertical {{
                background: #E8EAF4;
                border-radius: 4px; min-height: 30px;
            }}
            #cleanTable QScrollBar::handle:vertical:hover {{
                background: #E8EAF4;
            }}
            #cleanTable QScrollBar:horizontal {{
                background: transparent; height: 8px;
            }}
            #cleanTable QScrollBar::handle:horizontal {{
                background: #E8EAF4; border-radius: 4px;
            }}
            #cleanTable QScrollBar::add-line:vertical,
            #cleanTable QScrollBar::sub-line:vertical,
            #cleanTable QScrollBar::add-line:horizontal,
            #cleanTable QScrollBar::sub-line:horizontal {{
                height: 0; width: 0;
            }}

            /* Right panel */
            #cleanRightPanel {{
                background: #F4F5FA;
                border: none;
            }}
            #cleanLog {{
                background-color: #FFFFFF;
                border: 1px solid #DDD6FE;
                border-radius: 8px;
                color: #374151;
                font-family: 'Consolas', 'Courier New', monospace;
                font-size: 12px;
                padding: 8px;
            }}
            #cleanStatusReady {{
                color: #16A34A;
                font-size: 13px;
                font-weight: 600;
                background: transparent;
            }}

            /* Footer */
            #cleanFooterNote {{
                color: #6B7280;
                font-size: 12px;
                background: transparent;
            }}
            #cleanCancelBtn {{
                background-color: #FFFFFF;
                border: 1px solid #C3C8DA;
                border-radius: 8px;
                color: #4B5563;
                font-size: 12px;
                padding: 9px 20px;
            }}
            #cleanCancelBtn:hover {{
                background-color: #FFFFFF;
                color: #111827;
            }}
            #cleanSaveBtn {{
                background-color: rgba(22, 163, 74, 0.1);
                border: 1px solid rgba(22, 163, 74, 0.6);
                border-radius: 8px;
                color: #16A34A;
                font-size: 12px;
                font-weight: 600;
                padding: 9px 20px;
            }}
            #cleanSaveBtn:hover {{ background-color: rgba(22, 163, 74, 0.2); }}
            #cleanApplyBtn {{
                background-color: {accent};
                border: none;
                border-radius: 8px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 9px 28px;
            }}
            #cleanApplyBtn:hover {{ background-color: #4338CA; }}

            /* Global scrollbars */
            QScrollBar:vertical {{
                background: transparent; width: 8px;
            }}
            QScrollBar::handle:vertical {{
                background: #F3F4F8;
                border-radius: 4px; min-height: 30px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: #E8EAF4;
            }}
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{ height: 0; }}
               /* View buttons in issues panel */
            #cleanViewBtn {{
                background-color: #FFFFFF;
                border: 1px solid rgba(79, 70, 229, 0.55);
                border-radius: 6px;
                color: #4338CA;
                font-size: 10px;
                font-weight: 600;
                padding: 2px 8px;
                min-height: 22px;
            }}
            #cleanViewBtn:hover {{
                background-color: rgba(79, 70, 229, 0.2);
                border-color: rgba(79, 70, 229, 0.4);
            }}
            #cleanViewBtn:disabled {{
                background-color: transparent;
                border-color: #D1D5DB;
                color: #9CA3AF;
            }}

            /* Show All button */
            #cleanShowAllBtn {{
                background-color: #FFFFFF;
                border: 1px solid #C3C8DA;
                border-radius: 8px;
                color: #374151;
                font-size: 11px;
                font-weight: 600;
                padding: 6px 12px;
            }}
            #cleanShowAllBtn:hover {{
                background-color: #F3F4F8;
                color: #111827;
            }}

            /* Filter frame */
            #cleanFilterFrame {{
                background-color: transparent;
                border: none;
            }}
            #cleanFilterList {{
                background-color: #FFFFFF;
                border: 1px solid #C3C8DA;
                border-radius: 8px;
                color: #374151;
                font-size: 12px;
                padding: 4px;
            }}
            #cleanFilterList::item {{
                padding: 4px 8px;
                border-radius: 4px;
            }}
            #cleanFilterList::item:hover {{
                background-color: rgba(79, 70, 229, 0.1);
            }}
            #cleanFilterList::item:selected {{
                background-color: rgba(79, 70, 229, 0.2);
                color: #111827;
            }}
            #cleanSmallBtn {{
                background-color: #FFFFFF;
                border: 1px solid rgba(79, 70, 229, 0.45);
                border-radius: 6px;
                color: #4338CA;
                font-weight: 600;
                font-size: 11px;
                padding: 4px 10px;
            }}
            #cleanSmallBtn:hover {{
                background-color: #F3F4F8;
                color: #111827;
            }}
        """)