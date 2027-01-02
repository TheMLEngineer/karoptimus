# KarOptimus, explained from the ground up

This page goes through every module that exists today: the problem, how it works, the one decision that matters, what it can't catch, and two questions that a careful reader would ask, with honest answers.

**Who did what.** Karthikeyan Muthu designed KarOptimus with AI help: the goal, the 71 tests, the four planted faults and the marks are in his spec, and a review board approved it. Claude, an AI, wrote the code, the tests and this page. Where the spec was silent, Claude chose, and `STATE.md` lists each choice.

**The idea in four sentences.** A computer can count wrong without telling anybody. A program that looks for such faults can itself be broken, and then it says "all fine" forever. So KarOptimus plants faults first and only judges when it has caught them. Everything it saw goes into a file, and anybody can judge that file again and must reach the same verdict.

```text
adapter measures  ->  recorder writes  ->  judge decides  ->  bundle packs  ->  replay judges again
                        ^                    ^
              faults prove the detector    catalog holds the marks          watchdog can stop everything
```

Five adapters exist: a stand-in with made-up values for the demo, and one each for Linux, Windows, macOS and Android, which measure a real machine.

---

## 1. Schemas: `schemas/load.py` and three `.schema.json` files

**The problem.** Three programs that exchange data drift apart. One writes `"value": "12"`, the other expects `12`, and a check quietly compares text with a number.

**How it works.** A schema is a written contract for a document: which fields exist, which type they have, which combinations are forbidden. There is one for the report, one for a telemetry line and one for a measurement line. `tools/extract_spec.py` copies them out of the spec. A test runs the script again and compares, so the spec and the code can't part ways. Some rules cover several fields at once: if the detector missed a fault, the schema itself refuses a report that says OK.

**The decision that matters.** Reading JSON strictly. Python's reader accepts `NaN` and turns `1e999` into infinity, although neither is valid JSON. Both compare in strange ways: `NaN < 0.8` is false, so a mark "worse than 0.8" would never fire. Here they are refused, and a real NaN travels as the text `"NaN"`. With the usual reader, a broken value could have ended as an OK.

**A trap worth telling.** The `jsonschema` library checks dates only if an extra package is installed. If not, it skips the check without a word. This project brings its own date check, because a check that is silently off is worse than none.

**What it can't catch.** A value that has the right form and is wrong. A temperature of 20 °C under full load fits the schema.

**Why is the schema in the spec and not in the code?**
So that there is one source. The code copies it, and a test fails as soon as both differ.

**Doesn't checking every line cost time?**
Yes, a fraction of a millisecond per line. At 10 lines per second that doesn't matter. Replaying a whole night would take a while, and nobody has measured that yet.

---

## 2. The catalog: `registry/tests_catalog.yaml` and `load.py`

**The problem.** 71 tests with 71 different limits. Spread over the code, nobody could check them, and every change of a limit would be a change of the program.

**How it works.** One file holds each test: its texts from the spec, its marks, its own planted fault, and who is suspected if it fails. A mark is a small rule: *status FAIL if `hw_brake` is true and `margin_c` is at least 15*. FAIL is looked at first, then NOTE, and OK is what remains. The texts are copied by script and compared with the spec row by row. The marks were written by hand from the texts, by Claude.

**The decision that matters.** Marks are data, not code. That gives two things: you can change a limit without touching Python, and each bundle can carry the exact marks it was judged with. With limits in the code, a bundle from last year would be judged with this year's limits, and "replay" would mean nothing.

The catalog also holds numbers that aren't limits. `method_params` fixes how a test is done, for example 256 MiB per memory block, so that every adapter does the same. `raw_inputs` names the values behind each ratio. A line with `bandwidth_ratio` must also show the measured and the rated speed, so you can divide them yourself. A test checks that for the demo. The judge doesn't check it for a real machine.

**What it can't catch.** A mark that is wrong. The tests prove that the rule does what the text says, on the edge and one step beyond. They don't prove that 0.80 is the right number. Every mark is a proposal until real machines confirm it. That's why GPU-05 and AI-02 can't give a FAIL before ten machines have confirmed them, and AI-03 gives no verdict at all until then. Its value is still on record.

**Where do the limits come from?**
From the spec. Exact tests need no experience: one wrong sum is one too many. The limits for speed and heat are proposals, and most of them give a NOTE at most.

**YAML can run code when it's loaded. What about a bundle from a stranger?**
The safe loader is used, which can't create objects. Aliases are refused too, because a tiny file with nested aliases can grow to gigabytes in memory.

---

## 3. The recorder: `engine/recorder.py`

**The problem.** The most interesting moment of a test is the crash. A log that is written at the end doesn't exist then.

**How it works.** Like the flight recorder of a plane. Every line gets the next number, and a missing number means a lost line. A lock lets only one thread write at a time. Each line goes into a text file (JSONL) and into a small database (SQLite). The database refuses to change or delete a line. The start and the end of each test are forced onto the drive before the program goes on. A run without its last line "end" shows that something broke off, and the last "begin" shows during which test.

Before anything is written, it passes a filter. Only fields from a fixed list get through, and free text is cleaned of the user name, the home folder, the computer name and anything that looks like a serial number.

