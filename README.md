# KarOptimus

A computer can count wrong without telling anybody. KarOptimus is meant to find that out before you run an AI on it. **This is Milestone 1: the core that decides. It doesn't test your machine yet.**

Designed by Karthikeyan Muthu with AI help. The code was written by Claude, an AI.

## What works today

- **It proves its own detector first.** Four faults are planted: a flipped bit in a real matrix product, a real delay, a changed byte in a real file, and a false sensor reading (simulated, nothing is heated). All four must be caught, and the same checks must stay quiet on clean data.
- **It judges measurements for 71 tests** with marks that are written down in [one file](karoptimus/registry/tests_catalog.yaml). A missing value is never an OK. If a machine can only give less evidence, the line must say so and gets marks of its own.
- **It can stop a run** when a limit is crossed, and also when no sensor answers.
- **It writes everything down**, so that anybody can replay a run and must reach the same verdict, byte by byte.

## What isn't built yet

- Most of the 71 tests, and every system except Linux. `karoptimus run` measures a real Linux machine, but so far only the first tests of level `l1`. The others end as `NOT_CHECKED:NO_ADAPTER`.
- The adapters for Linux, Windows, macOS and Android, the sensor loop and the speed forecast.
- The app with a window, the website check, the HTML report and signed bundles.

Every mark is still a proposal. No broken machine has been tested with it.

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
| 1 | a FAIL, or a replay that differs |
| 2 | the detector missed a planted fault |
| 3 | stopped by the watchdog |
| 4 | own error, or a damaged bundle |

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

`tools/sabotage.py` breaks a copy of the code in ten places and checks that the tests notice. It takes a few minutes.

License: [Apache-2.0](LICENSE)
