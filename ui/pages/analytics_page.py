from __future__ import annotations

from PyQt6.QtWidgets import (
    QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QFrame, QScrollArea, QComboBox, QSizePolicy,
    QProgressBar, QToolTip, QGraphicsDropShadowEffect,
)
from ui.components.banner_title import BannerTitle
from PyQt6.QtCore import Qt, QTimer, QMargins, QEasingCurve
from PyQt6.QtGui import QColor, QFont, QPainter, QCursor
from PyQt6.QtCharts import (
    QChart, QChartView,
    QBarSet, QBarSeries, QHorizontalBarSeries,
    QBarCategoryAxis, QValueAxis,
    QPieSeries,
)

from services.analytics_service import AnalyticsLoader, AnalyticsTermLoader
from services.data_store import DataStore
from ui.components.card_header import CardHeader
from ui.components.municipality_risk_map import (
    MunicipalityRiskMap,
    distance_from_campus_km,    # Option 3 — precompute distance per row
    normalize_municipality,     # collapse name variants (e.g. Bogo/Bogo City)
)
from ui.components.chart_widgets import _play_fade_in
from ui.styles.risk_colors import RISK_HIGH_HEX, RISK_MODERATE_HEX, RISK_LOW_HEX, risk_hex

# ══════════════════════════════════════════════════════════════════════════════
# Visual helpers (cosmetic only — no data/business logic)
# ══════════════════════════════════════════════════════════════════════════════

