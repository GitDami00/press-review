import json
import datetime
from pathlib import Path
from typing import Dict, Any


class HistoryTracker:
    def __init__(self, history_file_path: Path):
        self.file_path = history_file_path
        self.history: Dict[str, Any] = {}
        self._load()

    def _load(self):
        if self.file_path.exists():
            try:
                with open(self.file_path, "r", encoding="utf-8") as f:
                    self.history = json.load(f)
            except Exception as e:
                print(f"[HistoryTracker] Errore lettura archivio storico: {e}")
                self.history = {}
        else:
            self.history = {}

    def is_seen(self, item_id: str) -> bool:
        return item_id in self.history

    def mark_seen(self, item_id: str, meta: str = ""):
        self.history[item_id] = {
            "seen_at": datetime.datetime.now().isoformat(),
            "meta": meta[:150]
        }

    def save(self):
        # Rimuovi voci più vecchie di 30 giorni
        cutoff = datetime.datetime.now() - datetime.timedelta(days=30)
        filtered = {}
        for k, v in self.history.items():
            try:
                seen_dt = datetime.datetime.fromisoformat(v.get("seen_at", ""))
                if seen_dt >= cutoff:
                    filtered[k] = v
            except Exception:
                filtered[k] = v

        self.history = filtered
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(self.history, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[HistoryTracker] Errore salvataggio cronologia: {e}")
