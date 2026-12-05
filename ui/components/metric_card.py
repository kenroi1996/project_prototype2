from PyQt6.QtWidgets import (
    QFrame, QLabel, QVBoxLayout, QHBoxLayout,
)
from PyQt6.QtCore import Qt


class MetricCard(QFrame):
    """Stat card in the light theme: small grey title and a status pill on
    top, a large number, and a short note underneath (no accent stripe)."""

    def __init__(
        self,
        title:   str,
        value:   str,
        status:  str = "",
        remarks: str = "",
        accent:  str = "#4F46E5",
    ):
        super().__init__()
        self.setObjectName("metricCard")
        self._accent = accent

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(6)

        # Row 1: title (full width)
        self._title_lbl = QLabel(title)
        self._title_lbl.setObjectName("metricTitle")
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet(
            "color:#4B5563; font-size:12px; font-weight:600; background:transparent;")
        layout.addWidget(self._title_lbl)

        # Row 2: big number, with the status pill beside it (as in the reference)
        row = QHBoxLayout()
        row.setSpacing(10)
        self._value_lbl = QLabel(value)
        self._value_lbl.setObjectName("metricValue")
        self._value_lbl.setStyleSheet(
            "color:#111827; font-size:30px; font-weight:700; background:transparent;")
        row.addWidget(self._value_lbl)
        row.addStretch()
        self._status_lbl = QLabel(status) if status else None
        if self._status_lbl is not None:
            self._status_lbl.setObjectName("metricStatus")
            self._set_pill(None)
            row.addWidget(self._status_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(row)

        if remarks:
            self._remarks_lbl = QLabel(remarks)
            self._remarks_lbl.setObjectName("metricRemarks")
            self._remarks_lbl.setWordWrap(True)
            self._remarks_lbl.setStyleSheet(
                "color:#6B7280; font-size:11.5px; background:transparent;")
            layout.addWidget(self._remarks_lbl)
        else:
            self._remarks_lbl = None
        layout.addStretch()

    def _set_pill(self, color):
        """Status as a small rounded pill; grey until a colour is given."""
        from PyQt6.QtGui import QColor
        c = QColor(color or "#6B7280")
        self._status_lbl.setStyleSheet(
            f"color:{c.name()}; background:rgba({c.red()}, {c.green()}, {c.blue()}, 0.12); "
            "border-radius:9px; padding:2px 9px; font-size:11px; font-weight:700;")

    # ── Live update ────────────────────────────────────────────────────

    def update_values(
        self,
        value:        str = None,
        status:       str = None,
        remarks:      str = None,
        status_color: str = None,
    ):
        """Update displayed values without rebuilding the widget."""
        if value is not None:
            self._value_lbl.setText(value)
        if status is not None and self._status_lbl is not None:
            self._status_lbl.setText(status)
            self._set_pill(status_color)
        if remarks is not None and self._remarks_lbl is not None:
            self._remarks_lbl.setText(remarks)