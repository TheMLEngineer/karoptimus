"""Reads the catalog and refuses one that the judge could misread."""

import math
import re
from functools import cache, lru_cache
from importlib.resources import files

import yaml

STATUSES = ("FAIL", "NOTE")
OPERATORS = ("==", "!=", "<", "<=", ">", ">=")
FAULT_CLASSES = ("BITFLIP", "STALL", "CORRUPT", "READING")
SUSPECTS = ("hardware", "thermal", "driver", "load", "unknown")
PLATFORMS = ("linux", "windows", "macos", "android", "web")
LINES = ("synthetic_prefix", "detector_missed", "FAIL", "stopped", "nothing", "NOTE", "OK")
LIMITS_BEFORE = ("temp_hold_s", "battery_min_pct", "memory_free_min_gb", "memory_free_min_share",
          "drive_free_min_gb", "drive_free_min_share", "max_silence_s")     # bundles from before December 26, 2026
LIMITS_OF_COMPUTERS = (
    "temp_hold_s", "temp_shutdown_margin_c", "battery_min_pct", "memory_free_min_gb", "memory_free_min_share",
    "drive_light_least_gb", "drive_light_share", "drive_light_most_gb",
    "drive_heavy_least_gb", "drive_heavy_share", "drive_heavy_most_gb", "drive_files_min", "max_silence_s")
LIMITS_BEFORE_PHONES_ON_BATTERY = (*LIMITS_OF_COMPUTERS, "drive_phone_least_gb")      # registry 5 and 6
LIMITS = (*LIMITS_BEFORE_PHONES_ON_BATTERY, "battery_phone_quick_min_pct")
TEST_KEYS = {"id", "part", "name", "threshold_text", "platforms", "marks", "plant", "suspect", "blocks_ai",
             "needs_machines", "help_code"}
# Marks for a run with less evidence, and the values that the plant shows in that mode.
LIMITED_SETS = {"limited_marks": "limited_metrics", "baseline_marks": "baseline_metrics",
                "first_day_marks": "first_day_metrics"}
WORDS_FOR_PEOPLE = {"human_name": 48, "plain_what": 100}        # and how long they may be
WITHOUT_WORDS = ("1", "2", "3", "4", "5")       # catalogs of these versions, in older bundles, don't have them
OPTIONAL_KEYS = {"method_params", "unconfirmed", "limited_without", *WORDS_FOR_PEOPLE, *LIMITED_SETS}
TEST_ID = re.compile(r"(PWR|COOL|CPU|GPU|RAM|VRAM|SSD|PCIE|NIC|SYS|AI|TRAIN|MIX)-0[1-7]")
METRIC_NAME = re.compile(r"[a-z][a-z0-9_]{0,60}")
CELL = re.compile(r"RUN|RUN:LIMITED|(NOT_CHECKED|N/A):([A-Z_]+)")
MAX_BYTES = 2_000_000
MAX_LOOP_HZ = 10


class CatalogError(ValueError):
    """A catalog that is broken, incomplete or unsafe to read."""


