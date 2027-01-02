"""The catalog matches the spec, row by row, and a broken catalog is refused."""

import re
from collections import Counter

import extract_spec
import pytest
import yaml

from karoptimus.engine import faults
from karoptimus.registry.load import (
    FAULT_CLASSES,
    LIMITED_SETS,
    CatalogError,
    human_name,
    ids_for_level,
    installed,
    installed_bytes,
    loop_hz_for,
    metric_names,
    missing_raw_inputs,
    read_catalog,
)
from karoptimus.schemas.load import schema

MATRIX = extract_spec.matrix()
TESTS = {test["id"]: test for test in installed()["tests"]}


def test_71_rows_in_13_parts_in_the_order_of_the_spec():
    assert len(MATRIX) == 71
    assert list(TESTS) == [row["id"] for row in MATRIX]
    assert len({test["part"] for test in TESTS.values()}) == 13


@pytest.mark.parametrize("row", MATRIX, ids=lambda row: row["id"])
def test_every_row_matches_the_matrix(row):
    test = TESTS[row["id"]]
    for key in ("part", "name", "threshold_text", "platforms"):
        assert test[key] == row[key], key
    fault_class, plant_text = row["plant_text"].split(":", 1)
    assert test["plant"]["fault_class"] == fault_class
    for status in ("NOTE", "FAIL"):
        if f"must give {status}" in plant_text:
            assert test["plant"]["expect"] == status


@pytest.mark.parametrize("test", TESTS.values(), ids=lambda test: test["id"])
def test_marks_only_use_what_the_text_offers(test):
    statuses = {mark["status"] for mark in test["marks"]}
    text = test["threshold_text"]
    if "FAIL: never" in text or "FAIL" not in text:
        assert statuses == {"NOTE"}
    else:
        assert "FAIL" in statuses
    plant = test["plant"]
    for marks, metrics in [(plant.get("marks", test["marks"]), plant["metrics"]),
                           *((test[name], plant[values]) for name, values in LIMITED_SETS.items() if name in test)]:
        needed = {condition["metric"] for mark in marks for condition in mark["all"]}
        assert needed <= {metric["name"] for metric in metrics}, "the plant leaves out a value"


def test_which_tests_have_marks_for_less_evidence():
    assert {name: [test["id"] for test in TESTS.values() if name in test] for name in LIMITED_SETS} == {
        "limited_marks": ["PWR-01", "COOL-02", "COOL-03", "RAM-05", "SSD-01", "PCIE-03", "SYS-06"],
        "baseline_marks": ["CPU-04", "RAM-04", "VRAM-04", "SSD-04", "SSD-05"],
        "first_day_marks": ["CPU-04", "VRAM-04", "SSD-04", "SSD-05"]}
    for test in TESTS.values():
        if set(LIMITED_SETS) & set(test):
            # PCIE-03 depends on the driver and SYS-06 on --offline, so no cell of the matrix can promise either.
            assert "RUN:LIMITED" in test["platforms"].values() or test["id"] in ("PCIE-03", "SYS-06")
            assert "(RUN:LIMITED)" in test["threshold_text"]


# For each fixed number: the words of the matrix that hold it.
METHOD_TEXTS = {
    "CPU-04": {"l1_max_kib": r"together ≤ (\d+) KiB", "n_short": r"− t\((\d+)\)", "n_long": r"\(t\(([\d,]+)\)"},
    "GPU-01": {"exact_max_partial_sum": r"every partial sum ≤ 2\^(\d+)", "freivalds_rounds": r"for (\d+) random r",
               "fp32_check_dtype": r"check done in (FP64)"},
    "RAM-04": {"bytes_per_elem": r"GB/s = (\d+) × N ÷ t", "min_llc_multiple": r"arrays ≥ (\d+) × last-level cache",
               "kernel": r"(numpy\.copyto in worker threads)"},
    "VRAM-02": {"slab_mib": r"(\d+) MiB buffers", "max_window_mib": r"\((\d+) MiB by default\)",
                "max_dispatch_ms": r"each dispatch < (\d+) ms", "aim_dispatch_ms": r"aim (\d+) ms"},
}
METHOD_TEXTS["GPU-03"] = {
    "exp_x_min": r"exp for x in \[−(\d+), ", "exp_x_max": r"exp for x in \[−10, (\d+)\]",
    "exp_ulp_f32": r"limit (\d+) \+ 2 × abs\(x\) ULP in FP32", "exp_ulp_f16": r"and (\d+) \+ 2 × abs\(x\) in FP16",
    "exp_ulp_per_abs_x": r"limit 3 \+ (\d+) × abs\(x\)", "inverse_sqrt_x_min": r"inverseSqrt for x in \[([\d.]+), ",
    "inverse_sqrt_x_max": r"inverseSqrt for x in \[0.0001, ([\d,]+)\]", "inverse_sqrt_ulp": r"limit (\d+) ULP(?! in)"}
