# KarOptimus: master spec matrix

Version 3, December 25, 2026, with the review board's 8 patches (section 12) and its answers to 8 questions (section 13). The core that judges is built. The tests on real machines are a plan. The order of the work is in [ROADMAP.md](../ROADMAP.md). **Every mark in the matrix is a proposal.** Exact tests (0 mismatches, equal fingerprints) and a stuck brake can FAIL from the first day, because arithmetic needs no reference machine. GPU-05 and AI-02 earn at most a NOTE, and AI-03 no verdict at all, until ten healthy machines of different makes have confirmed their marks. The values in the JSON examples are made up.

## 1. Counts

| System | Tests that apply | Full verdict | Limited verdict | No verdict, with reason |
| --- | --- | --- | --- | --- |
| Website | 6 | 0 | 6 | none |
| Linux | 71 | 70 | 1 | none |
| Windows | 71 | 67 | 3 | 1 × `NOT_CHECKED:NO_SENSOR` |
| macOS | 65 | 48 | 14 | 5 × `N/A:NO_LINK`, 2 × `NOT_CHECKED:NO_SENSOR`, 1 × `NOT_CHECKED:PRIVILEGE`, 1 × `N/A:NO_PINNING` |
| Android | 39 run, 32 reason-coded | 23 | 16 | 12 × `NOT_CHECKED:NO_ADAPTER`, 6 × `NOT_CHECKED:SANDBOX`, 5 × `N/A:UNIFIED_MEMORY`, 5 × `N/A:NO_LINK`, 1 × `N/A:NO_FAN`, 1 × `NOT_CHECKED:WEAR`, 1 × `NOT_CHECKED:LOW_MEMORY`, 1 × `NOT_CHECKED:UNATTENDED` |

Linux and Windows columns assume an NVIDIA card. **AMD on Windows:** compute and memory tests run through `wgpu`, basic counters come from Windows PDH, and readings for heat and power end as `NOT_CHECKED:NO_SENSOR`. Without a graphics chip a test ends as `NOT_CHECKED:NO_GPU`. A server without a battery gives `NO_BATTERY` for PWR-02, PWR-04 and PWR-05.

**Cell codes.** `RUN`: full verdict. `RUN:LIMITED`: runs with less evidence, and the report names what was missing. `NOT_CHECKED:<reason>`: the part exists, but no verdict. `N/A:<reason>`: the device has no such part; `report.json` stores it as `NOT_CHECKED` with `applicable: false`. `–`: not offered on the website.

## 2. Levels

| Level | Time | What runs | What a clean result is worth |
| --- | --- | --- | --- |
| L1 Smoke | 3 min | 14 tests, shortened: PWR-01, COOL-03, CPU-04, GPU-01, VRAM-01, VRAM-02, VRAM-04, SSD-01, PCIE-01, SYS-01, SYS-03, SYS-06, AI-01, AI-02 | Nothing obviously wrong now. Silent about heat and rare faults |
| L1 without graphics tests | 3 min | On phones and on machines without a graphics chip: CPU-02 for GPU-01, RAM-05 for VRAM-01, RAM-01 for VRAM-02, RAM-04 for VRAM-04 | Without these stand-ins, no smoke test there could catch a wrong sum |
| L1 on a phone, on top | a few seconds | SSD-03 with 64 MB, SSD-04 with a file of 48 MB that needs no AI model | No app may read the health record of the drive, so without them nothing would be said about it |
| L2 One part | 1 to 20 min | All tests of one part | That part was looked at properly |
| L3 Thermal soak | about 2 h | 67 tests, all but SSD-06, PWR-05, SYS-05, MIX-05 | Every listed fault was looked for, warm and under load |
| L4 Burn-in / SDC | 8 h | MIX-05 | With 95% confidence fewer than 3 errors in 8 h, under this load |
| Pulse | 30 s, at every start | SYS-01, SYS-06, AI-02 and a short AI-01 | As good as on this machine's best day |

PCIE-01 is read during the copies of the other tests, because an idle link slows down on purpose.

The safety watchdog runs at every level. It stops the run when a chip stays at its own limit for 5 s without a break, at once when it comes within 2 °C of the point where it switches off, on low battery (below 50% off mains, or below 20% in the three minutes of L1 on a phone), when memory runs out, when the lid closes, and when the drive runs out of room, turns read-only or can't take 1,000 more files. Room means what this user may still use. L1, L2 and Pulse need max(2 GB, min(5% of the drive, 10 GB)), and L3, L4 and SSD-03 need max(8 GB, min(10%, 20 GB)). A phone keeps 2 GB free at every level and for every file. It also stops when nobody sends a reading for 3 s, or when the temperature of the processor or of a device under load goes missing for 3 s. A device that isn't under load may sleep, as laptop graphics chips do.

## 3. The 71 tests

