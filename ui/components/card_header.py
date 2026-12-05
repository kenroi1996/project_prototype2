"""
ui/components/card_header.py
────────────────────────────
The blue title bar used at the top of every card: white title on a blue,
rounded bar, with optional hint text, a status pill and small buttons on
the right.

The bar carries its own style sheet so that a page-level style sheet
(several pages set one) can never turn the title dark again.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

HEADER_BLUE = "#1657FF"
HEADER_BLUE_DARK = "#0F46DB"

_STYLE = f"""
QFrame#cardHeader {{
    background: {HEADER_BLUE};
    border: none;
    border-radius: 10px;
}}
QLabel#cardHeaderTitle {{
    color: #FFFFFF; font-size: 14px; font-weight: 700;
    background: transparent; border: none;
}}
QLabel#cardHeaderHint {{
    color: rgba(255, 255, 255, 0.85); font-size: 11px;
    background: transparent; border: none;
}}
QLabel {{ color: #FFFFFF; background: transparent; border: none; }}
QFrame#cardHeaderPill {{
    background: #FFFFFF; border: none; border-radius: 10px;
}}
QFrame#cardHeaderPill QLabel {{ background: transparent; }}
QPushButton {{
    background: rgba(255, 255, 255, 0.16);  /* default for buttons on the bar */
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.45);
    border-radius: 8px;
    padding: 4px 12px;
    font-size: 12px; font-weight: 600;
}}
QPushButton:hover {{ background: rgba(255, 255, 255, 0.28); }}
QPushButton:disabled {{
    color: rgba(255, 255, 255, 0.55);
    border-color: rgba(255, 255, 255, 0.25);
}}
"""


_BUTTON_STYLE = """
QPushButton {
    background: rgba(255, 255, 255, 0.16); color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.55); border-radius: 8px;
    padding: 4px 12px; font-size: 12px; font-weight: 600; /*extra*/
}
QPushButton:hover { background: rgba(255, 255, 255, 0.30); }
QPushButton:disabled { color: rgba(255, 255, 255, 0.55); border-color: rgba(255, 255, 255, 0.25); }
"""


def title_case(text: str) -> str:
    """'UPLOAD DATA' -> 'Upload Data'; already mixed-case text is left alone."""
    if text != text.upper():
        return text
    small = {"of", "and", "by", "the", "a", "an", "in", "on", "to", "for"}
    keep = {"AI", "LLM", "TES", "ID", "SAO", "MIS", "PDF", "CSV", "AY"}
    words = []
    for i, w in enumerate(text.split(" ")):
        bare = w.strip("()")
        if bare in keep:
            words.append(w)
        elif i and bare.lower() in small:
            words.append(w.lower())
        else:
            words.append(w.capitalize() if not w.startswith("(") else "(" + w[1:].capitalize())
    return " ".join(words)


class CardHeader(QFrame):
    """Blue title bar. Add extras on the right with add_widget / add_status."""

    def __init__(self, title: str, hint: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("cardHeader")
        self.setStyleSheet(_STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(40)

        self._lo = QHBoxLayout(self)
        self._lo.setContentsMargins(16, 8, 12, 8)
        self._lo.setSpacing(8)

        self.title_label = QLabel(title_case(title))
        self.title_label.setObjectName("cardHeaderTitle")
        self._lo.addWidget(self.title_label)
        self._lo.addStretch(1)

        self.hint_label = None
        if hint:
            self.hint_label = QLabel(hint)
            self.hint_label.setObjectName("cardHeaderHint")
            self._lo.addWidget(self.hint_label)

    def set_title(self, text: str) -> None:
        self.title_label.setText(title_case(text))

    def add_widget(self, widget: QWidget, extra_css: str = "") -> QWidget:
        """Place a widget on the right of the bar. A button's own style sheet
        is replaced so it reads white-on-blue like the rest of the bar."""
        if isinstance(widget, QPushButton):
            widget.setStyleSheet(_BUTTON_STYLE.replace("/*extra*/", extra_css))
        self._lo.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        return widget

    def add_status(self, text: str = "") -> tuple[QLabel, QLabel]:
        """A white pill holding a coloured dot and status text, so status
        colours (green, amber, red) stay readable on the blue bar.
        Returns (dot, text) labels; colour them as before."""
        pill = QFrame()
        pill.setObjectName("cardHeaderPill")
        lo = QHBoxLayout(pill)
        lo.setContentsMargins(9, 3, 10, 3)
        lo.setSpacing(5)
        dot = QLabel("●")
        txt = QLabel(text)
        lo.addWidget(dot)
        lo.addWidget(txt)
        self.add_widget(pill)
        return dot, txt
