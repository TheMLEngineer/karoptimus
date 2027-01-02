# Case studies

Real runs, with what was expected before and what came out. One machine so far: a laptop with an Intel Core i9-14900HX and an NVIDIA GeForce RTX 4090 Laptop GPU with 16 GB, Ubuntu 26.04. Where another machine is meant, it says so.

| Study | What was asked | What came out |
| --- | --- | --- |
| [1](#1-is-the-speed-forecast-true-qwen3-14b-december-26-2026) | Can a forecast from two small models hold for one that reads 23 times as much? | 49.3 tokens per second forecast, 52.0 measured, 5.5% apart. With the smallest model alone: 43.0 |
| [2](#2-what-does-a-model-cost-that-doesnt-quite-fit-december-26-2026) | How slow is a model that spills out of the graphics memory? | 497 tokens per second fall to 202 with a fifth of the layers outside, and to 83 with all of them |
| [3](#3-faults-that-only-real-machines-showed) | What did the made-up machines of our own tests miss? | Nine faults, all of them in KarOptimus itself |
| [4](#4-the-engines-own-exam-and-four-people-at-once-gpu-05-and-ai-07-december-27-2026) | Does the card compute what the AI engine asks for, and for four people at once? | 23,275 of 23,275 cases, and four complete answers |
| [5](#5-one-voice-in-two-languages-december-30-2026) | Does Karo keep to the facts in English and in Hindi, and does it call anybody? | The right numbers in both, 0 connections to the outside, and one question that fooled it |
| [6](#6-from-get-to-the-first-answer-december-28-2026) | Does one tap really end in an AI that works, and is the card empty afterwards? | Six kinds of work in the app, 0 connections to the outside, 0 MB left on the card |
| [7](#7-every-layer-once-december-2026) | Where does each result on the website come from? | 25 tests, each with its run and its day |
| [8](#8-talk-instead-of-typing-december-29-2026) | Does the app understand people who speak to it, and does the sound stay on the machine? | English yes, on all four systems, with 0 connections to the outside. Hindi and Tamil not yet |

## 1. Is the speed forecast true? Qwen3 14B, December 26, 2026

**The question.** `karoptimus match` says which AI fits and how fast it will write, before anything is downloaded. Until this day only a tiny model with half a billion parameters had really run here. So the forecast for a model 20 times larger was a claim.

**The forecast, made first.** On December 25 a quick check measured 505.8 GB/s inside the graphics memory and calibrated itself with the tiny model. From that and the size of the file, `match` said: Qwen3 14B, about 43 tokens per second, with 2,048 tokens in the chat. The limit that physics sets is 56.9.

**The measurement.** The file has 9.0 GB, and its SHA-256 was checked against the pinned one. `karoptimus setup` passed all four gates: every layer on the card, three equal and right answers at temperature 0, faster than half of the forecast, faster than people read. Thinking was switched off, and flash attention was on. Then the speed was measured at four lengths of the chat, three times each, 128 tokens a time.

| Room for the chat | Tokens in the chat | Limit | Forecast | Measured | Measured / forecast | Equal answers |
| --- | --- | --- | --- | --- | --- | --- |
| 512 | 256 | 58.8 | 44.8 | **54.2** | 1.21 | 3 of 3 |
| 512 | 384 | 58.7 | 44.6 | **53.9** | 1.21 | 3 of 3 |
| 4,096 | 2,048 | 56.9 | 43.0 | **52.2** | 1.21 | 3 of 3 |
| 4,096 | 3,968 | 54.9 | 41.3 | **50.6** | 1.23 | 3 of 3 |

All speeds are in tokens per second. The engine counts 41 layers for this model, the 40 of the file and the output layer, and all 41 were on the card.

**What was right.** The model fits, as forecast. It stays below the physical limit, at 92% of it. And the forecast bends the right way: from the short to the long chat it says 8% slower, and 7% were measured.

**What was wrong.** The forecast was too careful by 21%. The reason is one number. It assumes that 80% of the memory speed reaches the model, a usual value and not one from this machine. Here it's about 93%. The tiny model can't show that: it reads so little that nearly half of its time is a fixed cost for each token.

**What helps.** A second model of a middle size measures that share. With the result of Qwen3 4B from the same day (140.7 tokens per second at 2,048 tokens), the same formula says 49.8 for the large model, 5% below the 52.2 that were measured. This was worked out afterwards, so it's an explanation and not a second forecast. The program still uses the careful value.

**How to repeat it.**

```bash
karoptimus setup --report mine.zip --model qwen3-14b-q4_k_m --context 4096 --download
```

```bash
python tools/measure_model.py mine.zip qwen3-14b-q4_k_m --context 512 4096
```

**What this doesn't show.** It's one card, one model family and one engine (llama.cpp through Vulkan). On a processor without a card, or with a chat that spills out of the graphics memory, the shares are others.

### Follow-up on the evening of the same day: a measured share instead of the usual one

The review board decided that a second model of a middle size may replace the usual 80%. `karoptimus setup` measured Qwen3 4B (2.5 GB): 155.9 tokens per second with a short chat. The next quick check worked out this machine's own share from it, 92.3%, and `match` then said 49 tokens per second for Qwen3 14B instead of 43. After that, Qwen3 14B was measured once more.

| Room for the chat | Tokens in the chat | Forecast in the morning | Forecast now | Measured now | Measured / forecast now |
| --- | --- | --- | --- | --- | --- |
| 512 | 256 | 44.8 | 51.3 | **54.0** | 1.05 |
| 512 | 384 | 44.6 | 51.2 | **53.8** | 1.05 |
| 4,096 | 2,048 | 43.0 | 49.3 | **52.0** | 1.06 |
| 4,096 | 3,968 | 41.3 | 47.4 | **50.3** | 1.06 |

The model writes 5 to 6% faster than forecast now, not 21 to 23%. The forecast is still on the careful side. The new forecast rests only on the 0.5 GB and the 2.5 GB model. The 14B model isn't part of it, but its speed was known from the morning, so this checks the method on one machine and isn't a blind test.

## 2. What does a model cost that doesn't quite fit? December 26, 2026

**The question.** An AI that needs more than the graphics memory still answers. The engine puts some layers into the main memory and says nothing. How much speed does that cost?

**What was done.** `tools/chaos.py` loaded the same small model (Qwen2.5 0.5B, 25 layers with the output) five times, each time with fewer layers on the card. Nothing was simulated: the layers really lay in the main memory, and the processor worked on them.

| Layers on the card | Tokens per second | Share of the full speed | Time for one token |
| --- | --- | --- | --- |
| 25 of 25 | **497** | 100% | 2.0 ms |
| 20 | **202** | 41% | 5.0 ms |
| 12 | **102** | 21% | 9.8 ms |
| 6 | **85** | 17% | 11.8 ms |
| 0 | **83** | 17% | 12.0 ms |

**What came out.** One fifth of the layers outside costs more than half of the speed. With half of them on the card, the model is only 23% faster than with none. So a graphics card that holds "nearly all" of a model gives nearly nothing of its speed, and a smaller model that fits is the better choice.

**What KarOptimus does with it.** `match` counts a model as fitting only if all its layers and its chat have room. The first gate of `setup` looks at where the layers really lie. And if a model spills later, SYS-01 says FAIL: in the same run, 13 of 25 layers lay outside, SYS-01 found it, and AI-01 gave a NOTE at 21% of the forecast.

**What this doesn't show.** The small model has a high fixed cost for each token. For a large one the numbers are others. What stays is the direction: the slowest memory sets the pace.

**How to repeat it:**

```bash
python tools/chaos.py out/chaos
```

## 3. Faults that only real machines showed

Our normal tests run on made-up machines, and on this laptop they were green while each of these faults was in the code. All nine were mistakes of KarOptimus, not of the hardware.

| Test | What it said | What was true | What changed |
| --- | --- | --- | --- |
| **PCIE-03**, the way to the card and back | 219 GB/s | The link can carry 15.75. The driver had put the upload buffer on the card itself, so the timed copy never crossed the link | The whole way counts now, 12.4 and 12.9 GB/s were measured, and a speed above what the link can carry gives no verdict |
| **TRAIN-01**, two equal trainings | its planted fault was missed | The small net had run away into NaN, and two nets full of NaN look like twins | A smaller step size, and a net with NaN is an error |
| **AI-05**, a long chat | 253 tokens per second after 16,000 tokens, 0.63 to 0.75 of the forecast | The machine was fine. Flash attention was switched off in the engine's defaults | It's asked for by name, and the same chat runs at 392.6 |
| **COOL-06**, do the fans speed up? | a NOTE: they hardly did | They ran at 4,700 to 4,800 rpm from the first second and were still there five minutes after the load. The laptop's own controller decides that, and Linux can only read it | A fan that already runs near its top needn't speed up |
| **Replay** on another system | other bytes for the same run | Python for Windows packs with zlib-ng since version 3.14, others with zlib. Both unpack to the same text, but the packed bytes differ | The report holds the hash of the unpacked text. A bundle with more than 1 MB of telemetry now replays as `IDENTICAL` on Linux, Windows and macOS, and one changed bit is still refused |
| **AI-02** on an emulator with Android | no verdict, after 1.5 minutes of work | The storage was too full for the damaged copy that the test plants. It looked for the room only at the end | It looks first, and says `LOW_STORAGE` in less than 0.1 s |
| **SSD-05** for phones, on GitHub's machines | its planted fault was missed | One read in 25 takes about 28 ms there. A planted wait of 30 ms drowned among them | The wait is at least twice as long as the best day of that storage |
| **SSD-04** on an emulator with Android | its planted fault was missed | To plant a slow drive, the test read everything 94 times. The storage answered the repeats from a cache, three times too fast | Each read is held up until the speed is as low as planned |
| **AI-07**, four people at once | 25 tokens per second for each | The server was still building its shaders | One question to warm up, then 269 |

**What they have in common.** PCIE-03 was noticed because its number was impossible, TRAIN-01, SSD-04 and SSD-05 because a test has to catch its own planted fault, and AI-05 because there was a forecast to compare with. A test that just prints a number would have printed 219 GB/s, and nobody would have asked.

**What this doesn't show.** No broken machine has been tested yet. That the tests find real defects, and not only planted ones, is still open.

## 4. The engine's own exam and four people at once: GPU-05 and AI-07, December 27, 2026

**The question.** Two tests need programs that the Python package of llama.cpp doesn't contain. Until this day both said `NOT_CHECKED` here. GPU-05 lets the engine compare its own kinds of work, one by one, on the card and on the processor. AI-07 asks a real `llama-server` four questions at the same moment.

**What was used.** llama.cpp built on this laptop from the commit `f5e6915c`, the same as in the Python package, with Vulkan. How to build it is in [INSTALL.md](INSTALL.md#two-more-programs-of-the-engine-optional).

| Test | Fault planted first | With the fault | The real run | Verdict |
| --- | --- | --- | --- | --- |
| GPU-05 | one bit flipped in the 15 shaders that add numbers, in a copy of the program | caught in 3.4 s, error 37,930,173 times over the limit | 23,275 of 23,275 cases inside the engine's limits, 152 kinds of work, 253 s | OK |
| AI-07 | one of four connections cut | 3 of 4 answers complete | 4 of 4 answers complete, 128 tokens each, 269 tokens per second for each person | OK |

**What the first try got wrong.** AI-07 measured 25 tokens per second for each person, a tenth of the later value. The answers were complete, so the verdict was the same, but the number was the time in which the server built its shaders. The test now asks one question to warm up and only then starts its clock.

**What this doesn't show.** The exam names an error only if it's beyond the limit. So the report can say "at most the limit" and not how close it was. 4,740 more cases aren't supported by this card or driver, and the engine skips them. And four people with short questions are no busy office.

**How to repeat it**, with both programs in `PATH`:

```bash
karoptimus run --level l2 --part gpu
```

```bash
karoptimus run --level l2 --part "AI answers"
```

## 5. One voice in two languages, December 30, 2026

**The question.** Karo speaks with one voice: calm, plain, and in the language of the question. Do the facts stay the same in English and in Hindi, and does anything of it leave the machine?

**What was used.** A real quick check of this laptop: 14 tests, 13 OK and one NOTE. COOL-03 saw the processor at 100 °C, right at its limit, and Linux counted that it had slowed itself down 2,208 times within 47 seconds. The emergency brake wasn't pulled. Karo ran with Qwen3 4B on the graphics card and got the same question twice:

> My processor reached 100 °C, right at its limit. Should I worry?

**English.** No, you shouldn’t worry. Your processor hit 100 °C, which is its built-in safety limit, but it did so briefly and safely—like a car’s engine hitting its max temperature during a short burst of speed. This is common in thin laptops under heavy load, and the system recovered fully. It’s normal, not a problem.

> मेरा प्रोसेसर 100 °C तक पहुँच गया। क्या मुझे चिंता करनी चाहिए?

**Hindi.** नहीं, आपको चिंता नहीं करनी चाहिए। प्रोसेसर 100°C तक पहुँचा लेकिन यह उसकी सीमा है, जो आपके लिए सामान्य है। इससे बचाव के लिए आपके लिए ठीक तरीके से हवा देना चाहिए और बिजली का स्रोत बनाए रखें। यह एक सामान्य घटना है और लैपटॉप स्वस्थ है।

**What was checked.** After each answer, the program compared its numbers with the report and said "Every number in this answer stands in the report." While Karo worked, NIC-05 looked at the system's list of connections every 50 ms, 39 and 59 times, and found none to the outside. Before that, it had to catch a connection that it planted itself. Afterwards Karo's process had ended and held 0 MB on the card.

**Why the website says 346 looks.** NIC-05 takes one look every 50 ms for as long as Karo works. So the number of looks says how long Karo ran, and nothing else. A longer run of the installed program with the same model, on December 26, 2026, came to 346 looks. The result was the same each time: 0 connections.

**What went wrong.** Asked first with a false number, "My processor reached 97 °C, 3 °C below its limit", Karo went along with it instead of saying that the report shows 100 °C. The check of the numbers didn't notice, because 97 stands in the report too, as the end of the usual range. So the check catches an invented number, and not one in the wrong place.

**What this doesn't show.** "Recovered fully" and "the laptop is healthy" are Karo's words and not a verdict: KarOptimus gave a NOTE, and Karo can be wrong. Its Hindi is understandable and not always elegant. That's why the lines straight from the report stand below every answer. And a look every 50 ms can miss a connection that lives shorter than that.

**How to repeat it**, with your own report and a question about it:

```bash
karoptimus karo --report mine.zip --prompt "Should I worry?" --tts none --verify-egress
```

## 6. From Get to the first answer, December 28, 2026

**The question.** AI Studio promises that `Get` and `Open` are all it takes, without a terminal and without a second program. Is that so, does anything of it call the outside, and does the card get its memory back?

**What was done.** `tools/gui_smoke.py` opened the real window. For Whisper, with an empty folder, and for Gemma it looked for the button on the card as it stood there and pressed it: `Get`, `Cancel` in the middle, `Get` again, and `Open`. The four others had been fetched before by the same code behind `Get`, with their engine. Then each model got real work. About 4 GB of the card belonged to other programs the whole time.

| In a tab of AI Studio | Asked for | Result | Memory in use |
| --- | --- | --- | --- |
| Qwen3 14B | a short program and one sentence about it | 54 and 55 tokens per second in two runs, and the program is right | 10.3 GB |
| Gemma 3 4B | what is in a photo of a paper boat | "a small, white paper boat floating on a calm lake", 131 tokens per second | 5.3 GB |
| Stable Diffusion XL | a lighthouse, 1024 by 1024 | 11 to 16 s | freed after each picture |
| FLUX.1 Schnell | a picture, 1024 by 1024 | 17 s | 7.8 GB at most |
| Wan 2.1 1.3B | a clip of 33 frames | 119 s | 4.2 GB at most |
| Whisper Turbo | 11 s of a speech, on the processor | every word right, 14 to 37 s | none on the card |

**What was checked.** NIC-05 watched each of them every 50 ms, between 81 and 687 looks, after it had caught a connection that it planted itself: 0 connections to the outside. After the memory was given back, the driver counted 0 MB for KarOptimus each time. Since version 1.2.5 that happens by itself after two quiet minutes.

**Once more with version 2.0.0, January 2, 2027.** AI Studio is one page now, so the same real window got its requests in one message field, three times over. Qwen3 4B Instruct 2507 wrote the leap-year function at 112, 146 and 148 tokens per second with 4.1 GB in use. Z-Image Turbo drew a lighthouse of 1024 by 1024 in 18, 12 and 12 seconds. NIC-05 looked 35 to 78 times during a chat and 210 to 322 times during a picture, and found 0 connections to the outside. After each of them the driver counted 0 MB for KarOptimus.

**What surprised us.** With 10.3 GB of the card taken by one model, a second one of 5.3 GB still started, although the card has 16 GB and other programs held 4. The driver on Linux moved memory out to make room. The answer came, but nobody should count on that. That's why `Discover` offers only what fits into the memory that is really free.

**What this doesn't show.** One laptop with a strong card. On GitHub's virtual machines both engines start on Linux and Windows, and Whisper wrote the same speech down there. Nobody has drawn a picture on Windows or on a Mac yet. Recordings into text don't work on a Mac, because the makers publish no program for it. And an AI can be wrong, whatever its speed.

**How to repeat it**, with your own report:

```bash
KAROPTIMUS_STATE="$(mktemp -d)" python tools/gui_smoke.py mine.zip pictures --get gemma-3-4b-it-q4_k_m --photo boat.png
```

## 7. Every layer once, December 2026

**The question.** The website shows 25 tests in five groups, each with one result of the RTX 4090 laptop. Where does each of these results come from?

**What was done.** Nothing new. They are the newest results of their kind from the runs of this project, and each stands here word for word as on the page. A test of this repository compares the two.

| Test | Verdict | Result | From |
| --- | --- | --- | --- |
| GPU-01 | OK | 0 wrong, in 42 large products | the quick check, December 29 |
| GPU-05 | OK | 23,275 of 23,275, cases inside the engine's limits | the part GPU alone, December 27 |
| CPU-01 | OK | 0 errors, on all 24 cores | the one-hour run, December 25 |
| GPU-04 | OK | 0 errors, in 30 bursts of full work | the part GPU alone, December 27 |
| MIX-01 | OK | 0 errors, in 15 minutes of full load | the one-hour run, December 25 |
| VRAM-02 | OK | 0 wrong bits, in 10.5 GB | the quick check, December 29 |
| VRAM-04 | OK | 504 GB/s, 88% of its rating | the quick check, December 29 |
| RAM-02 | OK | 0 wrong bits, in 4.3 GB after 4 minutes | the part Memory alone, December 25 |
| VRAM-01 | OK | 12.3 GB free, of 17.2 GB | the quick check, December 29 |
| VRAM-05 | OK | 1% slower, at most, up to 11.3 GB | the one-hour run, December 25 |
| COOL-01 | OK | 88% kept, after 15 minutes of full load | the part Cooling alone, December 25 |
| COOL-03 | NOTE | 2 °C to spare, the processor met its heat limit briefly | the quick check, December 29 |
| COOL-06 | OK | 0 stuck fans, of 3 | the part Cooling alone, December 25 |
| PWR-02 | OK | 60% stayed 60%, in 15 minutes of full load | the one-hour run, December 25 |
| PWR-04 | NOTE | 72% left, 64.8 of 90 Wh | the one-hour run, December 25 |
| SSD-01 | OK | 1% worn, and 0 media errors | the quick check, December 29 |
| SSD-03 | OK | 0 errors, in 4.0 GB | the part SSD alone, December 27 |
| SSD-04 | NOTE | 4.1 GB/s, for older files, 6.8 for new ones | the part SSD alone, December 27 |
| PCIE-01 | OK | 8 of 8 lanes, at generation 4 of 4 | the quick check, December 29 |
| PCIE-04 | OK | 0 repeats, in 47 GB moved | the one-hour run, December 25 |
| NIC-05 | OK | 0 connections, in 346 looks, one every 50 ms | a longer talk with Karo, December 26, as told in study 5 |
| NIC-04 | OK | 0 open doors, among all AI programs | the one-hour run, December 25 |
| AI-01 | OK | 101% of its forecast, 545 tokens per second | the quick check, December 29 |
| AI-02 | OK | 20 of 20, answers equal | the quick check, December 29 |
| AI-04 | OK | 20 of 20, starts, and all memory came back | the part AI answers alone, December 27 |

**What the notes mean.** Three of the 25 aren't OK, and the page shows them too. COOL-03: the processor touched its heat limit during the check, which most thin laptops do at full load. PWR-04: the battery holds 72% of what it held when it was new, and the mark is 80%. SSD-04: a file written long ago was read at 0.61 times the speed of a fresh one.

**What this doesn't show.** One laptop, on the days named. Another machine gives other numbers, and this one gave other numbers on other days: in 24 quick checks between December 25 and 29, AI-01 lay between 408 and 552 tokens per second. An OK always covers what the test looked at and for how long, and nothing beyond that.

**How to repeat it.** The quick check takes under a minute, and a single part between a few minutes and an hour:

```bash
karoptimus run --level l1 --html
```

```bash
karoptimus run --level l2 --part Cooling --html
```

## 8. Talk instead of typing, December 29, 2026

**The question.** A microphone beside the message field saves typing, if it understands what people say. Which speech model is good enough, for which machine? And does the sound really stay there?

**What was done.** Three sizes of Whisper wrote down 30 pieces of lectures in Indian English (from [NPTEL](https://github.com/AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset)) and 20 sentences that were read aloud in American English (from [FLEURS](https://huggingface.co/datasets/google/fleurs)), on the processor of the laptop. A word counts as wrong if it's another one, missing, or too many. The graphics card isn't used, because it belongs to the AI that answers.

| Model | Download | Indian lectures | American sentences | Time for one piece |
| --- | --- | --- | --- | --- |
| Whisper Tiny | 33 MB | 73% right | 85% right | under 1 s |
| Whisper Base | 61 MB | 80% right | 90% right | 1 s |
| Whisper Small | 276 MB | 81% right | 93% right | 3 to 4 s |

So a PC with 12 cores and 12 GB of memory gets Small, other computers and fast phones get Base, and slower phones get Tiny. The lectures are free speech from large rooms, full of technical words, and their written form isn't free of mistakes either.

**Other languages.** In Hindi and Tamil, 20 sentences each, Small got 32% and 27% of the words right, and the two smaller ones practically none. That isn't usable, and the app says so before anybody downloads it.

**On four systems.** One known recording, 11 seconds of a speech from 1961, went into the real input, and the real app had to write it down:

| System | How the sound got in | Result |
| --- | --- | --- |
| Linux, GitHub's machine | through a sound device that reads a file | every word right, 7 s after the end |
| Windows, GitHub's machine | through a virtual sound cable | every word right, 6 s |
| macOS, GitHub's machine | through a virtual sound cable | every word right, 12 s |
| Android 17, emulated phone | into the microphone of the emulator, by hand through the app's own button | every word right, about 6 s, and the AI answered it |

NIC-05 looked at the connections between 268 and 364 times on the first three, after it had caught one that it planted itself: 0 connections to the outside.

**What isn't written down.** Silence, a fan, white noise, the hum of the mains and typing on a keyboard: nothing was written down for any of them. Without the small model that first looks for a voice, this kind of AI likes to add a "Thank you." that nobody said.

**What surprised us.** Windows refused the microphone on GitHub's machine without a question, because its privacy settings had never been asked there. The first version could only say that something went wrong. Now the app names the place in the settings. And the library that its makers publish for the Mac calls itself `1.9.6-dev` instead of `1.9.6`, so the app refused it at first.

**What this doesn't show.** Real microphones in real rooms. The recordings came out of files, and nobody has tried a real phone, a real Mac or a real Windows PC yet. 50 pieces of English are few, too: another choice would move these numbers by a few points.

**How to repeat it** on a machine whose sound output leads into its own input:

```bash
python tools/try_microphone.py --wired
```