**The decision that matters.** A list of what is allowed, not a list of what is forbidden. If a later adapter adds a field "owner", it disappears, because nobody allowed it. With a list of forbidden fields, it would have been published.

**What it can't catch.** Sensor samples are handed to the system but not forced onto the drive each time, because that would load the drive during the test. A killed program loses none of them. A sudden power cut can lose the last few. And the cleaning of free text works with patterns, so an unusual serial number in a text could slip through. "Append only" also protects against mistakes, not against somebody who edits the file with other tools.

**Why two files with the same content?**
The text file survives almost everything and goes into the bundle. The database can be searched and protects itself against changes. If they differ, one of them is damaged.

**What happens if eight threads write at once?**
They wait for each other. A test does exactly that, and another one uses a slow clock so that a missing lock shows up every time and not only by luck.

---

## 4. The four faults: `engine/faults.py`

**The problem.** A smoke alarm that never rang is either in a safe house or broken. From outside, both look the same.

**How it works.** Before a run, four faults are planted, and the detector must catch all of them.

| Fault | What happens | How it's noticed |
| --- | --- | --- |
| BITFLIP | One bit is flipped in a real matrix product | The check described below |
| STALL | A real pause inside a timed step | The step takes at least 3 times as long as the clean ones |
| CORRUPT | One byte is changed in a real temporary file | Its SHA-256 is another one |
| READING | One false temperature in a stream of made-up values | It jumps by 20 °C or more between two readings. Nothing is heated |

The check for BITFLIP is called Freivalds' algorithm. To verify that C = A·B, you could multiply again, which is slow. Instead you take a random list r of zeros and ones and compare A·(B·r) with C·r. That needs far less work. A wrong C escapes one list with a chance of at most one half, and 20 lists with at most one in a million. The numbers are whole and small enough that the computer never has to round. So there is no tolerance: equal or wrong.

**The decision that matters.** Every check also runs on clean data, and that result must be quiet. Without it, a check that always shouts would "catch" all four faults and look perfect.

**What it can't catch.** The plants prove that the checker is awake. They don't prove that it would find a truly sick chip. Only broken hardware can show that, and nobody has tried it with this project. The check works on the processor today, not on a graphics card.

**Why is one of the four only simulated?**
A real heat spike would mean overheating somebody's laptop. The report says `simulated: true`, so nobody can mistake it.

**Couldn't you flip a bit that the check misses?**
Flipping the sign of a zero changes nothing, because -0 equals 0. The plant avoids zeros. A test flips each of the 32 bits in ten different products, and all are caught.

---

## 5. The judge: `engine/judge.py`

**The problem.** If a verdict depends on the time, the machine or the mood of the code, nobody can check it afterwards.

**How it works.** The judge is a pure function: the catalog, the measurements and the events go in, the verdict comes out. It opens no file, asks no clock and doesn't know which system it runs on. For each test it goes in this order:

1. Is there a reason why nothing was measured? Then NOT_CHECKED, with that reason.
2. Did this test catch its own planted fault? If not, NOT_CHECKED, whatever the real value says.
3. Only now the real value: FAIL if a FAIL rule fits, else NOTE if a NOTE rule fits.
4. OK, but only if every value that a rule needs is there.

Some machines can't give every value. Without admin rights, Windows only says whether a drive is healthy or not. A line may then declare `RUN:LIMITED` and must say in words what was missing. Only then does the judge use the smaller set of marks for that case, and the planted fault must be caught by that same set. If a value that is there crosses a hard limit of the full set, it's still a FAIL.

Where no rated speed is known, a machine is compared with its own best day. That is the median of its three best clean runs, so one lucky run doesn't raise the bar (`engine/baseline.py`).

The worst status becomes the status of the run. If one of the four detector faults was missed, the run is NOT_CHECKED and the AI setup is blocked, even if every test looks fine. It's also blocked after a stop by the watchdog and when no test reached a verdict.

**The decision that matters.** A missing value is never an OK. It would be easy to skip a rule whose value is missing. Then a machine without any sensor would pass everything. Here it ends as `NOT_CHECKED:NO_SENSOR`.

**What it can't catch.** The judge believes the measurements. If an adapter reads the wrong sensor, the verdict is wrong and perfectly repeatable. And a machine compared with itself hides a fault that was there from the first day.

**Change it live: how do you make a limit stricter?**
In the catalog, not in the judge. Change `value: 0.80` to `0.85` and run `pytest -q`. The edge test for that limit goes red, because it holds the number from the spec. That's intended.

**Why does FAIL come before NOTE?**
A value can fit both rules. A stuck emergency brake is also "a brake is on". The more serious rule must win.

---

## 6. The watchdog: `engine/watchdog.py`

**The problem.** A hardware test makes heat, drains the battery and fills the memory. The program that does that must know when to stop.

**How it works.** It takes readings and compares them with the limits from the catalog: temperature at the chip's own limit for 5 seconds without a break, or at once within 2 °C of the point where the chip switches itself off, battery below 50% without mains, too little free memory, a closed lid. The drive needs more room for a long run than for a short one, and only the space that this user may still use counts. After a stop it writes one event, and every unfinished test becomes `NOT_CHECKED:WATCHDOG_ABORT`. The exit code is 3.