METHOD_WORDS = {"FP64": "float64", "numpy.copyto in worker threads": "copyto_mt"}


@pytest.mark.parametrize("test_id", METHOD_TEXTS)
def test_the_method_params_match_the_matrix(test_id):
    row = next(row for row in MATRIX if row["id"] == test_id)
    wanted = {}
    for name, pattern in METHOD_TEXTS[test_id].items():
        found = re.findall(pattern, f"{row['metric']} {row['adapter']}")
        assert len(found) == 1, f"{name}: {found}"
        wanted[name] = METHOD_WORDS.get(found[0]) or float(found[0].replace(",", ""))
    if test_id == "GPU-01":
        wanted["exact_max_partial_sum"] = 2 ** wanted["exact_max_partial_sum"]
    if test_id == "GPU-03":
        wanted["exp_x_min"] *= -1       # the matrix prints a real minus sign
    assert TESTS[test_id]["method_params"] == wanted


def test_the_long_hold_uses_the_same_method_as_the_short_one():
    row = next(row for row in MATRIX if row["id"] == "VRAM-03")
    assert "Same buffers, windows and < 250 ms dispatches as VRAM-02" in row["metric"]
    assert TESTS["VRAM-03"]["method_params"] == TESTS["VRAM-02"]["method_params"]


def test_the_method_params_fit_the_code_and_each_other():
    cpu, gpu, vram = (TESTS[test_id]["method_params"] for test_id in ("CPU-04", "GPU-01", "VRAM-02"))
    assert 2 * 8 * cpu["n_long"] <= cpu["l1_max_kib"] * 1024        # int64 in and out
    assert (gpu["exact_max_partial_sum"], gpu["freivalds_rounds"]) == (faults.EXACT_LIMIT, faults.CHECKS)
    assert vram["aim_dispatch_ms"] < vram["max_dispatch_ms"] and vram["max_window_mib"] <= vram["slab_mib"]


def test_the_counts_of_section_1():
    counts = {name: Counter(test["platforms"][name] for test in TESTS.values()) for name in extract_spec.PLATFORMS}
    assert counts["linux"] == {"RUN": 70, "RUN:LIMITED": 1}
    assert counts["windows"] == {"RUN": 67, "RUN:LIMITED": 3, "NOT_CHECKED:NO_SENSOR": 1}
    assert counts["macos"] == {"RUN": 48, "RUN:LIMITED": 14, "N/A:NO_LINK": 5, "NOT_CHECKED:NO_SENSOR": 2,
                               "NOT_CHECKED:PRIVILEGE": 1, "N/A:NO_PINNING": 1}
    assert counts["android"] == {
        "RUN": 22, "RUN:LIMITED": 17, "NOT_CHECKED:NO_ADAPTER": 12, "NOT_CHECKED:SANDBOX": 6, "N/A:UNIFIED_MEMORY": 5,
        "N/A:NO_LINK": 5, "N/A:NO_FAN": 1, "NOT_CHECKED:WEAR": 1, "NOT_CHECKED:LOW_MEMORY": 1,
        "NOT_CHECKED:UNATTENDED": 1}
    assert counts["web"] == {None: 65, "RUN:LIMITED": 6}


def test_the_counts_of_section_4():
    wanted = {row[0].strip("`"): int(row[3]) for row in extract_spec.table("## 4.")}
    assert wanted == {"BITFLIP": 21, "STALL": 17, "CORRUPT": 9, "READING": 24}
    assert Counter(test["plant"]["fault_class"] for test in TESTS.values()) == wanted


