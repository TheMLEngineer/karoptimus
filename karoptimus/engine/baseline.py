"""The best day of this machine, as one number that a single lucky run can't push up."""

import math
import statistics
from collections.abc import Iterable


def baseline_ref(clean_runs: Iterable[float], higher_is_better: bool = True) -> float | None:
    """The median of the three best clean runs. With one or two runs, the best one. Without any, None.

    Which runs are clean is written in section 5 of the spec. None means NOT_CHECKED:NO_BASELINE, or the marks for
    the first day where a test has them.
    """
    best = sorted((value for value in clean_runs if math.isfinite(value) and value > 0), reverse=higher_is_better)[:3]
    if not best:
        return None
    return statistics.median(best) if len(best) == 3 else best[0]
