"""Phase 8: many servers over SSH. There is no server here. `ssh` is a small program that plays one, and the BMCs are
files with made-up values in the public shape of Redfish. What a real rack does is still to be tried by somebody."""

import asyncio
import copy
import http.client
import io
import json
import random
import socket
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import ROOT, SLOT
from test_gui_state import demo, window  # noqa: F401
from test_phone_window import app  # noqa: F401
from test_ui_geometry import words

from karoptimus.contracts import ocptv_codec
from karoptimus.contracts.types import Measurement, Provenance, Verdict
from karoptimus.probe.drivers import desktop_linux, server_oob
from karoptimus.runtime import fleet
from karoptimus.runtime.cancel import CancellationToken, Cancelled
from karoptimus.runtime.karo import bind_facts
from karoptimus.runtime.store import FLEET, LOCAL, Store
from karoptimus.shells import cli, live

NOW = datetime(2026, 12, 31, tzinfo=UTC)
SHELF = """fleet_id = "lab"
max_concurrent_per_rack = 2
"""


def shelf(racks: int = 2, nodes: int = 4, more: str = "") -> str:
    return SHELF + "".join(f'[[racks]]\nid = "r{rack}"\n' + "".join(
        f'[[racks.nodes]]\nssh_host = "gpu-{rack}{node}"\nssh_user = "probe"\n{more}' for node in range(nodes))
        for rack in range(racks))


def value(number: float, verdict=Verdict.PASS, unit="GB/s", test="VRAM-04") -> Measurement:
    return Measurement(test, "memory", "Speed", number, unit, verdict, Provenance.EMPIRICAL_SOAK, "wgpu")


def told(*found: Measurement, kind: str = "8x card") -> bytes:
    return ocptv_codec.write(list(found), machine_id="x", version="2.0.0", command="karo probe", platform=(
        fleet.KIND + kind,), timestamp="2026-12-31T00:00:00Z")


class Servers:
    """Answers in place of ssh, and counts who works at the same time."""

    def __init__(self, answers=None, wait: float = 0.0):
        self.answers, self.wait = answers or {}, wait
        self.now: dict[tuple[str, bool], int] = {}
        self.most: dict[tuple[str, bool], int] = {}
        self.asked: list[tuple[str, bool]] = []

    async def __call__(self, command: list[str], seconds: float):
        host, load = command[command.index("--") + 1], "--load" in command
        key = (host[:5], load)
        self.asked.append((host, load))
        self.now[key] = self.now.get(key, 0) + 1
        self.most[key] = max(self.most.get(key, 0), self.now[key])
        try:
            await asyncio.sleep(self.wait)
        finally:
            self.now[key] -= 1
        usual = told(value(500.0)) if load else told(value(0, unit="count", test="AER"))
        answer = self.answers.get((host, load), usual)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, tuple) else (0, answer, "")


@pytest.fixture
def store(tmp_path):
    made = Store(tmp_path / "k.db", "me")
    yield made
    made.close()


def go(store: Store, servers, text: str = "", load: str = "l1", **more) -> list[fleet.Done]:
    return asyncio.run(fleet.check(fleet.read_inventory(text or shelf()), store, store.path.parent, load,
                                   runner=servers, now=lambda: NOW, **more))


# ---- The list of servers ----

def test_the_list_is_read_as_it_stands():
    found = fleet.read_inventory(shelf(1, 1, 'redfish_url = "https://192.0.2.7"\n') + 'name = "one"\n')
    assert found == fleet.Inventory("lab", (fleet.Node("one", "r0", "gpu-00", "probe", "https://192.0.2.7"),), 2)
    assert fleet.read_inventory('fleet_id="a"\n[[racks]]\nid="r"\n[[racks.nodes]]\nssh_host="b"').per_rack == 4


