"""The only file that talks to Java, through Pyjnius. Everything here comes back as plain numbers and words.

Java wants to know every thread that asks it something, and it ends the whole app if such a thread goes away without a
goodbye. So one thread asks for everybody, and it stays. Without Java, such as in a terminal on the phone or in a test,
every answer is None, and the callers look into the files that an app may read.
"""

import importlib
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

HEAT_EVERY_S = 10.0     # "calling this API more than once every 10 seconds" gives NaN, says Android's own guide
TABLET_FROM_DP = 600
FORECAST_S = 10         # how far ahead the forecast of the heat looks
ACTIVITY = "MAIN_ACTIVITY_HOST_CLASS_NAME"      # Flet writes the class that holds the activity into this variable
CRASHES = {4: "Java crash", 5: "native crash"}      # ApplicationExitInfo.REASON_CRASH and REASON_CRASH_NATIVE
SIGNALED, HARD_SIGNALS = 2, {4: "illegal instruction", 7: "bus error", 11: "bad address"}


class Java:
    """The bridge. `find` turns the name of a class into the class, as Pyjnius' autoclass does."""

    def __init__(self, find: Callable[[str], object], cast: Callable[[str, object], object], context: object,
                 holder: object = None):
        self.find, self.cast, self.context, self._holder = find, cast, context, holder

    @property
    def activity(self) -> object:
        """The screen of the app. Android makes a new one now and then, so it's looked up each time."""
        return self._holder.mActivity

    def service(self, name: str, kind: str) -> object:
        return self.cast(kind, self.context.getSystemService(name))

    @property
    def sdk(self) -> int:
        return self.find("android.os.Build$VERSION").SDK_INT


def connect() -> Java | None:
    """None if this isn't an app with Java around it."""
    if not (holder := os.environ.get(ACTIVITY)):
        return None
    try:
        jnius = importlib.import_module("jnius")
    except ImportError:
        return None
    found = jnius.autoclass(holder)
    return Java(jnius.autoclass, jnius.cast, found.mActivity.getApplicationContext(), found)


class _Line:
    """One connection for the whole program, made with the first question."""
    java: Java | None = None
    asked = False
    thread: ThreadPoolExecutor | None = None
    lock = threading.Lock()


def ask(question: Callable[[Java], object]) -> object:
    """For the files beside this one. None without Java."""
    return _ask(question)


def _ask(question: Callable[[Java], object]) -> object:
    with _Line.lock:
        if _Line.thread is None:
            _Line.thread = ThreadPoolExecutor(1, thread_name_prefix="java")

    def on_the_line() -> object:
        if not _Line.asked:
            _Line.java, _Line.asked = connect(), True
        return None if _Line.java is None else question(_Line.java)
    return _Line.thread.submit(on_the_line).result()


# ---- Battery and heat ----

def battery() -> dict | None:
    """The last message of the system about the battery. Asking for it wakes nothing up."""
    def ask(java: Java) -> dict | None:
        wanted = java.find("android.content.IntentFilter")("android.intent.action.BATTERY_CHANGED")
        told = java.context.registerReceiver(None, wanted)
        if told is None:
            return None
        level, scale = told.getIntExtra("level", -1), told.getIntExtra("scale", -1)
        return {"present": bool(told.getBooleanExtra("present", True)), "on_mains": told.getIntExtra("plugged", 0) > 0,
                "charge_pct": round(100 * level / scale, 1) if level >= 0 and scale > 0 else None}
    return _ask(ask)


def power_saver() -> bool | None:
    return _ask(lambda java: bool(java.service("power", "android.os.PowerManager").isPowerSaveMode()))


class EveryTenSeconds:
    """Asks at most that often, whoever wants to know. Who comes too early gets the last answer again."""

    def __init__(self, ask: Callable[[], tuple], clock: Callable[[], float] = time.monotonic):
        self._ask, self._clock, self._lock = ask, clock, threading.Lock()
        self._last: tuple[float, tuple] | None = None

    def __call__(self) -> tuple:
        with self._lock:
            now = self._clock()
            if self._last is None or now - self._last[0] >= HEAT_EVERY_S:
                self._last = (now, self._ask())
            return self._last[1]


def _heat() -> tuple[float | None, int | None]:
    """The forecast of the heat, where 1.0 means severe throttling, and the state right now from 0 to 6."""
    def ask(java: Java) -> tuple[float | None, int | None]:
        power = java.service("power", "android.os.PowerManager")
        headroom = power.getThermalHeadroom(FORECAST_S) if java.sdk >= 30 else None
        state = power.getCurrentThermalStatus() if java.sdk >= 29 else None
        return None if headroom is None or headroom != headroom else round(headroom, 3), state    # NaN: not known
    return _ask(ask) or (None, None)


