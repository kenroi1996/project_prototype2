"""Background check of the local Ollama server used by the AI advisor."""
import json
import urllib.request

from PyQt6.QtCore import QThread, pyqtSignal


class LlmStatusWorker(QThread):
    """Emits result(state, detail): state is 'ready', 'missing' or 'offline'.

    Calls GET <url>/api/tags, which lists installed models without loading
    one, so the check is fast and does not use the GPU/CPU for generation.
    """
    result = pyqtSignal(str, str)

    def __init__(self, base_url: str, model: str, timeout: float = 2.5):
        super().__init__()
        self._url = base_url.rstrip("/") + "/api/tags"
        self._model = model
        self._timeout = timeout

    def run(self):
        try:
            with urllib.request.urlopen(self._url, timeout=self._timeout) as resp:
                data = json.loads(resp.read().decode("utf-8") or "{}")
            names = [m.get("name", "") for m in data.get("models", [])]
            want = self._model.split(":")[0]
            if any(n == self._model or n.split(":")[0] == want for n in names):
                self.result.emit("ready", f"{self._model} is installed")
            else:
                self.result.emit("missing",
                                 f"Ollama is running, but {self._model} is not installed "
                                 f"(run: ollama pull {self._model})")
        except Exception as exc:
            self.result.emit("offline", f"Cannot reach Ollama at {self._url}: {exc}")