| Test ID | Part | Test Name | Physics/Fleet Failure Caught | Primary Metric & Formula | Pass/Note/Fail Threshold | Linux | Windows | macOS | Android | Web | Python Library/Adapter | Planted Fault Verification Method |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| PWR-01 | Power and battery | Source and mode | Battery, weak charger or power-saver cap mistaken for slow silicon | on_mains (0/1), power_profile, charger_W | OK: on mains, no saver · NOTE: anything else, and speed verdicts wait · FAIL: never. Phones (RUN:LIMITED): OK: no Battery Saver and charge ≥ 20% · NOTE: anything else | RUN | RUN | RUN | RUN:LIMITED | – | psutil; sysfs power_supply; WMI Win32_Battery, powercfg; pmset; Android BatteryManager | READING: replay a snapshot 'on battery, saver on', must give NOTE |
| PWR-02 | Power and battery | Charger keeps up | Adapter too weak for CPU and GPU together | Δcharge = charge_end − charge_start, plugged in, full load | OK: Δ ≥ −1% · NOTE: Δ < −1% · FAIL: never (some gaming laptops drain by design) | RUN | RUN | RUN | RUN:LIMITED | – | psutil.sensors_battery; Android BatteryManager | READING: replay a charge curve that loses 5%, must give NOTE |
| PWR-03 | Power and battery | Load jumps | Supply droop (seen by its effect) when both chips start together | mismatches in checked GEMM, CPU + GPU switched on and off together; unexpected resets | OK: 0 and no reset · FAIL: ≥ 1 mismatch or a reset | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | numpy + wgpu; Event Log, journal | BITFLIP: flip one bit in one burst result |
| PWR-04 | Power and battery | Battery wear | Aged cells | health = full_charge_capacity ÷ design_capacity | OK: ≥ 80% · NOTE: < 80% · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:SANDBOX | – | sysfs power_supply; powercfg /batteryreport; ioreg AppleSmartBattery | READING: replay a battery record at 60%, must give NOTE |
| PWR-05 | Power and battery | Plug pulled (by hand) | Wrong sums or a reset while power switches to battery | mismatches in checked GEMM across the switch; speed ratio after ÷ before (shown) | OK: 0 · FAIL: ≥ 1 mismatch or a reset | RUN | RUN | RUN | RUN:LIMITED | – | numpy + wgpu (phone: numpy only); psutil | BITFLIP: flip one bit at the moment of the switch |
| COOL-01 | Cooling | Speed when hot | Dust, dry paste, weak fan | r = throughput(last minute) ÷ throughput(minute 3), 15 min; first 10 s shown | OK: r ≥ 0.80 · NOTE: r < 0.80 · FAIL: never | RUN | RUN | RUN | RUN | RUN:LIMITED | numpy + wgpu; web: WGSL page, 10 s against 10 s | STALL: slow the last minute by 30%, must give NOTE |
| COOL-02 | Cooling | Levels off | More heat made than carried away | slope = ΔT over the last 5 min, and no throttle flag | OK: < 1 °C and no flag · NOTE: otherwise · FAIL: never. Degrees unknown (RUN:LIMITED): OK: never slowed down · NOTE: slowed down | RUN | RUN:LIMITED | RUN:LIMITED | RUN:LIMITED | – | hwmon, pynvml, amdsmi (Linux); Windows hides CPU °C without admin; macOS thermal state only; Android thermal headroom | READING: replay a rising curve with a thermal spike, must give NOTE |
| COOL-03 | Cooling | Brakes | Stuck emergency brake (PROCHOT) or thermal throttling | throttle_reasons bitmask; margin = T_limit − T_now | OK: no brake · NOTE: thermal or power brake · FAIL: hardware brake with margin ≥ 15 °C. Degrees unknown (RUN:LIMITED): OK: no brake · NOTE: any brake | RUN | RUN:LIMITED | RUN:LIMITED | RUN:LIMITED | – | pynvml throttle reasons; sysfs thermal_throttle; Windows CPU judged by CPU-04; macOS pmset -g therm; Android thermal status | READING: replay 'hardware brake at 77 °C', must give FAIL |
| COOL-04 | Cooling | Degrees per watt | Aging paste and contact | R = (T_gpu − T_idle) ÷ P_gpu, against best day | OK: ≤ 1.2 × best day · NOTE: > 1.2 × · FAIL: never | RUN | RUN | NOT_CHECKED:PRIVILEGE | NOT_CHECKED:SANDBOX | – | pynvml; amdsmi (Linux) | READING: replay temperature +30% at equal watts, must give NOTE |
| COOL-05 | Cooling | Hidden hot spot | Worn pads over the memory chips | thermal brake on while T_gpu ≤ T_limit − 15 °C (mem_temp_c read directly where offered) | OK: never seen together · NOTE: seen · FAIL: never | RUN | RUN | NOT_CHECKED:NO_SENSOR | NOT_CHECKED:SANDBOX | – | pynvml; amdsmi (Linux) | READING: replay 'thermal brake at 65 °C', must give NOTE |
| COOL-06 | Cooling | Fans | Dead bearing, blocked fan | rpm_idle, rpm_load and the heat of its zone, per fan. Fine: it stood still and turns now; it stands still below 65 °C; rpm_load ÷ rpm_idle ≥ 1.15 or 300 rpm more; ≥ 4,000 rpm and ≥ 0.90 × rpm_idle; ≥ 2,500 rpm below 70 °C. Everything else counts as stuck | OK: every fan starts, speeds up by 15% or 300 rpm, already runs near its top, or its zone stays cool · NOTE: one does none of that · FAIL: never | RUN | NOT_CHECKED:NO_SENSOR | NOT_CHECKED:NO_SENSOR | N/A:NO_FAN | – | hwmon, asked at most once a second | READING: replay one fan at a constant 2,400 rpm and 85 °C, must give NOTE |
| CPU-01 | Processor | Same sum on every core | One marginal core among many (SDC) | mismatches = Σ(result ≠ known answer) over SHA-256, integer GEMM, inflate; per core | OK: 0 · FAIL: ≥ 1, with core id | RUN | RUN | RUN:LIMITED | RUN:LIMITED | – | numpy, hashlib, zlib; psutil / os.sched_setaffinity (macOS cannot pin, Android only the cores it grants) | BITFLIP: flip one bit in one core's result, core id must be named |
| CPU-02 | Processor | The AI circuit, checked exactly | FMA / SIMD units (SDC) | mismatches in FP32 GEMM on integers, all partial sums ≤ 2^24, so rounding is no excuse | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | RUN:LIMITED | numpy (BLAS); web: WASM SIMD | BITFLIP: lowest mantissa bit of one element |
| CPU-03 | Processor | Hand-over between cores | Caches and on-chip wires | checksum mismatches on blocks passed core to core | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | – | numpy buffers, zlib.crc32, threads | CORRUPT: change one byte in flight |
| CPU-04 | Processor | The true clock | Stuck brake, power limit; the OS may report a false clock | dependent add chain, input and output together ≤ 16 KiB so they stay in L1: ns_per_add = (t(1,024) − t(256)) ÷ 768, median of many calls, all cores busy; f_eff = cycles_per_add ÷ ns_per_add; ratio = f_eff ÷ f_base. Not calibrated: ratio_self = ns_per_add_ref ÷ ns_per_add_now, where ns_per_add_ref is baseline_ref or, before one exists, a burst on one cold core of the same kind at the start of this run | OK: ≥ 1.0 · NOTE: 0.5 to 1.0 · FAIL: < 0.5. Without a calibrated cycles_per_add (RUN:LIMITED): ratio_self against baseline_ref, OK: ≥ 0.80 · NOTE: 0.50 to 0.80 · FAIL: < 0.50; on the first day against one cold core, OK: ≥ 0.40 · NOTE: 0.20 to 0.40 · FAIL: < 0.20 | RUN | RUN | RUN:LIMITED | RUN:LIMITED | – | numpy.add.accumulate on float64, or a calibrated scalar loop, never a reduce; t(1,024) must be > 1.5 × t(256), else nothing was timed; one thread per real core, each kind of core compared only with itself; cycles_per_add stored per NumPy version and chip family; Linux witness: cpufreq scaling_cur_freq (from APERF/MPERF on x86); base clock: cpufreq, WMI | STALL: stretch the timed loop 10×, must give FAIL |
| CPU-05 | Processor | The weakest core | One core slower than its twins | t_core ÷ median(t of the other cores of its type) | OK: ≤ 1.15 · NOTE: > 1.15 · FAIL: never | RUN | RUN | N/A:NO_PINNING | RUN:LIMITED | – | numpy; psutil affinity | STALL: slow one core by 30%, core id must be named |
| CPU-06 | Processor | Stop and go | Voltage dips at load steps (di/dt) | mismatches over 1 s on / 1 s off cycles | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | – | numpy, hashlib | BITFLIP: flip one bit in one burst |
| GPU-01 | Graphics compute | Checked GEMM | Multipliers and adders (SDC) | (a) exact: integers through the i32 and FP32 units, every partial sum ≤ 2^24, A·(B·r) = C·r for 20 random r in {0,1}, p(miss) ≤ 2^−20. (b) general FP32: ‖A(Br) − Cr‖∞ ≤ γn × ‖A‖∞ × ‖B‖∞ × ‖r‖∞, γn = n·u ÷ (1 − n·u), u = 2^−24, check done in FP64 | OK: (a) all equal and (b) inside the bound · FAIL: ≥ 1 unequal in (a), or (b) outside. Flips smaller than the bound are invisible in (b); (a) is there for them | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | RUN:LIMITED | wgpu (Vulkan, D3D12, Metal); check on CPU in numpy; web: WebGPU, path (a) only | BITFLIP: flip one bit of C on the card in path (a), and one exponent bit in path (b) |
| GPU-02 | Graphics compute | FP16 GEMM | 16-bit circuits, where the chip offers them | mismatches on integers ≤ 2,048, exact in FP16 | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | wgpu with shader-f16; otherwise NO_ADAPTER | BITFLIP: flip one FP16 mantissa bit |
| GPU-03 | Graphics compute | Curves | exp and inverse square root units | max ULP error ÷ limit, card against CPU: exp for x in [−10, 10], limit 3 + 2 × abs(x) ULP in FP32 and 1 + 2 × abs(x) in FP16; inverseSqrt for x in [0.0001, 10,000], limit 2 ULP | OK: inside the WGSL accuracy limits · FAIL: outside, or NaN for an input inside the tested range | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | wgpu; numpy | BITFLIP: shift one result beyond the limit |
| GPU-04 | Graphics compute | Pulses | Droop at GPU load steps, driver reset | mismatches in burst / pause cycles; device-lost events | OK: 0 and 0 · FAIL: ≥ 1 of either | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | wgpu; pynvml | BITFLIP: flip one bit in one burst |
| GPU-05 | Graphics compute | The engine's own exam | Faulty driver or wrong shortcut for this chip, matrix units included | normalized error per operation, card against CPU, llama.cpp's own limits | OK: all inside · NOTE: outside, until ten healthy machines confirm the limit · FAIL: only after that | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | llama.cpp test-backend-ops, shipped as its own program (not part of llama-cpp-python) | BITFLIP: corrupt one operation's output |
| RAM-01 | Memory | Write, read, compare | Stuck cells, coupled neighbours, address faults | mismatched bits over GB_tested, random pattern and its inverse | OK: 0, with GB tested of GB fitted · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | RUN:LIMITED | numpy; web: a small slice in WASM | BITFLIP: flip one bit in the buffer between write and read |
| RAM-02 | Memory | Long hold | Cells that leak faster than the refresh when hot | mismatched bits after a 4 min hold under load | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | – | numpy | BITFLIP: flip one bit during the hold |
| RAM-03 | Memory | Rush hour | Signal faults on a crowded bus | mismatches while all cores copy and compare | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | – | numpy; second witness on Linux: stressapptest | CORRUPT: change one byte in one copy |
| RAM-04 | Memory | STREAM Copy bandwidth | Missing channel, slow memory setting | GB/s = 16 × N ÷ t (STREAM Copy, 8-byte elements, 8 read + 8 written), one thread per core, arrays ≥ 4 × last-level cache; ratio = GB/s ÷ (channels × MT/s × 8 B) | OK: ≥ 0.60 · NOTE: < 0.60 · FAIL: never. Rated speed unknown (RUN:LIMITED): against baseline_ref, OK: ≥ 0.85 · NOTE: < 0.85. If the copy doesn't use streaming stores, the bus really moves 24 B per element and the ratio reads a third too low | RUN:LIMITED | RUN | RUN:LIMITED | RUN:LIMITED | – | numpy.copyto in worker threads (releases the GIL); WMI Win32_PhysicalMemory; Linux: karoptimus-sysprobe for the rated speed | STALL: double the copy time, must give NOTE |
| RAM-05 | Memory | Room | Other programs, swapping to the SSD | free_GB = MemAvailable; swap_in_mb_s during a fill | OK: no swapping while the model fits on paper · NOTE: swapping · FAIL: never. Phones (RUN:LIMITED): OK: ≥ 1.5 GB free and the system isn't short of memory · NOTE: anything else | RUN | RUN | RUN | RUN:LIMITED | – | psutil; Android ActivityManager (own share only) | READING: replay 'swap 200 MB/s', must give NOTE |
| VRAM-01 | Graphics memory | Room | Other programs on the card, the usual cause of slow local AI | free_after_real_fill ≥ weights + KV-cache + 1 GB; MB per process | OK: fits · NOTE: does not, with the programs named · FAIL: never | RUN | RUN | RUN:LIMITED | N/A:UNIFIED_MEMORY | – | pynvml; amdsmi (Linux); Windows GPU process counters; Metal recommendedMaxWorkingSetSize | READING: replay '6 GB held by another program', must give NOTE |
| VRAM-02 | Graphics memory | Write, read, compare | Bad cells, crossed address lines, faked capacity | mismatched bits over GB_tested; time per block. 256 MiB buffers, each bound in windows ≤ maxStorageBufferBindingSize (128 MiB by default); fill all buffers before checking any; each dispatch < 250 ms, aim 100 ms | OK: 0, with GB tested of GB fitted · FAIL: ≥ 1 | RUN | RUN | RUN:LIMITED | N/A:UNIFIED_MEMORY | – | wgpu; second witness: memtest_vulkan; ECC counters where fitted | BITFLIP: flip one bit in one block on the card |
| VRAM-03 | Graphics memory | Long hold | Cells that leak when hot | mismatched bits after a 4 min hold, card kept hot. Same buffers, windows and < 250 ms dispatches as VRAM-02 | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN:LIMITED | N/A:UNIFIED_MEMORY | – | wgpu | BITFLIP: flip one bit during the hold |
| VRAM-04 | Graphics memory | Device-to-device bandwidth | Dropped memory clock, errors hidden by retries | GB/s = bytes ÷ t on buffers larger than the caches; ratio = GB/s ÷ rated | OK: ≥ 0.70 · NOTE: < 0.70 · FAIL: never. Rated speed unknown (RUN:LIMITED): against baseline_ref, OK: ≥ 0.85 · NOTE: < 0.85, on the first day the last seconds against the best: OK: ≥ 0.85 · NOTE: < 0.85 | RUN | RUN | RUN:LIMITED | N/A:UNIFIED_MEMORY | RUN:LIMITED | wgpu; mem_clock_mhz from pynvml or amdsmi (Linux); dated table of rated speeds; web: WebGPU, no rated value | STALL: double the copy time, must give NOTE |
| VRAM-05 | Graphics memory | The cliff | Driver quietly moving data to system memory | GB filled at which time per block jumps ≥ 3×, against reported free GB | OK: no jump before reported free · NOTE: earlier · FAIL: never | RUN | RUN | RUN:LIMITED | N/A:UNIFIED_MEMORY | – | wgpu; pynvml; amdsmi (Linux) | STALL: slow all blocks after 50% fill, must give NOTE |
| SSD-01 | SSD | SMART health record, before any write | Worn cells, spares used up, lost data | critical_warning, media_errors, available_spare, percentage_used | OK: 0, 0, spare above the drive's own limit · NOTE: percentage_used ≥ 80 · FAIL: warning ≠ 0, or media_errors > 0. Only 'healthy or not' known (RUN:LIMITED): OK: healthy · FAIL: not healthy. After a FAIL: no more writes | RUN | RUN:LIMITED | RUN:LIMITED | NOT_CHECKED:SANDBOX | – | UDisks2 over D-Bus, or smartctl through karoptimus-sysprobe; Windows and macOS give only 'healthy or not' without admin | READING: replay a record with critical_warning = 1, must give FAIL and block writes. RUN:LIMITED: replay 'not healthy' |
| SSD-02 | SSD | Are your models intact? | Files damaged by a crash or power cut | SHA-256(file) = published SHA-256 | OK: equal · FAIL: different | RUN | RUN | RUN | RUN | – | hashlib (streaming) | CORRUPT: change one byte in a copy |
| SSD-03 | SSD | Write, read back, compare | Flash cells, controller | CRC32C mismatches over 4 GB random data, past the system cache | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | – | fio if installed, else os.pread / pwrite with O_DIRECT (macOS F_NOCACHE) | CORRUPT: change one byte on the disk between write and read |
| SSD-04 | SSD | Loading speed | Old data in worn cells | GB/s large reads; ratio = oldest model file ÷ fresh file | OK: ≥ 1.5 GB/s NVMe, ≥ 0.4 SATA, ratio ≥ 0.8 · NOTE: below · FAIL: never. Phone storage (RUN:LIMITED): OK: ≥ 0.70 × baseline_ref, on the first day ≥ 0.20 GB/s · NOTE: below | RUN | RUN | RUN | RUN:LIMITED | – | fio, else os.preadv | STALL: halve the read rate, must give NOTE. First day of a phone: slow it to 0.10 GB/s, because half the speed can still be above the floor |
| SSD-05 | SSD | QD32 random reads, P99 | Slow housekeeping inside the drive | P99 latency of 4 KB reads at queue depth 32 | OK: ≤ 1 ms · NOTE: > 1 ms · FAIL: never. Phone storage (RUN:LIMITED): OK: ≤ 1.50 × baseline_ref, on the first day ≤ 10.0 ms · NOTE: above | RUN | RUN | RUN | RUN:LIMITED | – | fio, else threads with os.preadv | STALL: add 5 ms to 2% of reads, must give NOTE. Phone: add max(5 ms, baseline_ref), on its first day 20 ms, because 5 ms can still be inside its marks |
| SSD-06 | SSD | After the fast lane (on request) | Write cache running full | SNIA steady state: rounds go on until the last 5 stay within 20% of their mean (largest minus smallest) and their straight line climbs or falls by at most 10% | OK: steady · NOTE: not steady in the space allowed · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:WEAR | – | fio, else os.pwrite; writes in all ≤ min(25% of the usable room, 64 GB), and ≥ 10 GB stay free | STALL: slow rounds 3 to 5 by 50%, must give NOTE |
| PCIE-01 | Links | Width and generation under load | Dirty contact, wrong slot, link downgrade | lanes_now ÷ lanes_max and gen_now ÷ gen_max (both ends), read while copying | OK: both 1.0 · NOTE: below · FAIL: never | RUN | RUN | N/A:NO_LINK | N/A:NO_LINK | – | sysfs current_link_width / speed; pynvml (Windows: NVIDIA only) | READING: replay 'x8 of x16', must give NOTE |
| PCIE-02 | Links | Round trip | Bits changed on the way | checksum mismatches, host → card → host | OK: 0 · FAIL: ≥ 1 | RUN | RUN | N/A:NO_LINK | N/A:NO_LINK | – | wgpu, zlib.crc32 | CORRUPT: change one byte on the way back |
| PCIE-03 | Links | H2D / D2H bandwidth | Lost or shared lanes | GB/s each way ÷ (lanes × GB/s per lane; Gen4 ≈ 1.97), only the card's own copy on the clock, each way alone | OK: ≥ 0.60 · NOTE: < 0.60 · FAIL: never. Through a staging buffer that the processor fills on the clock (RUN:LIMITED): OK: ≥ 0.45 · NOTE: < 0.45 | RUN | RUN | N/A:NO_LINK | N/A:NO_LINK | – | wgpu buffers in the computer's memory that the card copies by itself (feature mappable-primary-buffers), filled before the clock starts; else staging buffers; sysfs or pynvml for the lane count | STALL: double the copy time, must give NOTE |
| PCIE-04 | Links | Quiet repairs | Weak signal, hidden by replays | Δreplay_count and ΔAER_correctable across all copies | OK: 0 · NOTE: ≥ 1 repaired · FAIL: ≥ 1 uncorrectable | RUN | RUN | N/A:NO_LINK | N/A:NO_LINK | – | sysfs aer_dev_*; pynvml replay counter; WHEA events | READING: replay a counter that rises by 5, must give NOTE |
| PCIE-05 | Links | Drive to card | Any station on a model's whole road | SHA-256(file) = SHA-256(bytes read back from the card) | OK: equal · FAIL: different | RUN | RUN | N/A:NO_LINK | N/A:NO_LINK | – | hashlib, wgpu | CORRUPT: change one byte in the staging buffer |
| NIC-01 | Network | The right file | Wrong source, cut download, full disk | SHA-256(download) = manifest | OK: equal · FAIL: different, file deleted | RUN | RUN | RUN | RUN | – | httpx, hashlib | CORRUPT: change one byte of a downloaded block |
| NIC-02 | Network | Cut and resume, throughput | Interrupted download | SHA-256 after a forced cut and an HTTP Range resume; MB/s shown, not judged | OK: equal · FAIL: different | RUN | RUN | RUN | RUN | – | httpx | CORRUPT: resume one byte too early |
| NIC-03 | Network | Loss and P99 jitter | Radio, cable, router | lost of 100 pings to the own router; P99 − P50 round trip | OK: ≤ 1 lost · NOTE: > 1 · FAIL: never. Jitter shown until ten machines set a mark | RUN | RUN | RUN | RUN | – | system ping | READING: replay 10 lost of 100, must give NOTE |
| NIC-04 | Network | Door closed | AI server open to the whole network | listen addresses of known AI programs ⊆ {127.0.0.1, ::1} | OK: local only · NOTE: open. Never leaves the device · FAIL: never | RUN | RUN | RUN:LIMITED | RUN:LIMITED | – | psutil.net_connections (macOS: own programs; Android: own app only) | READING: replay a listener on 0.0.0.0, must give NOTE |
| NIC-05 | Network | Nothing leaves | Programs that call home | connections of our own processes beyond this device while the AI answers | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN | RUN | – | psutil; Android TrafficStats for our own app | READING: open one outside connection on purpose, must give FAIL |
| SYS-01 | System and drivers | The right chip, and all of it | AI silently on the CPU, or partly outside the card | layers_on_card ÷ layers_total; chip in use | OK: 1.0 on the chosen chip · FAIL: < 1.0 although VRAM-01 says it fits | RUN | RUN | RUN | RUN | – | llama.cpp log; Ollama and LM Studio local API (phone: own engine only) | READING: replay '24 of 49 layers on the card', must give FAIL |
| SYS-02 | System and drivers | Past crashes | Faults that come back | hardware errors and hard resets in the last 30 days (Xid, WHEA, MCE, kernel panic) | OK: 0 · NOTE: ≥ 1 · FAIL: never | RUN | RUN | RUN | RUN:LIMITED | – | journal, pstore; Windows System log; macOS DiagnosticReports; Android ApplicationExitInfo (own app) | READING: replay a log with one WHEA entry, must give NOTE |
| SYS-03 | System and drivers | New errors | Faults only the system sees | Δ(error lines) before and after the run, by class | OK: 0 · NOTE: corrected ≥ 1 · FAIL: uncorrected ≥ 1 | RUN | RUN | RUN:LIMITED | NOT_CHECKED:SANDBOX | – | journalctl -k, EDAC sysfs; Windows WHEA-Logger; macOS log show | READING: replay a log with one uncorrected error, must give FAIL |
| SYS-04 | System and drivers | Driver restarts | Hanging card | device-lost events during the run | OK: 0 · FAIL: ≥ 1 | RUN | RUN | RUN:LIMITED | NOT_CHECKED:NO_ADAPTER | – | wgpu device-lost callback; Xid; Windows events 4101 and LiveKernelEvent | STALL: withhold one GPU answer beyond the time limit, must give FAIL |
| SYS-05 | System and drivers | After sleep and restart | Card missing after boot, services in the wrong order | clean starts of n, counted by Pulse; 30 of 30 → < 10% failure rate at 95% | OK: as on the best day · NOTE: not · FAIL: never | RUN | RUN | RUN | RUN | – | flight recorder (sqlite3) | READING: replay a start with the CPU as chosen chip, must give NOTE |
| SYS-06 | System and drivers | What changed, and clock skew | Quiet update, wrong system time | diff(driver, engine, OS, firmware) against best day, an update of KarOptimus itself is told and never counts; skew = abs(t_local − HTTPS Date header) | OK: no diff, skew ≤ 60 s · NOTE: any diff or > 60 s · FAIL: never. Offline (RUN:LIMITED): OK: no diff · NOTE: any diff | RUN | RUN | RUN | RUN | – | platform, pynvml, amdsmi (Linux), WMI; httpx | READING: replay an older driver version, must be named |
| AI-01 | AI answers | The forecast (calibrated roofline) | Anything below this layer | limit = GB/s ÷ GB per token; forecast = 1,000 ÷ ms per token of the two-part roofline in section 5, with t0 from a reference model on this machine; η = forecast ÷ limit; ratio = measured tok/s ÷ forecast | OK: ≥ 0.80 · NOTE: < 0.80 · above 1 ÷ η: our own mistake, shown as one · FAIL: never | RUN | RUN | RUN | RUN | RUN:LIMITED | llama-cpp-python; VRAM-04 or RAM-04; web: estimate only | STALL: halve the token rate, must give NOTE |
| AI-02 | AI answers | temp=0 determinism | Rare wrong sums | distinct outputs in 20 runs: token ids and log-probabilities, same build, chip and seed | OK: 1 · NOTE: > 1 · FAIL: > 1 on an engine build and chip where ten healthy machines gave 1 | RUN | RUN | RUN | RUN | – | llama-cpp-python | BITFLIP: flip one bit in the weights, output must differ |
| AI-03 | AI answers | The right answer | Faulty driver or engine | KL(card ‖ CPU) of next-token chances, small uncompressed model: kl_divergence | OK: < 0.10 · FAIL: ≥ 0.10 or NaN. The mark is a proposal: until ten healthy machines confirm it, NOT_CHECKED:NO_BASELINE, with the KL value on record | RUN | RUN | RUN | RUN:LIMITED | – | llama-cpp-python (phone: stored CPU answer per engine build) | BITFLIP: flip one exponent bit in one layer, must give FAIL: kl_planted > 0.50 and > 10 × max(kl_clean, 0.000001), while kl_clean < 0.10 |
| AI-04 | AI answers | Fresh starts, TTFT | Slow start nobody notices, leaked memory | (max − min) ÷ median of tok/s and TTFT over 20 load, ask, unload rounds; Δmemory | OK: ≤ 0.20 and memory back · NOTE: otherwise · FAIL: never | RUN | RUN | RUN | RUN | – | llama-cpp-python; pynvml | STALL: delay one of 20 starts tenfold, must give NOTE |
| AI-05 | AI answers | Long chat (KV-cache) | Conversation that outgrows the card | KV bytes = 2 × layers × tokens in the chat × KV heads × head size × bytes per value; tok/s ÷ forecast(weights + KV), with t0 from a short chat; flash attention asked for by name | OK: ≥ 0.80 and still on the card · NOTE: otherwise · FAIL: never | RUN | RUN | RUN | RUN:LIMITED | – | llama-cpp-python | READING: replay a KV-cache 4 GB too large, must give NOTE |
| AI-06 | AI answers | ITL, the longest pause | Short stalls an average hides | max and P99 gap between tokens | OK: max ≤ 1 s · NOTE: > 1 s · FAIL: never | RUN | RUN | RUN | RUN | – | llama-cpp-python | STALL: insert one 2 s pause, must give NOTE |
| AI-07 | AI answers | Four people at once | Serving others | answers complete of 4 in parallel; tok/s each | OK: 4 of 4 · NOTE: fewer · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:LOW_MEMORY | – | llama-server --parallel 4 on 127.0.0.1 if installed, else NOT_CHECKED:NO_ADAPTER | STALL: hang one of four requests, must give NOTE |
| TRAIN-01 | Training | Twins, one of them interrupted | A wrong sum that is learned, a checkpoint that lies | SHA-256(weights A) = SHA-256(weights B after stop, save, load) | OK: equal · FAIL: different | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | numpy + wgpu kernels, fixed order; PyTorch only if already installed | BITFLIP: flip one weight bit in one step |
| TRAIN-02 | Training | Full house | Peak memory and power | largest batch without overflow; peak GB ÷ free GB | OK: no overflow at the predicted batch · NOTE: overflow · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | wgpu; pynvml | READING: replay an out-of-memory error, must give NOTE |
| TRAIN-03 | Training | The long haul, NaN and loss | Creeping memory, heat, numbers running away | count(NaN, Inf); Δstep time; memory from second 30 to second 300: mem_net_growth_mib and its share of the working set (mem_growth_ratio), slope and R² of a straight line through it (R² = 0 if the memory never moved) | OK: 0, ≤ 10%, memory flat · NOTE: otherwise. Memory isn't flat if it grew by more than max(64 MiB, 5% of the working set), or if the slope is > 10 MiB per minute with R² ≥ 0.70 · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | numpy + wgpu | CORRUPT: write one NaN into a gradient, must give NOTE |
| TRAIN-04 | Training | Mixed-precision gradient drift | FP16 path that drifts away from FP32: faulty 16-bit units, broken loss scaling, driver shortcut | rel_l2_grad_diff = ‖g_FP16 − g_FP32‖₂ ÷ ‖g_FP32‖₂, fixed net, seed and loss scale | OK: ≤ 0.01 and all finite · NOTE: > 0.01, or NaN / Inf · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | wgpu with shader-f16, else NO_ADAPTER; reference in numpy FP32 | BITFLIP: scale the largest FP16 gradient below 1, flip its top exponent bit, must give NOTE (a low bit would stay invisible) |
| TRAIN-05 | Training | Input pipeline starvation | Training that waits for the SSD | ratio = step_time_with_ssd_staging ÷ step_time_in_vram, file read past the system cache | OK: ≤ 1.10 · NOTE: > 1.10 · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:NO_ADAPTER | – | wgpu; fio if installed, else os.preadv; staging queue in threads | STALL: delay the staging queue, must give NOTE |
| MIX-01 | Everything at once | All right, all together | Shared power and cooling | mismatches with CPU, GPU, memory and SSD checks running for 15 min | OK: 0 · FAIL: ≥ 1, part named | RUN | RUN | RUN | RUN:LIMITED | – | all adapters (phone: without graphics) | BITFLIP: flip one bit in one part, that part must be named |
| MIX-02 | Everything at once | Shared use | Other programs beside the AI | same tokens as alone; longest pause | OK: same and ≤ 2 s · NOTE: otherwise · FAIL: never | RUN | RUN | RUN | NOT_CHECKED:SANDBOX | – | llama-cpp-python, zlib load | STALL: insert one 3 s pause, must give NOTE |
| MIX-03 | Everything at once | Back down | Parts that fail only hot, a brake that stays on | L1 smoke repeated hot: mismatches; speed ÷ cold speed | OK: 0 and ≥ 0.80 · NOTE: slower · FAIL: ≥ 1 mismatch | RUN | RUN | RUN | RUN | – | all adapters | BITFLIP: flip one bit in the hot run only |
| MIX-04 | Everything at once | Still alive | Freeze, sudden shutdown | last recorder line = 'end' | OK: yes · NOTE: no, with the test that was running · FAIL: never | RUN | RUN | RUN | RUN | – | flight recorder (sqlite3, JSONL) | READING: replay a record without its last line, must give NOTE |
| MIX-05 | Everything at once | Night shift (L4 burn-in) | Rare faults | errors in 8 h; upper bound at 95% for 0 errors: λ < 3 ÷ 8 per hour | OK: 0 · FAIL: ≥ 1, with time and part | RUN | RUN | RUN | NOT_CHECKED:UNATTENDED | – | MIX-01 in a loop, safety watchdog on | BITFLIP: flip one bit at a random time in the night |

