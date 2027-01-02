"""The whole report in one word and six rings. The numbers with their usual range come from engine/glance.py.

Pure and offline like engine/reference.py, and it judges nothing either. The strict verdict stays in the report, and
whoever shows this shows that verdict too. No test is left out: what belongs to no ring stands in `others`.
"""

from dataclasses import dataclass

from karoptimus.engine import reference
from karoptimus.registry.help import MOBILE, device_noun, form_factor

RINGS = (("CPU", "The processor", ("CPU",)),
         ("GPU", "The graphics chip and its link", ("GPU", "PCIE")),
         ("Memory", "System and graphics memory", ("RAM", "VRAM")),
         ("Storage", "The drive", ("SSD",)),
         ("Cooling", "Heat and fans", ("COOL",)),
         ("Power", "Mains and battery", ("PWR",)))
ON_A_PHONE = {"GPU": "The chip that draws", "Memory": "The memory of all apps",
              "Storage": "Where your apps and models lie", "Cooling": "How it copes with heat", "Power": "The battery"}
OTHERS = (("AI", ("AI", "TRAIN")), ("System", ("SYS",)), ("Network", ("NIC",)), ("Everything at once", ("MIX",)))
ORDER = ("OK", "NOTE", "FAIL")
HEALTHY, LOOK, ATTENTION, NOTHING = "HEALTHY", "WORTH A LOOK", "NEEDS ATTENTION", "NO VERDICT"
MADE_UP = "MADE-UP VALUES"


@dataclass(frozen=True)
class Ring:
    """The judged tests of one group, by their verdict."""
    name: str
    what: str
    counts: tuple[int, int, int]        # OK, NOTE, FAIL
    calm: bool = False                  # its only note is the usual one about heat
    blocked: bool = False               # it was asked, and the system gave no answer

    @property
    def judged(self) -> int:
        return sum(self.counts)

    @property
    def status(self) -> str:
        """The worst one."""
        return next((word for word, count in zip(reversed(ORDER), reversed(self.counts), strict=True) if count),
                    "NOT_CHECKED")

    @property
    def told(self) -> str:
        ok, notes, failed = self.counts
        if not self.judged:
            return "Unavailable" if self.blocked else "Not in this run"
        if ok == self.judged:
            return "1 check OK" if ok == 1 else f"All {ok} checks OK"
        noted = "" if not notes else "1 normal note" if self.calm else f"{notes} note{'s' * (notes > 1)}"
        return ", ".join(part for part in (f"{failed} failed" if failed else "", noted, f"{ok} OK" if ok else "")
                         if part)


def word(report: dict) -> tuple[str, str]:
    """The largest word of a report, and which verdict it looks like. A normal note about heat looks like an OK."""
    status, code = report["verdict"]["status"], report["run"]["exit_code"]
    if code in (2, 3) or status == "NOT_CHECKED":
        return NOTHING, "NOT_CHECKED"
    if report["verdict"]["line"].startswith(reference.SYNTHETIC):       # a demo says nothing about any machine
        return MADE_UP, status
    if status == "FAIL":
        return ATTENTION, "FAIL"
    if status == "OK" or only_the_usual_heat(report):
        return HEALTHY, "OK"
    return LOOK, "NOTE"


def only_the_usual_heat(report: dict) -> bool:
    """One note, it's COOL-03, and engine/reference.py calls it calm."""
    noted = [test["id"] for test in report["tests"] if test["status"] in ("NOTE", "FAIL")]
    return noted == ["COOL-03"] and bool(reference.banner(report)[1])


WHOLE = ("L1_SMOKE", "L3_SOAK", "L4_BURN_IN")       # a report of one part doesn't speak for the whole device


def _took(seconds: float) -> str:
    return f"{seconds:.0f}s" if seconds < 120 else f"{seconds / 60:.0f} min" if seconds < 7200 else \
        f"{seconds / 3600:.1f} h"


def headline(report: dict, noun: str = "") -> tuple[str, str]:
    """The verdict as a person would say it, and one calm line with how much stands behind it. No code of a test, and
    no name of one either: these are one tap away. The strict line never changes and stays in the proof.
    `noun` is what the device is called, if the report is too old to say it."""
    verdict, made_up = report["verdict"], report["verdict"]["line"].startswith(reference.SYNTHETIC)
    if report["run"]["exit_code"] in (2, 3):
        return verdict["line"], ""
    tests, kind = report["tests"], form_factor(report["machine"])
    device = device_noun(kind) if kind else noun or device_noun(None)
    judged = [test for test in tests if test["status"] in ORDER]
    if verdict["status"] == "NOT_CHECKED" or not judged:
        return "This check can't tell. No answer is better than a wrong one.", ""
    failed = sum(test["status"] == "FAIL" for test in judged)
    noted = [test["id"] for test in judged if test["status"] == "NOTE"]
    if reference.banner(report)[1]:             # the usual heat at peak load is no news
        noted.remove("COOL-03")
    if failed:
        told = f"{failed} hardware {'issue needs' if failed == 1 else 'issues need'} attention before running AI."
    elif noted:
        told = f"Your {device} works, with {len(noted)} {'thing' if len(noted) == 1 else 'things'} worth a look."
    elif report["run"]["level"] in WHOLE and verdict["ai_setup"] == "allowed":
        told = f"Your {device} is healthy and ready for offline AI."
    else:
        told = "Everything in this check is healthy."
    checks, faults = f"{len(judged)} check{'s' * (len(judged) > 1)}", report["detector_proof"]["faults"]
    took = _took(sum(test.get("seconds") or 0 for test in judged))
    passed = sum(test["status"] == "OK" for test in judged)
    line = f"{'All ' * (len(judged) > 1)}{checks} passed in {took}" if passed == len(judged) else \
        f"{checks}, none failed, in {took}" if not failed else f"{passed} of {checks} passed in {took}"
    if faults and all(fault["caught"] for fault in faults):
        line += f" · {len(faults)}/{len(faults)} self-tests verified"
    return (f"Example: {told[0].lower()}{told[1:]}" if made_up else told), line


def _ring(report: dict, name: str, what: str, parts: tuple[str, ...]) -> Ring:
    found = [test for test in report["tests"] if test["id"].split("-")[0] in parts]
    counts = tuple(sum(test["status"] == status for test in found) for status in ORDER)
    noted = [test["id"] for test in found if test["status"] == "NOTE"]
    return Ring(name, what, counts, noted == ["COOL-03"] and bool(reference.banner(report)[1]),
                any(test["status"] == "NOT_CHECKED" and test.get("applicable", True) for test in found))


def rings(report: dict) -> list[Ring]:
    said = ON_A_PHONE if form_factor(report["machine"]) in MOBILE else {}
    return [_ring(report, name, said.get(name, what), parts) for name, what, parts in RINGS]


def shown(found: list[Ring]) -> list[Ring]:
    """Without the parts that this device doesn't have, or that this run didn't touch: an empty ring looks like a fault.
    A part that gave no answer stays and says so. If nothing was judged at all, all of them stay."""
    return [one for one in found if one.judged or one.blocked] or found


def others(report: dict) -> list[Ring]:
    """The groups without a ring, if this run judged anything in them."""
    return [ring for name, parts in OTHERS if (ring := _ring(report, name, "", parts)).judged]
