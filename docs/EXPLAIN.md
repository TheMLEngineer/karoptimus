# KarOptimus, explained from the ground up

This page goes through every module that exists today: the problem, how it works, the one decision that matters, what it can't catch, and two questions that a careful reader would ask, with honest answers.

**Who did what.** Karthikeyan Muthu designed KarOptimus with AI help: the goal, the 71 tests, the four planted faults and the marks are in his spec, and a review board approved it. Claude, an AI, wrote the code, the tests and this page. Where the spec was silent, Claude chose, and `STATE.md` lists each choice.

**The idea in four sentences.** A computer can count wrong without telling anybody. A program that looks for such faults can itself be broken, and then it says "all fine" forever. So KarOptimus plants faults first and only judges when it has caught them. Everything it saw goes into a file, and anybody can judge that file again and must reach the same verdict.

```text
adapter measures  ->  recorder writes  ->  judge decides  ->  bundle packs  ->  replay judges again
                        ^                    ^
              faults prove the detector    catalog holds the marks          watchdog can stop everything
```

The runner calls these parts in this order. The Linux adapter measures for real. The stand-in for the demo has made-up values.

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

**How it works.** It takes readings and compares them with the limits from the catalog: temperature at the chip's own limit for 5 seconds, battery below 50% without mains, too little free memory or drive space, a closed lid. After a stop it writes one event, and every unfinished test becomes `NOT_CHECKED:WATCHDOG_ABORT`. The exit code is 3.

**The decision that matters.** Silence is a reason to stop. If no reading arrives for 3 seconds, the run ends, and the same goes for the temperature of the processor or of the part under test, if it was there and disappears. A part that isn't under test may go quiet, because an idle laptop graphics chip switches itself off. The other choice, to go on until somebody reports danger, fails exactly when the sensor or its driver has crashed.

**What it can't catch.** Anything faster than its readings, and a sensor that keeps sending the same wrong value. It has never stopped a machine that was really overheating, only planted readings.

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

**How it works.** `base.py` says what an adapter offers: its sensors, and one probe for each test, which gives back two measurements, with the planted fault and without. An adapter measures and never judges. `linux.py` is the real one (chapter 10). `mock_replay.py` is for the demo. It has a table of made-up values for the demo and the tests, and it writes SYNTHETIC and `simulated: true` into every made-up line. The planted faults of the live check say `planted: true` instead. The files for Windows, macOS and Android are placeholders that raise "Milestone 2".

**The decision that matters.** The word SYNTHETIC sits in the measurement lines, and the judge puts it into the line on top. With a warning only on the screen, the demo's zip could be passed on as a real result.

**What it can't catch.** Somebody who writes an adapter that lies and leaves out the word.

**So the demo tests nothing on my machine?**
Right. Its 67 tests have made-up values. Only the four detector faults are real checks.

**How would you add a new system?**
Write one class like `Linux`. Linux itself was the proof of the plan: judge and bundle didn't change for it, and the catalog only got new names for values that are shown.

---

## 9. The command line: `cli/main.py`

**The problem.** Scripts don't read sentences, they read exit codes.

**How it works.** `verify-detector`, `demo`, `replay`, `list` and `run`, each also with `--json`. The exit codes: 0 no FAIL, 1 a FAIL or a replay that differs, 2 detector not verified, 3 stopped by the watchdog, 4 own error.

**The decision that matters.** Python's own habits collide with these codes. An uncaught error exits with 1, which here means "the hardware failed", and a typing mistake exits with 2, which means "detector not verified". Both are caught and give 4. Otherwise a script could blame a machine for a typing mistake.

**What it can't catch.** A script that ignores the exit code.

**Why does `run` refuse root?**
It only needs to read. A test program with all rights could do more damage than the faults it looks for.

**What does exit code 0 promise?**
That no test gave a FAIL. A NOTE also gives 0, unless you add `--strict`. It doesn't promise that the machine has no fault.

