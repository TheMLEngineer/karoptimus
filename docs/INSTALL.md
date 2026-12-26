# Install KarOptimus

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) or [pipx](https://pipx.pypa.io/), and Python 3.12 or newer. uv fetches Python itself if it's missing. KarOptimus isn't on PyPI. Its files come from the [releases on GitHub](https://github.com/TheMLEngineer/karoptimus/releases), from version 0.4.0 on.

No administrator rights are needed, and no program of ours starts with the computer.

## One command

This runs the quick check and installs nothing for good. It reads the hardware and downloads no model:

```bash
uvx --from "karoptimus[linux] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/karoptimus-0.4.0-py3-none-any.whl" karoptimus run --level l1
```

On Windows write `windows` instead of `linux`, on a Mac `macos`.

## Install it for good, with the window and the AI

The AI engine, llama.cpp, comes in several builds. The one on PyPI is source code: it needs a compiler and then uses only the processor. So each line below names the place of a ready build that uses the graphics card.

**Linux:**

```bash
uv tool install --index https://abetlen.github.io/llama-cpp-python/whl/vulkan "karoptimus[linux,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/karoptimus-0.4.0-py3-none-any.whl"
```

**Windows:**

```bash
uv tool install --index https://abetlen.github.io/llama-cpp-python/whl/vulkan "karoptimus[windows,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/karoptimus-0.4.0-py3-none-any.whl"
```

**macOS with Apple Silicon:**

```bash
uv tool install --index https://abetlen.github.io/llama-cpp-python/whl/metal "karoptimus[macos,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/karoptimus-0.4.0-py3-none-any.whl"
```

Then there are three commands:

| Command | What it does |
| --- | --- |
| `karoptimus` | the tests, the replay, the AI that fits, Karo |
| `karoptimus-gui` | the same in a window. With the first start, Flet fetches its window program from GitHub, once |
| `karoptimus-sysprobe` | optional, Linux only: prints the rated speed of the memory. It only reads |

**With pipx** the same package is one line too:

```bash
pipx install --pip-args="--extra-index-url https://abetlen.github.io/llama-cpp-python/whl/vulkan" "karoptimus[linux,gui,ai] @ https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/karoptimus-0.4.0-py3-none-any.whl"
```

## The extras

| Extra | Brings | Without it |
| --- | --- | --- |
| `linux`, `windows`, `macos` | wgpu, httpx, and NVIDIA's reader on Linux and Windows | tests of the graphics card say `NOT_CHECKED` |
| `gui` | Flet, for the window | `karoptimus-gui` says what is missing |
| `ai` | llama-cpp-python | tests of the AI say `NOT_CHECKED`, and Karo can't answer |

No model is ever inside. `run --download-ref-model`, `setup --download` and `karo --download` fetch one if you ask for it, and check its SHA-256.

## Check the SHA-256 first

Each release has a file `SHA256SUMS.txt`. Fetch it together with the wheel:

```bash
curl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/karoptimus-0.4.0-py3-none-any.whl -LO https://github.com/TheMLEngineer/karoptimus/releases/download/v0.4.0-m4/SHA256SUMS.txt
```

On Linux:

```bash
sha256sum --check --ignore-missing SHA256SUMS.txt
```

On a Mac:

```bash
shasum -a 256 --check --ignore-missing SHA256SUMS.txt
```

On Windows, in PowerShell, compare this with the line in the file:

```powershell
(Get-FileHash karoptimus-0.4.0-py3-none-any.whl -Algorithm SHA256).Hash.ToLower()
```

Then install the file from your disk: write its full path instead of the address, such as `"karoptimus[linux] @ file:///full/path/to/karoptimus-0.4.0-py3-none-any.whl"`.

The sum proves that the file arrived whole and is the one of the release. It doesn't prove who made it. The files aren't signed yet.

## A desktop program, optional

If you want a program that starts with a double click, Flet can build one on your own machine. It needs a compiler and downloads Flutter:

```bash
python packaging/build_flet_desktop.py
```

This shows the command and what is missing. With `--build` it runs. The result isn't signed, so Windows and macOS warn before the first start. We publish no such program.

## Remove it

```bash
uv tool uninstall karoptimus
```

Models lie in `~/.cache/karoptimus`, and the history of your machine in `~/.local/state/karoptimus`. That's the same on all three systems, below your home folder. Delete both folders if you want nothing to stay.
