"""Ceilings from physics, a device against itself, and one machine among its peers."""

import pytest
from conftest import SLOT

from karoptimus.contracts.types import Measurement, Provenance, Verdict
from karoptimus.probe import capabilities, judge, physics, soak
from karoptimus.probe.drivers import desktop_linux, desktop_win_mac
from karoptimus.registry import load


@pytest.mark.parametrize("generation, lanes, gb_s", [(3, 16, 15.754), (4, 8, 15.754), (4, 16, 31.508), (5, 16, 63.015),
                                                     (1, 1, 0.25)])
def test_the_link_from_its_generation_and_lanes(generation, lanes, gb_s):
    assert physics.link_gb_s(generation, lanes) == pytest.approx(gb_s, rel=0.001)


def test_an_unknown_link_has_no_ceiling():
    assert physics.link_gb_s(9, 16) is None and physics.link_gb_s(4, 0) is None


def test_the_order_of_the_sources():
    assert physics.ceiling(576, 500, 400, [1, 2, 3]) == (576, "silicon_register")
    assert physics.ceiling(None, 500, 400) == (500, "specs_json")
    assert physics.ceiling(None, None, 400, [1, 2, 3]) == (400, "self_soak_10s")
    assert physics.ceiling(peers=[1, 9, 2]) == (2, "fleet_peer_median")
    assert physics.ceiling(peers=[1, 9]) == physics.ceiling() == (None, "")


def test_a_device_against_its_own_best_ten_seconds():
    steady, tired = soak.judge_steps([100, 99, 98, 99], 10), soak.judge_steps([100, 100, 95, 80, 80, 80], 10)
    assert not steady.slowed and tired.slowed and tired.kept == 0.8
    assert not soak.judge_steps([100, 86, 86, 86], 10).slowed
    with pytest.raises(ValueError):
        soak.judge_steps([1, 1], 10)


def test_a_soak_counts_what_somebody_else_does():
    now, done = [0.0], [0.0]

    def wait(seconds):
        now[0] += seconds
        done[0] += seconds * (10 if now[0] <= 60 else 7)
    found = soak.run(lambda: done[0], wait, clock=lambda: now[0])
    assert (found.peak, found.sustained, found.seconds) == (10, 7, 120) and found.slowed


def one(value, unit="GB/s", verdict=Verdict.PASS, test="VRAM-04"):
    return Measurement(test, "memory", "Speed", value, unit, verdict, Provenance.EMPIRICAL_SOAK, "wgpu")


def verdicts(values, unit="GB/s", test="VRAM-04"):
    found = judge.outliers({str(place): [one(value, unit, test=test)] for place, value in enumerate(values)})
    return "".join(measured[0].verdict[0] for measured in found.values())


@pytest.mark.parametrize("values, unit, told", [
    ([500, 505, 498], "GB/s", "PPP"), ([500, 505, 420], "GB/s", "PPN"), ([500, 505, 300], "GB/s", "PPF"),
    ([500, 505, 900], "GB/s", "PPP"), ([500, 300], "GB/s", "PP"), ([60, 61, 85], "°C", "PPN"),
    ([60, 61, 40], "°C", "PPP"), ([500] * 9 + [450], "GB/s", "P" * 9 + "N"), ([0, 0, 0], "count", "PPP")])
def test_one_machine_among_its_peers(values, unit, told):
    assert verdicts(values, unit) == told


@pytest.mark.parametrize("test, unit, values, told", [
    ("COOL-04", "C/W", [0.30, 0.31, 0.50], "PPN"), ("COOL-04", "C/W", [0.30, 0.31, 0.15], "PPP"),
    ("TRAIN-05", "ratio", [1.0, 1.01, 1.4], "PPN"), ("TRAIN-05", "ratio", [1.0, 1.01, 0.6], "PPP"),
    ("CPU-04", "ratio", [0.9, 0.9, 0.7], "PPN"), ("CPU-04", "ratio", [0.9, 0.9, 1.2], "PPP"),
    ("COOL-03", "°C", [18, 18, 30], "PPP"), ("COOL-03", "°C", [18, 20, 12], "PPP"),
    ("COOL-03", "°C", [18, 19] * 5 + [4], "P" * 10 + "N"), ("VRAM-01", "GB", [10.8, 10.1, 7.0], "PPP"),
    ("VRAM-01", "GB", [10.8, 10.8, 7.0], "PPN"), ("AI-04", "ratio", [0.05, 0.06, 0.09], "PPP")])
