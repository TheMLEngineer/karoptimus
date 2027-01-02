"""What a server says about itself without any load: its BMC over Redfish, NVIDIA's DCGM at its first level, the
counters of PCIe (AER) and of ECC memory (EDAC). Everything here only reads.

The BMC is asked with GET alone, over https with a checked certificate, and links are only followed on the same BMC. Its
password never stands in a file of ours: it comes from two variables of the environment.
"""

import base64
import http.client
import json
import os
import platform
import shutil
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import urlsplit

from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict
from karoptimus.probe.drivers import desktop_linux

USER, PASSWORD = "KARO_REDFISH_USER", "KARO_REDFISH_PASSWORD"
ROOT, MOST_BYTES, MOST_MEMBERS = "/redfish/v1", 2_000_000, 16
BMC_S = 120.0           # for everything that one BMC is asked. One that sends a byte now and then ends here too
HEALTH = {"OK": Verdict.PASS, "Warning": Verdict.NOTE, "Critical": Verdict.FAIL}
ORDER = (Verdict.PASS, Verdict.NOTE, Verdict.FAIL)
BMC_LIMIT = "bmc_limit"
Get = Callable[[str], dict]


def _read(test_id: str, part: str, name: str, value: float, unit: str, verdict: Verdict, driver: str,
          **more) -> Measurement:
    return Measurement(test_id, part, name, value, unit, verdict, Provenance.SILICON_REGISTER, driver, **more)


def missing(test_id: str, part: str, name: str, driver: str, calm: str, why: str, instead: str = "The other checks",
            remedy: str = "") -> Measurement:
    return Measurement(test_id, part, name, None, "", Verdict.UNAVAILABLE, Provenance.UNAVAILABLE, driver,
                       engineering_note=EngineeringNote(calm, why[:300], instead, remedy))


# ---- The counters of Linux ----

def _errors(test_id: str, part: str, what: str, driver: str, lasting: int, repaired: int) -> list[Measurement]:
    """The same marks as SYS-03: a lasting error is a FAIL, a repaired one is a NOTE."""
    return [_read(f"{test_id}-01", part, f"Lasting {what} errors", lasting, "count",
                  Verdict.FAIL if lasting else Verdict.PASS, driver),
            _read(f"{test_id}-02", part, f"Repaired {what} errors", repaired, "count",
                  Verdict.NOTE if repaired else Verdict.PASS, driver)]


def counters(root: Path = desktop_linux.SYS) -> list[Measurement]:
    found = []
    if memory := desktop_linux.memory_errors(root):
        found += _errors("ECC", "memory", "memory", "linux.edac", sum(one["uncorrected"] for one in memory.values()),
                         sum(one["corrected"] for one in memory.values()))
    else:
        found.append(missing("ECC-01", "memory", "Memory errors", "linux.edac",
                             "This server doesn't count memory errors.",
                             "/sys/devices/system/edac/mc is empty: no ECC memory, or no EDAC driver"))
    if roads := desktop_linux.link_errors(root):
        found += _errors("AER", "gpu", "PCIe", "linux.pcie_aer",
                         sum(one.get("fatal", 0) + one.get("nonfatal", 0) for one in roads.values()),
                         sum(one.get("correctable", 0) for one in roads.values()))
    else:
        found.append(missing("AER-01", "gpu", "PCIe errors", "linux.pcie_aer", "This server doesn't count PCIe errors.",
                             "No device has aer_dev_* files: AER is off in the firmware or in the kernel"))
    for number, (device, link) in enumerate(desktop_linux.links(root).items()):
        lanes, most = link["lanes_now"], link["lanes_max"]
        found.append(_read("LINK-01", "gpu", f"Lanes of card {number}", lanes, "lanes",
                           Verdict.PASS if lanes >= most else Verdict.NOTE, f"linux.sysfs {device}", baseline=most,
                           baseline_source="silicon_register"))
    return found


