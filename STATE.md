# State of the work

Milestone 1 is closed with step 12. The board gave its go for steps 13 to 16 and wants to look at the first real report after step 16, so step 17 waits. The order of all steps is in `ROADMAP.md`. Every tick carries one line of proof, taken from a command on December 25, 2026.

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

## Milestone 2A

All numbers were measured on December 25, 2026, on one laptop: Core i9-14900HX, RTX 4090 Laptop GPU (16 GB), Ubuntu 26.04, driver 595.112.07, on mains, with two other programs holding 4.2 GB of graphics memory.

### Step 13: the hardware spike

`python tools/hardware_spike.py` repeats the graphics part.

| What | Measured |
| --- | --- |
| Adapter | `NVIDIA GeForce RTX 4090 Laptop GPU`, Vulkan, through `wgpu` 0.33 |
| Copies inside the graphics memory | 503.7 GB/s, read plus written bytes (30 rounds, 502.7 to 506.2). That's 87% of the rated 576 |
| Checked product of 2,048 by 2,048 whole numbers | exact in FP32 and in int32; longest dispatch 15 ms; one changed value was noticed |
| Memory pattern, 2 GiB in 256 MiB buffers and 128 MiB windows | 0 wrong bits, and exactly 1 after one planted flip; longest dispatch 3 ms |
| Card under load | 60 °C, 136 W, 2,295 MHz, memory 9,001 MHz, PCIe generation 4 with 8 lanes, no brake |
| Asking all NVML sensors once | about 1 ms, 24 ms at worst |
| Heat limits according to NVML | slowdown 97, shutdown 100, "GPU max" 105. The adapter takes the lowest |
| CPU-04, one cold core against all 24 | 0.61 on the 8 fast cores, 0.52 to 0.61 on the 16 small ones. The system's clock agrees: 5.5 against 3.4 GHz |
| CPU-04 with two threads per core | 0.43 to 0.49. The threads share a core, so that isn't the clock. The test uses one thread per core |
| CPU-04, loop stretched 10 times | 0.06 |
| llama.cpp | `llama-cpp-python` 0.3.38 with Vulkan installs cleanly and sees the card. The CUDA build wasn't tried: it needs CUDA's own libraries, and they aren't installed here |

**Readable without root:** temperatures of processor, drive and card, fans, `cpufreq`, thermal brake counters, battery, lid, PCIe width, speed and AER counters, the kernel journal (the user is in the group `adm`), and the full NVMe health record through UDisks2, including a fresh reading.

**Not offered by this card (`NO_SENSOR`):** both ECC counters. The PCIe replay counter does work here.

**Needs root (`PRIVILEGE`),** so this is all that `karoptimus-sysprobe` would have to read:

- processor power (`intel-rapl`, `energy_uj`)
- the DMI table with type and rated speed of the memory modules, which RAM-04 needs for its rated value
- processor registers (`/dev/cpu/*/msr`), only as a second witness for the clock
- the drive directly (`/dev/nvme0`, for `smartctl`), only on systems without UDisks2

This processor's memory has no ECC, so EDAC offers no counters, with or without root.

**Core isolation:** `tests/test_isolation.py` blocks `wgpu`, `pynvml`, `psutil`, `httpx`, `llama_cpp` and `flet`. Every core module loads, and `verify-detector`, `demo` and `replay` work.

### Step 14: live telemetry and the watchdog

- [x] `pytest -m hardware`: four seconds of real sensors, about 10 lines per second for processor and card, one per second for drive and battery, no gap in `seq`, no stop.
- [x] `fresh` and `period_ms` come from the values themselves. Only a changed value counts as fresh, because sensors don't say when they refreshed. So a steady value reads as old, and a period can come out too long, never too short.
- [x] A sleeping card isn't asked, because the question would wake it. A card that dies stops the run only while it's under test.
- [x] Nothing private in real lines or in the machine description. The filter had cut the processor's name to "i9[removed]"; now hyphens no longer count towards a serial number.

**Found on the way:** the thermal brake of this processor engages for moments even at rest. Single cores jump to 94 °C at 5.5 GHz, faster than the temperature reading follows. So a processor brake counts as `THERMAL`, never as a stuck hardware brake: next to a reading that comes too late, it would look like one.

### Step 15: the runner and the first four real tests

