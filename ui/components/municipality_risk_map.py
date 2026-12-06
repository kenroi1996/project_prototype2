from __future__ import annotations

import math
from collections import defaultdict

from PyQt6.QtCore import (
    Qt, QThread, pyqtSignal, QRectF, QPointF, QTimer,
    QVariantAnimation, QEasingCurve,
)
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy,
    QVBoxLayout, QWidget, QToolTip,
)
from PyQt6.QtGui import (
    QPainter, QColor, QBrush, QPen, QFont,
    QFontMetrics, QPainterPath, QCursor,
)

from services.data_store import DataStore
from ui.styles.risk_colors import risk_qcolor


# ── Cebu municipality coordinates (lat, lon) ──────────────────────────────────

_MUNICIPALITY_COORDS: dict[str, tuple[float, float]] = {
    # Northern Cebu
    "Daanbantayan": (11.2522, 124.0054),
    "Medellin":     (11.1285, 124.0520),
    "Bogo":         (11.0510, 124.0055),
    "Tabogon":      (10.9333, 124.0333),
    "Catmon":       (10.9000, 123.9833),
    "Sogod":        (10.7500, 123.9833),
    "Borbon":       (10.8333, 124.0167),
    "Tabuelan":     (10.8167, 123.9500),
    "San Remigio":  (11.0000, 123.9333),
    "Madridejos":   (11.2667, 123.7333),
    "Bantayan":     (11.1667, 123.7167),
    "Santa Fe":     (11.1667, 123.8000),
    "Hagnaya":      (11.0167, 123.9000),
    # Central Cebu
    "Cebu City":    (10.3157, 123.8854),
    "Mandaue":      (10.3236, 123.9223),
    "Lapu-Lapu":    (10.3103, 123.9494),
    "Talisay":      (10.2446, 123.8485),
    "Consolacion":  (10.3742, 123.9600),
    "Liloan":       (10.3978, 123.9994),
    "Compostela":   (10.4569, 124.0050),
    "Danao":        (10.5228, 124.0266),
    "Carmen":       (10.5894, 124.0147),
    "Tuburan":      (10.7333, 123.8333),
    "Asturias":     (10.6667, 123.7167),
    "Balamban":     (10.5000, 123.7167),
    "Toledo":       (10.3775, 123.6383),
    "Naga":         (10.2119, 123.7581),
    "Minglanilla":  (10.2428, 123.7942),
    # Southern Cebu
    "Carcar":       (10.1064, 123.6408),
    "Sibonga":      (10.0333, 123.5833),
    "Argao":        (9.8833,  123.6083),
    "Dalaguete":    (9.7667,  123.5333),
    "Oslob":        (9.5167,  123.4333),
    "Badian":       (9.8667,  123.3833),
    "Moalboal":     (9.9333,  123.4000),
    # Camotes Islands
    "Poro":         (10.6333, 124.0333),
    "Tudela":       (10.6167, 124.1333),
    "Pilar":        (10.6500, 124.3333),
    "San Francisco":(10.6333, 124.3667),
}

_CAMPUS_COORD = (11.2522, 124.0054)   # CTU-Daanbantayan


# ── Known name variants → canonical municipality name ──────────────────────
# Source data (student records, MIS exports) often contains inconsistent
# spellings for the same municipality. This map normalizes them BEFORE
# coordinate lookup and BEFORE aggregation, so "Bogo" and "Bogo City" are
# treated as one municipality everywhere in the app (map, ranked list,
# distance calculations).
_MUNICIPALITY_ALIASES: dict[str, str] = {
    "bogo city":        "Bogo",
    "bogo, cebu":       "Bogo",
    "city of bogo":     "Bogo",
    "lapu-lapu city":   "Lapu-Lapu",
    "city of lapu-lapu":"Lapu-Lapu",
    "cebu city, cebu":  "Cebu City",
    "city of cebu":     "Cebu City",
    "danao city":       "Danao",
    "city of danao":    "Danao",
    "carcar city":      "Carcar",
    "city of carcar":   "Carcar",
    "toledo city":      "Toledo",
    "city of toledo":   "Toledo",
    "naga city":        "Naga",
    "city of naga":     "Naga",
    "talisay city":     "Talisay",
    "city of talisay":  "Talisay",
    "mandaue city":     "Mandaue",
    "city of mandaue":  "Mandaue",
    "sta. fe":          "Santa Fe",
    "sta fe":           "Santa Fe",
    "san francisco, camotes": "San Francisco",
}


