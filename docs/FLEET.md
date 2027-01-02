# Many servers from one place

`karo fleet check` asks a list of servers how they are, over the SSH that you already use. One computer starts it, and the answers stay on that computer. No program keeps running on the servers.

**How far this was tested.** Only with simulated servers: up to 500 of them, slow ones, dead ones, ones that flood the line, and made-up answers of three makers of management controllers. One whole check also ran over a stand-in for SSH with one real laptop as the server. Nobody has run it on a real rack yet. If you do, [tell us what you saw](https://github.com/TheMLEngineer/karoptimus/issues).

## What you need

- KarOptimus on each server, as a command that SSH can start. [INSTALL.md](INSTALL.md#one-command) has the line.
- SSH with a key, for a user who isn't root. KarOptimus asks for no password, never takes one from a file, and refuses `root` in the list.
- Each server already in your `known_hosts`. A server whose key is unknown or has changed isn't asked.

## The list

A text file, for example `inventory.toml`:

```toml
fleet_id = "lab"
max_concurrent_per_rack = 4
command = "karo"

[[racks]]
id = "r1"

[[racks.nodes]]
name = "gpu-01"
ssh_host = "gpu-01.example"
ssh_user = "checker"
redfish_url = "https://gpu-01-bmc.example"

[[racks.nodes]]
name = "gpu-02"
ssh_host = "gpu-02.example"
ssh_user = "checker"
```

| Word | Meaning |
| --- | --- |
| `fleet_id` | the name under which the app shows the servers |
| `max_concurrent_per_rack` | how many servers of one rack may be under load at once, so a power strip never sees all of them together. 4 unless you write another number |
| `command` | where `karo` lies on the servers, if it isn't on their path. For example `~/.local/bin/karo` |
| `name`, `ssh_user`, `redfish_url` | may be left out |
| `redfish_ca` | the file with the certificate of your own authority, if the management controllers use one |

An unknown word, a strange address or a password in the list stops the command before it contacts anybody. Up to 1,000 servers fit into one list.

## The check

Begin with the round that puts no load on any server:

```bash
karo fleet check inventory.toml --read-only
```

Then the whole check:

```bash
karo fleet check inventory.toml
```

1. **Every server is read,** up to 64 at the same time: memory errors that the kernel counted, errors and width of the PCIe links, NVIDIA's own short diagnosis if `dcgmi` is there, and the management controller if it has an address.
2. **The Quick Check runs under load,** a few servers of each rack at once. A server that failed the first round, or wasn't reached, gets no load. `--load l3` takes the long check instead, about 2 hours for each server.
3. **Servers with the same parts are compared** with each other, from three of them on. Only the bad side counts: a server that is faster or cooler than the others gets no note. The note names the middle of its peers and how many they were.

`Ctrl-C` stops it. The servers notice that the line is closed and stop too.

| Exit code | Meaning |
| --- | --- |
| 0 | every server was reached, and none has a FAIL |
| 1 | a server has a FAIL, or wasn't reached |
| 4 | the list can't be used |
| 130 | stopped by you |

A server that wasn't reached is `UNAVAILABLE` and never counts as fine.

## The management controller

With a `redfish_url`, the health, temperatures, fans, power supplies and the power that the controller reports are read too. It's only asked and never told to do anything, over HTTPS with a certificate that has to be right. Name and password come from two variables of your shell, `KARO_REDFISH_USER` and `KARO_REDFISH_PASSWORD`. They are written nowhere. Use an account that may only read.

## Afterwards

- **In the app** a switch at the top changes between this device and the fleet. The servers that need somebody come first.
- **Karo** answers questions about the fleet from the same numbers: "Which server is the slowest?"
- **On the website** you can drop `ocptv.jsonl` files of servers into [Open a report that you already have](https://karoptimus.com/). They're read in your browser and go nowhere.

## What it can't do

- The check under load tests one graphics card in each server, the first one.
- It tests no links between servers.
- The newest controllers describe fans and temperatures in a new form (`ThermalSubsystem`). That one isn't read yet.
- All marks come from one laptop. For servers, the comparison with their peers says more.