**The decision that matters.** Silence is a reason to stop. If no reading arrives for 3 seconds, the run ends, and the same goes for the temperature of the processor or of the part under test, if it was there and disappears. A part that isn't under test may go quiet, because an idle laptop graphics chip switches itself off. The other choice, to go on until somebody reports danger, fails exactly when the sensor or its driver has crashed.

**What it can't catch.** Anything faster than its readings, and a sensor that keeps sending the same wrong value. On a real machine the telemetry of section 11 feeds it.

**How do you test "5 seconds" without waiting?**
The clock is a parameter. The test turns it by hand, so the whole file runs in well under a second.

**Your own planted heat spike: doesn't it stop the run?**
Planted readings are marked and don't count while faults are being planted. They don't count as a sign of life either. If a planted reading appears during a real test, that's an error in the program, and it says so.

---

## 7. Bundle and replay: `engine/bundle.py`

**The problem.** "It worked on my machine" is not evidence. Someone else must be able to check a verdict without owning the machine.

**How it works.** The bundle is a zip with the catalog, the measurements, the sensor lines, the report, the verdict and a manifest with the SHA-256 of each file. The replay checks all hashes, judges the measurements again with the catalog in the bundle, and compares the result with the stored verdict, byte by byte. For that, the verdict has one fixed form: keys sorted, no spaces, no time, no run ID.

A bundle is treated as a stranger's file. It's read in memory and never unpacked to the drive. Unknown names, paths with `..`, double names, a compressed zip and more than 200 MB are refused. The packed log is unpacked only up to that limit, so a small file can't fill the memory.

A long run makes a long log. So L3 and L4 ask the sensors once a second and not ten times, and a log of 1,000,000 bytes or more is stored with gzip. The head of that gzip file is always the same ten bytes, without a time or a name. The replay takes the packed bytes as they are and never packs again, because another version of the packing library may turn the same text into other bytes. That would look like a forgery although nobody changed anything.

**The decision that matters.** The bundle keeps the measurements, not only the verdict. That's what lets somebody else disagree. The second one: the zip itself can be rebuilt from its files to exactly the same bytes, so the replay rebuilds it and compares. That way a changed byte is noticed even in a corner of the zip that no hash covers, such as a date. The price is that the zip itself isn't compressed.

**What it can't catch.** A careful forger. Whoever changes a measurement can also compute new hashes and a new verdict, and the replay says IDENTICAL. It proves "this verdict follows from these measurements", not "these measurements are true". A signature would help against changes on the way. It isn't built.

**Does the replay repeat the test?**
No. It repeats the judgement. Heat and crashes don't come back on another machine.

**Why could the same input give different bytes at all?**
The order of a set in Python can change from start to start, and formats can depend on the language settings. A test replays the bundle in new processes with other settings for hash order, time zone and language.

---

## 8. Adapters: `adapters/base.py` and `mock_replay.py`

**The problem.** Every system reads its sensors in another way. That mess must not reach the judge.

**How it works.** `base.py` says what an adapter offers: run a test with its planted fault, run it for real, read the sensors once. An adapter measures and never judges. `mock_replay.py` has a table of made-up values for the demo and the tests, and it writes SYNTHETIC and `simulated: true` into every made-up line. The planted faults of the live check say `planted: true` instead. Linux, Windows and macOS are real and have sections of their own below. Android is a placeholder.

**The decision that matters.** The word SYNTHETIC sits in the measurement lines, and the judge puts it into the line on top. With a warning only on the screen, the demo's zip could be passed on as a real result.

**What it can't catch.** Somebody who writes an adapter that lies and leaves out the word.

**So the demo tests nothing on my machine?**
Right. Its 67 tests have made-up values. Only the four detector faults are real checks.

**How would you add a new system?**
Write six small files: cores and programs, sensors, the drive, connections, the log, and a class that says what this system can't tell. The tests themselves are in `adapters/shared` and stay as they are. Windows and macOS were added that way, and the judge didn't change.

### Windows and macOS: `adapters/shared`, `adapters/windows`, `adapters/macos`

**The problem.** The same test must mean the same on every system, but each system answers other questions, and some answers are only for administrators.

**How it works.** `adapters/shared` holds the tests, and it asks for things by one name: `system.cores()`, `storage.DirectFile`, `network.sockets()`, `logs.new_lines()`. `adapters/here.py` picks the files of the system it runs on. Everything goes through the system's own libraries with `ctypes`, or through its own tools.

| Question | Linux | Windows | macOS |
| --- | --- | --- | --- |
| Read past the cache | `O_DIRECT` | `FILE_FLAG_NO_BUFFERING` | `F_NOCACHE`, after the old pages were thrown out |
| Really on the drive | `fdatasync` | `FILE_FLAG_WRITE_THROUGH` | `F_FULLFSYNC` |
| Health of the drive | record from UDisks2 | NVMe page 2, else only "healthy or not" | only "verified or not" |
| Tie work to a core | yes | yes | no, macOS ignores the wish |
| Processor temperature | yes | no | no, only a word such as "serious" |
| Hardware errors | kernel log | WHEA events | system log and crash reports |

