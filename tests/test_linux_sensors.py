"""The Linux sensors, read from a made-up /sys and /proc. So this runs on Windows and macOS, too."""

import pytest

from karoptimus.adapters import linux_sensors
from karoptimus.adapters.linux_sensors import LinuxSensors, graphics_source
from karoptimus.adapters.nvidia import Nvidia

FILES = {
    "sys/class/hwmon/hwmon0/name": "coretemp",
    "sys/class/hwmon/hwmon0/temp1_input": "61000", "sys/class/hwmon/hwmon0/temp1_label": "Package id 0",
    "sys/class/hwmon/hwmon0/temp1_crit": "100000", "sys/class/hwmon/hwmon0/temp1_max": "95000",
    "sys/class/hwmon/hwmon0/temp2_input": "55000", "sys/class/hwmon/hwmon0/temp2_label": "Core 0",
    "sys/class/hwmon/hwmon1/name": "nvme",
    "sys/class/hwmon/hwmon1/temp1_input": "48850", "sys/class/hwmon/hwmon1/temp1_crit": "86850",
    "sys/class/hwmon/hwmon2/name": "asus",
    "sys/class/hwmon/hwmon2/fan1_input": "2340", "sys/class/hwmon/hwmon2/fan1_label": "cpu_fan",
    "sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq": "3000000",
    "sys/devices/system/cpu/cpu1/cpufreq/scaling_cur_freq": "5000000",
    "sys/devices/system/cpu/cpu0/thermal_throttle/core_throttle_count": "5",
    "sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count": "7",
    "sys/class/power_supply/ADP0/type": "Mains", "sys/class/power_supply/ADP0/online": "1",
    "sys/class/power_supply/BAT0/type": "Battery", "sys/class/power_supply/BAT0/capacity": "60",
    "sys/class/power_supply/BAT0/power_now": "12500000", "sys/class/power_supply/BAT0/voltage_now": "15600000",
    "sys/class/power_supply/mouse/type": "Battery", "sys/class/power_supply/mouse/scope": "Device",
    "sys/class/power_supply/mouse/capacity": "3",
    "proc/stat": "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 1 1 1 1",
    "proc/meminfo": "MemTotal:       32000000 kB\nMemAvailable:   12000000 kB",
    "proc/vmstat": "pgpgin 5\npswpin 1000\npswpout 7",
    "proc/acpi/button/lid/LID0/state": "state:      open",
}


@pytest.fixture
def place(tmp_path, monkeypatch):
    for name, content in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(content, encoding="utf-8")
    monkeypatch.setattr(LinuxSensors, "drive_space", lambda self: (276.0, 378.0, 2014.0))
    return tmp_path


def sensors(place, clock=lambda: 0.0) -> LinuxSensors:
    return LinuxSensors(place / "sys", place / "proc", place, clock)


def test_the_processor(place):
    made = sensors(place)
    (place / "proc/stat").write_text("cpu  150 0 100 850 0 0 0 0 0 0\n", encoding="utf-8")
    look = made.cpu()
    assert look.values == {"temp_c": 61.0, "clock_mhz": 4000, "util_pct": 50.0, "fan_rpm": 2340.0, "throttle": []}
    assert look.missing == {"power_w": "NO_SENSOR"}
    assert (look.reading.device, look.reading.temp_c, look.reading.temp_limit_c) == ("cpu", 61.0, 95.0)


def test_a_brake_shows_only_while_its_counter_moves(place):
    made = sensors(place)
    (place / "sys/devices/system/cpu/cpu0/thermal_throttle/core_throttle_count").write_text("6")
    assert made.cpu().values["throttle"] == ["THERMAL"]
    assert made.cpu().values["throttle"] == []


def test_a_locked_file_and_a_missing_one_have_different_reasons(place, monkeypatch):
    locked = place / "energy_uj"
    locked.write_text("1")
    monkeypatch.setattr(linux_sensors.os, "access", lambda path, mode: path != locked)
    assert linux_sensors.reason(locked) == "PRIVILEGE"
    assert linux_sensors.reason(place / "nothing") == "NO_SENSOR"


def test_the_processors_power_asks_the_right_file(place, monkeypatch):
    """The real folder has a colon in its name, which Windows forbids. So this looks at the question only."""
    asked = []
    monkeypatch.setattr(linux_sensors, "reason", lambda path: asked.append(path.as_posix()) or "PRIVILEGE")
    assert sensors(place).cpu().missing["power_w"] == "PRIVILEGE"
    assert asked and asked[0].endswith("sys/class/powercap/intel-rapl:0/energy_uj")


def test_battery_drive_and_memory(place):
    made = sensors(place)
    battery, drive, machine = made.battery(), made.ssd(), made.machine()
    assert battery.values == {"charge_pct": 60.0, "power_w": 12.5}      # and not the mouse with its 3%
    assert (battery.reading.charge_pct, battery.reading.on_mains) == (60.0, True)
    assert (drive.reading.device, drive.reading.temp_c, drive.reading.temp_limit_c) == ("ssd0", 48.85, 86.85)
    assert machine.values == {"mem_used_gb": 20.48, "swap_in_mb_s": 0.0}
    assert (machine.reading.drive_free_gb, machine.reading.drive_unused_gb) == (276.0, 378.0)
    assert machine.reading.lid_closed is False


