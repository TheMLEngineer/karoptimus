"""Made-up values for the demo and the tests. Nothing here was measured, and every line says SYNTHETIC."""

from karoptimus.adapters.base import Adapter, Measurement

LABEL = "SYNTHETIC"

# One set of values per test that crosses no mark.
CLEAN = {
    "PWR-01": {"on_mains": True, "power_saver": False},
    "PWR-02": {"charge_change_pct": 0},
    "PWR-03": {"mismatches": 0, "resets": 0},
    "PWR-04": {"capacity_ratio": 0.93},
    "PWR-05": {"mismatches": 0, "resets": 0},
    "COOL-01": {"hot_speed_ratio": 0.94},
    "COOL-02": {"rise_c": 0.3, "throttled": False},
    "COOL-03": {"hw_brake": False, "margin_c": 18, "any_brake": False},
    "COOL-04": {"heat_resistance_vs_best": 1.04},
    "COOL-05": {"thermal_brake": False, "margin_c": 18},
    "COOL-06": {"weakest_fan_ratio": 1.8},
    "CPU-01": {"mismatches": 0},
    "CPU-02": {"mismatches": 0},
    "CPU-03": {"mismatches": 0},
    "CPU-04": {"clock_ratio": 1.2},
    "CPU-05": {"slowest_core_ratio": 1.03},
    "CPU-06": {"mismatches": 0},
    "GPU-01": {"wrong_products": 0},
    "GPU-02": {"mismatches": 0},
    "GPU-03": {"ulp_error_over_limit": 0.5},
    "GPU-04": {"mismatches": 0, "device_lost": 0},
    "GPU-05": {"error_over_limit": 0.2},
    "RAM-01": {"mismatched_bits": 0},
    "RAM-02": {"mismatched_bits": 0},
    "RAM-03": {"mismatches": 0},
    "RAM-04": {"bandwidth_ratio": 0.80},
    "RAM-05": {"swap_in_mb_s": 0},
    "VRAM-01": {"headroom_gb": 1.6},
    "VRAM-02": {"mismatched_bits": 0},
    "VRAM-03": {"mismatched_bits": 0},
    "VRAM-04": {"bandwidth_ratio": 0.86},
    "VRAM-05": {"block_slowdown": 1.2, "slowdown_at_share_of_free": 1.0},
    "SSD-01": {"critical_warning": 0, "media_errors": 0, "spare_margin_pct": 90, "percentage_used": 3},
    "SSD-02": {"sha256_equal": True},
    "SSD-03": {"mismatches": 0},
    "SSD-04": {"bus": "nvme", "read_gb_s": 2.8, "old_over_fresh": 0.97},
    "SSD-05": {"p99_ms": 0.4},
    "SSD-06": {"round_spread": 0.08, "round_trend": 0.03},
    "PCIE-01": {"lanes_ratio": 1.0, "gen_ratio": 1.0},
    "PCIE-02": {"mismatches": 0},
    "PCIE-03": {"to_card_ratio": 0.84, "from_card_ratio": 0.82},
    "PCIE-04": {"new_replays": 0, "new_aer_correctable": 0, "new_aer_uncorrectable": 0},
    "PCIE-05": {"sha256_equal": True},
    "NIC-01": {"sha256_equal": True},
    "NIC-02": {"sha256_equal": True},
    "NIC-03": {"lost_pings": 0},
    "NIC-04": {"open_listeners": 0},
    "NIC-05": {"outside_connections": 0},
    "SYS-01": {"layers_on_card_ratio": 1.0, "vram_says_fits": True, "on_chosen_chip": True},
    "SYS-02": {"hardware_errors_30d": 0, "hard_resets_30d": 0},
    "SYS-03": {"corrected_errors": 0, "uncorrected_errors": 0},
    "SYS-04": {"device_lost": 0},
    "SYS-05": {"unclean_starts": 0},
    "SYS-06": {"changed_items": 0, "clock_skew_abs_s": 0.4},
    "AI-01": {"forecast_ratio": 0.98, "share_of_limit": 0.61},
    "AI-02": {"distinct_outputs": 1},
    "AI-03": {"kl_divergence": 0.004},
    "AI-04": {"speed_spread": 0.05, "ttft_spread": 0.12, "memory_back": True},
    "AI-05": {"forecast_ratio": 0.91, "on_card": True},
    "AI-06": {"longest_gap_s": 0.2},
    "AI-07": {"complete_answers": 4},
    "TRAIN-01": {"sha256_equal": True},
    "TRAIN-02": {"overflow": False},
    "TRAIN-03": {"non_finite_values": 0, "step_time_drift": 0.02, "mem_net_growth_mib": 12.0,
                 "mem_growth_ratio": 0.006, "mem_slope_mib_per_min": 0.4, "mem_slope_r2": 0.1},
    "TRAIN-04": {"rel_l2_grad_diff": 0.001, "all_finite": True},
    "TRAIN-05": {"step_time_ratio": 1.03},
    "MIX-01": {"mismatches": 0},
    "MIX-02": {"same_tokens": True, "longest_pause_s": 0.6},
    "MIX-03": {"mismatches": 0, "hot_speed_ratio": 0.93},
    "MIX-04": {"ended": True},
    "MIX-05": {"errors": 0},
}

