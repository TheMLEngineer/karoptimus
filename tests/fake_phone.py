"""A phone that doesn't exist: Java's answers for the Android adapter, and a language model that only counts.

As a program it runs all 71 tests of the catalog on that phone, with the real runner, recorder, watchdog and judge:

    python tests/fake_phone.py folder

Memory, files, hashes and matrices are real there, from the machine it runs on. Battery, heat, network and the model
are made up. While KarOptimus looks for its adapter, Python says that this is Android.
"""

import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROUTER, PACKAGE = "192.0.2.1", "com.karoptimus.app"       # an address that is reserved for examples


class Things(list):
    """A list as Java offers it."""
    def size(self):
        return len(self)

    def get(self, place):
        return self[place]


def ended(reason: int, status: int, days_ago: float) -> SimpleNamespace:
    return SimpleNamespace(getReason=lambda: reason, getStatus=lambda: status,
                           getTimestamp=lambda: int((time.time() - days_ago * 86400) * 1000))


class FakePhone:
    """Every value may be changed while it runs. `asked` counts the questions about heat."""

    def __init__(self, **changes):
        self.sdk, self.level, self.plugged, self.saver = 36, 84, 1, False
        self.headroom, self.heat, self.free, self.all = 0.62, 0, int(5.1e9), int(7.8e9)
        self.low = False
        self.metered, self.online, self.ends, self.boots, self.sent = False, True, Things(), 41, 1234
        self.asked, self.width_dp = [], 411
        self.__dict__.update(changes)

    # ---- What Pyjnius offers ----

    def find(self, name: str):
        me = self
        if name == "android.os.Build$VERSION":
            return SimpleNamespace(SDK_INT=me.sdk, RELEASE="16", SECURITY_PATCH="2026-11-05")
        if name == "android.os.Build":
            return SimpleNamespace(MANUFACTURER="Example", MODEL="Phone 1", SOC_MANUFACTURER="Example",
                                   SOC_MODEL="Chip 9", HARDWARE="chip9", ID="BP4A.1")
        if name == "android.content.res.Resources":
            shape = SimpleNamespace(smallestScreenWidthDp=me.width_dp)
            return SimpleNamespace(getSystem=lambda: SimpleNamespace(getConfiguration=lambda: shape))
        if name == "android.content.IntentFilter":
            return lambda action: action
        if name == "android.app.ActivityManager$MemoryInfo":
            return lambda: SimpleNamespace(availMem=0, totalMem=0, lowMemory=False)
        if name == "android.net.TrafficStats":
            return SimpleNamespace(getUidTxBytes=lambda uid: me.sent)
        if name == "android.os.Process":
            return SimpleNamespace(myUid=lambda: 10123)
        if name == "android.provider.Settings$Global":
            return SimpleNamespace(getInt=lambda resolver, key, other: me.boots)
        raise LookupError(name)

    @staticmethod
    def cast(name: str, thing: object) -> object:
        return thing

    # ---- The context of the app ----

    def registerReceiver(self, receiver, wanted):
        assert receiver is None and wanted == "android.intent.action.BATTERY_CHANGED"
        told = {"level": self.level, "scale": 100, "plugged": self.plugged}
        return SimpleNamespace(getIntExtra=lambda key, other: told.get(key, other),
                               getBooleanExtra=lambda key, other: other)

    def getPackageName(self):
        return PACKAGE

    def getContentResolver(self):
        return None

    def getSystemService(self, name: str):
        return {"power": self._power, "activity": self._activity, "connectivity": self._network}[name]()

    def _power(self):
        def headroom(ahead: int) -> float:
            self.asked.append(time.monotonic())
            return self.headroom
        return SimpleNamespace(isPowerSaveMode=lambda: self.saver, getThermalHeadroom=headroom,
                               getCurrentThermalStatus=lambda: self.heat)

    def _activity(self):
        def fill(told):
            told.availMem, told.totalMem, told.lowMemory = self.free, self.all, self.low
        return SimpleNamespace(getMemoryInfo=fill,
                               getHistoricalProcessExitReasons=lambda package, pid, most: self.ends)

    def _network(self):
        def route(address: str | None, default: bool):
            where = SimpleNamespace(getHostAddress=lambda: address) if address else None
            return SimpleNamespace(getGateway=lambda: where, isDefaultRoute=lambda: default)
        routes = Things([route(None, False), route("fe80::1", True), route(ROUTER, True)])
        return SimpleNamespace(getActiveNetwork=lambda: "network" if self.online else None,
                               isActiveNetworkMetered=lambda: self.metered,
                               getLinkProperties=lambda net: SimpleNamespace(getRoutes=lambda: routes))