def test_the_lid_and_the_plug(place):
    (place / "proc/acpi/button/lid/LID0/state").write_text("state:      closed")
    (place / "sys/class/power_supply/ADP0/online").write_text("0")
    made = sensors(place)
    assert made.machine().reading.lid_closed is True and made.on_mains() is False


def test_swap_is_a_rate(place):
    now = [0.0]
    made = sensors(place, lambda: now[0])
    made.machine()
    pages = 1000 + 50_000_000 // linux_sensors.mmap.PAGESIZE
    (place / "proc/vmstat").write_text(f"pswpin {pages}")
    now[0] = 2.0
    assert made.machine().values["swap_in_mb_s"] == pytest.approx(25, abs=0.1)


def test_a_machine_without_anything_makes_nothing_up(tmp_path, monkeypatch):
    monkeypatch.setattr(LinuxSensors, "drive_space", lambda self: (276.0, 378.0, 2014.0))
    made = sensors(tmp_path)
    look = made.cpu()
    assert look.values == {} and set(look.missing.values()) == {"NO_SENSOR"} and look.reading.temp_c is None
    assert made.ssd() is None and made.battery() is None and made.lid_closed() is None
    assert made.on_mains() is True      # no battery at all: a desktop
    assert made.machine().missing == {"mem_used_gb": "NO_SENSOR", "swap_in_mb_s": "NO_SENSOR"}


# ---- The card, with a stand-in for pynvml ----

class FakeNvml:
    class NVMLError(Exception):
        pass

    class NVMLError_NotSupported(NVMLError):
        pass

    class NVMLError_NoPermission(NVMLError):
        pass

    NVML_TEMPERATURE_GPU = NVML_CLOCK_SM = NVML_VOLATILE_ECC = 0
    NVML_CLOCK_MEM = NVML_MEMORY_ERROR_TYPE_UNCORRECTED = 1
    NVML_MEMORY_ERROR_TYPE_CORRECTED = 0
    NVML_TEMPERATURE_THRESHOLD_SHUTDOWN, NVML_TEMPERATURE_THRESHOLD_SLOWDOWN = 0, 1
    NVML_TEMPERATURE_THRESHOLD_GPU_MAX = 3
    nvmlClocksThrottleReasonSwPowerCap = 4
    nvmlClocksThrottleReasonHwSlowdown = 8
    nvmlClocksThrottleReasonSwThermalSlowdown = 32
    nvmlClocksThrottleReasonHwThermalSlowdown = 64
    nvmlClocksThrottleReasonHwPowerBrakeSlowdown = 128
    bits = 0

    def nvmlDeviceGetTemperature(self, card, kind):
        return 60

    def nvmlDeviceGetTemperatureThreshold(self, card, kind):
        return {0: 100, 1: 97, 3: 105}[kind]

    def nvmlDeviceGetPowerUsage(self, card):
        return 135_665

    def nvmlDeviceGetClockInfo(self, card, kind):
        return (2295, 9001)[kind]

    def nvmlDeviceGetTotalEccErrors(self, card, kind, count):
        raise self.NVMLError_NotSupported("Not Supported")

    def nvmlDeviceGetPcieReplayCounter(self, card):
        raise self.NVMLError_NoPermission("no")

    def nvmlDeviceGetCurrentClocksThrottleReasons(self, card):
        return self.bits


@pytest.fixture
def nvidia() -> Nvidia:
    made = Nvidia.__new__(Nvidia)
    made._nv, made._card = FakeNvml(), None
    return made


def test_what_the_card_does_not_offer_gets_a_reason_and_no_exception(nvidia):
    values, missing = nvidia.sample()
    assert values == {"temp_c": 60, "power_w": 135.665, "clock_mhz": 2295, "mem_clock_mhz": 9001, "throttle": []}
    assert missing["ecc_corrected"] == missing["ecc_uncorrected"] == "NO_SENSOR"
    assert missing["pcie_replays"] == "PRIVILEGE"
    assert missing["pcie_gen"] == "NO_SENSOR"       # the stand-in doesn't know the question at all


@pytest.mark.parametrize("bits, names", [
    (0, []), (1, []), (4, ["POWER_CAP"]), (8, ["HW_BRAKE"]), (128, ["HW_BRAKE"]), (32, ["THERMAL"]),
    (64 + 4, ["POWER_CAP", "THERMAL"])])
def test_the_brakes_of_the_card(nvidia, bits, names):
    nvidia._nv.bits = bits      # 1 only says that the card has nothing to do
    assert nvidia.brakes() == (names, None)


def test_the_lowest_heat_limit_counts(nvidia):
    assert nvidia.heat_limit_c() == 97.0


def test_a_sleeping_card_is_not_woken_up(nvidia, tmp_path):
    (tmp_path / "power").mkdir()
    status = tmp_path / "power/runtime_status"
    (tmp_path / "aer_dev_correctable").write_text("RxErr 2\nTOTAL_ERR_COR 2\n")
    source = graphics_source(nvidia, tmp_path)
    status.write_text("suspended\n")
    assert source.read() is None
    status.write_text("active\n")
    look = source.read()
    assert look.values["aer_correctable"] == 2 and look.missing["aer_uncorrectable"] == "NO_SENSOR"
    assert (look.reading.device, look.reading.temp_limit_c) == ("gpu0", 97.0)