def test_the_reason_codes_of_section_6():
    wanted = {row[0].strip("`"): {"part_exists": row[2] == "yes", "meaning": row[1]}
              for row in extract_spec.table("## 6.")}
    assert installed()["reason_codes"] == wanted
    assert list(wanted) == schema("report")["$defs"]["reason_code"]["enum"]


def test_which_fail_blocks_the_ai_setup():
    repairable = {"SSD-02", "NIC-01", "NIC-02", "NIC-05", "SYS-01"}
    for test in TESTS.values():
        can_fail = any(mark["status"] == "FAIL" for mark in test["marks"])
        assert test["blocks_ai"] == (can_fail and test["id"] not in repairable), test["id"]


def test_the_suspects_and_the_ten_machines():
    def ids(*names):
        return {test_id for test_id in TESTS if test_id in names or test_id.split("-")[0] in names}
    wanted = {
        "thermal": ids("CPU-04", "COOL-01", "COOL-02", "COOL-03", "COOL-04", "COOL-05"),
        "driver": ids("GPU-05", "VRAM-05", "SYS", "NIC-05", "AI-01", "AI-02", "AI-03", "AI-04", "AI-06"),
        "load": ids("PWR-01", "PWR-02", "RAM-05", "VRAM-01", "AI-05", "AI-07", "TRAIN-02", "TRAIN-05", "MIX-02"),
        "unknown": ids("NIC-01", "NIC-02", "NIC-03", "NIC-04", "TRAIN-03", "MIX-04"),
    }
    wanted["hardware"] = set(TESTS) - set().union(*wanted.values())
    for suspect, members in wanted.items():
        assert {test_id for test_id in TESTS if TESTS[test_id]["suspect"] == suspect} == members
    assert {test_id: test["needs_machines"] for test_id, test in TESTS.items() if test["needs_machines"]} == {
        "GPU-05": 10, "AI-02": 10, "AI-03": 10}
    assert set(installed()["confirmed_machines"].values()) == {0}


def test_the_levels_of_section_2():
    rows = {row[0]: row for row in extract_spec.table("## 2.")}
    catalog = installed()
    smoke = ids_for_level(catalog, "L1_SMOKE")
    assert len(smoke) == 14
    assert smoke == rows["L1 Smoke"][2].split(": ")[1].split(", ")
    without = ids_for_level(catalog, "L1_SMOKE", graphics=False)
    assert {old: new for old, new in zip(smoke, without, strict=True) if old != new} == {
        "GPU-01": "CPU-02", "VRAM-01": "RAM-05", "VRAM-02": "RAM-01", "VRAM-04": "RAM-04"}
    soak = ids_for_level(catalog, "L3_SOAK")
    assert len(soak) == 67 and not {"SSD-06", "PWR-05", "SYS-05", "MIX-05"} & set(soak)
    assert ids_for_level(catalog, "L4_BURN_IN") == ["MIX-05"]
    assert set(ids_for_level(catalog, "PULSE")) == {"SYS-01", "SYS-06", "AI-02", "AI-01"}
    assert len(ids_for_level(catalog, "L2_PART", part="Cooling")) == 6
    with pytest.raises(ValueError, match="unknown part"):
        ids_for_level(catalog, "L2_PART", part="Kitchen")


def test_every_ratio_names_its_raw_inputs():
    """A new ratio in a mark without its raw values turns this red."""
    raw_inputs = installed()["raw_inputs"]
    metrics = [metric for test in TESTS.values() for key, values in test["plant"].items() if key.endswith("metrics")
               for metric in values]
    ratios = {metric["name"] for metric in metrics if metric["unit"] == "ratio"} - {"mem_slope_r2"}     # a fit
    assert set(raw_inputs) == ratios | {"headroom_gb", "wrong_products"}
    assert raw_inputs["headroom_gb"] == ["free_gb", "needed_gb"]
    assert raw_inputs["bandwidth_ratio"] == ["measured_gb_s", "rated_gb_s"]
    assert set().union(*raw_inputs.values()) <= metric_names(installed())       # or the recorder would drop them


def test_a_missing_raw_input_is_named():
    line = {"phase": "real", "metrics": [{"name": "headroom_gb", "value": -1}, {"name": "free_gb", "value": 5}]}
    assert missing_raw_inputs(installed(), line) == ["needed_gb"]
    line["metrics"].append({"name": "needed_gb", "value": None})        # an empty value is a missing one
    assert missing_raw_inputs(installed(), line) == ["needed_gb"]
    line["metrics"][-1]["value"] = 6
    assert missing_raw_inputs(installed(), line) == []
    assert missing_raw_inputs(installed(), {"phase": "plant", "metrics": line["metrics"][:1]}) == []


