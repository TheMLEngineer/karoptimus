# Engineering notes

What was built, why it was built this way, and where the evidence ends. For somebody who has ten minutes and wants to look under the hood. Every number comes from a run on one laptop (Intel Core i9-14900HX, NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB, Ubuntu 26.04). The commands are in the [case studies](case-studies.md) and in [STATE.md](../STATE.md).

## The problem

A chip can compute a wrong number and report no error. That is called silent data corruption. For somebody with one machine it looks like a bad AI answer, a damaged file or nothing at all.

A checker has the same weakness. If its comparison is broken, it says "all fine" forever. So the first question isn't "is the machine all right?" but "would this checker notice?". Everything below follows from that order.

## The shape of the system

```text
 catalog (71 tests, marks, limits)      one YAML file
        |
        v
 runner ---> planted fault ---> probe ---> raw values ---> judge ---> report + bundle ---> replay
        ^                        |                       pure function                    on any system
        |                        v
     watchdog <--- telemetry <--- thin adapters: Linux, Windows, macOS, Android
```

| Decision | Why | What it costs |
| --- | --- | --- |
| Python leads, native code does the work | Nearly all of the time goes into Vulkan or Metal shaders, NumPy, llama.cpp and calls to the system | A probe that must be exact to the microsecond can't live in Python |
| Probes measure, one judge decides | The same marks hold on each system, and a verdict can be worked out again without the machine | Every probe has to write down its raw values, not only its result |
| Four thin adapters | What differs between systems is reading sensors and opening files past the cache. The mathematics exists once | An adapter can read the wrong sensor. The judge can't notice that |
| Missing is `NOT_CHECKED`, never OK | A machine without sensors would otherwise pass everything | Reports look less perfect |

