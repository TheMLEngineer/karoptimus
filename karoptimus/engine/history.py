"""What this machine did before: one small JSON file, kept on this machine and never part of a bundle.

Only clean runs count as a reference: the detector was verified, the watchdog didn't stop, nothing failed.
"""

import json
import os
import uuid
from pathlib import Path

from karoptimus.engine.baseline import baseline_ref

KEEP = 200


def default_path() -> Path:
    if folder := os.environ.get("KAROPTIMUS_STATE"):
        return Path(folder) / "history.json"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "karoptimus/history.json"


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or default_path()
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            self.machine_id, self.runs = str(stored["machine_id"]), list(stored["runs"])
        except (OSError, ValueError, KeyError, TypeError):
            self.machine_id, self.runs = str(uuid.uuid4()), []

    def _clean(self) -> list[dict]:
        return [run for run in self.runs if run.get("clean")]

    def reference(self, name: str, higher_is_better: bool = True) -> float | None:
        return baseline_ref([run["values"][name] for run in self._clean() if name in run["values"]], higher_is_better)

    def lowest(self, name: str) -> float | None:
        """For values with a floor, such as a fan at rest."""
        return min((run["values"][name] for run in self._clean() if name in run["values"]), default=None)

    def last_versions(self) -> dict[str, str] | None:
        return next((run["versions"] for run in reversed(self._clean()) if run.get("versions")), None)

    def add(self, started_utc: str, clean: bool, values: dict[str, float], versions: dict[str, str]) -> None:
        """Written to a second file first, so that a power cut leaves the old one or the new one, never half of it."""
        self.runs = [*self.runs, {"started_utc": started_utc, "clean": clean, "values": values,
                                  "versions": versions}][-KEEP:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        beside = self.path.with_suffix(".new")
        beside.write_text(json.dumps({"machine_id": self.machine_id, "runs": self.runs}, indent=1), encoding="utf-8")
        beside.replace(self.path)
