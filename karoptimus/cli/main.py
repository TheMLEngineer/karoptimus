"""The command line.

Exit codes: 0 no FAIL, 1 a FAIL or a difference, 2 detector not verified, 3 stopped by the watchdog, 4 own error.
"""

import argparse
import contextlib
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

from karoptimus import __version__, sysprobe
from karoptimus.adapters import mock_replay
from karoptimus.cli import live
from karoptimus.engine import autostart, bundle, downloader, faults, gpu_lease, matcher, pulse, roofline, runner, setup
from karoptimus.engine.gguf_meta import read_header
from karoptimus.engine.history import History, default_path
from karoptimus.engine.judge import judge
from karoptimus.engine.recorder import Recorder, utc_now
from karoptimus.karo import chat, session, tts
from karoptimus.registry import load as registry
from karoptimus.registry.help import installed_help
from karoptimus.registry.models import installed_models
from karoptimus.report import html
from karoptimus.schemas.load import write_json

OWN_ERROR = 4
STOPPED = 130        # by Ctrl-C, as shells count it
LEVELS = {"l1": "L1_SMOKE", "l2": "L2_PART", "l3": "L3_SOAK", "l4": "L4_BURN_IN", "pulse": "PULSE"}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        # argparse would exit with 2, and here 2 means "detector not verified".
        self.print_usage(sys.stderr)
        self.exit(OWN_ERROR, f"{self.prog}: error: {message}\n")


def _say(arguments: argparse.Namespace, text: str, document: dict) -> None:
    if arguments.inside:
        arguments.inside.answer(document)
    else:
        print(write_json(document) if arguments.json else text)


def verify_detector(arguments: argparse.Namespace) -> int:
    planted = faults.plant_all()
    proof = judge(registry.installed(), [fault.line() for fault in planted], [])["detector_proof"]
    caught = sum(fault["caught"] for fault in proof)
    verified = caught == len(proof)
    rows, lines = [], []
    for fault, result in zip(planted, proof, strict=True):
        rows.append({**result, "simulated": fault.simulated, "ms_to_detect": fault.ms_to_detect})
        how = "simulated" if fault.simulated else "real"
        lines.append(f"{result['class']:<8} {how:<10} {'caught' if result['caught'] else 'MISSED'}"
                     f"  {fault.ms_to_detect:.3f} ms")
    lines.append(f"{caught} of {len(proof)} = {'VERIFIED' if verified else 'NOT VERIFIED'}")
    _say(arguments, "\n".join(lines), {"faults": rows, "caught": caught, "verified": verified})
    return 0 if verified else 2


def demo(arguments: argparse.Namespace) -> int:
    out = Path(arguments.out)
    if out.exists() and not arguments.force:
        raise FileExistsError(f"{out.name} exists already. Choose another name, or add --force")
    catalog, level = registry.installed(), "L3_SOAK"
    with tempfile.TemporaryDirectory(prefix="karoptimus-") as folder:
        with Recorder(Path(folder), str(uuid.uuid4()), registry.metric_names(catalog)) as recorder:
            recorder.begin()
            faults.record(recorder, faults.plant_all())
            mock_replay.play(recorder, catalog, mock_replay.MockReplay(catalog),
                             registry.ids_for_level(catalog, level))
            recorder.end()
        data = bundle.build(Path(folder), registry.installed_bytes(), mock_replay.MACHINE, level,
                            strict=arguments.strict, page=arguments.html)
    out.write_bytes(data)
    result = bundle.replay(data)
    code = result.report["run"]["exit_code"]
    top = result.verdict["verdict"]
    _say(arguments, f"{top['line']}\nStatus {top['status']}, AI setup {top['ai_setup']}, suspect {top['suspect']}\n"
                    f"Written: {out.name}. All values are made up, only the four detector faults are real checks.",
         {"synthetic": True, "bundle": out.name, "verdict": top, "verdict_sha256": result.sha256, "exit_code": code})
    return code


