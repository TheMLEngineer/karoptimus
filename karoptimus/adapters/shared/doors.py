"""Addresses and sockets. Every system brings its table into the form of the Linux kernel: `local` and `far` address,
`state` ("0A" waits for callers), `tcp`, and `inode`, which stands for whoever owns the socket."""

import ipaddress
import re
import subprocess
import time
from collections.abc import Callable

LISTEN, CONNECTED = "0A", "01"


def at_home(address_: str) -> bool:
    """Loopback only: 127.0.0.0/8, ::1, and the first kind written as IPv6. "All addresses" isn't home."""
    found = ipaddress.ip_address(address_)
    return (getattr(found, "ipv4_mapped", None) or found).is_loopback


def nowhere(address_: str) -> bool:
    """The far end of a socket without a partner: all zeros."""
    found = ipaddress.ip_address(address_)
    return (getattr(found, "ipv4_mapped", None) or found).is_unspecified


def open_listeners(entries: list[dict], inodes: set[str]) -> int:
    return sum(entry["tcp"] and entry["state"] == LISTEN and entry["inode"] in inodes
               and not at_home(entry["local"]) for entry in entries)


def going_out(entries: list[dict], inodes: set[str]) -> set[str]:
    return {entry["inode"] for entry in entries if entry["inode"] in inodes and entry["state"] != LISTEN
            and not at_home(entry["far"]) and not nowhere(entry["far"])}


def ping_with(command: list[str], go_on: Callable[[], None]) -> list[float]:
    """Runs the system's own ping. The times of all answers in ms: who doesn't answer isn't in the list."""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as program:
        while program.poll() is None:
            go_on()
            time.sleep(0.1)
        return [float(ms) for ms in re.findall(r"time=([\d.]+)", program.stdout.read())]
