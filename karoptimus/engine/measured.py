"""A finished report as measurements in the shape of contracts/types.py, one for each of its checks.

It judges nothing: each status is the one of the report. It only says where a value comes from, and why one is missing.
"""

from karoptimus.contracts import ocptv_codec
from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict
from karoptimus.engine import reference
from karoptimus.engine.judge import kind
from karoptimus.probe import judge, physics
from karoptimus.probe.drivers.android_adpf import Heat, note
from karoptimus.registry.load import human_name, installed

SUBSYSTEM = {"CPU": "cpu", "GPU": "gpu", "VRAM": "memory", "RAM": "memory", "PCIE": "gpu", "SSD": "storage",
             "COOL": "cooling", "PWR": "power", "NIC": "network", "AI": "ai", "TRAIN": "ai", "SYS": "system",
             "MIX": "system"}
VERDICT = {"OK": Verdict.PASS, "NOTE": Verdict.NOTE, "FAIL": Verdict.FAIL}
SCOPED = ("VRAM", "GPU", "PCIE")
BASELINES = ("rated_gb_s", "baseline_ref_gb_s", "baseline_ref_ms", "baseline_ref", "forecast_tok_s")


def _system(report: dict) -> str:
    named = next((test["adapter"] for test in report["tests"] if test.get("adapter")), "")
    return named or "unknown"


def _source(report: dict, test: dict, reading: bool) -> tuple[Provenance, str]:
    system, part = _system(report), test["id"].split("-")[0]
    if not reading:
        return Provenance.EMPIRICAL_SOAK, f"{system}.{'wgpu' if part in SCOPED else 'measured'}"
    if part in SCOPED and report["machine"].get("gpus"):
        return Provenance.SILICON_REGISTER, "nvml"
    if system == "linux":
        return Provenance.SILICON_REGISTER, "linux.sysfs"
    return Provenance.OS_ABSTRACTED, "android.PowerManager.ADPF" if (system, part) == ("android", "COOL") else system


def _number(test: dict) -> dict | None:
    """The value that the marks look at first, or the first number of all."""
    return next((metric for metric in test["metrics"] if kind(metric["value"]) in ("number", "bool")
                 and not isinstance(metric["value"], str)), None)


def _label(test_id: str, metric: dict) -> str:
    """What the number counts stands beside the name, or 3 °C below the limit would read as a heat of 3 °C."""
    told, counts = human_name(test_id), reference.words(metric["name"])
    return told if counts in told.lower() else f"{told}, {counts}"


def _why(code: str, meanings: dict, test: dict) -> EngineeringNote:
    meaning = meanings.get(code, {}).get("meaning", code)
    told = f"{human_name(test['id'])}: {meaning}."
    if speed := reference.first_speed(test):
        told = f"Measured {speed}. A later check can compare with it."
    return EngineeringNote(told, f"{code}. {test.get('coverage') or meaning}", "The other checks of this part")


def _android_heat(test: dict) -> list[Measurement]:
    """No degrees on a phone. What the forecast, the state and the soak say stands beside that, and is never hidden."""
    seen = {metric["name"]: metric["value"] for metric in test["metrics"]}
    heat = Heat(seen.get("thermal_headroom_peak"), seen.get("thermal_status"), seen.get("speed_kept"))
    told = note(heat, seen.get("soak_s") or 0)
    made = [Measurement("COOL-03", "cooling", "Temperature", None, "°C", Verdict.UNAVAILABLE, Provenance.UNAVAILABLE,
                        "android.PowerManager.ADPF", engineering_note=told)]
    if heat.lied:
        made.append(Measurement("COOL-03", "cooling", "Thermal status", None, "state", Verdict.UNAVAILABLE,
                                Provenance.OEM_UNTRUSTED, "android.PowerManager.getCurrentThermalStatus",
                                engineering_note=told))
    if test["status"] in VERDICT and (brake := seen.get("any_brake")) is not None:
        soaked = heat.kept is not None
        made.append(Measurement(
            "COOL-03", "cooling", "Speed kept under load" if soaked else "Slowed itself down",
            100 * heat.kept if soaked else float(brake), "%" if soaked else "bool", VERDICT[test["status"]],
            Provenance.EMPIRICAL_SOAK if soaked else Provenance.OS_ABSTRACTED, "android.PowerManager.ADPF",
            100.0 if soaked else None, physics.OWN_PEAK if soaked else ""))
    return made


def of_report(report: dict, catalog: dict | None = None) -> list[Measurement]:
    catalog = catalog or installed()
    rules, found = {test["id"]: test for test in catalog["tests"]}, []
    calm = bool(reference.banner(report)[1])
    for test in report["tests"]:
        if not test.get("applicable", True):
            continue
        name, part = test["id"], SUBSYSTEM[test["id"].split("-")[0]]
        if name == "COOL-03" and _system(report) == "android":
            found += _android_heat(test)
            continue
        number, seen = _number(test), {metric["name"]: metric["value"] for metric in test["metrics"]}
        if test["status"] not in VERDICT or number is None:
            found.append(Measurement(name, part, human_name(name), None, "", Verdict.UNAVAILABLE,
                                     Provenance.UNAVAILABLE, _system(report), engineering_note=_why(
                                         test.get("reason_code") or "NO_SENSOR", catalog["reason_codes"], test)))
            continue
        reading = rules.get(name, {}).get("plant", {}).get("fault_class") == "READING"
        provenance, driver = _source(report, test, reading)
        shown = next((metric for metric in test["metrics"] if metric["name"] in ("measured_gb_s", "tok_s", "margin_c")
                      and kind(metric["value"]) == "number" and not isinstance(metric["value"], str)), number)
        base = next((seen[known] for known in BASELINES if isinstance(seen.get(known), int | float)), None)
        source = "" if base is None else "own_best_run" if "rated_gb_s" not in seen else \
            physics.REGISTER if physics.SAID[physics.REGISTER] in (test.get("coverage") or "") else physics.SPECS
        found.append(Measurement(
            name, part, _label(name, shown), float(shown["value"]),
            {"C": "°C"}.get(shown.get("unit"), shown.get("unit") or ""), VERDICT[test["status"]], provenance, driver,
            base, source,
            benign_laptop_turbo=calm and name == "COOL-03" and report["machine"].get("form_factor") == "laptop"))
    return found


def as_ocptv(report: dict, catalog: dict | None = None, platform: tuple[str, ...] = ()) -> bytes:
    run = report["run"]
    return ocptv_codec.write(of_report(report, catalog), machine_id=report["machine"]["id"],
                             version=run["app_version"], command=f"karo check {run['level']}",
                             timestamp=run["started_utc"], platform=platform)


def summary(report: dict, catalog: dict | None = None) -> bytes:
    """summary.json of a report, worked out from its OCPTV lines and from nothing else."""
    return judge.evaluate(as_ocptv(report, catalog))