class _Loader(yaml.SafeLoader):
    """The safe loader, minus aliases and double keys. An alias can blow a small file up to gigabytes."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise CatalogError("the catalog uses a YAML alias, which isn't allowed")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        if len({str(key) for key in keys}) != len(keys):
            raise CatalogError("the same key appears twice in one part of the catalog")
        return super().construct_mapping(node, deep=deep)


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise CatalogError(message)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and abs(value) < math.inf


def _check_marks(where: str, marks: object) -> None:
    _need(isinstance(marks, list) and len(marks) > 0, f"{where}: no marks")
    for mark in marks:
        _need(isinstance(mark, dict) and set(mark) == {"status", "all"}, f"{where}: a mark needs status and all")
        _need(mark["status"] in STATUSES, f"{where}: a mark can only be FAIL or NOTE, OK is what remains")
        _need(isinstance(mark["all"], list) and len(mark["all"]) > 0, f"{where}: a mark without a condition")
        for condition in mark["all"]:
            _need(isinstance(condition, dict) and set(condition) == {"metric", "op", "value"},
                  f"{where}: a condition needs metric, op and value")
            value, op = condition["value"], condition["op"]
            _need(bool(METRIC_NAME.fullmatch(str(condition["metric"]))), f"{where}: bad metric name")
            _need(op in OPERATORS, f"{where}: unknown operator {op!r}")
            _need(_is_number(value) or (isinstance(value, bool | str) and op in ("==", "!=")),
                  f"{where}: {op} can't be used with {value!r}")


def _check_test(test: object, codes: dict, named: bool) -> None:
    _need(isinstance(test, dict) and TEST_KEYS <= set(test) <= TEST_KEYS | OPTIONAL_KEYS,
          "a test has missing or unknown keys")
    where = str(test["id"])
    _need(bool(TEST_ID.fullmatch(where)), f"{where[:20]}: not a test ID")
    _need(all(isinstance(test[key], str) for key in ("part", "name", "threshold_text")), f"{where}: texts missing")
    for key, most in WORDS_FOR_PEOPLE.items():
        _need(key in test or not named, f"{where}: {key} is missing")
        _need(key not in test or (isinstance(test[key], str) and 0 < len(test[key]) <= most), f"{where}: {key}")
    _need(isinstance(test["platforms"], dict) and tuple(test["platforms"]) == PLATFORMS, f"{where}: platforms")
    for cell in test["platforms"].values():
        found = CELL.fullmatch(cell) if isinstance(cell, str) else None
        _need(cell is None or found is not None, f"{where}: unknown platform cell")
        if found and found[2]:
            _need(found[2] in codes, f"{where}: unknown reason code {found[2]}")
            _need(codes[found[2]]["part_exists"] == (found[1] == "NOT_CHECKED"), f"{where}: {cell} contradicts itself")
    _check_marks(where, test["marks"])
    plant = test["plant"]
    wanted = {"fault_class", "expect", "metrics"} | {LIMITED_SETS[name] for name in LIMITED_SETS if name in test}
    _need(isinstance(plant, dict) and set(plant) - {"marks", "limited_expect"} == wanted, f"{where}: plant")
    for name in LIMITED_SETS:
        if name in test:
            _check_marks(f"{where}, {name}", test[name])
    _need("limited_marks" in test or not {"limited_without", "limited_expect"} & (set(test) | set(plant)),
          f"{where}: there are no marks for less evidence")
    _need("limited_without" not in test or test["limited_without"] in {
        condition["metric"] for mark in test["marks"] for condition in mark["all"]}, f"{where}: limited_without")
    _need(plant.get("limited_expect", "NOTE") in STATUSES, f"{where}: limited_expect")
    if "marks" in plant:
        _check_marks(f"{where}, plant", plant["marks"])
    _need(plant["fault_class"] in FAULT_CLASSES and plant["expect"] in STATUSES, f"{where}: plant")
    _need(all(isinstance(plant[key], list) and all(
        isinstance(metric, dict) and set(metric) == {"name", "value", "unit"}
        and METRIC_NAME.fullmatch(str(metric["name"])) for metric in plant[key])
        for key in wanted if key.endswith("metrics")), f"{where}: plant metrics")
    params = test.get("method_params", {"none": 0})
    _need(isinstance(params, dict) and len(params) > 0 and all(
        METRIC_NAME.fullmatch(str(name)) and (_is_number(value) or isinstance(value, str | bool))
        for name, value in params.items()), f"{where}: method_params must be plain values")
    _need(test["suspect"] in SUSPECTS, f"{where}: unknown suspect")
    _need(isinstance(test["blocks_ai"], bool), f"{where}: blocks_ai must be true or false")
    _need(type(test["needs_machines"]) is int, f"{where}: needs_machines must be a whole number")
    _need("unconfirmed" not in test or (test["unconfirmed"] in codes and test["needs_machines"] > 0),
          f"{where}: unconfirmed needs a known reason code and a number of machines")
    _need(test["help_code"] == f"KO-{where}", f"{where}: help code")


def _check_catalog(catalog: object) -> None:
    _need(isinstance(catalog, dict), "the catalog is not a mapping")
    for key, kind in {"registry_version": str, "detector": list, "confirmed_machines": dict, "watchdog": dict,
                      "reason_codes": dict, "lines": dict, "levels": dict, "shown_metrics": list,
                      "tests": list}.items():
        _need(isinstance(catalog.get(key), kind), f"the catalog has no usable '{key}'")
    codes = catalog["reason_codes"]
    _need(all(isinstance(code, dict) and isinstance(code.get("part_exists"), bool) for code in codes.values()),
          "a reason code doesn't say whether the part exists")
    _need(all(isinstance(fault, dict) for fault in catalog["detector"]), "the detector section is broken")
    _need(tuple(fault.get("class") for fault in catalog["detector"]) == FAULT_CLASSES,
          "the detector needs its four fault classes, each once and in order")
    for fault in catalog["detector"]:
        _need(set(fault) == {"class", "injected_into", "simulated", "expect", "marks"}, "a detector fault is broken")
        _need(fault["expect"] in STATUSES, f"{fault['class']}: expect")
        _check_marks(fault["class"], fault["marks"])
    _need(set(catalog["watchdog"]) in (
        set(LIMITS), set(LIMITS_BEFORE_PHONES_ON_BATTERY), set(LIMITS_OF_COMPUTERS), set(LIMITS_BEFORE)),
          "the watchdog limits are incomplete")
    _need(all(_is_number(limit) and limit > 0 for limit in catalog["watchdog"].values()), "a watchdog limit is broken")
    _need(all(isinstance(catalog["lines"].get(name), str) for name in LINES), "a sentence is missing")
    raw_inputs = catalog.get("raw_inputs", {})
    _need(isinstance(raw_inputs, dict) and all(
        METRIC_NAME.fullmatch(str(name)) and isinstance(raw, list) and len(raw) > 0
        and all(METRIC_NAME.fullmatch(str(item)) for item in raw) for name, raw in raw_inputs.items()), "raw_inputs")
    for name, level in catalog["levels"].items():
        loop_hz = level.get("loop_hz", MAX_LOOP_HZ) if isinstance(level, dict) else None
        _need(_is_number(loop_hz) and 0 < loop_hz <= MAX_LOOP_HZ, f"{str(name)[:20]}: loop_hz")
    for test in catalog["tests"]:
        _check_test(test, codes, catalog["registry_version"] not in WITHOUT_WORDS)
    ids = [test["id"] for test in catalog["tests"]]
    _need(len(set(ids)) == len(ids) > 0, "a test ID appears twice, or there are no tests")
    for test in catalog["tests"]:
        _need(test["needs_machines"] == 0 or type(catalog["confirmed_machines"].get(test["id"])) is int,
              f"{test['id']}: confirmed_machines is missing")


@lru_cache(maxsize=8)
def read_catalog(data: bytes) -> dict:
    """Bytes in, checked catalog out. Also used on the catalog inside a stranger's bundle. The reports of one version
    all hold the same one, so it's read once for all of them. Shared, so callers must not change it."""
    _need(len(data) <= MAX_BYTES, "the catalog is too large")
    try:
        catalog = yaml.load(data.decode("utf-8"), Loader=_Loader)  # noqa: S506, built on the safe loader
        _check_catalog(catalog)
    except CatalogError:
        raise
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as error:
        raise CatalogError(f"the catalog can't be read: {str(error)[:200]}") from None
    return catalog