@pytest.mark.parametrize("text, why", [
    ("", "fleet_id|1 to"), ("a = [", "no TOML"), (SHELF, "has 0"), (shelf() + 'password = "x"\n', "never belong"),
    (shelf(1, 1).replace("gpu-00", "-oProxyCommand=evil"), "ssh_host"),
    (shelf(1, 1).replace("gpu-00", "a b; reboot"), "ssh_host"), (shelf(1, 1).replace("probe", "root"), "root"),
    (shelf(1, 1).replace("probe", "-l"), "ssh_user"), (shelf(1, 1).replace('"lab"', '"../up"'), "fleet_id"),
    ('command = "karo; reboot"\n' + shelf(1, 1), "command"), ("racks = 3", "list of tables"),
    (shelf(1, 1).replace("= 2", "= 0"), "max_concurrent"), (shelf(1, 1).replace("= 2", "= true"), "max_concurrent"),
    (shelf(1, 1) + shelf(1, 1).removeprefix(SHELF), "same id"),
    (shelf(1, 1) + '[[racks.nodes]]\nssh_host = "gpu-00"\n', "same name"),
    (shelf(1, 1) + '[[racks.nodes]]\nssh_host = "gpu-01"\nname = "GPU-00"\n', "same name"),
    (shelf(1, 1) + '[[racks.nodes]]\nssh_host = "gpu-00"\nname = "other"\n', "double the load"),
    (shelf(1, 1, 'redfish_url = "http://192.0.2.7"\n'), "https"),
    (shelf(1, 1, 'redfish_url = "https://me:secret@bmc.example.org"\n'), "no password"),
    (shelf(1, 1, 'redfish_url = "https://192.0.2.7/redfish/v1"\n'), "No path"),
    (shelf(1, 1, "redfish_url = 7\n"), "gpu-00")])
def test_a_list_that_could_do_harm_is_refused(text, why):
    with pytest.raises(fleet.InventoryError, match=why):
        fleet.read_inventory(text)


def test_ssh_asks_nobody_and_trusts_no_unknown_server():
    inventory = fleet.read_inventory(shelf(1, 1))
    command = fleet.call(inventory, inventory.nodes[0], "l1")
    assert {"BatchMode=yes", "StrictHostKeyChecking=yes", "ClearAllForwardings=yes", "ForwardAgent=no",
            "ForwardX11=no", "PermitLocalCommand=no"} <= set(command)
    assert command[command.index("--"):] == ["--", "gpu-00", "karo", "probe", "--ocptv", "--until-input-ends", "--load",
                                             "l1"]
    assert "--load" not in fleet.call(inventory, inventory.nodes[0])


# ---- The rounds ----

def test_all_are_read_at_once_and_only_a_few_of_a_rack_get_load(store):
    servers = Servers(wait=0.05)
    nodes = go(store, servers)
    assert [one.node.name for one in nodes] == [f"gpu-{rack}{node}" for rack in range(2) for node in range(4)]
    assert servers.most[("gpu-0", False)] == servers.most[("gpu-1", False)] == 4
    assert servers.most[("gpu-0", True)] == servers.most[("gpu-1", True)] == 2
    assert [load for _, load in servers.asked] == [False] * 8 + [True] * 8
    assert {one.verdict for one in nodes} == {"PASS"}
    rows = store.runs(FLEET, "lab")
    assert len(rows) == 8 and len(store.runs(FLEET, "lab", "r1")) == 4
    assert all(Path(row.bundle_path).read_bytes() == told(value(500.0)) for row in rows)


def test_a_fleet_that_is_only_read_gets_no_load(store):
    servers = Servers()
    go(store, servers, load="")
    assert len(servers.asked) == 8 and not any(load for _, load in servers.asked)
    with pytest.raises(ValueError, match="l1, l3"):
        go(store, servers, load="l4")


def test_a_server_that_failed_or_is_gone_gets_no_load_on_top(store):
    servers = Servers({("gpu-00", False): told(value(1, Verdict.FAIL, "count", "ECC-01")),
                       ("gpu-01", False): (255, b"", "ssh: connect to host gpu-01 port 22: No route to host"),
                       ("gpu-02", False): TimeoutError(), ("gpu-03", True): (1, told(value(5.0))[:-300], "")})
    nodes = go(store, servers, shelf(1, 4))
    assert [load for host, load in servers.asked if host != "gpu-03"] == [False] * 3
    assert [one.verdict for one in nodes] == ["FAIL", "UNAVAILABLE", "UNAVAILABLE", "UNAVAILABLE"]
    said = "\n".join(fleet.lines(fleet.read_inventory(shelf(1, 4)), nodes))
    assert "wasn't reached" in said and "took too long" in said and "broke off" in said
    assert all(not json.loads(row.summary_json)["is_healthy"] for row in store.runs(FLEET, "lab"))


