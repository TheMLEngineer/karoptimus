"""The runner: proves the detector, watches the machine, runs the tests of one level, and packs the result.

It knows no system. The adapter brings the sensors and one probe for each test. The runner decides the order of
events, writes everything down before anybody judges it, and stops when the watchdog says so.
"""

import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from karoptimus.adapters.base import Adapter, Context, NotChecked, Stopped
from karoptimus.engine import bundle, faults
from karoptimus.engine.history import History
from karoptimus.engine.judge import judge
from karoptimus.engine.recorder import Recorder
from karoptimus.engine.telemetry import TelemetrySidecar
from karoptimus.engine.watchdog import Watchdog
from karoptimus.registry import load as registry


@dataclass
class Finished:
    data: bytes         # the bundle
    result: bundle.Replay


def _verified(catalog: dict, planted: list[faults.PlantedFault]) -> bool:
    proof = judge(catalog, [fault.line() for fault in planted], [])["detector_proof"]
    return all(fault["caught"] for fault in proof)


def _one_test(recorder: Recorder, adapter: Adapter, context: Context, test: dict) -> None:
    """One test, plant first. Everything that can go wrong in it ends as a reason code, not as a crash."""
    test_id = test["id"]
    try:
        cell = test["platforms"].get(adapter.name) or "NOT_CHECKED:NO_ADAPTER"
        if ":" in cell and not cell.startswith("RUN"):
            raise NotChecked(cell.split(":")[1])
        if test["plant"]["fault_class"] == "STALL" and adapter.speed_waits():
            raise NotChecked("ON_BATTERY")
        context.go_on()
        probe = adapter.probe(test_id, context)
    except NotChecked as why:
        recorder.measure("real", test_id, why.metrics, adapter=adapter.name, reason_code=why.reason_code)
        if str(why) != why.reason_code:
            recorder.event("OTHER", test_id, detail=str(why))
        return
    context.done[test_id] = probe.real
    recorder.measure("plant", test_id, probe.plant.metrics, test["plant"]["fault_class"], adapter=adapter.name,
                     **probe.plant.fields())
    recorder.measure("real", test_id, probe.real.metrics, adapter=adapter.name, **probe.real.fields())


def _all_tests(recorder: Recorder, adapter: Adapter, context: Context, test_ids: list[str],
               say: Callable[[str], None]) -> None:
    tests = {test["id"]: test for test in context.catalog["tests"]}
    waiting = adapter.order(test_ids)
    if sorted(waiting) != sorted(test_ids):
        raise ValueError("the adapter's order leaves out a test or adds one")
    while waiting:
        test_id = waiting[0]
        say(f"{test_id}  {tests[test_id]['name']}")
        context.watchdog.set_active(adapter.devices(test_id))
        context.sidecar.test_id = test_id
        recorder.begin(test_id)
        try:
            _one_test(recorder, adapter, context, tests[test_id])
        except Stopped:
            context.watchdog.record_stop(recorder, waiting, test_id)
            return
        except Exception as error:
            # The test itself broke. Its name goes into the log, the other tests go on, and there is no verdict.
            recorder.event("OTHER", test_id, detail=f"the test broke off: {type(error).__name__}: {error}")
            recorder.measure("real", test_id, [], adapter=adapter.name, reason_code="NO_SENSOR")
            say(f"        broke off: {type(error).__name__}: {error}")
        finally:
            context.sidecar.test_id = None
        recorder.end(test_id)
        waiting.pop(0)
        if context.watchdog.look():
            context.watchdog.record_stop(recorder, waiting)
            return


def run(adapter: Adapter, level: str, part: str | None = None, strict: bool = False, model: Path | None = None,
        download: bool = False, history: History | None = None, say: Callable[[str], None] = lambda text: None,
        plant_all: Callable[[], list[faults.PlantedFault]] = faults.plant_all,
        only: list[str] | None = None) -> Finished:
    """One run, from the four planted faults to the packed bundle, which is replayed once before it's handed out.

    `only` picks single tests, for our own tests of the runner. The command line doesn't offer it.
    """
    catalog = registry.installed()
    history = history or History()
    test_ids = only or registry.ids_for_level(catalog, level, part, graphics=adapter.has_graphics())
    loop_hz = registry.loop_hz_for(catalog, level)
    remember: dict = {}
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
        with Recorder(Path(folder), str(uuid.uuid4()), registry.metric_names(catalog)) as recorder:
            recorder.begin()
            say("Planting the four faults")
            planted = plant_all()
            faults.record(recorder, planted)
            if _verified(catalog, planted):
                watchdog = Watchdog(catalog["watchdog"])
                with TelemetrySidecar(recorder, watchdog, adapter.sources(), loop_hz) as sidecar:
                    context = Context(catalog, sidecar, watchdog, history, model, download, remember=remember)
                    _all_tests(recorder, adapter, context, test_ids, say)
                if sidecar.error:
                    raise RuntimeError(f"the telemetry broke off: {sidecar.error}") from sidecar.error
            else:
                say("The detector missed a planted fault. No test runs.")
                for test_id in test_ids:        # named in the report, so that nobody takes silence for an OK
                    recorder.measure("real", test_id, [], adapter=adapter.name, reason_code="PLANT_MISSED")
            recorder.end()
        data = bundle.build(Path(folder), registry.installed_bytes(), adapter.machine(history.machine_id), level,
                            loop_hz=loop_hz, strict=strict)
    result = bundle.replay(data)
    if result.difference is not None:
        raise bundle.BundleError(f"our own bundle doesn't replay: {result.difference}")
    if result.report["run"]["exit_code"] in (0, 1) and result.verdict["verdict"]["status"] in ("OK", "NOTE"):
        history.add(result.report["run"]["started_utc"], adapter.versions(), remember)
    return Finished(data, result)
