from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from services.data_store import DataStore
from services.merge_engine import MergeEngine


# =====================================
# MERGE WORKER THREAD
# =====================================

class _MergeWorker(QThread):
    finished = pyqtSignal(object)
    error    = pyqtSignal(str)

    def run(self):
        try:
            store  = DataStore.get()
            result = MergeEngine.merge(store.portals)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


# =====================================
# OFFICE DATA LOADER
# =====================================

# Offices whose data reaches the merge only through the database, because
# they upload from their own portals on their own accounts.
OFFICE_PORTAL_KEYS = ("mis", "sao", "registrar")


class _OfficeDataLoader(QThread):
    """
    Reads the data each office saved to the database, for the merge.

    Guidance admin only: it refuses for any other account. Returns
    {portal_key: {"headers", "rows", "table"} or None if nothing saved}.
    """
    finished = pyqtSignal(object)
    error    = pyqtSignal(str)

    def __init__(self, keys=OFFICE_PORTAL_KEYS):
        super().__init__()
        self._keys = tuple(keys)

    def run(self):
        from services.auth_service import AuthService
        if not AuthService.is_admin():
            self.error.emit("Only the Guidance admin can load other "
                            "offices' data.")
            return
        try:
            from services.database_service import DatabaseService
            out = {}
            with DatabaseService() as db:
                if db._conn is None:
                    self.error.emit("Could not connect to the database.")
                    return
                for key in self._keys:
                    try:
                        res = db.pull_data(key)
                    except Exception as exc:
                        # A missing table means that office never saved.
                        db._conn.rollback()
                        print(f"[OfficeDataLoader] {key}: {exc}")
                        res = {"success": False}
                    if res.get("success") and res.get("rows"):
                        out[key] = {"headers": res["headers"],
                                    "rows":    res["rows"],
                                    "table":   res.get("table", "")}
                    else:
                        out[key] = None
            self.finished.emit(out)
        except Exception as exc:
            self.error.emit(str(exc))
