"""
Skeleton placeholders
=====================
Plain gray shapes shown where a chart or list will appear once there is
data: no text, no colours, so an empty Dashboard reads as "nothing loaded
yet" rather than as a broken or zero-valued chart.

    SkeletonChart("bars")    vertical bar chart with light axes
    SkeletonChart("line")    line chart with light grid
    SkeletonChart("rows")    list of factor/alert rows (label + bar)
    SkeletonChart("table")   small table / heatmap grid
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

GRAY      = QColor("#E5E7EB")   # shapes
GRAY_SOFT = QColor("#F1F2F5")   # secondary shapes
GRID      = QColor("#EEF0F3")   # axis and grid lines


class SkeletonChart(QWidget):
    _BAR_HEIGHTS = (0.55, 0.85, 0.40, 0.70, 0.30, 0.62)
    _LINE_POINTS = (0.35, 0.55, 0.45, 0.70, 0.60, 0.80)

    def __init__(self, kind: str = "bars", rows: int = 5, min_height: int = 180,
                 parent=None):
        super().__init__(parent)
        self._kind = kind
        self._rows = rows
        self.setMinimumHeight(min_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        getattr(self, f"_paint_{self._kind}", self._paint_bars)(p, r)
        p.end()

    # ── shapes ────────────────────────────────────────────────────────

    def _axes(self, p: QPainter, r: QRectF) -> QRectF:
        """Light horizontal grid with a left/bottom axis; returns plot area."""
        plot = r.adjusted(24, 4, -4, -18)
        p.setPen(QPen(GRID, 1))
        for i in range(5):
            y = plot.top() + plot.height() * i / 4
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GRAY_SOFT)
        for i in range(5):      # little blocks where axis labels would be
            y = plot.top() + plot.height() * i / 4
            p.drawRoundedRect(QRectF(r.left(), y - 3, 16, 6), 3, 3)
        return plot

    def _paint_bars(self, p: QPainter, r: QRectF) -> None:
        plot = self._axes(p, r)
        n = len(self._BAR_HEIGHTS)
        slot = plot.width() / n
        bw = min(slot * 0.5, 46)
        p.setPen(Qt.PenStyle.NoPen)
        for i, h in enumerate(self._BAR_HEIGHTS):
            x = plot.left() + slot * i + (slot - bw) / 2
            bh = plot.height() * h
            p.setBrush(GRAY)
            p.drawRoundedRect(QRectF(x, plot.bottom() - bh, bw, bh), 4, 4)
            p.setBrush(GRAY_SOFT)
            p.drawRoundedRect(QRectF(x, plot.bottom() + 6, bw, 6), 3, 3)

    def _paint_line(self, p: QPainter, r: QRectF) -> None:
        plot = self._axes(p, r)
        n = len(self._LINE_POINTS)
        pts = [QPointF(plot.left() + plot.width() * i / (n - 1),
                       plot.bottom() - plot.height() * v)
               for i, v in enumerate(self._LINE_POINTS)]
        area = QPainterPath(QPointF(pts[0].x(), plot.bottom()))
        for pt in pts:
            area.lineTo(pt)
        area.lineTo(QPointF(pts[-1].x(), plot.bottom()))
        area.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GRAY_SOFT)
        p.drawPath(area)
        p.setPen(QPen(GRAY, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(GRAY)
        for pt in pts:
            p.drawEllipse(pt, 4, 4)

    def _paint_rows(self, p: QPainter, r: QRectF) -> None:
        widths = (0.82, 0.64, 0.52, 0.38, 0.27, 0.20, 0.15)
        h = min(r.height() / max(self._rows, 1), 44)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self._rows):
            y = r.top() + i * h
            p.setBrush(GRAY_SOFT)
            p.drawRoundedRect(QRectF(r.left(), y + 4, r.width() * 0.35, 8), 4, 4)
            p.setBrush(GRAY)
            p.drawRoundedRect(QRectF(r.left(), y + 18,
                                     r.width() * widths[i % len(widths)], 9), 4, 4)

    def _paint_table(self, p: QPainter, r: QRectF) -> None:
        cols = (0.34, 0.14, 0.14, 0.14, 0.14)
        h = min(r.height() / (self._rows + 1), 32)
        p.setPen(Qt.PenStyle.NoPen)
        for row in range(self._rows + 1):
            x = r.left()
            y = r.top() + row * h
            for c, frac in enumerate(cols):
                w = r.width() * frac
                p.setBrush(GRAY_SOFT if row == 0 else GRAY if c == 0 else GRAY_SOFT)
                p.drawRoundedRect(QRectF(x + 3, y + h * 0.3, w - 10, h * 0.38), 4, 4)
                x += w + r.width() * 0.0225