# The demo tells a small story: another program holds graphics memory, and the made-up laptop has no fan.
STORY = {
    "VRAM-01": Measurement([{"name": "headroom_gb", "value": -0.4, "unit": "GB", "limit": ">= 0"}]),
    "COOL-06": Measurement(reason_code="NO_FAN"),
}

MACHINE = {"id": LABEL, "os": LABEL, "cpu": LABEL, "ram_gb": 32, "gpus": [{"name": LABEL, "vram_gb": 16}],
           "drivers": {"gpu": LABEL}}


class MockReplay:
    """Answers from the table above. Useful for the demo, never for a real machine."""

    name = LABEL

    def __init__(self, catalog: dict, story: dict[str, Measurement] | None = None):
        self._tests = {test["id"]: test for test in catalog["tests"]}
        self._story = STORY if story is None else story

    def plant(self, test_id: str) -> Measurement:
        return Measurement(self._tests[test_id]["plant"]["metrics"], 1, f"{LABEL}: planted, made-up values",
                           simulated=True)

    def measure(self, test_id: str) -> Measurement:
        told = self._story.get(test_id)
        if told and told.reason_code:
            return Measurement(reason_code=told.reason_code, simulated=True)
        units = {metric["name"]: metric["unit"] for metric in self._tests[test_id]["plant"]["metrics"]}
        metrics = told.metrics if told else [{"name": name, "value": value, "unit": units.get(name, "nats")}
                                             for name, value in CLEAN[test_id].items()]
        return Measurement(metrics, 30, f"{LABEL}: made-up values, 0 s on real hardware",
                           simulated=True)

    def sample(self, test_id: str) -> dict:
        return {"source": LABEL, "device": "cpu", "period_ms": 1000, "fresh": True, "simulated": True,
                "values": {"temp_c": 61.0, "power_w": 28.0}}


def play(recorder, catalog: dict, adapter: Adapter, test_ids: list[str]) -> None:
    """Writes a made-up run: each test with its plant first. The real runner comes with Milestone 2."""
    classes = {test["id"]: test["plant"]["fault_class"] for test in catalog["tests"]}
    for test_id in test_ids:
        recorder.begin(test_id)
        real = adapter.measure(test_id)
        if real.reason_code is None:
            plant = adapter.plant(test_id)
            recorder.measure("plant", test_id, plant.metrics, classes[test_id], adapter=adapter.name, **plant.fields())
        recorder.sample(test_id, **adapter.sample(test_id))
        recorder.measure("real", test_id, real.metrics, adapter=adapter.name, **real.fields())
        recorder.end(test_id)
