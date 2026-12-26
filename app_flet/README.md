# The window

One window for Linux, Windows and macOS, made with [Flet](https://flet.dev). It shows what the engine says and decides nothing itself. On a narrow screen the menu moves to the bottom.

```bash
.venv/bin/pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan -e ".[linux,ai,gui]"
```

```bash
.venv/bin/karoptimus-gui
```

With the first start, Flet fetches its window program from GitHub, once. Real tests run on Linux so far. Everywhere else the window opens reports and finds the AI that fits.

| Screen | What it does |
| --- | --- |
| Choose | starts a check, from 3 minutes to 8 hours, or leads to an AI in one go |
| Live run | progress, the proof of the detector, heat, power and clock, and Cancel |
| Report | the verdict, what to do, all tests with three filters, export, `report.html` |
| AI | the models that fit with their speed, your own file, download, the four gates |
| Karo | the assistant with the proof that nothing leaves, "Unload Model", and Pulse |

| File | What stands in it |
| --- | --- |
| `state.py` | what the window shows. Knows no Flet |
| `jobs.py` | long work as a process of its own, and the mailbox for its news. Knows no Flet |
| `control.py` | what each button does. Knows no Flet |
| `screens.py`, `look.py`, `main.py` | the drawing |

`tests/test_gui_state.py` tests everything that knows no Flet, without a screen. `python tools/gui_smoke.py REPORT.zip FOLDER --real` opens the real window, presses the buttons and takes pictures.
