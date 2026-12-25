"""A machine that doesn't exist, for tests of the runner. Its values come from the demo's table."""

import time

from karoptimus.adapters.base import Measurement, NotChecked, Probe
from karoptimus.adapters.mock_replay import CLEAN, MACHINE, MockReplay
from karoptimus.engine.telemetry import Look, Source
from karoptimus.engine.watchdog import Reading
from karoptimus.registry.load import installed


class StandIn:
    name = "linux"

    def __init__(self, **changes):
        self.mock = MockReplay(installed())
        self.temp_c, self.waits, self.graphics, self.closed = 50.0, False, True, False
        self.actions: dict = {}         # test ID: a function that runs instead of the probe
        self.asked: list[str] = []
        self.__dict__.update(changes)

    def sources(self) -> list[Source]:
        return [Source("stand-in", "cpu", lambda: Look(
            {"temp_c": self.temp_c}, {}, Reading("cpu", temp_c=self.temp_c, temp_limit_c=100)))]

    def machine(self, machine_id: str) -> dict:
        return MACHINE | {"id": machine_id}

    def versions(self) -> dict[str, str]:
        return {"gpu driver": "1.0"}

    def has_graphics(self) -> bool:
        return self.graphics

    def speed_waits(self) -> bool:
        return self.waits

    def order(self, test_ids: list[str]) -> list[str]:
        return sorted(test_ids, key=lambda test_id: test_id != "SSD-01")

    def devices(self, test_id: str) -> set[str]:
        return set()

    def probe(self, test_id: str, context) -> Probe:
        self.asked.append(test_id)
        if test_id in self.actions:
            return self.actions[test_id](context)
        context.remember[test_id] = 1.0
        real = self.mock.measure(test_id)
        return Probe(self.mock.plant(test_id), Measurement(real.metrics, 1, "1 s", simulated=True))

    def close(self) -> None:
        self.closed = True


def refuse(reason_code: str, detail: str = "", metrics: list | None = None):
    def action(context):
        raise NotChecked(reason_code, detail, metrics)
    return action


def unnoticed(test_id: str):
    """A probe whose planted fault looks like a clean machine."""
    def action(context):
        values = [{"name": name, "value": value, "unit": "x"} for name, value in CLEAN[test_id].items()]
        return Probe(Measurement(values, 1, "1 s"), Measurement(values, 1, "1 s"))
    return action


def work_until_stopped(context):
    for _ in range(500):
        context.go_on()
        time.sleep(0.02)
    raise AssertionError("nobody stopped this test")
