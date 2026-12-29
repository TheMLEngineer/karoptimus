"""The Linux sensors, read from a small machine made of text files. Runs on every system."""

import pytest

from karoptimus.adapters.linux.sensors import PAGE, Sensors, card_source, link_errors
from karoptimus.engine.recorder import Filter


def write(folder, files):
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(content), encoding="utf-8")


@pytest.fixture
def small(tmp_path):
    write(tmp_path / "sys", {
        "class/hwmon/hwmon0/name": "acpitz", "class/hwmon/hwmon0/temp1_input": 27800,
        "class/hwmon/hwmon1/name": "coretemp", "class/hwmon/hwmon1/temp1_label": "Core 0",
        "class/hwmon/hwmon1/temp1_input": 50000, "class/hwmon/hwmon1/temp2_label": "Package id 0",
        "class/hwmon/hwmon1/temp2_input": 71000, "class/hwmon/hwmon1/temp2_crit": 100000,
        "class/hwmon/hwmon2/name": "board", "class/hwmon/hwmon2/fan1_label": "cpu_fan",
        "class/hwmon/hwmon2/fan1_input": 4800,
        "class/hwmon/hwmon3/name": "nvme", "class/hwmon/hwmon3/temp1_input": 45850,
        "class/hwmon/hwmon3/temp1_crit": 84850,
        "devices/system/cpu/cpu0/cpufreq/scaling_cur_freq": 4100000,
        "class/power_supply/ADP0/type": "Mains", "class/power_supply/ADP0/online": 1,
        "class/power_supply/BAT0/type": "Battery", "class/power_supply/BAT0/capacity": 60,
    })
    write(tmp_path / "proc", {
        "meminfo": "MemTotal: 32000000 kB\nMemAvailable: 16000000 kB\n", "vmstat": "pswpin 1000\n",
        "acpi/button/lid/LID0/state": "state:      open\n",
    })
    clock = [10.0]
    return Sensors(tmp_path / "sys", tmp_path / "proc", tmp_path, lambda: clock[0]), tmp_path, clock


def test_the_processor_is_read_from_the_sensor_for_the_whole_chip(small):
    look = small[0].cpu()
    assert look.values == {"temp_c": 71.0, "clock_mhz": 4100}
    assert look.missing == {"power_w": "NO_SENSOR"}
    assert (look.readings[0].device, look.readings[0].temp_limit_c) == ("cpu", 100.0)


def test_the_point_where_the_chip_switches_off_comes_only_from_its_own_zone(small):
    _, folder, _ = small
    write(folder / "sys/class/thermal", {
        "thermal_zone0/type": "acpitz", "thermal_zone0/trip_point_0_type": "critical",
        "thermal_zone0/trip_point_0_temp": 105000, "thermal_zone1/type": "x86_pkg_temp",
        "thermal_zone1/trip_point_0_type": "passive", "thermal_zone1/trip_point_0_temp": -274000})
    assert Sensors(folder / "sys", folder / "proc", folder).cpu().readings[0].shutdown_c is None
    write(folder / "sys/class/thermal", {"thermal_zone1/trip_point_1_type": "critical",
                                         "thermal_zone1/trip_point_1_temp": 115000})
    assert Sensors(folder / "sys", folder / "proc", folder).cpu().readings[0].shutdown_c == 115.0


def test_the_fans_are_asked_once_a_second_at_most(small):
    sensors, folder, clock = small
    assert sensors.fan().values == {"fan_rpm": 4800.0}
    write(folder / "sys", {"class/hwmon/hwmon2/fan1_input": 2400})
    clock[0] += 0.9
    assert sensors.fans() == {"cpu_fan": 4800.0} and sensors.fan().values == {"fan_rpm": 4800.0}
    clock[0] += 0.1
    assert sensors.fans() == {"cpu_fan": 2400.0}
    assert {source.name: source.every_s for source in sensors.sources()}["hwmon fans"] == 1.0


def test_battery_lid_and_memory_reach_the_watchdog(small):
    reading = small[0].machine().readings[0]
    assert (reading.charge_pct, reading.on_mains, reading.lid_closed) == (60, True, False)
    assert reading.memory_free_gb == pytest.approx(16.384)


def test_swapping_is_a_rate_and_the_first_look_has_none(small):
    sensors, folder, clock = small
    assert "swap_in_mb_s" not in sensors.machine().values
    write(folder / "proc", {"vmstat": "pswpin 2000\n"})
    clock[0] += 2
    assert sensors.machine().values["swap_in_mb_s"] == pytest.approx(1000 * PAGE / 1e6 / 2, abs=0.001)


def test_the_drive_tells_its_room_and_its_heat(small):
    room, heat = small[0].drive().readings
    assert 0 < room.drive_free_gb < room.drive_total_gb and not room.drive_read_only
    assert (heat.temp_c, heat.temp_limit_c) == (45.85, 84.85)


def test_an_empty_machine_gives_reasons_and_no_errors(tmp_path):
    sensors = Sensors(tmp_path / "sys", tmp_path / "proc", tmp_path)
    assert sensors.cpu().missing["temp_c"] == "NO_SENSOR"
    assert sensors.machine().missing["charge_pct"] == "NO_BATTERY"
    assert sensors.on_mains() is None and sensors.lid_closed() is None and sensors.fans() == {}


def test_link_errors_are_added_up(tmp_path):
    write(tmp_path, {"aer_dev_correctable": "RxErr 2\nTOTAL_ERR_COR 2\n", "aer_dev_fatal": "TOTAL_ERR_FATAL 1\n",
                     "aer_dev_nonfatal": "TOTAL_ERR_NONFATAL 3\n"})
    assert link_errors(tmp_path) == {"aer_correctable": 2, "aer_uncorrectable": 4}


def test_a_sleeping_card_is_not_woken_up(tmp_path):
    class Card:
        asked = 0

        def pci_address(self):
            return "card"

        def heat_limits(self):
            return type("Limits", (), {"stop_c": 97.0, "shutdown_c": 100.0})

        def look(self):
            self.asked += 1
            return {"temp_c": 50}, {}
    card = Card()
    write(tmp_path, {"bus/pci/devices/card/power/runtime_status": "suspended\n"})
    source = card_source(card, tmp_path)
    assert source.ask().values == {} and card.asked == 0
    write(tmp_path, {"bus/pci/devices/card/power/runtime_status": "active\n"})
    look = source.ask()
    assert look.values == {"temp_c": 50} and look.missing["aer_correctable"] == "NO_SENSOR"


def test_the_privacy_filter_keeps_model_names_and_removes_everything_personal():
    keep = ["Intel(R) Core(TM) i9-14900HX", "NVIDIA GeForce RTX 4090 Laptop GPU", "Linux 7.0.0-48-generic"]
    clean = Filter([], ["mustermann", "my-laptop"]).clean
    assert clean(keep) == keep
    for secret in ("MUSTERMANN", "my-laptop", "/home/someone/model.gguf", "S6XPNS0W123456F", "AB12-CD34-EF56"):
        assert secret.lower() not in clean({"cpu": f"a chip {secret} here"})["cpu"].lower()
