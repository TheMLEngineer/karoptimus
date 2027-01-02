# State of version 2.0.2

What is done, with the command that proves it, what was chosen where the spec was silent, and what is still open. The order of the work is in [ROADMAP.md](ROADMAP.md). Every number was measured in December 2026 and January 2027 on one laptop: Intel Core i9-14900HX, NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB, Ubuntu 26.04.

## Blocked

Nothing. The closed test on Google Play waits for Karthikeyan's Play Console. The small things that we know are in [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## What works where

| | Linux | Windows, macOS | Android |
| --- | --- | --- | --- |
| Tests | 71 of 71, on the real RTX 4090 | 71 on Windows, 65 on macOS, on GitHub's virtual machines | 39, and 32 with a reason, on an emulator. Version 1.2.4 also on a real phone |
| The window | walked through on the laptop, at every size from 320 to 1920 | drawn and pressed on GitHub's machines | on an emulator with Android 17 |
| AI Studio | chat, photos, pictures, clips, recordings, search in own files | the engines start, and the smallest model answers | chat |
| Talk instead of typing | a recording went through the whole app, on the laptop and on GitHub's machine | the same on GitHub's machines | the same on an emulator, through the app's own button |
| Karo's own voice | English and Hindi, on the laptop | English and Hindi, on GitHub's machines | spoke on an emulator |
| Finished app | archive with `install.sh` and `uninstall.sh` | archive with the app | signed `.apk`, a beta |

## All checks of version 2.0.2

On the laptop, on January 2, 2027, in the evening:

| Command | Result |
| --- | --- |
| `python tools/extract_spec.py --check` | 6 of 6 files the same as in the spec |
| `ruff check .` | clean |
| `pytest -q` | 3,887 passed, 0 skipped, 0 expected failures |
| `pytest -m hardware -q` | 7 of 7, on the RTX 4090 |
| `pytest -m live -q` | 37 of 37, on this machine and its real network |
| `karoptimus verify-detector` | 4 of 4 planted faults caught. Three are real, the sensor reading is simulated |
| `python tools/sabotage.py` | 10 of 10 planted errors in the code turned tests red |
| `karoptimus run --level l1 --html --bundle …` | 13 OK and 1 NOTE in 37 s. The published sample is this run |
| `karoptimus replay …` | IDENTICAL, verdict SHA-256 `06abb6922bd2c35bc2f18d20ae410f76075dfa87cae153fcdb86033910832c06` |
| The same with 248 bundles of this and earlier versions | 248 of 248 IDENTICAL |
| `python tools/clean_room.py` | no private words in the repository, the pages or the reports |
| `python tools/try_install.py dist` | the package works in a fresh environment |
| `python tools/try_desktop.py …` | the finished Linux app checks, replays, answers with a small model and closes |
| `python tools/gui_smoke.py …` | every face drawn at 360x780, 768x1024, 1280x900 and 1920x1080 with a report, and as a first start in an empty home. `strace` saw 0 connections to the internet during that first start |
| 12,000 broken answers of management controllers, 20,000 broken lines and 500 simulated fleets | no exception. Before the repairs there were about 2,000 |

A second quick run, started right after three minutes of heavy tests, had 2 notes instead of 1: the processor ran at 75% of its own best speed (CPU-04). A machine that is still hot from other work gets a different answer than a rested one.

GitHub's machines run the tests on Linux, Windows and macOS 15 with Python 3.12 and 3.14, build the three apps, start each one and let its language model answer. They found four faults that the laptop couldn't show, and all four have a test now: the engine for pictures couldn't start on a Mac, Windows called a program ended too early, Windows couldn't exchange a file while somebody read it, and a program that a worker starts could wait forever for the worker's own input. The third one came back once with Python 3.14, where a pause between two tries let a busy reader in first each time. Without the pause an exchange takes at most 6 ms instead of up to 1,140 ms, and the test passed 120 times in a row there. A fifth, a report page 7 pixels too wide on a small phone, was only visible with another font.

