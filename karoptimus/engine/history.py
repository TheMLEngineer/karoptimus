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
            self.starts: dict[str, bool] = dict(stored.get("starts", {}))
        except (OSError, ValueError, KeyError, TypeError):
            self.machine_id, self.runs, self.starts = str(uuid.uuid4()), [], {}
        self.before = self._mark()      # how the run before this one ended

    # ---- Did the last run come to its end? ----

    def _mark_path(self) -> Path:
        return self.path.with_name("last-run.json")

    def _mark(self) -> dict | None:
        try:
            mark = json.loads(self._mark_path().read_text(encoding="utf-8"))
            return {"ended": bool(mark["ended"]), "running_test": str(mark["running_test"])}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def mark(self, running_test: str, ended: bool = False) -> None:
        """On the drive before a test begins, so that a frozen machine still tells which test it was."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._mark_path(), "w", encoding="utf-8") as file:
            json.dump({"ended": ended, "running_test": running_test}, file)
            file.flush()
            os.fsync(file.fileno())

    # ---- How often did the machine start well? ----

    def start(self, boot: str, clean: bool) -> None:
        """One start counts once. If any run after it found a fault, it wasn't clean."""
        self.starts[boot] = clean and self.starts.get(boot, True)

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
        stored = {"machine_id": self.machine_id, "runs": self.runs, "starts": dict(list(self.starts.items())[-KEEP:])}
        beside.write_text(json.dumps(stored, indent=1), encoding="utf-8")
        beside.replace(self.path)