def test_how_often_the_loop_asks(catalog):
    """10 Hz for the short levels, 1 Hz for the long ones, so that a night fits into a bundle."""
    assert {level: loop_hz_for(catalog, level) for level in catalog["levels"]} == {
        "L1_SMOKE": 10, "L2_PART": 10, "PULSE": 10, "L3_SOAK": 1, "L4_BURN_IN": 1}
    del catalog["levels"]["L3_SOAK"]["loop_hz"]
    assert loop_hz_for(catalog, "L3_SOAK") == 10        # a catalog from an older bundle has no such number


def test_the_limits_of_the_watchdog():
    assert installed()["watchdog"] == {
        "temp_hold_s": 5, "temp_shutdown_margin_c": 2, "battery_min_pct": 50,
        "battery_phone_quick_min_pct": 20,
        "memory_free_min_gb": 1, "memory_free_min_share": 0.05,
        "drive_light_least_gb": 2, "drive_light_share": 0.05, "drive_light_most_gb": 10,
        "drive_heavy_least_gb": 8, "drive_heavy_share": 0.10, "drive_heavy_most_gb": 20,
        "drive_phone_least_gb": 2, "drive_files_min": 1000, "max_silence_s": 3}
    heavy = {name for name, level in installed()["levels"].items() if level.get("drive_floor") == "heavy"}
    assert heavy == {"L3_SOAK", "L4_BURN_IN"}


def test_a_bundle_from_before_the_new_drive_limits_can_still_be_read():
    text = installed_bytes().decode("utf-8")
    newest = next(line for line in text.splitlines(True) if "battery_phone_quick_min_pct" in line)
    text = text.replace(newest, "")
    assert "battery_phone_quick_min_pct" not in read_catalog(text.encode())["watchdog"]        # registry 6
    last = text.replace(next(line for line in text.splitlines(True) if "drive_phone_least_gb" in line), "")
    assert "drive_phone_least_gb" not in read_catalog(last.encode())["watchdog"]       # registry 4
    begin, end = text.index("  temp_shutdown_margin_c"), text.index("  battery_min_pct")
    text = text[:begin] + text[end:]
    begin, end = text.index("  # Room that this user"), text.index("  max_silence_s")
    old = text[:begin] + "  drive_free_min_gb: 20\n  drive_free_min_share: 0.15\n" + text[end:]
    assert read_catalog(old.encode())["watchdog"]["drive_free_min_gb"] == 20


def test_the_four_fault_classes_and_the_metric_names():
    assert tuple(fault["class"] for fault in installed()["detector"]) == FAULT_CLASSES
    assert {"mismatches", "clean_wrong_products", "core_id", "jitter_ms"} <= metric_names(installed())


