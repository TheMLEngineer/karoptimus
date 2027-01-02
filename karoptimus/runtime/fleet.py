"""Many servers from one place, over the SSH that is there already. Nothing is installed and nothing stays running.

First every node is only read, all at the same time. Then the check that needs power runs, on a few nodes of a rack at
once, so no power strip sees all of them together. Each node is stored as soon as it is done, and at the end the nodes
with the same parts are compared with each other.
"""

import asyncio
import json
import re
import time
import tomllib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from karoptimus.contracts import ocptv_codec
from karoptimus.contracts.types import Measurement, Verdict
from karoptimus.probe import judge
from karoptimus.probe.drivers import server_oob
from karoptimus.runtime import atomic
from karoptimus.runtime.cancel import CancellationToken
from karoptimus.runtime.store import FLEET, Row, Store

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:_-]{0,252}")     # also an IPv6 address. Never an option for ssh
COMMAND = re.compile(r"(~/)?[A-Za-z0-9_./-]{1,200}")
KEYS = {"fleet": {"fleet_id", "max_concurrent_per_rack", "command", "redfish_ca", "racks"}, "rack": {"id", "nodes"},
        "node": {"name", "ssh_host", "ssh_user", "redfish_url"}}
SSH = ("ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10",
       "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4", "-o", "ClearAllForwardings=yes",
       # Whatever the person's own settings say: a server that somebody has taken over must not get hold of their keys.
       "-o", "ForwardAgent=no", "-o", "ForwardX11=no", "-o", "PermitLocalCommand=no")
USUAL = 4               # nodes of a rack under load at once, if the list says nothing else
AT_ONCE = 64            # connections of the reading round. More would only wait for this computer
MOST_NODES = 1000
MOST_BYTES = 20_000_000
LOADS = {"l1": 1200, "l3": 4 * 3600}        # seconds until a node is given up
READ_S = 180
KIND = "kind: "


class InventoryError(ValueError):
    """A list of servers that can't be used as it is."""


@dataclass(frozen=True)
class Node:
    name: str
    rack: str
    ssh_host: str
    ssh_user: str = ""
    redfish_url: str = ""


@dataclass(frozen=True)
class Inventory:
    fleet_id: str
    nodes: tuple[Node, ...]
    per_rack: int = USUAL
    command: str = "karo"
    redfish_ca: str | None = None


@dataclass
class Done:
    node: Node
    run_id: str
    found: list[Measurement]
    kind: str = ""
    lines: bytes = b""

    @property
    def verdict(self) -> str:
        """A node that wasn't reached, or whose check broke off, is never a PASS."""
        told = judge.summary("", self.found)["verdict"]
        cut_off = any(one.test_id.startswith("NODE-") and one.value is None for one in self.found)
        return str(Verdict.UNAVAILABLE if cut_off and told == Verdict.PASS else told)

    @property
    def odd(self) -> list[Measurement]:
        order = (Verdict.FAIL, Verdict.NOTE, Verdict.UNAVAILABLE)
        return sorted((one for one in self.found if one.verdict in order[:2] or one.test_id.startswith("NODE-")),
                      key=lambda one: order.index(one.verdict))


# ---- The list of servers ----

def _only(table: object, kind: str) -> dict:
    if not isinstance(table, dict):
        raise InventoryError(f"a {kind} has to be a table")
    if extra := set(table) - KEYS[kind]:
        raise InventoryError(f"unknown in a {kind}: {', '.join(sorted(extra))}. It knows "
                             f"{', '.join(sorted(KEYS[kind]))}. Passwords never belong into this file")
    return table


def _list(table: dict, key: str) -> list:
    if not isinstance(told := table.get(key, []), list):
        raise InventoryError(f"{key} has to be a list of tables")
    return told


def _word(table: dict, key: str, pattern: re.Pattern, default: str | None = None) -> str:
    told = table.get(key, default)
    if not isinstance(told, str) or told != default and not pattern.fullmatch(told):
        raise InventoryError(f"{key} is missing or has signs that don't belong there: {str(told)[:60]!r}")
    return told


