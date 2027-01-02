"""Where the packaged apps begin, on Android and on computers. `flet build` looks for a file of this name. From an
installed package use `karoptimus-gui`."""

from karoptimus.shells.app.main import start

if __name__ == "__main__":      # a process that this app starts may load this file too, and must not open a window
    start()
