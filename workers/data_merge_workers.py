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
