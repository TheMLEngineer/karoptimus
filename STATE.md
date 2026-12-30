# State of version 1.2.5

What is done, with the command that proves it, what was chosen where the spec was silent, and what is still open. The order of the work is in [ROADMAP.md](ROADMAP.md). Every number was measured in December 2026 on one laptop: Intel Core i9-14900HX, NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB, Ubuntu 26.04.

## Blocked

Nothing. The signature of the Android app and the closed test on Google Play wait for Karthikeyan's key and Play Console.

## What works where

| | Linux | Windows, macOS | Android |
| --- | --- | --- | --- |
| Tests | 71 of 71, on the real RTX 4090 | 71 on Windows, 65 on macOS, on GitHub's virtual machines | 39, and 32 with a reason, on an emulator. Version 1.2.4 also on a real phone |
| The window | walked through on the laptop, at every size from 320 to 1920 | drawn and pressed on GitHub's machines | on an emulator with Android 17 |
| AI Studio | chat, photos, pictures, clips, recordings, search in own files | the engines start, and the smallest model answers | chat |
| Talk instead of typing | a recording went through the whole app, on the laptop and on GitHub's machine | the same on GitHub's machines | the same on an emulator, through the app's own button |
| Karo's own voice | English and Hindi, on the laptop | English and Hindi, on GitHub's machines | spoke on an emulator |
| Finished app | archive with `install.sh` and `uninstall.sh` | archive with the app | signed `.apk`, a beta |

## All checks of version 1.2.5

On the laptop, on December 30, 2026, with the final code:

| Command | Result |
| --- | --- |
| `python tools/extract_spec.py --check` | 6 of 6 files the same as in the spec |
| `ruff check .` | clean |
| `pytest -q` | 3,301 passed, 0 skipped, 0 expected failures |
| `pytest -m hardware -q` | 7 of 7, on the RTX 4090 |
| `pytest -m live -q` | 34 of 34, on this machine and its real network |
| `karoptimus verify-detector` | 4 of 4 planted faults caught. Three are real, the sensor reading is simulated |
| `python tools/sabotage.py` | 10 of 10 planted errors in the code turned tests red |
| `karoptimus run --level l1 --html --bundle …` | 13 OK and 1 NOTE in 37 s. The published sample is this run |
| `karoptimus replay …` | IDENTICAL, verdict SHA-256 `06abb6922bd2c35bc2f18d20ae410f76075dfa87cae153fcdb86033910832c06` |
| The same with 27 bundles of earlier versions | 27 of 27 IDENTICAL |
| `python tools/clean_room.py` | no private words in the repository, the pages or the reports |
| `python tools/try_install.py dist` | the package works in a fresh environment |
| `python tools/try_desktop.py …` | the finished Linux app checks, replays, answers with a small model and closes |
| `python tools/gui_smoke.py …` | every face drawn at 390x844, 768x1024, 1200x800 and 1920x1080, with a report and as a first start in an empty home, and while the window changes its size |

A second quick run, started right after three minutes of heavy tests, had 2 notes instead of 1: the processor ran at 75% of its own best speed (CPU-04). A machine that is still hot from other work gets a different answer than a rested one.

GitHub's machines run the tests on Linux, Windows and macOS 15 with Python 3.12 and 3.14, build the three apps, start each one and let its language model answer. They found four faults that the laptop couldn't show, and all four have a test now: the engine for pictures couldn't start on a Mac, Windows called a program ended too early, Windows couldn't exchange a file while somebody read it, and a program that a worker starts could wait forever for the worker's own input. A fifth, a report page 7 pixels too wide on a small phone, was only visible with another font.