The same split exists in public tools for fleet-scale server validation. NVIDIA's [DCGM diagnostics](https://docs.nvidia.com/datacenter/dcgm/latest/user-guide/dcgm-diagnostics.html) and AMD's [ROCm Validation Suite](https://rocm.docs.amd.com/projects/ROCmValidationSuite/en/latest/conceptual/rvs-modules.html) also have a frame that chooses tests by level, separate modules for memory, link and load, and limits outside of the code. They are made for bare-metal AI infrastructure. KarOptimus takes the idea to a single PC or laptop without root, and adds three things: a fault planted by each test, a verdict that can be replayed, and a forecast for AI. It uses no code from either of them.

## Finding wrong numbers

**GPU-01, whole numbers.** To check C = A·B, the test compares A·(B·x) with C·x for random x of zeros and ones. This is Freivalds' method: the check takes about n² steps instead of n³. A wrong C escapes one x with a chance of at most 1/2, and 20 of them with at most one in a million. The matrices hold whole numbers so small that every partial sum stays below 2²⁴, where FP32 is exact. So there is no tolerance to argue about. On the RTX 4090, 45 of 45 products were right.

**GPU-01, general numbers.** With rounding, "equal" makes no sense. The allowed error is Higham's bound: γₙ = n·u / (1 − n·u), with u = 2⁻²⁴, times the norms of A, B and x. The comparison is written so that NaN counts as wrong.

**AI-02** asks the language model the same thing several times at temperature 0 and expects the same words.

**GPU-05** runs the AI engine's own exam. It compares each kind of work on the card with the processor: 23,275 of 23,275 cases inside the engine's limits, 152 kinds of work, 253 seconds. Before that, one flipped bit in the shaders that add numbers was caught in 3.4 seconds.

**What the plants prove.** That the check is awake, and that it's quiet on clean data. They don't prove that it finds a truly sick chip. That needs broken hardware, and none has been tested.

## Forecasting the speed of an AI

For each token the chip reads all weights and the memory of the chat, so memory speed sets the limit:

```text
ms per token = t0 + 1000 × ( weights / (η_w × GB/s) + chat / (η_kv × GB/s) )
```

This is a roofline model with two parameters that matter here: `t0`, the fixed work per token, and `η_w`, the share of the measured memory speed that really reaches the weights. A small model shows `t0`, a middle one shows `η_w`.

| Forecast for Qwen3 14B, 2,048 tokens in the chat | Tokens per second | Measured | Apart |
| --- | --- | --- | --- |
| Before the download, from the 0.5 GB model and a usual `η_w` of 80% | 43.0 | 52.2 | 21% |
| After the 2.5 GB model had measured `η_w` as 92.3% | 49.3 | 52.0 | 5.5% |

The largest model has more than 20 times the weights of the smallest. The second line is **not a blind test**: the true speed was known from the morning, although the forecast doesn't use it.

## Measuring without doing harm

- **Telemetry** looks at the sensors 10 times a second in short runs and once a second in long ones. It writes down how often a source really changes. On this laptop NVIDIA's library answers ten times a second but brings a new value only every 500 ms.
- **The watchdog** gets these readings and stops a run at the limits for heat, battery, memory and drive. It also stops when a sensor that matters falls silent, because a watchdog that can't see is no watchdog. Its clock is a parameter, so its tests wait an hour in a millisecond.
- **Short pieces of work.** One dispatch on the card aims at 100 ms and may not take longer than 250 ms. The screen stays usable and the driver has no reason to reset the card.
- **The lease on the card.** A test of graphics memory is worthless if a language model still lies in it. Karo, the assistant, runs in a process of its own. Its number is written down together with the time it started, so a reused number can't hit a stranger. Before a test the process is ended, and the test starts only when the card reports the memory as free.
- **Heavy writing needs a yes.** SSD-06 writes tens of gigabytes. It runs only with `--allow-heavy-write` or after a question in the window that names the amount.

## A verdict that anybody can repeat

The bundle holds the catalog's marks, the raw values, the telemetry and the report. `karoptimus replay` gives them to the same judge, and the result must have the same SHA-256. The judge has no clock, no files and no randomness.

The interesting part was a difference nobody had planned for. Python 3.14 on Windows packs with zlib-ng, others with zlib. The same text becomes other bytes. A hash over packed bytes would call an honest bundle a fake. So the report holds the hash of the **unpacked** text, and odd ways to pack are refused. GitHub replays the same bundles on Linux, Windows and macOS with every change of the code.

A replay proves that the verdict follows from the values. It doesn't prove that the values are true.

## One contract for a phone and a rack

Since version 2.0.0 each measurement is one small record: value, unit, verdict, where the number comes from, and a note with the calm sentence and the technical reason. A phone, a laptop and a server write the same record. It goes into the bundle as JSON lines in the open format of the Open Compute Project, and into one SQLite file on your own drive.

Three rules follow from it:

- **A sensor that is kept back has no value.** Android hides most temperatures, and some makers answer with a fixed 0. Both say `UNAVAILABLE` with the reason, never 0 °C and never OK.
- **A rated speed is worked out and not looked up.** The card reports its memory clock and the width of its bus, and the product is the ceiling. Only where the driver keeps that back does a list help.
- **Karo can only quote.** The model gets the rows of the database. Each number in its answer has to stand there with the same unit and for the same machine, or the sentence is left out. 35 questions that try to talk it into a wrong number belong to the tests.

Servers with the same parts are compared with each other: a value far from the middle of its peers gets a note, also where no mark exists.

## Faults that only real machines showed

All of them were mistakes of KarOptimus. The normal tests were green each time. [Case study 3](case-studies.md#3-faults-that-only-real-machines-showed) has the numbers.

| What went wrong | Cause | How it was noticed |
| --- | --- | --- |
| 219 GB/s over a link that can carry 15.75 | The driver had placed the upload buffer on the card, so the copy never crossed the link | The number was impossible |
| Two equal trainings, although a fault was planted | Both nets had run into NaN and looked like twins | The planted fault was missed |
| A long chat at 0.63 of the forecast | Flash attention is off in the engine's defaults | There was a forecast to compare with |
| Fans that "don't speed up" | They ran near their top from the first second | A look at the real rpm |
| Other bytes for the same run | zlib-ng against zlib | Replay on three systems |
| 25 instead of 269 tokens per second for each of four people | The server was still building its shaders | A comparison with the speed for one |
| A planted slow read was missed (SSD-05) | On rented machines one read in 25 is slow anyway | The planted fault was missed |
| A planted slow drive was missed (SSD-04) | The emulator answered repeats from a cache | The planted fault was missed |
| 1.5 minutes of work, then no verdict (AI-02 on Android) | The test looked for room on the storage only at the end | An emulator with little room |
| A flipped bit on the website that no sum could see | In 1 of 40 page loads one of the 64 numbers was exactly 0, and the last bit of a zero is smaller than any sum can hold | All 64 numbers are pressed before a launch |

| "Install a driver", although it was installed | The system had updated the driver while it was running. Only a restart helps, and the app says that now | It happened on the laptop during the work on version 2.0.0 |

The pattern is worth more than the list: a bare number would have passed in most of these cases. What caught them was a physical limit, a forecast or a planted fault.

## How the checker itself is checked

- About 3,800 tests run without a graphics card on Linux, Windows and macOS. None is skipped or expected to fail.
- `pytest -m hardware` and `pytest -m live` use the real card, real models and a real browser.
- `tools/sabotage.py` breaks a copy of the code in ten places. The tests have to notice each one.
- `tests/test_security.py` looks through every public file for private things, and tries damaged bundles, wrong addresses and hanging programs.

## Where the evidence ends

- **One machine.** The spec wants ten before a mark counts as confirmed. So far there is one, and every mark is a proposal.
- **No broken hardware.** Only planted faults were caught.
- **Windows and macOS** ran on GitHub's virtual machines. Heat, battery, fans and drive health of a real PC or Mac are unproven there.
- **Android** ran on emulators and, in version 1.2.4, on one real phone. That phone showed faults that no emulator had shown.
- **The microphone** was tried with recordings that a machine played into the input: on GitHub's Windows and Mac through a virtual sound card, on an emulated phone, and on Linux through a file. Nobody has judged it with real rooms and real voices on all four yet.
- **Many servers** were only simulated: up to 500 of them, slow, dead and flooding ones, and made-up answers of management controllers. Nobody has run `karo fleet check` on a real rack. There is no test of the links between machines, and the load only reaches the first graphics card of each server. See [FLEET.md](FLEET.md).

## Who did what

Karthikeyan Muthu designed KarOptimus with AI help: the goal, the 71 tests, the planted faults and the marks. Claude, an AI, wrote the code, the tests and these pages. [STATE.md](../STATE.md) lists what Claude chose where the spec was silent.