**Fixed numbers of a method** stand in the catalog too, as `method_params`, so that every adapter uses the same ones: CPU-04, GPU-01, RAM-04, VRAM-02 and VRAM-03, and the ranges and limits of GPU-03. They are plain values, never code. `kernel: "copyto_mt"` means `numpy.copyto` in worker threads.

## 4. The four planted faults

Before a run, the detector must catch one fault of each class. 4 of 4 means the detector is VERIFIED. Anything less makes the whole run `NOT_CHECKED` and blocks the AI setup. The website plants the same four; its READING fault is a false throughput value that JavaScript puts into the page's own stream. In addition, every test has its own plant (last column above). If that one is missed, the test ends as `NOT_CHECKED:PLANT_MISSED`.

| Class | In the chart | What is really injected | Tests that use it |
| --- | --- | --- | --- |
| `BITFLIP` | bit-flip SDC | one bit in a real result or buffer | 21 |
| `STALL` | stall | a delay in a real timing path | 17 |
| `CORRUPT` | corrupt byte | one byte in a real file, block or gradient | 9 |
| `READING` | thermal spike | a false reading in the sensor stream. Nothing is heated | 24 |

A caught plant proves that the checker is awake. It doesn't prove that sick silicon gets caught. Only broken parts can show that.

## 5. Rules for the verdict

