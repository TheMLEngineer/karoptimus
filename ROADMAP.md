# Roadmap: 6 milestones, 38 steps

Locked by Karthikeyan Muthu on December 25, 2026. Every session follows this order, one step at a time. What is done, with proof, is in [STATE.md](STATE.md). A step here is a plan, not a claim that it works.

| Milestone | Steps | Status |
| --- | --- | --- |
| M1 The core that decides | 0 to 11, closed by step 12 | see [STATE.md](STATE.md) |
| M2 A real Linux machine | 12 to 18 | done, see [STATE.md](STATE.md) |
| M3 An AI proven to fit | 19 to 23 | done on Linux, see [STATE.md](STATE.md) |
| M4 One window, three desktop systems | 24 to 28 | done on Linux and on GitHub's machines, see [STATE.md](STATE.md) |
| M5 Android | 29 to 33 | in work, see [STATE.md](STATE.md) |
| M6 Website and release 1.0 | 34 to 37 | not started |

## M1: the core that decides (steps 0 to 11, and step 12 closes its gaps)

Core engine in Python, JSON schemas (Draft 2020-12), the catalog of 71 tests, recorder, four fault classes, judge, watchdog, replay bundle, command line, and tests on GitHub.

## M2: a real Linux machine (steps 12 to 18)

- **12.** Close the gaps from the audit and put the board's answers into the spec, the schemas, the catalog and the code.
- **13.** Risk spike on the RTX 4090: `wgpu` and `pynvml`, imported only when needed.
- **14.** Live telemetry on Linux, and the watchdog on real readings.
- **15.** The real runner, with 4 tests from end to end.
- **16.** All 14 tests of `L1_SMOKE`, measured for real.
- **17.** The other 57 Linux tests, so 71 of 71. Optional: the read-only helper `karoptimus-sysprobe`.
- **18.** Evidence from the real RTX 4090: faults provoked on purpose, and graphics memory that spills over.

## M3: an AI proven to fit (steps 19 to 23)

- **19.** The matcher with the calibrated roofline.
- **20.** Downloader that resumes and checks SHA-256, `Try it` with 4 gates, at most 2 steps down.
- **21.** `Karo`, the offline assistant, with local speech, and the check that nothing leaves the device (`NIC-05`).
- **22.** `Pulse`, the 30-second check at every start, with its history in SQLite and a targeted `L2` re-test.
- **23.** A self-contained `report.html` and all subcommands of the command line.

## M4: one window, three desktop systems (steps 24 to 28)

- **24.** One window with Flet 1.0.
- **25.** Windows adapter, 71 tests. Built, see [STATE.md](STATE.md).
- **26.** macOS adapter, 65 tests, checked on GitHub's machines. Built, see [STATE.md](STATE.md).
- **27.** Packages for all three systems: one wheel for `uvx` and `pipx`, with a SHA-256 manifest for each release. Done, see [STATE.md](STATE.md).
- **28.** Proof that a bundle from one system replays identically on the others. Done, see [STATE.md](STATE.md).

## M5: Android (steps 29 to 33)

- **29.** Android adapter: 39 tests that fit the sandbox, 32 with a reason code. Built, see [STATE.md](STATE.md).
- **30.** The window on a phone: API 36, resizable at `sw600dp`, and a check for Wi-Fi and 1.5 times the free space. Built, see [STATE.md](STATE.md).
- **31.** `.apk` and `.aab`: API 36, aligned to 16 KB. Built by GitHub with a debug key and tried on an emulator, see [STATE.md](STATE.md). The guide for signing with your own key is [docs/ANDROID_RELEASE.md](docs/ANDROID_RELEASE.md).
- **32.** The signed `.apk` as a direct download, and closed testing in the Play Console with 16 to 20 testers.
- **33.** 14 days of closed testing, then approval for production on Google Play.

## M6: website and release 1.0 (steps 34 to 37)

- **34.** `karoptimus.com`: a 30-second check with 6 WebGPU and WASM probes, and WASM as the fallback.
- **35.** Viewer with a sample `report.html` from the RTX 4090, downloads, and the privacy policy.
- **36.** `docs/case-studies.md`.
- **37.** The tag `v1.0.0`, and a README that a recruiter can follow.
