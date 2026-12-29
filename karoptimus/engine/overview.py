"""The whole report in one word and four rings. The numbers with their usual range come from engine/glance.py.

Pure and offline like engine/reference.py, and it judges nothing either. The strict verdict stays in the report, and
whoever shows this shows that verdict too. No test is left out: what belongs to no ring stands in `others`.
"""

from dataclasses import dataclass

from karoptimus.engine import reference

RINGS = (("Compute", "Processor, graphics, links and AI", ("CPU", "GPU", "PCIE", "AI", "TRAIN")),
         ("Memory", "System and graphics memory", ("RAM", "VRAM")),
         ("Thermals", "Heat, fans and power", ("COOL", "PWR")),
         ("Storage", "The drive", ("SSD",)))
OTHERS = (("System", ("SYS",)), ("Network", ("NIC",)), ("Everything at once", ("MIX",)))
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
            return "Not in this run"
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


def _ring(report: dict, name: str, what: str, parts: tuple[str, ...]) -> Ring:
    found = [test for test in report["tests"] if test["id"].split("-")[0] in parts]
    counts = tuple(sum(test["status"] == status for test in found) for status in ORDER)
    noted = [test["id"] for test in found if test["status"] == "NOTE"]
    return Ring(name, what, counts, noted == ["COOL-03"] and bool(reference.banner(report)[1]))


def rings(report: dict) -> list[Ring]:
    return [_ring(report, *one) for one in RINGS]


def others(report: dict) -> list[Ring]:
    """The groups without a ring, if this run judged anything in them."""
    return [ring for name, parts in OTHERS if (ring := _ring(report, name, "", parts)).judged]
