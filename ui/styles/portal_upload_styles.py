from __future__ import annotations


def build_portal_upload_stylesheet(accent: str) -> str:
    return f"""
            #portalModelCard {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 12px;
            }}
            #portalModelStatus {{
                color: #16A34A;
                font-weight: bold;
                font-size: 12px;
            }}
            #portalSemesterPill {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px;
                color: #111827;
                font-size: 12px;
                padding: 8px 14px;
            }}
            #portalCard {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 14px;
            }}
            #portalCardTitle {{
                color: #6B7280;
                font-size: 11px;
                font-weight: bold;
                letter-spacing: 1px;
            }}
            #portalOfficeName {{
                font-size: 16px;
                font-weight: bold;
                color: #111827;
            }}
            #portalOfficeDesc {{
                color: #6B7280;
                font-size: 12px;
            }}
            #portalStatusBadge {{
                background-color: #FFFFFF;
                border: 1px solid {accent};
                border-radius: 12px;
                color: {accent};
                font-size: 11px;
                font-weight: 600;
                padding: 5px 12px;
            }}
            #portalUploadZone {{
                background-color: #FFFFFF;
                border: 2px dashed #E5E7EF;
                border-radius: 12px;
            }}
            #portalUploadIcon {{
                font-size: 32px;
            }}
            #portalUploadTitle {{
                font-size: 14px;
                font-weight: bold;
                color: #111827;
            }}
            #portalUploadHint {{
                color: #6B7280;
                font-size: 12px;
            }}
            #portalBrowseBtn {{
                background-color: #4F46E5;
                border: none;
                border-radius: 10px;
                color: #FFFFFF;
                font-size: 12px;
                font-weight: 600;
                padding: 10px 20px;
            }}
            #portalBrowseBtn:hover {{
                background-color: #4338CA;
            }}
            #portalClearBtn {{
                background-color: rgba(220, 38, 38, 0.08);
                border: 1px solid rgba(220, 38, 38, 0.25);
                border-radius: 8px;
                color: #DC2626;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 16px;
            }}
            #portalClearBtn:hover {{
                background-color: rgba(220, 38, 38, 0.18);
            }}
            #portalViewBtn {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px;
                color: #111827;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 16px;
            }}
            #portalViewBtn:hover:enabled {{
                background-color: #F3F4F8;
            }}
            #portalViewBtn:disabled {{
                color: #9CA3AF;
                border-color: #E5E7EF;
            }}
            #portalEditBtn {{
                background-color: rgba(79, 70, 229, 0.12);
                border: 1px solid rgba(79, 70, 229, 0.35);
                border-radius: 8px;
                color: #4F46E5;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 16px;
            }}
            #portalEditBtn:hover:enabled {{
                background-color: rgba(79, 70, 229, 0.22);
            }}
            #portalEditBtn:disabled {{
                color: #9CA3AF;
                border-color: #E5E7EF;
                background-color: #FFFFFF;
            }}
            #portalStatValue {{
                font-size: 26px;
                font-weight: 700;
                color: #111827;
            }}
            #portalStatLabel {{
                color: #4B5563;
                font-size: 12px;
                font-weight: 600;
            }}
            #portalFieldPill {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 14px;
                color: #374151;
                font-size: 11px;
                padding: 6px 12px;
            }}
            #portalHistoryRow {{
                border-top: 1px solid #E5E7EF;
            }}
            #portalHistoryName {{
                color: #111827;
                font-size: 13px;
            }}
            #portalHistoryMeta {{
                color: #6B7280;
                font-size: 11px;
            }}
            #portalHistorySuccess {{
                color: #16A34A;
                font-size: 11px;
            }}
            #portalHistoryWarning {{
                color: #D97706;
                font-size: 11px;
            }}
            QPushButton#portalHistoryViewBtn {{
                background-color: rgba(79, 70, 229, 0.10);
                border: 1px solid rgba(79, 70, 229, 0.35);
                border-radius: 7px; color: #4338CA;
                font-size: 11px; font-weight: 600;
                padding: 4px 14px; margin-right: 10px;
            }}
            QPushButton#portalHistoryViewBtn:hover {{
                background-color: rgba(79, 70, 229, 0.20);
            }}
            QMessageBox {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 12px;
            }}
            QMessageBox QLabel {{
                color: #374151;
                font-size: 13px;
                background: transparent;
            }}
            QMessageBox QPushButton {{
                background-color: #FFFFFF;
                border: 1px solid #E5E7EF;
                border-radius: 8px;
                color: #374151;
                font-size: 12px;
                font-weight: 600;
                padding: 8px 20px;
                min-width: 70px;
            }}
            QMessageBox QPushButton:hover {{
                background-color: #F3F4F8;
            }}
            QMessageBox QPushButton[default="true"] {{
                background-color: #DC2626;
                border: none;
                color: white;
            }}
            QMessageBox QPushButton[default="true"]:hover {{
                background-color: rgba(220, 38, 38, 0.85);
            }}
        """