heat = EveryTenSeconds(_heat)


# ---- Memory, traffic, network ----

def memory() -> tuple[int, int, bool] | None:
    """Bytes for new programs, all bytes, and whether the system itself calls that little."""
    def ask(java: Java) -> tuple[int, int, bool]:
        told = java.find("android.app.ActivityManager$MemoryInfo")()
        java.service("activity", "android.app.ActivityManager").getMemoryInfo(told)
        return told.availMem, told.totalMem, bool(told.lowMemory)
    return _ask(ask)


def sent_bytes() -> int | None:
    """What this app has sent since the phone started."""
    def ask(java: Java) -> int | None:
        sent = java.find("android.net.TrafficStats").getUidTxBytes(java.find("android.os.Process").myUid())
        return sent if sent >= 0 else None
    return _ask(ask)


def metered() -> bool | None:
    """Does this connection cost money by the megabyte? None without a connection or without an answer."""
    def ask(java: Java) -> bool | None:
        net = java.service("connectivity", "android.net.ConnectivityManager")
        return bool(net.isActiveNetworkMetered()) if net.getActiveNetwork() is not None else None
    return _ask(ask)


def gateway() -> str | None:
    """The address of the router, or None."""
    def ask(java: Java) -> str | None:
        net = java.service("connectivity", "android.net.ConnectivityManager")
        active = net.getActiveNetwork()
        about = net.getLinkProperties(active) if active is not None else None
        if about is None:
            return None
        routes = about.getRoutes()
        for place in range(routes.size()):
            route = java.cast("android.net.RouteInfo", routes.get(place))
            where = route.getGateway() if route.isDefaultRoute() else None
            address = where.getHostAddress() if where is not None else None
            if address and ":" not in address:
                return address
        return None
    return _ask(ask)


def form_factor() -> str:
    """Android counts the shorter side of the screen in its own units, and from 600 on it lays out for a tablet."""
    def ask(java: Java) -> int:
        return java.find("android.content.res.Resources").getSystem().getConfiguration().smallestScreenWidthDp
    try:
        return "tablet" if (_ask(ask) or 0) >= TABLET_FROM_DP else "phone"
    except Exception:       # whatever Java throws, a word for the screen is never worth an app that doesn't start
        return "phone"


# ---- The past of this app, and what the phone is ----

def crashes(since_epoch: float) -> tuple[list[str], int, float] | None:
    """The crashes of this app since then, in words, the number of all its ends, and when the last one was. Android
    remembers them since version 11."""
    def ask(java: Java) -> tuple[list[str], int, float] | None:
        if java.sdk < 30:
            return None
        manager = java.service("activity", "android.app.ActivityManager")
        ends = manager.getHistoricalProcessExitReasons(java.context.getPackageName(), 0, 0)
        found, count, last = [], 0, 0.0
        for place in range(ends.size()):
            end = java.cast("android.app.ApplicationExitInfo", ends.get(place))
            if end.getTimestamp() / 1000 < since_epoch:
                continue
            count, last = count + 1, max(last, end.getTimestamp() / 1000)
            reason, state = end.getReason(), end.getStatus()
            if reason in CRASHES:
                found.append(CRASHES[reason])
            elif reason == SIGNALED and state in HARD_SIGNALS:
                found.append(f"ended by the signal for {HARD_SIGNALS[state]}")
        return found, count, last
    return _ask(ask)


def starts() -> int | None:
    """How often this phone has been started."""
    def ask(java: Java) -> int | None:
        found = java.find("android.provider.Settings$Global").getInt(
            java.context.getContentResolver(), "boot_count", -1)
        return found if found >= 0 else None
    return _ask(ask)


def phone() -> dict[str, str]:
    """Maker, model, chip and versions. No name of the owner and no number of the device."""
    def ask(java: Java) -> dict[str, str]:
        build, version = java.find("android.os.Build"), java.find("android.os.Build$VERSION")
        chip = f"{build.SOC_MANUFACTURER} {build.SOC_MODEL}" if java.sdk >= 31 else build.HARDWARE
        return {"model": f"{build.MANUFACTURER} {build.MODEL}", "chip": chip, "release": version.RELEASE,
                "sdk": str(java.sdk), "build": build.ID, "patch": version.SECURITY_PATCH}
    return _ask(ask) or {}
