"""Android, from inside an app. An app sees itself, the battery, the state of heat and its own storage, and little else.
What the sandbox hides is said by name (`SANDBOX`) and never guessed.

An app has no home folder, only a storage of its own. Flet names it, and everything that KarOptimus keeps goes there.
"""

import os


def move_in() -> None:
    """Models, history and scratch files go into the app's own storage. Whoever set these names before is respected."""
    if home := os.environ.get("FLET_APP_STORAGE_DATA"):
        os.environ["HOME"] = home
        os.environ.setdefault("XDG_CACHE_HOME", os.path.join(home, "cache"))
        os.environ.setdefault("XDG_STATE_HOME", os.path.join(home, "state"))


move_in()