The microphone was tried on each system with a known recording that was played into the real input: every word came out right on Linux, Windows, macOS and an emulated phone, with 0 connections to the outside where NIC-05 watched ([study 8](docs/case-studies.md#8-talk-instead-of-typing-december-29-2026)). The finished apps for Linux, Windows and macOS write the same recording down before they are published.

The Android app of this version was built by GitHub and ran on an emulator with Android 17: the quick check 8 of 8 OK in under 3 minutes, Karo fetched after the first look at his page, his lesson, a typed question, the microphone button, and the report handed to Android's own share sheet. Karo's first answer there took about two minutes, because he reads the report first. How long a real phone needs isn't known yet. Two faults were only visible there, and both are repaired: AI Studio invited to make a picture, which a phone has no engine for, and a memory speed of the very first check was called "Unavailable", although only an earlier run to compare it with was missing. The microphone itself was last tried with a spoken sentence in version 1.2.5. This time the emulator had no sound, and the app said that no words arrived.

## Not done

- **PWR-05** needs somebody who pulls the plug. **MIX-05**, the night shift, has never run its 8 hours, so nothing is known about rare faults. **SSD-06** ran in a short form with 4 GB. **SYS-05** needs 30 starts.
- **No broken hardware** was tested, only planted faults. One of the four, the false sensor reading, is simulated.
- **`karoptimus-sysprobe`**, the read-only helper for root, is tested with a made-up table. Nobody has run it as root yet.
- **A real Windows PC and a real Mac.** One real Android phone has run version 1.2.4, and what it showed is repaired here. The repairs themselves have run on an emulator only. Heat, battery, fans, drive health and the graphics card are unproven there. Cards that aren't from NVIDIA are seen on Windows and macOS, but nobody has tried one. Linux doesn't use them.
- **A real rack.** `karo fleet check` ran on up to 500 simulated servers, and once in full over a stand-in for SSH with this laptop as the server. The answers of management controllers in the tests are made up after the public format, and NVIDIA's `dcgmi` has never run here. The load reaches only the first card of a server, and the newer form of fans and temperatures (`ThermalSubsystem`) isn't read.
- **Large models.** Wan 2.1 with 14B, Qwen-Image, LTX-Video and the language models above 24B are in the list with checked files, but never ran here. Wan 2.1 with 1.3B did: a clip of 4 seconds in 364 seconds. In the app a clip has at most 5 seconds.
- **Android, new in this version,** ran on an emulator only. Photos, pictures and clips don't work on a phone, because its engine has no part for them, and the app shows no button for them.
- **The microphone with real voices in real rooms.** So far a machine played recordings into it. In Hindi and Tamil it got a third of the words or fewer, and the app says so before the download.
- **Karo's voice by ear.** A speech model understood it. No person has judged yet how pleasant it sounds. His Hinglish has an odd word now and then.
- **Signed files and signed bundles.** Windows and macOS ask at the first start. The SHA-256 of a release shows that a file arrived whole, not who made it.
- **Some models of the library have no engine in the app:** the separate Kokoro, ACE-Step and LTX-Video. `karoptimus guide` says how their makers run them. Recordings into text don't work on a Mac yet.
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
18. **Every file that must survive a crash** is written beside its place and moved there in one step, through one function: `karoptimus/runtime/atomic.py`.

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

### Version 2.0.2

37. **Strangers get 50 MB, an own run 200 MB.** A run of eight hours can be larger than what anybody else may send.
38. **The rules for servers carry an exception for the sample report.** It's one file with its own style, and in exchange it may not run anything.
39. **`.bin` is allowed twice:** for whisper.cpp's `ggml-*.bin` and for Kokoro's voices. Both are plain numbers, and no program opens them as a pickle.
40. **A server whose key isn't known is never asked.** The plan had a switch to skip that check. There is none, because nobody has needed it.

### Version 2.0.0

31. **Programs over a pipe, not servers on this computer.** The plan spoke of a local `llama-server`. The app talks to its own worker through a pipe, so no port is open that another program could reach.
32. **FLUX.2 dev is left out,** because its license forbids commercial use. FLUX.2 klein 4B and Z-Image Turbo, both Apache-2.0, stand there instead.
33. **Every new model was looked up at its source** for size, SHA-256 and license before it came into the list. Some floors are higher than in the plan, because the files need more: 12 GB for Gemma 4 E4B, and 10 GB of card memory or 13 GB of main memory for clips.
34. **Karo's check of numbers is longer than planned,** about 300 lines instead of 120, because a number needs its unit, its part and its machine to count as measured.
35. **A fleet needs KarOptimus on each server.** "Agentless" means that nothing keeps running there. Root is refused, a password in the list too, and a server with an unknown key isn't asked.
36. **Older tests were adapted** where the product changed on purpose: the page of AI Studio, the first setup that now waits for a tap, six rings instead of four, and the place of moved modules. No mark was weakened. One was added: on its first day VRAM-04 compares the last seconds of a long copy with the best ones.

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

- On January 2, 2027 the system updated the NVIDIA driver under the running laptop. No program reached the card any more, and KarOptimus advised to install a driver. Now it says that a restart is all it takes.

## What comes next

These steps belong to Karthikeyan, because they need their account, key or phone: a safe copy of the key that signs the Android app, and the closed test on Google Play ([docs/ANDROID_RELEASE.md](docs/ANDROID_RELEASE.md)), 14 days of closed testing, and then production. After that come nine reports from other people's machines.
