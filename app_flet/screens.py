"""The five screens. Each one is built once and stays. `sync` puts the state into it, and changes nothing else.

So a text field keeps its cursor while numbers next to it move.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import flet as ft

from app_flet import look
from app_flet.state import ALL, LEVELS
from karoptimus.adapters import here
from karoptimus.engine import pulse
from karoptimus.registry.models import installed_models

if TYPE_CHECKING:
    from app_flet.main import App

ON_PHONE = here.NAME == "android"


class Screen:
    name = ""

    def __init__(self, app: App):
        self.app = app
        self.root = ft.Column(self.build(), spacing=20, scroll=ft.ScrollMode.AUTO, expand=True,
                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    @property
    def state(self):
        return self.app.control.state

    @property
    def busy(self) -> bool:
        return self.state.working is not None or self.state.asking

    def build(self) -> list[ft.Control]:
        raise NotImplementedError

    def sync(self) -> None:
        raise NotImplementedError

    def does(self, action: Callable, *arguments) -> Callable:
        """A handler for a button. Errors become a line for the person and never a red screen."""
        async def handle(_: ft.ControlEvent) -> None:
            await self.app.do(action, *arguments)
        return handle


class Choose(Screen):
    name = "choose"

    def build(self) -> list[ft.Control]:
        control = self.app.control
        self.part = ft.Dropdown(label="Part", value=control.parts[0], width=300,
                                options=[ft.DropdownOption(key=part, text=part) for part in control.parts])
        self.buttons = []
        cards = []
        for level in LEVELS:
            start = ft.FilledButton("Start", icon=ft.Icons.PLAY_ARROW, on_click=self.does(self.start, level.key))
            self.buttons.append(start)
            foot = [self.part, start] if level.key == "l2" else [start]
            cards.append(look.card(
                ft.Row([look.head(level.title), look.soft(level.time)],
                       alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                look.soft(level.told), ft.Row(foot, wrap=True, spacing=12, run_spacing=12),
                col={"xs": 12, "md": 6}))
        self.ai = ft.FilledButton("Find an AI for this machine", icon=ft.Icons.AUTO_AWESOME,
                                  on_click=self.does(self.find_ai))
        self.ai_told = look.soft("")
        self.open = ft.OutlinedButton("Open a report", icon=ft.Icons.FOLDER_OPEN, on_click=self.does(self.pick))
        return [
            look.title("What do you want to know?"),
            look.card(look.head("Set up an AI"), self.ai_told, ft.Row([self.ai], wrap=True)),
            ft.Row([look.head("Validate my hardware"),
                    look.badge("A watchdog guards every run", None,
                               "It stops a run when heat, battery, memory or drive reach a limit, and also when a "
                               "sensor falls silent.")],
                   alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True),
            ft.ResponsiveRow(cards, spacing=16, run_spacing=16),
            ft.Row([self.open, look.soft("a .zip from an earlier run, on this machine or another one")], wrap=True),
        ]

    async def start(self, key: str) -> None:
        level = next(level for level in LEVELS if level.key == key)
        part = self.part.value if key == "l2" else None

        async def go() -> None:
            await self.app.control.run(key, part)
        if level.warning:
            self.app.ask_first(f"{level.title}, {level.time}", level.warning, "Start now", go)
        else:
            await go()

    async def find_ai(self) -> None:
        if self.state.report and self.state.report["run"]["level"] in ("L1_SMOKE", "L3_SOAK"):
            self.app.control.find_ai()
        else:
            await self.app.control.run("l1", then_match=True)

    async def pick(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Open a report", allowed_extensions=["zip"],
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            await self.app.open(Path(files[0].path))

    def sync(self) -> None:
        for button in (*self.buttons, self.ai, self.open):
            button.disabled = self.busy
        fresh = self.state.report is not None
        self.ai_told.value = ("The open report says what this machine can do, so the answer is there at once."
                              if fresh else "First the quick check, up to 3 minutes. Then you see which AI fits, and "
                                            "how fast it will write.")


class Live(Screen):
    name = "live"

    def build(self) -> list[ft.Control]:
        self.heading = look.title("")
        self.bar = ft.ProgressBar(value=0, bar_height=8, border_radius=4, semantics_label="Progress of the run")
        self.where, self.part = ft.Text("", size=16, weight=ft.FontWeight.W_500), look.soft("")
        self.count = look.soft("")
        self.asked = ft.Text("", size=16, weight=ft.FontWeight.W_600, visible=False)
        self.badges = ft.Row([], wrap=True, spacing=10, run_spacing=10)
        self.tiles = ft.ResponsiveRow([], spacing=12, run_spacing=12)
        self.stop = ft.OutlinedButton("Cancel", icon=ft.Icons.STOP_CIRCLE_OUTLINED,
                                      on_click=self.does(self.cancel))
        self.box = look.card(ft.Row([ft.Column([self.part, self.where], spacing=2, expand=True), self.count]),
                             self.asked, self.bar, self.badges)
        self.foot = ft.Row([self.stop, look.soft("Cancelling is safe. Temporary files are deleted, and nothing is "
                                                 "judged.")], wrap=True, spacing=12)
        self.none = look.soft("Nothing is running.")
        self.stay = look.soft("Keep KarOptimus on the screen. Android slows down apps that nobody sees, so this run "
                              "stops if you leave.")
        return [self.heading, self.none, self.box, self.foot, self.stay, self.tiles]

    async def cancel(self) -> None:
        self.app.control.cancel()

    def sync(self) -> None:
        working = self.state.working
        self.none.visible = working is None
        for control in (self.box, self.tiles, self.foot):
            control.visible = working is not None
        self.stay.visible = ON_PHONE and working is not None and not working.downloads
        self.heading.value = working.title if working else "Live run"
        if not working:
            return
        self.stop.disabled = working.cancelling
        self.bar.value = working.share
        self.part.value = working.part or "Before the first test"
        self.where.value = f"{working.test_id}  {working.test}" if working.test_id and not working.cancelling \
            else working.said
        self.asked.value, self.asked.visible = working.asked, bool(working.asked)
        self.count.value = f"{working.place} of {working.of} done" if working.of else ""
        caught = working.detector
        self.badges.controls = [
            look.badge("Detector: planting four faults", "NOT_CHECKED") if caught is None else
            look.badge(f"Detector {caught[0]}/{caught[1]} "
                       + ("VERIFIED" if caught[0] == caught[1] else "NOT VERIFIED, no verdict"),
                       "OK" if caught[0] == caught[1] else "FAIL"),
            look.badge("Watchdog looks on", "OK") if working.readings else
            look.badge("Watchdog waits for the first reading", "NOT_CHECKED")]
        self.tiles.controls = [
            ft.Container(look.card(look.soft(name, 12), ft.Text(told, size=18, weight=ft.FontWeight.W_600), spacing=2),
                         col={"xs": 6, "md": 3}) for name, told in self.state.strip()]


class Report(Screen):
    name = "report"

    def build(self) -> list[ft.Control]:
        self.heading = look.title("Report")
        self.banner = ft.Container()
        self.steps = ft.Container()
        self.search = ft.TextField(hint_text="Search a test", prefix_icon=ft.Icons.SEARCH, width=240,
                                   border=ft.OutlineInputBorder(border_radius=8), on_change=self.does(self.filter))
        self.chips = {key: ft.Chip(label=ft.Text(text), selected=key == ALL, show_checkmark=False,
                                   on_select=self.does(self.only, key))
                      for key, text in ((ALL, "All"), *look.WORDS.items())}
        self.part = ft.Dropdown(value=ALL, width=260, on_select=self.does(self.filter),
                                options=[ft.DropdownOption(key=ALL, text="All parts"),
                                         *[ft.DropdownOption(key=part, text=part) for part in self.app.control.parts]])
        self.shown = look.soft("")
        self.rows = ft.Column([], spacing=0)
        self.table = look.card(ft.Row(list(self.chips.values()), wrap=True, spacing=8, run_spacing=4),
                               ft.Row([self.part, self.search], wrap=True, spacing=12, run_spacing=12),
                               self.shown, self.rows)
        self.actions = ft.Row([
            ft.FilledButton("Which AI fits?", icon=ft.Icons.AUTO_AWESOME, on_click=self.does(self.match)),
            ft.OutlinedButton("Export bundle (.zip)", icon=ft.Icons.DOWNLOAD, on_click=self.does(self.export)),
            ft.OutlinedButton("Save report.html" if ON_PHONE else "Open report.html", icon=ft.Icons.OPEN_IN_NEW,
                              on_click=self.does(self.page)),
        ], wrap=True, spacing=12, run_spacing=12)
        self.none = look.soft("No report is open. Start a check, or open a report from an earlier run.")
        self._drawn: tuple = ()
        return [self.heading, self.none, self.banner, self.steps, self.actions, self.table]

    async def match(self) -> None:
        self.app.control.find_ai()

    async def export(self) -> None:
        if ON_PHONE:
            await self.hand_over(self.state.bundle)
            return
        target = await self.app.files.save_file(dialog_title="Export the bundle", file_name=self.state.bundle.name,
                                                allowed_extensions=["zip"], file_type=ft.FilePickerFileType.CUSTOM)
        if target:
            self.state.message = f"Written: {self.app.control.export(Path(target)).name}"

    async def page(self) -> None:
        if ON_PHONE:        # no other app may look into our storage, so the page is handed over
            await self.hand_over(self.app.control.page())
        else:
            await self.app.control.show_page()

    async def hand_over(self, file: Path) -> None:
        """The person chooses a place, and Android writes the file there."""
        if await self.app.files.save_file(file_name=file.name, src_bytes=file.read_bytes()):
            self.state.message = f"Written: {file.name}"

    async def only(self, status: str) -> None:
        self.state.only_status = status

    async def filter(self) -> None:
        self.state.only_part, self.state.words = self.part.value, self.search.value

    def sync(self) -> None:
        report = self.state.report
        self.none.visible = report is None
        for control in (self.banner, self.steps, self.actions, self.table):
            control.visible = report is not None
        if not report:
            return
        self.part.value = self.state.only_part
        for key, chip in self.chips.items():
            chip.selected = key == self.state.only_status
        drawn = (id(self.state.opened), self.state.only_status, self.state.only_part, self.state.words)
        if drawn == self._drawn:
            return
        self._drawn = drawn
        verdict, counts = report["verdict"], self.state.counts()
        synthetic = any("SYNTHETIC" in (test.get("adapter") or "") for test in report["tests"])
        self.banner.content = look.card(
            ft.Row([look.sign(verdict["status"] if verdict["status"] in look.STATUS else "NOT_CHECKED", 34),
                    ft.Text(verdict["line"], size=18, weight=ft.FontWeight.W_600, expand=True)], spacing=16),
            look.soft("  ·  ".join([*(["SYNTHETIC: all values are made up"] if synthetic else []),
                                    f"{counts['OK']} OK, {counts['NOTE']} NOTE, {counts['FAIL']} FAIL, "
                                    f"{counts['NOT_CHECKED']} not checked", f"AI setup {verdict['ai_setup']}",
                                    report["run"]["started_utc"][:16].replace("T", " ") + " UTC"])))
        found = self.app.control.next_steps()
        self.steps.visible = found is not None
        if found:
            code, told = found
            self.steps.content = look.card(
                look.head("What to do"), ft.Text(told["means"]),
                *[ft.Text(f"{number}. {step}") for number, step in enumerate(told["next"], 1)],
                look.soft(f"Help code {code}. A suspect is a guess from the pattern of the tests, not a proof."
                          if verdict.get("suspect") else f"Help code {code}", 12))
        tests = self.state.tests()
        self.shown.value = f"{len(tests)} of {len(report['tests'])} tests"
        self.rows.controls = [self._row(test) for test in tests]

    def _row(self, test: dict) -> ft.Control:
        told = ", ".join(look.value(metric) for metric in test["metrics"][:4])
        why = f"Reason: {test['reason_code']}" if test.get("reason_code") else ""
        return ft.Container(
            ft.ResponsiveRow([
                ft.Row([look.sign(test["status"]), ft.Text(test["id"], weight=ft.FontWeight.W_600)],
                       col={"xs": 5, "lg": 2}, spacing=10),
                ft.Text(test["name"], col={"xs": 7, "lg": 3}),
                ft.Column([control for control in (ft.Text(told or why, size=13),
                                                   look.soft(why if told else "", 12), look.soft(
                    test.get("coverage") or "", 12)) if control.value], spacing=2, col={"xs": 12, "lg": 7}),
            ], vertical_alignment=ft.CrossAxisAlignment.START),
            padding=ft.Padding.symmetric(vertical=10),
            border=ft.Border(top=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)))


class Match(Screen):
    name = "match"

    def build(self) -> list[ft.Control]:
        self.answer = ft.Column([], spacing=6)
        self.cards = ft.ResponsiveRow([], spacing=16, run_spacing=16)
        self.research = ft.Switch(label="Show research models too", value=False, on_change=self.does(self.toggle))
        self.own = ft.OutlinedButton("Use my own GGUF file", icon=ft.Icons.FOLDER_OPEN, on_click=self.does(self.pick))
        self.progress = ft.Container(visible=False)
        self.tried = ft.Column([], spacing=16)
        return [look.title("Which AI fits"), self.answer, self.progress, self.tried, self.cards,
                ft.Row([self.own, self.research], wrap=True, spacing=20),
                look.soft("The licenses of research models forbid business use.")]

    async def toggle(self) -> None:
        self.state.research = self.research.value
        self.app.control.find_ai()

    async def pick(self) -> None:
        files = await self.app.files.pick_files(dialog_title="Your own model", allowed_extensions=["gguf"],
                                                file_type=ft.FilePickerFileType.CUSTOM)
        if files and files[0].path:
            self.state.own = Path(files[0].path)
            self.app.control.find_ai()

    async def try_it(self, name: str | None, size: float) -> None:
        control = self.app.control
        if name is None or control.is_here(name):
            await self.root.scroll_to(offset=0, duration=300)       # where the progress stands
            await control.set_up(name)
            return

        async def go(metered_ok: bool) -> None:
            await self.root.scroll_to(offset=0, duration=300)
            await control.set_up(name, download=True, metered_ok=metered_ok)
        await self.app.download(name, f"{size:.1f} GB from Hugging Face. Its SHA-256 is checked, and a download that "
                                      "breaks off goes on where it stopped.", go)

    async def cancel(self) -> None:
        self.app.control.cancel()

    def sync(self) -> None:
        state, found = self.state, self.state.match
        working = state.working if state.working and state.working.kind == "setup" else None
        self.own.disabled = self.research.disabled = self.busy or not state.report
        self.progress.visible = working is not None
        if working:
            at, size = working.download or (0, 0)
            self.progress.content = look.card(
                look.head(working.title),
                ft.ProgressBar(value=working.share, bar_height=8, border_radius=4),
                look.soft(f"{at / 1e9:.2f} of {size / 1e9:.2f} GB. Then its SHA-256 is checked."
                          if size else working.said),
                ft.Row([ft.OutlinedButton("Cancel", disabled=working.cancelling, on_click=self.does(self.cancel)),
                        look.soft("A download goes on here next time.")], wrap=True))
        self.tried.controls = self._gates() if state.setup else []
        if not found:
            self.answer.controls = [look.soft("Open or make a report first. The forecast needs the memory speed that "
                                              "was measured on this machine.")]
            self.cards.controls = []
            return
        first, *others = found.lines
        self.answer.controls = [ft.Text(first, size=16)]
        if found.answer != "yes":
            self.answer.controls += [ft.Text(line) for line in others]
        if found.answer == "no" and found.programs:
            self.answer.controls.append(look.card(
                look.head("What holds the memory"),
                *[ft.Row([ft.Text(program["name"]), ft.Text(f"{program['gb']:.1f} GB")],
                         alignment=ft.MainAxisAlignment.SPACE_BETWEEN) for program in found.programs[:5]],
                look.soft(f"Closing them gives back up to {found.reclaimable_gb:.1f} GB. Then run the quick check "
                          "again.")))
        self.cards.controls = [self._card(one) for one in (found.match or {}).get("candidates", [])
                               if one.get("list")]

    def _card(self, one: dict) -> ft.Control:
        kind = one["list"]
        model = next((model for model in installed_models() if model["id"] == one["model"]), None)
        here = kind == "own" or self.app.control.is_here(one["model"]) is not None
        size = (model or {}).get("size_bytes", 0) / 1e9
        words = {"best": "Best", "more": "Also fits", "own": "Your own", "research": "Research only"}
        return ft.Container(look.card(
            ft.Row([look.soft(words[kind], 13),
                    look.badge("fits", "OK") if one["fits"] else look.badge("doesn't fit", "FAIL")],
                   alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            look.head(one["model"]),
            ft.Text(f"about {one['forecast_tok_s']:.0f} tokens/s", size=20, weight=ft.FontWeight.W_600),
            look.soft(f"{one['weights_gb'] + one['kv_gb']:.1f} GB with its chat. "
                      + (f"License: {model['license']}" if model else "Only the header of the file was read.")),
            ft.FilledButton("Try it" if here else f"Download and try, {size:.1f} GB",
                            disabled=self.busy or not one["fits"],
                            on_click=self.does(self.try_it, None if kind == "own" else one["model"], size))),
            col={"xs": 12, "md": 6, "xl": 4})

    def _gates(self) -> list[ft.Control]:
        done = self.state.setup
        names = {"SYS-01": "All layers on the chip", "AI-02": "Three equal and right answers",
                 "AI-01": "As fast as forecast", "READING": "Faster than people read"}
        found = []
        for one in done.get("tried", []):
            found.append(look.card(
                look.head(one["model"]),
                *[ft.Row([look.sign("OK" if gate["passed"] else "FAIL"),
                          ft.Column([ft.Text(names.get(gate["test_id"], gate["test_id"])), look.soft(gate["told"], 12)],
                                    spacing=0, expand=True)], spacing=12) for gate in one["gates"]]))
        last = {"ready": f"{done.get('model')} is ready.",
                "aborted": "The answers can't be trusted, and a smaller model wouldn't change that.",
                "none": "No model passed.", "blocked": "\n".join(done.get("lines", []))}.get(done["outcome"], "")
        return [ft.Text(last, size=16, weight=ft.FontWeight.W_600), *found]


class Karo(Screen):
    name = "karo"

    def build(self) -> list[ft.Control]:
        self.egress = ft.Container()
        self.memory = look.soft("", 13)
        self.unload = ft.OutlinedButton(f"Unload Model (Free {'Memory' if ON_PHONE else 'VRAM'})", icon=ft.Icons.EJECT,
                                        on_click=self.does(self.free))
        self.voice = ft.Switch(label="Read aloud", value=False, on_change=self.does(self.speak),
                               visible=not ON_PHONE)       # speech comes from another program
        self.chat = ft.Column([], spacing=10)
        self.question = ft.TextField(hint_text="Ask about this report", expand=True, max_length=2000,
                                     border=ft.OutlineInputBorder(border_radius=8), on_submit=self.does(self.ask))
        self.question.counter = ""
        self.send = ft.IconButton(ft.Icons.SEND, tooltip="Ask", on_click=self.does(self.ask))
        self.facts = ft.Column([], spacing=4)
        self.fetch = ft.Row([], wrap=True)
        self.pulse_told = ft.Column([], spacing=6)
        self.pulse = ft.FilledButton("Check now", icon=ft.Icons.MONITOR_HEART_OUTLINED,
                                     on_click=self.does(self.beat))
        return [
            look.title("Karo and Pulse"),
            look.card(ft.Row([look.head("Pulse"), look.soft("up to 30 seconds: is this machine as good as on its best "
                                                            "day?")], wrap=True),
                      self.pulse_told, ft.Row([self.pulse], wrap=True)),
            look.card(ft.Row([ft.Row([look.head("Karo"), self.egress], wrap=True, spacing=12),
                              ft.Row([self.memory, self.unload], wrap=True, spacing=12)],
                             alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True),
                      look.soft("Karo runs on this machine only and can be wrong. What stands below its answer comes "
                                "straight from the report."),
                      self.fetch, self.chat, ft.Row([self.question, self.send]), self.facts,
                      ft.Row([self.voice], wrap=True)),
        ]

    async def ask(self) -> None:
        asked, self.question.value = self.question.value, ""
        await self.app.control.ask(asked)

    async def free(self) -> None:
        await self.app.control.unload()

    async def speak(self) -> None:
        self.state.voice = self.voice.value

    async def get_model(self) -> None:
        control = self.app.control
        await self.app.download(control.karo_model()[0], None, control.fetch_karo)

    async def beat(self) -> None:
        await self.app.control.pulse()

    async def retest(self, part: str) -> None:
        await self.app.control.run("l2", part)

    async def cancel(self) -> None:
        self.app.control.cancel()

    def sync(self) -> None:
        state, control = self.state, self.app.control
        self._sync_pulse()
        self.voice.value = state.voice
        proof = state.egress
        if proof is None:
            self.egress.content = look.badge("NIC-05: not asked yet", "NOT_CHECKED")
        elif proof["status"] == "OK":
            self.egress.content = look.badge("NIC-05: 0 outbound", "OK", proof.get("told"))
        else:
            self.egress.content = look.badge(f"NIC-05: {look.WORDS[proof['status']]}", proof["status"],
                                             proof.get("told"))
        held = state.karo_gb
        self.memory.value = ("loaded" if state.karo_loaded else "not loaded") if held is None or ON_PHONE else \
            f"{held:.1f} GB on the card" if held else "0 MB on the card"
        self.unload.disabled = state.asking or not (held or state.karo_loaded)
        name, path = control.known_karo_model()
        fetching = state.working if state.working and state.working.kind == "fetch" else None
        self.fetch.controls = []
        if fetching:
            at, size = fetching.download or (0, 1)
            self.fetch.controls = [ft.ProgressBar(value=fetching.share, width=260, bar_height=8, border_radius=4),
                                   look.soft(f"{at / 1e9:.2f} of {size / 1e9:.2f} GB"),
                                   ft.TextButton("Cancel", on_click=self.does(self.cancel))]
        elif path is None:
            size = next(model["size_bytes"] for model in installed_models() if model["id"] == name) / 1e9
            self.fetch.controls = [ft.FilledButton(f"Download {name}, {size:.1f} GB", icon=ft.Icons.DOWNLOAD,
                                                   disabled=self.busy, on_click=self.does(self.get_model))]
        ready = state.report is not None and path is not None and not self.busy
        self.question.disabled = self.send.disabled = not ready
        self.question.hint_text = "Ask about this report" if state.report else "Open or make a report first"
        self.chat.controls = [self._line(line) for line in state.chat]
        self.facts.controls = [look.soft(f"From the report: {fact}", 13) for fact in control.facts()]

    def _line(self, line) -> ft.Control:
        mine = line.who == "you"
        parts = [ft.Text(line.text or "…", selectable=True)]
        if line.warning:
            parts.append(ft.Row([look.sign("NOTE", 18), look.soft(line.warning, 12, expand=True)]))
        return ft.Row([ft.Container(
            ft.Column(parts, tight=True, spacing=8), padding=12, border_radius=12, expand=True,
            bgcolor=ft.Colors.SECONDARY_CONTAINER if mine else ft.Colors.SURFACE,
            margin=ft.Margin.only(left=60) if mine else ft.Margin.only(right=60))])

    def _sync_pulse(self) -> None:
        state = self.state
        self.pulse.disabled = self.busy
        working = state.working if state.working and state.working.kind == "pulse" else None
        if working:
            self.pulse_told.controls = [ft.ProgressBar(value=working.share, bar_height=8, border_radius=4),
                                        look.soft(working.test or working.said)]
            return
        done = state.pulse
        if not done:
            self.pulse_told.controls = [look.soft("Not checked since this window was opened.")]
            return
        drifted, rows = done.get("drift", []), done["report"].get("pulse_diff") or []
        line = "Nothing has drifted." if not drifted else f"Drift: {', '.join(drifted).replace('_', ' ')}."
        self.pulse_told.controls = [
            ft.Row([look.sign("NOTE" if drifted else "OK"),
                    ft.Text(f"{line} Done in {done['seconds']:.1f} s.", weight=ft.FontWeight.W_600, expand=True)]),
            *[look.soft(told, 13) for told in pulse.lines(rows, drifted, done.get("starts_on_record", 0))],
            ft.Row([ft.OutlinedButton(f"Test {part} again", disabled=self.busy, on_click=self.does(self.retest, name))
                    for part in done.get("retest", []) if (name := self.app.control.part_named(part))], wrap=True)]


SCREENS = (Choose, Live, Report, Match, Karo)