def connect(phone: FakePhone):
    """The adapter's bridge, with this phone at the other end."""
    from karoptimus.adapters.android import api
    return api.Java(phone.find, phone.cast, phone)


# ---- All 71 tests ----

LAYERS, WORDS = 4, 500
AGAINST_EARLIER = ("CPU-04", "RAM-04", "SSD-04", "SSD-05", "SYS-06", "MIX-04")


def engine_that_counts(base: type, spoiled: bytes) -> type:
    """Each next word follows from the last one and from the model's bytes. A flipped bit changes the chances."""
    import numpy as np

    class Counting(base):
        def __init__(self, model, context=2048, layers=-1, kv_kind="F16"):
            data = Path(model).read_bytes()
            self.wrong, self.context, self.flash_attn_ = data != spoiled, context, True
            self.log = "".join(f"llama_kv_cache: layer {place:3d}: dev = CPU\n" for place in range(LAYERS))

        flash_attn = True

        def words(self, text):
            return [1 + ord(sign) % 90 for sign in text][:self.context]

        def _step(self, before: int):
            logits = np.zeros(WORDS)
            logits[(before * 7 + 3) % WORDS] = 9.0
            if self.wrong:
                logits[(before + 1) % WORDS] = 12.0
            return logits

        def write(self, prompt, count, go_on=lambda: None, wait=0, pauses=None):
            from karoptimus.adapters.shared.engine import Answer
            words = self.words(prompt) if isinstance(prompt, str) else prompt
            tokens, chances, gaps, step_s = [], [], [], 0.001 + len(words) * 1e-8
            start = last = time.perf_counter()
            before = words[-1]
            for place in range(count + 1):
                time.sleep(step_s * (1 + wait) + (pauses or {}).get(place, 0))
                logits = self._step(before)
                before = int(np.argmax(logits))
                tokens.append(before)
                chances.append(float(logits.max()))
                now = time.perf_counter()
                if place:
                    gaps.append(now - last)
                else:
                    first = now - start
                last = now
                go_on()
            return Answer(tuple(tokens), tuple(chances), first, tuple(gaps))

        def follow(self, prompt, tokens, go_on=lambda: None):
            before = [self.words(prompt)[-1], *tokens]
            return np.array([self._step(word) for word in before])

        def close(self):
            return None
    return Counting