def replay(arguments: argparse.Namespace) -> int:
    path = Path(arguments.bundle)
    if path.stat().st_size > bundle.MAX_BYTES:
        raise bundle.BundleError("larger than 200 MB")
    result = bundle.replay(path.read_bytes())
    own_catalog = result.catalog == registry.installed_bytes()
    lines = ["IDENTICAL" if result.difference is None else f"DIFFERENT: {result.difference}",
             f"verdict SHA-256 {result.sha256}", result.verdict["verdict"]["line"]]
    if not own_catalog:
        lines.append("Note: this bundle carries another catalog than the installed one. Its marks may differ.")
    _say(arguments, "\n".join(lines),
         {"result": "IDENTICAL" if result.difference is None else "DIFFERENT", "difference": result.difference,
          "verdict_sha256": result.sha256, "verdict": result.verdict["verdict"], "installed_catalog": own_catalog})
    return 0 if result.difference is None else 1


def report_page(arguments: argparse.Namespace) -> int:
    """The page of a bundle. If the bundle has none, it's drawn now, from the same report."""
    out = Path(arguments.out)
    if out.exists() and not arguments.force:
        raise FileExistsError(f"{out.name} exists already. Choose another name, or add --force")
    opened = _opened(arguments.bundle)
    page = opened.page or html.render(opened.report, opened.telemetry, registry.read_catalog(opened.catalog),
                                      installed_help())
    out.write_bytes(page)
    code = opened.report["run"]["exit_code"]
    if arguments.strict and code == 0 and opened.report["verdict"]["status"] == "NOTE":
        code = 1
    _say(arguments, f"Written: {out.name}, {len(page) / 1000:.0f} kB. It loads nothing.\n"
                    f"{opened.report['verdict']['line']}",
         {"page": out.name, "bytes": len(page), "sha256": bundle.sha256(page), "from_bundle": opened.page is not None,
          "verdict": opened.report["verdict"]})
    return code


def probe_system(arguments: argparse.Namespace) -> int:
    """Shows what the optional helper has told. It's never started from here, because it needs root."""
    folder = default_path().parent
    facts = sysprobe.stored(folder)
    if facts is None:
        how = f"sudo karoptimus-sysprobe > {folder / 'sysprobe.json'}"
        _say(arguments, "The helper hasn't been run. Everything works without it, only the speed that your memory is "
                        f"sold with stays unknown.\nIf you want it, look at karoptimus/sysprobe.py and run:\n{how}",
             {"status": "PRIVILEGE", "facts": None})
        return 0
    lines = [f"{module.get('channel')}: {module.get('type')}, {module.get('mt_s')} MT/s"
             for module in facts.get("memory", []) if isinstance(module, dict)]
    if "processor_w" in facts:
        lines.append(f"Processor: {facts['processor_w']} W during one second")
    _say(arguments, "\n".join(lines), {"status": "OK", "facts": facts})
    return 0


def list_tests(arguments: argparse.Namespace) -> int:
    tests = registry.installed()["tests"]
    lines = []
    for test in tests:
        cells = "  ".join(f"{name}: {cell or '-'}" for name, cell in test["platforms"].items())
        lines.append(f"{test['id']:<9}{test['part']}: {test['name']}\n         {cells}")
    lines.append(f"{len(tests)} tests in {len({test['part'] for test in tests})} parts")
    _say(arguments, "\n".join(lines),
         {"tests": [{key: test[key] for key in ("id", "part", "name", "platforms")} for test in tests]})
    return 0


def this_machine():
    from karoptimus.adapters import here
    if sys.platform not in here.SYSTEMS:
        raise NotImplementedError("real tests run on Linux, Windows, macOS and Android only so far")
    return here.machine()