The microphone was tried on each system with a known recording that was played into the real input: every word came out right on Linux, Windows, macOS and an emulated phone, with 0 connections to the outside where NIC-05 watched ([study 8](docs/case-studies.md#8-talk-instead-of-typing-december-29-2026)). The finished apps for Linux, Windows and macOS write the same recording down before they are published.

The Android app of this version was built by GitHub and ran on an emulator with Android 17: the quick check 8 of 8 OK, Karo, his voice and the microphone fetched by themselves in about two minutes, a sentence spoken and written down, an answer read aloud, and the report handed to Android's own share sheet. Karo's first answer there took about two and a half minutes, because he reads the report first, and each one after it about half a minute. How long a real phone needs isn't known yet.

## Not done

- **PWR-05** needs somebody who pulls the plug. **MIX-05**, the night shift, has never run its 8 hours, so nothing is known about rare faults. **SSD-06** ran in a short form with 4 GB. **SYS-05** needs 30 starts.
- **No broken hardware** was tested, only planted faults. One of the four, the false sensor reading, is simulated.
- **`karoptimus-sysprobe`**, the read-only helper for root, is tested with a made-up table. Nobody has run it as root yet.
- **A real Windows PC and a real Mac.** One real Android phone has run version 1.2.4, and what it showed is repaired here. The repairs themselves have run on an emulator only. Heat, battery, fans, drive health and the graphics card are unproven there. Cards that aren't from NVIDIA are seen on Windows and macOS, but nobody has tried one. Linux doesn't use them.
- **The microphone with real voices in real rooms.** So far a machine played recordings into it. In Hindi and Tamil it got a third of the words or fewer, and the app says so before the download.
- **Karo's voice by ear.** A speech model understood it. No person has judged yet how pleasant it sounds. His Hinglish has an odd word now and then.
- **Signed files and signed bundles.** Windows and macOS ask at the first start. The SHA-256 of a release shows that a file arrived whole, not who made it.
- **Some models of the library have no engine in the app:** the Python build of Kokoro, ACE-Step and LTX-Video. `karoptimus guide` says how their makers run them. Recordings into text don't work on a Mac yet.
- **GPU-05 and AI-07** need two programs that the engine's Python package doesn't contain, and say `NOT_CHECKED` without them. [docs/INSTALL.md](docs/INSTALL.md) says how to build both.

## What Claude chose where the spec was silent

### Judge and catalog

1. **NaN from a calculation counts as outside the limit** (GPU-03, GPU-05, AI-03 like a FAIL, TRAIN-04 like a NOTE). Everywhere else a NaN ends as `NO_SENSOR`.
2. **GPU-01 has one value, `wrong_products`,** for both paths. The adapter counts a product as wrong if path (a) or path (b) says so, and names a missing path in `limited`.
3. **Marks that compare two measured values became one value,** for example `headroom_gb` for VRAM-01 and `bandwidth_ratio` for RAM-04. The adapter divides, the judge compares, and the raw values stand next to it.
4. **Gaps in the texts get a NOTE, never an OK:** SYS-01 when layers are outside the card and VRAM-01 says the model doesn't fit; SSD-01 when the spare is at or below the drive's limit; SSD-04 for a drive that is neither NVMe nor SATA; AI-01 above the physical limit; AI-02 with no output at all.
5. **A test with a plant but no real line** ends as `NO_SENSOR`, or as `WATCHDOG_ABORT` after a stop.
6. **`confirmed_machines` is a table in the catalog,** next to the watchdog's limits and the sentences. For the marks that need machines it says 0 until reports from other people arrive, so AI-03 gives no verdict.
7. **Three sets of marks for less evidence:** `limited_marks`, and for a comparison with the machine itself `baseline_marks` and `first_day_marks`. The plant must be caught in the same mode as the real value.
8. **A hard fault still counts in a limited run.**
9. **AI-03's proposed mark is a KL value of 0.10.** It gives no verdict until ten machines have confirmed it.
10. **Plants for phones are stronger:** 0.10 GB/s and 20 ms. A slow phone would hide weaker ones.
11. **Memory growth in TRAIN-03** is a NOTE above 64 MiB and above 5% of the working set.

### Run, bundle, replay

12. **The replay compares the report too,** not only the verdict, and rebuilds the zip to catch a changed byte in its headers. That's why the zip isn't compressed. Logs of 1,000,000 bytes or more are packed on their own, smaller ones must be plain, and the replay never packs again.
13. **The demo plays level L3,** so 67 tests and not 71, because the report must name a real level. All 71 are judged in the tests.
14. **The watchdog also stops** when a temperature of a device under test, or of the processor, disappears for 3 seconds.
15. **`jsonschema` skips `date-time`** without an extra package, so the project has its own check of dates.
16. **The AI setup is also blocked** after a stop by the watchdog and when no test reached a verdict.
17. **Room on the drive** is judged by level, and only what this user may still use. A phone keeps 2 GB free, a PC 8 GB.
18. **Every file that must survive a crash** is written beside its place and moved there in one step, through one function: `karoptimus/engine/atomic.py`.

### Pulse, Karo, AI Studio

19. **Pulse has 27 s for its work.** What doesn't fit is `NOT_CHECKED:USER_SKIPPED`. A drift is a hint, not a FAIL, unless `--strict` is given.
20. **NIC-05 watches this program and its children,** and the native part of the engine too, because it reads the kernel's list and not our own code.
21. **Karo's model** is Qwen3 4B Instruct 2507 from 6 GB of free card memory on, else Qwen3 1.7B.
22. **A model that doesn't fit** opens with as many layers on the card as there is room for, and the rest in the main memory. Its forecast comes from both speeds and says "about". Nothing refuses it for being slow. Too little room on the drive still stops the download.
23. **The dock icon on Linux** is an entry with a name (`Icon=com.karoptimus.app`) and not with a path, because desktops keep an old picture of a path for as long as they run.
24. **The receipt of the calibration card** lists what the file holds, in more words than "chip, speeds and temperatures only", because the file also names the versions of system and driver.

25. **Spoken words land in the field** and are never sent by themselves, because every speech model mishears now and then.
26. **Three sizes of one speech model,** chosen by the number of cores and the memory, without a question to the person. It runs on the processor, so the AI that answers keeps the graphics card.
27. **On a phone the engine for speech is a part of the app,** built from source by GitHub, because Android lets no app start a program that came later. Everywhere else it comes with `Get`, like the other engines.

### The website

28. **GPU-01 and VRAM-04 say `NOT_CHECKED` without WebGPU.** The processor doesn't stand in for the card.
29. **"Your machine's math is spotless ✓"** appears only if the graphics card, the processor and the memory were really checked and all three were right.
30. **Each result in "Every Layer Verified"** is taken from a run on the laptop. [Study 7](docs/case-studies.md#7-every-layer-once-december-2026) names the run, and a test compares both.

## What the review board decided

The full texts are in sections 13 to 15 of [the spec](spec/MASTER_SPEC_MATRIX.md).

- **RUN:LIMITED** has marks of its own, only for a line that declares it and says what was missing. A full run stays strict.
- **The best day** is the median of the three best clean runs.
- **CPU-04 on the first day:** OK from 0.40, NOTE from 0.20, FAIL below. Against the machine's own best 0.80 and 0.50.
- **The forecast** has two parts, a fixed time for each token and the time for reading. Flash attention is asked for.
- **PCIE-03** times the card's own copies. Through `wgpu` it's OK from 0.45.
- **COOL-06** judges each fan by what it has to cool.
- **Heat without degrees:** OK if nothing slowed down, NOTE if it did, and only while the degrees are missing.
- **CPU-05** compares each core with the median of the others of its kind.
- **SMART stays strict,** and a FAIL of SSD-01 forbids every write test.

## What only live runs showed

All of these were mistakes of KarOptimus, and the normal tests were green each time. More in [case study 3](docs/case-studies.md#3-faults-that-only-real-machines-showed).

- PCIE-03 reported 219 GB/s over a link for 15.75: the driver had put the upload memory on the card, so the copy never crossed the link.
- TRAIN-01 missed its plant, because two nets full of NaN look like twins.
- A finished Mac app couldn't start any model: the lock that lets Karo start no programs also shut out the two system programs that the watchdog asks about heat there.
- In the browser, VRAM-04 measured while the memory clock was still climbing, and gave a false note in 4 of 12 repeated runs. Now it waits until the speed has stopped rising.
- The dock showed an old picture for the app, although the archive held the right one.

## What comes next

These steps belong to Karthikeyan, because they need their account, key or phone: a safe copy of the key that signs the Android app, and the closed test on Google Play ([docs/ANDROID_RELEASE.md](docs/ANDROID_RELEASE.md)), 14 days of closed testing, and then production. After that come nine reports from other people's machines.