@pytest.mark.parametrize("code, words, calm", [
    (255, "Host key verification failed.", "doesn't know the server's key"),
    (127, "karo: not found", "isn't installed"),
    (255, "probe@gpu: Permission denied (publickey).", "refused the login"), (0, "", "broke off")])
def test_each_trouble_has_its_own_words(store, code, words, calm):
    (one,) = go(store, Servers({("gpu-00", False): (code, b"", words)}), shelf(1, 1))
    assert calm in fleet.shown(one.odd[0])


# ---- Compared with each other ----

def test_the_slow_one_of_three_twins_stands_out(store):
    slow = {(f"gpu-0{number}", True): told(value(speed)) for number, speed in enumerate((500.0, 400.0, 505.0, 498.0))}
    nodes = go(store, Servers(slow), shelf(1, 4))
    assert [one.verdict for one in nodes] == ["PASS", "NOTE", "PASS", "PASS"]
    odd = nodes[1].odd[0]
    assert (odd.baseline, odd.baseline_source) == (499.0, "fleet_peer_median")
    row = next(row for row in store.runs(FLEET, "lab") if row.node_id == "gpu-01")
    assert row.verdict == "NOTE" and "NOTE" in {one["verdict"] for one in store.numbers(row.run_id)}
    assert "the middle of its peers is 499 GB/s" in "\n".join(fleet.lines(fleet.read_inventory(shelf(1, 4)), nodes))


def test_machines_with_other_parts_are_never_compared(store):
    mixed = {("gpu-03", False): told(value(0, unit="count", test="AER"), kind="1x small card"),
             ("gpu-03", True): told(value(100.0), kind="1x small card")}
    nodes = go(store, Servers(mixed), shelf(1, 4))
    assert {one.verdict for one in nodes} == {"PASS"} and nodes[3].found[-1].baseline is None
    two = go(store, Servers({("gpu-01", True): told(value(1.0))}), shelf(1, 2))
    assert {one.verdict for one in two} == {"PASS"}
    assert "Nothing was compared" in fleet.lines(fleet.read_inventory(shelf(1, 2)), two)[-1]


# ---- Five hundred, and a stop ----

def test_five_hundred_nodes_end_up_in_one_database(store):
    begun, servers = time.monotonic(), Servers()
    numbers = iter(range(500))
    text = "\n".join(f'ssh_host = "gpu-{next(numbers):03d}"' if line.startswith("ssh_host") else line
                     for line in shelf(25, 20).splitlines())
    nodes = go(store, servers, text)
    assert len(nodes) == len(store.runs(FLEET, "lab")) == 500 and time.monotonic() - begun < 60
    assert max(count for (_, load), count in servers.most.items() if load) <= 2 * 5      # "gpu-1" stands for 5 racks


def test_a_stop_ends_every_node_and_keeps_what_was_done(store):
    token, servers = CancellationToken(), Servers(wait=0.3)
    begun = time.monotonic()
    with pytest.raises(Cancelled):          # somebody stops as soon as the first load begins
        go(store, servers, token=token, say=lambda text: token.cancel() if text.endswith("begins") else None)
    assert time.monotonic() - begun < 8 and set(servers.now.values()) == {0}
    assert len(store.runs(FLEET, "lab")) == 8           # the reading round was done


FAKE_SSH = """import sys, pathlib, os
pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
sys.stdin.read()
"""


def alive(number: int) -> bool:
    return Path(f"/proc/{number}/stat").exists() and Path(f"/proc/{number}/stat").read_text().split()[2] != "Z"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_the_program_on_the_other_side_ends_with_its_input(tmp_path):
    async def cut_off():
        with pytest.raises(TimeoutError):
            await fleet.ask([sys.executable, "-c", FAKE_SSH, str(tmp_path / "pid")], 1.5)
    asyncio.run(cut_off())
    assert not alive(int((tmp_path / "pid").read_text()))