@pytest.mark.parametrize("old, new", [
    ("op: \">=\"", "op: \"=>\""),
    ("status: FAIL", "status: MAYBE"),
    ("value: 15}", "value: .nan}"),
    ("value: 15}", "value: '15'}"),
    ("metric: margin_c", "metric: __class__"),
    ("id: COOL-03", "id: COOL-02"),
    ("id: COOL-03", "id: COOL-08"),
    ("expect: FAIL", "expect: OK"),
    ("suspect: thermal", "suspect: ghost"),
    ("max_silence_s: 3", "max_silence_s: 0"),
    ("max_silence_s: 3", "patience_s: 3"),
    ("method_params: {l1", "method_parms: {l1"),
    ("l1_max_kib: 16", "l1_max_kib: [16]"),
    ("l1_max_kib: 16", "__class__: 16"),
    ("method_params: {l1_max_kib: 16, n_short: 256, n_long: 1024}", "method_params: {}"),
    ("capacity_ratio: [full_charge_wh, design_wh]", "capacity_ratio: []"),
    ("[full_charge_wh, design_wh]", "[full_charge_wh, 7]"),
    ("loop_hz: 10", "loop_hz: 11"),
    ("loop_hz: 1,", "loop_hz: 0,"),
    ('"RUN:LIMITED"', '"RUN:SOMEHOW"'),
    ("  limited_marks:", "  limited_rules:"),
    ("    limited_metrics:", "    limited_values:"),
    ("limited_without: rise_c", "limited_without: moon_phase"),
    ("limited_expect: NOTE", "limited_expect: FINE"),
    ("  help_code: KO-PWR-02", "  limited_without: charge_change_pct\n  help_code: KO-PWR-02"),
    ("  first_day_marks:", "  second_day_marks:"),
    ("unconfirmed: NO_BASELINE", "unconfirmed: NO_IDEA"),
    ("needs_machines: 10\n  help_code: KO-AI-03", "needs_machines: 0\n  help_code: KO-AI-03"),
    ("N/A:NO_LINK", "NOT_CHECKED:NO_LINK"),
    ("GPU-05: 0, ", ""),
    ("blocks_ai: true", "blocks_ai: maybe"),
    ("class: STALL", "class: BITFLIP"),
    ('registry_version: "8"', 'registry_version: "8"\nregistry_version: "9"'),
    ('registry_version: "8"', "registry_version: !!python/object/apply:os.getcwd []"),
    ('registry_version: "8"', "registry_version: &a [1]\nother: *a"),
    ("\ntests:\n", "\nother:\n"),
    ('  human_name: "Power source & performance mode"\n', ""),
    ("  plain_what: ", "  plain_why: "),
    ('human_name: "Power source & performance mode"', f'human_name: "{49 * "x"}"'),
])
def test_a_broken_catalog_is_refused(old, new):
    text = installed_bytes().decode("utf-8")
    assert old in text
    with pytest.raises(CatalogError):
        read_catalog(text.replace(old, new, 1).encode("utf-8"))


# Words that nobody has to know. "AI" and "PCIe" stay, because people see them on boxes and in shops.
JARGON = re.compile(r"\b(gemm|temp|sha|hash|ulp|kl|kv|ttft|p99|aer|ecc|swap|throttl\w*|nan|xid|dma|determinism|"
                    r"bandwidth|latency|baseline|quantiz\w*|tokens?|inference|kernel|staging|offload\w*|regress\w*|soak|smoke|vram|"
                    r"fp16|bf16|llm|gpu|cpu|nic|jitter|replay\w*|gradient\w*|loopback|listener\w*)\b", re.IGNORECASE)


def test_every_test_has_a_name_that_explains_itself():
    tests = installed()["tests"]
    names = [test["human_name"] for test in tests]
    assert len(names) == 71 and len({name.lower() for name in names}) == 71
    for test in tests:
        name, what = test["human_name"], test["plain_what"]
        assert 8 <= len(name) <= 48 and name == name.strip() and name[0].isupper() and " " in name, test["id"]
        assert not JARGON.search(name) and not JARGON.search(what), test["id"]
        assert test["id"] not in name and "_" not in name, test["id"]
        assert 20 <= len(what) <= 100 and what[-1] in ".?" and what != name, test["id"]


def test_the_names_that_were_agreed_on():
    names = {test["id"]: test["human_name"] for test in installed()["tests"]}
    assert names["COOL-03"] == "Heat & emergency speed-limit check"
    assert names["GPU-01"] == "Graphics math accuracy (silent error check)"
    assert names["AI-07"] == "Multi-user AI speed (4 chats at once)"


def test_an_older_catalog_has_no_such_names_and_still_reads():
    text = re.sub(r"(?m)^  (human_name|plain_what): .*\n", "", installed_bytes().decode("utf-8"))
    with pytest.raises(CatalogError):
        read_catalog(text.encode("utf-8"))
    old = read_catalog(text.replace('registry_version: "8"', 'registry_version: "5"').encode("utf-8"))
    assert human_name(old["tests"][0]) == "Power source & performance mode"      # it gets the name of today
    assert human_name({"id": "OLD-99", "name": "Gone since"}) == "Gone since" and human_name("OLD-99") == "OLD-99"


@pytest.mark.parametrize("data", [b"", b"[]", b"\xff", b"a: [", b"[" * 100_000, b"x" * 2_000_001, b"? [a]\n: 1"])
def test_nonsense_is_not_a_catalog(data):
    with pytest.raises(CatalogError):
        read_catalog(data)


def test_plain_yaml_reads_the_same_values():
    assert yaml.safe_load(installed_bytes()) == installed()
