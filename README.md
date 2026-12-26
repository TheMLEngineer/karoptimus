# KarOptimus

**A computer can count wrong without telling anybody. A tool that looks for that can be broken too, and then it says "all fine" forever.** KarOptimus proves its own detector first, in every run: it plants four faults, and if it misses one, it gives no verdict. Only then does it test the machine, say which AI model fits, and forecast how fast that model will write. Everything goes into one file, and anybody can judge that file again and must reach the same verdict, byte by byte.

It runs on your own machine with Linux, Windows or macOS, on the command line or in a window. It needs no root and uploads nothing. License: Apache-2.0.

**How real is that?** The numbers below come from one laptop with Linux and an RTX 4090. Windows and macOS ran only on GitHub's virtual machines, without a graphics card or with a small one. No real PC with Windows and no real Mac has been tested yet.

[Install](docs/INSTALL.md) · [Sample report from a real run](docs/sample_rtx4090_report.html) · [Case study: is the speed forecast true?](docs/case-studies.md) · [Every module explained](docs/EXPLAIN.md) · [The spec](spec/MASTER_SPEC_MATRIX.md) · [What is proven, with commands](STATE.md)

## What was measured

On one laptop: Intel Core i9-14900HX, NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB, Ubuntu 26.04. December 25 and 26, 2026.

| What | Result |
| --- | --- |
| Own detector | 4 of 4 planted faults caught: `VERIFIED` |
| Graphics memory, speed (VRAM-04) | 505.8 GB/s, 88% of the rated 576 GB/s |
| Graphics memory, faults (VRAM-02) | 10.5 GB written, held and compared, 0 wrong bits |
| Graphics compute (GPU-01) | 45 of 45 matrix products right, checked with Freivalds' method |
| Link to the card (PCIE-03) | 79% there and 82% back, of 15.75 GB/s |
| Speed of Qwen3 14B, forecast before the download | 43.0 tokens/s |
| Speed of Qwen3 14B, measured | 52.2 tokens/s, so the forecast was 21% too careful ([why](docs/case-studies.md)) |
| The same forecast after Qwen3 4B had run here once | 49.3 tokens/s, and 52.0 measured after it: 5.5% apart |
| Check at every start (Pulse) | 5.4 s |
| Karo, the assistant (NIC-05) | 0 connections beyond the machine, and the planted one was seen |
| Quick run of the 14 most important tests | 13 OK, 1 NOTE: the processor slowed itself down because of heat |

The sample report is a second quick run, made on December 26 with the finished version: 505.1 GB/s, 42 of 42 products right, and one more NOTE, because KarOptimus itself had changed since the run before.

**How far this goes.** All of it comes from one machine. The spec wants ten before a mark counts as confirmed, so this is 1 of 10, and every mark is still a proposal. No broken machine has been tested, only planted faults.

## How it works

1. **Plant, then measure.** Each of the 71 tests first plants a fault of its own and must catch it. Without that, the test gives no verdict.
2. **Measure and judge apart.** The probes only write down raw values. A small judge without any side effect, less than 60 lines at its core, compares them with marks from [one file](karoptimus/registry/tests_catalog.yaml).
3. **A missing value is never an OK.** Where a machine can't tell, the report says `NOT_CHECKED` with the reason.
4. **A watchdog looks on** at heat, battery, memory and drive, up to ten times a second. It also stops the run when a sensor falls silent.
5. **Replay.** The bundle holds the log, the marks and the report. `karoptimus replay` judges again from the log. One changed bit is refused. With every push, GitHub replays the same bundles on Linux, Windows and macOS, among them one packed with gzip, and all three must reach the same SHA-256.
6. **Forecast.** The speed of a model follows from the memory speed that was measured, the size of the model and the length of the chat.
7. **Karo** explains the report with a small model in a process of its own. That process ends before every test, so it can't hold memory that is being tested. What stands below its answer comes straight from the report.

<details>
<summary>The whole flow as a chart</summary>

![Flow chart of KarOptimus, from the choice of the test to the report](spec/KarOptimus-flow-chart.png)

</details>

## Install

One line with `uvx` runs the quick check and leaves nothing behind. [docs/INSTALL.md](docs/INSTALL.md) has it for all three systems, together with the window, the AI and the SHA-256 of each file.

## Try it from the source

You need Python 3.12 or newer. This part runs on Linux, Windows and macOS. On Windows the folder is `.venv\Scripts` instead of `.venv/bin`.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[dev]"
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

The demo uses made-up values and marks all of them as SYNTHETIC. `karoptimus list` shows the 71 tests. Every command takes `--json`.

