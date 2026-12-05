"""Small shared render helpers for the Prediction Center wizard steps."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget, QLabel, QHBoxLayout, QFrame

from ui.components.card_header import CardHeader


def step_label(number: str, title: str) -> QWidget:
    """Blue card header for a wizard step: a white step-number badge, then the title."""
    header = CardHeader(title)
    num = QLabel(number)
    num.setAlignment(Qt.AlignmentFlag.AlignCenter)
    num.setFixedSize(28, 22)
    num.setStyleSheet(
        "background:#FFFFFF; color:#1657FF; border-radius:11px; "
        "font-size:11px; font-weight:700;")
    header.layout().insertWidget(0, num)
    return header


def input_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("predInputLabel")
    return lbl