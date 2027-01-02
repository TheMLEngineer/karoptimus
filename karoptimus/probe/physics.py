"""What a chip could reach at most, worked out from what the chip says about itself. No list of cards is in here.

The order is always the same: the chip's own registers, the shared specs, ten seconds of its own peak, the other
machines of a fleet. The first one that has an answer is taken, and its name goes into the report.
"""

import statistics

REGISTER, SPECS, OWN_PEAK, PEERS = "silicon_register", "specs_json", "self_soak_10s", "fleet_peer_median"
SAID = {REGISTER: "Rated speed from the card itself", SPECS: "Rated speed from the page of its maker"}    # in a report
TRANSFERS_PER_CLOCK = 2     # the driver reports half of the effective rate, for GDDR and for HBM
# One lane and direction in billions of transfers per second, and the share that its line code leaves for data
LANE = {1: (2.5, 8 / 10), 2: (5, 8 / 10), 3: (8, 128 / 130), 4: (16, 128 / 130), 5: (32, 128 / 130),
        6: (64, 242 / 256)}


def memory_gb_s(clock_mhz: float, bus_bits: int) -> float:
    """Effective rate in Gbit/s of one line, times the lines, in bytes."""
    return clock_mhz / 1000 * TRANSFERS_PER_CLOCK * bus_bits / 8


def link_gb_s(generation: int, lanes: int) -> float | None:
    """The most that a PCIe link can carry in one direction, before the headers of its packets."""
    if generation not in LANE or lanes < 1:
        return None
    transfers, share = LANE[generation]
    return transfers * share * lanes / 8


def ceiling(register: float | None = None, listed: float | None = None, own_peak: float | None = None,
            peers: list[float] | None = None) -> tuple[float | None, str]:
    """What to compare a speed with, and where that comes from. Fewer than three machines have no middle."""
    middle = statistics.median(peers) if peers and len(peers) >= 3 else None
    return next(((value, source) for value, source in
                 ((register, REGISTER), (listed, SPECS), (own_peak, OWN_PEAK), (middle, PEERS)) if value), (None, ""))


def rated_memory(gpu: object, listed: float | None) -> tuple[float | None, str]:
    """The rated speed of a card's memory. `gpu` is anything that can tell its clock and the width of its bus."""
    ask = getattr(gpu, "memory_bus", None)
    found = ask() if ask else None
    return ceiling(round(memory_gb_s(*found), 1) if found else None, listed)