def installed_bytes() -> bytes:
    return files(__package__).joinpath("tests_catalog.yaml").read_bytes()


@cache
def installed() -> dict:
    """The catalog that ships with this version. Shared, so callers must not change it."""
    return read_catalog(installed_bytes())


def human_name(test: dict | str) -> str:
    """What a person reads first. A test of an older bundle gets the name it has today."""
    test_id = test if isinstance(test, str) else test["id"]
    own = {} if isinstance(test, str) else test
    return own.get("human_name") or _today().get(test_id, own).get("human_name") or own.get("name") or test_id


def plain_what(test: dict | str) -> str:
    """One line: what this test finds out."""
    test_id = test if isinstance(test, str) else test["id"]
    own = {} if isinstance(test, str) else test
    return own.get("plain_what") or _today().get(test_id, own).get("plain_what") or ""


@cache
def _today() -> dict[str, dict]:
    return {test["id"]: test for test in installed()["tests"]}


def metric_names(catalog: dict) -> set[str]:
    """Every name a measurement may use. The recorder drops all others."""
    names = set(catalog["shown_metrics"]).union(*catalog.get("raw_inputs", {}).values())
    for entry in [*catalog["detector"], *catalog["tests"]]:
        plant = entry.get("plant", {})
        sets = [entry["marks"], plant.get("marks", []), *(entry.get(name, []) for name in LIMITED_SETS)]
        names |= {condition["metric"] for marks in sets for mark in marks for condition in mark["all"]}
        names |= {metric["name"] for key, metrics in plant.items() if key.endswith("metrics") for metric in metrics}
    return names


def missing_raw_inputs(catalog: dict, line: dict) -> list[str]:
    """The raw values that a measured line should hold next to its derived ones, but doesn't.

    The judge doesn't need them. A person who wants to check a ratio does.
    """
    if line["phase"] != "real":
        return []       # the detector and the plants show made or changed values on purpose
    names = {metric["name"] for metric in line["metrics"] if metric["value"] is not None}
    wanted = {raw for name in names for raw in catalog.get("raw_inputs", {}).get(name, [])}
    return sorted(wanted - names)


def loop_hz_for(catalog: dict, level: str) -> float:
    """How often the loop asks the sensors at this level."""
    return catalog["levels"].get(level, {}).get("loop_hz", MAX_LOOP_HZ)


def ids_for_level(catalog: dict, level: str, part: str | None = None, graphics: bool = True,
                  platform: str = "") -> list[str]:
    """The test IDs of one level. Without graphics tests, the stand-ins take over. A phone gets a few on top, for what
    a computer tells in another way."""
    rule = catalog["levels"][level]
    ids = [test["id"] for test in catalog["tests"]]
    if rule.get("one_part"):
        chosen = [test["id"] for test in catalog["tests"] if test["part"] == part]
        if not chosen:
            raise ValueError(f"unknown part: {part}")
        return chosen
    if "all_except" in rule:
        return [test_id for test_id in ids if test_id not in rule["all_except"]]
    stand_ins = {} if graphics else rule.get("without_graphics", {})
    on_top = rule.get("on_phones", []) if platform == "android" else []
    return [stand_ins.get(test_id, test_id) for test_id in rule["tests"]] + on_top