def run(arguments: argparse.Namespace) -> int:
    _not_as_root()
    out = _free_name(arguments)
    level = LEVELS[arguments.level]
    if (level == "L2_PART") != bool(arguments.part):
        raise ValueError("--part belongs to --level l2, and l2 needs it")
    machine = this_machine()
    try:
        done = runner.run(machine, level, _part(arguments.part), strict=arguments.strict, model=arguments.model,
                          download=arguments.download_ref_model, say=_teller(arguments), page=arguments.html,
                          live=arguments.lines)
        _write(out, done.data)
    finally:
        machine.close()
    report = done.replay.report
    top, rows = report["verdict"], []
    for test in report["tests"]:
        values = ", ".join(f"{metric['name']} {metric['value']}" for metric in test["metrics"][:4])
        rows.append(f"{test['id']:<9}{test['status']:<12}{test.get('reason_code') or values}")
    _say(arguments, "\n".join([*rows, "", top["line"], f"Status {top['status']}, AI setup {top['ai_setup']}",
                               *([f"Written: {out.name}"] if out else [])]), report)
    return report["run"]["exit_code"]


def run_pulse(arguments: argparse.Namespace) -> int:
    """Exit code as with run. A drift is no FAIL: it counts as 1 with --strict only."""
    if arguments.action:
        done = autostart.install() if arguments.action == "install-autostart" else autostart.uninstall()
        word = "Written" if arguments.action == "install-autostart" else "Removed"
        _say(arguments, "\n".join([f"{word}: {path}" for path in done] or ["There was nothing to remove."]),
             {"action": arguments.action, "files": [path.name for path in done]})
        return 0
    _not_as_root()
    out = _free_name(arguments)
    begun, history = time.monotonic(), History()
    if arguments.accept:
        history.add(utc_now(), False, {}, {}, pulse.PULSE, {"accept": True})
    machine = this_machine()
    try:
        if arguments.once_per_start and not history.claim(machine.boot_id()):
            _say(arguments, "This start has its Pulse already.", {"skipped": "this start has its Pulse already"})
            return 0
        done = runner.run(machine, pulse.PULSE, strict=arguments.strict, model=arguments.model, history=history,
                          say=_teller(arguments), page=arguments.html, live=arguments.lines)
        _write(out, done.data)
    finally:
        machine.close()
    seconds = time.monotonic() - begun
    rows = done.replay.report["pulse_diff"]
    drifted = pulse.drift(rows)
    starts = sum(run["level"] == pulse.PULSE and run["clean"] for run in history.runs)
    parts = pulse.retest(drifted, pulse.was_hot(done.replay.telemetry))
    code = done.replay.report["run"]["exit_code"]
    code = 1 if code == 0 and drifted and arguments.strict else code
    retested = []
    if arguments.auto_retest and code < 2:
        for part in parts:
            retested.append(_retest(part, out, arguments))
            code = max(code, retested[-1]["exit_code"])
    told = [done.replay.report["verdict"]["line"], *pulse.lines(rows, drifted, starts),
            f"Drift: {', '.join(drifted) if drifted else 'none'}. Done in {seconds:.1f} s."]
    if parts and not retested:
        told += [f"To look closer: karoptimus run --level l2 --part {part.lower()}" for part in parts]
    told += [f"{again['part']}: {again['line']}" for again in retested]
    _say(arguments, "\n".join(told), {"report": done.replay.report, "drift": drifted, "starts_on_record": starts,
                                      "seconds": round(seconds, 1), "retest": parts, "retested": retested})
    return code


def _retest(part: str, out: Path | None, arguments: argparse.Namespace) -> dict:
    """One part alone, with a new machine object, so that nothing of the Pulse is still loaded."""
    machine = this_machine()
    try:
        done = runner.run(machine, "L2_PART", _part(part), strict=arguments.strict, model=arguments.model,
                          say=_teller(arguments), live=arguments.lines)
        target = out.with_name(f"{out.stem}_{part.lower()}{out.suffix}") if out else None
        _write(target, done.data)
    finally:
        machine.close()
    report = done.replay.report
    return {"part": part, "line": report["verdict"]["line"], "exit_code": report["run"]["exit_code"],
            "bundle": target.name if target else None}


def _teller(arguments: argparse.Namespace):
    return arguments.lines.say if arguments.lines else _to_stderr


def _to_stderr(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _free_name(arguments: argparse.Namespace) -> Path | None:
    out = Path(arguments.bundle) if arguments.bundle else None
    if out and out.exists() and not arguments.force:
        raise FileExistsError(f"{out.name} exists already. Choose another name, or add --force")
    return out


def _write(out: Path | None, data: bytes) -> None:
    """Before anything is closed: a driver that crashes while closing must not cost the result."""
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)


