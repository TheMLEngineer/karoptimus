"""The live run: planted faults first, then test after test, then the verdict and a bundle that replays.

The runner knows no hardware. It gives each test its telemetry and its watchdog, writes down what the machine brings
back, and lets the judge decide.
"""

import contextlib
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from karoptimus.adapters.base import Found, Measurement, NotChecked, RealMachine, Stopped
from karoptimus.engine import bundle, faults, gpu_lease, pulse
from karoptimus.engine.history import History
from karoptimus.engine.judge import judge, judge_test
from karoptimus.engine.recorder import Recorder, read_run
from karoptimus.engine.telemetry import Sidecar
from karoptimus.engine.watchdog import Watchdog, drive_tier
from karoptimus.karo import egress
from karoptimus.registry import load as registry
from karoptimus.registry.models import installed_models_bytes
from karoptimus.runtime import cancel

HEAVY_WRITES = ("SSD-06",)              # they write many gigabytes, so they wait for an explicit yes at every level
MATCHED = ("L1_SMOKE", "L3_SOAK")       # the levels that measure everything a forecast needs
PULSE_WORK_S = pulse.BUDGET_S - 3      # the rest is for closing, judging and packing


class RawValueMissing(RuntimeError):
    """A test gave a ratio without the values behind it. Nobody could check it, so it's our own error."""


@dataclass
class Run:
    """What the tests of one run share."""
    catalog: dict
    level: str
    sidecar: Sidecar
    watchdog: Watchdog
    history: History
    model: Path | None = None
    download: bool = False
    offline: bool = False       # not one packet may leave this machine
    name_programs: bool = True  # VRAM-01 and RAM-05 name who holds memory
    writes_allowed: bool = True
    heavy_writes: bool = False  # the person said yes to the gigabytes of HEAVY_WRITES
    say: Callable[[str], None] = lambda text: None      # for a person who has to do something by hand
    values: dict[str, float] = field(default_factory=dict)      # for the history, if the run is clean
    seen: dict[str, dict] = field(default_factory=dict)         # test: its real metrics by name
    facts: dict = field(default_factory=dict)                   # for Pulse: what isn't a number, such as the chip
    until: float | None = None                                  # time.monotonic() when a short run has to be over

    def go_on(self) -> None:
        """Every test asks this at least ten times a second. It raises when the test or the run has to end."""
        self.look()
        if self.until is not None and time.monotonic() > self.until:
            raise NotChecked("USER_SKIPPED", f"the {pulse.BUDGET_S:.0f} s of Pulse were over")

    def look(self) -> None:
        cancel.check()
        self.sidecar.check()
        if self.watchdog.look():
            raise Stopped(self.watchdog.reason)

    def params(self, test_id: str) -> dict:
        return next(test for test in self.catalog["tests"] if test["id"] == test_id)["method_params"]


class Live:
    """For somebody who looks on while a run goes, such as a window. It only gets told. It must be quick, because the
    readings come from the thread that also feeds the watchdog. This one does nothing."""

    def machine(self, facts: dict) -> None: ...
    def detector(self, caught: int, of: int) -> None: ...
    def test(self, test_id: str, name: str, place: int, of: int) -> None: ...
    def measured(self, test_id: str, metrics: list[dict]) -> None: ...
    def look(self, device: str, values: dict) -> None: ...


@dataclass(frozen=True)
class Finished:
    data: bytes             # the bundle
    replay: bundle.Replay   # already judged a second time from the bundle alone


def run(machine: RealMachine, level: str, *arguments, offline: bool = False, **more) -> Finished:
    with egress.no_network() if offline else contextlib.nullcontext():
        return _run(machine, level, *arguments, offline=offline, **more)


def _run(machine: RealMachine, level: str, part: str | None = None, only: list[str] | None = None,
         strict: bool = False, model: Path | None = None, download: bool = False, history: History | None = None,
         say: Callable[[str], None] = lambda text: None, page: bool = False,
         plant_all: Callable[[], list[faults.PlantedFault]] = faults.plant_all, live: "Live | None" = None,
         offline: bool = False, name_programs: bool = True, front_end: str = "cli",
         heavy_writes: bool = False) -> Finished:
    live = live or Live()
    gpu_lease.evict(say)        # a language model on the card would falsify every test of it
    begun = time.monotonic()
    catalog, history = registry.installed(), history or History()
    test_ids = machine.order(only or registry.ids_for_level(catalog, level, part, machine.has_graphics(),
                                                                machine.platform))
    period_s = 1 / registry.loop_hz_for(catalog, level)
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as name:
        folder = Path(name)
        with Recorder(folder, str(uuid.uuid4()), registry.metric_names(catalog)) as recorder:
            recorder.begin()
            history.mark("")
            say("Planting the four faults")
            planted = plant_all()
            faults.record(recorder, planted)
            proof = judge(catalog, [fault.line() for fault in planted], [])["detector_proof"]
            live.detector(sum(fault["caught"] for fault in proof), len(proof))
            versions = machine.versions()
            if all(fault["caught"] for fault in proof):
                tier = drive_tier(machine.platform, catalog["levels"][level].get("drive_floor", "light"))
                watchdog = Watchdog(catalog["watchdog"], drive_tier=tier,
                                    quick_phone=machine.platform == "android" and level == "L1_SMOKE")
                with Sidecar(recorder, watchdog, machine.sources(), period_s, show=live.look) as sidecar:
                    shared = Run(catalog, level, sidecar, watchdog, history, model, download, offline, name_programs,
                                 say=say, heavy_writes=heavy_writes,
                                 until=begun + PULSE_WORK_S if level == pulse.PULSE else None)
                    machine.attach(shared)
                    live.machine({**machine.describe(), "limits": machine.limits()})
                    _all_tests(machine, shared, recorder, test_ids, say, live)
            else:       # a detector that sleeps must not judge anything
                shared = None
                for test_id in test_ids:
                    recorder.measure("real", test_id, [], reason_code="PLANT_MISSED", adapter=machine.name)
            recorder.end()
            history.mark("", ended=True)
        before = pulse.known(history.runs, shared.facts.get("model"), versions,
                             shared.facts.get("temp0_answer")) if shared and level == pulse.PULSE else None
        data = bundle.build(folder, registry.installed_bytes(), {**machine.describe(), "id": history.machine_id},
                            level, front_end, strict=strict, before=before,
                            models=installed_models_bytes() if level in MATCHED else None, page=page,
                            abilities=getattr(machine, "abilities", dict)())
        started_utc = read_run(folder)[0][0]["t_utc"]
    replay = bundle.replay(data)
    if replay.difference is not None:
        raise RuntimeError(f"the fresh bundle doesn't replay: {replay.difference}")
    if shared:
        clean = replay.report["run"]["exit_code"] in (0, 1) and not any(
            test["status"] == "FAIL" for test in replay.report["tests"])
        if before:
            shared.facts |= {"drift": pulse.drift(replay.report["pulse_diff"]), "updated": bool(before["changed"])}
            if isinstance(speed := shared.seen.get("AI-01", {}).get("tok_s"), int | float):
                shared.values["pulse_tok_s"] = speed
        history.add(started_utc, clean, shared.values, versions, level, shared.facts)
    return Finished(data, replay)


