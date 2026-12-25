"""What this machine did on earlier days. Only clean runs are kept, because only they can be a best day.

One small JSON file in the user's own state folder. It stays on this machine and is never part of a bundle.
"""

import json
import os
import secrets
from pathlib import Path

from karoptimus.engine.baseline import baseline_ref

KEPT = 200


def default_path() -> Path:
    base = os.environ.get("KAROPTIMUS_STATE") or os.environ.get("XDG_STATE_HOME")
    return Path(base or Path.home() / ".local" / "state") / "karoptimus" / "history.json"


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or default_path()
        self.machine_id, self.runs = f"m-{secrets.token_hex(4)}", []
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            self.machine_id, self.runs = str(stored["machine_id"]), list(stored["runs"])
        except FileNotFoundError:
            pass    # the first day
        except (ValueError, KeyError, TypeError):
            # A damaged file is set aside and not overwritten. The day then counts as the first one.
            self.path.replace(self.path.with_suffix(".damaged"))

    def reference(self, name: str, higher_is_better: bool = True) -> float | None:
        """The best day for one value, or None on the first day."""
        found = [run["values"][name] for run in self.runs if isinstance(run["values"].get(name), int | float)]
        return baseline_ref(found, higher_is_better)

    def reference_lowest(self, name: str) -> float | None:
        """The lowest value of all clean runs, for values that only have a floor."""
        return min((run["values"][name] for run in self.runs if name in run["values"]), default=None)

    def last_versions(self) -> dict | None:
        return self.runs[-1]["versions"] if self.runs else None

    def add(self, started_utc: str, versions: dict, values: dict) -> None:
        """Only for a clean run: detector verified, no stop, no FAIL. The caller checks that."""
        self.runs = [*self.runs, {"started_utc": started_utc, "versions": versions, "values": values}][-KEPT:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps({"machine_id": self.machine_id, "runs": self.runs}, indent=1), encoding="utf-8")
        new.replace(self.path)      # a crash leaves the old file or the new one, never half of one
