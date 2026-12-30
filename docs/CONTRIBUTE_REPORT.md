# Share a report by hand

The quick way: press `Share Report` below a result in the app. It saves `karoptimus-hardware-report.zip` without the names of your programs, shows you the folder and opens [this form on GitHub](https://github.com/TheMLEngineer/karoptimus/issues/new?template=hardware_report.md). Nothing is sent. You drag the file into the form, or you don't. A phone saves it in `Downloads/KarOptimus` and lets you choose an app.

KarOptimus never sends a report. If you want to help, you can hand one over yourself. This page says why it helps, what a bundle holds, and how to look into it first.

## Why one more machine helps

AI-03 asks the processor and the graphics card the same question and compares how likely each next word is. The distance is called KL. The proposed mark is 0.10, and a flipped bit in the model has to stand far above it. On the machine this was built on, a clean run gives about 0.002 and the planted fault more than 20.

One machine can't show that 0.10 is right for others. So until ten different machines have confirmed it, AI-03 writes its value down and says `NOT_CHECKED:NO_BASELINE`. So far only the laptop that KarOptimus was built on has done so. Your report helps to grow the verified device library.

## 1. Make the bundle

This takes about a minute with a graphics card. It fetches a small language model (0.4 GB) once, if it isn't here yet:

```bash
karoptimus run --level l2 --part ai --download-ref-model --no-program-names --html --bundle ai.zip
```

In the window or on a phone: `More checks`, then the part "AI answers", then `Share Report`. It leaves out the names of your programs.

## 2. Look into it

A bundle is a normal `.zip` with text files. Open `report.html` in a browser, and the others in any editor.

| File | What it holds |
|---|---|
| `report.html` | The page for people |
| `report.json`, `verdict.json` | The same as data: each test, its values and its verdict |
| `measurements.jsonl` | Every measured value, and every planted fault |
| `telemetry.jsonl` | Heat, watts, clock speeds and free memory during the run, with the time of day |
| `tests_catalog.yaml` | The marks that were used |
| `manifest.json` | The SHA-256 of each file |

What it tells about your machine: the names of processor and graphics card, how much memory and storage it has, the version of the system, of the graphics driver and of the engine, the version of the card's own software, and when the run took place.

What isn't in it: your name, the name of the computer, network addresses, serial numbers, file paths and the text of any chat.

Two things to know:

- **A number for this installation.** Each installation makes up a random number (`machine.id`). It says nothing about you, but two bundles with the same number come from the same machine.
- **Names of programs.** VRAM-01 and RAM-05 name the programs that hold the most memory. The part "AI answers" contains neither of them. In every other run, `--no-program-names` writes "a program" instead.

Please don't edit a file in the bundle. Its checksums would no longer fit, and nobody could replay it. If something in there bothers you, don't share it.

## 3. Hand it over

[Open an issue](https://github.com/TheMLEngineer/karoptimus/issues/new?title=A%20report%20for%20AI-03) and drag `ai.zip` into the text field. An issue is public, and so is everything in it. You need an account at GitHub, and your account name stands next to the issue.

Worth adding in a sentence: is it a laptop or a desktop, and has the machine shown any trouble before? A machine that is known to be broken is welcome too. It doesn't count for the ten, but it shows whether the test finds it.

## What happens then

1. The bundle is replayed with `karoptimus replay ai.zip`. If the result isn't `IDENTICAL`, it doesn't count.
2. A machine counts if AI-01 and AI-02 found nothing, the planted fault was caught, and its number is new. Its KL value goes into a list in this repository, with the names of the chips and nothing else.
3. At ten machines the mark is looked at again. If a clean one comes close to 0.10, the mark is wrong and changes. Only then may AI-03 give a verdict.

A replay proves that the values lead to the verdict. It can't prove that the values are true. So this rests on trust, and on ten people instead of one.

To take a report back, delete the file from your issue or ask for it there. Somebody may have copied it before.