def read_inventory(text: str) -> Inventory:
    try:
        told = _only(tomllib.loads(text), "fleet")
    except tomllib.TOMLDecodeError as error:
        raise InventoryError(f"no TOML: {error}") from None
    per_rack, nodes = told.get("max_concurrent_per_rack", USUAL), []
    if type(per_rack) is not int or not 1 <= per_rack <= 1000:
        raise InventoryError("max_concurrent_per_rack is a whole number from 1 on")
    racks = [_only(rack, "rack") for rack in _list(told, "racks")]
    names = [_word(rack, "id", NAME) for rack in racks]
    if len(set(names)) < len(names):
        raise InventoryError("two racks have the same id")
    for rack in racks:
        for one in _list(rack, "nodes"):
            host = _word(_only(one, "node"), "ssh_host", HOST)
            node = Node(_word(one, "name", HOST, host), rack["id"], host, _word(one, "ssh_user", NAME, ""),
                        one.get("redfish_url", ""))
            if node.ssh_user == "root":
                raise InventoryError(f"{node.name}: no check needs root. Name a normal user")
            if node.redfish_url:
                try:
                    server_oob.bmc_address(node.redfish_url)
                except (ValueError, TypeError, AttributeError) as error:
                    raise InventoryError(f"{node.name}: {error}") from None
            nodes.append(node)
    if not 1 <= len(nodes) <= MOST_NODES:
        raise InventoryError(f"a fleet has 1 to {MOST_NODES} nodes, and this one has {len(nodes)}")
    if len({node.name.lower() for node in nodes}) < len(nodes):         # Windows can't tell A.jsonl from a.jsonl
        raise InventoryError("two nodes have the same name")
    if len({node.ssh_host.lower() for node in nodes}) < len(nodes):
        raise InventoryError("the same ssh_host stands there twice, so it would get double the load")
    ca = told.get("redfish_ca")
    if ca is not None and not isinstance(ca, str):
        raise InventoryError("redfish_ca is the name of a file")
    return Inventory(_word(told, "fleet_id", NAME), tuple(nodes), per_rack, _word(told, "command", COMMAND, "karo"), ca)


# ---- One node ----

def call(inventory: Inventory, node: Node, load: str = "") -> list[str]:
    """What is typed into the shell over there is made of checked words only."""
    who = ["-l", node.ssh_user] if node.ssh_user else []
    return [*SSH, *who, "--", node.ssh_host, inventory.command, "probe", "--ocptv", "--until-input-ends",
            *(["--load", load] if load else [])]


async def _everything(stream: asyncio.StreamReader, most: int) -> bytes:
    """Never more than fits, whatever the other side sends."""
    parts, size = [], 0
    while piece := await stream.read(1 << 16):
        size += len(piece)
        if size > most:
            raise OSError("it sent far more than a report")
        parts.append(piece)
    return b"".join(parts)


async def _last(stream: asyncio.StreamReader) -> bytes:
    """Read to the end, or the other side would wait. Only the last words are kept."""
    kept = b""
    while piece := await stream.read(1 << 14):
        kept = (kept + piece)[-2000:]
    return kept


async def _ended(program: asyncio.subprocess.Process, seconds: float) -> bool:
    until = time.monotonic() + seconds
    while program.returncode is None and time.monotonic() < until:
        await asyncio.sleep(0.02)
    return program.returncode is not None


async def ask(command: list[str], seconds: float) -> tuple[int, bytes, str]:
    """The end of its input ends the work over there. So nothing goes on when this side stops or dies."""
    program = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.PIPE,
                                                   stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        async with asyncio.timeout(seconds):
            data, words = await asyncio.gather(_everything(program.stdout, MOST_BYTES), _last(program.stderr))
            await _ended(program, seconds)
        return program.returncode, data, words.decode("utf-8", "replace")
    finally:
        program.stdin.close()
        if not await _ended(program, 5):
            program.kill()
            await _ended(program, 5)
        program._transport.close()      # what a flood has left in the pipe. asyncio has no public word for this


