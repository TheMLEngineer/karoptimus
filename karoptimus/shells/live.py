"""`--live`: progress and readings as JSON lines on the error stream, for a window that started this command.

If the other side closes our input, the work ends the way Ctrl-C ends it: everything is closed, temporary files are
deleted, and nothing is judged. That also happens when the window itself dies.
"""

import copy
import json
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from typing import TextIO

from karoptimus.engine import reference
from karoptimus.engine.runner import Live
from karoptimus.registry.load import plain_what
from karoptimus.schemas.load import write_json

EVERY_S = 0.3       # readings and downloads. A person can't read faster


class Lines(Live):
    def __init__(self, stream: TextIO | None = None, clock=time.monotonic):
        self._stream, self._clock, self._lock = stream or sys.stderr, clock, threading.Lock()
        self._devices: dict[str, dict] = {}
        self._machine: dict = {}
        self._due = {"telemetry": 0.0, "download": 0.0}

    def _tell(self, kind: str, **more) -> None:
        with self._lock:
            print(write_json({"kind": kind, **more}), file=self._stream, flush=True)

    def _is_due(self, kind: str) -> bool:
        now = self._clock()
        if now < self._due[kind]:
            return False
        self._due[kind] = now + EVERY_S
        return True

    def say(self, text: str) -> None:
        self._tell("say", text=text)

    def machine(self, facts: dict) -> None:
        self._machine = facts
        self._tell("machine", facts=facts)

    def detector(self, caught: int, of: int) -> None:
        self._tell("detector", caught=caught, of=of)

    def test(self, test_id: str, name: str, place: int, of: int) -> None:
        self._tell("test", test_id=test_id, name=name, what=plain_what(test_id), place=place, of=of)

    def measured(self, test_id: str, metrics: list[dict]) -> None:
        """The values of a test that just ended, each with what is usual for this hardware. They aren't a verdict."""
        expected = reference.of_test(self._machine, {"id": test_id, "metrics": metrics})
        self._tell("measured", test_id=test_id, expected=expected,
                   values={metric["name"]: metric["value"] for metric in metrics})

    def look(self, device: str, values: dict) -> None:
        self._devices[device] = {**self._devices.get(device, {}), **values}
        if self._is_due("telemetry"):
            self._tell("telemetry", devices=self._devices, expected={
                device: told for device, values in self._devices.items()
                if (told := {sensor: line for sensor, value in values.items()
                             if (line := reference.describe_sensor(self._machine, device, sensor, value))})})

    def download(self, at: int, size: int) -> None:
        if self._is_due("download") or at >= size:
            self._tell("download", at=at, size=size)


class Inside(Lines):
    """For a window that can't start another program, as on Android. The command runs in one of its threads, and says
    the same as above without a stream in between."""

    def __init__(self, tell: Callable[[dict], None], clock=time.monotonic):
        super().__init__(None, clock)
        self._send, self.result = tell, None

    def _tell(self, kind: str, **more) -> None:
        self._send(copy.deepcopy({"kind": kind, **more}))

    def answer(self, document: dict) -> None:
        self.result = json.loads(write_json(document))


NOBODY_THERE = threading.Event()        # our input has ended


def end_with_input() -> None:
    """From now on, the end of our input is a Ctrl-C."""
    def wait() -> None:
        while os.read(sys.stdin.fileno(), 1):       # past Python's buffer: its lock would break the end of the program
            pass
        NOBODY_THERE.set()
        if hasattr(signal, "pthread_kill"):     # it has to reach the main thread, or a wait there would go on
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
        else:
            signal.raise_signal(signal.SIGINT)  # Windows wakes the main thread by itself
    signal.signal(signal.SIGINT, signal.default_int_handler)     # a shell starts programs behind `&` without it
    threading.Thread(target=wait, name="input", daemon=True).start()
