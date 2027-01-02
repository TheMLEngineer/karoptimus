# The window

One window for Linux, Windows, macOS and Android, made with [Flet](https://flet.dev). It shows what the engine says and decides nothing itself. A wide window has its three spaces on the left, a narrow one at the bottom.

```bash
.venv/bin/pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan -e ".[linux,ai,gui]"
```

```bash
.venv/bin/karoptimus-gui
```

With the first start, Flet fetches its window program from GitHub, once. It has been opened on Linux only so far.

| Space | What it does |
| --- | --- |
| Health | one button for the quick check, `More checks` for the long ones, the live run with a ring and one `Cancel`, then the result: four rings, one card for each number, and three AI models that fit |
| AI Studio | `Discover` with `Get` and `Open`, `My Models`, and a tab for each open model: chat, pictures, clips, or recordings into text. Everything runs on this computer |
| Karo | the assistant that knows the report, the System Map, and four short lessons |
| Settings | offline mode, the schedule, unfiltered models, light colors, privacy |

`Inspect Engineering Proof` below a result opens all tests, the proof of the detector, the curves, `report.html`, and the export without the names of your programs.

`Get` fetches the model and the engine that runs it, and checks the SHA-256 of both. Only one model holds the graphics card at a time, and a health check frees it first.

| File | What stands in it |
| --- | --- |
| `state.py` | what the window shows. Knows no Flet |
| `jobs.py` | long work as a process of its own, or as a thread on a phone, and the mailbox for its news. Knows no Flet |
| `library.py` | the models: what fits, the queue behind `Get`, what is installed. Knows no Flet |
| `workspace.py` | the open models: what each tab holds and does. Knows no Flet |
| `control.py` | what each button does. Knows no Flet |
| `look.py` | colors, letters, buttons, cards, rings, sheets |
| `main.py`, `space.py`, `health.py`, `studio.py`, `karo.py`, `lessons.py`, `sheets.py` | the drawing |
| `awake.py` | on a phone: keeps the screen on during a check, and a download going behind other apps |

`tests/test_gui_state.py` and `tests/test_studio.py` test everything that knows no Flet, without a screen. `python tools/gui_smoke.py REPORT.zip FOLDER --real` opens the real window, presses the buttons and takes pictures.
