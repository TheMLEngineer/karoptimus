"""Checks that run by themselves, only for people who asked for them. Everything is off until then.

The system starts us: timers of systemd for this user, the Task Scheduler of Windows, or a LaunchAgent on macOS. None of
them needs root, and nothing of ours stays in memory in between. Before each check the gate looks whether the machine is
idle. If it isn't, the check is left out, one line goes into the log, and nobody is told.

A weekly and a monthly check are offered to the gate several times a day, until one of these times fits.
"""

import contextlib
import datetime
import getpass
import json
import os
import plistlib
import statistics
import subprocess
import time
import xml.sax.saxutils
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from karoptimus.adapters.process import packaged, python
from karoptimus.engine import gpu_lease, notify, reference
from karoptimus.engine.history import History, default_path
from karoptimus.runtime import atomic
from karoptimus.schemas.load import write_json

OFF = "off"
CHOICES = {"pulse": (OFF, "startup", "2x-daily", "4x-daily"), "quick": (OFF, "weekly"), "deep": (OFF, "monthly"),
           "notify": ("smart", "every", "silent")}
JOBS = ("pulse", "quick", "deep")
TOLD = {"pulse": "Pulse", "quick": "Quick Health Check", "deep": "Deep Check"}
LABELS = {OFF: "Off", "startup": "At startup", "2x-daily": "2× daily", "4x-daily": "4× daily", "weekly": "Weekly",
          "monthly": "Monthly", "smart": "Smart (alerts + digest)", "every": "Every run",
          "silent": "Silent (log only)"}
DEEP_PARTS = ("Cooling", "Memory")      # never the drive: SSD-06 writes many gigabytes
HOURS = {"startup": (), "2x-daily": (10, 20), "4x-daily": (9, 13, 17, 21), "weekly": (10, 14, 18, 22),
         "monthly": (10, 14, 18, 22)}
MINUTE = {"pulse": 0, "quick": 20, "deep": 40}      # so that two of them never want the machine at once
AGAIN_AFTER = {"pulse": datetime.timedelta(hours=1), "quick": datetime.timedelta(days=6, hours=12),
               "deep": datetime.timedelta(days=29)}
AFTER_START_S = 90          # first the desktop, then Pulse
AGAIN_S = 1800              # a machine that is busy after its start is looked at again every half hour
LONGEST_S = {"pulse": 300, "quick": 1800, "deep": 5400}

GPU_BUSY_PCT, GPU_PEAK_PCT, CPU_BUSY_PCT, CHARGE_PCT = 15.0, 60.0, 50.0, 70.0
LOOKS, LOOK_EVERY_S = 6, 0.5

DONE = ("OK", "NOTE", "FAIL", "DRIFT", "UNVERIFIED")        # the check came to its end
SKIPPED, ERROR = "SKIPPED_BUSY", "ERROR"
ALARMS = ("FAIL", "DRIFT", "UNVERIFIED")
KEPT_LINES, KEPT_BUNDLES = 500, 30
DIGEST_AFTER = datetime.timedelta(days=7)
FROM_HERE = "KAROPTIMUS_FROM_SCHEDULE"      # tells our own child that the lock is its parent's
NAME, MARK = "karoptimus-schedule", "written by karoptimus schedule"


# ---- What the person chose ----

@dataclass(frozen=True)
class Settings:
    pulse: str = OFF
    quick: str = OFF
    deep: str = OFF
    notify: str = "smart"
    battery_ok: bool = False        # also on battery, from 70% on

    def __post_init__(self):
        for name, choices in CHOICES.items():
            if getattr(self, name) not in choices:
                raise ValueError(f"{name} knows only {', '.join(choices)}")
        if not isinstance(self.battery_ok, bool):
            raise ValueError("battery_ok is yes or no")

    @property
    def on(self) -> dict[str, str]:
        return {job: getattr(self, job) for job in JOBS if getattr(self, job) != OFF}


def folder() -> Path:
    return default_path().parent