- **FAIL is for** wrong or damaged data, a hung or restarted part, a stuck brake (CPU-04, COOL-03), AI on the wrong chip (SYS-01) and data that leaves the device (NIC-05). Plain slowness, heat and wear earn at most a NOTE.
- **A FAIL blocks the AI setup**, except SSD-02, NIC-01, NIC-02, NIC-05, SYS-01, which setting up again can repair.
- **Overall status** is the worst status among the tests that reached a verdict: FAIL, then NOTE, then OK. It's NOT_CHECKED if the detector isn't verified or no test reached a verdict. Single FAILs stay visible in `tests` either way.
- **Suspect** comes from the worst test, the first one in registry order: each test names one of hardware, thermal, driver or load in the registry. OK gives no suspect.
- **Exit codes:** 0 no FAIL, 1 a FAIL, 2 detector not verified, 3 stopped by the watchdog, 4 own error. With `--strict` a NOTE counts as 1.
- **Roofline:** `limit = GB/s ÷ GB read per token`. `ms per token = t0 + 1,000 × (weights ÷ (η_w × GB/s) + chat memory ÷ (η_kv × GB/s))`, and `forecast = 1,000 ÷ ms per token`. t0 is the fixed work per token, measured with a small reference model. Until a second point is measured, η_w = 0.80 on a card and 0.70 on a processor, and η_kv = 0.80 × η_w. The second point is a clean run of a model with at least 2 GB of weights, and η_w then stays between 0.50 and 0.98. Without flash attention η_kv = 0.45, and the attention scores, 2 × layers × heads × tokens × 4 bytes, are read too. A value of the chat memory takes 2 bytes in FP16, 34 ÷ 32 in Q8_0 and 18 ÷ 32 in Q4_0. η in the report is forecast ÷ limit. On the one laptop measured so far, two models reached 51% and 72% of the limit, counted from the card's rated 576 GB/s.
- **Try it (step 6) passes** when no layer sits outside the fast memory, the temp=0 answer matches the one stored for this engine build and chip, speed is at least 0.80 × forecast, and it's faster than people read (11 tokens/s).
- **Less evidence, declared:** a line gets the marks for RUN:LIMITED only if it declares `mode: "RUN:LIMITED"` and says in `limited` what was missing. Any test may end that way, also where its cell says RUN, for example CPU-04 without a calibrated factor. Every other line gets the full marks, and there a missing value gives `NOT_CHECKED:NO_SENSOR`, never OK. In limited mode the plant must be caught by the same limited marks, and a value that crosses a full FAIL mark still gives FAIL.
- **Best day:** `baseline_ref` is the median of the three best clean runs, or the best one while there are fewer than three. A run is clean if the detector was verified, the watchdog didn't stop it and nothing gave a FAIL. A limited line names its reference: `baseline`, or `first_day` while no clean run exists. A test without marks for the first day ends as `NO_BASELINE`.
- **AI setup** is also blocked after a stop by the watchdog, and when no test reached a verdict.
- **Pulse Z-score** needs 10 starts on record. Until then Pulse compares with `baseline_ref` only.

## 6. Reason codes

| Code | Meaning | Part exists? |
| --- | --- | --- |
| `SANDBOX` | the phone's system forbids the reading | yes |
| `PRIVILEGE` | needs admin or root | yes |
| `NO_SENSOR` | the system offers no such reading | yes |
| `NO_ADAPTER` | no adapter shipped for this system yet | yes |
| `NO_LINK` | no such link in this device | no |
| `UNIFIED_MEMORY` | one memory for everything, tested as RAM | no |
| `NO_PINNING` | the system can't tie work to one core | no |
| `NO_FAN` | no fan | no |
| `NO_BATTERY` | no battery, as in a server or desktop | no |
| `NO_GPU` | no graphics chip found | no |
| `WEAR` | would wear the storage for little gain | yes |
| `LOW_MEMORY` | too little memory for a fair run | yes |
| `LOW_STORAGE` | too little free storage for a fair or safe run | yes |
| `UNATTENDED` | not without somebody watching | yes |
| `PLANT_MISSED` | the check didn't catch its planted fault | yes |
| `WATCHDOG_ABORT` | stopped by the safety watchdog | yes |
| `ON_BATTERY` | speed verdicts wait for mains | yes |
| `NO_BASELINE` | no best day to compare with yet | yes |
| `USER_SKIPPED` | skipped by the user | yes |

## 7. JSON schema: `report.json`