def test_a_flood_is_cut_off():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fleet, "MOST_BYTES", 100_000)
        with pytest.raises(OSError, match="far more"):
            asyncio.run(fleet.ask([sys.executable, "-c", "while True: print('x' * 9999)"], 30))


def test_words_of_a_server_never_steer_a_terminal():
    one = Measurement("X", "gpu", "Speed\x1b[2J\n", 1.0, "W", Verdict.NOTE, Provenance.EMPIRICAL_SOAK, "x")
    assert fleet.shown(one) == "Speed[2J: 1 W"


# ---- The BMC ----

def bmc(name: str) -> dict:
    return json.loads((ROOT / f"tests/fixtures/redfish/{name}.json").read_text())


@pytest.mark.parametrize("name, expected", [
    ("dell", {"BMC-01": (1, "PASS"), "BMC-02": (24, "PASS"), "BMC-03": (0, "PASS"), "BMC-04": (0, "PASS"),
              "BMC-05": (1830, "PASS")}),
    ("hpe", {"BMC-01": (0, "FAIL"), "BMC-02": (68, "PASS"), "BMC-03": (1, "FAIL"), "BMC-04": (1, "NOTE"),
             "BMC-05": (742, "PASS")}),
    ("supermicro", {"BMC-01": (1, "PASS"), "BMC-02": (88, "NOTE"), "BMC-03": (0, "PASS"), "BMC-04": (0, "PASS")})])
def test_three_makers_are_read(name, expected):
    found = server_oob.redfish(bmc(name).__getitem__)
    assert {one.test_id: (one.value, str(one.verdict)) for one in found} == expected
    assert {one.provenance for one in found} == {Provenance.SILICON_REGISTER}


@pytest.mark.parametrize("error, told_so", [
    (PermissionError("it wants a name and a password"), "KARO_REDFISH_USER"), (OSError("HTTP 500"), ""),
    (KeyError("x"), ""), (ValueError("no Redfish document"), "")])
def test_a_bmc_without_an_answer_is_no_healthy_server(error, told_so):
    def get(path: str) -> dict:
        raise error
    (one,) = server_oob.redfish(get)
    assert one.value is None and one.verdict is Verdict.UNAVAILABLE and told_so in one.engineering_note.remediation


JUNK = (None, 0, -1, 10**400, 1e308, float("nan"), float("inf"), "x", "", [], {}, [1], ["a"], {"a": 1}, True, 2**70)


def spoiled(document, chance: random.Random):
    """The same document with one to three values of another kind."""
    made = copy.deepcopy(document)

    def places(node):
        for key in node if isinstance(node, dict) else range(len(node)) if isinstance(node, list) else ():
            yield node, key
            yield from places(node[key])
    for _ in range(chance.randint(1, 3)):
        node, key = chance.choice(list(places(made)))
        node[key] = copy.deepcopy(chance.choice(JUNK))
    return made


@pytest.mark.parametrize("name", ["dell", "hpe", "supermicro"])
def test_no_answer_of_a_bmc_raises(name):
    chance, pages = random.Random(202), {path: one for path, one in bmc(name).items() if path.startswith("/")}
    for _ in range(600):
        answers = {path: spoiled(one, chance) for path, one in pages.items()}
        found = server_oob.redfish(answers.__getitem__)
        assert found and all(one.value is None or abs(one.value) < 1e7 for one in found)


def test_an_odd_field_does_not_hide_a_broken_fan():
    pages = bmc("hpe")
    system = next(one for path, one in pages.items() if path.startswith("/redfish/v1/Systems/"))
    system["Status"] = "fine"
    found = {one.test_id: one.verdict for one in server_oob.redfish(pages.__getitem__)}
    assert found["BMC-01"] is Verdict.UNAVAILABLE and found["BMC-03"] is Verdict.FAIL