---

## 10. A real run: `engine/runner.py`, `engine/telemetry.py`, `engine/history.py` and `adapters/linux.py`

**The problem.** A real machine is messy. Sensors are missing, other programs run, and a test can break off in the middle.

**How it works.** The runner plants the four faults first. If one is missed, no test runs. Then a second thread, the sidecar, asks the sensors ten times a second, writes each answer down and shows it to the watchdog. Meanwhile the runner does one test after the other: first with the planted fault, then for real. In the end it packs the bundle and replays it once before handing it out.

**The decision that matters.** The planted fault takes the same way as the real measurement. A flipped bit is flipped in the card's own memory, a delay is a real wait, and a false reading goes through the same function as the true one. If the test misses its plant, its real result doesn't count.

**What it can't catch.** Anything that needs more than a short look. The whole level takes about 40 seconds. A fault that shows up after an hour of heat stays hidden, and that's what the longer levels are for.

**Why does `fresh` exist?**
Asking ten times a second doesn't mean ten new values. The drive answers every time, but its temperature may be minutes old. So a value counts as fresh only if it changed, and the time between changes is written next to it.

**What did the real hardware teach that the plan didn't know?**
Four things. The first clock test used `np.add.accumulate`, and small cores gave 0.56 or 1.77 ns for the same work, because they sometimes predict a step through memory. Now the running value stays in a register. The link test saw generation 3 instead of 4, because a card with nothing else to do saves power, so now the card works while copying. A web page from a cache told a time that was 10 seconds old, so now two servers are asked. And the filter for private words had cut the processor's name.

**Why is the speed forecast only a third of the limit?**
The limit says how fast the memory could deliver the weights. A small model spends most of its time on other things, such as starting each piece of work. The share that this machine reaches, η, is measured with the reference model and kept. On the first day it comes from the same run with another prompt, and the report says so.

---

## 10. Do the tests notice anything? The sabotage table

A test suite that can't fail proves nothing. `tools/sabotage.py` breaks a copy of the code in ten places, one at a time, and runs all tests after each one. This is its output from December 25, 2026:

| # | What was broken | Tests that went red | One of them |
| --- | --- | --- | --- |
| 1 | The judge reads `>=` as `>` | 281 | `test_bundle.py::test_a_forged_verdict_or_report_shows_the_first_difference` |
| 2 | The judge skips the plant check | 89 | `test_judge.py::test_a_test_without_its_plant_or_without_its_real_line` |
| 3 | A missing value counts as 0 | 230 | `test_bundle.py::test_less_evidence_survives_the_bundle` |
| 4 | An unverified detector no longer blocks the run | 5 | `test_judge.py::test_one_missed_fault_makes_the_whole_run_not_checked[BITFLIP]` |
| 5 | The recorder has no lock | 3 | `test_recorder.py::test_eight_threads_leave_no_gap` |
| 6 | The recorder's filter lets user names through | 3 | `test_bundle.py::test_the_machine_description_is_cleaned` |
| 7 | The replay doesn't compare the SHA-256 values | 1 | `test_bundle.py::test_a_changed_file_is_refused_by_its_hash` |
| 8 | The watchdog ignores silence | 4 | `test_watchdog.py::test_silence_stops_the_run` |
| 9 | The matrix check forgets its 20 random lists | 21 | `test_bundle.py::test_a_forged_verdict_or_report_shows_the_first_difference` |
| 10 | A limit in the catalog moves from 0.80 to 0.79 | 2 | `test_marks.py::test_every_limit_on_its_edge_and_one_step_beyond[PWR-04-1]` |

10 of 10 noticed

The third column shows how many tests went red. Rows with a small number deserve a look: only one test guards the comparison of the SHA-256 values, because the other checks of the zip notice most damage first.

**What this doesn't show.** Ten sabotages are ten samples, chosen by the same AI that wrote the code. A fault of a kind that nobody thought of could still slip through.