```json
{
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "$id": "https://karoptimus.com/schema/report-1.json",
 "title": "KarOptimus report",
 "type": "object",
 "additionalProperties": false,
 "required": [
  "schema_version",
  "run",
  "machine",
  "verdict",
  "detector_proof",
  "tests",
  "telemetry",
  "files"
 ],
 "properties": {
  "schema_version": {
   "const": "1.0"
  },
  "run": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "id",
    "started_utc",
    "ended_utc",
    "level",
    "front_end",
    "app_version",
    "registry_version",
    "registry_sha256",
    "exit_code"
   ],
   "properties": {
    "id": {
     "type": "string",
     "format": "uuid"
    },
    "started_utc": {
     "type": "string",
     "format": "date-time"
    },
    "ended_utc": {
     "type": [
      "string",
      "null"
     ],
     "format": "date-time",
     "description": "null: the run never ended"
    },
    "level": {
     "enum": [
      "L1_SMOKE",
      "L2_PART",
      "L3_SOAK",
      "L4_BURN_IN",
      "PULSE",
      "WEB"
     ]
    },
    "front_end": {
     "enum": [
      "gui",
      "cli",
      "web"
     ]
    },
    "app_version": {
     "type": "string"
    },
    "registry_version": {
     "type": "string"
    },
    "registry_sha256": {
     "$ref": "#/$defs/sha256"
    },
    "exit_code": {
     "enum": [
      0,
      1,
      2,
      3,
      4
     ],
     "description": "0 no FAIL, 1 a FAIL, 2 detector not verified, 3 stopped by the watchdog, 4 own error. With --strict a NOTE counts as 1"
    }
   }
  },
  "machine": {
   "type": "object",
   "additionalProperties": false,
   "description": "never a serial number, user name, host name or path",
   "required": [
    "id",
    "os",
    "cpu",
    "ram_gb",
    "gpus",
    "drivers"
   ],
   "properties": {
    "id": {
     "type": "string",
     "description": "random, made on this device"
    },
    "os": {
     "type": "string"
    },
    "form_factor": {
     "enum": [
      "phone",
      "tablet",
      "laptop",
      "desktop"
     ],
     "description": "since version 1.2.5"
    },
    "cores": {
     "type": "integer",
     "minimum": 1,
     "description": "since version 1.2.5"
    },
    "cpu": {
     "type": "string"
    },
    "ram_gb": {
     "type": "number",
     "exclusiveMinimum": 0
    },
    "unified_memory": {
     "type": "boolean"
    },
    "virtual": {
     "type": "boolean"
    },
    "gpus": {
     "type": "array",
     "items": {
      "type": "object",
      "additionalProperties": false,
      "required": [
       "name",
       "vram_gb"
      ],
      "properties": {
       "name": {
        "type": "string"
       },
       "vram_gb": {
        "type": [
         "number",
         "null"
        ]
       },
       "ecc": {
        "type": [
         "boolean",
         "null"
        ]
       },
       "pcie_gen_max": {
        "type": [
         "integer",
         "null"
        ]
       },
       "pcie_lanes_max": {
        "type": [
         "integer",
         "null"
        ]
       }
      }
     }
    },
    "storage": {
     "type": "array",
     "items": {
      "type": "string"
     }
    },
    "drivers": {
     "type": "object",
     "additionalProperties": {
      "type": "string"
     }
    }
   }
  },
  "verdict": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "line",
    "status",
    "ai_setup"
   ],
   "properties": {
    "line": {
     "type": "string",
     "maxLength": 120,
     "description": "the one sentence on top"
    },
    "status": {
     "enum": [
      "OK",
      "NOTE",
      "FAIL",
      "NOT_CHECKED"
     ]
    },
    "ai_setup": {
     "enum": [
      "allowed",
      "blocked"
     ]
    },
    "suspect": {
     "enum": [
      "hardware",
      "thermal",
      "driver",
      "load",
      "unknown",
      null
     ]
    },
    "evidence": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/test_id"
     },
     "description": "tests the suspicion rests on"
    },
    "next_steps": {
     "type": "array",
     "maxItems": 3,
     "items": {
      "type": "string"
     }
    }
   }
  },
  "detector_proof": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "verified",
    "faults"
   ],
   "properties": {
    "verified": {
     "type": "boolean",
     "description": "true only if all four were caught"
    },
    "faults": {
     "type": "array",
     "minItems": 4,
     "maxItems": 4,
     "items": {
      "type": "object",
      "additionalProperties": false,
      "required": [
       "class",
       "injected_into",
       "simulated",
       "caught",
       "ms_to_detect"
      ],
      "properties": {
       "class": {
        "$ref": "#/$defs/fault_class"
       },
       "injected_into": {
        "enum": [
         "data",
         "timing",
         "sensor_stream"
        ]
       },
       "simulated": {
        "type": "boolean",
        "description": "true for READING: nothing is heated. On the website JavaScript puts a false throughput value into the page's own stream"
       },
       "caught": {
        "type": "boolean"
       },
       "ms_to_detect": {
        "type": [
         "number",
         "null"
        ],
        "minimum": 0
       }
      },
      "if": {
       "properties": {
        "class": {
         "const": "READING"
        }
       }
      },
      "then": {
       "properties": {
        "simulated": {
         "const": true
        },
        "injected_into": {
         "const": "sensor_stream"
        }
       }
      },
      "else": {
       "properties": {
        "simulated": {
         "const": false
        }
       }
      }
     },
     "allOf": [
      {
       "contains": {
        "properties": {
         "class": {
          "const": "BITFLIP"
         }
        }
       }
      },
      {
       "contains": {
        "properties": {
         "class": {
          "const": "STALL"
         }
        }
       }
      },
      {
       "contains": {
        "properties": {
         "class": {
          "const": "CORRUPT"
         }
        }
       }
      },
      {
       "contains": {
        "properties": {
         "class": {
          "const": "READING"
         }
        }
       }
      }
     ]
    }
   }
  },
  "tests": {
   "type": "array",
   "minItems": 1,
   "items": {
    "$ref": "#/$defs/test"
   }
  },
  "pulse_diff": {
   "type": "array",
   "items": {
    "type": "object",
    "additionalProperties": false,
    "required": [
     "what",
     "best_day",
     "now"
    ],
    "properties": {
     "what": {
      "type": "string"
     },
     "best_day": {
      "type": [
       "string",
       "number",
       "null"
      ]
     },
     "now": {
      "type": [
       "string",
       "number",
       "null"
      ]
     },
     "z": {
      "type": [
       "number",
       "null"
      ],
      "description": "null until 10 starts are on record"
     }
    }
   }
  },
  "match": {
   "type": [
    "object",
    "null"
   ],
   "additionalProperties": false,
   "required": [
    "fast_memory_free_gb",
    "bandwidth_gb_s",
    "eta",
    "candidates"
   ],
   "properties": {
    "fast_memory_free_gb": {
     "type": "number"
    },
    "bandwidth_gb_s": {
     "type": "number"
    },
    "eta": {
     "type": "number",
     "exclusiveMinimum": 0,
     "maximum": 1,
     "description": "measured share of the roofline this machine reaches"
    },
    "calibrated": {
     "type": "boolean",
     "description": "false: the shares are usual values and not measured here"
    },
    "candidates": {
     "type": "array",
     "items": {
      "type": "object",
      "additionalProperties": false,
      "required": [
       "model",
       "weights_gb",
       "kv_gb",
       "limit_tok_s",
       "forecast_tok_s",
       "fits"
      ],
      "properties": {
       "model": {
        "type": "string"
       },
       "sha256": {
        "$ref": "#/$defs/sha256"
       },
       "weights_gb": {
        "type": "number"
       },
       "kv_gb": {
        "type": "number"
       },
       "limit_tok_s": {
        "type": "number"
       },
       "forecast_tok_s": {
        "type": [
         "number",
         "null"
        ],
        "description": "null: no model ran on this machine yet, so nobody knows"
       },
       "fits": {
        "type": "boolean"
       },
       "list": {
        "enum": [
         "best",
         "more",
         "own",
         "research"
        ]
       },
       "name": {
        "type": "string"
       },
       "family": {
        "type": "string"
       },
       "kinds": {
        "type": "array",
        "items": {
         "enum": [
          "chat",
          "code",
          "reasoning",
          "vision"
         ]
        }
       },
       "license": {
        "type": "string"
       },
       "unfiltered": {
        "const": true,
        "description": "the refusals were taken out of it. Only there if somebody asked for such models"
       },
       "eyes_gb": {
        "type": "number",
        "description": "the second file, for pictures"
       }
      }
     }
    },
    "companions": {
     "type": "array",
     "description": "models that another program runs. Only their memory was compared",
     "items": {
      "type": "object",
      "additionalProperties": false,
      "required": [
       "model",
       "name",
       "kind",
       "engine",
       "license",
       "needs_gb",
       "fits"
      ],
      "properties": {
       "model": {
        "type": "string"
       },
       "name": {
        "type": "string"
       },
       "kind": {
        "enum": [
         "image",
         "audio",
         "video",
         "embed"
        ]
       },
       "engine": {
        "type": "string"
       },
       "license": {
        "type": "string"
       },
       "needs_gb": {
        "type": "number"
       },
       "fits": {
        "type": "boolean"
       },
       "needs_a_card": {
        "const": true
       },
       "maker_speed": {
        "type": "object",
        "additionalProperties": false,
        "required": [
         "value",
         "on"
        ],
        "properties": {
         "value": {
          "type": "number"
         },
         "on": {
          "type": "string"
         }
        },
        "description": "what its makers measured on their own card"
       }
      }
     }
    }
   }
  },
  "telemetry": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "file",
    "sha256",
    "lines",
    "loop_hz"
   ],
   "properties": {
    "file": {
     "enum": [
      "telemetry.jsonl",
      "telemetry.jsonl.gz"
     ]
    },
    "sha256": {
     "$ref": "#/$defs/sha256"
    },
    "lines": {
     "type": "integer",
     "minimum": 0
    },
    "loop_hz": {
     "type": "number",
     "maximum": 10
    }
   }
  },
  "files": {
   "type": "array",
   "description": "everything else in the bundle",
   "items": {
    "type": "object",
    "additionalProperties": false,
    "required": [
     "path",
     "sha256"
    ],
    "properties": {
     "path": {
      "type": "string"
     },
     "sha256": {
      "$ref": "#/$defs/sha256"
     }
    }
   }
  }
 },
 "allOf": [
  {
   "if": {
    "properties": {
     "detector_proof": {
      "properties": {
       "faults": {
        "contains": {
         "properties": {
          "caught": {
           "const": false
          }
         }
        }
       }
      }
     }
    }
   },
   "then": {
    "properties": {
     "detector_proof": {
      "properties": {
       "verified": {
        "const": false
       }
      }
     }
    }
   },
   "else": {
    "properties": {
     "detector_proof": {
      "properties": {
       "verified": {
        "const": true
       }
      }
     }
    }
   }
  },
  {
   "if": {
    "properties": {
     "detector_proof": {
      "properties": {
       "verified": {
        "const": false
       }
      }
     }
    }
   },
   "then": {
    "properties": {
     "verdict": {
      "properties": {
       "ai_setup": {
        "const": "blocked"
       },
       "status": {
        "const": "NOT_CHECKED"
       }
      }
     },
     "run": {
      "properties": {
       "exit_code": {
        "enum": [
         2,
         3,
         4
        ]
       }
      }
     }
    }
   }
  },
  {
   "if": {
    "properties": {
     "tests": {
      "contains": {
       "required": [
        "blocks_ai"
       ],
       "properties": {
        "status": {
         "const": "FAIL"
        },
        "blocks_ai": {
         "const": true
        }
       }
      }
     }
    }
   },
   "then": {
    "properties": {
     "verdict": {
      "properties": {
       "ai_setup": {
        "const": "blocked"
       }
      }
     }
    }
   }
  }
 ],
 "$defs": {
  "sha256": {
   "type": "string",
   "pattern": "^[0-9a-f]{64}$"
  },
  "test_id": {
   "type": "string",
   "pattern": "^(PWR|COOL|CPU|GPU|RAM|VRAM|SSD|PCIE|NIC|SYS|AI|TRAIN|MIX)-0[1-7]$"
  },
  "fault_class": {
   "enum": [
    "BITFLIP",
    "STALL",
    "CORRUPT",
    "READING"
   ]
  },
  "reason_code": {
   "enum": [
    "SANDBOX",
    "PRIVILEGE",
    "NO_SENSOR",
    "NO_ADAPTER",
    "NO_LINK",
    "UNIFIED_MEMORY",
    "NO_PINNING",
    "NO_FAN",
    "NO_BATTERY",
    "NO_GPU",
    "WEAR",
    "LOW_MEMORY",
    "LOW_STORAGE",
    "UNATTENDED",
    "PLANT_MISSED",
    "WATCHDOG_ABORT",
    "ON_BATTERY",
    "NO_BASELINE",
    "USER_SKIPPED"
   ]
  },
  "metric": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "name",
    "value",
    "unit"
   ],
   "properties": {
    "name": {
     "type": "string"
    },
    "value": {
     "type": [
      "number",
      "string",
      "boolean",
      "null"
     ]
    },
    "unit": {
     "type": "string"
    },
    "expected": {
     "type": [
      "number",
      "string",
      "boolean",
      "null"
     ],
     "description": "exact answer, or calibrated forecast"
    },
    "best_day": {
     "type": [
      "number",
      "null"
     ]
    },
    "limit": {
     "type": "string",
     "description": "the mark, for example '>= 0.80'"
    }
   }
  },
  "test": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "id",
    "status",
    "blocks_ai",
    "seconds",
    "metrics",
    "plant"
   ],
   "properties": {
    "id": {
     "$ref": "#/$defs/test_id"
    },
    "status": {
     "enum": [
      "OK",
      "NOTE",
      "FAIL",
      "NOT_CHECKED"
     ]
    },
    "reason_code": {
     "$ref": "#/$defs/reason_code"
    },
    "applicable": {
     "type": "boolean",
     "description": "false: this device has no such part"
    },
    "limited": {
     "type": "string",
     "description": "what was missing in a RUN:LIMITED"
    },
    "blocks_ai": {
     "type": "boolean"
    },
    "seconds": {
     "type": "number",
     "minimum": 0
    },
    "metrics": {
     "type": "array",
     "items": {
      "$ref": "#/$defs/metric"
     }
    },
    "coverage": {
     "type": "string",
     "description": "how much and how long, for example '9 of 16 GB, 30 s'"
    },
    "plant": {
     "type": [
      "object",
      "null"
     ],
     "additionalProperties": false,
     "required": [
      "class",
      "caught"
     ],
     "properties": {
      "class": {
       "$ref": "#/$defs/fault_class"
      },
      "caught": {
       "type": "boolean"
      }
     }
    },
    "adapter": {
     "type": "string"
    },
    "code": {
     "type": "string",
     "pattern": "^KO-[A-Z]+-[0-9]{2}$",
     "description": "help code, never changes its meaning"
    },
    "telemetry_seq": {
     "type": "array",
     "minItems": 2,
     "maxItems": 2,
     "items": {
      "type": "integer",
      "minimum": 0
     }
    }
   },
   "allOf": [
    {
     "if": {
      "properties": {
       "status": {
        "const": "NOT_CHECKED"
       }
      }
     },
     "then": {
      "required": [
       "reason_code"
      ]
     },
     "else": {
      "required": [
       "coverage"
      ],
      "properties": {
       "plant": {
        "type": "object"
       }
      }
     }
    },
    {
     "if": {
      "properties": {
       "plant": {
        "type": "object",
        "properties": {
         "caught": {
          "const": false
         }
        },
        "required": [
         "caught"
        ]
       }
      }
     },
     "then": {
      "properties": {
       "status": {
        "const": "NOT_CHECKED"
       },
       "reason_code": {
        "const": "PLANT_MISSED"
       }
      }
     }
    },
    {
     "if": {
      "properties": {
       "status": {
        "enum": [
         "NOTE",
         "FAIL"
        ]
       }
      }
     },
     "then": {
      "required": [
       "code"
      ],
      "properties": {
       "metrics": {
        "minItems": 1
       }
      }
     }
    }
   ]
  }
 }
}
```

