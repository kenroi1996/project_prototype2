"""
ui/helpers/settings_render.py
================================
Shared UI-builder helpers and constants used across all Settings page tabs:
role/status badges, card/input/button factories, and shared defaults.

Extracted verbatim from ui/pages/settings_page.py — no logic changes.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QFrame, QLineEdit, QComboBox,
)

# ── Constants ─────────────────────────────────────────────────────────────────
from services import roles as _roles_mod

# Roles offered when creating an account (never the Guidance admin).
_ROLES = list(_roles_mod.ASSIGNABLE_ROLES)
_ROLE_LABELS = dict(_roles_mod.ROLE_LABELS)
_ROLE_COLORS = {
    "admin":     "#4F46E5",
    "counselor": "#16A34A",
    "mis":       "#4F46E5",
    "sao":       "#0D9488",
    "registrar": "#4F46E5",
}

_DEFAULT_INSTITUTION = "CTU-Daanbantayan"
_DEFAULT_AY          = "2024-2025"
_DEFAULT_SEM         = "1"


# ── Shared UI helpers ─────────────────────────────────────────────────────────

def _section_title(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        "color: #6B7280; font-size: 10px; font-weight: bold; "
        "letter-spacing: 1.2px; background: transparent;"
    )
    return lbl


def _card(layout_cls=QVBoxLayout) -> tuple[QFrame, QVBoxLayout | QHBoxLayout]:
    f = QFrame()
    f.setObjectName("settingsCard")
    f.setStyleSheet("""
        QFrame#settingsCard {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EF;
            border-radius: 12px;
        }
    """)
    lo = layout_cls(f)
    lo.setContentsMargins(24, 20, 24, 20)
    lo.setSpacing(14)
    return f, lo


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        "color: #4B5563; font-size: 11px; background: transparent;"
    )
    return lbl


def _input(placeholder: str = "", password: bool = False) -> QLineEdit:
    w = QLineEdit()
    w.setObjectName("settingsInput")
    w.setPlaceholderText(placeholder)
    w.setFixedHeight(36)
    if password:
        w.setEchoMode(QLineEdit.EchoMode.Password)
    w.setStyleSheet("""
        QLineEdit#settingsInput {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EF;
            border-radius: 8px;
            color: #374151;
            font-size: 12px;
            padding: 0 12px;
        }
        QLineEdit#settingsInput:focus {
            border-color: rgba(79, 70, 229, 0.5);
        }
    """)
    return w


def _combo(items: list[str]) -> QComboBox:
    w = QComboBox()
    w.addItems(items)
    w.setFixedHeight(36)
    w.setStyleSheet("""
        QComboBox {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EF;
            border-radius: 8px;
            color: #374151;
            font-size: 12px;
            padding: 0 12px;
        }
        QComboBox:focus { border-color: rgba(79, 70, 229, 0.5); }
        QComboBox::drop-down { border: none; width: 20px; }
        QComboBox QAbstractItemView {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EF;
            color: #374151;
            selection-background-color: rgba(79, 70, 229, 0.2);
        }
    """)
    return w


def _primary_btn(text: str, color: str = "#4F46E5") -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(36)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    hover = _darken(color)
    b.setStyleSheet(f"""
        QPushButton {{
            background-color: {color};
            border: none; border-radius: 8px;
            color: #111827; font-size: 12px; font-weight: 600;
            padding: 0 20px;
        }}
        QPushButton:hover {{ background-color: {hover}; }}
        QPushButton:disabled {{
            background-color: #FFFFFF;
            color: #9CA3AF;
        }}
    """)
    return b


def _ghost_btn(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(32)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet("""
        QPushButton {
            background-color: transparent;
            border: 1px solid rgba(255,255,255,0.12);
            border-radius: 7px; color: rgba(255,255,255,0.65);
            font-size: 11px; padding: 0 12px;
        }
        QPushButton:hover {
            background-color: rgba(255,255,255,0.06);
            color: #e8eaf0;
        }
    """)
    return b


def _danger_btn(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(32)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet("""
        QPushButton {
            background-color: rgba(255,91,91,0.10);
            border: 1px solid rgba(255,91,91,0.30);
            border-radius: 7px; color: #ff5b5b;
            font-size: 11px; padding: 0 12px;
        }
        QPushButton:hover { background-color: rgba(255,91,91,0.20); }
        QPushButton:disabled {
            color: rgba(255,91,91,0.30);
            border-color: rgba(255,91,91,0.12);
        }
    """)
    return b


def _divider() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color: #9CA3AF; margin: 0;")
    return f


def _darken(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2],16), int(h[2:4],16), int(h[4:6],16)
    r, g, b = max(0,r-25), max(0,g-25), max(0,b-25)
    return f"#{r:02x}{g:02x}{b:02x}"


def _status_badge(active: bool) -> QLabel:
    lbl = QLabel("Active" if active else "Disabled")
    if active:
        lbl.setStyleSheet(
            "color:#16A34A; background:rgba(22, 163, 74, 0.12); "
            "border:1px solid rgba(22, 163, 74, 0.3); border-radius:8px; "
            "font-size:10px; font-weight:600; padding:2px 8px;"
        )
    else:
        lbl.setStyleSheet(
            "color:#DC2626; background:rgba(220, 38, 38, 0.1); "
            "border:1px solid rgba(220, 38, 38, 0.28); border-radius:8px; "
            "font-size:10px; font-weight:600; padding:2px 8px;"
        )
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setFixedWidth(62)
    return lbl


def _role_badge(role: str) -> QLabel:
    role  = _roles_mod.normalize(role)
    color = _ROLE_COLORS.get(role, "#6B7280")
    label = _roles_mod.label(role)
    lbl   = QLabel(label)
    lbl.setStyleSheet(
        f"color:{color}; background:transparent; font-size:11px; font-weight:600;"
    )
    return lbl


def _feedback(text: str = "", color: str = "#16A34A") -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"color:{color}; font-size:11px; background:transparent;"
    )
    lbl.setWordWrap(True)
    return lbl