def test_a_number_is_compared_on_its_own_bad_side(test, unit, values, told):
    assert verdicts(values, unit, test) == told


def test_the_bad_side_is_the_one_of_the_marks():
    """Every check whose first number has a mark. More degrees left are always better, though a mark asks for them:
    it looks for a brake that came without need."""
    seen, wrong = 0, []
    for test in load.installed()["tests"]:
        first = next((metric for metric in test["plant"]["metrics"] if type(metric["value"]) in (int, float)), None)
        ops = {part["op"] for mark in test["marks"] for part in mark["all"]
               if first and part["metric"] == first["name"] and type(part["value"]) in (int, float)}
        if len(ops) != 1 or ops <= {"==", "!="} or first["name"] == "margin_c":
            continue
        seen += 1
        if judge.less_is_better(test["id"], {"C": "°C"}.get(first["unit"], first["unit"])) != (ops <= {">", ">="}):
            wrong.append(test["id"])
    assert seen > 40 and not wrong


def test_peers_never_make_a_fault_smaller():
    nodes = {str(place): [one(500, verdict=Verdict.FAIL if place == 1 else Verdict.PASS)] for place in range(4)}
    found = judge.outliers(nodes)
    assert found["1"][0].verdict is Verdict.FAIL and found["0"][0].baseline_source == "fleet_peer_median"


def test_sysfs_is_read_without_guessing(tmp_path):
    def put(path, text):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    put("class/thermal/thermal_zone0/temp", "54000\n")
    put("class/thermal/thermal_zone0/type", "x86_pkg_temp\n")
    put("class/thermal/thermal_zone1/temp", "0\n")
    card = f"bus/pci/devices/{SLOT}/"
    for name, text in {"class": "0x030000", "current_link_width": "8", "max_link_width": "16",
                       "current_link_speed": "16.0 GT/s PCIe", "max_link_speed": "16.0 GT/s PCIe",
                       "aer_dev_correctable": "RxErr 3\nTOTAL_ERR_COR 3\n",
                       "aer_dev_fatal": "TOTAL_ERR_FATAL 0\n"}.items():
        put(card + name, text)
    put("devices/system/edac/mc/mc0/ce_count", "2")
    put("devices/system/edac/mc/mc0/ue_count", "1")
    assert desktop_linux.temperatures_c(tmp_path) == {"x86_pkg_temp:thermal_zone0": 54.0}
    assert desktop_linux.links(tmp_path) == {SLOT: {"lanes_now": 8, "lanes_max": 16, "gen_now": 4, "gen_max": 4}}
    assert desktop_linux.link_errors(tmp_path) == {SLOT: {"correctable": 3, "fatal": 0}}
    assert desktop_linux.memory_errors(tmp_path) == {"mc0": {"corrected": 2, "uncorrected": 1}}
    assert desktop_linux.temperatures_c(tmp_path / "no") == desktop_linux.links(tmp_path / "no") == {}


def test_windows_and_macos_tell_in_words():
    assert desktop_win_mac.windows_drives(lambda _: '{"FriendlyName":"Disk","HealthStatus":1}') == {"Disk": "warning"}
    told = '{"SPDisplaysDataType":[{"sppci_model":"Apple M3","spdisplays_mtlgpufamilysupport":"spdisplays_metal3"}]}'
    assert desktop_win_mac.mac_graphics(lambda _: told) == {"Apple M3": True}
    assert desktop_win_mac.windows_drives(lambda _: "nonsense") == desktop_win_mac.mac_graphics(lambda _: None) == {}


def test_what_may_be_read_is_asked_first(tmp_path):
    assert capabilities.readable(tmp_path / "none") == "no (not there)"
    told = capabilities.of_android(36, (4e9, 8e9, False), None, tmp_path)
    assert told == {"sdk": "36", "memory_info": "8.0 GB, 4.0 GB free", "thermal_files": "no (EACCES)",
                    "thermal_headroom": "no (answers 0.0 or NaN)"}
    assert set(capabilities.of_desktop()) >= {"admin", "nvml", "rocm"}
    assert set(capabilities.of_server(tmp_path)) == {"dcgm", "edac", "pcie_aer", "infiniband"}