**The decision that matters.** On Windows many tools load a driver called WinRing0 to read the processor's temperature. It gives every program the keys to the hardware, and Defender blocks it for good reason. KarOptimus doesn't use it. So COOL-02 and COOL-03 see less on Windows and say so with `RUN:LIMITED`.

**What it can't catch.** The watchdog can't see the processor's temperature on Windows and macOS. It still stops for a hot NVIDIA card, a low battery, full memory and a full drive, and the processor's own protection stays in place.

**Why does "access denied" never count as "no errors"?**
Because a log that nobody may read looks just like a clean one. It ends as `NOT_CHECKED:PRIVILEGE`.

---

## 9. The command line: `cli/main.py`

**The problem.** Scripts don't read sentences, they read exit codes.

**How it works.** Twelve commands, each also with `--json`: `run`, `verify-detector`, `match`, `fetch`, `setup`, `karo`, `pulse`, `report`, `replay`, `list`, `demo` and `sysprobe`. The exit codes: 0 no FAIL, 1 a FAIL, a replay that differs or an answer that is "no", 2 detector not verified, 3 stopped by the watchdog, 4 own error, 130 stopped by the person. With `--live`, progress and readings come as JSON lines on the error stream, for a window.

**The decision that matters.** Python's own habits collide with these codes. An uncaught error exits with 1, which here means "the hardware failed", and a typing mistake exits with 2, which means "detector not verified". Both are caught and give 4. Otherwise a script could blame a machine for a typing mistake.

**What it can't catch.** A script that ignores the exit code.

**Why does `run` refuse to work as root?**
Because it doesn't need to. A program that heats a machine on purpose shouldn't also be able to change it.

**What does exit code 0 promise?**
That no test gave a FAIL. A NOTE also gives 0, unless you add `--strict`. It doesn't promise that the machine has no fault.

---

## 10. The live run: `engine/runner.py` and `engine/history.py`

**The problem.** 71 tests need the same things around them: a proven detector, sensors, a watchdog, a record. If each one did that by itself, one would forget it.

**How it works.** The runner plants the four faults first. Then it starts the telemetry and the watchdog and calls one test after the other. Each test brings back two results: one with its planted fault, one real. The runner writes both down, and the judge decides. At the end it packs the bundle and replays it at once. If that replay differs, the run is an error and no result.

The history is a table in `karoptimus.db`, a small SQLite file that stays on the machine. Rows are only added, and the file itself refuses to change or delete one. It holds the best speeds, the versions of all drivers, and a mark that says which test is running. If the machine freezes, the next run finds that mark, and MIX-04 names the test.

**The decision that matters.** The plant and the real value go through the same code. A plant with a path of its own would only prove that path.

**What it can't catch.** A mistake that hits plant and real value alike. That happened while this was built: the test for the link timed a copy that never crossed the link. It caught its plant and still reported 219 GB/s over a link for 15.75. Now it refuses speeds that the link can't carry.

**What if a test crashes?**
It becomes NOT_CHECKED with the error in the record, and the others go on. It's never an OK.

**Which runs count as "best day"?**
Only clean ones: detector proven, not stopped, no FAIL. The reference is the median of the three best.

---

## 11. Telemetry: `engine/telemetry.py`

**The problem.** The watchdog can only stop what it sees, and it must see while the machine works at its limit.

**How it works.** A thread asks all sensors ten times a second, or once a second in long runs, writes the answers down and shows them to the watchdog. Each line says how often the sensor really brings something new. NVIDIA's driver does so about twice a second, so most of its lines say `fresh: false`.

**The decision that matters.** The tests must leave it room to breathe. The first memory tests asked the system for so much memory at once that the thread stood still for 3 seconds, and the watchdog ended the run. The limit stayed. The tests now work in small pieces.

**What it can't catch.** Peaks shorter than its rhythm.

**Why not a process of its own?**
It would survive more, but it would also have to pass every reading on. If the gaps come back, that's the next step.

**What happens when a sensor is missing?**
The line says so, with a reason. A missing value is never a zero.

---

## 12. Linux: `adapters/linux/`

**The problem.** The tests need exact work on the card, and a slow or wrong answer must come from the hardware and not from our own code.

**How it works.** `card.py` runs small programs on the card through WebGPU, in pieces of about 100 ms, so that the screen stays usable. `engine.py` runs llama.cpp, one token at a time. `sensors.py` and `nvidia.py` read what the system shows to every user. The tests are in `probes/`, one function each. The graphics packages are loaded only when a test needs them, so the core runs without them, and a test proves that.

**The decision that matters.** Known answers. The matrices hold whole numbers so small that even FP32 must hit them exactly. Then one wrong bit is one wrong bit, and nobody has to discuss rounding.

**What it can't catch.** Memory that another program holds, because nobody else may write there. Faults in the parts of the card that draw pictures. And everything that needs root, such as the power of the processor.

**The drive tests write. Doesn't that wear it out?**
A long run writes about 6 GB. SSD-01 reads the drive's own health record before that, and if it reports damage, nothing is written. The night shift writes one file and then only reads it.