def _opened(name: str) -> bundle.Replay:
    """A bundle that was checked first. Nothing is built on one that doesn't replay."""
    path = Path(name)
    if path.stat().st_size > bundle.MAX_BYTES:
        raise bundle.BundleError("larger than 200 MB")
    result = bundle.replay(path.read_bytes())
    if result.difference is not None:
        raise bundle.BundleError(f"this bundle doesn't replay, so nothing is built on it: {result.difference}")
    return result


def match(arguments: argparse.Namespace) -> int:
    report = _opened(arguments.report).report
    own = (arguments.own.name, read_header(arguments.own).shape) if arguments.own else None
    found = matcher.match(report, installed_models(), own, matcher.KINDS[arguments.kv], arguments.context,
                          arguments.chat, arguments.include_research, arguments.overrule)
    synthetic = any("SYNTHETIC" in test.get("adapter", "") for test in report["tests"])
    _say(arguments, "\n".join(found.lines),
         {"answer": found.answer, "lines": found.lines, "match": found.match, "programs": found.programs,
          "reclaimable_gb": found.reclaimable_gb, "kv": matcher.KINDS[arguments.kv], "synthetic": synthetic})
    return 0 if found.answer == "yes" else 1


def _progress(name: str):
    """One line for each tenth of a download."""
    told = set()

    def say(at: int, size: int) -> None:
        tenth = 10 * at // size
        if tenth not in told:
            told.add(tenth)
            print(f"{name}: {tenth * 10}% of {size / 1e9:.1f} GB", file=sys.stderr, flush=True)
    return say


def fetch(arguments: argparse.Namespace) -> int:
    """One model from the list, into the cache. It goes on where it stopped, and its SHA-256 is checked."""
    _not_as_root()
    model = _listed(arguments.model)
    from karoptimus.adapters.shared import models as files
    path = setup.is_there(files.folder(), model)
    if path is None:
        path = _download(model, files.folder(), _download_teller(arguments, model["id"]), _line(arguments))
    _say(arguments, f"{model['id']} is here, {model['size_bytes'] / 1e9:.1f} GB", {"model": model["id"],
                                                                                   "file": path.name})
    return 0


def _listed(name: str) -> dict:
    found = next((model for model in installed_models() if model["id"] == name), None)
    if found is None:
        raise ValueError(f"unknown model: {name}")
    return found


def _download_teller(arguments: argparse.Namespace, name: str):
    return arguments.lines.download if arguments.lines else _progress(name)


def _line(arguments: argparse.Namespace):
    """Asked before each try: does this line cost money by the megabyte?"""
    from karoptimus.adapters import here
    return (lambda: False) if arguments.metered_ok else here.metered


def _download(model: dict, folder: Path, say, metered, **more) -> Path:
    target = folder / model["url"].rsplit("/", 1)[-1]
    done = downloader.fetch(downloader.Order(model["url"], model["size_bytes"], model["sha256"]), target, say=say,
                            metered=metered, **more)
    if done.status == "metered":
        raise RuntimeError(f"{done.detail}. Use Wi-Fi, or add --metered-ok")
    if done.status != "ok":
        raise RuntimeError(f"{done.help_code or done.status}: {done.detail}")
    return done.path


