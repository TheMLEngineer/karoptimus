<p align="center"><a href="https://karoptimus.com/"><img src="assets/k_mark.svg" width="72" height="72" alt="The K of KarOptimus"></a></p>

<h1 align="center">KarOptimus</h1>

<p align="center"><b>Test your machine. Before you trust its AI.</b></p>

<p align="center">It finds out whether your computer calculates right, then runs a private AI on it that stays offline.</p>

<p align="center">
<a href="https://karoptimus.com/">Live 30s Web Check</a> ·
<a href="https://github.com/TheMLEngineer/karoptimus/releases/tag/v2.0.2">Download v2.0.2</a> ·
<a href="https://karoptimus.com/sample-report.html">RTX 4090 Sample Report</a> ·
<a href="docs/ENGINEERING_NOTES.md">Engineering Notes</a> ·
<a href="https://karoptimus.com/portfolio/">Portfolio</a>
</p>

<p align="center"><a href="https://karoptimus.com/sample-report.html"><img src="docs/assets/readme_hero.png" width="100%" alt="Test your machine. Before you trust its AI. Beside it the result of a laptop with an RTX 4090: six rings for processor, graphics, memory, storage, cooling and power, and three measured values, each inside its usual range"></a></p>

## Why it exists

- **The problem.** A chip can count wrong without telling anybody. All you see is an AI that answers badly, or a file that broke.
- **The insight.** The tool that looks for it can be broken too, and then it says "all fine" forever. A smoke alarm nobody tested proves nothing.
- **The moat.** KarOptimus plants a fault of its own first and has to catch it. If it misses one, it gives no verdict. And every verdict can be judged again on another system, down to the last byte.

<table>
<tr>
<td width="33%" valign="top"><h3>Everyday Certainty</h3>One button, about a minute, one answer in plain words. Every number stands next to what is usual for your chip. The whole engineering proof is one tap below.</td>
<td width="33%" valign="top"><h3>1-Click Offline AI Studio</h3>One page, one message field: chat, ask about a photo, make a picture or a short clip. Is a model missing, one tap fetches it and your question goes on. <b>Tap the microphone and just say it:</b> your words are written down on your own device. Two quiet minutes, and an AI holds <b>0 MB</b>.</td>
<td width="33%" valign="top"><h3>Meet Karo</h3>Your calm offline engineer. Karo draws your machine, explains your report in English, Hindi or Hinglish, and reads it aloud with a voice that never leaves your device. A number that wasn't measured is never said.</td>
</tr>
</table>

<p align="center"><img src="docs/assets/readme_app_preview.png" width="100%" alt="The app with its three spaces: Health after a check, AI Studio with one field for words, pictures and clips, and Karo with the map of the machine"></p>

## Proven on real silicon

<table>
<tr>
<td width="33%" align="center"><h3>4 / 4</h3>planted faults caught, before every verdict</td>
<td width="33%" align="center"><h3>23,275</h3>cases of the AI engine's own exam on the card, all inside its limits (<code>GPU-05</code>)</td>
<td width="33%" align="center"><h3>5.5%</h3>between the forecast and the real speed of Qwen3 14B</td>
</tr>
<tr>
<td align="center"><h3>6×</h3>slower, once a model spills out of the graphics memory</td>
<td align="center"><h3>0</h3>connections to the outside by Karo, in 346 looks, one every 50 ms</td>
<td align="center"><h3>3 → 1</h3>three systems, one SHA-256: Linux, Windows and macOS reach the same verdict</td>
</tr>
</table>

Measured in December 2026 on one laptop with an RTX 4090. How, and with which commands: [case studies](docs/case-studies.md).

