"""The sheets in front of the three spaces: more checks, the settings, one finding, and the engineering proof."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import flet as ft

from app_flet import look
from app_flet.space import LICENSE, ON_PHONE, SHARE
from app_flet.state import ALL, DEVICE, LEVELS
from karoptimus import __version__
from karoptimus.engine import diagnostics, kinds, reference, scheduler
from karoptimus.registry.help import installed_reasons
from karoptimus.report import curves

if TYPE_CHECKING:
    from app_flet.main import App

LEVEL_ICONS = {"l2": ft.Icons.TUNE, "l3": ft.Icons.LOCAL_FIRE_DEPARTMENT_OUTLINED, "l4": ft.Icons.BEDTIME_OUTLINED}
PART_ICONS = {"Power and battery": ft.Icons.BATTERY_CHARGING_FULL, "Cooling": ft.Icons.AIR,
              "Processor": ft.Icons.MEMORY, "Graphics compute": ft.Icons.DEVELOPER_BOARD,
              "Memory": ft.Icons.VIEW_AGENDA_OUTLINED, "Graphics memory": ft.Icons.LAYERS_OUTLINED,
              "SSD": ft.Icons.STORAGE, "Links": ft.Icons.CABLE, "Network": ft.Icons.LAN_OUTLINED,
              "System and drivers": ft.Icons.SETTINGS_SUGGEST_OUTLINED, "AI answers": ft.Icons.AUTO_AWESOME_OUTLINED,
              "Training": ft.Icons.MODEL_TRAINING, "Everything at once": ft.Icons.ALL_INCLUSIVE}
JOBS = {"pulse": ("Startup Pulse", f"30 seconds. Is this {DEVICE} as good as on its best day?"),
        "quick": ("Quick Check", "About 3 minutes"),
        "deep": ("Deep check", "Cooling and memory, up to an hour"),
        "notify": ("Notifications", "Smart tells you about a new problem at once")}
PLANTED = "Before the first test, one fault of each kind was planted, and the detector had to find all of them"
GATE = ("A check only starts while the computer is plugged in and idle. Otherwise it waits for another time.")
PHONE = "Android lets no app do this by itself. KarOptimus tells you what is due when you open it."
NETWORK = ("Each check asks two public servers for the time, unless offline mode is on. The network tests load a "
           "public file. No report, no question and no picture is ever sent.")
KEYS = (("Health, AI Studio, Karo", "Ctrl or ⌘ + 1, 2, 3"), ("Run Quick Check", "Ctrl or ⌘ + R"),
        ("Talk to an AI, and done", "Ctrl or ⌘ + D"), ("Open a report", "Ctrl or ⌘ + O"), ("Settings", "Ctrl or ⌘ + ,"))
CURVES = {"cpu": "#2997ff", "gpu0": "#ff8a4c", "gpu1": "#00c49f", "machine": "#e0a526"}
CURVES_LIGHT = {"cpu": "#0071e3", "gpu0": "#d65a18", "gpu1": "#00856b", "machine": "#a06f00"}


# ---- More checks ----

def more_checks(app: App) -> ft.AlertDialog:
    def leads(action, *arguments):
        async def go(_: ft.ControlEvent) -> None:
            app.close_sheet()
            await app.do(action, *arguments)
        return go

    async def level(key: str) -> None:
        chosen = next(one for one in LEVELS if one.key == key)
        app.ask_first(f"{chosen.title}, {chosen.time}", chosen.warning, "Start now", partial(app.control.run, key))

    async def parts() -> None:
        app.show_sheet(part_list(app))
    lines = [look.line_to(LEVEL_ICONS[one.key], one.title, one.told, leads(parts) if one.key == "l2" else
                          leads(level, one.key), one.time) for one in LEVELS if one.key in LEVEL_ICONS]
    lines.append(look.line_to(ft.Icons.MONITOR_HEART_OUTLINED, "Startup Pulse", "As good as on its best day?",
                              leads(app.control.pulse), "30 s"))
    return look.sheet("More checks", [
        ft.Column(lines, spacing=2, tight=True), ft.Divider(height=1, color=look.LINE),
        look.line_to(ft.Icons.FOLDER_OPEN, "Open a report", f"A .zip from this {DEVICE} or another one",
                     leads(app.pick_report))], app.close_sheet)


def part_list(app: App) -> ft.AlertDialog:
    def leads(part: str):
        async def go(_: ft.ControlEvent) -> None:
            app.close_sheet()
            await app.do(app.run_part, part)
        return go
    return look.sheet("Check One Part", [ft.Column([
        look.line_to(PART_ICONS.get(part, ft.Icons.CHECK_CIRCLE_OUTLINE), part, "", leads(part))
        for part in app.control.parts], spacing=0, tight=True)], app.close_sheet, wide=460)


# ---- One finding ----

def advice(app: App, test: dict, told: dict) -> ft.AlertDialog:
    steps = [ft.Row([look.soft(f"{number}", 15), look.body(step, expand=True)], spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.START) for number, step in enumerate(told["next"], 1)]
    return look.sheet(test["name"], [
        ft.Row([look.badge("Needs attention" if test["status"] == "FAIL" else "Worth knowing",
                           *look.STATUS[test["status"]])]),
        look.body(told["means"]), *([look.head("What to do", 15), *steps] if steps else []),
        look.soft(f"{test['id']}, {test['part']}", 12)], app.close_sheet)


# ---- Settings ----

class Settings:
    """Built anew each time that somebody opens it, and kept in step while it's open."""

    def __init__(self, app: App):
        self.app, state = app, app.control.state
        self.offline = ft.Switch(value=state.offline, on_change=app.does(self.set_offline))
        self.unfiltered = ft.Switch(value=state.unfiltered, on_change=app.does(self.set_unfiltered))
        self.light = ft.Switch(value=state.light, on_change=app.does(self.set_light))
        self.battery = ft.Switch(value=state.schedule.battery_ok, on_change=app.does(self.set_battery))
        self.choices = {name: ft.Dropdown(
            label=JOBS[name][0], value=getattr(state.schedule, name), expand=True, tooltip=JOBS[name][1],
            options=[ft.DropdownOption(key=key, text=scheduler.LABELS[key]) for key in keys],
            on_select=app.does(self.choose, name)) for name, keys in scheduler.CHOICES.items()}
        self.last = ft.Column([], spacing=4, tight=True)
        schedule = ft.Column([*(ft.Row([box]) for box in self.choices.values()),
                              look.switch_line("Also on battery, from 70% on", self.battery),
                              look.soft(PHONE if ON_PHONE else GATE), self.last], spacing=14, tight=True)
        links = [("Privacy", ft.Icons.LOCK_OUTLINE, diagnostics.PRIVACY),
                 ("What a report holds", ft.Icons.DESCRIPTION_OUTLINED, SHARE),
                 ("Report a problem", ft.Icons.BUG_REPORT_OUTLINED, diagnostics.REPORT_BUG),
                 ("Share how it ran on my computer", ft.Icons.VOLUNTEER_ACTIVISM_OUTLINED, diagnostics.SHARE_HARDWARE),
                 (diagnostics.MAIL, ft.Icons.MAIL_OUTLINE, f"mailto:{diagnostics.MAIL}")]
        about = ft.Column([
            look.soft(NETWORK), *(ft.TextButton(name, icon=icon, url=url, height=look.TOUCH) for name, icon, url
                                  in links),
            ft.TextButton("Copy diagnostic details", icon=ft.Icons.CONTENT_COPY, height=look.TOUCH,
                          on_click=app.does(app.copy_details)),
            look.soft(f"KarOptimus {__version__}. {LICENSE}", 12)], spacing=2, tight=True)
        self.schedule = self._folded("Background Health Schedule & Notifications", self._on_told(), schedule)
        self.dialog = look.sheet("Settings", [
            look.switch_line("Offline mode (skip clock check)", self.offline, f"Not one packet leaves this {DEVICE}"),
            self.schedule,
            look.switch_line("Show Unfiltered / Abliterated Models", self.unfiltered, kinds.UNFILTERED_TOLD),
            look.switch_line("Light colors", self.light),
            *([] if ON_PHONE else [self._folded("Keyboard", KEYS[0][1], ft.Column([
                ft.Row([look.body(told, expand=True), look.soft(key)]) for told, key in KEYS], spacing=10,
                tight=True))]),
            self._folded("Privacy & About", f"Version {__version__}", about)], app.close_sheet)

    def _on_told(self) -> str:
        chosen = self.app.control.state.schedule.on
        return f"On: {', '.join(JOBS[name][0] for name in chosen)}" if chosen else "Off"

    @staticmethod
    def _folded(name: str, told: str, inside: ft.Control) -> ft.ExpansionTile:
        return ft.ExpansionTile(title=look.body(name), subtitle=look.soft(told), controls=[inside],
                                tile_padding=ft.Padding.all(0), shape=ft.RoundedRectangleBorder(),
                                collapsed_shape=ft.RoundedRectangleBorder(), icon_color=look.SOFT,
                                controls_padding=ft.Padding.only(top=8, bottom=16))

    async def set_offline(self) -> None:
        self.app.control.set_offline(self.offline.value)

    async def set_unfiltered(self) -> None:
        self.app.control.set_unfiltered(self.unfiltered.value)

    async def set_light(self) -> None:
        self.app.control.set_light(self.light.value)

    async def set_battery(self) -> None:
        await self.app.control.set_schedule(battery_ok=self.battery.value)

    async def choose(self, name: str) -> None:
        await self.app.control.set_schedule(**{name: self.choices[name].value})

    def sync(self) -> None:
        state = self.app.control.state
        self.offline.value, self.light.value, self.unfiltered.value = state.offline, state.light, state.unfiltered
        for name, box in self.choices.items():
            box.value, box.disabled = getattr(state.schedule, name), state.scheduling
        self.battery.value, self.battery.disabled = state.schedule.battery_ok, state.scheduling
        self.schedule.subtitle.value = self._on_told()
        self.last.controls = [look.soft(line) for line in scheduler.recent(state.schedule_log)]


