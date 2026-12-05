"""
Incomplete Students
===================
Lists students the model could not score because one or more of its inputs
was missing, unreadable or out of range, with what to correct. The list can
be saved as a CSV to send back to the office that owns the record.
"""
from __future__ import annotations

import csv

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QFileDialog,
)


class IncompleteStudentsDialog(QDialog):
    def __init__(self, students: list[dict], parent=None):
        super().__init__(parent)
        self._students = students
        self.setWindowTitle("Students not scored")
        self.resize(820, 520)
        self.setStyleSheet("""
            QDialog { background: #FFFFFF; }
            QLabel { color: #111827; background: transparent; }
            QTableWidget { background: transparent; border: none;
                           color: #111827; font-size: 12px;
                           alternate-background-color: #FFFFFF; }
            QPushButton { background: #FFFFFF; color: #111827;
                          border: 1px solid #E5E7EF;
                          border-radius: 8px; padding: 8px 16px; }
            QPushButton:hover { background: #F3F4F8; }
        """)

        lo = QVBoxLayout(self)
        lo.setContentsMargins(22, 20, 22, 18)
        lo.setSpacing(10)

        n = len(students)
        title = QLabel(f"{n:,} student{'' if n == 1 else 's'} {'was' if n == 1 else 'were'} not scored")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        lo.addWidget(title)
        note = QLabel(
            "The model needs all of its inputs for a fair score. Correct these "
            "records with the office that uploaded them, then run prediction again.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #4B5563; font-size: 12px;")
        lo.addWidget(note)

        t = QTableWidget(len(students), 2)
        t.setHorizontalHeaderLabels(["Student ID", "What to correct"])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t.setWordWrap(True)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i, s in enumerate(students):
            t.setItem(i, 0, QTableWidgetItem(str(s.get("student_id", ""))))
            t.setItem(i, 1, QTableWidgetItem("; ".join(s.get("missing_inputs") or [])))
        t.resizeRowsToContents()
        lo.addWidget(t, 1)

        row = QHBoxLayout()
        row.addStretch()
        save = QPushButton("Save list as CSV…")
        save.clicked.connect(self._save)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(save)
        row.addWidget(close)
        lo.addLayout(row)

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save incomplete students", "incomplete_students.csv",
            "CSV files (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            # Student IDs only: real names are never exported (anonymization).
            w.writerow(["Student ID", "What to correct"])
            for s in self._students:
                w.writerow([s.get("student_id", ""),
                            "; ".join(s.get("missing_inputs") or [])])
