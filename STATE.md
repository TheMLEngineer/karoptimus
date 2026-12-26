# State of Milestones 1 to 5

Milestone 1 is closed with step 12. Milestone 2, steps 13 to 18, was built a second time from scratch, on the branch `milestone-2`. The first attempt is kept on the branch `milestone-2-first-attempt`. The order of all steps is in `ROADMAP.md`. Every tick carries one line of proof, taken from a command on December 25 or 26, 2026.

## Blocked

Nothing.

## Steps

- [x] 0. Repository, environment, license. The license text is the one from the Apache-2.0 package `packaging`.
- [x] 1. Schemas. `python tools/extract_spec.py --check` prints `same` for all 6 files.
- [x] 2. Catalog. 71 rows in 13 parts, compared with the matrix row by row in `tests/test_catalog.py`.
- [x] 3. Recorder. 8 threads, no gap; a killed process leaves a readable file; `tests/test_recorder.py`.
- [x] 4. The four faults. `karoptimus verify-detector` prints `4 of 4 = VERIFIED`, exit 0.
- [x] 5. Judge. All 71 sets of marks tried on the edge and one step beyond; the core has 59 lines, and a test keeps it under 60.
- [x] 6. Watchdog. Every limit just below and just above, with a fake clock; silence stops the run.
- [x] 7. Bundle, replay, command line. `demo`, then `replay`, prints `IDENTICAL`, exit 0.
- [x] 8. Tests. `pytest -q` printed `1083 passed` at step 8 (now: step 12), none skipped, none xfailed. Same number on Python 3.12, 3.13 and 3.14. Also green on GitHub's Ubuntu, Windows and macOS 15 machines, with Python 3.12 and 3.14 ([first run](https://github.com/TheMLEngineer/karoptimus/actions/runs/51764947089)).
- [x] 9. Sabotage. `python tools/sabotage.py` prints `10 of 10 noticed`; the table is in `docs/EXPLAIN.md`.
- [x] 10. `docs/EXPLAIN.md` and `README.md`.
- [x] 11. The eight points proven, before any remote existed. Then published (decision 1).

### Step 12: the board's answers and the gaps from the audit