def _why(code: int, words: str) -> tuple[str, str]:
    """A calm sentence and what helps, from what ssh has said."""
    if "Host key verification failed" in words:
        return "This computer doesn't know the server's key yet.", "Connect once by hand with ssh and compare the key"
    if "Permission denied" in words:
        return "The server refused the login.", "Log in with a key. Nobody can type a password here"
    if code == 255:
        return "The server wasn't reached.", ""
    if code == 127:
        return "KarOptimus isn't installed on this server.", "Install it there, or name its path as command"
    return "The check on this server broke off.", ""


async def _probe(inventory: Inventory, node: Node, load: str, runner: Callable) -> tuple[list[Measurement], str, bytes]:
    name = "Check under load" if load else "Connection"
    test_id = "NODE-02" if load else "NODE-01"
    try:
        code, data, words = await runner(call(inventory, node, load), LOADS[load] if load else READ_S)
    except (TimeoutError, OSError) as error:
        calm = "The server took too long." if isinstance(error, TimeoutError) else "The server wasn't reached."
        return [server_oob.missing(test_id, "system", name, "ssh", calm, f"{type(error).__name__}: {error}")], "", b""
    try:
        _, found = ocptv_codec.read(data)
        kind = next((word.removeprefix(KIND) for word in ocptv_codec.platform_of(data) if word.startswith(KIND)), "")
        return found, kind, data
    except ValueError as error:         # half a report is none. UnicodeDecodeError and OcptvError are both this
        calm, remedy = _why(code, words)
        said = " ".join(words.split())[-200:] or str(error)
        return [server_oob.missing(test_id, "system", name, "ssh", calm, f"exit code {code}: {said}",
                                   remedy=remedy)], "", b""


# ---- All of them ----

def _by_https(inventory: Inventory, node: Node) -> list[Measurement]:
    try:
        return server_oob.redfish(server_oob.over_https(node.redfish_url, inventory.redfish_ca))
    except (OSError, ValueError) as error:      # the file of the certificate
        return [server_oob.missing("BMC-01", "system", "Server health", "redfish", "The certificate can't be read.",
                                   f"{type(error).__name__}: {error}")]


def compare(nodes: list[Done]) -> None:
    """Only machines with the same parts, and only from three on. See judge.outliers."""
    kinds: dict[str, dict[str, list[Measurement]]] = {}
    for one in nodes:
        if one.kind:
            kinds.setdefault(one.kind, {})[one.node.name] = one.found
    judged = {name: found for group in kinds.values() for name, found in judge.outliers(group).items()}
    for one in nodes:
        one.found = judged.get(one.node.name, one.found)


