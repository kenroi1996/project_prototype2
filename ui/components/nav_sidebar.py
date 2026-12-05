"""
Navigation sidebar shared by the Guidance admin window and the office
portals: brand header, grouped menu with one consistent outline icon set
(assets/icons/nav), and a user card with sign-out at the bottom.
"""
from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import Qt, QSize, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

ICON_DIR = "assets/icons/nav/"
LOGO = "assets/images/Cebu_Technological_University_Logo-removebg-preview.png"


def nav_icon(name: str) -> QIcon:
    return QIcon(f"{ICON_DIR}{name}.svg")


class NavSidebar(QFrame):
    """Indigo sidebar. Use add_section / add_item, then set_user."""

    item_clicked = pyqtSignal(str)

    def __init__(self, subtitle: str = "Student Risk System", width: int = 250,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(width)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.buttons: dict[str, QPushButton] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 18, 14, 14)
        outer.setSpacing(14)

        # Brand
        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(QPixmap(LOGO).scaled(
            32, 32, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        logo.setFixedSize(34, 34)
        names = QVBoxLayout()
        names.setSpacing(0)
        title = QLabel("EarlyAlert")
        title.setObjectName("navBrand")
        sub = QLabel(subtitle)
        sub.setObjectName("navBrandSub")
        sub.setWordWrap(True)
        names.addWidget(title)
        names.addWidget(sub)
        brand.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand.addLayout(names, 1)
        outer.addLayout(brand)

        # Menu (scrolls only if the window is very short)
        self._menu = QVBoxLayout()
        self._menu.setContentsMargins(0, 0, 0, 0)
        self._menu.setSpacing(3)
        host = QWidget()
        host.setObjectName("navMenu")
        host.setLayout(self._menu)
        scroll = QScrollArea()
        scroll.setObjectName("navScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(host)
        outer.addSpacing(4)
        outer.addWidget(scroll, 1)

        # User card
        self._user_card = QFrame()
        self._user_card.setObjectName("navUserCard")
        uc = QHBoxLayout(self._user_card)
        uc.setContentsMargins(10, 10, 8, 10)
        uc.setSpacing(10)
        self._avatar = QLabel("?")
        self._avatar.setObjectName("navAvatar")
        self._avatar.setFixedSize(36, 36)
        self._avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        who = QVBoxLayout()
        who.setSpacing(0)
        self._user_name = QLabel("")
        self._user_name.setObjectName("navUserName")
        self._user_role = QLabel("")
        self._user_role.setObjectName("navUserRole")
        who.addWidget(self._user_name)
        who.addWidget(self._user_role)
        self.logout_btn = QToolButton()
        self.logout_btn.setObjectName("navLogout")
        self.logout_btn.setIcon(nav_icon("logout"))
        self.logout_btn.setIconSize(QSize(18, 18))
        self.logout_btn.setToolTip("Sign out")
        self.logout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        uc.addWidget(self._avatar)
        uc.addLayout(who, 1)
        uc.addWidget(self.logout_btn)
        outer.addWidget(self._user_card)

    # ── Building ─────────────────────────────────────────────────────
    def add_section(self, label: str) -> None:
        if self._menu.count():
            self._menu.addSpacing(10)
        lbl = QLabel(label.upper())
        lbl.setObjectName("navSection")
        self._menu.addWidget(lbl)

    def add_item(self, key: str, text: str, icon: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("navItem")
        btn.setCheckable(True)
        btn.setFixedHeight(38)
        btn.setIcon(nav_icon(icon))
        btn.setIconSize(QSize(18, 18))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        btn.clicked.connect(lambda _=False, k=key: self.item_clicked.emit(k))
        self.buttons[key] = btn
        self._menu.addWidget(btn)
        return btn

    def finish(self) -> None:
        self._menu.addStretch()

    def set_current(self, key: str) -> None:
        for k, b in self.buttons.items():
            b.setChecked(k == key)

    def set_user(self, name: str, role: str,
                 on_logout: Optional[Callable] = None) -> None:
        name = name or "User"
        initials = "".join(p[0] for p in name.split()[:2]).upper() or "?"
        self._avatar.setText(initials)
        self._user_name.setText(name)
        self._user_role.setText(role)
        if on_logout:
            self.logout_btn.clicked.connect(on_logout)