def test_one_odd_bmc_does_not_end_the_check_of_the_others(store):
    text = shelf(1, 3, 'redfish_url = "https://192.0.2.7"\n')

    def answers(_, node):
        return server_oob.redfish(lambda path: json.loads("[" * 200_000) if node.name == "gpu-01" else
                                  bmc("dell")[path])
    nodes = go(store, Servers(), text, load="", bmc=answers)
    assert [one.found[-1].test_id for one in nodes] == ["BMC-05", "BMC-01", "BMC-05"]
    assert nodes[1].found[-1].value is None


def test_a_bmc_that_drips_is_given_up(monkeypatch):
    """Each byte comes in time, so only a limit for all of them together ends it."""
    with socket.create_server(("127.0.0.1", 0)) as door:
        def drip():
            try:
                with door.accept()[0] as line:
                    line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 900000\r\n\r\n")
                    while True:
                        line.sendall(b" ")
                        time.sleep(0.05)
            except OSError:
                pass
        threading.Thread(target=drip, daemon=True).start()
        monkeypatch.setattr(server_oob, "BMC_S", 0.5)
        monkeypatch.setattr(server_oob.http.client, "HTTPSConnection",
                            lambda host, port, timeout, context: http.client.HTTPConnection(host, port, timeout))
        begin = time.monotonic()
        (one,) = server_oob.redfish(server_oob.over_https(f"https://127.0.0.1:{door.getsockname()[1]}"))
    assert one.value is None and time.monotonic() - begin < 5


@pytest.mark.parametrize("field, value", [
    ("value", 10**400), ("value", 2**70), ("value", True), ("value", "7"), ("name", None), ("name", {"a": 1}),
    ("unit", ["GB/s"]), ("baseline_source", 7), ("baseline", "much"), ("name", "\ud800"), ("benign_laptop_turbo", "no"),
    ("engineering_note", {"user_summary": "a", "technical_reason": {"b": 1}, "fallback_used": ""})])
def test_an_odd_report_is_no_report_and_the_others_go_on(store, field, value):
    good = told(globals()["value"](0, unit="count", test="AER")).decode().splitlines()
    odd = [json.loads(line) for line in good]
    for one in odd:
        if "measurement" in (step := one.get("testStepArtifact", {})):
            step["measurement"]["metadata"]["karoptimus"][field] = value
    data = "\n".join(map(json.dumps, odd)).encode()
    nodes = go(store, Servers({("gpu-00", False): (0, data, "")}), shelf(1, 3), load="")
    assert [one.verdict for one in nodes] == ["UNAVAILABLE", "PASS", "PASS"]
    assert len(store.runs(FLEET)) == 3


def test_two_names_never_share_one_file(store):
    text = shelf(1, 1).replace("gpu-00", "a:b") + '[[racks.nodes]]\nssh_host = "a_b"\n'
    go(store, Servers(), text, load="")
    assert len({one.bundle_path for one in store.runs(FLEET)}) == 2


def test_a_link_never_leaves_the_bmc():
    asked = []

    def get(path: str) -> dict:
        asked.append(path)
        return {"Members": [{"@odata.id": "https://elsewhere/redfish/v1/x"}, {"@odata.id": "//elsewhere/x"}, 7]}
    server_oob.redfish(get)
    assert asked == ["/redfish/v1/Systems", "/redfish/v1/Chassis"]


def test_the_bmc_stands_beside_the_node(store):
    answers = {f"gpu-0{number}": bmc(name) for number, name in enumerate(("dell", "hpe", "supermicro"))}
    text = shelf(1, 3, 'redfish_url = "https://192.0.2.7"\n')
    nodes = go(store, Servers(), text, load="",
               bmc=lambda _, node: server_oob.redfish(answers[node.ssh_host].__getitem__))
    assert [one.verdict for one in nodes] == ["PASS", "FAIL", "NOTE"]


# ---- On the server itself ----

@pytest.mark.parametrize("told_by_dcgm, number, verdict", [
    ({"DCGM GPU Diagnostic": {"test_categories": [{"category": "Deployment", "tests": [
        {"name": "Denylist", "results": [{"gpu_ids": "0,1", "status": "PASS"}]},
        {"name": "Inforom", "results": [{"gpu_ids": "0", "status": "FAIL", "warnings": "x"}]}]}]}}, 1, Verdict.FAIL),
    ({"DCGM Diagnostic": {"test_categories": [{"category": "Deployment", "tests": [{"name": "software", "results": [
        {"entity_group": "GPU", "entity_id": 0, "status": "Pass"}], "test_summary": {"status": "Pass"}}]}]}}, 0,
     Verdict.PASS),
    ({"error": "no host engine"}, None, Verdict.UNAVAILABLE), ("Error: unable to connect", None, Verdict.UNAVAILABLE)])
