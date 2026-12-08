"""Tiny JSON state store for Tetrascope (watchlist, snapshots, alerts, caches).

Everything lives under the data directory so the repo stays clean and the
state survives restarts. Writes are atomic (temp file + rename).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JsonStore:
    def __init__(self, data_dir: str) -> None:
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)

    def _path(self, name: str) -> str:
        return os.path.join(self.data_dir, name)

    def load(self, name: str, default):
        path = self._path(name)
        if not os.path.exists(path):
            return default
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return default

    def save(self, name: str, value) -> None:
        path = self._path(name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(value, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)

    # -- alerts -------------------------------------------------------
    def add_alert(self, alert: dict, max_alerts: int = 200) -> dict:
        alerts = self.load("alerts.json", [])
        alert = dict(alert)
        alert.setdefault("created_at", utcnow_iso())
        alerts.insert(0, alert)
        self.save("alerts.json", alerts[:max_alerts])
        return alert

    def alerts(self) -> list[dict]:
        return self.load("alerts.json", [])