# ---- The engineering proof ----

class Proof:
    """Everything behind the verdict: each test with its values, the detector, the curves, and the files."""

    def __init__(self, app: App):
        self.app, state = app, app.control.state
        report = state.report
        counts = state.counts()
        faults = report["detector_proof"]["faults"]
        caught = sum(fault["caught"] for fault in faults)
        self.pills = look.Segments([(ALL, "All"), *look.WORDS.items()], state.only_status,
                                   lambda key: app.run(self.only, key), scroll=True)
        self.search = ft.TextField(hint_text="Search a test", prefix_icon=ft.Icons.SEARCH, dense=True,
                                   border=ft.OutlineInputBorder(border_radius=12), on_change=app.does(self.look_for),
                                   value=state.words)
        self.shown, self.rows = look.soft(""), ft.Column([], spacing=0, tight=True)
        self.hide = ft.Switch(value=state.hide_programs, on_change=app.does(self.set_hide))
        self._drawn: tuple = ()
        files = [look.primary("Export Bundle", app.does(self.export), ft.Icons.DOWNLOAD, height=look.TOUCH),
                 look.quiet("Save report.html" if ON_PHONE else "Open report.html", app.does(self.page),
                            ft.Icons.OPEN_IN_NEW, height=look.TOUCH)]
        told = "  ·  ".join(f"{counts[status]} {word}" for status, word in look.WORDS.items() if counts[status])
        self.dialog = look.sheet("Engineering Proof", [
            look.body(report["verdict"]["line"]),
            ft.Row([look.badge(f"Detector {caught}/{len(faults)}", look.GOOD if caught == len(faults) else look.BAD,
                               ft.Icons.VERIFIED_OUTLINED, PLANTED),
                    look.badge(f"{len(report['tests'])} tests: {told}")], wrap=True, spacing=8, run_spacing=8),
            ft.Row(files, wrap=True, spacing=12, run_spacing=8),
            look.switch_line("Hide the names of my programs in what I export", self.hide),
            *self._curves(), look.head("All tests"), self.pills, self.search, self.shown, self.rows],
            app.close_sheet, wide=920)

    def _curves(self) -> list[ft.Control]:
        telemetry, light = self.app.control.state.opened.telemetry, self.app.control.state.light
        colors, end, found = CURVES_LIGHT if light else CURVES, curves.length(telemetry), []
        for sensor, name, unit in curves.CHARTS:
            if series := curves.series(telemetry, sensor):
                keys = [ft.Row([ft.Container(width=14, height=3, border_radius=2,
                                             bgcolor=colors.get(device, look.INK_2)),
                                look.soft(f"{reference.DEVICES.get(device, device)}, highest "
                                          f"{max(value for _, value in points):.0f} {unit}", 12)], spacing=7,
                               tight=True)
                        for device, points in series.items()]
                found.append(ft.Column([
                    look.head(f"{name} in {unit}", 14), ft.Row(keys, wrap=True, spacing=18, run_spacing=4),
                    look.drawing(curves.chart(series, name, unit, end, look.ink(light), colors),
                                 f"{name} of each part over the run", fit=ft.BoxFit.CONTAIN)], spacing=6, tight=True))
        return [look.card(*found, spacing=18, bgcolor=look.FLOOR, padding=18)] if found else []

    async def only(self, key: str) -> None:
        self.app.control.state.only_status = key

    async def look_for(self) -> None:
        self.app.control.state.words = self.search.value

    async def set_hide(self) -> None:
        self.app.control.state.hide_programs = self.hide.value

    async def export(self) -> None:
        name = self.app.control.state.bundle.name
        if await self.app.save(name, self.app.control.to_share()):
            self.app.toast(f"Saved {name}")

    async def page(self) -> None:
        if ON_PHONE:        # no other app may look into our storage, so the page is handed over
            name = f"{self.app.control.state.bundle.stem}.html"
            if await self.app.save(name, self.app.control.page_to_share()):
                self.app.toast(f"Saved {name}")
        else:
            await self.app.control.show_page()

    def sync(self) -> None:
        state = self.app.control.state
        drawn = (state.only_status, state.words)
        if drawn == self._drawn or not state.report:
            return
        self._drawn, tests = drawn, state.tests()
        self.pills.show([(ALL, "All"), *look.WORDS.items()], state.only_status)
        self.shown.value = f"{len(tests)} of {len(state.report['tests'])} tests"
        self.rows.controls = [self._row(test) for test in tests]

    def _row(self, test: dict) -> ft.Control:
        usual = reference.of_test(reference.of_report(self.app.control.state.report), test)
        told = "\n".join(look.value(metric) + (f"  ·  {usual[metric['name']]}" if metric["name"] in usual else "")
                         for metric in test["metrics"][:4])
        why = f"Reason: {test['reason_code']}" if test.get("reason_code") else ""
        if told_how := installed_reasons().get(test.get("reason_code")):
            why += f". {told_how['next'][0]}"
        lines = [ft.Text(told or why, size=13), look.soft(why if told else "", 12),
                 look.soft(test.get("coverage") or "", 12)]
        return ft.Container(
            ft.ResponsiveRow([
                ft.Row([look.sign(test["status"]), ft.Column([look.head(test["name"], 14), look.soft(test["id"], 12)],
                                                             spacing=2, expand=True, tight=True)],
                       col={"xs": 12, "lg": 5}, spacing=10, vertical_alignment=ft.CrossAxisAlignment.START),
                ft.Column([line for line in lines if line.value], spacing=2, tight=True, col={"xs": 12, "lg": 7})],
                vertical_alignment=ft.CrossAxisAlignment.START),
            padding=ft.Padding.symmetric(vertical=10), border=ft.Border(top=ft.BorderSide(1, look.LINE)))