def set_up(arguments: argparse.Namespace) -> int:
    """Try it. Without --download only files that are here already are tried."""
    _not_as_root()
    report = _opened(arguments.report).report
    kind = matcher.KINDS[arguments.kv]
    found = matcher.match(report, installed_models(), None, kind, arguments.context, overrule=arguments.overrule)
    if found.answer == "blocked":
        _say(arguments, "\n".join(found.lines), {"outcome": "blocked", "lines": found.lines})
        return 1
    from karoptimus.adapters.shared import models as files
    from karoptimus.adapters.shared.tryit import Guard, loader
    gpu_lease.evict(_teller(arguments))
    with Guard() as guard:
        if arguments.own:
            choices = [setup.Choice(arguments.own.name, loader(arguments.own, guard, arguments.context, kind))]
        else:
            if arguments.model:
                wanted = [_listed(arguments.model)]
            else:
                wanted = setup.order(installed_models(), found.match["candidates"])
            choices = [setup.Choice(model["id"], _getter(model, files.folder(), guard, arguments.download, loader,
                                                         arguments.context, kind,
                                                         _download_teller(arguments, model["id"]), _line(arguments)))
                       for model in wanted]
        done = setup.set_up(choices, matcher.memory(report).machine, _teller(arguments))
    lines = done.lines()
    if done.outcome == "ready":         # a clean measurement, so later runs may use it for their forecast
        point = done.tried[-1].point
        History().add(utc_now(), True, {}, {}, "SETUP", {"speed": point})
        if point["weights_gb"] >= roofline.SECOND_MODEL_GB:
            lines.append("The next run uses this speed to forecast large models better.")
    _say(arguments, "\n".join(lines), done.document())
    return 0 if done.outcome == "ready" else 1


def karo(arguments: argparse.Namespace) -> int:
    """One question with --prompt, or a conversation. Exit code 1 if anything tried to leave this machine."""
    _not_as_root()
    opened = _opened(arguments.report)
    help_codes = installed_help()
    facts = chat.plain_facts(opened.report, help_codes)
    if arguments.tts_out and arguments.tts in ("none", "spd-say"):
        raise ValueError("--tts-out needs a speech program that writes files: piper-cli, sherpa-cli or espeak-ng")
    path = arguments.model or _karos_model(arguments)
    talk, replies = session.Session(opened, path, watch_me=True), []
    try:
        for question in [arguments.prompt] if arguments.prompt else _questions():
            live = (lambda piece: None) if arguments.json else (lambda piece: print(piece, end="", flush=True))
            reply = talk.ask(question, live)
            spoken = tts.speak(reply.text, arguments.tts, arguments.tts_out)
            replies.append({"question": question, "answer": reply.text, "speech": spoken.told,
                            "numbers_in_report": reply.numbers_in_report,
                            "numbers_not_in_report": reply.numbers_not_in_report,
                            "not_mentioned": reply.not_mentioned})
            if not arguments.json:
                print("\n" + (reply.warning() or "Every number in this answer stands in the report."))
        left = talk.arbiter.unload()
        proof = talk.proof()
    finally:
        talk.close()
    document = {"model": path.name, "worker": talk.about, "packet_tokens": talk.packet_tokens, "replies": replies,
                "facts": facts, "egress": proof.document(), "card_gb_after": left}
    freed = "" if left is None else f"\nKaro's process has ended and holds {1000 * left:.0f} MB on the card."
    _say(arguments, "\n".join(["", "Straight from the report:", *[f"- {fact}" for fact in facts], "",
                               f"NIC-05 {proof.status}: {proof.told}"]) + freed, document)
    return 0 if proof.status == "OK" or (proof.status == "NOT_CHECKED" and not arguments.verify_egress) else 1


def _karos_model(arguments: argparse.Namespace) -> Path:
    """The file of the model that suits this machine. Fetched only if the person asked for downloads."""
    from karoptimus.adapters.shared import models as files
    from karoptimus.adapters.shared.tryit import Guard
    known = {model["id"]: model for model in installed_models()}
    gpu_lease.evict(_to_stderr)
    with Guard() as guard:
        free_gb = guard.free_gb() if guard.gpu else None
        name, path = session.choose(free_gb, lambda name: setup.is_there(files.folder(), known[name]))
        return path or _getter(known[name], files.folder(), guard, arguments.download, lambda path, *_: lambda: path,
                               0, "", _progress(name), _line(arguments))()


def _questions():
    print("Ask about this report. An empty line ends it.")
    while True:
        try:
            question = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not question:
            return
        yield question