- [x] Roadmap. `ROADMAP.md`, 6 milestones, 38 steps.
- [x] Workflow. Only texts that no test reads are ignored, so a change of the spec starts the tests.
- [x] `method_params` for CPU-04, GPU-01, RAM-04, VRAM-02, VRAM-03 and GPU-03, compared with the words of the matrix in `tests/test_catalog.py`.
- [x] Watchdog. Only devices under test and the processor may not go silent; `tests/test_watchdog.py` has both cases.
- [x] Long runs. 1 Hz at L3 and L4. Logs of 1,000,000 bytes or more are stored with gzip; eleven other ways to pack the same log are refused.
- [x] Raw values. Every ratio in the demo can be calculated again from the values next to it.
- [x] The eight answers, in spec (version 3, section 13), schemas, catalog, judge, faults and tests.
- [x] `python tools/extract_spec.py --check`: 6 times `same`. `pytest -q`: `1223 passed`, none skipped, none xfailed.
- [x] `karoptimus verify-detector`: `4 of 4 = VERIFIED`, exit 0. `demo`, then `replay`: `IDENTICAL`, exit 0, verdict SHA-256 `593a5fc776dc2c02580430933b82a8f302524f22c39eb2f1ce54c7267bae144a`. A bundle from before step 12 still replays as `IDENTICAL`.
- [x] `python tools/sabotage.py`: `10 of 10 noticed`. Eleven more, one for each new rule, were tried by hand in a copy: all noticed.
- [x] GitHub, on Linux, Windows and macOS 15 with Python 3.12 and 3.14: `1223 passed` in all six jobs, twice. The [second run](https://github.com/TheMLEngineer/karoptimus/actions/runs/51789645038) was started by a commit that changed only the spec.

### Step 13: what this laptop lets us measure

Measured again for the second build, with `python tools/spike.py`.

- [x] Card: `NVIDIA GeForce RTX 4090 Laptop GPU` through Vulkan, with FP16. Copies inside its memory: 505.5 GB/s, 88% of the rated 576.
- [x] Exact matrix product with Freivalds' check: 29.9 ms at 2048 by 2048, 160.6 ms at 4096 by 4096 in pieces of at most 99.7 ms. No random check failed. With one flipped bit, 9 and 11 of 20 failed.
- [x] NVML ten times a second during that work: longest gap 110 ms, slowest answer 21 ms. Both ECC counters are `NO_SENSOR` on this card, without an exception.
- [x] CPU-04, all cores against one: 0.598 on the 16 small cores, 0.662 on the 8 fast ones. The mark of the first day is 0.50.
- [x] Readable without root: temperatures, fans, clocks, battery, mains, PCIe link and its error counters, kernel log, and the drive's health through UDisks2.
- [x] `PRIVILEGE`, so work for `karoptimus-sysprobe`: processor power (`intel-rapl`), memory modules (DMI table), processor registers (MSR), the drive itself. `NO_SENSOR`: memory error counters (EDAC).
- [x] `tests/test_isolation.py`: with `wgpu`, `pynvml`, `llama_cpp`, `flet` and `httpx` blocked, `verify-detector`, `demo` and `replay` run with exit 0.

### Step 14: live telemetry and the watchdog

- [x] `engine/telemetry.py`: one thread on a steady beat, 10 Hz, and 1 Hz for L3 and L4. `fresh` and `period_ms` come from the changes that were seen. On this laptop NVML brings a new value every 500 ms, although it answers ten times a second.
- [x] `adapters/linux/sensors.py`: processor, fans, battery, mains, lid, memory, swap, drive and card without root. A card that has switched itself off is not woken up.
- [x] The watchdog gets only what was really read. Five seconds on this laptop: no false alarm. An error in the telemetry thread ends the run.
- [x] Privacy filter: model names such as `i9-14900HX` stay, while serial numbers, user name, host name and paths go.

### Step 15: the real runner and the first four tests

- [x] `karoptimus run --level l1|l2|l3|l4|pulse`, with `--part`, `--json`, `--strict`, `--bundle`, `--force`, `--model` and `--download-ref-model`. It refuses to run as root.
- [x] Order of a run: four planted faults, then for each test its own planted fault and the real measurement, then the judge, the bundle, and at once a replay of the fresh bundle. If the detector misses a fault, no test starts and the exit code is 2.
- [x] PWR-01, SSD-01, CPU-02 and COOL-03 live on this laptop: 3 OK, 1 NOTE, all four plants caught, `replay` prints `IDENTICAL`. The NOTE is real: with all cores at work the processor came within 4 °C of its limit and slowed itself down.
- [x] A ratio without its raw values ends the run as our own error. So does a fresh bundle that doesn't replay.
- [x] Found by a new test: the privacy filter had also removed the machine's own random ID. That one ID now stays; UUIDs of cards and drives still go.
- [x] `pytest -q`: `1252 passed`, none skipped. `pytest -m hardware -q`: `4 passed`. `python tools/sabotage.py`: `10 of 10 noticed`.

### Step 16: all 14 smoke tests on the RTX 4090

- [x] `karoptimus run --level l1 --download-ref-model --json --bundle out/rtx4090_l1.zip`, exit 0 after 49 s. First day: 11 OK, 2 NOTE, SYS-06 without a baseline. The run after it judged all 14: 13 OK, 1 NOTE. Every judged test caught its planted fault.
- [x] `karoptimus replay out/rtx4090_l1.zip`: `IDENTICAL`, verdict SHA-256 `ace127edd8b5ed711fe5f1a4130b91c4b89aa961df49421b0598312b637ba12f`. Report, telemetry and measurements: 0 schema errors.
- [x] Card: 509.0 GB/s (88% of 576), 42 products without a wrong one, 10.5 GB of its memory written 167 times without a wrong bit, link at generation 4 with 8 lanes, which is all that this laptop's slot has. Longest piece of work 99 ms.
- [x] Model: 25 of 25 layers on the card, 493 tokens/s, 38% of the limit, 20 equal answers. One flipped bit in the weights changes the answer.
- [x] COOL-03 is a NOTE in every run: the processor reaches its limit of 100 °C and slows itself down.
- [x] Reference model: `qwen2.5-0.5b-instruct-q4_k_m.gguf`, Apache-2.0, pinned to one revision and SHA-256. A broken download goes on where it stopped, a wrong one is thrown away.
- [x] Two planted faults were missed at first, and both times the test was at fault. GPU-01 cut off fractions before it compared, so a flip in the lowest bits went unseen: the check is stricter now. The flip in path (b) made a number smaller, which stays inside the bound of the spec: the plant now flips an exponent bit that makes it larger.
- [x] `pytest -q`: `1275 passed`, none skipped. `pytest -m hardware -q`: `5 passed`.

### Step 17: the other 56 tests on Linux

- [x] All 71 tests have a real function, and a CI test counts them. `pytest -m hardware`: 6 passed, among them a test that runs 54 of the 56 new ones live in a short form. No plant was missed. GPU-05 gives `NO_ADAPTER`, because it needs `test-backend-ops`, and that isn't installed.
- [x] `karoptimus run --level l3 --json --bundle out/rtx4090_l3.zip`: exit 0 after 58 minutes. 54 OK, 9 NOTE, 4 not checked, no FAIL, no missed plant. 13,412 sensor lines, packed to 0.3 MB. Longest silence of a sensor 1.9 s, with one reading per second.
- [x] `karoptimus replay out/rtx4090_l3.zip`: `IDENTICAL`, verdict SHA-256 `83c21a084bb6ff7ca1272975654e9938c244344d68e3ab82aea01ee144c63fd8`.
- [x] No wrong bit and no wrong product anywhere: main memory held for 240 s under load, card memory held for 240 s, 15 minutes with all parts together.
- [x] Repeats on December 26 with `--level l2`: memory 4 OK and 1 NOTE (RAM-05, some swapping, because other programs filled the memory); cooling 3 OK and 3 NOTE (COOL-02, COOL-03, COOL-06). Both `IDENTICAL`. RAM-04 and COOL-04 now had an earlier run to compare with: 94% of the best speed, and 9.5% more degrees per watt.
- [x] MIX-04 noticed a run that had really been cut off in MIX-01, and named the test.
- [x] `python tools/sabotage.py` on the code of step 17: `10 of 10 noticed`.
- [x] `karoptimus-sysprobe`, the read-only helper for root, is written and tested with a made-up table. **Nobody has run it as root yet.**

**Not done:** PWR-05 needs somebody who pulls the plug. SSD-06 writes 40 GB and runs only on request; a short form with 4 GB worked. The night shift MIX-05 ran for 29 seconds, not for 8 hours, so nothing is known about rare faults. SYS-05 needs 30 starts and has 1.

**Mistakes in the tests that the live runs showed:**

- PCIE-03 reported 219 GB/s over a link for 15.75. The driver puts upload memory on the card, so the timed copy never crossed the link. Now the whole way counts, and an impossible speed gives no verdict.
- TRAIN-01 missed its plant because the small net ran away into NaN, and two nets full of NaN look like twins. The step size is smaller now, and a net with NaN is an error.
- SYS-02 counted the line "Correctable Errors collector initialized" as a hardware error, 17 times.
- The memory tests held up the telemetry for 3 s, and the watchdog ended the run. The limit stayed, the tests work in smaller pieces now.
- COOL-06 took a fan that was still fast from earlier tests as "at rest". The speed at the start of the run counts too now. **That didn't settle it:** in the repeat the fans ran at 4,700 to 4,800 rpm from the first second, and five minutes after the load still at 4,600 to 4,700. The NOTE stays, and nobody knows yet whether the fans ever go slower here.

### Step 18: disturbed on purpose, on the real RTX 4090

- [x] `python tools/chaos.py out/chaos`: `7 of 7 cases came out as expected`, exit 0. Every case has a bundle, and all 7 replay as `IDENTICAL`.

| Disturbance | What the tests said |
| --- | --- |
| nothing, before and after | OK |
| another program fills the card's memory | VRAM-01 NOTE: 1.34 GB free, 1.52 GB needed |
| 13 of 25 layers lie outside the card | SYS-01 FAIL, AI-01 NOTE at 21% of the forecast |
| another program copies on the card without a break | VRAM-04 NOTE at 42% of the rated speed |
| another program keeps one core busy | CPU-05 OK: a busy core isn't a weak one |
| the run before was killed in GPU-04 | MIX-04 NOTE, naming GPU-04 |

| Layers on the card | 25 of 25 | 20 | 12 | 6 | 0 |
| --- | --- | --- | --- | --- | --- |
| Tokens per second | 497 | 202 | 102 | 85 | 83 |

One fifth of the layers outside the card already costs more than half of the speed.

**One expectation was wrong, not the test.** At first the tool expected a NOTE for the busy core. CPU-05 measures how fast a core works, not how much of its time others take. One early run did give that NOTE, but for another core than the busy one. Now the case checks that no core is accused.

**A real stop:** on December 26 a backup filled the drive during a run. The watchdog ended that run and every new one until there was more than 15% free space. (That rule has changed since, see below.)

### The night of December 26: an audit, and the board's four answers

Seven areas were looked at once more. What was wrong, and what it is now:

- [x] `b46fddc` CPU-04 and CPU-05 time a chain of additions (`np.add.accumulate`, 16 KiB at most), and refuse a time that doesn't grow with the length: `t(1024)` must be more than 1.5 times `t(256)`.
- [x] `9f15083` SSD-06 stops when five rounds are steady (within 20% of their mean, slope within 10%), as SNIA asks. The buffers for `O_DIRECT` were aligned already, and a FAIL of SSD-01 already forbade writes.
- [x] `7eb772c`, `1320cd7` NIC-04 and NIC-05: addresses of IPv6 are read in the right byte order, so only real loopback counts as home. A file that closes while the list is read no longer hides the sockets after it.
- [x] `3dee1e1` SYS-02 and SYS-03: the card's error numbers are sorted into hard and soft ones and named. A log that can't be read is `PRIVILEGE`, not zero errors.
- [x] TRAIN-03 had the demanded rule already. Nothing changed.
- [x] `2d73912` AI-07 needs llama.cpp's own server with four slots. **It isn't installed here, so AI-07 now says `NO_ADAPTER`.** Before, a small server of our own answered, and that wasn't a true test. `9326192`: VRAM-02, VRAM-03 and GPU-07 give the card's memory back on every way out.
- [x] `1005574`, `58d2161` The watchdog stops at once 2 °C before a shutdown. `karoptimus-sysprobe` opens two files and nothing else.
- [x] `6bd8e77` Found on the way: the cooling part claimed 3,000 s of checking for one heat run of 900 s, because four tests read the same run. Now its time counts once.
- [x] Found on the way: tests named the time they were planned to take. Now the runner measures it, and no test can claim more than it took. The `38 s` in the bundles below come from before that.
- [x] Found on the way: with other programs at work, `verify-detector` could call itself NOT VERIFIED, because the control of the planted delay was timed after its reference and not beside it. Now each control is compared with its neighbour. Under a load that comes and goes, the control's 99th percentile fell from 2.53 to 1.02. The limit is still 3.

| What | Before | After |
| --- | --- | --- |
| Drive with 171 GB of usable room, 14.2% | every run refused | runs, with a floor by level |
| CPU-04 on the first day | 0.467, NOTE | 0.561 to 0.585, OK |
| PCIE-03 to the card and back | 0.647 and 0.826 | 0.786 and 0.82 of 15.75 GB/s |
| AI-05 after 16,000 tokens | 253 tokens/s, 0.63 to 0.75 of the forecast, NOTE | 392.6 tokens/s at 1.02 on a calm card, 298.6 at 0.86 right after the heat run, OK |
| COOL-06, fans at 4,700 rpm before and after | NOTE | OK: they were near their top already |

AI-05 was slow because flash attention was off. With it, one token after 15,900 others takes 2.24 ms.

- [x] `python tools/extract_spec.py --check`: 6 times `same`. `pytest -q`: `1432 passed`, none skipped, none xfailed. `python tools/sabotage.py`: `10 of 10 noticed`. `verify-detector`: `4 of 4 = VERIFIED`.
- [x] `karoptimus run --level l1 --bundle out/m2_fixed_l1.zip`: exit 0, 13 OK, 1 NOTE (COOL-03). `replay`: `IDENTICAL`, verdict SHA-256 `aed10bbcf732a4496ee34a4b9d8187ae442b7fcdbb95ba692921b44e40c83629`.
- [x] `run --level l2 --part Cooling`: exit 0, COOL-06 OK, NOTE for COOL-02 and COOL-03: processor and card slowed themselves down for heat. After 15 minutes the card held 87 °C at 65 W, 14% more degrees per watt than in the best earlier run. `IDENTICAL`, `6c21ddce…`.
- [x] `run --level l2 --part "AI answers"`: exit 0, AI-05 OK, NOTE for AI-04 (the first answers after a start differ by 24% in speed). AI-03 waits for a confirmed mark, AI-07 for `llama-server`. `IDENTICAL`, `34380466…`.
- [x] `pytest -m hardware -q`: `6 passed`. The first try had one failure: the test still expected an answer from AI-07.

### Step 19: which AI fits

- [x] `karoptimus match --report out/m3_rtx4090.zip`: 12.3 GB free, read at 506 GB/s. Best: `qwen3-14b-q4_k_m`, 10.3 GB with its chat, about 43 tokens/s. Also `qwen3-8b` (74) and `qwen2.5-7b` (82). Exit 0.
- [x] The list has 12 public models with licence, size and SHA-256. The choice is written into the report, and the replay works it out again.
- [x] A FAIL blocks the choice. Five kinds of FAIL can be overruled with `--overrule`, all others can't.
- [x] Models of your own: `match --own` reads only the header.

**Proven for one large model:** see "Before Milestone 4". The others are forecasts.

### Step 20: download and trial

- [x] A download goes on where it stopped, only if the server's ETag is still the same, needs 1.5 times the free room, and is deleted if one byte is wrong. Tested against a server of our own that breaks off, lies and changes the file.
- [x] `karoptimus setup --report out/m3_rtx4090.zip --model qwen2.5-0.5b-instruct-q4_k_m`: 25 of 25 layers, three equal and right answers, 487.8 tokens/s, 0.99 of the forecast, exit 0.
- [x] Too large or too slow means one step down, twice at most. A wrong answer ends it at once.

### Step 21: Karo

- [x] `karoptimus karo --report out/m3_rtx4090.zip --prompt "Summarize my hardware health and explain any NOTE." --tts none --verify-egress --json`: NIC-05 OK, 0 connections to the outside, planted connection caught, 853 tokens of facts, no number that isn't in the report. Exit 0.
- [x] While it answers, a hook refuses connections, programs and written files, and a watcher reads the kernel's lists 20 times a second.

**Not proven:** speech. No voice program is installed here, so only the silent way ran for real. **Known weakness:** a small model can call a machine good that has a NOTE. So the verdict and each NOTE always stand below its answer, from fixed texts.

### Step 22: Pulse

- [x] `karoptimus pulse --bundle out/m3_pulse.zip --json`: 5.4 s, no drift, exit 0. `replay`: `IDENTICAL`, verdict SHA-256 `46d842f8777fb1dc0733ad9701dc7d8e63c5e4804fdaf1e54831fc25c651bd67`.
- [x] The history is SQLite in WAL mode. The file itself refuses to change or delete a row. The old `history.json` was taken over and still lies there.
- [x] The two autostart files pass `systemd-analyze verify` and `desktop-file-validate`, in a temporary folder. **Autostart isn't switched on here.** That needs `karoptimus pulse install-autostart`.

**Not proven:** a real drift on real hardware. It was tested with made-up histories only.

### Step 23: the page, and all 11 commands

- [x] `run --html` and `report --out`: one file of 47 kB. `grep -c -i -E "https?:|//"` finds 0 lines. A rule in the page forbids loading anything.
- [x] The replay draws the page again and compares every byte. One changed byte in `report.html`: refused, exit 4.
- [x] Looked at in light and dark, and 390 pixels wide.

### Before Milestone 4: fixes and the live proof

- [x] **Replay across packers.** Another version of zlib packs the same log into other bytes. The report now holds the hash of the unpacked text, all JSON has one form with sorted keys, and the names in the zip are sorted. A log packed at level 6 and one at level 9 both replay as `IDENTICAL`. One flipped bit, in the packed log or in a header, still means exit 4. Bundles of version 0.1.0 replay as before.
- [x] **"1 of 14 tests has a note".**
- [x] **Karo in a process of its own.** `karo/worker.py` talks over its own input and output and has no port. `engine/gpu_lease.py` starts it with the first question, ends it after 300 s without one, and kills it before every run, also if another program started it. `tests/test_worker.py`: 22 tests with a real process. Live: 0 MB before the first question, 4.10 GB while Qwen3 4B is loaded, 0 MB 0.1 s after the hard end.
- [x] **Licences.** `tests/test_licenses.py`: no import and no needed package is under the GPL, and no command goes through a shell. A planted import is noticed.
- [x] **Downloads.** Two files with pinned SHA-256: Qwen3 14B (9.00 GB, 730 s), Qwen3 4B Instruct 2507 (2.50 GB, 206 s). Qwen3 1.7B (1.28 GB) is in the list and wasn't fetched. The `X-Linked-ETag` of Hugging Face equals the pinned sum for all three.
- [x] `karoptimus setup --report out/m3_rtx4090.zip --model qwen3-14b-q4_k_m --context 4096`: 41 of 41 layers (the 40 of the model and the output layer), flash attention on, three equal and right answers, 54.8 tokens/s, exit 0. With `--context 512`: 54.6. With `--context 8192 --kv q8_0`: 53.4.
- [x] `python tools/measure_model.py out/m3_rtx4090.zip qwen3-14b-q4_k_m --context 512 4096`, the details are in [docs/case-studies.md](docs/case-studies.md):

| Room | Tokens in the chat | Forecast | Measured |
| --- | --- | --- | --- |
| 512 | 256 | 44.8 | 54.2 |
| 512 | 384 | 44.6 | 53.9 |
| 4,096 | 2,048 | 43.0 | 52.2 |
| 4,096 | 3,968 | 41.3 | 50.6 |

The forecast was 21% too careful, because it assumes that 80% of the memory speed reaches the model. Here it's about 93%. The usual value stays in the program until more machines have been measured.

- [x] Live with Qwen3 4B: `karoptimus karo --report out/m3_rtx4090.zip --prompt "Summarize my hardware and explain any NOTE" --verify-egress`: names COOL-03 and its first step, every number stands in the report, NIC-05 OK with 0 connections in 149 looks, 0 MB afterwards, exit 0.

- [x] **The watcher looks once before the first word.** On a busy machine a short answer was over before the first look, and NIC-05 said "not checked". Found because one of its tests was red now and then. Provoked with a second suite at the same time: before the fix 2 of 25 runs were red, afterwards 0 of 75.
- [x] A fresh quick run with the finished version, `karoptimus run --level l1 --download-ref-model --html --force --bundle out/m3_rtx4090.zip`: 12 OK, 2 NOTE (COOL-03, the processor braked because of heat, and SYS-06, KarOptimus itself has changed since the last clean run), 37 s, exit 0. Its replay is `IDENTICAL`. `pytest -m hardware -q`: 6 passed in 456 s. [docs/sample_rtx4090_report.html](docs/sample_rtx4090_report.html) shows this run, with the names of private programs replaced.

### Last proofs of Milestone 3

- [x] `python tools/extract_spec.py --check`: 6 times `same`. `verify-detector`: `4 of 4 = VERIFIED`.
- [x] `karoptimus run --level l1 --download-ref-model --html --bundle out/m3_rtx4090.zip`: exit 0, 13 OK, 1 NOTE (COOL-03: the processor reached its heat limit and slowed itself down), 37 s of checking. `replay`: `IDENTICAL`, verdict SHA-256 `0e3c94a137eebc1ed966f8a54c073fe8d5a927dbc8180d56059c35e52f25e9e0`.
- [x] `pytest -q`: `1714 passed`, none skipped, none xfailed. `pytest -m hardware -q`: `6 passed`. `python tools/sabotage.py`: `10 of 10 noticed`.

## The eight points of "Done means"

As proven at step 11. The numbers of today are in step 12.

1. `1083 passed`, nothing skipped, nothing xfailed.
2. Four faults, each caught, `4 of 4 = VERIFIED`, exit 0.
3. `IDENTICAL`, exit 0.
4. Three new processes with other `PYTHONHASHSEED`, `TZ` and `LC_ALL` gave the same verdict SHA-256: `099643c3181c5a4844400ac7315e702add4a3b6bcff06913fb5ca87ae75f31e3`.
5. One changed bit in the bundle: refused, exit 4. A test repeats it in more than 100 places, the zip's own headers included.
6. 71 tests, compared with the matrix by an automatic test.
7. 10 of 10 sabotages noticed.
8. One commit per step, `git status` clean, and `git remote -v` printed nothing before publishing.

## Decisions Claude took alone

1. **Publishing.** The build prompt says nothing leaves the machine. Karthikeyan's newer message asks to publish. The newer message wins for GitHub only, and only after all eight points were proven without a remote. PyPI, karoptimus.com and all other repositories stay untouched.
2. **File names.** The spec and the chart arrived with a "1" at the end of their names. They are stored without it, with unchanged bytes.
3. **PNG of the chart.** It was not attached. At Karthikeyan's request, `spec/KarOptimus-flow-chart.png` was rendered from the SVG with headless Chrome at twice the size; all 245 labels are visible.
4. **Commit line.** Commits carry the `Co-Authored-By` line because the build prompt asks for it.
5. **Build backend `uv_build`.** The installed `uv` contains it, so nothing beyond the five allowed packages (and what they need) was downloaded.
6. **Files beyond the layout:** `.gitattributes` (the same bytes on every system, because files are hashed), `tools/sabotage.py`, `tests/fixtures`.
7. **NaN from a calculation counts as outside the limit** (GPU-03, GPU-05, AI-03 like a FAIL, TRAIN-04 like a NOTE). For GPU-03 confirmed by the board. Everywhere else a NaN ends as `NO_SENSOR`.
8. **GPU-01 has one value, `wrong_products`,** for both paths, as in the spec's own example. The adapter must count a product as wrong if path (a) or path (b) says so, and must name a missing path in `limited`.
9. **Marks that compare two measured values became one value:** for example `headroom_gb` (free minus needed) for VRAM-01 and `bandwidth_ratio` for RAM-04. The adapter divides, the judge compares. Since step 12 the raw values must stand next to it.
10. **Gaps in the texts get a NOTE, never an OK:** SYS-01 when layers are outside the card and VRAM-01 says the model doesn't fit; SSD-01 when the spare is at or below the drive's limit; SSD-04 for a drive that is neither NVMe nor SATA; AI-01 above the physical limit; AI-02 with no output at all.
11. **The AI setup is also blocked** after a stop by the watchdog and when no test reached a verdict. Confirmed by the board.
12. **A test with a plant but no real line** ends as `NO_SENSOR`, or as `WATCHDOG_ABORT` after a stop. There is no reason code for "broken off".
13. **`confirmed_machines` is a table in the catalog,** next to the watchdog's limits and the sentences.
14. **The demo plays level L3,** so 67 tests and not 71, because the report must name a real level. All 71 are judged in the tests.
15. **The watchdog also stops** when a temperature that was there disappears for 3 seconds, although other readings go on. Since step 12 only for devices under test and the processor.
16. **The replay compares the report too,** not only the verdict, and rebuilds the zip to catch a changed byte in its headers. That's why the zip isn't compressed. Large logs are packed on their own, and the replay never packs again.
17. **Date check.** `jsonschema` skips `date-time` without an extra package, so the project has its own check.
18. **The LLM council was not asked.** The open points were choices for the board, and the board has answered them.

New in step 12:

19. **Three sets of marks for less evidence:** `limited_marks`, and for a comparison with the machine itself `baseline_marks` and `first_day_marks`. The line names its case in `mode` and `reference`, two new optional fields.
20. **The plant must be caught in the same mode** as the real value. So each of these sets has planted values of its own.
21. **A hard fault still counts in a limited run:** if a value crosses a FAIL mark of the full set, it's a FAIL, even next to `health_ok: true`.
22. **AI-03's proposed mark is a KL value of 0.10,** taken from the board's limit for the clean run. It gives no verdict until ten machines have confirmed it.
23. **Plants for phones are stronger than the old text.** Half the speed can still be above the floor of the first day, and 5 ms more can still be below 10 ms. The spec now says 0.10 GB/s and 20 ms.
24. **Memory growth in TRAIN-03** is a NOTE if it's above 64 MiB and above 5% of the working set. That's the same as the larger of both.
25. **The threshold for gzip is 1,000,000 bytes.** Below it a log must be plain, above it must be packed, so there is only one valid form.

New in Milestone 3:

26. **Pulse has 27 s for its work.** What doesn't fit is `NOT_CHECKED:USER_SKIPPED`, and never an OK.
27. **A drift is a hint, not a FAIL.** Exit 0, and 1 only with `--strict`.
28. **Two ways to start Pulse, one Pulse.** The second one sees that this start has been checked already.
29. **Pulse asks two time servers,** as SYS-06 always did. That's its only contact with the network.
30. **After a redirect the ETag of the last server counts,** because that one sends the file.
31. **NIC-05 watches this program and its children,** and the native part of the engine too, because it reads the kernel's list and not our own code.

## Resolved by the board

On December 25, 2026. The details are in section 13 of the spec.

1. **RUN:LIMITED:** marks of its own, only for a line that declares it and says what was missing. A full run stays strict.
2. **Best day:** the median of the three best clean runs, with marks of its own.
3. **AI-03 without a confirmed mark:** `NOT_CHECKED:NO_BASELINE`, with the value on record. The plant must stand clearly apart.
4. **TRAIN-03:** numbers for growth and slope.
5. **NaN from GPU-03:** a FAIL that blocks the AI setup.
6. **After a watchdog stop and without a verdict:** blocked.
7. **`simulated`:** a field in telemetry and measurement lines.
8. **CPU-04 without a calibrated factor:** compared with itself; the rule with 12 cycles is gone.

The board's sign-off on the three notes of step 12, also on December 25, 2026:

9. **AI-03:** the proposed mark, a KL value of 0.10, is approved as built.
10. **SSD-04 and SSD-05:** the stronger plants for phones are approved as built.
11. **CPU-04 on the first day,** all cores against one cold core: OK from 0.50, NOTE from 0.25. Replaced by answer 13.

On December 26, 2026. The details are in section 14 of the spec.

12. **Room on the drive:** by level, and only what this user may still use.
13. **CPU-04 on the first day:** OK from 0.40, NOTE from 0.20, FAIL below. Against `baseline_ref` 0.80 and 0.50 stay.
14. **The forecast** has two parts, a fixed time for each token and the time for reading. Flash attention is asked for.
15. **PCIE-03** times the card's own copies. Through `wgpu` it's OK from 0.45.
16. **COOL-06** judges each fan by what it has to cool. A fan that already runs near its top needn't speed up.

On December 26, 2026, before Milestone 4:

17. **Qwen3 14B** may be downloaded once, to prove the forecast. It isn't Karo's model.
18. **Karo's model** is Qwen3 4B Instruct 2507 from 6 GB of free card memory on, else Qwen3 1.7B. The reference model stays for the tests only.
19. **`milestone-3` becomes `main`** after the fixes, the live proof and the checks below, with the tag `v0.3.0-m3`.

## The board's answers of December 26, evening

The three open questions and the forecast are decided, see section 15 of the spec.

- [x] **6, heat without degrees.** COOL-02 and COOL-03 have `limited_marks`: OK if nothing slowed down, NOTE if it did. They only count while the degrees are missing (`limited_without`), so Windows with an NVIDIA card is still judged in full. The old code said "not slowed down" on a Windows PC where nobody had been asked. Now Windows' own counters are asked (`% Performance Limit`, `% Passive Limit`), and silence stays `NO_SENSOR`.
- [x] **7, CPU-05.** Each core against the median of the others of its kind. With two cores the planted fault now reads 1.30 and not 1.13. A core without a twin isn't compared.
- [x] **8, writes.** Stays strict. Nothing changed.
- [x] **9, the forecast.** `karoptimus setup` and AI-01 keep each clean speed in the history. With one model of at least 2 GB, `eta_w` is measured. Here Qwen3 4B gave 0.923 instead of 0.80. `match` then said 49.3 tokens/s for Qwen3 14B with 2,048 tokens in the chat, and 52.0 were measured afterwards: 5.5% apart, before that 21%. See `docs/case-studies.md`.
- **10, signed bundles:** not before version 1.1.

## Milestone 4: one window, three desktop systems

`milestone-3` is merged into `main` (`9ca1084`, tag `v0.3.0-m3`), and `milestone-4` starts there. That commit was red on GitHub's Windows and macOS in one of 1756 tests: a killed Karo was still taken for a living one for a moment. `4f60a8a` fixes it, and `main` is [green in all six jobs](https://github.com/TheMLEngineer/karoptimus/actions/runs/51929019873). The tag still names `9ca1084`: a published tag isn't moved without Karthikeyan's word. `main` still held the first attempt at Milestone 2, so the merge took the content of `milestone-3` as it was: `git diff 9ca1084 e5675c5` is empty. The tag was first pushed on the old `main` by mistake and moved to the merge a minute later.

### Step 24: the window

- [x] `app_flet/`, one window with five screens for wide and narrow windows, with Flet 1.2.0. `python -m app_flet` opens it. A test reads every file of the core and finds no Flet.
- [x] Long work is a process of its own: `karoptimus run|pulse|setup|fetch --json --live`. New: the command `fetch`, and exit code 130 for a run that the person stopped.
- [x] `pytest -q tests/test_gui_state.py tests/test_live.py tests/test_isolation.py`: state, buttons, jobs, mailbox and Cancel without a screen, on all three systems.
- [x] The real window on this laptop, `python tools/gui_smoke.py out/m3_rtx4090.zip out/gui --real`, exit 0: all five screens drawn; a Pulse in 7 s; Karo with Qwen3 4B names both notes, NIC-05 OK with 0 connections in 76 looks, 4.09 GB on the card and 0.0 GB after "Unload Model"; a quick check cancelled in the middle, gone after 0.3 s without a verdict; 4192 MiB on the card before and after. Again in the size of a phone, `--size 400x800`.
- The pictures showed a fault that no test had: the Cancel button was missing. Now the script looks for it too.
- **Not proven:** the window on Windows and macOS. No download of a model was started from the window, only the command behind it is tested.
- **My choices:** a Pulse doesn't replace a report that is open. Flet fetches its window program from GitHub with the first start; it isn't ours and its SHA-256 isn't checked by us.

### Step 25: Windows

- [x] One body for all systems. `adapters/shared` holds the tests, `adapters/here.py` picks the files of this system, and `adapters/linux` keeps only what is Linux. On this laptop after the split: `pytest -m hardware -q` prints `6 passed`, and a quick check with 14 tests gives no FAIL and replays as `IDENTICAL`.
- [x] `adapters/windows`: `system.py`, `sensors.py`, `storage.py`, `network.py`, `events.py`, `gpu.py`, through the libraries of Windows with `ctypes`. No WinRing0 and no other driver. `tests/test_windows_adapter.py` feeds it hand-made tables, events and records on every system.
- [x] `tests/test_this_machine.py`, marker `live`: the same questions to the machine it runs on, and a real run of 34 tests with short times.
- [x] On this laptop, `pytest -m live -q`: `15 passed`. On GitHub's Windows Server 2025, [Python 3.12](https://github.com/TheMLEngineer/karoptimus/actions/runs/51931921055): `15 passed`; every core pinned and timed (2.445 GHz), direct reads at 0.42 GB/s, a planted connection seen here and in a child, 3 starts found in the event log.
- [x] There, `karoptimus run --level l1`: 14 tests, 7 with a verdict, all OK, and `replay` prints `IDENTICAL`. The other 7 name their reason: no model, no card, no best day yet.
- That machine showed a fault that no test here had: the planted slow drive of SSD-04 read at half speed, and on a drive without a rated speed that's still fast enough. It now reads at about 0.10 GB/s, as the catalog says.
- `python tools/sabotage.py` couldn't start since step 24, because its copy lacked `app_flet/`. Fixed; it prints `10 of 10 noticed` again.
- **Choices.** The rated speed of the memory comes from the firmware table that WMI reads too. The buffers for direct reads come from `mmap`, which starts at a page like `VirtualAlloc`. Only a graphics card with memory of its own is accepted. A UDP socket that isn't tied to this machine counts as outside.
- **Not built: the AMD reader through ADLX.** No AMD card is here to prove it. Such a card is seen through Windows' own counters, and temperature and power say `NO_SENSOR`.
- **Not proven:** a real PC with Windows: an NVIDIA card there, the NVMe record without admin rights, a battery, a fan. GitHub's machine is a virtual one with 2 cores, a SAS drive and an account with admin rights.

### Step 26: macOS

- [x] `adapters/macos`: `system.py`, `sensors.py`, `metal.py`, `storage.py`, `network.py`, `logs.py` and two cooling tests of its own. `tests/test_macos_adapter.py` feeds it hand-made answers on every system. Metal's answer `nil` is caught before anybody asks it anything.
- [x] First real run, on GitHub's macOS 15.8.3 with an M1 ([run](https://github.com/TheMLEngineer/karoptimus/actions/runs/51934710720)): 14 of 15 live tests passed. Metal gives a chip, and GPU-01 multiplied 12 matrices of 2048 by 2048 on it without a wrong one, longest piece 118 ms. Sockets, the log, direct reads and writes and the crash reports work without root.
- That run showed three faults, all fixed since. VRAM-01 said "0.84 GB free" after 1.34 GB were really filled: macOS clears its caches meanwhile, so on shared memory only what was written and read back counts now. AI-04 asks the chip's own counter there, and TRAIN-02 no longer looks for a spill that can't happen. SYS-03 claimed "all PCIe counters", which macOS doesn't have: each system now names where it looked.
- The fifteenth live test expected SSD-03 and SSD-04 to run. This virtual drive tells nothing about its health, so nothing was written to it. The test expects that now, the guard stayed.
- [x] [Second run](https://github.com/TheMLEngineer/karoptimus/actions/runs/51935777757) with these fixes: VRAM-01 now says OK with 3.4 GB free, and the normal tests pass on Python 3.12 and 3.14. A real quick check there replays as `IDENTICAL`. 14 of 15 live tests passed again. This time RAM-02, RAM-03 and RAM-05 ended as `LOW_MEMORY`: the machine has 7.5 GB, 3.5 of them free, and 2 GB and a tenth always stay free. In the first run they had just enough and were OK. The margin stays, and the live test accepts that answer below 8 GB.
- [x] [Third run](https://github.com/TheMLEngineer/karoptimus/actions/runs/51938968612): `15 passed` on macOS, on Windows and on Linux, and the normal tests pass in all six jobs. On this laptop with the same code: `pytest -q` prints `1892 passed`, `python tools/sabotage.py` prints `10 of 10 noticed`. `pytest -m hardware -q` printed `6 passed` just before the last changes, which touched only tests and docs.
- **Not proven:** a real Mac: its heat, battery, fans, drive health and speed, and the AI tests through Metal.
- [x] SYS-02 also reads `.ips` reports: a `panicString` or Apple's kind 210 counts as a crash of the kernel, whatever the file is called. A short and a full report with the same incident number count once, a report that was cut off still counts, and one that can't be opened is `PRIVILEGE` and never a clean record. Tested with reports written by hand in the shape of Apple Silicon ones. **No real panic report has been read yet.**

### Step 27: packages

Karthikeyan's decision: a wheel and a source package on GitHub, for `uvx` and `pipx`. No PyInstaller, no paid certificate, nothing on PyPI.

- [x] One wheel, 293 KB, holds `karoptimus` and `app_flet`. `karoptimus-gui` opens the window, and without the extra `gui` it says what to install. `tests/test_isolation.py` proves that the core never loads Flet, also with Flet blocked.
- [x] `python tools/try_install.py out/dist` installs the wheel into a fresh environment, far away from this folder: detector `4 of 4 = VERIFIED`, `demo` and `replay` `IDENTICAL`, no Flet loaded; then with `[linux,gui]`: `karoptimus-gui --help` and `--version` answer.
- [x] The installed program with the extra `ai`: `karoptimus karo --verify-egress` with Qwen3 4B, exit 0, `NIC-05 OK: no connection beyond this machine in 346 looks, 50 ms apart`.
- [x] `uvx` with the wheel and the Vulkan index starts, and its engine can use the card. **Without that index, `[ai]` builds an engine that only uses the processor.** The README didn't say so; now it does, and `docs/INSTALL.md` too.
- [x] `.github/workflows/packages.yml` builds both files and tries them on Linux, Windows and macOS with every push. `release.yml` does the same for a tag and then makes the GitHub Release with `SHA256SUMS.txt`.
- [x] `packaging/build_flet_desktop.py` shows or runs `flet build` for this system. Optional, not part of any workflow. **It has not built anything here yet.**

### Step 28: the same verdict everywhere

**Built from `ROADMAP.md`, not from the brief.** From there comes "a bundle from one system replays identically on the others". The brief mentions only "the tiny scrubbed CI fixture". These choices are mine and easy to change: the kind of fixture, the tool, and the job.

- [x] `tests/fixtures/rtx4090_pulse.zip`, 137 KB: a real Pulse from this laptop, 4 tests, exactly as the program wrote it. Nothing had to be removed. A test looks for home folders, addresses and serial numbers in it.
- [x] `tests/test_same_everywhere.py` holds the SHA-256 of its verdict, `46d842f8777fb1dc0733ad9701dc7d8e63c5e4804fdaf1e54831fc25c651bd67`. So every system and every Python version that runs the tests must reach these same bytes. A changed, cut or missing bundle is no proof.
- [x] `tools/replay_all.py` replays a folder of bundles. The new job `same_everywhere` gives it the fresh bundles of Linux, Windows and macOS, on each of the three.
- [x] [Green on GitHub](https://github.com/TheMLEngineer/karoptimus/actions/runs/51935777757), on Linux x86_64, Windows AMD64 and macOS arm64: each of the three replays all four bundles as `IDENTICAL`, with the same SHA-256 everywhere: Linux `457d5296…`, macOS `55672537…`, Windows `b8beb581…`, RTX 4090 `46d842f8…`.
- [x] A bundle with more than 1 MB of telemetry: `python tools/large_bundle.py gzip_bundle.zip` makes one from a fixed seed, 1,268,233 bytes, 94,966 packed. The same bytes each time on one system. All its values are made up and marked as `SYNTHETIC`.
- [x] `tools/replay_all.py --tamper gzip_bundle` changes one bit in each of its six files and one in the zip's own list. `karoptimus replay` refuses all seven copies with exit code 4.
- [x] The job `one_answer` compares the SHA-256 of all five verdicts from the three systems.
- [x] The bundles of milestones 1 to 4, with their older catalogs, still replay as `IDENTICAL` with today's judge.

### Question 14: `llama-server` and `test-backend-ops`. Skipped

Checked on this laptop: `cmake`, `ninja`, `g++` and `clang` are here. The headers of Vulkan, its compiler `glslc` and CUDA's `nvcc` are not. Without them llama.cpp can't be built for the card, and installing them needs root. So, as decided, nothing was built. AI-07 and GPU-05 keep saying `NO_ADAPTER`. The one missing step is `sudo apt install libvulkan-dev glslc spirv-headers`.

### All checks before the merge, December 26, evening

On this laptop with the RTX 4090, at `ae80b6d`:

- [x] `pytest -q`: `1922 passed, 21 deselected`, none skipped, none xfailed. `ruff check .`: clean.
- [x] `pytest -m hardware -q`: `6 passed` in 6 min 27 s. `pytest -m live -q`: `15 passed` in 3 min 21 s.
- [x] `karoptimus verify-detector`: `4 of 4 = VERIFIED`. `python tools/extract_spec.py --check`: `same` for all 6 files.
- [x] `python tools/sabotage.py` stopped at number 2: the answer to question 6 had changed the line of the judge that it breaks. The tool now looks for the new line, and prints `10 of 10 noticed` again. New: `--fits` tells in a second whether all ten places still exist, and GitHub asks that with every push. It isn't a test of the suite, because it would go red with every sabotage and make all of them look noticed.
- [x] [GitHub](https://github.com/TheMLEngineer/karoptimus/actions/runs/51948478308): the normal tests on three systems with two Pythons, the live tests on three systems, the packages built and tried on three systems.

The tag `v0.3.1-m3` names `4f60a8a`, the green end of Milestone 3. `v0.3.0-m3` stays where it was. The version is 0.4.0 now.

- [x] [GitHub again](https://github.com/TheMLEngineer/karoptimus/actions/runs/51951594010) with version 0.4.0: every job green on Linux, Windows and macOS, among them `same_everywhere` with the gzip bundle and `one_answer`. GitHub had no free Mac at first and cancelled three jobs, so they were started a second time.
- [x] Merged into `main` as `6e5ea17`, with the tag `v0.4.0-m4`. [`main` is green in every job](https://github.com/TheMLEngineer/karoptimus/actions/runs/51955841098), after GitHub had twice cancelled jobs for lack of a free Mac.
- [x] The [release](https://github.com/TheMLEngineer/karoptimus/releases/tag/v0.4.0-m4) holds the wheel, the source package and `SHA256SUMS.txt`, and both sums are right. The `uvx` line of `docs/INSTALL.md` runs the quick check with the published wheel on this laptop: 9 OK, 2 notes, 3 not checked because no model was named, no FAIL. The replay agrees.

## Milestone 5: Android

`milestone-5` starts at `main` with the tag `v0.4.0-m4`.

### Step 29: the adapter

- [x] `adapters/here.py` tells Android apart by `sys.platform == "android"`, or on Linux by the variables `ANDROID_ROOT` or `ANDROID_DATA`. The other three systems pick the same files as before.
- [x] `adapters/android`: `api.py` is the only file that talks to Java, through Pyjnius (MIT), and one thread asks for everybody. `system.py`, `sensors.py`, `storage.py`, `network.py`, `logs.py`, `bench.py`, and tests of its own for the storage, the AI on the processor and past crashes. Without Java, the files that an app may read answer, or nobody does.
- [x] The exact split: 39 tests run, 23 in full and 16 with named limits, and 32 give the ordered reason codes: 12 `NO_ADAPTER`, 6 `SANDBOX`, 5 `UNIFIED_MEMORY`, 5 `NO_LINK`, and one each of `NO_FAN`, `WEAR`, `LOW_MEMORY` and `UNATTENDED`. `tests/test_android_adapter.py` holds all 71 lines as a table and compares them with a full run on a made-up phone, `tests/fake_phone.py`.
- [x] In that run every one of the 39 catches its planted fault. Five have no verdict in the first run, because they compare with an earlier one: RAM-04, SYS-05, SYS-06, MIX-04 and AI-03. A second run closes them. The bundle fits `report.schema.json` and replays as `IDENTICAL`.
- [x] The forecast of the heat is asked at most every 10 s, as Android's guide wants, however fast the log runs. Critical heat stops the run.
- [x] An app may write to its own storage although no app can read the drive's health there. A FAIL of SSD-01 still forbids every write, on Android too, and on a computer an unknown health still does.
- [x] No download over a line that costs money by the megabyte, or without 1.5 times the free space. The line is asked again before each retry.
- [x] NIC-05 also counts the bytes that the app itself has sent. That shows a call that was shorter than the time between two looks.
- **Choices.** The quick check takes the stand-ins that the catalog names for systems without graphics. A phone's language model is Qwen3 1.7B, or Qwen2.5 0.5B with less than 3.5 GB free.
- [x] On an emulator with a real Android 17, see step 31, the adapter's own functions answer: battery, heat, memory, storage, network and past ends of the app.
- **Not proven: a real phone.** The numbers of the made-up phone and of the emulator say nothing about any real one.

### Step 30: the window on a phone

- [x] The menu stands at the bottom on narrow or low screens, and at the side from 600 by 480 dp on. Nothing locks the direction of the screen, and the content stays clear of the camera and the system's bars.
- [x] `python tools/gui_smoke.py BUNDLE out/gui --size WxH` measures every control that can be pressed, and fails if one is smaller than 48 dp or wider than the page. With the bundle of the made-up phone, all five screens are drawn in 390x844, 844x390, 600x960, 800x1280 and 1120x780.
- [x] The pictures showed two faults that no test had: the filter of the results was wider than a phone, and rows of tables broke on a tablet. Both are fixed.
- [x] Before a download the window looks at the free space, 1.5 times the size, and asks again if the line costs money by the megabyte. On the command line that's `--metered-ok`.
- [x] An Android app has no second program, so a check runs in a thread there, and Cancel still ends it without a verdict. The screen stays on while something runs. If the person leaves the app, a check stops, because Android slows it down and the speeds would be wrong. A download goes on as a foreground service.
- [x] Karo answers inside the app. Connections are closed to it exactly while it works on a question.
- [x] `tests/test_phone_window.py` and `tests/test_gui_state.py` test this without a screen.
- [x] With steps 29 and 30 on this laptop: `pytest -q` prints `2075 passed, 21 deselected`, `pytest -m hardware -q` prints `6 passed` in 6 min 10 s, and `pytest -m live -q` prints `15 passed` in 5 min 6 s. `python tools/sabotage.py` prints `10 of 10 noticed`.
- **Found on the way:** a window that was started behind `&` in a shell could not cancel a check, because such programs begin with Ctrl-C switched off. Fixed for the computers too.
- [x] The emulator of step 31 showed faults that no test and no picture had, and all are fixed: the back key left the app from every screen, the last report was gone after a restart, a label was cut off, the AI screen asked for a report although one was open, the progress of a download stood outside the visible part, "Read aloud" was offered although a phone has no such program here, and nothing told the person to pull the plug in PWR-05.
- **Not proven:** the question about a line that costs money, on a real phone.

### Step 31: the `.apk` and the `.aab`

- [x] `[tool.flet.android]` in `pyproject.toml`: `com.karoptimus.app`, API 26 to 36, `arm64-v8a` and `x86_64`, no locked direction of the screen. Four permissions: `INTERNET`, `ACCESS_NETWORK_STATE`, `FOREGROUND_SERVICE` and `FOREGROUND_SERVICE_DATA_SYNC`. The third isn't in the order by name, but Android demands it for the fourth.
- [x] `.github/workflows/android-build.yml` builds both files on `ubuntu-latest`. On this laptop the first build would have asked to accept Google's licenses, so it was left to GitHub, as ordered for that case. It [worked at the first try](https://github.com/TheMLEngineer/karoptimus/actions/runs/51961632078).
- [x] `tools/check_android.py` reads the finished files: 186 native libraries in the `.apk` (150 MB) and 198 in the `.aab` (96 MB), all made for memory pages of 16 KB, and exactly the four permissions. `zipalign -c -P 16 -v 4` says `Verification successful`. `tests/test_check_android.py` shows that a library for 4 KB, one that begins at the wrong place and a fifth permission are noticed.
- [x] Tried on an emulator of its own with Android 17 (API 37, x86_64, 6 GB of memory, 8 GB of storage), with the `.apk` from GitHub:
  - The quick check: detector 4 of 4, 6 OK, 8 not checked, no FAIL. With the small language model and an earlier run to compare with: 10 OK and 4 not checked. These four are SSD-01 and SYS-03 (`SANDBOX`), PCIE-01 (`NO_LINK`), and AI-02, whose damaged copy of the model needs more room than the emulator has.
  - Both exported reports replay on this laptop as `IDENTICAL`.
  - The network tests: 4 OK, 1 not checked. The storage tests all said `NOT_CHECKED`, because 8 GB have to stay free and the emulator has only 5. So their real writes have only run on the made-up phone.
  - Trying Qwen2.5 0.5B: 24 of 24 layers, three equal and right answers, and then 0.17 of the forecast speed. The gate for the speed rightly refused it.
  - Karo with Qwen3 1.7B named exactly the four tests that weren't checked, with NIC-05 at 0 connections.
  - A download went on as a foreground service behind another app, and Cancel ended it. A check stopped without a verdict when the app left the screen, and went on when the screen was turned.
- [x] `docs/ANDROID_RELEASE.md`: how to build, check and sign with a key of your own, and what Google Play still needs.
- **Found on the way:** each build of GitHub has a new debug key, so one build can't update another. A key of your own ends that. With the language model there, the quick check took 4 minutes on the emulator and not the 3 that the button promises.
- **Not proven:** a real phone, a phone with memory pages of 16 KB, and a signed release.

### All checks at the end of step 31

On this laptop, at `8249cf4`:

- [x] `pytest -q`: `2090 passed, 21 deselected`, none skipped, none xfailed. `ruff check .`: clean. `python tools/extract_spec.py --check`: `same` for all 6 files. `karoptimus verify-detector`: `4 of 4 = VERIFIED`.
- [x] `pytest -m hardware -q`: `6 passed` in 6 min 21 s. `pytest -m live -q`: `15 passed` in 2 min 26 s. Both ran at `03874bb`. What changed after it is the window, the made-up phone and these texts.
- [x] `python tools/sabotage.py`: `10 of 10 noticed`, exit 0.
- [x] [The Android build](https://github.com/TheMLEngineer/karoptimus/actions/runs/51968843452) with these files, checked again on this laptop, and one more quick check on the emulator with its `.apk`: 6 OK, 8 not checked, no FAIL.
- [x] [GitHub](https://github.com/TheMLEngineer/karoptimus/actions/runs/51968843458): the tests are green on Linux, Windows and macOS with Python 3.12 and 3.14. The two last Mac jobs, which try the package and replay all bundles, found no free machine yet at 21:35 IST. Both were green in [the run before](https://github.com/TheMLEngineer/karoptimus/actions/runs/51966420160), and only the window and texts have changed since.
- The runs before it had failed: the made-up phone still read three things from the machine it ran on, its `/proc`, its sockets and the size of its cache. Only the tests were wrong there, not the adapter.

## What comes next

Step 32, for which `docs/ANDROID_RELEASE.md` has the list. It needs a Play Console account, a signing key and a real phone, so it waits for Karthikeyan.