**Why is there a helper for root, if nothing needs root?**
For one comparison: the rated speed of the memory. `karoptimus-sysprobe` reads it, prints it and changes nothing. Without it, the memory is compared with its own best day.

---

## 13. Do the tests notice anything? The sabotage table

A test suite that can't fail proves nothing. `tools/sabotage.py` breaks a copy of the code in ten places, one at a time, and runs all tests after each one. This is its output from December 26, 2026:

| # | What was broken | Tests that went red | One of them |
| --- | --- | --- | --- |
| 1 | The judge reads `>=` as `>` | 336 | `test_bundle.py::test_a_forged_verdict_or_report_shows_the_first_difference` |
| 2 | The judge skips the plant check | 91 | `test_judge.py::test_a_test_without_its_plant_or_without_its_real_line` |
| 3 | A missing value counts as 0 | 271 | `test_bundle.py::test_less_evidence_survives_the_bundle` |
| 4 | An unverified detector no longer blocks the run | 5 | `test_judge.py::test_one_missed_fault_makes_the_whole_run_not_checked[BITFLIP]` |
| 5 | The recorder has no lock | 4 | `test_pulse.py::test_the_time_is_a_hard_limit` |
| 6 | The recorder's filter lets user names through | 4 | `test_bundle.py::test_the_machine_description_is_cleaned` |
| 7 | The replay doesn't compare the SHA-256 values | 1 | `test_bundle.py::test_a_changed_file_is_refused_by_its_hash` |
| 8 | The watchdog ignores silence | 4 | `test_watchdog.py::test_silence_stops_the_run` |
| 9 | The matrix check forgets its 20 random lists | 60 | `test_bundle.py::test_a_forged_verdict_or_report_shows_the_first_difference` |
| 10 | A limit in the catalog moves from 0.80 to 0.79 | 2 | `test_marks.py::test_every_limit_on_its_edge_and_one_step_beyond[PWR-04-1]` |

10 of 10 noticed

The third column shows how many tests went red. Rows with a small number deserve a look: only one test guards the comparison of the SHA-256 values, because the other checks of the zip notice most damage first.

**What this doesn't show.** Ten sabotages are ten samples, chosen by the same AI that wrote the code. A fault of a kind that nobody thought of could still slip through.

---

## 14. Which AI fits: `engine/matcher.py`, `engine/roofline.py`, `engine/gguf_meta.py`

**The problem.** "Does this model run on my laptop?" is usually answered with a table of other people's laptops.

**How it works.** To write one word, a model has to be read from memory once. So memory speed divided by model size is a limit that no trick gets past. The matcher takes the speed that was measured on this machine, adds a fixed time for each word that was measured too, and so forecasts words per second. A model fits if its file, the memory of a long chat and 1 GB for everybody else go into the memory that is really free. The list holds ten public models with their size and SHA-256. Your own file works too: only its header is read, never the weights.

**The decision that matters.** Two numbers instead of one. With a single factor, a small model made large ones look slower than they are, because the fixed time weighs more when there is little to read.

**What it can't catch.** Whether the answers are any good. It knows how fast a model is, and not how clever.

**What if the machine has a FAIL?**
Then no AI is offered. Only five faults may be overruled by hand, because a fresh and checked download doesn't meet them.

---

## 15. Fetch it and try it: `runtime/assets.py` and `engine/setup.py`

**The problem.** A file of 9 GB arrives in pieces over a line that breaks. And a forecast is only a forecast.

**How it works.** The download goes into a file beside the target. If it breaks, it goes on, but only if the server can prove that the file is still the same one. At the end the whole file is hashed. One wrong byte, and it's deleted. Then four gates: every layer on the card, three equal and right answers, at least 80% of the forecast, and faster than people read. If a model is too large or too slow, the next smaller one gets its turn, twice at most.

**The decision that matters.** A wrong answer never leads to a smaller model. It means that the machine calculates wrongly, and a smaller model would only hide that. So it ends at once.

**What it can't catch.** One sum isn't an exam. It shows that the model runs, not that it's good.

**A mistake that the first live trial showed?**
The question had an example with a 0 in it, and the small model copied the 0. All three answers were equal and wrong. The fault was in the question.

---

## 16. Karo: `karo/`

**The problem.** A report with 71 tests is honest and hard to read. And a helper that sends it to a server would give away what the machine is.

**How it works.** A small language model runs on your own machine, in a process of its own (`karo/worker.py`). It gets one page of facts from a bundle that was checked first, at most 2,500 tokens, and the question. It has no tools: it can't start a program, write a file or open a connection. Below its answer the program itself prints the verdict and each NOTE with the first step, from fixed texts. That part is always right.

**Which model?** Qwen3 4B from 6 GB of free card memory on, and Qwen3 1.7B below that or without a card. The tiny reference model stays what it was: a yardstick for the tests. It read reports too poorly.

**One voice.** Karo is the chief engineer of this one device: calm, loyal, offline, and never willing to let a wrong claim pass. It answers in the language of the question: English, Hindi, or Hindi in English letters. Which one that is, plain rules decide and no model (`karo/persona.py`, `karo/language.py`). Up to version 1.2.4 there were three tones to choose from. Nobody needs a choice before the first question.