def _getter(model: dict, folder: Path, guard, download: bool, loader, context: int, kind: str, say, metered):
    """Fetches the file only when it's the turn of this model, and only if the person asked for downloads."""
    def load():
        path = setup.is_there(folder, model)
        if path is None:
            if not download:
                raise FileNotFoundError(f"{model['id']} isn't here ({model['size_bytes'] / 1e9:.1f} GB). "
                                        "Add --download to fetch it")
            path = _download(model, folder, say, metered, go_on=guard.go_on, too_hot=guard.too_hot)
        return loader(path, guard, context, kind)()
    return load


def _not_as_root() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise PermissionError("don't run this as root. No test needs it")


def _part(words: str | None) -> str | None:
    """The part by its name, or by the first letters of its test IDs: "Processor" or "cpu"."""
    if words is None:
        return None
    for test in registry.installed()["tests"]:
        if words.lower() in (test["part"].lower(), test["id"].split("-")[0].lower()):
            return test["part"]
    raise ValueError(f"unknown part: {words}")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="karoptimus", description="Judges hardware measurements and replays every verdict.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def command(name: str, function, text: str) -> argparse.ArgumentParser:
        added = commands.add_parser(name, help=text, description=text)
        added.add_argument("--json", action="store_true", help="answer in JSON")
        added.set_defaults(function=function, live=False, lines=None, inside=None)
        return added

    command("verify-detector", verify_detector, "plant four faults and prove that all four are caught")
    made_up = command("demo", demo, "write a bundle with made-up values, marked SYNTHETIC")
    made_up.add_argument("--out", required=True, help="the zip file to write")
    made_up.add_argument("--force", action="store_true", help="replace the file if it exists")
    made_up.add_argument("--html", action="store_true", help="put report.html into the bundle")
    made_up.add_argument("--strict", action="store_true", help="a NOTE counts as exit code 1")
    command("replay", replay, "judge a bundle again and compare").add_argument("bundle", help="the bundle's zip file")
    page = command("report", report_page, "write the page for people out of a bundle, as one HTML file")
    page.add_argument("bundle", help="the bundle's zip file")
    page.add_argument("--out", default="report.html", help="the HTML file to write")
    page.add_argument("--force", action="store_true", help="replace the file if it exists")
    page.add_argument("--strict", action="store_true", help="a NOTE counts as exit code 1")
    command("sysprobe", probe_system, "what the optional helper has told about facts that only root may read")
    command("list", list_tests, "the 71 tests with their platforms")
    live = command("run", run, "test this machine")
    live.add_argument("--level", choices=LEVELS, default="l1", help="l1 takes minutes, l3 about 2 hours, l4 8 hours")
    live.add_argument("--part", help="with l2: one part, such as cpu or Cooling")
    live.add_argument("--strict", action="store_true", help="a NOTE counts as exit code 1")
    live.add_argument("--bundle", help="the zip file to write, for replay")
    live.add_argument("--html", action="store_true", help="put report.html into the bundle, a page for people")
    live.add_argument("--force", action="store_true", help="replace the file if it exists")
    live.add_argument("--model", type=Path, help="a GGUF model for the AI tests")
    live.add_argument("--download-ref-model", action="store_true", help="fetch the small reference model once")
    beat = command("pulse", run_pulse, "30 seconds: is this machine as good as on its best day?")
    beat.add_argument("action", nargs="?", choices=("install-autostart", "uninstall-autostart"),
                      help="run Pulse after every start from now on, or stop that. Needs no root")
    beat.add_argument("--strict", action="store_true", help="a NOTE or a drift counts as exit code 1")
    beat.add_argument("--bundle", help="the zip file to write, for replay")
    beat.add_argument("--html", action="store_true", help="put report.html into the bundle, a page for people")
    beat.add_argument("--force", action="store_true", help="replace the file if it exists")
    beat.add_argument("--model", type=Path, help="a GGUF model for the AI tests")
    beat.add_argument("--auto-retest", action="store_true", help="after a drift, test the parts that could explain it")
    beat.add_argument("--accept", action="store_true", help="forget the best day: from now on it counts anew")
    beat.add_argument("--once-per-start", action="store_true", help="do nothing if this start has its Pulse already")
    fits = command("match", match, "which AI fits this machine, from a bundle of a run")
    fits.add_argument("--report", required=True, help="the bundle of a run, such as run.zip")
    fits.add_argument("--own", type=Path, help="your own GGUF file. Only its header is read")
    fits.add_argument("--kv", choices=matcher.KINDS, default="f16", help="how the memory of the chat is stored")
    fits.add_argument("--context", type=int, default=matcher.CONTEXT, help="tokens that get room")
    fits.add_argument("--chat", type=int, default=matcher.CHAT_TOKENS, help="tokens in the chat of the forecast")
    fits.add_argument("--include-research", action="store_true", help="also models without a licence for business")
    fits.add_argument("--overrule", action="store_true",
                      help=f"go on after a FAIL in {', '.join(sorted(matcher.MAY_BE_OVERRULED))}, and only there")
    command("fetch", fetch, "fetch one model of the list, and check its SHA-256").add_argument(
        "model", help="its name in the list, such as qwen3-8b-q4_k_m")
    tried = command("setup", set_up, "try the model that fits, with 4 gates and at most 2 steps down")
    tried.add_argument("--report", required=True, help="the bundle of a run, such as run.zip")
    which = tried.add_mutually_exclusive_group()
    which.add_argument("--own", type=Path, help="try this GGUF file")
    which.add_argument("--model", help="try this one from the list, such as qwen3-8b-q4_k_m")
    tried.add_argument("--download", action="store_true", help="fetch a model that isn't here yet")
    tried.add_argument("--kv", choices=matcher.KINDS, default="f16", help="how the memory of the chat is stored")
    tried.add_argument("--context", type=int, default=matcher.CONTEXT, help="tokens that get room")
    tried.add_argument("--overrule", action="store_true", help="as with match")
    talk = command("karo", karo, "ask about a report. Works offline, and proves it")
    talk.add_argument("--report", required=True, help="the bundle of a run, such as run.zip")
    talk.add_argument("--prompt", help="one question. Without it a conversation begins")
    talk.add_argument("--model", type=Path,
                      help="a GGUF model. Without it Qwen3 4B answers, or 1.7B below 6 GB of free card memory")
    talk.add_argument("--download", action="store_true", help="fetch that model if it isn't here yet")
    talk.add_argument("--tts", choices=tts.CHOICES, default="none", help="speech, by a program that you installed")
    talk.add_argument("--tts-out", type=Path, help="write the speech into this .wav file")
    talk.add_argument("--verify-egress", action="store_true", help="exit code 1 if the proof isn't complete")
    for name in ("fetch", "setup", "karo"):
        commands.choices[name].add_argument("--metered-ok", action="store_true", help="download also over a line that "
                                            "costs money by the megabyte. Only phones tell that")
    for name in ("run", "pulse", "setup", "fetch"):
        commands.choices[name].add_argument(
            "--live", action="store_true",
            help="for a window: progress as JSON lines on the error stream, and the end of the input stops the work")
    return parser


def main(argv: list[str] | None = None, inside: live.Inside | None = None) -> int:
    """`inside`: a window runs this command in a thread, and gets the news and the result without a stream."""
    parser = _parser()
    arguments, unknown = parser.parse_known_args(argv)
    if unknown:
        parser.error(f"unknown arguments: {' '.join(unknown)}")
    if inside:
        arguments.lines = arguments.inside = inside
    elif arguments.live:
        arguments.lines = live.Lines()
        live.end_with_input()
    try:
        return arguments.function(arguments)
    except KeyboardInterrupt:
        print("karoptimus: stopped. Nothing was judged.", file=sys.stderr)
        return STOPPED
    except Exception as error:  # an uncaught error would exit with 1, and here 1 means "a FAIL"
        message = f"{type(error).__name__}: {error}"
        if arguments.json or inside:
            _say(arguments, message, {"error": message})
        print(f"karoptimus: {message}", file=sys.stderr)
        return OWN_ERROR


def entry() -> None:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")    # Windows consoles may use an old code page
    sys.exit(main())


if __name__ == "__main__":
    entry()