def kind(root: Path = Path("/proc")) -> str:
    """Which machines may be compared: the same processor, the same cards, the same memory."""
    try:
        lines = (root / "cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines()
        processor = next(line.split(":", 1)[1].strip() for line in lines if line.startswith("model name"))
    except (OSError, StopIteration):
        processor = platform.processor() or platform.machine()
    try:
        memory = f"{round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2**30 / 8) * 8} GB"
    except (AttributeError, ValueError, OSError):
        memory = "?"
    return " | ".join((processor, _cards(), memory))


def _cards() -> str:
    try:
        import pynvml
        pynvml.nvmlInit()
    except Exception:       # no package, no driver or no card: all of them mean the same here
        return "no NVIDIA card"
    try:
        names = [pynvml.nvmlDeviceGetName(pynvml.nvmlDeviceGetHandleByIndex(number))
                 for number in range(pynvml.nvmlDeviceGetCount())]
    except pynvml.NVMLError:
        return "NVIDIA cards without a name"
    finally:
        pynvml.nvmlShutdown()
    return " + ".join(f"{names.count(name)}x {name}" for name in sorted(set(names))) or "no NVIDIA card"


# ---- DCGM ----

def _tests(node: object) -> Iterable[tuple[str, list[str]]]:
    """Each test with its words. NVIDIA promises no fixed shape for this JSON, and it changed between versions 3 and 4.
    What stayed: a test has a `name` and `results`, and each result has a `status`."""
    if isinstance(node, dict):
        results = node.get("results")
        if isinstance(results, list) and isinstance(node.get("name"), str):
            yield node["name"], [str(one.get("status", "")).lower() for one in results if isinstance(one, dict)]
        else:
            for part in node.values():
                yield from _tests(part)
    elif isinstance(node, list):
        for part in node:
            yield from _tests(part)


def of_dcgm(told: str) -> Measurement:
    try:
        tests = dict(_tests(json.loads(told[told.index("{"):])))
    except (ValueError, RecursionError):
        tests = {}
    judged = {name: words for name, words in tests.items() if {"pass", "warn", "fail"} & set(words)}
    if not judged:
        return missing("DCGM-01", "gpu", "DCGM quick test", "dcgm", "NVIDIA's quick test gave no result here.",
                       "dcgmi diag -r 1 -j named no test with a status: " + " ".join(told.split())[:150])
    bad = [name for name, words in judged.items() if "fail" in words]
    odd = [name for name, words in judged.items() if "warn" in words and name not in bad]
    verdict = Verdict.FAIL if bad else Verdict.NOTE if odd else Verdict.PASS
    note = EngineeringNote("NVIDIA's quick test found something.", "DCGM: " + ", ".join([*bad, *odd])[:250], "") \
        if bad or odd else None
    return _read("DCGM-01", "gpu", "DCGM tests that failed", len(bad), "count", verdict, "dcgm", engineering_note=note)


def dcgm() -> Measurement:
    """Level 1 takes seconds and looks at the installation only. It puts no load on a card."""
    if not (program := shutil.which("dcgmi")):
        return missing("DCGM-01", "gpu", "DCGM quick test", "dcgm", "NVIDIA's data center tools aren't installed here.",
                       "dcgmi isn't in the PATH")
    try:
        done = subprocess.run([program, "diag", "-r", "1", "-j"], capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, timeout=90, shell=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return missing("DCGM-01", "gpu", "DCGM quick test", "dcgm", "NVIDIA's quick test didn't end.",
                       type(error).__name__)
    return of_dcgm(done.stdout or done.stderr)


def on_the_node(root: Path = desktop_linux.SYS) -> list[Measurement]:
    return [*counters(root), dcgm()]


# ---- Redfish ----

def bmc_address(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.query or parts.path.strip("/"):
        raise ValueError("redfish_url is https://ADDRESS and nothing more. No path, no name and no password")
    return parts.hostname, parts.port or 443


def over_https(url: str, ca_file: str | None = None) -> Get:
    """One GET at a time. Redirects aren't followed, so the password can't travel to another machine."""
    host, port = bmc_address(url)
    headers = {"Accept": "application/json"}
    if user := os.environ.get(USER):
        pair = f"{user}:{os.environ.get(PASSWORD, '')}"
        headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
    context = ssl.create_default_context(cafile=ca_file)
    end = time.monotonic() + BMC_S

    def get(path: str) -> dict:
        if (left := end - time.monotonic()) <= 0:
            raise TimeoutError("it took too long in all")
        line = http.client.HTTPSConnection(host, port, timeout=min(15, left), context=context)
        clock = threading.Timer(left, _hang_up, (line,))
        clock.daemon = True
        clock.start()
        try:
            line.request("GET", path, headers=headers)
            answer = line.getresponse()
            if answer.status != 200:
                raise PermissionError("it wants a name and a password") if answer.status in (401, 403) else \
                    OSError(f"HTTP {answer.status}")
            data = answer.read(MOST_BYTES + 1)
        finally:
            clock.cancel()
            line.close()
        found = json.loads(data) if len(data) <= MOST_BYTES else None
        if not isinstance(found, dict):
            raise ValueError("no Redfish document")
        return found
    return get


def _hang_up(line: http.client.HTTPSConnection) -> None:
    """Wakes the thread that waits for the next byte. A limit for each byte alone would let it wait for ever."""
    if line.sock:
        try:
            line.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass        # it's closed already


def _table(value: object) -> dict:
    """What a BMC sends may have any shape. A field of the wrong kind says as much as an empty one: nothing."""
    return value if isinstance(value, dict) else {}


def _rows(value: object) -> list[dict]:
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


def _members(get: Get, path: str) -> list[dict]:
    """Links are followed only inside of the same BMC."""
    links = [one.get("@odata.id") for one in _rows(get(path).get("Members"))]
    return [get(link) for link in links[:MOST_MEMBERS] if isinstance(link, str) and link.startswith(ROOT + "/")]


def _part(get: Get, chassis: dict, name: str) -> dict:
    link = _table(chassis.get(name)).get("@odata.id")
    return get(link) if isinstance(link, str) and link.startswith(ROOT + "/") else {}


def _there(rows: object) -> list[dict]:
    """An empty slot has the state Absent and says nothing about health."""
    return [one for one in _rows(rows) if _table(one.get("Status")).get("State") in ("Enabled", "StandbySpare", None)]


def _health(one: dict) -> Verdict | None:
    status = _table(one.get("Status"))
    told = [HEALTH[word] for word in (status.get("Health"), status.get("HealthRollup"))
            if isinstance(word, str) and word in HEALTH]
    return max(told, key=ORDER.index) if told else None


def _number(value: object) -> float | None:
    """A temperature or a power. What is far from both is no reading."""
    return float(value) if type(value) in (int, float) and abs(value) < 1e7 else None


def _count(test_id: str, part: str, name: str, rows: list[dict]) -> list[Measurement]:
    told = {str(one.get("Name") or one.get("FanName") or one.get("MemberId") or "?"): _health(one) for one in rows}
    judged = {name: health for name, health in told.items() if health}
    if not judged:
        return []
    bad = [name for name, health in judged.items() if health is not Verdict.PASS]
    note = EngineeringNote(f"{name}: the server names {len(bad)}.", "Redfish: " + ", ".join(bad)[:250], "") \
        if bad else None
    return [_read(test_id, part, name, len(bad), "count", max(judged.values(), key=ORDER.index), "redfish",
                  engineering_note=note)]


def _hottest(rows: list[dict]) -> list[Measurement]:
    """The sensor that is nearest to its own limit, as the maker of the server has set it."""
    near = []
    for one in rows:
        now, critical = _number(one.get("ReadingCelsius")), _number(one.get("UpperThresholdCritical"))
        if now and critical:        # 0 degrees, or a limit of 0, is what an empty field says
            near.append((critical - now, str(one.get("Name")), now, critical,
                         _number(one.get("UpperThresholdNonCritical")), _health(one)))
    if not near:
        return []
    room, name, now, critical, early, health = min(near, key=lambda one: one[:2])
    seen = Verdict.FAIL if room <= 0 else Verdict.NOTE if early and now >= early else Verdict.PASS
    return [_read("BMC-02", "cooling", f"Temperature, {name}", now, "°C", max(seen, health or seen, key=ORDER.index),
                  "redfish", baseline=critical, baseline_source=BMC_LIMIT)]


def redfish(get: Get) -> list[Measurement]:
    """Never raises because of what the BMC sends, or one odd BMC would end the check of the whole fleet."""
    try:
        systems, chassis = _members(get, f"{ROOT}/Systems"), _members(get, f"{ROOT}/Chassis")
        warm = [_part(get, one, "Thermal") for one in chassis]
        power = [_part(get, one, "Power") for one in chassis]
    except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError,
            http.client.HTTPException) as error:
        remedy = f"Set {USER} and {PASSWORD} for a BMC user that may only read" if isinstance(error, PermissionError) \
            else "Name the certificate of the BMC's maker or of your own CA as redfish_ca in the inventory" \
            if isinstance(error, ssl.SSLError) else ""
        return [missing("BMC-01", "system", "Server health", "redfish", "The management controller gave no answer.",
                        f"{type(error).__name__}: {error}", "What the server's own system says", remedy)]
    found = []
    if healths := [health for one in systems if (health := _health(one))]:
        worst = max(healths, key=ORDER.index)
        found.append(_read("BMC-01", "system", "Server health", float(worst is Verdict.PASS), "bool", worst, "redfish"))
    else:
        found.append(missing("BMC-01", "system", "Server health", "redfish", "The server doesn't tell its health.",
                             "No member of /redfish/v1/Systems has a Status with Health"))
    found += _hottest([row for one in warm for row in _there(one.get("Temperatures"))])
    found += _count("BMC-03", "cooling", "Fans with a problem",
                    [row for one in warm for row in _there(one.get("Fans"))])
    found += _count("BMC-04", "power", "Power supplies with a problem",
                    [row for one in power for row in _there(one.get("PowerSupplies"))])
    draws = [watts for one in power for row in _rows(one.get("PowerControl"))
             if (watts := _number(row.get("PowerConsumedWatts")))]
    if draws:
        found.append(_read("BMC-05", "power", "Power draw", max(draws), "W", Verdict.PASS, "redfish"))
    return found