| Exit code | Meaning |
| --- | --- |
| 0 | no FAIL |
| 1 | a FAIL, a replay that differs, or no AI that fits |
| 2 | the detector missed a planted fault |
| 3 | stopped by the watchdog |
| 4 | own error, or a damaged bundle |
| 130 | stopped by you. Nothing was judged |

## Test a real machine

The first line adds the packages for the card and the language model. On Windows or macOS, write `windows` or `macos` instead of `linux`, and on a Mac `metal` instead of `vulkan`. On Windows the programs are in `.venv\Scripts\`, not in `.venv/bin/`.

```bash
.venv/bin/pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan -e ".[linux,ai]"
```

Without that address, pip builds an AI engine that uses only the processor.

```bash
.venv/bin/karoptimus run --level l1 --download-ref-model --bundle mine.zip
```

| Level | Tests | Time |
| --- | --- | --- |
| `l1` | the 14 most important ones | about 1 minute |
| `l2 --part Memory` | one part | minutes |
| `l3` | 67, with long holds and a heat run | about 1 hour |
| `l4` | the night shift | 8 hours |

`--download-ref-model` allows one download of 0.5 GB, a small open model with a pinned checksum. Without it, and without `--model`, the tests that need a model are skipped and say so. Save your work before `l3` and `l4`: they make the machine hot and loud.

```bash
.venv/bin/karoptimus report mine.zip --out mine.html
```

```bash
.venv/bin/karoptimus match --report mine.zip
```

```bash
.venv/bin/karoptimus karo --report mine.zip --download --prompt "What does the NOTE mean?"
```

```bash
.venv/bin/karoptimus pulse
```

The same in a window:

```bash
.venv/bin/pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan -e ".[linux,ai,gui]"
```

```bash
.venv/bin/karoptimus-gui
```

![The window with the report of a real run](docs/window.png)

`setup --report mine.zip` tries the model that fits, with four gates. It downloads only with `--download`. For Karo, `--download` fetches Qwen3 4B (2.5 GB), or Qwen3 1.7B (1.3 GB) if less than 6 GB of the card are free.

Your bundle contains no user name, no computer name and no serial number. It does name the programs that hold memory on the card, so have a look before you share it. In the sample report above these names are replaced.

KarOptimus sends no report and no measurement anywhere. Every check asks `www.cloudflare.com` and `www.google.com` for the time, to see whether this machine's clock is right (SYS-06). The network tests load a public file from PyPI, and models come from Hugging Face when you ask for one.

The rated speed of the memory modules can only be read by root. If you want that comparison, a small helper prints it. It only reads, and KarOptimus never starts it by itself:

```bash
sudo .venv/bin/karoptimus-sysprobe > ~/.local/state/karoptimus/sysprobe.json
```

## What a verdict means

An OK says that these tests found nothing in this time, and the report says how much was checked and how long. It's no promise about the rest. A replay proves that the verdict follows from the measurements in the bundle. It doesn't prove that the measurements are true.

## What isn't built yet

- A finished Android app. GitHub builds an `.apk` and an `.aab` on the branch `milestone-5`, signed with a debug key, and it has run on an emulator with Android 17, see [STATE.md](STATE.md). No real phone has run it yet, and it isn't on Google Play. [docs/ANDROID_RELEASE.md](docs/ANDROID_RELEASE.md) says what is missing.
- A real PC with Windows and a real Mac. What GitHub's virtual machines can't show is unproven there: heat, battery, fans, drive health and the graphics card.
- Signed files. The SHA-256 of a release shows that a file arrived whole, not who made it.
- Cards that aren't from NVIDIA are seen on Windows and macOS, but nobody has tried one. Linux doesn't use them.
- GPU-05, which needs a program that the engine's Python package doesn't contain. It says `NOT_CHECKED`, and so does AI-07 as long as `llama-server` isn't installed.
- The website check and signed bundles.

## Tests

```bash
.venv/bin/pytest -q
```

About 2,090 tests run without a graphics card, on Linux, Windows and macOS with Python 3.12 and 3.14, for every change. On a machine with an NVIDIA card, `pytest -m hardware` runs the live tests too, in about 7 minutes. `tools/sabotage.py` breaks a copy of the code in ten places and checks that the tests notice.

## Who did what

Karthikeyan Muthu designed KarOptimus with AI help: the goal, the 71 tests, the planted faults and the marks. A review board approved the spec, and Karthikeyan gave the go-ahead for each milestone. Claude, an AI, wrote the code, the tests and these pages. Where the spec was silent, Claude chose, and [STATE.md](STATE.md) lists each choice.
