# Roadmap

Locked by Karthikeyan Muthu in December 2026. What is done, with proof, is in [STATE.md](STATE.md). A step here is a plan, not a claim that it works.

| Part | What it holds | Status in version 2.0.2 |
| --- | --- | --- |
| The core that decides | schemas, the catalog of 71 tests, recorder, four fault classes, judge, watchdog, replay bundle, command line | done |
| A real Linux machine | all 71 tests on the RTX 4090, telemetry without root, faults provoked on purpose | done |
| An AI proven to fit | the matcher with its calibrated forecast, downloads with a pinned SHA-256, the trial with four gates, Karo, Pulse, `report.html` | done |
| One window, three desktop systems | Health, AI Studio and Karo, the adapters for Windows and macOS, finished apps, the same verdict on every system | done on Linux and on GitHub's machines |
| Talk instead of typing | a microphone beside every message field, written down on the device, for all four systems | done, tried with played recordings. Hindi needs the larger model of a computer, and Tamil isn't good enough yet |
| Karo answers aloud | one calm voice in English and Hindi, made on the device, with sounds from word lists that are free to use | done, on all four systems. A machine judged how clear it is, not yet a person |
| At home on the machine | the K in the dock, `install.sh` and `uninstall.sh`, every model to get and to remove, larger ones too | done on Linux |
| One page for every AI | AI Studio with one message field that picks the model, 55 language models and 15 others, one ledger for the memory of the card | done on Linux. The models for large servers were never run |
| Many servers | `karo fleet check` over SSH, the comparison of twins, a page in the app | done with simulated servers only. It waits for a real rack |
| Website | the 30-second check with 6 tests in the browser, every layer with its measured results, a sample report, the privacy policy, the terms of use, downloads | done |
| Android | 39 tests that fit the sandbox, the window on a phone, `.apk` and `.aab` for API 36 with 16 KB pages | a beta. Tested on a real Android phone & emulators · API 36, 16 KB verified · Google Play Closed Test next |

## Next, in this order

1. **The closed test on Google Play.** It needs Karthikeyan's account and key, 16 to 20 testers and 14 days, see [docs/ANDROID_RELEASE.md](docs/ANDROID_RELEASE.md). Which model a slow phone gets is decided when one has been measured, not before.
2. **The verified device library.** Building the world's first open hardware-trust standard takes reports from many private machines. Ten are the least before a mark counts as confirmed. They're given by hand, see [docs/CONTRIBUTE_REPORT.md](docs/CONTRIBUTE_REPORT.md). KarOptimus sends nothing by itself.
3. **Signed bundles** with Ed25519, so that a report also shows who made it.