def test_dcgm_of_two_versions(told_by_dcgm, number, verdict):
    text = told_by_dcgm if isinstance(told_by_dcgm, str) else "Note\n" + json.dumps(told_by_dcgm)
    one = server_oob.of_dcgm(text)
    assert (one.value, one.verdict) == (number, verdict)


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_counters_of_a_server(tmp_path):
    empty = server_oob.counters(tmp_path)
    assert [one.test_id for one in empty] == ["ECC-01", "AER-01"] and all(one.value is None for one in empty)
    for name, count in (("ce_count", 3), ("ue_count", 1)):
        put(tmp_path / "devices/system/edac/mc/mc0" / name, f"{count}\n")
    card = tmp_path / "bus/pci/devices" / SLOT
    for name, words_ in {"class": "0x030200", "current_link_width": "8", "max_link_width": "16",
                         "current_link_speed": "32.0 GT/s PCIe", "max_link_speed": "32.0 GT/s PCIe",
                         "aer_dev_correctable": "RxErr 0\nTOTAL_ERR_COR 0", "aer_dev_fatal": "TOTAL_ERR_FATAL 2",
                         "aer_dev_nonfatal": "TOTAL_ERR_NONFATAL 0"}.items():
        put(card / name, words_ + "\n")
    found = {one.test_id: (one.value, one.verdict) for one in server_oob.counters(tmp_path)}
    assert found == {"ECC-01": (1, Verdict.FAIL), "ECC-02": (3, Verdict.NOTE), "AER-01": (2, Verdict.FAIL),
                     "AER-02": (0, Verdict.PASS), "LINK-01": (8, Verdict.NOTE)}


def test_a_slot_with_fewer_lanes_than_the_card_is_no_fault(tmp_path):
    """As on many laptops and servers: the slot itself has 8 lanes, and the card could use 16."""
    slot, devices = tmp_path / "devices/slot", tmp_path / "bus/pci/devices"
    devices.mkdir(parents=True)
    (devices / SLOT).symlink_to(slot / SLOT, target_is_directory=True)
    for place, most, speed in ((slot, 8, 32), (slot / SLOT, 16, 16)):
        for name, told_ in {"class": "0x030200", "current_link_width": "8", "max_link_width": str(most),
                            "current_link_speed": "2.5 GT/s PCIe", "max_link_speed": f"{speed}.0 GT/s PCIe"}.items():
            put(place / name, told_ + "\n")
    assert desktop_linux.links(tmp_path)[SLOT] == {"lanes_now": 8, "lanes_max": 8, "gen_now": 1, "gen_max": 4}
    lanes = next(one for one in server_oob.counters(tmp_path) if one.test_id == "LINK-01")
    assert (lanes.value, lanes.baseline, lanes.verdict) == (8, 8, Verdict.PASS)
    put(slot / SLOT / "current_link_width", "4\n")
    lanes = next(one for one in server_oob.counters(tmp_path) if one.test_id == "LINK-01")
    assert (lanes.value, lanes.baseline, lanes.verdict) == (4, 8, Verdict.NOTE)


# ---- The command line ----

