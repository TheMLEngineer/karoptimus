# State of Milestone 1

Resume at the first open step. Every tick carries one line of proof, taken from a command on December 25, 2026.

## Blocked

**The workflow file isn't on GitHub yet.** GitHub refused `.github/workflows/tests.yml`, because this laptop's GitHub sign-in lacks the `workflow` permission. Only the owner can grant it. Until then the file waits in the local branch `github-tests`, and the tests have run on Linux only, not on Windows or macOS. Two commands finish it: `gh auth refresh -h github.com -s workflow`, then `git push origin github-tests:main`.

## Steps

- [x] 0. Repository, environment, license. The license text is the one from the Apache-2.0 package `packaging`.
- [x] 1. Schemas. `python tools/extract_spec.py --check` prints `same` for all 6 files.
- [x] 2. Catalog. 71 rows in 13 parts, compared with the matrix row by row in `tests/test_catalog.py`.
- [x] 3. Recorder. 8 threads, no gap; a killed process leaves a readable file; `tests/test_recorder.py`.
- [x] 4. The four faults. `karoptimus verify-detector` prints `4 of 4 = VERIFIED`, exit 0.
- [x] 5. Judge. All 71 sets of marks tried on the edge and one step beyond; the core has 54 lines.
- [x] 6. Watchdog. Every limit just below and just above, with a fake clock; silence stops the run.
- [x] 7. Bundle, replay, command line. `demo`, then `replay`, prints `IDENTICAL`, exit 0.
- [x] 8. Tests. `pytest -q` prints `1083 passed`, none skipped, none xfailed. Same number on Python 3.12, 3.13 and 3.14.
- [x] 9. Sabotage. `python tools/sabotage.py` prints `10 of 10 noticed`; the table is in `docs/EXPLAIN.md`.
- [x] 10. `docs/EXPLAIN.md` and `README.md`.
- [x] 11. The eight points proven, before any remote existed. Then published (decision 1).

## The eight points of "Done means"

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
3. **Missing PNG.** `KarOptimus-flow-chart.png` was not attached. It's not in `spec/`, and no replacement was made.
4. **Commit line.** Commits carry the `Co-Authored-By` line because the build prompt asks for it.
5. **Build backend `uv_build`.** The installed `uv` contains it, so nothing beyond the five allowed packages (and what they need) was downloaded.
6. **Files beyond the layout:** `.gitattributes` (the same bytes on every system, because files are hashed), `tools/sabotage.py`, `tests/fixtures`.
7. **NaN from a calculation counts as outside the limit** (GPU-03, GPU-05, AI-03 like a FAIL, TRAIN-04 like a NOTE). Everywhere else a NaN ends as `NO_SENSOR`.
8. **GPU-01 has one value, `wrong_products`,** for both paths, as in the spec's own example. The adapter must count a product as wrong if path (a) or path (b) says so, and must name a missing path in `limited`.
9. **Marks that compare two measured values became one value:** for example `headroom_gb` (free minus needed) for VRAM-01 and `bandwidth_ratio` for RAM-04. The adapter divides, the judge compares.
10. **Gaps in the texts get a NOTE, never an OK:** SYS-01 when layers are outside the card and VRAM-01 says the model doesn't fit; SSD-01 when the spare is at or below the drive's limit; SSD-04 for a drive that is neither NVMe nor SATA; AI-01 above the physical limit; AI-02 with no output at all.
11. **The AI setup is also blocked** after a stop by the watchdog and when no test reached a verdict. The spec is silent there, and blocking is the safer choice.
12. **A test with a plant but no real line** ends as `NO_SENSOR`, or as `WATCHDOG_ABORT` after a stop. There is no reason code for "broken off".
13. **`confirmed_machines` is a table in the catalog,** next to the watchdog's limits and the sentences.
14. **The demo plays level L3,** so 67 tests and not 71, because the report must name a real level. All 71 are judged in the tests.
15. **The watchdog also stops** when a temperature that was there disappears for 3 seconds, although other readings go on.
16. **The replay compares the report too,** not only the verdict, and rebuilds the zip to catch a changed byte in its headers. That's why bundles aren't compressed.
17. **Date check.** `jsonschema` skips `date-time` without an extra package, so the project has its own check.
18. **The LLM council was not asked.** The open points below are choices for the board, and every one has a safe setting for now.

## Questions for the board

1. **RUN:LIMITED against "a missing value is never an OK".** On Windows and macOS, SSD-01 gets only "healthy or not". The marks need four values, so it would always end as `NO_SENSOR` and not as a limited verdict. Should limited systems get their own marks?
2. **"Against best day" has no number of its own.** For now the same mark applies to the ratio against the best day (CPU-04, RAM-04, VRAM-04). For CPU-04 that means 1.0, so nearly every day that isn't the best one would give a NOTE. For phones, SSD-04 and SSD-05 have no usable mark yet.
3. **AI-03 can't miss its plant while no mark exists,** because every line gives a NOTE until then. Should it stay `NOT_CHECKED:NO_BASELINE` instead?
4. **TRAIN-03 says "flat"** for the memory without a number. For now the adapter answers yes or no.
5. **Is a NaN from GPU-03 a FAIL?** It is one for now (decision 7), and it blocks the AI setup.
6. **Is blocking right** after a watchdog stop and without any verdict (decision 11)?
7. **`simulated` has no field** in the schemas for telemetry and measurement lines. Planted lines carry `planted: true`, and only the report says `simulated: true`.
8. **CPU-04 without a calibrated factor:** the plant (10 times slower) must give a FAIL, but 12 cycles per add is a very generous assumption. On a chip that needs 2 cycles or fewer, the plant might not reach the FAIL and the test would end as `PLANT_MISSED`.

## What Milestone 2 needs first

The Linux adapter with a real reading of temperature, battery, memory and drive, because the watchdog must see before anything puts a load on the machine. Then the runner, then CPU-02 as the first real test.