def _all_tests(machine: RealMachine, shared: Run, recorder: Recorder, test_ids: list[str],
               say: Callable[[str], None], live: "Live") -> None:
    tests = {test["id"]: test for test in shared.catalog["tests"]}
    for place, test_id in enumerate(test_ids):
        name = registry.human_name(tests[test_id])
        say(f"{test_id:<9}{name}")
        live.test(test_id, name, place, len(test_ids))
        shared.watchdog.set_active(machine.loads(test_id))
        shared.sidecar.test_id = test_id
        shared.history.mark(test_id)
        recorder.begin(test_id)
        try:
            shared.look()
            _one_test(machine, shared, recorder, tests[test_id], live)
            shared.look()
        except Stopped:
            shared.watchdog.record_stop(recorder, _without_a_line(recorder, test_ids[place:]), running=test_id)
            return
        finally:
            shared.sidecar.test_id = None
            recorder.end(test_id)


def _without_a_line(recorder: Recorder, test_ids: list[str]) -> list[str]:
    """If the stop came right after a test had finished, its line stands and isn't written twice."""
    done = {line["test_id"] for line in read_run(recorder.folder)[1] if line["phase"] == "real"}
    return [test_id for test_id in test_ids if test_id not in done]


def _one_test(machine: RealMachine, shared: Run, recorder: Recorder, test: dict, live: "Live") -> None:
    test_id, cell = test["id"], test["platforms"][machine.platform] or "N/A:NO_ADAPTER"
    try:
        if not cell.startswith("RUN"):
            raise NotChecked(cell.split(":")[1])
        if test_id in HEAVY_WRITES and not shared.heavy_writes:
            raise NotChecked("USER_SKIPPED", f"it may write up to {test['method_params']['write_most_gb']} GB, so it "
                                             "runs only with --allow-heavy-write, or after a yes in the window")
        if test["plant"]["fault_class"] == "STALL" and machine.speed_must_wait():
            raise NotChecked("ON_BATTERY", machine.speed_waits)
        shared.go_on()
        begun = time.monotonic()
        found = machine.probe(test_id)
        # A test says how long it looked. It can't have looked longer than it ran, and several may share one look.
        found.real.seconds = min(found.real.seconds, round(time.monotonic() - begun, 1))
    except Stopped:
        raise
    except NotChecked as told:
        if told.detail:
            recorder.event("OTHER", test_id, told.detail)
        why = {"coverage": told.detail} if told.detail else {}      # the report says it in words, not only as a code
        recorder.measure("real", test_id, told.metrics, reason_code=told.reason_code, adapter=machine.name, **why)
        return
    except Exception as error:      # one broken test must not cost the others. It's written down and never an OK
        recorder.event("OTHER", test_id, f"the test broke off: {type(error).__name__}: {error}")
        recorder.measure("real", test_id, [], reason_code="NO_SENSOR", adapter=machine.name)
        return
    _write_down(machine, shared, recorder, test, found)
    live.measured(test_id, found.real.metrics)


def _write_down(machine: RealMachine, shared: Run, recorder: Recorder, test: dict, found: Found) -> None:
    def line(result: Measurement, phase: str) -> dict:
        return {"phase": phase, "metrics": result.metrics, **result.fields()}
    real = line(found.real, "real")
    if absent := registry.missing_raw_inputs(shared.catalog, real):
        raise RawValueMissing(f"{test['id']}: {', '.join(absent)}")
    recorder.measure("plant", test["id"], found.plant.metrics, test["plant"]["fault_class"], adapter=machine.name,
                     **found.plant.fields())
    recorder.measure("real", test["id"], found.real.metrics, adapter=machine.name, **found.real.fields())
    shared.seen[test["id"]] = {metric["name"]: metric["value"] for metric in found.real.metrics}
    if test["id"] == "SSD-01":      # nothing may be written to a drive that reports damage
        status, _ = judge_test(test, 0, line(found.plant, "plant"), real, False)
        shared.writes_allowed = status in ("OK", "NOTE")