def test_the_whole_way_with_a_program_in_place_of_ssh(tmp_path, monkeypatch, capsys):
    """The real `karo probe` answers, on this machine, as three servers. Only ssh itself is played."""
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path / "state"))
    play = tmp_path / "ssh.py"
    play.write_text("import subprocess, sys\nwords = sys.argv[sys.argv.index('--') + 3:]\n"
                    "sys.exit(subprocess.run([sys.executable, '-m', 'karoptimus.shells.cli', *words]).returncode)\n")
    monkeypatch.setattr(fleet, "SSH", (sys.executable, str(play)))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    (tmp_path / "inventory.toml").write_text(shelf(1, 3))
    code = cli.main(["fleet", "check", str(tmp_path / "inventory.toml"), "--read-only", "--json"])
    document = json.loads(capsys.readouterr().out)
    assert code in (0, 1) and [one["name"] for one in document["nodes"]] == ["gpu-00", "gpu-01", "gpu-02"]
    assert len({one["kind"] for one in document["nodes"]}) == 1 and document["nodes"][0]["kind"]
    assert {"ECC-01", "AER-01", "DCGM-01"} <= {one["test_id"] for one in document["nodes"][0]["measurements"]}
    assert not any(one["test_id"].startswith("NODE-") for one in document["nodes"][0]["measurements"])
    assert (tmp_path / "state/fleets/lab").is_dir()


def test_a_probe_writes_nothing_but_the_format(tmp_path, monkeypatch):
    monkeypatch.setenv("KAROPTIMUS_STATE", str(tmp_path))
    done = subprocess.run([sys.executable, "-m", "karoptimus.shells.cli", "probe", "--ocptv"], capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=120, cwd=ROOT)
    assert done.returncode == 0 and ocptv_codec.read(done.stdout)[1]
    ended = subprocess.run([sys.executable, "-m", "karoptimus.shells.cli", "probe", "--ocptv", "--load", "l1",
                            "--until-input-ends"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, cwd=ROOT)
    assert (ended.returncode, ended.stdout) == (cli.STOPPED, b""), ended.stderr.decode(errors="replace")
    assert b"stopped" in ended.stderr


def test_an_error_after_the_end_of_the_input_is_a_stop_too(monkeypatch, capsys):
    """Seen once on Windows: the stop reached a library, and the library made an error of its own out of it."""
    def broken(_):
        raise OSError("the library")
    monkeypatch.setattr(cli, "probe", broken)
    assert cli.main(["probe"]) == cli.OWN_ERROR
    live.NOBODY_THERE.set()
    try:
        assert cli.main(["probe"]) == cli.STOPPED and "the library" in capsys.readouterr().err
    finally:
        live.NOBODY_THERE.clear()


def test_a_broken_list_is_an_own_error(tmp_path, capsys):
    (tmp_path / "i.toml").write_text("fleet_id = 3")
    assert cli.main(["fleet", "check", str(tmp_path / "i.toml")]) == cli.OWN_ERROR
    assert "InventoryError" in capsys.readouterr().err


def test_check_is_the_quick_check():
    asked = cli._parser().parse_args(["check"])
    assert asked.function is cli.run and asked.level == "l1" and asked.part is None and not asked.offline


# ---- In the window, and in Karo's words ----

def test_the_fleet_stands_behind_the_switch(app):  # noqa: F811
    control = app.control
    go(control.store, Servers({("gpu-01", True): told(value(400.0)), ("gpu-02", False): (255, b"", "")}), shelf(2, 3))
    control.show("health")
    app.sync()
    assert control.state.view == "idle"                 # nobody is led away from their own machine
    control.set_scope("lab")
    app.sync()
    face = app.faces["fleet"]
    assert app.body.content is face.root and face.title.value == "Fleet lab" and len(face.cards) == 6
    assert "gpu-02" in words(face.cards[0]) and "wasn't reached" in words(face.cards[0])
    assert "The middle of its peers is 500 GB/s" in words(face.cards[1])
    assert "4 · No problem found" in words(face.counts) and "1 · Not checked" in words(face.counts)
    control.set_scope("lab/r1")
    app.sync()
    assert len(face.cards) == 3 and "gpu-02" not in words(face.cards)
    assert face.last.value.startswith("3 nodes")
    control.set_scope(LOCAL)
    app.sync()
    assert control.state.view == "idle" and control.state.nodes == []


def test_karo_never_calls_an_unreached_node_healthy(store):
    go(store, Servers({("gpu-02", False): (255, b"", "")}), shelf(1, 3))
    bound = bind_facts(store, "How is the fleet?", "lab")
    assert "1 with something to look at" in bound.fact_pill and not bound.healthy


def test_nothing_is_printed_by_the_runner_itself(store, monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    go(store, Servers())
    assert out.getvalue() == ""
