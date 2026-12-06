"""
Banner page title
=================
A page title drawn on a pointed bar in the app's main colour. Use it in
place of the QLabel that holds a page's big title:

    title = BannerTitle("Dashboard")

It keeps the page's title font, makes the text white, and sizes the banner
to the text. Change BANNER_COLOR to recolour every page title at once.
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPolygonF
from PyQt6.QtWidgets import QLabel, QSizePolicy

BANNER_COLOR = QColor("#4F46E5")   # the app's main indigo
HEIGHT       = 50
TIP          = 14                  # how far each end points out


class BannerTitle(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("header")          # keep the page-title font
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.setContentsMargins(TIP + 16, 0, TIP + 20, 0)
        self.setStyleSheet("color: #FFFFFF; background: transparent;")

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(BANNER_COLOR)
        p.drawPolygon(QPolygonF([
            QPointF(TIP, 0), QPointF(w - TIP, 0), QPointF(w, h / 2),
            QPointF(w - TIP, h), QPointF(TIP, h), QPointF(0, h / 2),
        ]))
        p.end()
        super().paintEvent(event)                    # the title text on top
