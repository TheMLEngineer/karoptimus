# The command line

Everything the window does, for people who like a terminal. How to install it is in [INSTALL.md](INSTALL.md).

## From the source

You need Python 3.12 or newer. This part runs on Linux, Windows and macOS. On Windows the folder is `.venv\Scripts` instead of `.venv/bin`.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[dev,gui]"
```

```bash
.venv/bin/karoptimus verify-detector
```

```bash
.venv/bin/karoptimus demo --out demo.zip
```

```bash
.venv/bin/karoptimus replay demo.zip
```

The demo uses made-up values and marks all of them as SYNTHETIC. `karoptimus list` shows the 71 tests. `karo` is the same command with a shorter name. Every command takes `--json`.

| Exit code | Meaning |
| --- | --- |
| 0 | no FAIL |
| 1 | a FAIL, a replay that differs, or no AI that fits |
| 2 | the detector missed a planted fault |
| 3 | stopped by the watchdog |
| 4 | own error, or a damaged bundle |
| 130 | stopped by you. Nothing was judged |

## Test a real machine

The first line adds the packages for the card and the language model. On Windows or macOS, write `windows` or `macos` instead of `linux`, and on a Mac `metal` instead of `vulkan`. Without that address, pip builds an AI engine that uses only the processor.

```bash
.venv/bin/pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan -e ".[linux,ai]"
```

```bash
.venv/bin/karoptimus run --level l1 --download-ref-model --bundle mine.zip
```

| Level | Tests | Time |
| --- | --- | --- |
| `l1` | the 14 most important ones | about 1 minute |
| `l2 --part Memory` | one part | minutes |
| `l3` | 67, with long holds and a heat run | about 1 hour |
| `l4` | the night shift | 8 hours |

`--download-ref-model` allows one download of 0.5 GB, a small open model with a pinned checksum. Without it, and without `--model`, the tests that need a model are skipped and say so. Save your work before `l3` and `l4`: they make the machine hot and loud. One test of the drive, SSD-06, writes tens of gigabytes. It stays out unless you add `--allow-heavy-write`.

```bash
.venv/bin/karoptimus report mine.zip --out mine.html
```

```bash
.venv/bin/karoptimus pulse
```

`karoptimus check` is the same as `run --level l1`, and `karoptimus probe` tells what a machine says about itself without any load. Each bundle also holds `ocptv.jsonl`, the same measurements in the open [OCP Test & Validation](https://github.com/opencomputeproject/ocp-diag-core) format. Our own words stand there as metadata under `karoptimus`.

`pulse` is the check of 30 seconds that compares today with the days before.

## The AI that fits

```bash
.venv/bin/karoptimus match --report mine.zip
```

It knows 55 language models for chat, code, reasoning and pictures as input, and 15 more for images, sound, video and search. Each entry has its license, its size and the SHA-256 of its file. The speed of a language model is a forecast from the measured memory speed. For the other kinds the fit is calculated, and where nobody has measured a speed, none is named. `setup --report mine.zip` tries the model that fits, with four gates, and downloads only with `--download`.

11 of the 55 are models whose refusals other people have taken out. They stay hidden until you ask for them, with a switch in the window or `--include-unfiltered`. Three of the 15 others, Kokoro, ACE-Step and LTX-Video, have no engine of their own in AI Studio, so it doesn't list them (Karo speaks with Kokoro, though), and `karoptimus guide` says how their makers run them.

## Karo

```bash
.venv/bin/karoptimus karo --report mine.zip --download --prompt "What does the NOTE mean?"
```

`--download` fetches Qwen3 4B (2.5 GB), or Qwen3 1.7B (1.3 GB) if less than 6 GB of the card are free. The lessons need no model and no download: `--teach map` draws the way from the plug to the answer with your own numbers, and `analogy`, `why`, `apps` and `quiz` do the rest.

Karo answers in the language of the question: English, Hindi or Hinglish. `--tts karo` reads the answer aloud with the app's own voice, and `--tts-out answer.wav` writes it into a file. The names of `--tone` from older versions still work and all mean the one voice of today.

Karo's facts come from the database of your reports. A number in your question is never a source: if it's wrong, Karo says what was measured. A sentence with a number that wasn't measured is left out.

## Many servers

```bash
karo fleet check inventory.toml --read-only
```

What that needs, what it does and how far it was tested: [FLEET.md](FLEET.md).

## The window

```bash
.venv/bin/pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan -e ".[linux,ai,gui]"
```

```bash
.venv/bin/karoptimus-gui
```

## What goes over the network

KarOptimus sends no report and no measurement anywhere, see the [privacy policy](PRIVACY.md). Every check asks `www.cloudflare.com` and `www.google.com` for the time, to see whether this machine's clock is right (SYS-06). The network tests load a public file from PyPI, and models come from Hugging Face when you ask for one. On a PC, the program that draws the window (Flet) comes from GitHub when a window from the source opens for the first time.

With `--offline`, `run` and `pulse` send not one packet. SYS-06 then compares only the versions of driver, system and engine and says that the clock was left out, and the network tests say `NOT_CHECKED`. The window has the same switch in its settings.

## Share a bundle

A bundle holds no user name, no computer name and no serial number. It does name the programs that hold memory, so have a look before you share it, or run with `--no-program-names`. [CONTRIBUTE_REPORT.md](CONTRIBUTE_REPORT.md) says what else is in it.

## The rated speed of the memory, optional

It can only be read by root. If you want that comparison, a small helper prints it. It only reads, and KarOptimus never starts it by itself:

```bash
sudo .venv/bin/karoptimus-sysprobe > ~/.local/state/karoptimus/sysprobe.json
```

## Tests

```bash
.venv/bin/pytest -q
```

They run without a graphics card, on Linux, Windows and macOS with Python 3.12 and 3.14, for every change. On a machine with an NVIDIA card, `pytest -m hardware` runs the live tests too, in about 10 minutes, and `pytest -m live` uses real models and a real browser. `tools/sabotage.py` breaks a copy of the code in ten places and checks that the tests notice.

## What a verdict means

An OK says that these tests found nothing in this time, and the report says how much was checked and how long. It's no promise about the rest. A replay proves that the verdict follows from the measurements in the bundle. It doesn't prove that the measurements are true.