def saved(state: Path | None = None) -> Settings:
    """A file that nobody can read counts as everything off."""
    try:
        return Settings(**json.loads(((state or folder()) / "schedule.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return Settings()


def save(settings: Settings, state: Path | None = None) -> None:
    atomic.write((state or folder()) / "schedule.json", write_json(asdict(settings)))


# ---- Who starts us ----

class Unsupported(RuntimeError):
    """This system can't start a check for us."""


def command(job: str) -> list[str]:
    return [*python("karoptimus.shells.cli"), "schedule", "run", job]


def handed_down(variables: Mapping[str, str] = os.environ) -> dict[str, str]:
    """A finished app tells its own Python in the environment where everything lies. A timer has to say the same."""
    if not packaged(variables):
        return {}
    return {name: text for name, text in sorted(variables.items())
            if name.startswith("PYTHON") or name == "FLET_DART_BRIDGE_PORT"}


def _quoted(word: str) -> str:
    """For a unit of systemd. Characters that it reads as its own are doubled or refused."""
    if any(letter in word for letter in '"\\`\n'):
        raise ValueError(f"this path can't stand in a timer: {word!r}")
    return '"' + word.replace("%", "%%").replace("$", "$$") + '"'


class Systemd:
    """Two files for each check in ~/.config/systemd/user."""

    def __init__(self, home: Path | None = None, run: Callable = subprocess.run):
        self.folder = (home / ".config" if home else Path(os.environ.get("XDG_CONFIG_HOME")
                                                          or Path.home() / ".config")) / "systemd/user"
        self._run = run

    def files(self, job: str, when: str) -> dict[Path, bytes]:
        if when == "startup":
            timer = f"OnStartupSec={AFTER_START_S}\nOnUnitInactiveSec={AGAIN_S}\n"
        else:
            hours = ",".join(f"{hour:02}" for hour in HOURS[when])
            timer = f"OnCalendar=*-*-* {hours}:{MINUTE[job]:02}:00\nPersistent=true\n"
        told = "".join(f"Environment={_quoted(f'{name}={text}')}\n" for name, text in handed_down().items())
        service = (f"# {MARK}\n[Unit]\nDescription=KarOptimus {TOLD[job]}, only if the machine is idle\n\n[Service]\n"
                   f"Type=oneshot\n{told}ExecStart={' '.join(map(_quoted, command(job)))}\n"
                   f"TimeoutStartSec={LONGEST_S[job] + 120}\nNoNewPrivileges=yes\n")
        return {self.folder / f"{NAME}-{job}.service": service.encode(),
                self.folder / f"{NAME}-{job}.timer":
                    (f"# {MARK}\n[Unit]\nDescription=KarOptimus {TOLD[job]}: {LABELS[when]}\n\n[Timer]\n{timer}"
                     f"\n[Install]\nWantedBy=timers.target\n").encode()}

    def _ask(self, *words: str) -> None:
        try:
            done = self._run(["systemctl", "--user", *words], capture_output=True, text=True, timeout=30, shell=False,
                             check=False, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Unsupported("this Linux has no timers for users (systemd), so no check can start by itself"
                              ) from error
        if done.returncode:
            raise Unsupported(f"systemd refused: {(done.stderr or '').strip()[-200:] or done.returncode}")

    def add(self, job: str, when: str) -> None:
        _write(self.files(job, when))
        self._ask("daemon-reload")
        self._ask("enable", "--now", f"{NAME}-{job}.timer")

    def remove(self, job: str) -> bool:
        """The timer only. A check that runs right now comes to its end."""
        timer = self.folder / f"{NAME}-{job}.timer"
        if not _ours(timer):
            return False
        with contextlib.suppress(Unsupported):
            self._ask("disable", "--now", timer.name)
        for path in (timer, timer.with_suffix(".service")):
            if _ours(path):
                path.unlink()
        with contextlib.suppress(Unsupported):
            self._ask("daemon-reload")
        return True


class LaunchAgents:
    """One list for each check in ~/Library/LaunchAgents."""

    def __init__(self, home: Path | None = None, run: Callable = subprocess.run):
        self.folder, self._run = (home or Path.home()) / "Library/LaunchAgents", run

    @staticmethod
    def label(job: str) -> str:
        return f"com.karoptimus.schedule.{job}"

    def files(self, job: str, when: str) -> dict[Path, bytes]:
        told = {"Label": self.label(job), "ProgramArguments": command(job), "ProcessType": "Interactive",
                "Comment": MARK, "RunAtLoad": when == "startup"}
        if when == "startup":
            told["StartInterval"] = AGAIN_S
        else:
            told["StartCalendarInterval"] = [{"Hour": hour, "Minute": MINUTE[job]} for hour in HOURS[when]]
        if more := handed_down():
            told["EnvironmentVariables"] = more
        return {self.folder / f"{self.label(job)}.plist": plistlib.dumps(told)}

    def _ask(self, *words: str) -> int:
        try:
            return self._run(["/bin/launchctl", *words], capture_output=True, timeout=30, shell=False, check=False,
                             stdin=subprocess.DEVNULL).returncode
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Unsupported("launchctl gives no answer, so no check can start by itself") from error

    @staticmethod
    def _person() -> str:
        return f"gui/{os.getuid() if hasattr(os, 'getuid') else 0}"

    def add(self, job: str, when: str) -> None:
        files = self.files(job, when)
        _write(files)
        (path,) = files
        self._ask("bootout", f"{self._person()}/{self.label(job)}")         # an older one. Often there is none
        if code := self._ask("bootstrap", self._person(), str(path)):
            raise Unsupported(f"launchctl refused ({code}), so no check can start by itself")

    def remove(self, job: str) -> bool:
        path = self.folder / f"{self.label(job)}.plist"
        if not _ours(path):
            return False
        with contextlib.suppress(Unsupported):
            self._ask("bootout", f"{self._person()}/{self.label(job)}")
        path.unlink()
        return True


class TaskScheduler:
    """One task for each check, with the rights of this person and nothing more."""

    def __init__(self, home: Path | None = None, run: Callable = subprocess.run):
        self.folder, self._run = home or folder(), run

    def _words(self, job: str) -> tuple[str, str]:
        """conhost shows no black window. What a finished app has to hand down stands in a small file."""
        if handed_down():
            return "conhost.exe", subprocess.list2cmdline(["--headless", "cmd.exe", "/d", "/c",
                                                           str(self.folder / f"{NAME}-{job}.cmd")])
        return "conhost.exe", subprocess.list2cmdline(["--headless", *command(job)])

    def files(self, job: str, when: str, at_logon: bool = True) -> dict[Path, bytes]:
        clean, again = xml.sax.saxutils.escape, f"<Repetition><Interval>PT{AGAIN_S}S</Interval></Repetition>"
        person = clean(f"{os.environ.get('USERDOMAIN', '.')}\\{getpass.getuser()}")
        program, words = map(clean, self._words(job))
        if when == "startup" and at_logon:
            starts = (f"<LogonTrigger>{again}<Enabled>true</Enabled><UserId>{person}</UserId>"
                      f"<Delay>PT{AFTER_START_S}S</Delay></LogonTrigger>")
        elif when == "startup":
            starts = f"<TimeTrigger>{again}<StartBoundary>2026-01-01T00:05:00</StartBoundary></TimeTrigger>"
        else:
            starts = "".join(f"<CalendarTrigger><StartBoundary>2026-01-01T{hour:02}:{MINUTE[job]:02}:00</StartBoundary>"
                             "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>"
                             for hour in HOURS[when])
        task = ('<?xml version="1.0" encoding="UTF-16"?>\n'
                '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
                f"<RegistrationInfo><Description>KarOptimus {TOLD[job]}, only if the machine is idle ({MARK})"
                f"</Description></RegistrationInfo><Triggers>{starts}</Triggers>"
                f'<Principals><Principal id="Author"><UserId>{person}</UserId><LogonType>InteractiveToken</LogonType>'
                "<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>"
                "<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>"
                "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>"
                "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>"
                "<StartWhenAvailable>true</StartWhenAvailable>"
                f"<ExecutionTimeLimit>PT{LONGEST_S[job] + 120}S</ExecutionTimeLimit></Settings>"
                f'<Actions Context="Author"><Exec><Command>{program}</Command><Arguments>{words}</Arguments></Exec>'
                "</Actions></Task>")
        found = {self.folder / f"{NAME}-{job}.xml": task.encode("utf-16")}
        if more := handed_down():
            lines = [f"@rem {MARK}", "@chcp 65001 >nul",
                     *(f'@set "{name}={text}"'.replace("%", "%%") for name, text in more.items()),
                     "@" + subprocess.list2cmdline(command(job)).replace("%", "%%")]
            found[self.folder / f"{NAME}-{job}.cmd"] = "\r\n".join([*lines, ""]).encode()
        return found

    def _ask(self, *words: str) -> tuple[int, str]:
        try:
            done = self._run(["schtasks.exe", *words], capture_output=True, text=True, errors="replace", timeout=30,
                             shell=False, check=False, stdin=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Unsupported("the Task Scheduler gives no answer, so no check can start by itself") from error
        return done.returncode, (done.stderr or "").strip()

    def _create(self, job: str, when: str, at_logon: bool) -> tuple[int, str]:
        _write(self.files(job, when, at_logon))
        plan = self.folder / f"{NAME}-{job}.xml"
        try:
            return self._ask("/Create", "/TN", f"KarOptimus\\{job}", "/XML", str(plan), "/F")
        finally:
            plan.unlink(missing_ok=True)        # Windows keeps its own copy

    def add(self, job: str, when: str) -> None:
        code, told = self._create(job, when, True)
        if code and when == "startup":          # some companies allow nobody to begin something at the logon
            code, told = self._create(job, when, False)
        if code:
            raise Unsupported(f"the Task Scheduler refused: {told[-200:] or code}")

    def remove(self, job: str) -> bool:
        (self.folder / f"{NAME}-{job}.cmd").unlink(missing_ok=True)
        try:
            return self._ask("/Delete", "/TN", f"KarOptimus\\{job}", "/F")[0] == 0
        except Unsupported:
            return False


class OnlyAsked:
    """Android lets no app load the machine behind others. The choice is kept, and the open app says what is due."""

    def files(self, job: str, when: str) -> dict[Path, bytes]:
        return {}

    def add(self, job: str, when: str) -> None:
        return None

    def remove(self, job: str) -> bool:
        return False


BACKENDS = {"linux": Systemd, "windows": TaskScheduler, "macos": LaunchAgents, "android": OnlyAsked}


def _ours(path: Path) -> bool:
    return path.is_file() and MARK.encode() in path.read_bytes()


def _write(files: Mapping[Path, bytes]) -> None:
    if strange := [path for path in files if path.exists() and not _ours(path) and path.suffix != ".xml"]:
        raise FileExistsError(f"{strange[0].name} exists already and isn't from KarOptimus")
    for path, content in files.items():
        atomic.write(path, content)


def backend():
    from karoptimus.adapters import here
    return BACKENDS[here.NAME]()


def apply(settings: Settings, timers=None, state: Path | None = None) -> Settings:
    """Makes the system do what the person chose. If it refuses, everything is taken away again and stays off."""
    timers = timers or backend()
    before = saved(state)
    try:
        for job in JOBS:
            when = getattr(settings, job)
            if when == OFF:
                if getattr(before, job) != OFF:
                    timers.remove(job)
                continue
            if when == "startup":
                Start().claim()         # it means the next one. Else the timer would go off at once
            timers.add(job, when)
    except Exception:
        for job in JOBS:
            timers.remove(job)
        save(replace(settings, **dict.fromkeys(JOBS, OFF)), state)
        raise
    save(settings, state)
    return settings


# ---- Is the machine idle? ----

@dataclass(frozen=True)
class Look:
    on_mains: bool | None = None            # None: nobody says so
    has_battery: bool = False
    charge_pct: float | None = None
    gpu_pct: tuple[float, ...] = ()         # several looks. Empty: no card, or it doesn't tell
    cpu_pct: float | None = None
    karo_loaded: bool = False


def busy(look: Look, battery_ok: bool = False) -> str | None:
    """Why no check may start now, in one line. None: the machine is idle. Judges only, so every case can be tested."""
    if look.on_mains is not True and (look.has_battery or look.on_mains is False):
        if not battery_ok:
            return "it runs on battery"
        if look.charge_pct is None or look.charge_pct < CHARGE_PCT:
            return f"the battery is below {CHARGE_PCT:.0f}%"
    if look.gpu_pct and (statistics.median(look.gpu_pct) >= GPU_BUSY_PCT or max(look.gpu_pct) >= GPU_PEAK_PCT):
        return "the graphics card is at work"
    if look.cpu_pct is not None and look.cpu_pct >= CPU_BUSY_PCT:
        return "the processor is at work"
    if look.karo_loaded:
        return "Karo is loaded"
    return None


def look_now(pause: Callable[[float], None] = time.sleep) -> Look:
    """Three seconds of looking. It loads nothing onto the card."""
    from karoptimus.adapters import here
    sensors, card = here.sensors(), here.card()
    try:
        before, shares = here.system.cpu_times(), []
        for _ in range(LOOKS):
            pause(LOOK_EVERY_S)
            if card and (share := card.look()[0].get("util_pct")) is not None:
                shares.append(float(share))
        after = here.system.cpu_times()
        (reading, *_) = sensors.machine().readings
    finally:
        if card:
            card.close()
    share = None
    if before and after and after[1] > before[1]:
        share = 100 * (after[0] - before[0]) / (after[1] - before[1])
    elif hasattr(os, "getloadavg"):
        with contextlib.suppress(OSError):
            share = 100 * os.getloadavg()[0] / (os.cpu_count() or 1)
    return Look(reading.on_mains, sensors.battery is not None, reading.charge_pct, tuple(shares), share,
                gpu_lease.loaded())


# ---- One at a time ----

def _lock_path(state: Path | None) -> Path:
    return (state or folder()) / "schedule.lock"


def running(state: Path | None = None) -> bool:
    """Is a check of ours at work? A lock whose process is gone doesn't count."""
    try:
        told = json.loads(_lock_path(state).read_text(encoding="utf-8"))
        return gpu_lease.born(int(told["pid"])) == told["born"] is not None
    except (OSError, ValueError, KeyError, TypeError):
        return False


def refuse_beside_another() -> None:
    """For a run that a person starts. Two loads at once would falsify both."""
    if FROM_HERE not in os.environ and running():
        raise RuntimeError("a background check of KarOptimus is running. It ends by itself, please try again then")


@contextlib.contextmanager
def alone(state: Path | None = None):
    """Yields False if another check runs."""
    path = _lock_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not running(state):
        path.unlink(missing_ok=True)
    mine = path.with_name(f"{path.name}.{os.getpid()}")
    mine.write_text(write_json({"pid": os.getpid(), "born": gpu_lease.born(os.getpid())}), encoding="utf-8")
    try:
        os.link(mine, path)         # whole or not at all, and only one can win
    except FileExistsError:
        yield False
        return
    except OSError:                 # a drive without links
        try:
            with open(path, "x", encoding="utf-8") as file:
                file.write(mine.read_text(encoding="utf-8"))
        except FileExistsError:
            yield False
            return
    finally:
        mine.unlink(missing_ok=True)
    try:
        yield True
    finally:
        path.unlink(missing_ok=True)


# ---- The log ----

def _log_path(state: Path | None) -> Path:
    return (state or folder()) / "schedule-log.jsonl"


def log(state: Path | None = None) -> list[dict]:
    """The oldest first. A line that a power cut has torn is left out."""
    try:
        lines = _log_path(state).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        with contextlib.suppress(ValueError, KeyError, TypeError):
            row = json.loads(line)
            row["job"], row["outcome"], datetime.datetime.fromisoformat(row["at"])
            found.append(row)
    return found


def _note(row: dict, state: Path | None) -> None:
    rows = log(state)
    if rows and row["outcome"] == rows[-1]["outcome"] == SKIPPED and row["job"] == rows[-1]["job"]:
        rows.pop()              # a machine that is busy all day needs one line for that
    rows = [*rows, row][-KEPT_LINES:]
    atomic.write(_log_path(state), "".join(write_json(one) + "\n" for one in rows))


def last(rows: list[dict], job: str, outcomes: tuple[str, ...] = DONE) -> dict | None:
    return next((row for row in reversed(rows) if row["job"] == job and row["outcome"] in outcomes), None)


def _at(row: dict) -> datetime.datetime:
    return datetime.datetime.fromisoformat(row["at"])


def due(job: str, rows: list[dict], now: datetime.datetime) -> bool:
    before = last(rows, job)
    return before is None or not datetime.timedelta() <= now - _at(before) < AGAIN_AFTER[job]


# ---- What the person hears ----

def message(mode: str, row: dict, before: list[dict], now: datetime.datetime) -> tuple[str, str] | None:
    """Title and text, or None. A check that was left out is never worth a message, in no mode."""
    outcome, name = row["outcome"], TOLD[row["job"]]
    if mode == "silent" or outcome == SKIPPED:
        return None
    earlier = last(before, row["job"], (*DONE, ERROR))
    same = earlier is not None and (earlier["outcome"], earlier.get("suspect")) == (outcome, row.get("suspect"))
    if outcome == ERROR:
        return None if same else (f"KarOptimus: the {name} couldn't run", row["line"])
    if outcome in ALARMS and not (same and mode == "smart"):
        return f"KarOptimus: the {name} found something", row["line"]
    if mode == "every":
        return f"KarOptimus: {name} done", row["line"]
    if row["job"] == "pulse":       # a digest a week after the last message, or after the first check of all
        since = next((one for one in reversed(before) if one.get("told")), before[0] if before else None)
        if since is None or now - _at(since) < DIGEST_AFTER:
            return None
    span = "month" if row["job"] == "deep" else "week"
    since = now - (AGAIN_AFTER["deep"] if span == "month" else DIGEST_AFTER)
    done = [one for one in [*before, row] if one["outcome"] in DONE and _at(one) >= since]
    found = sum(one["outcome"] in ALARMS for one in done)
    checks = f"{len(done)} check{'s' * (len(done) != 1)} this {span}, " + (
        "none found a fault" if not found else f"{found} found something")
    return f"KarOptimus: your {span}ly digest", f"{row['line']} {checks}."


# ---- One check ----

def arguments(job: str, bundle: Path) -> list[list[str]]:
    """What the command line gets. The same commands as by hand."""
    more = ["--html", "--no-program-names", "--bundle", str(bundle)]
    if job == "pulse":
        return [["pulse", "--html", "--bundle", str(bundle)]]
    if job == "quick":
        return [["run", "--level", "l1", *more]]
    return [["run", "--level", "l2", "--part", part, *more[:-1], str(bundle.with_stem(f"{bundle.stem}_{part.lower()}"))]
            for part in DEEP_PARTS]


def _child(words: list[str], seconds: float) -> tuple[int, dict | None]:
    """The command line in a process of its own, so that a crash of a driver leaves a line in our log."""
    done = subprocess.run([*python("karoptimus.shells.cli"), *words, "--json"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=seconds, shell=False, check=False,
                          stdin=subprocess.DEVNULL, env=os.environ | {FROM_HERE: "1"},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        found = json.loads(done.stdout)
    except ValueError:
        found = None
    return done.returncode, found if isinstance(found, dict) else None


def judged(answers: list[tuple[int, dict | None]]) -> dict:
    """The outcome of one check, that may be several commands. The worst one counts."""
    worst = {"outcome": "OK", "line": ""}
    order = ("OK", "NOTE", "DRIFT", "FAIL", "UNVERIFIED", ERROR)
    for code, told in answers:
        report = (told or {}).get("report", told)
        if code not in (0, 1, 2) or not report or "verdict" not in report:
            row = {"outcome": ERROR, "line": str((told or {}).get("error") or f"it ended with code {code}")[:200]}
        else:
            top, drift = report["verdict"], (told or {}).get("drift") or []
            outcome = "UNVERIFIED" if code == 2 else top["status"]
            if drift and outcome != "FAIL" and code != 2:
                outcome = "DRIFT"
            line = (f"This machine isn't as good as on its best day: {', '.join(drift)}." if outcome == "DRIFT"
                    else reference.banner(report)[0])
            row = {"outcome": outcome if outcome in order else "NOTE", "line": line.rstrip(". ") + ".",
                   "suspect": ", ".join(drift) or top.get("suspect")}
        if order.index(row["outcome"]) >= order.index(worst["outcome"]):
            worst = row
    return worst


def _tidy(place: Path) -> None:
    """Keeps the last bundles that we made by ourselves. The person's own ones have other names."""
    for old in sorted(place.glob("auto_*.zip"), key=lambda path: path.stat().st_mtime)[:-KEPT_BUNDLES]:
        old.unlink(missing_ok=True)


def run(job: str, state: Path | None = None, look: Callable[[], Look] = look_now, child: Callable = _child,
        tell: Callable[[str, str], bool] = notify.send, clock: Callable[[], datetime.datetime] | None = None,
        start: "Start | None" = None, offline: bool | None = None) -> dict:
    """What a timer calls. Returns the line of the log, or one that says why there is none."""
    if job not in JOBS:
        raise ValueError(f"unknown check: {job}")
    state = state or folder()
    settings, clock = saved(state), clock or (lambda: datetime.datetime.now(datetime.UTC))
    now = clock()
    row = {"at": now.isoformat(timespec="seconds"), "job": job}
    if job not in settings.on:
        return row | {"outcome": "OFF", "line": "This check is switched off."}
    if not due(job, log(state), now):
        return row | {"outcome": "NOT_DUE", "line": "The last one is not long ago."}
    once = settings.pulse == "startup" and job == "pulse"
    start = start or Start()
    if once and start.done():
        return row | {"outcome": "NOT_DUE", "line": "This start has its Pulse already."}
    with alone(state) as free:
        why = busy(look(), settings.battery_ok) if free else "another check is running"
        if why:
            row |= {"outcome": SKIPPED, "line": f"Left out: {why}."}
            _note(row, state)
            return row
        if once and not start.claim():
            return row | {"outcome": "NOT_DUE", "line": "This start has its Pulse already."}
        place = state / "runs"
        place.mkdir(parents=True, exist_ok=True)
        bundle = place / f"auto_{job}_{now.astimezone():%Y-%m-%d_%H%M%S}.zip"
        quiet = ["--offline"] if ((state / "offline").exists() if offline is None else offline) else []
        try:
            row |= judged([child([*words, *quiet], LONGEST_S[job]) for words in arguments(job, bundle)])
        except (OSError, subprocess.TimeoutExpired) as error:
            row |= {"outcome": ERROR, "line": f"{type(error).__name__}: it took too long or didn't start"}
        before = log(state)
        if said := message(settings.notify, row, before, now):
            row["told"] = tell(*said)
        _note(row, state)
        _tidy(place)
    return row


class Start:
    """This start of the machine. It gets one Pulse, whoever begins it."""

    def __init__(self):
        from karoptimus.adapters import here
        # A Windows that doesn't count its starts gets one Pulse a day
        self._history, self._boot = History(), here.system.boot_id() or f"day {datetime.date.today()}"

    def done(self) -> bool:
        return self._history.claimed(self._boot)

    def claim(self) -> bool:
        return self._history.claim(self._boot)


# ---- For people ----

def lines(settings: Settings, rows: list[dict]) -> list[str]:
    if not settings.on:
        told = ["Background checks are off. Nothing of KarOptimus starts by itself."]
    else:
        told = [f"{TOLD[job]}: {LABELS[getattr(settings, job)]}" for job in JOBS]
        told += [f"Notifications: {LABELS[settings.notify]}",
                 "Power: also on battery, from 70% on" if settings.battery_ok else "Power: only on mains",
                 "Each check starts only if the machine is idle, and otherwise waits for another time."]
    return told + (["", "The last ones:", *recent(rows)] if rows else [])


def recent(rows: list[dict], most: int = 5) -> list[str]:
    """The newest first."""
    return [f"{_at(row).astimezone():%Y-%m-%d %H:%M}  {TOLD.get(row['job'], row['job'])}: {row['line']}"
            for row in reversed(rows[-most:])]


def waiting(settings: Settings, rows: list[dict], now: datetime.datetime | None = None) -> list[str]:
    """The checks that the person wants and that are due. An open app on a phone says so, because nothing may start
    there by itself."""
    now = now or datetime.datetime.now(datetime.UTC)
    return [TOLD[job] for job in settings.on if due(job, rows, now)]