**Why a process of its own?**
Because of the tests. A test of the card's memory is worth nothing while a language model lies in it, and a library that says it has freed everything can be wrong. When a process ends, the driver takes back every byte. So `engine/gpu_lease.py` starts the worker with the first question, ends it after two minutes without one, and ends it the hard way before every run. Then it asks the driver whether the memory is really free. The worker's number is in a small file, so a run in another window finds it too.

**The decision that matters.** Nobody has to believe that nothing leaves the machine. Inside the worker, a hook in Python refuses connections. Outside of it, a watcher reads the kernel's own list of the worker's connections twenty times a second. Before the first word, the worker opens a planted connection. If the watcher misses it, there is no OK.

**Where its numbers come from.** Out of the database, never out of the question (`runtime/karo.py`). Every sentence is held back until each of its numbers was found with the same unit, the same part and the same machine. One with a strange number is left out, and so is one that calls the machine healthy or certified. The window says how many were left out. On a phone with little memory no model runs at all, and Karo answers with the measured facts alone.

**What it can't catch.** A connection from native code that lives shorter than 50 ms, between two looks. And a wrong thought without any number in it: that passes, because the program checks numbers and not reasoning.

**What about its voice?**
That's section 28. On the command line, `--tts` can also call a speech program that you installed yourself.

---

## 17. Pulse: `engine/pulse.py`, `engine/history.py`, `engine/autostart.py`

**The problem.** Machines get worse slowly, or overnight with a new driver. Nobody notices 20%.

**How it works.** Four short tests after a start, at most 30 seconds, about 6 here. Speed, chip, layers, driver and one fixed answer are compared with the best day. From ten starts on there is also a z-score that a single bad day can't bend.

**The decision that matters.** What was called a drift never becomes the new normal. Otherwise a slow machine would be fine again after a week. Only after a new driver another answer is expected: it's named once. `--accept` starts anew.

**What it can't catch.** A machine that was already slow on its first day.

**Does it start by itself?**
Only if you ask with `karoptimus pulse install-autostart`. That writes two files and a link into your own folders, and `uninstall-autostart` takes away exactly those.

---

## 18. The page: `report/html.py`

**The problem.** A report for people should open everywhere, also in ten years and without a network.

**How it works.** One HTML file with everything in it, charts too. No script, no font, no address. A rule in its head tells the browser to refuse all of that anyway.

**What stands at the top.** A verdict, six rings, and one card for each number with a bar that shows what is usual for this chip. `engine/glance.py` decides which cards there are, for the page and for the window, so the two can't tell different things. The proof of the detector, the curves and all 71 tests lie in drawers below, and each FAIL or NOTE has a line of its own at the top.

**The decision that matters.** The replay draws the page again and compares every byte. So nobody can change a word in it and mend the hashes: the page has to follow from the measurements, like the verdict.

**What it can't catch.** A page that somebody sends you without its bundle. Then there's nothing to compare it with.

---

## 19. The window: `karoptimus/shells/app/`

**The problem.** A window that hangs while a test runs looks broken. A window that works while a test runs disturbs what is measured.

**How it works.** Every long job is the same command line that everybody can type, as a process of its own: `karoptimus run --json --live`. It tells its progress as JSON lines. A thread puts them into a mailbox, and the window looks into it three times a second. The mailbox has a limit. A new reading takes the place of the old one, so a slow window never falls behind, and results are never thrown away.

Six files know no Flet: what the window shows, what the buttons do, how a job is run, which models there are, what the open ones do, and how somebody is listened to. So the tests need no screen.

**The decision that matters.** Cancel closes the input of the job. The job then ends as with Ctrl-C: it closes the card, deletes its files and gives no verdict. The same thing happens by itself if the window crashes, because the system closes that input. So no load is ever left running without anybody who looks at it.

**What it can't catch.** The window draws with the card too. During a run it moves little, but it isn't nothing. Who wants the cleanest numbers uses the command line.

**Why doesn't the core import the window?**
Because it has to run on a phone or a server too. A test reads every file of the core and fails if one of them names Flet.

**Does an opened report have to be trusted?**
No. The window replays it first, and shows only what comes out the same.

---

## 20. Every kind of AI: `engine/kinds.py` and `specs/models_catalog.json`

**The problem.** "Which AI fits?" once meant language models only. People also want pictures, sound, video and search.