- [x] `karoptimus run --level l1 --bundle out/first.zip`, then `karoptimus replay out/first.zip`: `IDENTICAL`, exit 0.
- [x] PWR-01, SSD-01, CPU-02 and COOL-03 ran for real: 1,725 products without a mismatch in 8 s, the drive's record read without root, 90 points of spare margin.
- [x] COOL-03 gave a NOTE, and it's a true one: the processor's thermal brake engaged under full load while the card stayed 45 °C below its limit.
- [x] `pytest -q`: 1286 passed. The runner's own tests cover a missed plant, a broken test, a stop in the middle, dead sensors, battery and the first day.
- [x] If the detector misses a planted fault, no test runs. The report then names every test as `NOT_CHECKED:PLANT_MISSED`, exit 2.

**A new file on the machine:** `~/.local/state/karoptimus/history.json` keeps the values of clean runs, because "against the best day" needs earlier days. It holds a random machine ID, versions and speeds, and it's never part of a bundle.

### Step 16: all 14 tests of `L1_SMOKE` on real hardware

- [x] `karoptimus run --level l1 --download-ref-model --json --bundle out/rtx4090_l1.zip`: exit 0 after 44 s. 12 OK, 1 NOTE (COOL-03), 1 `NO_BASELINE` (SYS-06, first day). A second run judged all 14.
- [x] `karoptimus replay out/rtx4090_l1.zip`: `IDENTICAL`, exit 0. All 1,463 sensor lines, 31 measurement lines and the report fit their schemas.
- [x] `pytest -m hardware -q`: 5 passed on the RTX 4090. `python tools/sabotage.py`: 10 of 10 noticed.
- [x] The reference model (491,400,032 bytes, Apache-2.0) was downloaded once and is checked against its SHA-256 before each use.

| Value, first run | Result |
| --- | --- |
| CPU-04, all cores against one | 0.54 on the small cores, which decide. 0.63 to 0.64 on the fast ones, measured separately. Loop stretched 10 times: 0.06 |
| GPU-01 | 9 products of 4096 × 4096, none wrong, longest piece of work 110 ms |
| VRAM-02 | 7.0 GB written and compared 46 times, no wrong bit |
| VRAM-04 | 497.7 GB/s, 86% of the rated 576 |
| PCIE-01 | generation 4 with 8 lanes, the most that card and slot can do together; 8.9 GB/s to the card |
| SYS-01, AI-01, AI-02 | 25 of 25 layers on the card; 418 tokens/s, 33% of the memory's limit; 20 equal outputs |
| Hottest moments | processor 97 °C with a limit of 100, card 81 °C with a limit of 97 |

**Corrected after step 13:** the clock test of the spike used `np.add.accumulate`. On small cores, one and the same core then took 0.56 or 1.77 ns, so the ratios in the table of step 13 can't be trusted for them. The new chain gives 2.2 clocks per step on the fast cores and 4.4 on the small ones, every time.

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
26. **Room on the drive is two values** (step 14). 20 GB counts what programs may still use. 15% counts what is really empty, with the 5% that Linux keeps for itself, because that rule protects the drive. On this laptop the difference decides: 13.8% usable, 18.8% empty. The marks are unchanged.
27. **The clock test uses `np.subtract.reduce` on floating-point numbers** (step 16), because it keeps the running value in a register. The spec's tool column says so now.
28. **The link test keeps the card busy while copying.** Otherwise the card saves power, and a perfect link shows generation 3.
29. **VRAM-01 plants a program that leaves 1 GB too little,** at least 6 GB. With 6 GB alone, a card with 10 GB of room would still say OK, and the plant would be missed.
30. **Xids of the driver:** 48, 62, 64, 74, 79, 94 and 95 count as uncorrected, all others as corrected, because programs cause most of them.
31. **η on the first day** comes from the same run with another prompt. The report declares that as `RUN:LIMITED`.
32. **Sensors are read as files,** without psutil. That's one package less, and the reason for each missing value stays visible.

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
11. **CPU-04 on the first day,** all cores against one cold core: OK from 0.50, NOTE from 0.25, FAIL below 0.25. Against `baseline_ref` the marks stay at 0.80 and 0.50.

## Questions for the board

None.

## What Milestone 2 needs first

The Linux adapter with a real reading of temperature, battery, memory and drive, because the watchdog must see before anything puts a load on the machine. Then the runner, then CPU-02 as the first real test.