**How far this goes.** All marks come from that one laptop so far, so every mark is still a proposal. No broken machine has been tested, only planted faults, and one of the four is simulated. Windows and macOS ran on GitHub's virtual machines. Android is a beta. Tested on a real Android phone & emulators · API 36, 16 KB verified · Google Play Closed Test next. Many servers at once were only simulated ([how](docs/FLEET.md)). The microphone is made for English: it got 80 to 81 of 100 words of Indian lectures right and 90 to 93 of read sentences, but Tamil doesn't come out well yet, and Hindi only with the larger model of a computer ([how that was measured](docs/case-studies.md#8-talk-instead-of-typing-december-29-2026)).

## Get started in 10 seconds

| | Download | Then |
| --- | --- | --- |
| **Linux** | [karoptimus-linux-x64.tar.gz](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/karoptimus-linux-x64.tar.gz) | unpack it and run `./install.sh`. The K stands in your apps and in the Ubuntu dock, and `uninstall.sh` takes it away again |
| **Windows** | [karoptimus-windows-x64.zip](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/karoptimus-windows-x64.zip) | unpack it and open `karoptimus.exe`. The first time: **More info**, then **Run anyway** |
| **macOS**, Apple Silicon | [karoptimus-macos-arm64.zip](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/karoptimus-macos-arm64.zip) | unpack it and open KarOptimus. The first time: **System Settings**, **Privacy & Security**, **Open Anyway** |
| **Android** 8 or newer, beta | [karoptimus-android.apk](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/karoptimus-android.apk) | open it on your phone, tap **Allow from this source**, then **Install** |
| **Any browser** | [30-second web check](https://karoptimus.com/) | nothing to install, nothing is uploaded |

No account, no administrator rights. Free independent apps without a paid certificate make Windows and macOS ask once: [why, and what to press](docs/INSTALL.md#the-finished-app). Opening the app loads nothing. Your first tap on Karo fetches him, his voice and the microphone, each file compared with its SHA-256. After that: `0 bytes sent online`.

<details>
<summary><b>In a terminal, and the checksums</b></summary>

<br>

The 14 most important tests in one line on Linux. It leaves nothing behind ([Windows and macOS](docs/INSTALL.md#one-command)):

```bash
uvx --from "karoptimus[linux] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/karoptimus-2.0.2-py3-none-any.whl" karoptimus run --level l1
```

Compare your downloads with [SHA256SUMS.txt](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/SHA256SUMS.txt), in the folder where they are:

```bash
curl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.2/SHA256SUMS.txt && sha256sum --check --ignore-missing SHA256SUMS.txt
```

All commands, the levels and the way from the source: [docs/COMMAND_LINE.md](docs/COMMAND_LINE.md).

</details>

## Under the hood

Probes only measure. One small judge without a clock, files or chance compares their values with marks from [one file](karoptimus/registry/tests_catalog.yaml). A watchdog stops the run before heat, battery or storage becomes a problem. What can't be measured says `NOT_CHECKED` with the reason, never `OK`.

<details>
<summary><b>The whole way, from the choice of a test to the report</b></summary>

<br>

<p align="center"><a href="spec/KarOptimus-flow-chart.png"><img src="spec/KarOptimus-flow-chart.png" width="640" alt="Flow chart of KarOptimus: choose the tests, plant four faults, measure, judge, replay, match an AI"></a></p>

</details>

| Read on | What it holds |
| --- | --- |
| [Engineering notes](docs/ENGINEERING_NOTES.md) | why it's built this way, and where the evidence ends. Ten minutes |
| [Case studies](docs/case-studies.md) | eight measurements with their commands, mistakes included |
| [Explained from the ground up](docs/EXPLAIN.md) | each module, for somebody who has never seen the code |
| [The approved spec](spec/MASTER_SPEC_MATRIX.md) | all 71 tests with their marks and planted faults |
| [Many servers](docs/FLEET.md) | `karo fleet check`: one list, over SSH, a few per rack at once |
| [Privacy](docs/PRIVACY.md) | what leaves your computer, and when. No report ever does |
| [Terms of use](docs/TERMS.md) | no warranty, load at your own risk, and who answers for what an AI makes |
| [Known issues](KNOWN_ISSUES.md) | small things that we know, and what they mean for you |

## Help grow the verified device library

**Building the world's first open hardware-trust standard — help grow the verified device library.**

If KarOptimus was useful to you, two small things help, and nothing asks for them inside a check:

- **[★ Star this repository](https://github.com/TheMLEngineer/karoptimus)**, so that others find a free and private hardware check.
- **[Share a report](docs/CONTRIBUTE_REPORT.md).** The app makes a file with chip, speeds and temperatures and without the names of your programs, and you decide whether to attach it. Nothing is ever sent by itself.

<br>

<p align="center"><b>Source-Available · Free for Personal Use (PolyForm-Noncommercial-1.0.0)</b><br>
Built by <a href="https://karoptimus.com/portfolio/">Karthikeyan Muthu</a></p>

<p align="center"><sub>KarOptimus is a personal, non-commercial research project built in spare time on personal hardware. Every line of code is open to inspect, audit, and run free on personal devices. Commercial use is not granted. <a href="LICENSE">License</a> · <a href="NOTICE">Software by others</a> · <a href="docs/TERMS.md">Terms of use</a> · <a href="CONTRIBUTING.md">Contributing</a><br>
Karthikeyan designed it with AI help: the goal, the 71 tests, the planted faults and the marks. Claude, an AI, wrote the code from public sources.<br>
The names of companies, products and models belong to their owners and only say what KarOptimus works with. None of them has checked, approved or recommended it.</sub></p>