**How it works.** Each model of the list names its kinds, its family, its license and the SHA-256 of its file. Language models get a forecast from the measured memory speed. For companions, such as an image model, only the fit is calculated. Five of the eight run inside the app, see [24](#24-ai-that-opens-inside-the-app-runtimes-and-karoptimusshellsappworkspacepy). For the others `karoptimus guide` says how their makers start them.

**The decision that matters.** Nobody has measured how fast an image model is on your card. Then the card says so, and shows no number. Only two makers name a speed themselves, and it stands there as theirs.

**What it can't catch.** A maker who puts another file under the same name. The SHA-256 then stops the download, but the entry in the list is out of date.

**Why are models without refusals in the list?**
Because people look for them anyway, and a list with checked files is safer than a random download. They're off until somebody asks, never chosen by themselves, and the program says that the judgement is then yours.

---

## 21. Karo's map and lessons: `karo/diagrams.py` and `karo/teacher.py`

**The problem.** Karo's model has to be downloaded first and can be wrong. Many questions have an answer that stands in the report already.

**How it works.** Plain rules read the report. The map has six stations, from the plug to the answer, each with the colour of its worst test. The same stations become a drawing in the page, a picture in the window and boxes of characters in a terminal. Five buttons give a map, a comparison, cause and effect of each finding, what closing programs would bring, and three questions.

**The decision that matters.** Every number in a lesson is copied from the report by a plain rule, so a lesson can't invent one.

**What it can't catch.** A question that no button has. That's what the model is for.

---

## 22. Checks that start by themselves: `engine/scheduler.py` and `engine/notify.py`

**The problem.** A check in the background can ruin a game, a film or somebody else's measurement. And a program that reports too often is switched off.

**How it works.** The system starts us, and in between nothing of ours is in memory. A gate looks for three seconds: mains, graphics card, processor, Karo, another check. If one of them is busy, one line goes into the log and nobody hears of it. The weekly and the monthly check are offered to the gate four times a day until one time fits.

**The decision that matters.** Everything is off until somebody chooses it, and switching off leaves no file behind. If the system refuses one timer, all of them are taken away again, so nothing half-done stays.

**What it can't catch.** Somebody who starts a game one minute after the gate has opened. The check then runs to its end, and other programs disturb what it measures.

---

## 23. When something breaks: `engine/diagnostics.py`

**The problem.** An error in a window is a frozen window or a wall of code. And what people paste into a public page often holds their name.

**How it works.** Everything a button starts goes through one place. An error that nobody expected becomes a card with a way back and a button that copies the details: version, system, the error, and the lines of our own code. Before that, the filter of the recorder takes out names, paths and serial numbers, and a second one addresses and long codes.

**What it can't catch.** A crash of the window's own program or of a driver. Then nothing of ours is alive to show a card.

---

## 24. AI that opens inside the app: `runtimes/` and `karoptimus/shells/app/workspace.py`

**The problem.** A list of models that fit helps nobody who then has to install Python and a second program first.

**How it works.** AI Studio is one page with one message field. `runtime/router.py` reads what is asked for with plain rules, a picture, a clip, a program or an answer, and takes the best model of that kind that is here. If none is here, a button under the question fetches one, and the question then goes on by itself. `manager.py` knows one exact release of each engine for each system, by address, size and SHA-256. `Get` fetches the engine if it's missing, then each file of the model, and goes on where it stopped. The archive of an engine is unpacked with suspicion: one folder, no path and no link that leads out of it, a limit for its size, and only the program, its libraries and the licenses. Before every start each file is compared with its sum again. `session.py` holds the three kinds of work: a chat, a drawing board, a dictation. Each runs in a process of its own, and NIC-05 watches it.

**The decision that matters.** Only one model holds the graphics card. `engine/gpu_lease.py` hands it from one to the next, ends the old process and waits until the driver counts 0 MB for it. After two quiet minutes the card is free by itself, and a health check takes it first, because a model in the memory would spoil what is measured.

**What it can't catch.** An engine that its makers built with a fault. The SHA-256 says that it's the file that was looked at, not that the file is good. And a finished program of somebody else is watched for connections, not walled in.

**Why does a system sometimes have no `Get`?**
Because the makers publish no program for it, or none that starts there. Then the app shows no card, instead of a button that ends in a guide.

**Why is there no speed on the card of an image model?**
Because nobody has measured it on your machine. After the first picture the card shows your own time.

---

## 25. A model that is too large: `engine/spill.py`

**The problem.** A model that doesn't fit into the graphics memory was once left out. But people may want to try it, and a slow answer can be better than none.

**How it works.** The card takes as many layers as really fit, with the chat and a reserve. The processor does the rest out of the main memory. The time for one token is then the time of both parts added up. The app shows such a model under "May run slowly on your machine", with `Download anyway`.

**The decision that matters.** A number appears only if both memories were measured on this machine. It is meant to be a little too low: Qwen3 14B with 32, 20 and 10 of its 41 layers on the card wrote 15, 7.5 and 4.8 tokens per second, and a test compares the estimate with these three. Slowness never refuses a model. Too little room on the drive still does.

**What it can't catch.** How a driver shares its memory. Some ask for more than they say, so loading is tried again with half of the layers, and then with none.

---

## 26. At home in the dock: `engine/desktop_entry.py`

**The problem.** On Ubuntu a program shows its own icon only if a small entry with its name lies in the person's folder. Without it the dock shows a stand-in, and a desktop keeps an old picture of a file for as long as it runs.

**How it works.** With each start of the window, the finished app looks whether its entry and its icons are there and right, and writes them only if they aren't. The entry names the icon and gives no path, so the desktop looks it up fresh. `install.sh` writes the same entry, and a test compares both.

**The decision that matters.** `uninstall.sh` deletes an entry only if it carries our own mark, and an entry that is a link to another place is left alone. A copy that somebody only tries out doesn't take the dock away from the installed one.

**What it can't catch.** A desktop that reads its icons only at login. Then the K appears after the next one.

---

## 27. Talk instead of typing: `runtimes/dictation.py`, `adapters/*/microphone.py` and `karoptimus/shells/app/talk.py`

**The problem.** Typing a long question is work, above all on a phone. But an app with a microphone has to earn trust: when does it listen, where does the sound go, and does it write down things that nobody said?

**How it works.** With the first tap the recording begins, and at the same moment a second process loads the model, so both are ready together. On a phone that's a part of the app itself, because Android lets no app start a program that came later. Each system has a recorder of its own of about 100 lines that delivers the same thing: 16,000 numbers a second. They stay in the memory. With the second tap they go through a pipe to that process, whisper.cpp writes them down there, and the process ends. Its connections are counted all the while, as with Karo.

**The decision that matters.** The words land in the message field and are never sent by themselves. Speech recognition mishears now and then, and the person should see it before an AI answers the wrong question.

**Against words that nobody said.** This kind of model likes to write "Thank you." when it hears only a fan. So a sound that is nearly silent isn't given to it at all, and a small second model has to find a voice first. In silence, a fan, white noise, the hum of the mains and typing on a keyboard, nothing was written down.

**What it can't catch.** Names, technical words and strong accents, and most languages other than English. Whoever sets Karo to Hindi is offered a larger model that knows it well. The model for a slow phone makes more mistakes than the one for a fast PC.

**Why isn't the recording done by a finished package?**
The usual one brings a sound library that needs a compiler or an installation on some systems. The four systems can record by themselves, so nothing has to be added.

---

## 28. Karo speaks: `karo/voice.py`, `karo/g2p.py` and `adapters/*/speaker.py`

**The problem.** Whoever asks aloud wants to hear the answer. The usual free voices need a dictionary program under the GPL, which doesn't fit into this package, or they send each sentence to a server.

**How it works.** The voice is Kokoro, a small model with a permissive license, one download of 93 MB. It doesn't read letters. It wants signs for sounds, and making those is our own work in `g2p.py`: English words come from the dictionary of Carnegie Mellon University, packed to 0.7 MB, and unknown words are spelled by rules. For Hindi a few rules are enough, because its letters nearly say how they sound. One rule matters most: some vowels are written and never said. A process of its own turns the signs into sound, on the processor, and a small part for each system plays it. The process ends with the answer, so between two answers it takes no memory.

**The decision that matters.** Karo speaks when somebody spoke, and stays quiet when somebody typed. The words always stand on the screen too. Each sentence goes to the voice only after its numbers were compared with the report. While the first one is heard, the next one is made. A tap ends it in the middle of a word, and so does the microphone, or it would write down what Karo is saying.

**On a phone without that download** the voice that Android brings along speaks, but only one that needs no network. Many of them ask a server, and those are never taken.

**What it can't catch.** A name from another language, and a rare Hindi word where the rule about silent vowels is wrong. A second AI wrote down what the voice said, and understood the English sentences word for word and the Hindi ones nearly so. That says the words can be understood. It doesn't say that the voice is beautiful.

---

## 29. One record for everything: `contracts/` and `specs/`

**The problem.** A phone, a laptop and a server each told their results in another shape, and the website kept a list of its own.

**How it works.** `contracts/types.py` holds one record, `Measurement`: value, unit, verdict, where the number comes from, and a note for the engineer. `contracts/ocptv_codec.py` writes it as JSON lines in the open format of the Open Compute Project and reads it back. `specs/` holds the two lists that the app and the website share: what is usual for which hardware, and the models.

**The decision that matters.** A value that the system keeps back is missing, with a reason. It's never 0. The record refuses a verdict of OK without a value.

**What it can't catch.** A sensor that lies with a believable number. Only the fixed answers that some phones are known for are recognised.

---

## 30. Who may work right now: `runtime/session.py`, `cancel.py` and `store.py`

**The problem.** A check, an AI and a download that run at once disturb each other. And a job that is ended by force leaves files half written.

**How it works.** One lock knows what the app does: nothing, a check, an AI or a download. A check makes a download wait and takes the card from an AI. Every long job gets a token and looks at it often, so it ends at a place where nothing is broken. One thread writes into the database, so two writers never meet.

**The decision that matters.** Nothing is ever killed from outside inside our own process. A job that doesn't look at its token would go on, so a test looks for waits without an end.

**What it can't catch.** A driver that hangs inside a call. Then the process is ended, because nobody can look at a token in there.

---

## 31. Many servers: `runtime/fleet.py` and `probe/drivers/server_oob.py`

**The problem.** With many machines the question changes from "is it good?" to "which one is unlike the others?".

**How it works.** One list names the servers. Each one is asked over SSH, first without load and then with the Quick Check, a few of each rack at once. The answers are the same JSON lines as in a bundle. `probe/judge.py` compares servers with the same parts by the middle of their values.

**The decision that matters.** No program stays on a server. The command there ends as soon as its input ends, so a broken line leaves no load behind.

**What it can't catch.** A fault that all servers share, because then the middle is wrong too. And it has only been tried with simulated servers, see [FLEET.md](FLEET.md).
