from __future__ import annotations

from PyQt6.QtWidgets import (
    QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QFrame, QScrollArea, QWidget, QDialog, QComboBox,
)
from PyQt6.QtCore import Qt

from ui.helpers.intervention_render import _rec_card, _cohort_row


class _InterventionDetailDialog(QDialog):
    def __init__(self, row: dict, recs: list, parent=None):
        super().__init__(parent)
        self.setModal(True)
        self.resize(640, 560)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._row = row; self._recs = recs; self._drag_pos = None
        self._build_ui(); self._apply_styles()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_pos and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None; super().mouseReleaseEvent(e)

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        card = QFrame(); card.setObjectName("detailCard"); outer.addWidget(card)
        root = QVBoxLayout(card)
        root.setContentsMargins(28, 22, 28, 24); root.setSpacing(0)

        hdr = QHBoxLayout(); ic = QVBoxLayout(); ic.setSpacing(4)
        mode   = self._row.get("mode", "per_student")
        sid    = self._row.get("student_id")
        name   = str(self._row.get("student_name") or "").strip() or str(sid or "—")
        ay     = self._row.get("academic_year", "—")
        sem_n  = self._row.get("semester")
        sem_s  = "1st Semester" if sem_n == 1 else "2nd Semester" if sem_n == 2 else ""
        term   = f"{sem_s}  AY {ay}" if sem_s else ay
        risk_l = str(self._row.get("risk_label") or "—")
        score  = self._row.get("risk_score")
        logged = self._row.get("logged_at")
        ls     = (logged.strftime("%B %d, %Y  %H:%M")
                  if hasattr(logged, "strftime") else str(logged or "")[:16])

        hl = QLabel("Cohort Systemic Issues" if mode == "cohort" else name)
        hl.setObjectName("detailHeadline"); hl.setWordWrap(True)
        if mode != "cohort" and score:
            rc = ("#DC2626" if "high" in risk_l.lower() else
                  "#D97706" if ("moderate" in risk_l.lower()
                                or "medium" in risk_l.lower()) else "#16A34A")
            sl = QLabel(f"● {risk_l}  {float(score):.1f}% risk")
            sl.setStyleSheet(
                f"color:{rc}; font-size:12px; font-weight:600; background:transparent;")
            ic.addWidget(sl)
        ic.insertWidget(0, hl)
        for text, style in [
            (f"ID {sid}  ·  {term}",
             "color:#6B7280; font-size:11px; background:transparent;"),
            (f"Generated  {ls}" if ls else "",
             "color:#9CA3AF; font-size:10px; background:transparent;"),
        ]:
            if text:
                lbl = QLabel(text); lbl.setStyleSheet(style); ic.addWidget(lbl)
        hdr.addLayout(ic, 1)
        cb = QPushButton("✕"); cb.setObjectName("detailCloseBtn")
        cb.setFixedSize(28, 28); cb.setCursor(Qt.CursorShape.PointingHandCursor)
        cb.clicked.connect(self.reject)
        hdr.addWidget(cb, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(hdr); root.addSpacing(14)
        div = QFrame(); div.setFrameShape(QFrame.Shape.HLine)
        div.setStyleSheet("color:#9CA3AF;"); root.addWidget(div)
        root.addSpacing(12)

        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        host = QWidget(); host.setStyleSheet("background:transparent;")
        hl2 = QVBoxLayout(host); hl2.setContentsMargins(0, 0, 8, 0); hl2.setSpacing(4)
        if not self._recs:
            el = QLabel("No recommendation data available.")
            el.setStyleSheet(
                "color:#9CA3AF; font-size:12px; background:transparent;")
            el.setAlignment(Qt.AlignmentFlag.AlignCenter); hl2.addWidget(el)
        else:
            for i, rec in enumerate(self._recs):
                hl2.addWidget(_cohort_row(rec, i) if mode == "cohort"
                              else _rec_card(rec, i))
                if i < len(self._recs) - 1:
                    sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
                    sep.setStyleSheet("color:#9CA3AF;"); hl2.addWidget(sep)
        hl2.addStretch(); scroll.setWidget(host); root.addWidget(scroll, 1)
        root.addSpacing(12)
        br = QHBoxLayout()
        # NFR4: the AI's suggestions are advice only; the counselor records
        # the final decision here (interventions.review_decision).
        # Only AI suggestions are reviewed; a counselor's own record is not.
        if (self._row.get("intervention_id") is not None and self._recs
                and self._row.get("mode") != "manual"):
            dl = QLabel("Counselor decision:")
            dl.setStyleSheet("color:#374151; font-size:12px; font-weight:600;"
                             " background:transparent;")
            self._decision = QComboBox()
            self._decision.setObjectName("detailDecision")
            for text, value in self._DECISIONS:
                self._decision.addItem(text, value)
            current = self._row.get("review_decision")
            self._decision.setCurrentIndex(
                max(0, [v for _, v in self._DECISIONS].index(current)
                    if current in [v for _, v in self._DECISIONS] else 0))
            self._decision.currentIndexChanged.connect(self._save_decision)
            self._decision_msg = QLabel("")
            self._decision_msg.setStyleSheet(
                "color:#6B7280; font-size:11px; background:transparent;")
            br.addWidget(dl); br.addWidget(self._decision)
            br.addWidget(self._decision_msg)
        br.addStretch()
        cl = QPushButton("Close"); cl.setObjectName("detailCloseBottomBtn")
        cl.setFixedHeight(34); cl.setMinimumWidth(100)
        cl.setCursor(Qt.CursorShape.PointingHandCursor); cl.clicked.connect(self.reject)
        br.addWidget(cl); root.addLayout(br)

    _DECISIONS = [("Not reviewed yet", None), ("Accepted", "accepted"),
                  ("Accepted with changes", "modified"), ("Rejected", "rejected")]

    def _save_decision(self, _idx: int) -> None:
        from services.data_store import DataStore
        from services.interventions_service import set_review_decision
        value = self._decision.currentData()
        try:
            set_review_decision(DataStore.get().db_conn,
                                self._row["intervention_id"], value)
            self._row["review_decision"] = value
            self._decision_msg.setText("✓ Saved")
        except Exception as exc:
            try:
                DataStore.get().db_conn.rollback()
            except Exception:
                pass
            self._decision_msg.setText(f"⚠ Not saved: {exc}")

    def _apply_styles(self):
        self.setStyleSheet("""
            #detailCard { background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:16px; }
            #detailHeadline { color:#374151; font-size:16px; font-weight:bold;
                background:transparent; }
            #detailCloseBtn { background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:7px;
                color:#6B7280; font-size:13px; font-weight:bold; }
            #detailCloseBtn:hover { background:rgba(220, 38, 38, 0.15);
                border-color:rgba(220, 38, 38, 0.35); color:#DC2626; }
            #detailDecision { background:#FFFFFF; color:#111827;
                border:1px solid #E5E7EF; border-radius:8px;
                padding:4px 10px; min-width:170px; font-size:12px; }
            #detailCloseBottomBtn { background:#FFFFFF;
                border:1px solid #E5E7EF; border-radius:8px;
                color:#374151; font-size:12px; font-weight:600;
                padding:0 20px; }
            #detailCloseBottomBtn:hover { background:#F3F4F8;
                color:#374151; }
        """)