Example (made-up values):

```json
{
 "schema_version": "1.0",
 "run": {
  "id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11",
  "started_utc": "2027-02-06T10:00:00Z",
  "ended_utc": "2027-02-06T10:03:04Z",
  "level": "L1_SMOKE",
  "front_end": "cli",
  "app_version": "0.1.0",
  "registry_version": "1",
  "registry_sha256": "abababababababababababababababababababababababababababababababab",
  "exit_code": 0
 },
 "machine": {
  "id": "k7-example",
  "os": "Ubuntu 26.04",
  "cpu": "example CPU",
  "ram_gb": 32,
  "gpus": [
   {
    "name": "example GPU",
    "vram_gb": 16,
    "ecc": null,
    "pcie_gen_max": 4,
    "pcie_lanes_max": 8
   }
  ],
  "drivers": {
   "gpu": "1.2.3"
  }
 },
 "verdict": {
  "line": "This laptop counts right, but another program holds a third of its graphics memory.",
  "status": "NOTE",
  "ai_setup": "allowed",
  "suspect": "load",
  "evidence": [
   "VRAM-01"
  ],
  "next_steps": [
   "Close the other AI program",
   "Test again"
  ]
 },
 "detector_proof": {
  "verified": true,
  "faults": [
   {
    "class": "BITFLIP",
    "injected_into": "data",
    "simulated": false,
    "caught": true,
    "ms_to_detect": 41
   },
   {
    "class": "STALL",
    "injected_into": "timing",
    "simulated": false,
    "caught": true,
    "ms_to_detect": 210
   },
   {
    "class": "CORRUPT",
    "injected_into": "data",
    "simulated": false,
    "caught": true,
    "ms_to_detect": 12
   },
   {
    "class": "READING",
    "injected_into": "sensor_stream",
    "simulated": true,
    "caught": true,
    "ms_to_detect": 100
   }
  ]
 },
 "tests": [
  {
   "id": "GPU-01",
   "status": "OK",
   "blocks_ai": true,
   "seconds": 30,
   "coverage": "30 s, 20 checks per product",
   "metrics": [
    {
     "name": "wrong_products",
     "value": 0,
     "unit": "count",
     "expected": 0
    },
    {
     "name": "exact_wrong_products",
     "value": 0,
     "unit": "count"
    },
    {
     "name": "bounded_wrong_products",
     "value": 0,
     "unit": "count"
    },
    {
     "name": "products_checked",
     "value": 600,
     "unit": "count"
    }
   ],
   "plant": {
    "class": "BITFLIP",
    "caught": true
   },
   "adapter": "wgpu"
  },
  {
   "id": "VRAM-01",
   "status": "NOTE",
   "blocks_ai": false,
   "seconds": 4,
   "coverage": "16 of 16 GB",
   "metrics": [
    {
     "name": "headroom_gb",
     "value": -0.4,
     "unit": "GB",
     "limit": ">= 0"
    },
    {
     "name": "free_gb",
     "value": 9.8,
     "unit": "GB"
    },
    {
     "name": "needed_gb",
     "value": 10.2,
     "unit": "GB"
    }
   ],
   "plant": {
    "class": "READING",
    "caught": true
   },
   "adapter": "pynvml",
   "code": "KO-VRAM-01"
  },
  {
   "id": "PWR-04",
   "status": "NOT_CHECKED",
   "reason_code": "NO_BATTERY",
   "applicable": false,
   "blocks_ai": false,
   "seconds": 0,
   "metrics": [],
   "plant": null
  }
 ],
 "telemetry": {
  "file": "telemetry.jsonl",
  "sha256": "abababababababababababababababababababababababababababababababab",
  "lines": 1840,
  "loop_hz": 10
 },
 "files": [
  {
   "path": "report.html",
   "sha256": "abababababababababababababababababababababababababababababababab"
  }
 ]
}
```

## 8. JSON schema: one line of `telemetry.jsonl`

```json
{
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "$id": "https://karoptimus.com/schema/telemetry-1.json",
 "title": "One line of telemetry.jsonl",
 "type": "object",
 "additionalProperties": false,
 "required": [
  "v",
  "run_id",
  "seq",
  "t_mono_ns",
  "t_utc",
  "kind",
  "test_id"
 ],
 "properties": {
  "v": {
   "const": 1
  },
  "run_id": {
   "type": "string",
   "format": "uuid"
  },
  "seq": {
   "type": "integer",
   "minimum": 0,
   "description": "no gaps: a missing number is a lost line"
  },
  "t_mono_ns": {
   "type": "integer",
   "minimum": 0,
   "description": "monotonic clock, used for all durations"
  },
  "t_utc": {
   "type": "string",
   "format": "date-time"
  },
  "kind": {
   "enum": [
    "begin",
    "end",
    "sample",
    "event"
   ]
  },
  "test_id": {
   "type": [
    "string",
    "null"
   ]
  },
  "planted": {
   "type": "boolean",
   "description": "true: this line belongs to an injected fault"
  },
  "simulated": {
   "type": "boolean",
   "description": "true: made up offline, for example in the demo. A live check with an injected fault says planted"
  },
  "source": {
   "type": "string",
   "description": "adapter that read it, for example 'pynvml'"
  },
  "device": {
   "type": "string",
   "description": "'cpu', 'gpu0', 'ssd0', 'battery'"
  },
  "period_ms": {
   "type": [
    "number",
    "null"
   ],
   "minimum": 0,
   "description": "how often the source really refreshes, not how often we ask"
  },
  "fresh": {
   "type": "boolean",
   "description": "false: same reading as last time, the source hasn't refreshed"
  },
  "values": {
   "type": "object",
   "additionalProperties": false,
   "properties": {
    "power_w": {
     "type": [
      "number",
      "null"
     ]
    },
    "temp_c": {
     "type": [
      "number",
      "null"
     ]
    },
    "mem_temp_c": {
     "type": [
      "number",
      "null"
     ],
     "description": "COOL-05"
    },
    "clock_mhz": {
     "type": [
      "number",
      "null"
     ]
    },
    "mem_clock_mhz": {
     "type": [
      "number",
      "null"
     ],
     "description": "VRAM-04"
    },
    "swap_in_mb_s": {
     "type": [
      "number",
      "null"
     ],
     "minimum": 0,
     "description": "RAM-05"
    },
    "util_pct": {
     "type": [
      "number",
      "null"
     ],
     "minimum": 0,
     "maximum": 100
    },
    "mem_used_gb": {
     "type": [
      "number",
      "null"
     ]
    },
    "fan_rpm": {
     "type": [
      "number",
      "null"
     ]
    },
    "charge_pct": {
     "type": [
      "number",
      "null"
     ],
     "minimum": 0,
     "maximum": 100
    },
    "thermal_headroom": {
     "type": [
      "number",
      "null"
     ],
     "description": "Android's own forecast, 1.0 = severe throttling"
    },
    "throttle": {
     "type": "array",
     "items": {
      "enum": [
       "THERMAL",
       "POWER_CAP",
       "HW_BRAKE",
       "OTHER"
      ]
     }
    },
    "ecc_corrected": {
     "type": [
      "integer",
      "null"
     ]
    },
    "ecc_uncorrected": {
     "type": [
      "integer",
      "null"
     ]
    },
    "pcie_gen": {
     "type": [
      "integer",
      "null"
     ]
    },
    "pcie_lanes": {
     "type": [
      "integer",
      "null"
     ]
    },
    "pcie_replays": {
     "type": [
      "integer",
      "null"
     ]
    },
    "aer_correctable": {
     "type": [
      "integer",
      "null"
     ]
    },
    "aer_uncorrectable": {
     "type": [
      "integer",
      "null"
     ]
    }
   }
  },
  "missing": {
   "type": "object",
   "description": "why a value is absent: name to reason code",
   "additionalProperties": {
    "enum": [
     "SANDBOX",
     "PRIVILEGE",
     "NO_SENSOR",
     "NO_ADAPTER",
     "NO_LINK",
     "UNIFIED_MEMORY",
     "NO_PINNING",
     "NO_FAN",
     "NO_BATTERY",
     "NO_GPU",
     "WEAR",
     "LOW_MEMORY",
     "LOW_STORAGE",
     "UNATTENDED",
     "PLANT_MISSED",
     "WATCHDOG_ABORT",
     "ON_BATTERY",
     "NO_BASELINE",
     "USER_SKIPPED"
    ]
   }
  },
  "event": {
   "enum": [
    "XID",
    "WHEA",
    "MCE",
    "DEVICE_LOST",
    "SWAP",
    "SLEEP",
    "WATCHDOG_ABORT",
    "OTHER"
   ]
  },
  "detail": {
   "type": "string",
   "maxLength": 300,
   "description": "cleaned of names, paths and serial numbers before it is written"
  }
 },
 "allOf": [
  {
   "if": {
    "properties": {
     "kind": {
      "const": "sample"
     }
    }
   },
   "then": {
    "required": [
     "source",
     "device",
     "period_ms",
     "fresh",
     "values"
    ]
   }
  },
  {
   "if": {
    "properties": {
     "kind": {
      "const": "event"
     }
    }
   },
   "then": {
    "required": [
     "event"
    ]
   }
  }
 ]
}
```

Example (made-up values):

```json
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 0, "t_mono_ns": 1000, "t_utc": "2027-02-06T10:00:00.000Z", "kind": "begin", "test_id": "GPU-01"}
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 1, "t_mono_ns": 100001000, "t_utc": "2027-02-06T10:00:00.100Z", "kind": "sample", "test_id": "GPU-01", "source": "pynvml", "device": "gpu0", "period_ms": 100, "fresh": true, "values": {"power_w": 118.0, "temp_c": 66, "mem_temp_c": null, "clock_mhz": 2010, "mem_clock_mhz": 2250, "swap_in_mb_s": 0.0, "throttle": [], "pcie_gen": 4, "pcie_lanes": 8, "ecc_corrected": null}, "missing": {"ecc_corrected": "NO_SENSOR", "mem_temp_c": "NO_SENSOR"}}
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 2, "t_mono_ns": 200001000, "t_utc": "2027-02-06T10:00:00.200Z", "kind": "event", "test_id": "GPU-01", "event": "WATCHDOG_ABORT", "detail": "graphics chip above its limit for 5 s"}
```

**How often the loop asks:** 10 times a second (10 Hz) at L1, L2 and in Pulse, once a second (1 Hz) at L3 and L4. At 10 Hz, a night with three devices would fill more than 300 MiB. The catalog holds the rate of each level as `loop_hz`.