def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Convert '#rrggbb' + alpha into a QSS rgba(...) string."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _make_shadow(blur: int = 26, y_offset: int = 6, alpha: int = 90) -> QGraphicsDropShadowEffect:
    """
    Fresh QGraphicsDropShadowEffect instance — must be created new per
    widget, since a single QGraphicsEffect can't be shared across widgets.
    """
    shadow = QGraphicsDropShadowEffect()
    shadow.setBlurRadius(blur)
    shadow.setXOffset(0)
    shadow.setYOffset(y_offset)
    shadow.setColor(QColor(17, 24, 39, max(8, alpha // 7)))   # light theme: a faint shadow
    return shadow


def _section_label(text: str) -> QLabel:
    """
    Uppercase, letter-spaced group header — same visual language as the
    sidebar's OVERVIEW / PREDICTION / COUNSELING section labels elsewhere
    in the app, used here to organize the page into readable groups.
    """
    lbl = QLabel(text)
    lbl.setStyleSheet(
        "color:#6B7280; font-size:10px; font-weight:800; "
        "letter-spacing:1.5px; background:transparent; padding-top:4px;"
    )
    return lbl


# ══════════════════════════════════════════════════════════════════════════════
# Summary card
# ══════════════════════════════════════════════════════════════════════════════

class _SummaryCard(QFrame):
    def __init__(self, title: str, accent: str = "#4F46E5", parent=None):
        super().__init__(parent)
        self._accent = accent
        self.setObjectName("analyticsPanel")
        self.setGraphicsEffect(_make_shadow(blur=22, y_offset=5, alpha=80))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QWidget()
        body.setStyleSheet("background:transparent;")
        lo = QVBoxLayout(body)
        lo.setContentsMargins(20, 14, 20, 16)
        lo.setSpacing(6)

        # Title shown as a soft pill in the card's accent colour: accent text
        # on a light tint of the same colour, so each card has its own theme
        # while staying within the app's indigo / amber / green / purple set.
        c = QColor(accent)
        tint = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.12)"
        self._title_lbl = QLabel(title)
        self._title_lbl.setStyleSheet(
            f"color:{accent}; background:{tint}; font-size:11.5px;"
            " font-weight:700; letter-spacing:0.4px;"
            " border-radius:10px; padding:4px 10px;")
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.addWidget(self._title_lbl)
        title_row.addStretch()
        lo.addLayout(title_row)

        self._value_lbl = QLabel("—")
        self._value_lbl.setStyleSheet(
            "color:#111827; font-size:30px; font-weight:700; background:transparent;")

        self._sub_lbl = QLabel("")
        self._sub_lbl.setWordWrap(True)
        self._sub_lbl.setStyleSheet(
            "color:#6B7280; font-size:11px; background:transparent;")

        lo.addWidget(self._value_lbl)
        lo.addWidget(self._sub_lbl)
        outer.addWidget(body)

    def update(self, value: str, sub: str = ""):
        self._value_lbl.setText(value)
        self._sub_lbl.setText(sub)
        _play_fade_in(
            self,
            restore_effect=lambda: _make_shadow(blur=22, y_offset=5, alpha=80),
        )


# ══════════════════════════════════════════════════════════════════════════════
# Shared panel / chart helpers
# ══════════════════════════════════════════════════════════════════════════════

def _panel(min_height: int = 0, accent: str = "#4F46E5") -> QFrame:
    f = QFrame()
    f.setObjectName("analyticsPanel")
    # Light theme: white card with a thin border (theme.qss), no top bar
    if min_height:
        f.setMinimumHeight(min_height)
    lo = QVBoxLayout(f)
    lo.setContentsMargins(20, 16, 20, 16)
    lo.setSpacing(10)
    return f

def _panel_header(title: str, hint: str = "") -> CardHeader:
    return CardHeader(title, hint)


def _empty_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("analyticsText")
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setWordWrap(True)
    return lbl


def _clear_host(host: QFrame):
    lo = host.layout()
    if lo is None:
        return
    while lo.count():
        item = lo.takeAt(0)
        w = item.widget()
        if w:
            w.hide()
            w.hide(); w.deleteLater()


def _clear_layout(lo):
    while lo.count():
        item = lo.takeAt(0)
        if item.widget():
            item.widget().hide(); item.widget().deleteLater()


def _base_chart() -> QChart:
    chart = QChart()
    chart.setBackgroundVisible(False)
    chart.setPlotAreaBackgroundVisible(False)
    chart.setMargins(QMargins(0, 0, 0, 0))
    chart.legend().setVisible(False)
    chart.setAnimationOptions(QChart.AnimationOption.SeriesAnimations)
    chart.setAnimationDuration(650)
    chart.setAnimationEasingCurve(QEasingCurve.Type.OutCubic)
    return chart


def _chart_view(chart: QChart, min_h: int = 200) -> QChartView:
    view = QChartView(chart)
    view.setRenderHint(QPainter.RenderHint.Antialiasing)
    view.setStyleSheet("background:transparent; border:none;")
    view.setMinimumHeight(min_h)
    _play_fade_in(view)
    return view


def _value_axis(max_val: float, label_fmt: str = "%d") -> QValueAxis:
    ax = QValueAxis()
    ax.setRange(0, max_val * 1.15)
    ax.setTickCount(5)
    ax.setLabelsColor(QColor("#6B7280"))
    ax.setLabelsFont(QFont("Segoe UI", 8))
    ax.setGridLineColor(QColor(17, 24, 39, 9))
    ax.setLabelFormat(label_fmt)
    return ax


def _category_axis(labels: list[str], angle: int = 0) -> QBarCategoryAxis:
    ax = QBarCategoryAxis()
    ax.append(labels)
    ax.setLabelsColor(QColor("#6B7280"))
    ax.setLabelsFont(QFont("Segoe UI", 8))
    ax.setGridLineColor(QColor(17, 24, 39, 0))
    if angle:
        ax.setLabelsAngle(angle)
    return ax


def _dist_color(dist_km: float | None) -> str:
    """
    Return a hex colour string matching the distance-line palette used by
    _MapCanvas, so the ranked list and the map legend are consistent.
    """
    if dist_km is None:
        return "rgba(17, 24, 39, 0.402)"
    if dist_km <= 20:
        return "#4F46E5"
    if dist_km <= 60:
        return "#16A34A"
    if dist_km <= 120:
        return "#D97706"
    return "#DC2626"


def _filter_by_distance(rows: list[dict], lo: float | None, hi: float | None) -> list[dict]:
    """
    Client-side distance-from-campus filter for municipality rows —
    100% computed locally on already-loaded dist_km values, no DB
    round-trip needed. lo is exclusive, hi is inclusive, matching the
    bucket boundaries _dist_color() already uses (<=20 / <=60 / <=120 /
    >120), so the filter and the color legend agree with each other.
    """
    if lo is None and hi is None:
        return rows
    out = []
    for r in rows:
        d = r.get("dist_km")
        if d is None:
            continue
        if lo is not None and not (d > lo):
            continue
        if hi is not None and not (d <= hi):
            continue
        out.append(r)
    return out


def _normalise_muni_rows(rows: list[dict]) -> list[dict]:
    """
    Normalise municipality_risk rows from AnalyticsLoader into the key
    schema expected by MunicipalityRiskMap._render():
        municipality, total, high_risk, moderate_risk, low_risk

    Also merges rows whose municipality names are variants of the same
    place (e.g. "Bogo" and "Bogo City") using normalize_municipality(),
    since the SQL GROUP BY happens on the raw string and can't know
    they're the same municipality. Distance (dist_km) is computed once
    per canonical name after merging.

    AnalyticsLoader may return 'high'/'moderate'/'low' or the full key names.
    """
    merged: dict[str, dict] = {}

    for r in rows:
        raw_muni = r.get("municipality", "—")
        muni     = normalize_municipality(raw_muni)

        high = r.get("high",     r.get("high_risk",     0))
        mod  = r.get("moderate", r.get("moderate_risk", 0))
        low  = r.get("low",      r.get("low_risk",      0))
        tot  = r.get("total", 0)

        if muni not in merged:
            merged[muni] = {
                "municipality":  muni,
                "total":         0,
                "high_risk":     0,
                "moderate_risk": 0,
                "low_risk":      0,
            }
        merged[muni]["total"]         += tot
        merged[muni]["high_risk"]     += high
        merged[muni]["moderate_risk"] += mod
        merged[muni]["low_risk"]      += low

    result = list(merged.values())
    for r in result:
        r["dist_km"] = distance_from_campus_km(r["municipality"])

    # Preserve original ordering preference: highest combined risk first
    result.sort(key=lambda r: r["high_risk"] + r["moderate_risk"], reverse=True)
    return result


# ══════════════════════════════════════════════════════════════════════════════
# Analytics Page
# ══════════════════════════════════════════════════════════════════════════════

class AnalyticsPage(QWidget):
    """
    Dedicated Level-1 analytics page.
    Accessible to both Admin and Counselor roles.
    Loads fresh from DB on every page visit via _load().
    """

    # (label, lo, hi) — lo exclusive / hi inclusive, matching _dist_color()'s
    # <=20 / <=60 / <=120 / >120 boundaries.
    _DISTANCE_BUCKETS = [
        ("Any Distance",     None, None),
        ("≤ 20 km (Near)",   None, 20),
        ("21 – 60 km",       20,   60),
        ("61 – 120 km",      60,   120),
        ("> 120 km (Far)",   120,  None),
    ]

    _LOAD_BTN_IDLE_TEXT = "Load"
    _LOAD_BTN_BUSY_TEXT = "Loading…"

    def __init__(self):
        super().__init__()
        self._loader:      AnalyticsLoader     | None = None
        self._term_loader: AnalyticsTermLoader | None = None
        self._data:        dict                = {}
        self._muni_rows_all: list              = []   # unfiltered-by-distance cache
        self._first_show:  bool               = True   # tracks initial visit
        self._stale:       bool               = False  # new predictions while hidden
        # Data loads by itself: when the page opens, when a filter changes,
        # and when a new prediction run is saved (DataStore "predictions").
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.setInterval(250)          # one load for quick changes
        self._load_timer.timeout.connect(self._load)
        self._setup_ui()
        for combo in (self._ay_combo, self._sem_combo, self._risk_combo,
                      self._gender_combo, self._college_combo, self._program_combo):
            combo.currentIndexChanged.connect(self._schedule_load)
        # The Load button is no longer needed: every change loads by itself.
        self._load_btn.setVisible(False)
        DataStore.get().add_listener(self._on_store_changed)
        QTimer.singleShot(200, self._load_terms)

    # ══════════════════════════════════════════════════════════════════
    # UI Build
    # ══════════════════════════════════════════════════════════════════

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 24)
        root.setSpacing(16)

        # ── Header ────────────────────────────────────────────────────
        hdr = QHBoxLayout()
        hdr.setSpacing(14)

        tc  = QVBoxLayout(); tc.setSpacing(3)
        t1  = BannerTitle("Analytics")
        t1.setObjectName("header")
        t2  = QLabel("Gender, program, device and income · Municipality · Trends across terms")
        t2.setObjectName("subHeader")
        tc.addWidget(t1); tc.addWidget(t2)
        hdr.addLayout(tc, 1)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setFixedHeight(34)
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.setStyleSheet("""
            QPushButton {
                background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:9px;
                color:#374151; font-size:12px; font-weight:600;
                padding:0 16px;
            }
            QPushButton:hover {
                background:rgba(79, 70, 229, 0.14);
                border-color:rgba(79, 70, 229, 0.4); color:#4F46E5;
            }
            QPushButton:disabled { color:#9CA3AF; }
        """)
        self._refresh_btn.clicked.connect(self._load)
        hdr.addWidget(self._refresh_btn)
        root.addLayout(hdr)

        # ── Term filter bar ───────────────────────────────────────────
        fbar = QFrame()
        fbar.setObjectName("dashTermBar")
        fbar.setGraphicsEffect(_make_shadow(blur=18, y_offset=3, alpha=60))
        fbar.setStyleSheet("""
            QFrame#dashTermBar {
                background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:10px;
            }
        """)
        flo = QHBoxLayout(fbar)
        flo.setContentsMargins(16, 10, 16, 10); flo.setSpacing(10)

        term_lbl = QLabel("Term Filter:")
        term_lbl.setStyleSheet(
            "color:#6B7280; font-size:12px; font-weight:600; background:transparent;")

        _combo_ss = """
            QComboBox {
                background:#FFFFFF;
                border:1px solid #E5E7EF;
                border-radius:6px; color:#374151;
                font-size:12px; padding:4px 10px; min-height:28px;
            }
            QComboBox:hover { border-color:rgba(79, 70, 229, 0.35); }
            QComboBox::drop-down { border:none; width:16px; }
            QComboBox QAbstractItemView {
                background:#FFFFFF; color:#374151;
                selection-background-color:rgba(79, 70, 229, 0.18);
            }
        """

        self._ay_combo = QComboBox()
        self._ay_combo.setMinimumWidth(130)
        self._ay_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ay_combo.addItem("All Terms")
        self._ay_combo.setStyleSheet(_combo_ss)

        self._sem_combo = QComboBox()
        self._sem_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sem_combo.addItems(["All Semesters", "1st Semester", "2nd Semester"])
        self._sem_combo.setStyleSheet(_combo_ss)

        self._load_btn = QPushButton(self._LOAD_BTN_IDLE_TEXT)
        self._load_btn.setFixedHeight(34)
        self._load_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._load_btn.setEnabled(False)
        self._load_btn.setGraphicsEffect(_make_shadow(blur=16, y_offset=3, alpha=110))
        self._load_btn.setStyleSheet("""
            QPushButton {
                background:#4F46E5;
                border:none;
                border-radius:8px; color:white;
                font-size:12px; font-weight:700; padding:0 20px;
            }
            QPushButton:hover { background:rgba(79, 70, 229, 0.85); }
            QPushButton:pressed { background:rgba(79, 70, 229, 0.7); }
            QPushButton:disabled {
                background:#FFFFFF;
                color:#9CA3AF;
            }
        """)
        self._load_btn.clicked.connect(self._load)

        self._status_lbl = QLabel("Loading available terms…")
        self._status_lbl.setStyleSheet(
            "color:#6B7280; font-size:11px; background:transparent;")

        flo.addWidget(term_lbl)
        flo.addWidget(self._ay_combo)
        flo.addWidget(self._sem_combo)
        flo.addWidget(self._load_btn)
        flo.addWidget(self._status_lbl)
        flo.addStretch()
        root.addWidget(fbar)

        # ── Advanced filter bar ───────────────────────────────────────
        # Risk Level / College / Program are backend filters — they take
        # effect on the next Load click, same as the term filter above.
        # Distance is purely client-side (dist_km is already computed
        # after municipality rows load), so it re-filters instantly with
        # no DB round-trip — see _on_distance_changed().
        abar = QFrame()
        abar.setObjectName("dashTermBar")
        abar.setGraphicsEffect(_make_shadow(blur=18, y_offset=3, alpha=60))
        abar.setStyleSheet("""
            QFrame#dashTermBar {
                background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:10px;
            }
        """)
        alo = QHBoxLayout(abar)
        alo.setContentsMargins(16, 10, 16, 10); alo.setSpacing(10)

        adv_lbl = QLabel("Advanced:")
        adv_lbl.setStyleSheet(
            "color:#6B7280; font-size:12px; font-weight:600; background:transparent;")

        self._risk_combo = QComboBox()
        self._risk_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._risk_combo.addItem("All Risk Levels", userData="")
        self._risk_combo.addItem("High",     userData="high")
        self._risk_combo.addItem("Moderate", userData="moderate")
        self._risk_combo.addItem("Low",      userData="low")
        self._risk_combo.setStyleSheet(_combo_ss)

        self._gender_combo = QComboBox()
        self._gender_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._gender_combo.addItem("All Genders")
        self._gender_combo.setStyleSheet(_combo_ss)

        self._college_combo = QComboBox()
        self._college_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._college_combo.addItem("All Colleges")
        self._college_combo.setMinimumWidth(140)
        self._college_combo.setStyleSheet(_combo_ss)

        self._program_combo = QComboBox()
        self._program_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._program_combo.addItem("All Programs")
        self._program_combo.setMinimumWidth(160)
        self._program_combo.setStyleSheet(_combo_ss)

        self._distance_combo = QComboBox()
        self._distance_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        for label, lo, hi in self._DISTANCE_BUCKETS:
            self._distance_combo.addItem(label, userData=(lo, hi))
        self._distance_combo.setStyleSheet(_combo_ss)
        self._distance_combo.setToolTip(
            "Filters the Municipality Risk Rate list and map instantly — "
            "no reload needed.")
        self._distance_combo.currentIndexChanged.connect(self._on_distance_changed)

        self._clear_filters_btn = QPushButton("Clear")
        self._clear_filters_btn.setFixedHeight(30)
        self._clear_filters_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_filters_btn.setStyleSheet("""
            QPushButton {
                background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:6px;
                color:#4B5563; font-size:11px; padding:0 12px;
            }
            QPushButton:hover { background:#F3F4F8; color:#374151; }
        """)
        self._clear_filters_btn.clicked.connect(self._on_clear_filters)

        alo.addWidget(adv_lbl)
        alo.addWidget(self._risk_combo)
        alo.addWidget(self._gender_combo)
        alo.addWidget(self._college_combo)
        alo.addWidget(self._program_combo)
        alo.addWidget(self._distance_combo)
        alo.addWidget(self._clear_filters_btn)
        alo.addStretch()
        root.addWidget(abar)

        # ── Scrollable content ────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")

        content = QWidget()
        content.setStyleSheet("background:transparent;")
        self._content_lo = QVBoxLayout(content)
        self._content_lo.setContentsMargins(0, 0, 8, 0)
        self._content_lo.setSpacing(16)

        # ── Metric strip ──────────────────────────────────────────────
        self._content_lo.addWidget(_section_label("OVERVIEW"))
        self._metric_lo = QHBoxLayout()
        self._metric_lo.setSpacing(16)
        self._card_total    = _SummaryCard("TOTAL STUDENTS SCORED", "#4F46E5")
        self._card_atrisk   = _SummaryCard("AT-RISK STUDENTS",      "#D97706")
        self._card_coverage = _SummaryCard("INTERVENTION COVERAGE", "#16A34A")
        self._card_avg_gpa  = _SummaryCard("AVG HIGH SCHOOL GPA",   "#7C3AED")
        for c in (self._card_total, self._card_atrisk,
                  self._card_coverage, self._card_avg_gpa):
            self._metric_lo.addWidget(c, 1)
        self._content_lo.addLayout(self._metric_lo)

        # Six charts: Gender, Program, With Device and Income Bracket
        # (student profile), Municipality (map + rate list) and the
        # Trends Comparison across terms.
        def _chart_panel(title, hint, min_height=260):
            panel = _panel(min_height=min_height)
            panel.layout().addWidget(_panel_header(title, hint=hint))
            host = QFrame()
            host.setStyleSheet("background:transparent;")
            QVBoxLayout(host).setContentsMargins(0, 0, 0, 0)
            panel.layout().addWidget(host, 1)
            return panel, host

        # ── Student profile ───────────────────────────────────────────
        self._content_lo.addWidget(_section_label("STUDENT PROFILE"))
        row_a = QHBoxLayout(); row_a.setSpacing(16)
        self._gender_panel, self._gender_host = _chart_panel(
            "Gender vs Risk", "High / Moderate / Low per gender")
        self._device_panel, self._device_host = _chart_panel(
            "With Device vs Risk", "Students with or without their own device")
        row_a.addWidget(self._gender_panel, 1)
        row_a.addWidget(self._device_panel, 1)
        self._content_lo.addLayout(row_a)

        row_b = QHBoxLayout(); row_b.setSpacing(16)
        self._program_panel, self._program_host = _chart_panel(
            "Program vs Risk", "High / Moderate / Low per program", 300)
        self._income_panel, self._income_host = _chart_panel(
            "Income Bracket vs Risk", "At-risk rate per family income band", 300)
        row_b.addWidget(self._program_panel, 1)
        row_b.addWidget(self._income_panel, 1)
        self._content_lo.addLayout(row_b)

        # ── Municipality ──────────────────────────────────────────────
        self._content_lo.addWidget(_section_label("GEOGRAPHIC DISTRIBUTION"))
        row_c = QHBoxLayout(); row_c.setSpacing(16)
        self._map_panel = _panel(min_height=420)
        self._map_panel.layout().addWidget(
            _panel_header("Student Origin Risk Map",
                          hint="High-risk concentration by home municipality"))
        self._risk_map = MunicipalityRiskMap()
        self._map_panel.layout().addWidget(self._risk_map, 1)
        row_c.addWidget(self._map_panel, 3)

        self._muni_panel = _panel(min_height=420)
        self._muni_panel.layout().addWidget(
            _panel_header(
                "Municipality Risk Rate",
                hint="At-risk % · Distance from CTU"))
        self._muni_host_lo = QVBoxLayout()
        self._muni_host_lo.setSpacing(4)
        self._muni_panel.layout().addLayout(self._muni_host_lo)
        self._muni_panel.layout().addStretch()
        row_c.addWidget(self._muni_panel, 2)
        self._content_lo.addLayout(row_c)

        # ── Trends comparison ─────────────────────────────────────────
        self._content_lo.addWidget(_section_label("TRENDS COMPARISON"))
        self._term_panel, self._term_host = _chart_panel(
            "Trends Comparison", "High / Moderate / Low count per term", 280)
        self._content_lo.addWidget(self._term_panel)

        self._content_lo.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        self._show_empty_all()

    # ══════════════════════════════════════════════════════════════════
    # Term loading
    # ══════════════════════════════════════════════════════════════════

    def _load_terms(self):
        # Guard: don't start a second term-loader if one is already running
        if self._term_loader is not None:
            return
        self._term_loader = AnalyticsTermLoader()
        # Keep cleanup LAST so _on_terms_loaded fully executes before deleteLater
        self._term_loader.finished.connect(self._on_terms_loaded)
        self._term_loader.error.connect(self._on_terms_error)
        self._term_loader.start()

    def _clear_term_loader(self):
        w = self._term_loader
        self._term_loader = None
        if w is not None:
            try:
                w.quit()
                w.wait(500)
                w.deleteLater()
            except RuntimeError:
                pass

    def _on_terms_error(self, e: str):
        self._status_lbl.setText(f"Error: {e}")
        self._clear_term_loader()

    def _on_terms_loaded(self, payload: dict):
        terms    = payload.get("terms", [])
        colleges = payload.get("colleges", [])
        programs = payload.get("programs", [])
        genders  = payload.get("genders", [])

        self._ay_combo.blockSignals(True)
        prev_ay = self._ay_combo.currentText() or "All Terms"
        self._ay_combo.clear()
        self._ay_combo.addItem("All Terms", userData=("", 0))
        seen = []
        for ay, sem in terms:
            if ay not in seen:
                seen.append(ay)
                self._ay_combo.addItem(ay, userData=(ay, 0))
        idx = self._ay_combo.findText(prev_ay)
        self._ay_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._ay_combo.blockSignals(False)

        # Preserve the current selection across repeat loads (e.g. the
        # periodic re-fetch on showEvent) instead of resetting to "All".
        self._college_combo.blockSignals(True)
        prev_college = self._college_combo.currentText() or "All Colleges"
        self._college_combo.clear()
        self._college_combo.addItem("All Colleges")
        self._college_combo.addItems(colleges)
        idx = self._college_combo.findText(prev_college)
        self._college_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._college_combo.blockSignals(False)

        self._program_combo.blockSignals(True)
        prev_program = self._program_combo.currentText() or "All Programs"
        self._program_combo.clear()
        self._program_combo.addItem("All Programs")
        self._program_combo.addItems(programs)
        idx = self._program_combo.findText(prev_program)
        self._program_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._program_combo.blockSignals(False)

        self._gender_combo.blockSignals(True)
        prev_gender = self._gender_combo.currentText() or "All Genders"
        self._gender_combo.clear()
        self._gender_combo.addItem("All Genders")
        self._gender_combo.addItems(genders)
        idx = self._gender_combo.findText(prev_gender)
        self._gender_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._gender_combo.blockSignals(False)

        self._load_btn.setEnabled(True)
        self._clear_term_loader()
        if terms:
            self._load()                       # show the data straight away
        else:
            self._status_lbl.setText("No prediction data yet — run a prediction first")

    # ══════════════════════════════════════════════════════════════════
    # Data loading
    # ══════════════════════════════════════════════════════════════════

    def _load(self):
        if self._loader is not None:
            try:
                self._loader.finished.disconnect()
                self._loader.error.disconnect()
                if self._loader.isRunning():
                    self._loader.quit()
                    self._loader.wait(1000)
                w = self._loader
                self._loader = None
                w.deleteLater()
            except RuntimeError:
                self._loader = None

        ay_data = self._ay_combo.currentData()
        ay      = ay_data[0] if ay_data else ""
        sem_idx = self._sem_combo.currentIndex()
        sem     = sem_idx if sem_idx > 0 else 0

        risk_level = self._risk_combo.currentData() or ""
        college    = ("" if self._college_combo.currentText() == "All Colleges"
                      else self._college_combo.currentText())
        program    = ("" if self._program_combo.currentText() == "All Programs"
                      else self._program_combo.currentText())
        gender     = ("" if self._gender_combo.currentText() == "All Genders"
                      else self._gender_combo.currentText())

        self._load_btn.setEnabled(False)
        self._load_btn.setText(self._LOAD_BTN_BUSY_TEXT)
        self._refresh_btn.setEnabled(False)
        self._status_lbl.setText("Loading analytics…")

        self._loader = AnalyticsLoader(
            ay=ay, sem=sem,
            risk_level=risk_level, college=college, program=program,
            gender=gender,
        )
        self._loader.finished.connect(self._on_data_loaded)
        self._loader.finished.connect(self._clear_loader)
        self._loader.error.connect(self._on_load_error)
        self._loader.error.connect(self._clear_loader)
        self._loader.start()

    def _on_load_error(self, e: str):
        self._status_lbl.setText(f"Error: {e}")
        self._load_btn.setEnabled(True)
        self._load_btn.setText(self._LOAD_BTN_IDLE_TEXT)
        self._refresh_btn.setEnabled(True)

    def _clear_loader(self):
        w = self._loader
        self._loader = None
        if w is not None:
            try:
                w.quit()
                w.wait(500)
                w.deleteLater()
            except RuntimeError:
                pass

    def _on_data_loaded(self, data: dict):
        self._data = data
        self._load_btn.setEnabled(True)
        self._load_btn.setText(self._LOAD_BTN_IDLE_TEXT)
        self._refresh_btn.setEnabled(True)
        self._status_lbl.setText("Updated just now")

        self._render_summary_cards(data)
        self._render_group_chart(self._gender_host, data.get("gender_risk", []),
                                 "No gender data for this selection.")
        self._render_group_chart(self._device_host, data.get("device_risk", []),
                                 "No device data. It comes from the Guidance "
                                 "upload's dedicated_device column.")
        self._render_group_chart(self._program_host, data.get("program_risk", []),
                                 "No program data for this selection.",
                                 horizontal=True)

        # Merge variant municipality names (e.g. Bogo / Bogo City) and
        # attach dist_km. Both the ranked list and the map use this
        # single merged dataset so counts/percentages stay consistent.
        # Cached unfiltered so the Distance combo can re-filter instantly
        # without a DB round-trip — see _apply_distance_filter().
        self._muni_rows_all = _normalise_muni_rows(data.get("municipality_risk", []))
        self._apply_distance_filter()

        self._render_income(data.get("income_risk", []))
        self._render_term_comparison(data.get("term_comparison", []))

    # ══════════════════════════════════════════════════════════════════
    # Advanced filters
    # ══════════════════════════════════════════════════════════════════

    def _apply_distance_filter(self):
        """
        Re-filter the already-loaded municipality rows by the currently
        selected Distance bucket, and re-render both the ranked list and
        the map from that filtered set. Pure client-side — no DB call.
        """
        lo, hi = self._distance_combo.currentData() or (None, None)
        filtered = _filter_by_distance(self._muni_rows_all, lo, hi)
        self._render_municipality(filtered)
        self._risk_map._render(filtered)

    def _on_distance_changed(self, _index: int):
        # Skip re-rendering before any data has ever loaded — otherwise
        # fiddling with the combo pre-Load would overwrite the page's
        # normal "select filters and click Load" empty state with a
        # slightly different-looking empty state for no reason.
        if not self._data:
            return
        self._apply_distance_filter()

    def _on_clear_filters(self):
        self._risk_combo.setCurrentIndex(0)
        self._gender_combo.setCurrentIndex(0)
        self._college_combo.setCurrentIndex(0)
        self._program_combo.setCurrentIndex(0)
        self._distance_combo.setCurrentIndex(0)   # re-applies instantly via signal
        self._status_lbl.setText("Filters cleared")
        self._schedule_load()

    # ══════════════════════════════════════════════════════════════════
    # Summary cards
    # ══════════════════════════════════════════════════════════════════

    def _render_summary_cards(self, data: dict):
        tc       = data.get("term_comparison", [])
        total    = sum(r["total"]    for r in tc)
        high     = sum(r["high"]     for r in tc)
        moderate = sum(r["moderate"] for r in tc)
        at_risk  = high + moderate
        at_pct   = round(at_risk / max(total, 1) * 100, 1)

        self._card_total.update(
            f"{total:,}", f"Across {len(tc)} term(s)")
        self._card_atrisk.update(
            f"{at_risk:,}",
            f"{at_pct}% of cohort  ·  High: {high:,}  Mod: {moderate:,}")

        cov = data.get("intervention_coverage", {})
        if cov:
            pct = cov.get("coverage_pct", 0)
            n   = cov.get("intervened", 0)
            tot = cov.get("high_risk_total", 0)
            ay  = cov.get("term_ay", "")
            sem = cov.get("term_sem", "")
            sl  = "1st" if sem == 1 else "2nd" if sem == 2 else ""
            self._card_coverage.update(
                f"{pct:.0f}%",
                f"{n:,} / {tot:,} high-risk students  ·  {sl} Sem {ay}")
        else:
            self._card_coverage.update("—", "No intervention data yet")

        gpa = data.get("avg_hs_gpa", {})
        avg = gpa.get("average")
        n_g = gpa.get("count", 0)
        if avg is not None:
            self._card_avg_gpa.update(
                f"{avg:.2f}", f"Across {n_g:,} student(s) with recorded HS GPA")
        else:
            self._card_avg_gpa.update("—", "No HS GPA column in the uploaded data")

    # ══════════════════════════════════════════════════════════════════
    # Municipality risk rate list
    # ══════════════════════════════════════════════════════════════════

    def _render_municipality(self, norm_rows: list[dict]):
        """
        norm_rows — merged/normalised rows (variant municipality names like
        "Bogo" / "Bogo City" already collapsed into one), each with
        municipality, total, high_risk, moderate_risk, low_risk, dist_km.
        At-risk rate is computed here from the merged counts.
        """
        _clear_layout(self._muni_host_lo)

        if not norm_rows:
            self._muni_host_lo.addWidget(
                _empty_label(
                    "No municipality data.\n"
                    "Ensure home_municipality is populated in dim_student."))
            return

        # ── Column header ─────────────────────────────────────────────
        hdr = QHBoxLayout()
        for txt, stretch, fixed_w in [
            ("Municipality", 3, None),
            ("At-Risk %",    1, None),
            ("Count",        0, 40),
            ("Distance",     0, 80),   # ← Option 3 header
        ]:
            lbl = QLabel(txt)
            lbl.setStyleSheet(
                "color:#9CA3AF; font-size:10px; "
                "font-weight:700; background:transparent;")
            if fixed_w:
                lbl.setFixedWidth(fixed_w)
                hdr.addWidget(lbl)
            else:
                hdr.addWidget(lbl, stretch)
        self._muni_host_lo.addLayout(hdr)

        scroll_host = QWidget()
        scroll_host.setStyleSheet("background:transparent;")
        slo = QVBoxLayout(scroll_host)
        slo.setSpacing(4)
        slo.setContentsMargins(0, 0, 0, 0)

        for i, r in enumerate(norm_rows):
            muni     = r["municipality"]
            total    = r["total"]
            high     = r["high_risk"]
            mod      = r["moderate_risk"]
            rate     = round((high + mod) / max(total, 1) * 100, 1)
            dist_km  = r.get("dist_km")
            d_color  = _dist_color(dist_km)
            dist_txt = f"{dist_km:.1f} km" if dist_km is not None else "—"

            # Subtle alternating row tint for readability — purely visual,
            # same widgets/order/widths as before.
            row_widget = QFrame()
            row_widget.setStyleSheet(
                f"background:{'rgba(17, 24, 39, 0.023)' if i % 2 else 'transparent'}; "
                "border-radius:6px;"
            )
            rlo = QHBoxLayout(row_widget)
            rlo.setContentsMargins(6, 4, 6, 4)
            rlo.setSpacing(8)

            name = QLabel(muni[:24])
            name.setStyleSheet(
                "color:#374151; font-size:11px; background:transparent;")
            name.setMinimumWidth(110)

            risk_color = (
                RISK_HIGH_HEX if rate >= 60 else
                RISK_MODERATE_HEX if rate >= 35 else "#4F46E5"
            )
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(rate))
            bar.setFixedHeight(8)
            bar.setTextVisible(False)
            bar.setStyleSheet(f"""
                QProgressBar {{
                    background:#F3F4F8;
                    border-radius:4px; border:none;
                }}
                QProgressBar::chunk {{
                    background:{risk_color}; border-radius:4px;
                }}
            """)
            bar.setToolTip(
                f"{muni}: {rate}% at-risk "
                f"({high} high + {mod} mod / {total} total)"
                + (f"  ·  {dist_km:.1f} km from CTU"
                   if dist_km is not None else ""))

            # Percentage as a rounded pill badge instead of plain text.
            pct_lbl = QLabel(f"{rate:.0f}%")
            pct_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pct_lbl.setStyleSheet(
                f"color:{risk_color}; font-size:11px; font-weight:700; "
                f"background:{_hex_to_rgba(risk_color, 0.12)}; "
                f"border-radius:8px; padding:1px 0;")
            pct_lbl.setFixedWidth(36)

            cnt_lbl = QLabel(str(total))
            cnt_lbl.setStyleSheet(
                "color:#6B7280; font-size:11px; background:transparent;")
            cnt_lbl.setFixedWidth(40)

            # ── Option 3: distance badge ───────────────────────────────
            dist_lbl = QLabel(dist_txt)
            dist_lbl.setStyleSheet(
                f"color:{d_color}; font-size:11px; "
                f"font-weight:600; background:transparent;")
            dist_lbl.setFixedWidth(80)
            dist_lbl.setToolTip(
                f"Straight-line distance from CTU-Daanbantayan to {muni}"
                if dist_km is not None
                else f"{muni} coordinates not in lookup table")

            rlo.addWidget(name, 3)
            rlo.addWidget(bar, 2)
            rlo.addWidget(pct_lbl)
            rlo.addWidget(cnt_lbl)
            rlo.addWidget(dist_lbl)   # ← Option 3
            slo.addWidget(row_widget)

        slo.addStretch()
        self._muni_host_lo.addWidget(scroll_host, 1)

    # ══════════════════════════════════════════════════════════════════
    # Gender / With Device / Program vs risk (shared bar chart)
    # ══════════════════════════════════════════════════════════════════

    def _render_group_chart(self, host: QFrame, rows: list, empty_msg: str,
                            horizontal: bool = False):
        """High / Moderate / Low bars per group (gender, device, program)."""
        _clear_host(host)
        if not rows:
            host.layout().addWidget(_empty_label(empty_msg))
            return
        labels = [str(r["label"])[:24] for r in rows]
        sets = []
        for name, key, colour in (("High", "high", RISK_HIGH_HEX),
                                  ("Moderate", "moderate", RISK_MODERATE_HEX),
                                  ("Low", "low", RISK_LOW_HEX)):
            bs = QBarSet(name); bs.setColor(QColor(colour))
            vals = [r[key] for r in rows]
            for v in vals:
                bs.append(v)
            bs.hovered.connect(
                lambda state, idx, v=vals, lb=labels, n=name, tot=[r["total"] for r in rows]:
                QToolTip.showText(QCursor.pos(),
                    f"<b>{lb[idx]}</b><br>{n}: {v[idx]:,} of {tot[idx]:,}")
                if state else QToolTip.hideText())
            sets.append(bs)
        series = QHorizontalBarSeries() if horizontal else QBarSeries()
        for bs in sets:
            series.append(bs)

        chart = _base_chart()
        chart.addSeries(series)
        chart.legend().setVisible(True)
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignTop)
        chart.legend().setLabelColor(QColor("#374151"))
        chart.legend().setFont(QFont("Segoe UI", 8))

        max_val = max((max(r["high"], r["moderate"], r["low"]) for r in rows), default=1)
        if horizontal:
            cat_ax = QBarCategoryAxis(); cat_ax.append(labels)
            cat_ax.setLabelsColor(QColor("#6B7280"))
            cat_ax.setLabelsFont(QFont("Segoe UI", 8))
            cat_ax.setGridLineColor(QColor(17, 24, 39, 0))
            chart.addAxis(cat_ax, Qt.AlignmentFlag.AlignLeft)
            val_ax = _value_axis(max(max_val, 1))
            chart.addAxis(val_ax, Qt.AlignmentFlag.AlignBottom)
            min_h = max(220, len(labels) * 34)
        else:
            cat_ax = _category_axis(labels, angle=-20 if len(labels) > 4 else 0)
            chart.addAxis(cat_ax, Qt.AlignmentFlag.AlignBottom)
            val_ax = _value_axis(max(max_val, 1))
            chart.addAxis(val_ax, Qt.AlignmentFlag.AlignLeft)
            min_h = 220
        series.attachAxis(cat_ax)
        series.attachAxis(val_ax)
        host.layout().setContentsMargins(0, 0, 0, 0)
        host.layout().addWidget(_chart_view(chart, min_h=min_h))

    def _render_income(self, rows: list):
        _clear_host(self._income_host)
        if not rows:
            self._income_host.layout().addWidget(
                _empty_label(
                    "No income bracket data.\n"
                    "Ensure family_income_bracket is populated."))
            return

        labels = [r["bracket"][:20] for r in rows]
        highs  = [r["high"]     for r in rows]
        mods   = [r["moderate"] for r in rows]
        totals = [r["total"]    for r in rows]

        high_set = QBarSet("High");     high_set.setColor(QColor(RISK_HIGH_HEX))
        mod_set  = QBarSet("Moderate"); mod_set.setColor(QColor(RISK_MODERATE_HEX))
        rest_set = QBarSet("Low");      rest_set.setColor(QColor(RISK_LOW_HEX))

        for h, m, t in zip(highs, mods, totals):
            high_set.append(h)
            mod_set.append(m)
            rest_set.append(max(0, t - h - m))

        for s, vals, n in [(high_set, highs, "High"), (mod_set, mods, "Moderate")]:
            s.hovered.connect(
                lambda state, idx, v=vals, lb=labels, name=n:
                QToolTip.showText(QCursor.pos(),
                    f"<b>{lb[idx]}</b><br>{name}: {v[idx]:,}")
                if state else QToolTip.hideText()
            )

        series = QHorizontalBarSeries()
        series.append(high_set); series.append(mod_set); series.append(rest_set)

        chart = _base_chart()
        chart.addSeries(series)
        chart.legend().setVisible(True)
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignTop)
        chart.legend().setLabelColor(QColor("#374151"))
        chart.legend().setFont(QFont("Segoe UI", 8))

        cat_ax = QBarCategoryAxis()
        cat_ax.append(labels)
        cat_ax.setLabelsColor(QColor("#6B7280"))
        cat_ax.setLabelsFont(QFont("Segoe UI", 8))
        cat_ax.setGridLineColor(QColor(17, 24, 39, 0))
        chart.addAxis(cat_ax, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(cat_ax)

        val_ax = _value_axis(max(totals, default=1))
        chart.addAxis(val_ax, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(val_ax)

        lo = self._income_host.layout()
        lo.setContentsMargins(0, 0, 0, 0)
        lo.addWidget(_chart_view(chart, min_h=max(180, len(labels) * 28)))

    # ══════════════════════════════════════════════════════════════════
    # Trends comparison across terms
    # ══════════════════════════════════════════════════════════════════

    def _render_term_comparison(self, rows: list):
        _clear_host(self._term_host)
        if not rows:
            self._term_host.layout().addWidget(
                _empty_label(
                    "No multi-term data yet.\n"
                    "Run predictions across multiple semesters."))
            return

        labels = [r["term_label"] for r in rows]
        highs  = [r["high"]     for r in rows]
        mods   = [r["moderate"] for r in rows]
        lows   = [r["low"]      for r in rows]

        high_set = QBarSet("High");     high_set.setColor(QColor(RISK_HIGH_HEX))
        mod_set  = QBarSet("Moderate"); mod_set.setColor(QColor(RISK_MODERATE_HEX))
        low_set  = QBarSet("Low");      low_set.setColor(QColor(RISK_LOW_HEX))

        for h, m, l in zip(highs, mods, lows):
            high_set.append(h); mod_set.append(m); low_set.append(l)

        for s, vals, n in [
            (high_set, highs, "High"),
            (mod_set,  mods,  "Moderate"),
            (low_set,  lows,  "Low"),
        ]:
            s.hovered.connect(
                lambda state, idx, v=vals, lb=labels, name=n:
                QToolTip.showText(QCursor.pos(),
                    f"<b>{lb[idx]}</b><br>{name}: {v[idx]:,}")
                if state else QToolTip.hideText()
            )

        series = QBarSeries()
        series.append(high_set); series.append(mod_set); series.append(low_set)

        chart = _base_chart()
        chart.addSeries(series)
        chart.legend().setVisible(True)
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignTop)
        chart.legend().setLabelColor(QColor("#374151"))
        chart.legend().setFont(QFont("Segoe UI", 9))

        cat_ax = _category_axis(labels, angle=-20 if len(labels) > 3 else 0)
        chart.addAxis(cat_ax, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(cat_ax)

        max_val = max(max(highs, default=0) + max(mods, default=0), 1)
        val_ax  = _value_axis(max_val)
        chart.addAxis(val_ax, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(val_ax)

        lo = self._term_host.layout()
        lo.setContentsMargins(0, 0, 0, 0)
        lo.addWidget(_chart_view(chart, min_h=220))

    # ══════════════════════════════════════════════════════════════════
    # Empty state
    # ══════════════════════════════════════════════════════════════════

    def _show_empty_all(self):
        msg = "Select a term and click Load, or wait for auto-load."
        self._muni_rows_all = []
        for host in (self._gender_host, self._device_host, self._program_host,
                     self._income_host, self._term_host):
            _clear_host(host)
            lo = host.layout()
            if lo:
                lo.addWidget(_empty_label(msg))

        for lo in (self._muni_host_lo,):
            _clear_layout(lo)               # ← was missing; caused widget buildup
            lo.addWidget(_empty_label(msg))

        self._risk_map.show_empty()

    # ══════════════════════════════════════════════════════════════════
    # Lifecycle
    # ══════════════════════════════════════════════════════════════════

    def showEvent(self, event):
        super().showEvent(event)
        if self._first_show:
            # First visit: the term fetch started in __init__ loads the data.
            self._first_show = False
            return
        # Every later visit: re-read the terms and the data, so predictions
        # saved since (here or on another computer) show up by themselves.
        self._stale = False
        if self._term_loader is None:
            QTimer.singleShot(0, self._load_terms)

    # ── Auto-load ─────────────────────────────────────────────────────

    def _schedule_load(self, *_):
        self._load_timer.start()

    def _on_store_changed(self, key: str):
        if key not in ("predictions", "terms_changed", "last_prediction_run", "all"):
            return
        if self.isVisible():
            if self._term_loader is None:
                QTimer.singleShot(0, self._load_terms)
        else:
            self._stale = True          # picked up by showEvent

    def closeEvent(self, event):
        DataStore.get().remove_listener(self._on_store_changed)
        self._load_timer.stop()
        self._risk_map.cleanup()
        for attr in ("_loader", "_term_loader"):
            w = getattr(self, attr, None)
            if w is None:
                continue
            setattr(self, attr, None)
            try:
                w.finished.disconnect()
                w.error.disconnect()
            except RuntimeError:
                pass
            try:
                if w.isRunning():
                    w.quit()
                    w.wait(2000)
                w.deleteLater()
            except RuntimeError:
                pass
        super().closeEvent(event)