async def check(inventory: Inventory, store: Store, folder: Path, load: str = "l1", *,
                say: Callable[[str], None] = lambda text: None, token: CancellationToken | None = None,
                runner: Callable = ask, bmc: Callable[[Inventory, Node], list[Measurement]] = _by_https,
                now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> list[Done]:
    """`load` is l1, l3, or empty for a fleet that is only read. The nodes come back in the order of the list."""
    if load and load not in LOADS:
        raise ValueError(f"load is one of {', '.join(LOADS)}")
    started = now().strftime("%Y-%m-%dT%H:%M:%SZ")
    place = folder / inventory.fleet_id / started.replace(":", "")
    reading = asyncio.Semaphore(AT_ONCE)
    racks = {node.rack: asyncio.Semaphore(inventory.per_rack) for node in inventory.nodes}

    async def keep(one: Done) -> None:
        told = judge.summary(one.node.name, one.found) | {"verdict": one.verdict, "kind": one.kind}
        told["is_healthy"] = told["is_healthy"] and one.verdict == Verdict.PASS
        path = place / f"{one.node.name.replace(':', '~')}.jsonl"        # no name can hold a ~
        if one.lines:
            await asyncio.to_thread(atomic.write, path, one.lines)
        row = Row(one.run_id, FLEET, inventory.fleet_id, one.node.rack, one.node.name, one.node.name, started,
                  one.verdict, str(path) if one.lines else "", json.dumps(told))
        await asyncio.wrap_future(store.add(row, one.found))

    async def look(node: Node) -> Done:
        async with reading:
            asked = [_probe(inventory, node, "", runner)]
            if node.redfish_url:
                asked.append(asyncio.to_thread(bmc, inventory, node))
            (found, kind, lines), *more = await asyncio.gather(*asked)
        one = Done(node, str(uuid.uuid4()), [*found, *(row for rows in more for row in rows)], kind, lines)
        await keep(one)
        say(f"{node.rack}/{node.name}: read, {one.verdict}")
        return one

    async def strain(one: Done) -> None:
        """A server that has failed already, or doesn't answer, gets no load on top."""
        if one.verdict in (Verdict.FAIL, Verdict.UNAVAILABLE):
            one.found.append(server_oob.missing(
                "NODE-02", "system", "Check under load", "fleet",
                "The check under load was left out, because the first look wasn't clean.",
                f"The reading round said {one.verdict}"))
        else:
            async with racks[one.node.rack]:
                say(f"{one.node.rack}/{one.node.name}: {load} begins")
                found, _, lines = await _probe(inventory, one.node, load, runner)
            one.found, one.lines = [*one.found, *found], lines or one.lines
        await keep(one)
        say(f"{one.node.rack}/{one.node.name}: done, {one.verdict}")

    async def everything() -> list[Done]:
        nodes = list(await _all(look(node) for node in inventory.nodes))
        if load:
            await _all(strain(one) for one in nodes)
        before = [one.found for one in nodes]
        compare(nodes)
        await _all(keep(one) for one, old in zip(nodes, before, strict=True) if one.found != old)
        return nodes

    work = asyncio.ensure_future(everything())
    while not (await asyncio.wait({work}, timeout=0.1))[0]:
        if token and token.is_cancelled() and not work.cancelling():
            work.cancel()
    if token and work.cancelled():
        token.check()
    return work.result()


async def _all(jobs) -> list:
    """If one of them breaks, or somebody stops, all the others are ended too."""
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(job) for job in jobs]
    return [task.result() for task in tasks]


# ---- What people read ----

def plain(text: str) -> str:
    """Words from another machine never steer a terminal."""
    return "".join(sign for sign in text if sign.isprintable())[:300]


def shown(one: Measurement) -> str:
    if one.value is None:
        return plain(one.engineering_note.user_summary)
    if one.unit == "bool":
        return plain(f"{one.name}: {'OK' if one.value else 'not OK'}")
    share, unit = (100, " %") if one.unit == "ratio" else (1, "" if one.unit == "count" else f" {one.unit}")
    against = {"fleet_peer_median": "the middle of its peers is", server_oob.BMC_LIMIT: "its limit is"}.get(
        one.baseline_source, "at most")
    base = f", {against} {share * one.baseline:g}{unit}" if one.baseline is not None else ""
    return plain(f"{one.name}: {share * one.value:g}{unit}{base}")


def count_of(nodes: int) -> str:
    return f"{nodes} node{'s' if nodes != 1 else ''}"


def lines(inventory: Inventory, nodes: list[Done]) -> list[str]:
    wide = max(len(one.node.name) for one in nodes)
    told = []
    for one in nodes:
        told.append(f"{one.node.rack}  {one.node.name:<{wide}}  {one.verdict}")
        told += [f"    {shown(odd)}" for odd in one.odd[:6]]
    counts = [f"{count} {verdict}" for verdict in Verdict if (count := sum(one.verdict == verdict for one in nodes))]
    alone = not any(one.baseline_source == "fleet_peer_median" for node in nodes for one in node.found)
    return [*told, "", f"Fleet {inventory.fleet_id}: {count_of(len(nodes))}, {', '.join(counts)}",
            *(["Nothing was compared: that needs three nodes with the same parts."] if alone else [])]