def normalize_municipality(name: str) -> str:
    """
    Return the canonical municipality name for a given raw string.
    Looks up _MUNICIPALITY_ALIASES first (case-insensitive, trimmed).
    If no alias matches, falls back to a title-cased version of the
    trimmed name so pure case variants (e.g. "Bogo" vs "BOGO" vs "bogo")
    collapse into the same bucket even when they're not in the alias
    table. Use this BEFORE grouping/aggregating municipality data
    anywhere in the app so variant spellings AND variant casing both
    collapse into one bucket.
    """
    if not name:
        return name
    cleaned = name.strip()
    key = cleaned.lower()
    if key in _MUNICIPALITY_ALIASES:
        return _MUNICIPALITY_ALIASES[key]
    # No known alias — normalize casing so "Bogo"/"BOGO"/"bogo" merge.
    # Title-case handles multi-word names too (e.g. "san francisco" → "San Francisco"),
    # but preserve hyphenated names like "Lapu-Lapu" correctly.
    return "-".join(part.title() for part in cleaned.split("-"))


# ── Haversine distance ─────────────────────────────────────────────────────────

def _haversine_km(lat1: float, lon1: float,
                  lat2: float, lon2: float) -> float:
    """Return geodesic distance in km between two (lat, lon) points."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) *
         math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return R * 2 * math.asin(math.sqrt(max(0.0, a)))


def distance_from_campus_km(municipality: str) -> float | None:
    """
    Return the straight-line distance (km) from CTU-Daanbantayan to
    *municipality*. Returns None if the municipality is not in the
    coordinate table.  Exported so analytics_page can call it directly.
    """
    c = _coords(municipality)
    if c is None:
        return None
    return _haversine_km(_CAMPUS_COORD[0], _CAMPUS_COORD[1], c[0], c[1])


# ── Coordinate lookup ──────────────────────────────────────────────────────────

def _coords(municipality: str) -> tuple[float, float] | None:
    if not municipality or municipality in ("—", "", "None", "Unknown"):
        return None
    if municipality in _MUNICIPALITY_COORDS:
        return _MUNICIPALITY_COORDS[municipality]
    lc = municipality.strip().lower()
    for name, c in _MUNICIPALITY_COORDS.items():
        if name.lower() == lc:
            return c
    for name, c in _MUNICIPALITY_COORDS.items():
        if name.lower() in lc or lc in name.lower():
            return c
    return None


# ── DB worker ─────────────────────────────────────────────────────────────────

class _MapDataWorker(QThread):
    finished = pyqtSignal(list)
    error    = pyqtSignal(str)

    _SQL = """
        SELECT
            COALESCE(NULLIF(TRIM(ds.home_municipality), ''), 'Unknown')
                                                    AS municipality,
            COUNT(*)                                AS total,
            COUNT(*) FILTER (
                WHERE rl.risk_label ILIKE '%%high%%'
            )                                       AS high_risk,
            COUNT(*) FILTER (
                WHERE rl.risk_label ILIKE '%%moderate%%'
                   OR rl.risk_label ILIKE '%%medium%%'
            )                                       AS moderate_risk,
            COUNT(*) FILTER (
                WHERE rl.risk_label NOT ILIKE '%%high%%'
                  AND rl.risk_label NOT ILIKE '%%moderate%%'
                  AND rl.risk_label NOT ILIKE '%%medium%%'
            )                                       AS low_risk
        FROM  public.fact_prediction_result fsr
        JOIN  public.dim_academic_term t
              ON t.term_key       = fsr.term_key
        JOIN  public.dim_student ds
              ON ds.student_key   = fsr.student_key
        LEFT JOIN public.dim_risk_level rl
              ON rl.risk_level_id = fsr.risk_level_id
        WHERE t.academic_year = %s
          AND t.semester      = %s
        GROUP BY municipality
        ORDER BY high_risk DESC, total DESC
    """

    def __init__(self, academic_year: str, semester: int):
        super().__init__()
        self._ay  = academic_year
        self._sem = semester

    def run(self):
        conn = DataStore.get().db_conn
        if not conn:
            self.error.emit("No database connection.")
            return
        try:
            with conn.cursor() as cur:
                cur.execute(self._SQL, (self._ay, self._sem))
                cols = [d[0] for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            self.finished.emit(rows)
        except Exception as exc:
            self.error.emit(str(exc))


# ── Canvas widget ─────────────────────────────────────────────────────────────

class _MapCanvas(QWidget):
    """
    Custom QPainter canvas that draws municipality bubbles directly.
    No WebEngine, no SVG file — pure Qt painting.

    Each bubble dict now carries:
        dist_km  — geodesic distance from CTU campus (float | None)
    """

    LEGEND_H = 56     # legend strip under the map

    # Colour ramp for distance lines: close → far
    _LINE_PALETTE = [
        QColor("#4F46E5"),   # ≤ 20 km  — blue (local)
        QColor("#16A34A"),   # ≤ 60 km  — green (moderate)
        QColor("#D97706"),   # ≤ 120 km — amber (distant)
        QColor("#DC2626"),   # > 120 km — red (very far)
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data:       list[dict] = []
        self._bubbles:    list[dict] = []    # pre-computed screen positions
        self._show_lines: bool       = True  # Option 2 toggle
        self._reveal:     float      = 1.0   # 0→1 grow-in progress for bubbles
        self._reveal_anim: QVariantAnimation | None = None
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(360)

    def set_data(self, data: list[dict]):
        self._data = data
        self._reproject()
        self._start_reveal_animation()
        self.update()

    def _start_reveal_animation(self):
        """Grow the bubbles in from nothing with a soft overshoot, each
        time fresh data loads onto the map."""
        if self._reveal_anim is not None:
            self._reveal_anim.stop()

        self._reveal = 0.0
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(550)
        anim.setEasingCurve(QEasingCurve.Type.OutBack)

        def _step(value):
            # OutBack can overshoot past 1.0; clamp only the alpha use,
            # let radius keep the slight bounce for a springy feel.
            self._reveal = value
            self.update()

        anim.valueChanged.connect(_step)
        self._reveal_anim = anim
        anim.start()

    def clear(self):
        if self._reveal_anim is not None:
            self._reveal_anim.stop()
        self._data    = []
        self._bubbles = []
        self._reveal  = 1.0
        self.update()

    def set_show_lines(self, show: bool):
        """Toggle Option 2 (distance lines) at runtime."""
        self._show_lines = show
        self.update()

    # ── Projection ────────────────────────────────────────────────────

    def _reproject(self):
        """Convert lat/lon to pixel positions for the current widget size."""
        self._bubbles = []
        mapped = []
        for row in self._data:
            c = _coords(row["municipality"])
            if c:
                mapped.append({**row, "lat": c[0], "lon": c[1]})

        if not mapped:
            return

        lats = [r["lat"] for r in mapped]
        lons = [r["lon"] for r in mapped]
        lat_min, lat_max = min(lats), max(lats)
        lon_min, lon_max = min(lons), max(lons)

        # Keep campus always in view
        lat_min = min(lat_min, _CAMPUS_COORD[0])
        lat_max = max(lat_max, _CAMPUS_COORD[0])
        lon_min = min(lon_min, _CAMPUS_COORD[1])
        lon_max = max(lon_max, _CAMPUS_COORD[1])

        lat_span = (lat_max - lat_min) or 0.5
        lon_span = (lon_max - lon_min) or 0.5
        lat_min, lat_max = lat_min - lat_span * 0.02, lat_max + lat_span * 0.02
        lon_min, lon_max = lon_min - lon_span * 0.02, lon_max + lon_span * 0.02

        # Plot inside fixed pixel margins so the biggest bubble, its glow
        # and its name always fit, and nothing lands under the legend strip.
        W = self.width()  or 600
        H = (self.height() or 380) - self.LEGEND_H
        ml, mr, mt, mb = 70, 70, 72, 62
        pw, ph = max(W - ml - mr, 50), max(H - mt - mb, 50)

        def _px(lat, lon):
            x = ml + (lon - lon_min) / (lon_max - lon_min) * pw
            y = mt + (1 - (lat - lat_min) / (lat_max - lat_min)) * ph
            return x, y

        max_high = max((r["high_risk"] for r in mapped), default=1) or 1

        for row in mapped:
            high     = int(row["high_risk"])
            moderate = int(row["moderate_risk"])
            low      = int(row["low_risk"])
            total    = int(row["total"])
            muni     = row["municipality"]

            if total == 0:
                continue

            c        = _coords(muni)
            dist_km  = (_haversine_km(_CAMPUS_COORD[0], _CAMPUS_COORD[1],
                                      c[0], c[1])
                        if c else None)

            risk_pct = high / total * 100
            radius   = max(9, math.sqrt(high / max_high) * 34)
            x, y     = _px(row["lat"], row["lon"])

            if risk_pct >= 50:
                color = risk_qcolor("high")
            elif risk_pct >= 25:
                color = risk_qcolor("moderate")
            else:
                color = risk_qcolor("low")

            self._bubbles.append({
                "x": x, "y": y, "r": radius,
                "color":    color,
                "muni":     muni,
                "high":     high,
                "moderate": moderate,
                "low":      low,
                "total":    total,
                "risk_pct": risk_pct,
                "dist_km":  dist_km,      # ← Option 1 & 3
            })

        # Campus pin pixel
        cx, cy = _px(_CAMPUS_COORD[0], _CAMPUS_COORD[1])
        self._campus_px = (cx, cy)

    # ── Line colour by distance ────────────────────────────────────────

    @staticmethod
    def _line_color(dist_km: float | None) -> QColor:
        if dist_km is None:
            return QColor(17, 24, 39, 57)
        if dist_km <= 20:
            return QColor("#4F46E5")
        if dist_km <= 60:
            return QColor("#16A34A")
        if dist_km <= 120:
            return QColor("#D97706")
        return QColor("#DC2626")

    # ── Paint ─────────────────────────────────────────────────────────

    def paintEvent(self, event):
        if not self._bubbles:
            self._paint_empty()
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Background
        p.fillRect(self.rect(), QColor("#FFFFFF"))

        # Grid lines (subtle)
        p.setPen(QPen(QColor(17, 24, 39, 14), 1))
        plot_h = self.height() - self.LEGEND_H
        step_x = self.width()  // 6
        step_y = plot_h // 5
        for i in range(1, 6):
            p.drawLine(i * step_x, 0, i * step_x, plot_h)
        for i in range(1, 5):
            p.drawLine(0, i * step_y, self.width(), i * step_y)

        # ── Option 2: Distance lines ───────────────────────────────────
        if self._show_lines and hasattr(self, "_campus_px"):
            self._paint_distance_lines(p)

        # ── Bubbles ───────────────────────────────────────────────────
        # Draw shadow ring first, then fill
        reveal = max(0.0, self._reveal)          # clamp negative overshoot only
        alpha_reveal = min(1.0, reveal)           # alpha must stay in [0,1]
        for b in self._bubbles:
            x, y, r = b["x"], b["y"], b["r"] * reveal
            col: QColor = b["color"]

            # Outer glow ring
            glow = QColor(col)
            glow.setAlpha(int(40 * alpha_reveal))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(QRectF(x - r*1.6, y - r*1.6, r*3.2, r*3.2))

            # Fill
            fill = QColor(col)
            fill.setAlpha(int(160 * alpha_reveal))
            p.setBrush(QBrush(fill))
            pen_col = QColor(col)
            pen_col.setAlpha(int(255 * alpha_reveal))
            p.setPen(QPen(pen_col, 1.5))
            p.drawEllipse(QRectF(x - r, y - r, r*2, r*2))

        # ── Campus pin ────────────────────────────────────────────────
        # Sits on top of the bubble that shares its spot (Daanbantayan),
        # so the pin never covers that bubble's count.
        if hasattr(self, "_campus_px"):
            cx, cy = self._campus_px
            under = [b for b in self._bubbles
                     if abs(b["x"] - cx) < 6 and abs(b["y"] - cy) < 6]
            top = cy - (max(b["r"] for b in under) * reveal + 4 if under else 0)
            p.setPen(QPen(QColor("#FFFFFF"), 2))
            p.setBrush(QBrush(QColor("#4F46E5")))
            p.drawEllipse(QRectF(cx - 6, top - 6, 12, 12))
            f2 = QFont("Segoe UI", 8, QFont.Weight.Bold)
            p.setFont(f2)
            lbl = "CTU-Daanbantayan"
            tw = QFontMetrics(f2).horizontalAdvance(lbl)
            lx = min(max(cx - tw / 2, 4), self.width() - tw - 4)
            self._halo_text(p, lx, top - 12, lbl, QColor("#4F46E5"))

        # ── Names and counts (on top of everything) ───────────────────
        if reveal >= 0.85:
            f = QFont("Segoe UI", 8, QFont.Weight.Bold)
            fm = QFontMetrics(f)
            p.setFont(f)
            for b in self._bubbles:
                x, y, r = b["x"], b["y"], b["r"] * reveal
                name = b["muni"]
                tw = fm.horizontalAdvance(name)
                nx = min(max(x - tw / 2, 4), self.width() - tw - 4)
                self._halo_text(p, nx, y + r + 15, name, QColor("#111827"))
                cnt = str(b["high"])
                tw2 = fm.horizontalAdvance(cnt)
                if r >= 11:
                    self._halo_text(p, x - tw2 / 2, y + 4, cnt, QColor("#111827"))

        # ── Legend ────────────────────────────────────────────────────
        self._paint_legend(p)
        p.end()

    # ── Option 2: dashed lines + midpoint km label ────────────────────

    def _paint_distance_lines(self, p: QPainter):
        cx, cy = self._campus_px

        # Sort ascending by dist so shorter (darker) lines paint on top
        sorted_bubbles = sorted(
            self._bubbles,
            key=lambda b: b["dist_km"] if b["dist_km"] is not None else 9999,
            reverse=True,
        )

        lbl_font = QFont("Segoe UI", 7)
        lbl_font_bold = QFont("Segoe UI", 7, QFont.Weight.Bold)

        for b in sorted_bubbles:
            bx, by = b["x"], b["y"]
            dist   = b["dist_km"]

            line_col = self._line_color(dist)
            line_col_t = QColor(line_col)
            line_col_t.setAlpha(80)

            # Dashed line
            pen = QPen(line_col_t, 1.2, Qt.PenStyle.DashLine)
            pen.setDashPattern([4, 4])
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawLine(QPointF(cx, cy), QPointF(bx, by))

            # Midpoint distance label
            if dist is not None:
                mx = (cx + bx) / 2
                my = (cy + by) / 2

                km_txt = f"{dist:.1f} km"
                p.setFont(lbl_font)
                fm = QFontMetrics(lbl_font)
                tw = fm.horizontalAdvance(km_txt)
                th = fm.height()

                # Pill background
                pad = 3
                bg  = QColor(255, 255, 255, 210)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(bg))
                p.drawRoundedRect(
                    QRectF(mx - tw/2 - pad, my - th/2 - pad + 1,
                           tw + pad*2, th + pad*2 - 2),
                    4, 4
                )

                # Text
                label_col = QColor(line_col)
                label_col.setAlpha(220)
                p.setPen(QPen(label_col))
                p.setFont(lbl_font_bold)
                p.drawText(
                    int(mx - tw/2),
                    int(my + th/2 - 1),
                    km_txt,
                )

    @staticmethod
    def _halo_text(p: QPainter, x: float, y: float, text: str, color: QColor):
        """Text with a thin white outline so it stays readable over lines
        and bubbles."""
        p.setPen(QPen(QColor(255, 255, 255, 230), 1))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawText(int(x + dx), int(y + dy), text)
        p.setPen(QPen(color, 1))
        p.drawText(int(x), int(y), text)

    def _paint_empty(self):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        p.setPen(QPen(QColor(17, 24, 39, 92)))
        p.setFont(QFont("Segoe UI", 12))
        p.drawText(
            self.rect(),
            Qt.AlignmentFlag.AlignCenter,
            "🗺  No municipality data available\n\n"
            "Upload a Municipality column, or a home address such as\n"
            "\"Malingin, Daanbantayan, Cebu\", then run the prediction again."
        )
        p.end()

    def _paint_legend(self, p: QPainter):
        bubble_entries = [
            (risk_qcolor("high"),     "High ≥ 50%"),
            (risk_qcolor("moderate"), "Moderate 25–50%"),
            (risk_qcolor("low"),      "Low < 25%"),
        ]
        line_entries = [
            (QColor("#4F46E5"), "≤ 20 km"),
            (QColor("#16A34A"), "21–60 km"),
            (QColor("#D97706"), "61–120 km"),
            (QColor("#DC2626"), "> 120 km"),
        ]

        W = self.width()
        H = self.height()
        top = H - self.LEGEND_H

        # Legend strip under the map: never covers a bubble.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#F7F7FD")))
        p.drawRect(QRectF(0, top, W, self.LEGEND_H))
        p.setPen(QPen(QColor("#E5E7EF"), 1))
        p.drawLine(0, int(top), W, int(top))

        def row(y, title, entries, kind, note=""):
            x = 14
            p.setPen(QPen(QColor("#6B7280")))
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            p.drawText(int(x), int(y + 10), title)
            x += 132
            p.setFont(QFont("Segoe UI", 8))
            fm = QFontMetrics(p.font())
            for col, lbl in entries:
                if kind == "dot":
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QBrush(col))
                    p.drawEllipse(QRectF(x, y + 1, 11, 11))
                    x += 16
                else:
                    lc = QColor(col); lc.setAlpha(220)
                    pen = QPen(lc, 1.8, Qt.PenStyle.DashLine)
                    pen.setDashPattern([3, 3])
                    p.setPen(pen)
                    p.drawLine(int(x), int(y + 7), int(x + 20), int(y + 7))
                    x += 25
                p.setPen(QPen(QColor("#374151")))
                p.drawText(int(x), int(y + 11), lbl)
                x += fm.horizontalAdvance(lbl) + 18
            if note:
                p.setPen(QPen(QColor("#9CA3AF")))
                p.drawText(int(x), int(y + 11), note)

        row(top + 10, "RISK DENSITY", bubble_entries, "dot",
            "· bubble size = high-risk count")
        if self._show_lines:
            row(top + 32, "DISTANCE FROM CTU", line_entries, "line")

    # ── Mouse hover tooltip (Option 1) ────────────────────────────────

    def mouseMoveEvent(self, event):
        mx, my = event.position().x(), event.position().y()
        for b in reversed(self._bubbles):
            dx = mx - b["x"]
            dy = my - b["y"]
            if math.sqrt(dx*dx + dy*dy) <= b["r"] + 4:
                dist    = b["dist_km"]
                dist_s  = (f"{dist:.1f} km from CTU-Daanbantayan"
                           if dist is not None else "Distance unknown")
                risk_pct = b["risk_pct"]
                tip = (
                    f"<b>{b['muni']}</b><br>"
                    f"Total: {b['total']:,} students<br>"
                    f"<span style='color:#DC2626;'>● High: {b['high']:,}</span><br>"
                    f"<span style='color:#D97706;'>● Moderate: {b['moderate']:,}</span><br>"
                    f"<span style='color:#16A34A;'>● Low: {b['low']:,}</span><br>"
                    f"Risk density: <b>{risk_pct:.1f}%</b><br>"
                    f"📍 <b>{dist_s}</b>"          # ← Option 1
                )
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
                return
        QToolTip.hideText()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._data:
            self._reproject()
            self.update()


# ── Public widget ─────────────────────────────────────────────────────────────

class MunicipalityRiskMap(QFrame):
    """
    Drop-in municipality bubble map widget.
    Uses pure QPainter — no WebEngine required.

    Exposes:
        load_predictions(predictions)  — aggregate from in-memory preds
        load_from_db(ay, sem)          — load direct from DB
        show_empty()                   — reset to empty state
        cleanup()                      — stop worker (call from closeEvent)
        set_show_distance_lines(bool)  — toggle Option 2 lines at runtime
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("municipalityMapFrame")
        self.setMinimumHeight(420)
        self._worker: _MapDataWorker | None = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Status bar
        hdr    = QWidget()
        hdr.setStyleSheet("background:transparent;")
        hdr_lo = QHBoxLayout(hdr)
        hdr_lo.setContentsMargins(0, 4, 4, 0)
        self._status_lbl = QLabel("")
        self._status_lbl.setStyleSheet(
            "color:#6B7280;font-size:10px;background:transparent;")
        self._status_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        hdr_lo.addStretch()
        hdr_lo.addWidget(self._status_lbl)
        root.addWidget(hdr)

        self._canvas = _MapCanvas()
        root.addWidget(self._canvas, 1)

    # ── Public API ─────────────────────────────────────────────────────

    def load_predictions(self, predictions: list[dict]):
        """Aggregate home_municipality from predictions and render."""
        agg: dict[str, dict] = defaultdict(
            lambda: {"total": 0, "high_risk": 0,
                     "moderate_risk": 0, "low_risk": 0}
        )
        for pred in predictions:
            muni = str(
                pred.get("home_municipality") or
                pred.get("municipality")      or
                pred.get("home_address")      or
                "Unknown"
            ).strip()
            cat = pred.get("category", "low_risk")
            agg[muni]["total"] += 1
            if cat == "high_risk":
                agg[muni]["high_risk"] += 1
            elif cat == "moderate_risk":
                agg[muni]["moderate_risk"] += 1
            else:
                agg[muni]["low_risk"] += 1

        data = sorted(
            [{"municipality": m, **v} for m, v in agg.items()],
            key=lambda x: x["high_risk"], reverse=True,
        )
        self._render(data)

    def load_from_db(self, academic_year: str, semester: int):
        """Load municipality risk aggregates directly from the DB."""
        if self._worker is not None:
            return
        self._status_lbl.setText("Loading map…")
        self._worker = _MapDataWorker(academic_year, semester)
        self._worker.finished.connect(self._on_db_data)
        self._worker.error.connect(self._on_db_error)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.error.connect(self._worker.deleteLater)
        self._worker.start()

    def show_empty(self):
        """Reset to the empty state."""
        self._canvas.clear()
        self._status_lbl.setText("")

    def cleanup(self):
        """Stop any running worker. Call from parent closeEvent."""
        if self._worker is None:
            return
        try:
            self._worker.finished.disconnect()
            self._worker.error.disconnect()
            if self._worker.isRunning():
                self._worker.quit()
                self._worker.wait(2000)
        except Exception:
            pass
        self._worker = None

    def set_show_distance_lines(self, show: bool):
        """Toggle Option 2 distance lines."""
        self._canvas.set_show_lines(show)

    # ── Internal ───────────────────────────────────────────────────────

    def _render(self, data: list[dict]):
        mapped_count = sum(1 for r in data if _coords(r["municipality"]))
        total_high   = sum(r["high_risk"] for r in data)
        self._status_lbl.setText(
            f"{mapped_count}/{len(data)} municipalities mapped  ·  "
            f"{total_high:,} high-risk students"
        )
        self._canvas.set_data(data)

    def _on_db_data(self, data: list[dict]):
        self._worker = None
        self._render(data)

    def _on_db_error(self, msg: str):
        self._worker = None
        self._status_lbl.setText(f"⚠ {msg[:60]}")