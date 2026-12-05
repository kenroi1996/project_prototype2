from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QFrame, QScrollArea,
)
from PyQt6.QtGui import QIcon
from PyQt6.QtCore import QSize

from services.auth_service import AuthService

from ui.pages.settings.user_management_tab import _UserManagementTab
from ui.pages.settings.security_tab import _SecurityTab
from ui.pages.settings.system_config_tab import _SystemConfigTab
from ui.pages.settings.activity_logs_tab import _ActivityLogsTab


class SettingsPage(QWidget):
    """
    Settings page. Which tabs show depends on the role (use case design):
      - Guidance Admin (admin, counselor): Security, System Config
        (System Config holds the risk cut-offs, FR9)
      - MIS Office: User Management (FR5), Activity Logs (FR6), Security
      - SAO, Registrar: Security only (FR2, change own password)
    """

    _ALL_TABS = [
        ("assets/icons/dark/user-management.svg", "User Management"),
        ("assets/icons/dark/security-lock.svg",    "Security"),
        ("assets/icons/dark/settings-gear.svg",    "System Config"),
        ("assets/icons/dark/activity-logs.svg",    "Activity Logs"),
    ]
    _GUIDANCE_TABS = {"Security", "System Config"}
    _MIS_TABS      = {"User Management", "Security", "Activity Logs"}
    _OFFICE_TABS   = {"Security"}

    def __init__(self):
        super().__init__()
        self._tab_btns: list[QPushButton] = []

        if AuthService.is_guidance():
            allowed = self._GUIDANCE_TABS
        elif AuthService.is_mis():
            allowed = self._MIS_TABS
        else:
            allowed = self._OFFICE_TABS
        self._TABS = [t for t in self._ALL_TABS if t[1] in allowed]

        self._setup_ui()
        self._apply_styles()

    def _setup_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("settingsSidebar")
        sidebar.setFixedWidth(200)
        side_lo = QVBoxLayout(sidebar)
        side_lo.setContentsMargins(12, 24, 12, 24)
        side_lo.setSpacing(4)

        title = QLabel("Settings")
        title.setStyleSheet(
            "color: #374151; font-size:15px; font-weight:bold; "
            "background:transparent; padding: 0 8px 12px 8px;")
        side_lo.addWidget(title)

        for i, (icon_path, label) in enumerate(self._TABS):
            btn = QPushButton(f"  {label}")
            btn.setIcon(QIcon(icon_path))
            btn.setIconSize(QSize(16, 16))
            btn.setCheckable(True)
            btn.setObjectName("settingsTabBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda _, idx=i: self._switch_tab(idx))
            self._tab_btns.append(btn)
            side_lo.addWidget(btn)

        side_lo.addStretch()

        content_area = QWidget()
        content_area.setObjectName("settingsContent")
        content_lo = QVBoxLayout(content_area)
        content_lo.setContentsMargins(0, 0, 0, 0)
        content_lo.setSpacing(0)

        header = QFrame()
        header.setObjectName("settingsHeader")
        header_lo = QVBoxLayout(header)
        header_lo.setContentsMargins(32, 24, 32, 20)
        self._page_title = QLabel(self._TABS[0][1] if self._TABS else "Settings")
        self._page_title.setStyleSheet(
            "color: #374151; font-size:18px; font-weight:bold; background:transparent;")
        self._page_sub = QLabel("Manage accounts, roles, and access control")
        self._page_sub.setStyleSheet(
            "color: #6B7280; font-size:12px; background:transparent;")
        header_lo.addWidget(self._page_title)
        header_lo.addWidget(self._page_sub)
        content_lo.addWidget(header)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }")

        self._tab_host = QWidget()
        self._tab_lo   = QVBoxLayout(self._tab_host)
        self._tab_lo.setContentsMargins(32, 8, 32, 32)
        self._tab_lo.setSpacing(0)

        self._scroll.setWidget(self._tab_host)
        content_lo.addWidget(self._scroll, 1)

        root.addWidget(sidebar)
        root.addWidget(content_area, 1)

        _all_tab_widgets = {
            "User Management": _UserManagementTab,
            "Security":        _SecurityTab,
            "System Config":   _SystemConfigTab,
            "Activity Logs":   _ActivityLogsTab,
        }
        self._tabs = [
            _all_tab_widgets[label]()
            for _, label in self._TABS
        ]

        self._current_tab_widget: QWidget | None = None
        self._switch_tab(0)

    def show_tab(self, label: str) -> None:
        """Switch to the tab with this label, if this role has it."""
        for i, (_, lbl) in enumerate(self._TABS):
            if lbl == label:
                self._switch_tab(i)
                return

    def _switch_tab(self, idx: int):
        for i, btn in enumerate(self._tab_btns):
            btn.setChecked(i == idx)

        if self._current_tab_widget is not None:
            self._tab_lo.removeWidget(self._current_tab_widget)
            self._current_tab_widget.hide()

        tab = self._tabs[idx]
        self._tab_lo.addWidget(tab)
        tab.show()
        self._current_tab_widget = tab

        _, label = self._TABS[idx]
        subtitles = {
            "User Management": "Manage accounts, roles, and access control",
            "Security":        "Change your password and review login activity",
            "System Config":   "Institution settings and model configuration",
            "Activity Logs":   "View and clean up all system activity logs",
        }
        self._page_title.setText(label)
        self._page_sub.setText(subtitles.get(label, ""))
        self._scroll.verticalScrollBar().setValue(0)

    def _apply_styles(self):
        self.setStyleSheet("""
            #settingsSidebar {
                background-color: #FFFFFF;
                border-right: 1px solid #E5E7EF;
            }
            QPushButton#settingsTabBtn {
                background-color: transparent;
                border: none; border-radius: 8px;
                color: #4B5563;
                font-size: 12px; font-weight: 500;
                text-align: left; padding: 0 10px;
            }
            QPushButton#settingsTabBtn:hover {
                background-color: #FFFFFF;
                color: #374151;
            }
            QPushButton#settingsTabBtn:checked {
                background-color: rgba(79, 70, 229, 0.15);
                color: #4F46E5; font-weight: 700;
                border-left: 3px solid #4F46E5;
            }
            #settingsContent { background-color: #FFFFFF; }
            #settingsHeader  { background-color: #FFFFFF; }
            QScrollBar:vertical { background: transparent; width: 8px; }
            QScrollBar::handle:vertical {
                background: #F3F4F8;
                border-radius: 4px; min-height: 30px;
            }
            QScrollBar::handle:vertical:hover {
                background: #E8EAF4;
            }
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical { height: 0; }
        """)