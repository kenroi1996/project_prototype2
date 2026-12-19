"""
Log Intervention dialog (FR14)
==============================
A counselor records an intervention carried out for one student: its type,
the date it was done and what was done. Works with or without the AI
Advisor; the record appears in the student's intervention history.
"""
from __future__ import annotations

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import (
    QComboBox, QDateEdit, QDialog, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QVBoxLayout,
)

from services.data_store import DataStore
from services.interventions_service import INTERVENTION_TYPES, log_manual


class LogInterventionDialog(QDialog):

    def __init__(self, student_id: str, risk_text: str = "", parent=None):
        super().__init__(parent)
        self._student_id = str(student_id)
        self.saved_id: int | None = None
        self.setWindowTitle("Log Intervention")
        self.setModal(True)
        self.setMinimumWidth(460)

        lo = QVBoxLayout(self)
        lo.setContentsMargins(24, 22, 24, 20)
        lo.setSpacing(10)

        title = QLabel("Log Intervention")
        title.setObjectName("liTitle")
        lo.addWidget(title)
        sub = QLabel(f"Student {self._student_id}" + (f"  ·  {risk_text}" if risk_text else ""))
        sub.setObjectName("liSub")
        lo.addWidget(sub)

        lo.addWidget(self._label("Type of intervention"))
        self._type = QComboBox()
        self._type.setObjectName("liInput")
        self._type.addItem("Select a type…")
        self._type.addItems(INTERVENTION_TYPES)
        lo.addWidget(self._type)

        lo.addWidget(self._label("Date done"))
        self._date = QDateEdit(QDate.currentDate())
        self._date.setObjectName("liInput")
        self._date.setCalendarPopup(True)
        self._date.setMaximumDate(QDate.currentDate())
        self._date.setDisplayFormat("MMM d, yyyy")
        lo.addWidget(self._date)

        lo.addWidget(self._label("What was done, and the outcome"))
        self._notes = QTextEdit()
        self._notes.setObjectName("liInput")
        self._notes.setPlaceholderText(
            "e.g. Met the student about first-semester grades; agreed on weekly "
            "tutoring in Math 101; follow-up on Oct 10.")
        self._notes.setMinimumHeight(110)
        lo.addWidget(self._notes)

        self._err = QLabel("")
        self._err.setObjectName("liErr")
        self._err.setWordWrap(True)
        lo.addWidget(self._err)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("liGhost")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save Intervention")
        save.setObjectName("liPrimary")
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.setDefault(True)
        save.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(save)
        lo.addLayout(row)

        self.setStyleSheet("""
            QDialog { background:#FFFFFF; }
            #liTitle { color:#111827; font-size:16px; font-weight:700; }
            #liSub   { color:#6B7280; font-size:12px; padding-bottom:4px; }
            #liLabel { color:#374151; font-size:12px; font-weight:600; padding-top:4px; }
            #liInput { background:#FFFFFF; color:#111827; border:1px solid #C3C8DA;
                       border-radius:8px; padding:6px 10px; font-size:12px; }
            #liInput:focus { border-color:#4F46E5; }
            QComboBox#liInput QAbstractItemView { background:#FFFFFF; color:#111827;
                       selection-background-color:#EEF0FE; selection-color:#111827; }
            #liErr { color:#B91C1C; font-size:12px; }
            #liPrimary { background:#4F46E5; color:#FFFFFF; border:none; border-radius:8px;
                         padding:9px 18px; font-size:12px; font-weight:600; }
            #liPrimary:hover { background:#4338CA; }
            #liGhost { background:#FFFFFF; color:#374151; border:1px solid #C3C8DA;
                       border-radius:8px; padding:8px 16px; font-size:12px; }
        """)

    @staticmethod
    def _label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("liLabel")
        return lbl

    def _save(self):
        if self._type.currentIndex() == 0:
            self._err.setText("Choose the type of intervention.")
            return
        try:
            self.saved_id = log_manual(
                DataStore.get().db_conn, self._student_id,
                self._type.currentText(), self._date.date().toPyDate(),
                self._notes.toPlainText())
        except (ValueError, PermissionError) as exc:
            self._err.setText(str(exc))
            return
        except Exception as exc:
            self._err.setText(f"Could not save: {exc}")
            return
        DataStore.get()._notify("interventions")
        self.accept()