The rate is how often the loop asks, not how often every sensor answers. NVIDIA's power reading can be an average over a second, and Android's heat forecast must not be asked more than [once every 10 seconds](https://developer.android.com/games/optimize/adpf/thermal). So each line carries `period_ms` and `fresh`.

## 9. The bundle and the replay

A replay judges the measurements again, so the bundle keeps them unjudged.

| File in `<bundle>.zip` | Content |
| --- | --- |
| `manifest.json` | schema version, app version, SHA-256 of every other file |
| `tests_catalog.yaml` | the registry this run used, with its marks |
| `measurements.jsonl` | every measured value: the four detector faults, each test's plant, each test |
| `telemetry.jsonl`, or `telemetry.jsonl.gz` from 1,000,000 bytes on | sensor readings and events, watchdog stops included |
| `report.json` | the judged report |
| `verdict.json` | only what the judge decided, in canonical form |
| `report.html` | for people, later version |

**Canonical form:** UTF-8, keys sorted, no spaces, floats as Python's `repr`, no time and no run ID inside. It holds `detector_proof` (class and caught), `tests` (ID, status, reason code, blocks_ai, help code) and `verdict`. `karoptimus replay` judges `measurements.jsonl` and the events in `telemetry.jsonl` with the registry from the bundle, and must produce the same bytes as `verdict.json`.

**The zip:** names in alphabetical order, no compression, one fixed date, the same system and rights for every entry. All JSON has sorted keys and no spaces. The very first bundles (`0.1.0`) keep their own order, and the hash of the packed log in the report.

**Large logs:** from 1,000,000 bytes on, the telemetry is stored with gzip: level 6, no name, no time, always the same head. The other files stay as they are. The manifest holds the SHA-256 of the packed bytes, and the report that of the text, because another encoder (zlib-ng in Python 3.14 on Windows) may pack the same text into other bytes. So a replay unpacks them and never packs again. It refuses a strange head, a second gzip file behind the first, and more than 200 MB in total.

**Raw values travel along:** a real line that holds a derived value (a ratio, `headroom_gb`, `wrong_products`) also holds the values it was calculated from, for example `measured_gb_s` and `rated_gb_s` next to `bandwidth_ratio`. The catalog lists them as `raw_inputs`. The judge reads only the derived value; the raw ones let a person check it.

**A plant is caught** when the judge gives its line at least the status that the registry expects, NOTE or FAIL.

```json
{
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "$id": "https://karoptimus.com/schema/measurement-1.json",
 "title": "One line of measurements.jsonl: what was measured, before anybody judged it",
 "type": "object",
 "additionalProperties": false,
 "required": [
  "v",
  "run_id",
  "seq",
  "t_mono_ns",
  "phase",
  "test_id",
  "fault_class",
  "metrics"
 ],
 "properties": {
  "v": {
   "const": 1
  },
  "run_id": {
   "type": "string",
   "format": "uuid"
  },
  "seq": {
   "type": "integer",
   "minimum": 0,
   "description": "no gaps, own count for this file"
  },
  "t_mono_ns": {
   "type": "integer",
   "minimum": 0
  },
  "phase": {
   "enum": [
    "detector",
    "plant",
    "real"
   ],
   "description": "detector: one of the four faults before the run. plant: the test's own planted fault. real: the test"
  },
  "test_id": {
   "anyOf": [
    {
     "$ref": "#/$defs/test_id"
    },
    {
     "type": "null"
    }
   ]
  },
  "fault_class": {
   "enum": [
    "BITFLIP",
    "STALL",
    "CORRUPT",
    "READING",
    null
   ]
  },
  "metrics": {
   "type": "array",
   "items": {
    "$ref": "#/$defs/metric"
   }
  },
  "seconds": {
   "type": "number",
   "minimum": 0
  },
  "ms_to_detect": {
   "type": [
    "number",
    "null"
   ],
   "minimum": 0
  },
  "coverage": {
   "type": "string"
  },
  "adapter": {
   "type": "string"
  },
  "limited": {
   "type": "string",
   "pattern": "\\S",
   "description": "what was missing, in words"
  },
  "mode": {
   "enum": [
    "RUN",
    "RUN:LIMITED"
   ],
   "description": "absent: RUN, judged by the full marks"
  },
  "reference": {
   "enum": [
    "baseline",
    "first_day"
   ],
   "description": "what a limited value is compared with, if not with a fixed mark"
  },
  "simulated": {
   "type": "boolean",
   "description": "true: made up offline, for example in the demo. Nothing was measured"
  },
  "reason_code": {
   "enum": [
    "SANDBOX",
    "PRIVILEGE",
    "NO_SENSOR",
    "NO_ADAPTER",
    "NO_LINK",
    "UNIFIED_MEMORY",
    "NO_PINNING",
    "NO_FAN",
    "NO_BATTERY",
    "NO_GPU",
    "WEAR",
    "LOW_MEMORY",
    "LOW_STORAGE",
    "UNATTENDED",
    "PLANT_MISSED",
    "WATCHDOG_ABORT",
    "ON_BATTERY",
    "NO_BASELINE",
    "USER_SKIPPED"
   ]
  }
 },
 "allOf": [
  {
   "if": {
    "required": [
     "mode"
    ],
    "properties": {
     "mode": {
      "const": "RUN:LIMITED"
     }
    }
   },
   "then": {
    "required": [
     "limited"
    ]
   }
  },
  {
   "if": {
    "required": [
     "reference"
    ]
   },
   "then": {
    "required": [
     "mode"
    ],
    "properties": {
     "mode": {
      "const": "RUN:LIMITED"
     }
    }
   }
  },
  {
   "if": {
    "properties": {
     "phase": {
      "const": "detector"
     }
    }
   },
   "then": {
    "properties": {
     "test_id": {
      "const": null
     },
     "fault_class": {
      "type": "string"
     }
    }
   },
   "else": {
    "properties": {
     "test_id": {
      "type": "string"
     }
    }
   }
  },
  {
   "if": {
    "properties": {
     "phase": {
      "const": "real"
     }
    }
   },
   "then": {
    "properties": {
     "fault_class": {
      "const": null
     }
    }
   },
   "else": {
    "properties": {
     "fault_class": {
      "type": "string"
     },
     "metrics": {
      "minItems": 1
     }
    }
   }
  },
  {
   "if": {
    "properties": {
     "phase": {
      "const": "real"
     }
    },
    "not": {
     "required": [
      "reason_code"
     ]
    }
   },
   "then": {
    "required": [
     "coverage"
    ],
    "properties": {
     "metrics": {
      "minItems": 1
     }
    }
   }
  }
 ],
 "$defs": {
  "test_id": {
   "type": "string",
   "pattern": "^(PWR|COOL|CPU|GPU|RAM|VRAM|SSD|PCIE|NIC|SYS|AI|TRAIN|MIX)-0[1-7]$"
  },
  "metric": {
   "type": "object",
   "additionalProperties": false,
   "required": [
    "name",
    "value",
    "unit"
   ],
   "properties": {
    "name": {
     "type": "string"
    },
    "value": {
     "type": [
      "number",
      "string",
      "boolean",
      "null"
     ]
    },
    "unit": {
     "type": "string"
    },
    "expected": {
     "type": [
      "number",
      "string",
      "boolean",
      "null"
     ],
     "description": "exact answer, or calibrated forecast"
    },
    "best_day": {
     "type": [
      "number",
      "null"
     ]
    },
    "limit": {
     "type": "string",
     "description": "the mark, for example '>= 0.80'"
    }
   }
  }
 }
}
```

Example (made-up values):

```json
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 0, "t_mono_ns": 500, "phase": "detector", "test_id": null, "fault_class": "BITFLIP", "metrics": [{"name": "wrong_products", "value": 1, "unit": "count", "expected": 0}], "ms_to_detect": 41}
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 1, "t_mono_ns": 900, "phase": "plant", "test_id": "GPU-01", "fault_class": "BITFLIP", "metrics": [{"name": "wrong_products", "value": 1, "unit": "count", "expected": 0}]}
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 2, "t_mono_ns": 1000, "phase": "real", "test_id": "GPU-01", "fault_class": null, "metrics": [{"name": "wrong_products", "value": 0, "unit": "count", "expected": 0}, {"name": "exact_wrong_products", "value": 0, "unit": "count"}, {"name": "bounded_wrong_products", "value": 0, "unit": "count"}, {"name": "products_checked", "value": 600, "unit": "count"}], "seconds": 30, "coverage": "30 s, 20 checks per product", "adapter": "wgpu"}
{"v": 1, "run_id": "0b0e7a52-6c1d-4d5e-9a57-3f0d2c9b1a11", "seq": 3, "t_mono_ns": 1100, "phase": "real", "test_id": "PWR-04", "fault_class": null, "metrics": [], "reason_code": "NO_BATTERY"}
```

## 10. Where the chart and this file differ from the first brief

| Brief | Now | Why |
| --- | --- | --- |
| Link downgrades make an AI write nonsense | SDC makes it write nonsense, a downgraded link makes it crawl | PCIe checks every packet and sends a broken one again. A bad link gets slow before it gets wrong |
| 4 of 5 real-world regressions are drift (driver, PCIe link, thermals) | 4 of 5 logged cases on one laptop: stuck brake, full card, wrong chip after a boot, one unexplained slow start | The logs show no PCIe case and no driver update. Five cases on one machine aren't the real world |
| Measured tok/s matches roofline | At least 0.80 × calibrated forecast | The healthy laptop reached only 51% and 72% of its roofline. The raw rule would refuse it |
| 4 real injected faults | 3 real, 1 simulated | A real thermal spike would mean overheating somebody's laptop |
| Android gaps are `NOT_CHECKED:SANDBOX` | 8 different codes | Only 6 of the 32 gaps come from the sandbox. The rest are missing parts or missing adapters |
| macOS: 6 discrete N/A | 5 PCIe tests and 1 core-pinning test | macOS doesn't let a program choose a core |
| Linux: full bare-metal | Laptop to bare metal | A server has no battery, so three power tests don't apply there |
| 100% Python | 100% Python core. The website check is a small WGSL and JavaScript page | A browser runs WebGPU through these two. Loading Python in the page first would cost part of the 30 seconds |
| Reproduce every failure deterministically | Replay every verdict deterministically | The recorder brings back readings and verdicts. Heat, droop and driver crashes don't come back on another machine |
| Open-source adapters throughout | Open-source tools, plus the makers' own interfaces | NVML, WMI and Metal belong to NVIDIA, Microsoft and Apple |
| 5–11× too slow (subtitle, kept) | Kept as written, but be ready for the question | One model on one laptop, and the hardware was healthy: its graphics memory was full |
| L1 to L4 for depth, L1 to L5 for link tests | Test IDs carry the part name, such as PCIE-01 | Two meanings for L1 would confuse every reader |
| SHA-256 verified | Signed, and SHA-256 verified | A checksum from the same website proves only that the download is complete |
| Zero telemetry exfiltration | The app sends nothing by itself | This can be tested (NIC-05). The absolute promise can't |

## 11. Decisions taken, and what stays open

- **Android graphics:** `NOT_CHECKED:NO_ADAPTER` for the 12 tests that need `wgpu`, in version 1.0. First come 39 solid tests, `llama_cpp_python` on the phone, and a working Flet `.apk` and `.aab`.
- **AMD on Windows:** `wgpu` for compute and memory, Windows PDH for basic counters, `NOT_CHECKED:NO_SENSOR` for heat and power.
- **macOS:** full adapter, tested on GitHub's Apple Silicon runners, installed with `uvx` or `pipx`. The label is `macos-15`: GitHub [retired `macos-14` on November 2, 2026](https://github.com/actions/runner-images/issues/13518). These runners are virtual, so they prove right sums, not speed or heat.
- **Root on Linux:** the app refuses root. An optional read-only helper, `karoptimus-sysprobe`, takes snapshots of `dmidecode`, `smartctl` and EDAC. Without it the affected tests are `RUN:LIMITED`.
- **Still open, try alone first:** the AI engine inside a Flet app on a cheap phone, a long download while the phone screen is off, `wgpu` inside a packaged Flet app on Windows.
- **GPL tools** (`fio`, `smartctl`) are called if installed, never bundled. Each has a Python path as a fallback.
- **NVIDIA's Python binding** is installed as `nvidia-ml-py` and imported as `pynvml`.

## 12. The review board's 8 patches

| Patch | Applied | Adjusted, and why |
| --- | --- | --- |
| 1 Unverified detector | `verified: false` forces `ai_setup: blocked` and `status: NOT_CHECKED` | Also: exit code 2, 3 or 4, each fault class exactly once, and `verified` must agree with the four results. The website keeps all four faults, so it needs no exception |
| 2 Telemetry fields | `mem_temp_c`, `mem_clock_mhz`, `swap_in_mb_s`, each a number or null | Nothing |
| 3 CPU-04 | At most 16 KiB for input and output together, a calibrated loop, a Linux witness | Two lengths are timed and subtracted, which removes NumPy's call overhead. One add isn't one cycle in NumPy, so the factor is calibrated per NumPy version and chip family |
| 4 GPU-01 | Split into an exact path and a bounded FP32 path | The limit in the patch had no factor for the matrix size. On healthy products of constant matrices the error was 10 times (n = 256) and 43 times (n = 1,024) that limit, a false FAIL. With γn it stayed at 8% of the limit |
| 5 RAM-04 | STREAM Copy, 16 bytes per element, threads | Without streaming stores the bus moves 24 bytes per element. The ratio then reads a third too low, so this test earns at most a NOTE |
| 6 VRAM-02 and VRAM-03 | 256 MiB buffers, dispatches under 250 ms | WebGPU binds only [128 MiB at a time by default](https://developer.mozilla.org/docs/Web/API/GPUSupportedLimits), so each buffer is bound in windows. All buffers are filled before any is checked, or crossed addresses would stay hidden |
| 7 Training and smoke | TRAIN-04, TRAIN-05, and 14 smoke tests | The plant for TRAIN-04 flips the top exponent bit: in a trial, a low bit moved the result by less than the normal drift. Phones get four stand-ins, because their smoke run had no test for a wrong sum |
| 8 Chart | Plain `<text>`, hex colors, system fonts, no style block | Every text carries its width, so another font can't push it over its box |

## 13. The review board's answers to the 8 questions

| Question | Answer |
| --- | --- |
| 1 RUN:LIMITED against missing values | `limited_marks`, only for a line that declares RUN:LIMITED and says what was missing. First user: SSD-01 on Windows and macOS. A full RUN stays strict |
| 2 Against the best day | `baseline_ref`, the median of the three best clean runs, with marks of its own for CPU-04, RAM-04, VRAM-04, SSD-04 and SSD-05 |
| 3 AI-03 without a mark | No verdict (`NO_BASELINE`), but the KL value is on record. The plant must stand clearly apart from the clean run |
| 4 Flat memory in TRAIN-03 | Numbers: net growth, its share of the working set, slope and R² |
| 5 NaN in GPU-03 | FAIL, and it blocks the AI setup. The limits are those of [WGSL](https://www.w3.org/TR/WGSL/) |
| 6 AI setup after a stop, or without a verdict | Blocked |
| 7 Made-up lines | `simulated: true` in telemetry and measurement lines. `planted: true` stays for live checks |
| 8 CPU-04 without a calibrated factor | The rule with 12 cycles per add is gone. `ratio_self` compares the machine with itself, so a loop stretched 10 times gives about 0.10 on every processor. On the first day, all cores under load are compared with one cold core, so the marks are lower there: 0.50 and 0.25 at first, 0.40 and 0.20 since December 26, because a sound laptop may drop from 5.8 to 2.6 GHz (section 14) |

## 14. The review board's answers of December 26, 2026

| Question | Answer |
| --- | --- |
| 1 Room on the drive | Only the space that this user may still use counts, not the part that Linux keeps for itself. L1, L2 and Pulse need the larger of 2 GB and 5% of the drive, but never more than 10 GB. L3, L4 and SSD-03 need the larger of 8 GB and 10%, never more than 20 GB. SSD-06 writes at most a quarter of the room and 64 GB, and leaves 10 GB. A model download needs 1.5 times its size and 2 GB. A drive that turned read-only or can't take 1,000 more files stops the run too |
| 2 CPU-04 on the first day | OK from 0.40, NOTE from 0.20, FAIL below. Against the best day the marks stay at 0.80 and 0.50 |
| 3 The forecast | Two parts: a fixed time for each token, and the time to read weights and chat memory: `t0_ms + 1000 × (W / (eta_w × B) + K / (eta_kv × B))`. `K` counts the tokens that are really there. `eta_w` is 0.80 on a card and 0.70 on a processor, `eta_kv` is 0.80 of it. Flash attention is asked for by name. Without it `eta_kv` is 0.45 and the scores are read too |
| 4 PCIE-03 | The card's own copies are timed, without the processor's part, each way alone. OK from 0.60 where the memory is pinned, from 0.45 on the way through `wgpu` |
| COOL-06 | A fan is fine if it speeds up by 15% or 300 rpm, starts from a standstill, already runs near its top (4,000 rpm and 90% of before), or if its part stays cool. Otherwise NOTE. Fans are asked once a second |

## 15. The review board's answers of December 26, 2026, evening

| Question | Answer |
| --- | --- |
| 6 COOL-02 and COOL-03 without degrees | Marks of their own for RUN:LIMITED: OK if the machine never slowed itself down, NOTE if it did. They only count while the degrees are missing (`limited_without`). A line that knows them is judged in full, on every system. A line that knows neither degrees nor brakes stays NOT_CHECKED |
| 7 CPU-05 with two cores | Each core is compared with the median of the other cores of its type, no longer with a median that holds itself. A core without a twin isn't compared |
| 8 Writes without a health record | Stays strict: a drive that doesn't tell its health is never written to. One exception: on Android the app may write to its own storage, because no app can read that record there. A FAIL of SSD-01 forbids writes there too |
| 9 A second point for the forecast | A clean run of a model with at least 2 GB of weights turns the usual 0.80 into a measured `eta_w`. It's kept between 0.50 and 0.98, and `eta_kv` is 0.80 of it. With only smaller models the usual value stays |
| 10 Signed bundles | Not before version 1.1 |

## 16. The review board's answers of December 26, 2026, night

| Question | Answer |
| --- | --- |
| 11 Room on a phone | A phone keeps 2 GB free (`drive_phone_least_gb`), at every level and before every file that a test writes. The rules for computers would ask a phone for half of its storage |
| 12 A drive that is full | Has a reason of its own, `LOW_STORAGE`. It stands for too little room and for a drive that takes no writes. Before, both were called `LOW_MEMORY`. Older bundles keep their word, because each is judged with its own catalog |
| 13 The speed on a machine that no AI ran on | On a processor, so on every phone, no number is told before the first run: `calibrated: false`, `forecast_tok_s: null`, and in words "Fits in memory — speed is measured on first run". Inside, the usual values still choose the models. The first run at the four gates measures the speed and `t0_ms` in place of comparing it with a forecast. Placement, equal answers and reading speed are judged as always. Once AI-01 is on record, 0.80 of the forecast counts everywhere. A bundle with a catalog of version 4 or older keeps its number |
| 14 The AI tests in the quick check of a phone | AI-01 asks for 96 tokens, twice after 16 tokens to wake up. AI-02 compares 8 answers of 32 tokens. The report names these numbers. The longer levels keep 3 times 256 and 20 times 64. AI-02 and AI-03 look for the room of their spoiled copy before the first word, so a full drive is known at once |
| 15 Ten machines for AI-03 | Nothing is ever sent by itself, and NIC-05 stays as it is. `docs/CONTRIBUTE_REPORT.md` says what a bundle holds, how to look into it, and how to share one by hand. The Report screen has one line about it. `--no-program-names` leaves out who holds memory |
| 16 The clock and the network | SYS-06 asks both servers with HEAD, and the Choose screen, `README.md` and the privacy policy say so in one line. With `--offline` on `run` and `pulse`, or the switch "Offline mode (skip clock check)" in the window, not one packet leaves the machine. SYS-06 then compares the versions only and says RUN:LIMITED. NIC-01, NIC-02, NIC-03 and every download say `USER_SKIPPED`. NIC-05 plants a connection that never sends a packet |

## 17. The review board's answers of December 27, 2026

| Question | Answer |
| --- | --- |
| 1 and 2 The website | A product page with six chapters, made for `https://karoptimus.com/check/`. Every link inside is relative, so the same files work at any address. The privacy policy lives at `https://karoptimus.com/check/privacy.html` |
| 3 and 4 The first release | Linux, Windows, macOS and the website. Android follows after the closed test that Google Play asks for, and no app package signed with a test key is ever attached to a release |
| 5 Contact for privacy | An address of the project and the issues on GitHub |
| 12 SSD-06 | Never runs by itself, also not in a run of the part SSD. It needs `--allow-heavy-write` on the command line, or a yes in the window to a question that names the gigabytes: the smaller of 64 GB and a quarter of the usable room. Without that it writes nothing and says `NOT_CHECKED:USER_SKIPPED` |
| 13 Karo on slow phones | Stays as it is until a real phone has been measured |
| 14 Reports for AI-03 | The website asks for them in one sentence and links to `docs/CONTRIBUTE_REPORT.md`. Nothing is ever sent by itself |

## 18. The review board's answers on the license, the website and the apps, December 27, 2026

| Question | Answer |
| --- | --- |
| License | PolyForm Noncommercial 1.0.0: source-available and free for personal use |
| 1 and 2 The website | It moves from `/check/` to `https://karoptimus.com/`, and the privacy policy to `https://karoptimus.com/privacy.html`. The old addresses lead there. The browser check starts with one tap and asks nothing. Questions go to `hello@karoptimus.com` and `privacy@karoptimus.com` |
| 6 After version 1.0 | First a real Android phone and the closed test on Google Play, then nine reports from other private PCs, then signed bundles |
| 7 SYS-06 after an update | A new version of KarOptimus, with the numpy it brings, is written into the coverage as `app_version_changed` and is never a finding. Only a change of system, kernel, driver, firmware, `llama-cpp-python` or `wgpu` is a NOTE. The marks stay as they are, so older bundles replay to the same verdict |
| Karo's tones | `calm`, `direct` and `coach`. A tone changes the words and never the facts: the same packet, the same check, and the same verdict below the answer. A sentence with a number that the report doesn't hold is left out |
| Desktop programs | GitHub builds one for Linux, Windows and macOS with each release, next to the Python package. They aren't signed |

## 19. The order for the first real users, December 27, 2026

| Subject | Decision |
| --- | --- |
| The word at the top of a report | `HEALTHY` if nothing was found, or only the usual note about heat. Otherwise `WORTH A LOOK`, `NEEDS ATTENTION` or `NO VERDICT`. It sums up the checks of this run. The status, the marks and the exact line of the judge stay as they are |
| Kinds of AI | A candidate may carry `kinds`, `unfiltered` and more, and a report may list `companions`. All of these fields are optional, so older bundles replay to the same page and verdict |
| Models without refusals | Never chosen by the program, hidden until somebody asks for them |
| Speeds | A forecast only for language models. For all others the unit, and a number only if the makers measured it, told as theirs |
| Checks that start by themselves | Off until somebody chooses them, only on an idle machine, never SSD-06, and without administrator rights |
