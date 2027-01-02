# Install KarOptimus

There are two ways: a finished app that you unpack and start, or one command for the terminal. Both come from the [releases on GitHub](https://github.com/TheMLEngineer/karoptimus/releases). KarOptimus isn't on PyPI.

No administrator rights are needed, and no program of ours starts with the computer, unless you switch on a background check in the settings.

## The finished app

Python, the window and the engine for language models are inside. No AI model is, and opening the app loads nothing. Your first tap on Karo fetches him, his voice and the microphone, 1.4 to 2.9 GB, and compares each file with its SHA-256. On mobile data he asks first. `Get` in the app brings every other model.

| System | File | First start |
| --- | --- | --- |
| Linux, 64-bit PC | [karoptimus-linux-x64.tar.gz](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-linux-x64.tar.gz) | unpack it and run `./install.sh` in its folder |
| Windows, 64-bit PC | [karoptimus-windows-x64.zip](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-windows-x64.zip) | unpack it and start `karoptimus.exe` |
| macOS 14 or newer with Apple Silicon | [karoptimus-macos-arm64.zip](https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-macos-arm64.zip) | unpack it and open KarOptimus |
| Android 8 or newer, beta | [karoptimus-android.apk](https://github.com/TheMLEngineer/karoptimus/releases/download/v1.2.5/karoptimus-android.apk) | version 1.2.5 for now, because 2.0.0 is built and waits for its signature. Open it on your phone, see [below](#install-and-remove-on-android) |

**First launch? 2 quick steps, and why your system asks once.** Compare the checksum first, as [described below](#check-the-sha-256-first).

- **Windows.** Free independent apps without a paid corporate certificate trigger Windows SmartScreen once. Click **More info**, then **Run anyway**.
- **macOS.** It pauses unsigned independent apps once on first open. Open **System Settings**, **Privacy & Security**, scroll down and click **Open Anyway**.
- **Linux** asks nothing. Unpack the archive and run `./install.sh`.
- **Android** asks once whether your browser may install an app. Tap **Allow from this source**, then **Install**.

On Linux the app needs GTK 3, which every usual desktop has, and GLib 2.80 or newer: Ubuntu 24.04 or a system of that age. Karo's engine uses the graphics card through Vulkan, so the driver of the card has to bring Vulkan.

### Install and remove on Linux

The archive holds two small scripts beside the app. Both work without root and touch only your own folders.

```bash
./install.sh
```

It copies the app to `~/.local/opt/karoptimus`, puts its K into your app grid and into the Ubuntu dock, and adds the command `karoptimus` to `~/.local/bin`, unless another one is there already. Run it again with a newer version, and that one takes the place of the old one. Close the app first.

```bash
~/.local/opt/karoptimus/uninstall.sh
```

It takes the app, its icons, its entry in the app grid and its background checks away again. Your reports, settings and AI models stay, and it tells you where they are and how large. With `--everything` it deletes them too.

You can also just try the app: start `karoptimus` in the unpacked folder. With its window it puts only a small entry and its K into your own folders, so the dock shows the right icon.

### Install and remove on Android

Open the file on your phone. Android asks once whether your browser may install apps. Allow it, tap **Install**, and take the permission back afterwards if you like: **Settings**, **Apps**, your browser, **Install unknown apps**. Google Play Protect may want to look at the app first.

The app is signed with KarOptimus's own key, so a newer version from here takes the place of the old one, and your reports stay. The certificate has the name `CN=KarOptimus` and the SHA-256 `a060d30f87e7ef63176d18facd73467ff5290bf19959c6fc6c11f12bfdabbd07`. An app with this name and another certificate isn't ours, and Android won't let it replace this one.

This is a beta. Tested on a real Android phone & emulators · API 36, 16 KB verified · Google Play Closed Test next. The phone had version 1.2.4, and what it showed is repaired in this one. In Brazil, Indonesia, Singapore and Thailand, Android may refuse it, because Google asks there [for registered developers](https://developer.android.com/developer-verification/guides) since September 2026.

To remove it, hold the K and choose **Uninstall**. That deletes its reports, its history and its AI models too.

### Remove it on Windows and macOS

Delete the folder on Windows, or move the app to the Trash on a Mac. What it saved lies in the two folders named at the [end of this page](#remove-it).

## One command

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) or [pipx](https://pipx.pypa.io/), and Python 3.12 or newer. uv fetches Python itself if it's missing. This runs the quick check and installs nothing for good. It reads the hardware and downloads no model:

```bash
uvx --from "karoptimus[linux] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-2.0.0-py3-none-any.whl" karoptimus run --level l1
```

On Windows write `windows` instead of `linux`, on a Mac `macos`.

## Install it for good, with the window and the AI

The AI engine, llama.cpp, comes in several builds. The one on PyPI is source code: it needs a compiler and then uses only the processor. So each line below names the place of a ready build that uses the graphics card.

**Linux:**

```bash
uv tool install --index https://abetlen.github.io/llama-cpp-python/whl/vulkan "karoptimus[linux,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-2.0.0-py3-none-any.whl"
```

**Windows:**

```bash
uv tool install --index https://abetlen.github.io/llama-cpp-python/whl/vulkan "karoptimus[windows,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-2.0.0-py3-none-any.whl"
```

**macOS with Apple Silicon:**

```bash
uv tool install --index https://abetlen.github.io/llama-cpp-python/whl/metal "karoptimus[macos,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-2.0.0-py3-none-any.whl"
```

Then there are four commands:

| Command | What it does |
| --- | --- |
| `karoptimus` | the tests, the replay, the AI that fits, Karo, background checks |
| `karo` | the same command with a short name. `karo fleet check` asks [many servers](FLEET.md) |
| `karoptimus-gui` | the window, with AI Studio. With the first start, Flet fetches its window program from GitHub, once |
| `karoptimus-sysprobe` | optional, Linux only: prints the rated speed of the memory. It only reads |

**With pipx** the same package is one line too:

```bash
pipx install --pip-args="--extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan" "karoptimus[linux,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-2.0.0-py3-none-any.whl"
```

## The extras

| Extra | Brings | Without it |
| --- | --- | --- |
| `linux`, `windows`, `macos` | wgpu, httpx, and NVIDIA's reader on Linux and Windows | tests of the graphics card say `NOT_CHECKED` |
| `gui` | Flet, for the window | `karoptimus-gui` says what is missing |
| `ai` | llama-cpp-python | tests of the AI say `NOT_CHECKED`, Karo can't answer, and AI Studio has no chat |

No model is ever inside. `run --download-ref-model`, `fetch`, `setup --download` and `karo --download` fetch one if you ask for it, and check its SHA-256.

## AI Studio: models come and go as you like

AI Studio is one page with one message field. Write, attach a photo, or ask for a picture or a clip: the app picks the model for it. If you don't have one yet, a button under your question fetches it, and then your question goes on without typing it again. The button beside the title lets you choose a model yourself.

`Models` shows every model that runs on your system, in two sections:

- **Ready for This Device** holds what fits into its fast memory, with a forecast of the speed.
- **Full Library (Needs More Memory)** holds what is larger. `Download anyway` works there too: a part of the model then runs from the main memory. How slow that is differs: with Qwen3 14B on an RTX 4090 laptop, three quarters of the layers on the card gave 15 tokens per second instead of 54, and a quarter gave 5. Mistral Small 3.2 with 24B wrote about 9 per second there, a little slower than most people read.

`Uninstall` stands on every model that is here. It stops the model, gives the graphics memory back, deletes the file and names the room that you win. A download that was cut off goes on where it stopped.

### Which kinds run on your system

`Get` fetches the model and the engine that it needs, compares the SHA-256 of both, and `Open` starts it in AI Studio. Nothing else has to be installed.

| | Linux, 64-bit PC | Windows, 64-bit PC | macOS, Apple Silicon |
| --- | --- | --- | --- |
| Chat, code, reasoning, questions about a photo ([llama.cpp](https://github.com/ggml-org/llama.cpp)) | yes | yes | yes |
| Search by meaning in a folder of your own texts (llama.cpp too) | yes | yes | yes |
| Pictures and short clips ([stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)) | yes | yes | yes, from macOS 15 on |
| Talk instead of typing, with the microphone ([whisper.cpp](https://github.com/ggml-org/whisper.cpp)) | yes | yes | yes |
| Recordings into text (whisper.cpp too) | yes | yes | not yet: its makers publish no program for it |

All three engines are under the MIT license. Where a kind can't run, the app shows no button for it. Recordings are written down by the processor. That took 14 to 37 seconds for 11 seconds of speech on the one laptop that was measured. `.wav`, `.mp3`, `.flac` and `.ogg` always work, and `.m4a` needs a converter such as `ffmpeg` on Linux and Windows. On Android there are chats, and the microphone for them.

### Talk instead of typing

A microphone stands beside every message field, in AI Studio and in Karo. Tap it, speak, and tap the tick. Your words appear in the field, so you can read them before you send them. On a computer `Ctrl` or `⌘` and `D` does the same.

- **It comes with your first tap on Karo,** 33 to 265 MB in the size that suits your machine. Without Karo, the first tap on a microphone offers it. Then everything works offline.
- **English works best.** If Karo is set to Hindi, the settings offer a better ear for it, 575 MB on a computer with 7 GB of memory or more. Tamil and many other languages don't come out well yet. [How well it was measured](case-studies.md#8-talk-instead-of-typing-december-29-2026).
- **Your voice stays with you.** It's never saved and never sent. [The privacy policy](PRIVACY.md#the-microphone) says when the microphone is open.
- **If nothing is heard:** on Windows look into **Settings**, **Privacy & security**, **Microphone**, on a Mac into **System Settings**, **Privacy & Security**, **Microphone**, and on Android into the permissions of the app. On Linux the app needs `arecord`, `parecord` or `pw-record`, and every usual desktop has one of them.

### Karo's voice

Karo reads answers aloud if you asked with the microphone, or always, or never: the settings have that choice. The voice is [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), 93 MB, with `af_bella` for English and `hf_alpha` for Hindi. It runs on the processor of your own device. On Linux it needs `pw-play`, `paplay` or `aplay`, and every usual desktop has one of them.

The same on the command line, for example:

```bash
karoptimus fetch sdxl-base-1.0-q4_0
```

## Check the SHA-256 first

Each release has a file `SHA256SUMS.txt`. One line fetches it and compares. Run it in the folder of your download.

On Linux, it has to say `OK`:

```bash
curl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/SHA256SUMS.txt && sha256sum --check --ignore-missing SHA256SUMS.txt
```

The Android app stands in the list of its own version. On a computer, it has to say `OK`:

```bash
curl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v1.2.5/SHA256SUMS.txt && sha256sum --check --ignore-missing SHA256SUMS.txt
```

On a Mac, it has to say `OK`:

```bash
curl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/SHA256SUMS.txt && shasum -a 256 --check --ignore-missing SHA256SUMS.txt
```

On Windows, in PowerShell, it has to say `True`:

```powershell
Invoke-WebRequest https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/SHA256SUMS.txt -OutFile SHA256SUMS.txt -UseBasicParsing; (Get-FileHash karoptimus-windows-x64.zip).Hash -in (-split (Get-Content SHA256SUMS.txt -Raw))
```

To fetch the wheel as well, for an installation from your disk:

```bash
curl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v2.0.0/karoptimus-2.0.0-py3-none-any.whl
```

A wheel can then be installed from your disk: write its full path instead of the address, such as `"karoptimus[linux] @ file:///full/path/to/karoptimus-2.0.0-py3-none-any.whl"`.

The sum proves that the file arrived whole and is the one of the release. It doesn't prove who made it. The files aren't signed yet.

## Build the finished app yourself, optional

The apps of a release are built by [release.yml](../.github/workflows/release.yml) on GitHub's machines. The same command works on yours. It needs a compiler and downloads Flutter:

```bash
python packaging/build_flet_desktop.py
```

This shows the command and what is missing. With `--build` it runs, and the archive lies in `out/desktop`.

## Two more programs of the engine, optional

Two tests need programs of llama.cpp that its Python package doesn't contain. GPU-05 runs `test-backend-ops`, the engine's own exam, 4 to 7 minutes on an RTX 4090 laptop. AI-07 lets `llama-server` answer four people at once. Without them these two say `NOT_CHECKED`, and everything else works.

On Linux you need `cmake`, `ninja`, a C++ compiler, and the packages `libvulkan-dev`, `glslc` and `spirv-headers`. The exam should come from the same version of the engine that the package has:

```bash
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp && git checkout f5e6915c28f10330885fcb9243a93ae98d3115ab
```

```bash
cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_VULKAN=ON && cmake --build build --target llama-server test-backend-ops
```

KarOptimus finds them if their folder is in `PATH`:

```bash
PATH="$PWD/build/bin:$PATH" karoptimus run --level l2 --part gpu
```

Before the exam, KarOptimus makes a temporary copy of the program (0.1 GB) and flips one bit in the shaders that add two numbers. Only an exam that notices this may judge your card. Builds for CUDA or Metal hold no such shaders, so GPU-05 says `NOT_CHECKED` with them.

## Checks that start by themselves, optional

All of them are off. In the settings of the window, or with one line, you choose which ones you want:

```bash
karoptimus schedule --pulse 2x-daily --quick weekly
```

| Choice | Values |
| --- | --- |
| `--pulse`, 30 seconds | `off`, `startup`, `2x-daily`, `4x-daily` |
| `--quick`, about a minute | `off`, `weekly` |
| `--deep`, cooling and memory, up to an hour | `off`, `monthly` |
| `--notify` | `smart` (a new problem at once, otherwise a digest), `every`, `silent` |
| `--battery` | `no`, `ok` (from 70% on) |

Before each one KarOptimus looks whether the machine is idle: plugged in, graphics card below 15%, processor quiet, Karo not loaded, no other check at work. If not, it leaves the check out without a word and tries another time. `karoptimus schedule` shows what is on and the last results, and `karoptimus schedule off` takes everything away. It uses timers of systemd on Linux, the Task Scheduler on Windows and a LaunchAgent on macOS, all of them with your own rights only.

## Remove it

Switch off the background checks first, if you had chosen any: `karoptimus schedule off`.

```bash
uv tool uninstall karoptimus
```

If you used `install.sh` on Linux, run `~/.local/opt/karoptimus/uninstall.sh` instead.

Models and engines lie in `~/.cache/karoptimus`, and the history of your machine in `~/.local/state/karoptimus`. That's the same on all three systems, below your home folder. Delete both folders if you want nothing to stay.
