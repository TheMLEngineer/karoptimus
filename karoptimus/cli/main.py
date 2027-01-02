"""The command line stands in karoptimus/shells/cli.py. Checks on a schedule that an older version set up on somebody's
computer still start this file, so it stays."""

from karoptimus.shells.cli import entry, main  # noqa: F401

if __name__ == "__main__":
    entry()