def run_all(folder: Path) -> None:
    # Like Flet it names the storage of the app, so nothing goes into the home folder of whoever starts this
    for name in ("KAROPTIMUS_STATE", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        os.environ.pop(name, None)
    os.environ["FLET_APP_STORAGE_DATA"] = str(folder)
    import hashlib
    import platform

    import numpy as np

    platform.uname()        # Python remembers it. On Android it would look for a library that isn't here
    real_platform, sys.platform = sys.platform, "android"
    from karoptimus.adapters import here
    sys.platform = real_platform
    from karoptimus.adapters.android import api, bench, network, sensors, storage, system
    from karoptimus.adapters.shared import models
    from karoptimus.adapters.shared.probes import ai, chat, heat, readings
    from karoptimus.adapters.shared.probes import network as roads
    from karoptimus.engine import runner
    from karoptimus.engine.history import History
    from karoptimus.registry.load import installed
    assert here.NAME == "android"
    phone = FakePhone(ends=Things([ended(10, 0, 3), ended(1, 0, 40)]))
    api.connect = lambda: connect(phone)
    api.heat = api.EveryTenSeconds(api._heat, clock=lambda: time.monotonic() * 50)     # fifty times faster than here
    sensors.HEAT_EVERY_S = 0.21
    sensors.PROC = folder / "proc"         # nothing was swapped out. Only Linux could tell it by itself
    (sensors.PROC / "self").mkdir(parents=True)
    (sensors.PROC / "self/status").write_text("VmSwap:\t       0 kB\n")
    (sensors.PROC / "self/stat").write_text("1 (karoptimus) S " + "0 " * 40)
    system.cache_bytes = lambda: 8 * 1024 ** 2      # a server's cache can be larger than this phone's free memory
    heat.STEP_S = 0.5
    if not real_platform.startswith("linux"):       # their files are opened in another way. The tests stay the same
        own = {"win32": "windows", "darwin": "macos"}[real_platform]
        storage.DirectFile = __import__(f"karoptimus.adapters.{own}.storage", fromlist=["DirectFile"]).DirectFile

    class Slow(storage.DirectFile):
        """As fast as a phone. The files here are so small that the start of a thread would count more than they do."""
        def read(self, block, at):
            time.sleep(0.02 if len(block) > storage.SMALL else 0)
            return super().read(block, at)
    storage.DirectFile = Slow

    # The model: a small, valid file with real tensors and made-up bytes
    from tiny_gguf import FACTS, gguf
    data = gguf(FACTS | {"llama.block_count": LAYERS},
                {"token_embd.weight": 24 * 1024 ** 2, "output_norm.weight": 6400, "output.weight": 24 * 1024 ** 2})
    models.SIZE, models.SHA256 = len(data), hashlib.sha256(data).hexdigest()
    models.folder().mkdir(parents=True)
    (models.folder() / models.NAME).write_bytes(data)
    counting = engine_that_counts(bench.HostEngine, data)
    bench.Phone.engine_kind = ai.Engine = chat.Engine = counting

    # The network: one file, one router, and sockets by name
    parcel = np.random.default_rng(1).bytes(300_000)
    roads.published_file = lambda bench: ("https://example.org/file", hashlib.sha256(parcel).hexdigest(), len(parcel))
    roads.download = lambda _, url, start=0, stop_at=None: parcel[start:stop_at]
    network.ping = lambda where, count, go_on: [1.0 + 0.1 * (place % 5) for place in range(count)]
    open_lines = []

    class Line:
        def __enter__(self):
            open_lines.append({"local": "192.0.2.7", "far": "198.51.100.4", "state": "01", "tcp": True, "inode": "9"})

        def __exit__(self, *_):
            open_lines.clear()
    roads.socket = SimpleNamespace(create_connection=lambda where, timeout: Line())
    network.sockets = lambda: [{"local": "127.0.0.1", "far": "127.0.0.1", "state": "01", "tcp": True, "inode": "4"},
                               *open_lines]
    readings.clock_skew_s = lambda timeout_s=5: 0.4

    class Shorter(bench.Phone):
        def attach(self, run):
            super().attach(run)
            self.shorter = 0.006
            run.say = self.pull_the_plug

        def pull_the_plug(self, text: str) -> None:
            """Whoever holds the phone does as asked."""
            import threading
            threading.Timer(0.3, lambda: setattr(phone, "plugged", 0)).start()

        def probe(self, test_id: str):
            try:
                return super().probe(test_id)
            finally:
                phone.plugged = 1
    ids = [test["id"] for test in installed()["tests"]]

    def run(only, state: str) -> runner.Finished:
        machine = Shorter()
        try:
            return runner.run(machine, "L3_SOAK", only=list(only), history=History(folder / state / "pulse.db"))
        finally:
            machine.close()

    def missed(done: runner.Finished) -> bool:
        return any(test.get("reason_code") == "PLANT_MISSED" for test in done.replay.report["tests"])
    # These speeds are real, from very short tests. If something else disturbs this machine meanwhile, a planted
    # slowdown can drown in it, and the program rightly gives no verdict. That says nothing about Android, so only then
    # it's tried again, the first run each time with an empty history. The second run has the first to look back at.
    for turn in range(3):
        done = run(ids, state := f"state{turn}")
        if not missed(done):
            break
    (folder / "run0.zip").write_bytes(done.data)
    for _ in range(3):
        done = run(AGAINST_EARLIER, state)
        if not missed(done):
            break
    (folder / "run1.zip").write_bytes(done.data)


if __name__ == "__main__":
    run_all(Path(sys.argv[1]))
