# KarOptimus

A computer can count wrong without telling anybody. KarOptimus looks for that before you run an AI on it. **It tests real machines with Linux and an NVIDIA card. Windows, macOS and Android come later.**

Designed by Karthikeyan Muthu with AI help. The code was written by Claude, an AI.

## What works today

- **It tests a real Linux machine:** processor, main memory, graphics card, drive, link, battery, cooling, network, and a small language model on the card. Each of the 71 tests first plants a fault of its own, and without catching it there is no verdict.
- **It watches the machine while it works.** Heat, battery, memory and drive space are read up to ten times a second, and a limit or a silent sensor ends the run.
- **It proves its own detector first.** Four faults are planted: a flipped bit in a real matrix product, a real delay, a changed byte in a real file, and a false sensor reading (simulated, nothing is heated). All four must be caught, and the same checks must stay quiet on clean data.
- **It judges measurements for 71 tests** with marks that are written down in [one file](karoptimus/registry/tests_catalog.yaml). A missing value is never an OK. If a machine can only give less evidence, the line must say so and gets marks of its own.
- **It can stop a run** when a limit is crossed, and also when no sensor answers.
- **It says which AI fits**, from the memory and the speed that were measured on this machine, fetches the model with a checked SHA-256 if you want that, and tries it with four gates.
- **Karo answers questions about a report.** It's a small model on your own machine, and it proves that no connection was open while it answered. It can be wrong. What stands below its answer comes straight from the report.
- **Pulse** compares the machine with its best day, in less than 30 seconds.
- **It writes a page for people,** one HTML file that loads nothing.
- **It writes everything down**, so that anybody can replay a run and must reach the same verdict, byte by byte.

## What isn't built yet

- The adapters for Windows, macOS and Android, and for cards that aren't from NVIDIA.
- GPU-05, which needs a program that the engine's Python package doesn't contain. It says NOT_CHECKED.
- The app with a window, the website check and signed bundles.

Every mark is still a proposal. It has run on one laptop, and no broken machine has been tested with it.

## Try it

You need Python 3.12 or newer.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[dev]"
```

On Windows the folder is `.venv\Scripts` instead of `.venv/bin`.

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

## Test a real machine

This needs Linux. The first line adds the packages for the card and the language model.

```bash
.venv/bin/pip install -e ".[linux,ai]"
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

`--download-ref-model` allows one download of 0.5 GB, a small open model with a pinned checksum. Without it, and without `--model`, the tests that need a model are skipped and say so. Nothing is uploaded, and nothing needs root. Save your work before `l3` and `l4`: they make the machine hot and loud.

```bash
.venv/bin/karoptimus report mine.zip --out mine.html
```

```bash
.venv/bin/karoptimus match --report mine.zip
```

```bash
.venv/bin/karoptimus karo --report mine.zip --prompt "What does the NOTE mean?"
```

```bash
.venv/bin/karoptimus pulse
```

`setup --report mine.zip` tries the model that fits. It downloads only with `--download`, and the size is shown before.

Your bundle contains no user name, no computer name and no serial number. It does name the programs that hold memory on the card, so have a look before you share it.

The rated speed of the memory modules can only be read by root. If you want that comparison, a small helper prints it. It only reads, and KarOptimus never starts it by itself:

```bash
sudo .venv/bin/karoptimus-sysprobe > ~/.local/state/karoptimus/sysprobe.json
```

## What a verdict means

An OK says that these tests found nothing in this time, and the report says how much was checked and how long. It's no promise about the rest. A replay proves that the verdict follows from the measurements in the bundle. It doesn't prove that the measurements are true.

## Read more

- [docs/EXPLAIN.md](docs/EXPLAIN.md) explains every module from the ground up.
- [spec/MASTER_SPEC_MATRIX.md](spec/MASTER_SPEC_MATRIX.md) is the approved spec.
- [ROADMAP.md](ROADMAP.md) lists the six milestones.
- [STATE.md](STATE.md) lists the steps, the decisions and the board's answers.

## Tests

```bash
.venv/bin/pytest -q
```

On a machine with an NVIDIA card, `pytest -m hardware` runs the live tests too, in about 7 minutes.

`tools/sabotage.py` breaks a copy of the code in ten places and checks that the tests notice. It takes a few minutes.

License: [Apache-2.0](LICENSE)
