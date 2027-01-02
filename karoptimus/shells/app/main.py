"""One window for Linux, Windows, macOS and Android. `karoptimus-gui` or `python -m karoptimus.shells.app` opens it."""

import argparse
import asyncio
import contextlib
import os
import sys
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

try:
    import flet as ft
except ImportError as error:
    raise SystemExit("The window needs Flet. Install karoptimus with its extra \"gui\", see docs/INSTALL.md: "
                     "karoptimus[gui]") from error

from karoptimus import __version__
from karoptimus.adapters import here
from karoptimus.adapters.shared import reveal
from karoptimus.engine import desktop_entry, diagnostics
from karoptimus.runtime import atomic
from karoptimus.runtime.store import LOCAL
from karoptimus.shells.app import asking, proof, settings, theme
from karoptimus.shells.app.awake import Awake
from karoptimus.shells.app.control import Busy, Control
from karoptimus.shells.app.fleet_view import Fleet
from karoptimus.shells.app.health import Idle, Live, Result
from karoptimus.shells.app.karo_view import Karo
from karoptimus.shells.app.library import title_of, told_size
from karoptimus.shells.app.microphone import Microphone
from karoptimus.shells.app.state import DEVICE
from karoptimus.shells.app.status import ScopeSwitcher, StatusPill
from karoptimus.shells.app.studio import Studio

ON_PHONE = here.NAME == "android"
BEAT_S, QUICK_BEAT_S = 0.3, 0.1     # how often the window looks into the mailbox, and while an answer is written
TOAST_S = 3.0
SPACES = (("health", "Health", ft.Icons.MONITOR_HEART_OUTLINED),
          ("studio", "AI Studio", ft.Icons.AUTO_AWESOME_OUTLINED),
          ("karo", "Karo", ft.Icons.FORUM_OUTLINED))
RESIZED = 160           # dp. A window that got this much wider or narrower is drawn anew
GLOW, GLOW_LIGHT = 0.07, 0.04       # behind the pages where Karo doesn't speak


class Place(ft.Container):
    """One of the three spaces in the sidebar, or at the bottom of a phone."""

    def __init__(self, name: str, icon: ft.IconData, on_click: Callable):
        self.sign, self.word = ft.Icon(icon, size=22), ft.Text(name, size=14, weight=ft.FontWeight.W_600,
                                                                         no_wrap=True, overflow=ft.TextOverflow.VISIBLE)
        self._pair = [self.sign, self.word]
        super().__init__(border_radius=12, on_click=on_click, ink=True, tooltip=name, animate=theme.QUICK)

    def show(self, on: bool, form: str) -> None:
        """`form`: line (the word beside the sign) or tab (the word below it)."""
        self.sign.color = theme.ACCENT if on else theme.SOFT
        self.word.color = theme.INK if on else theme.SOFT
        self.word.size = 14 if form == "line" else theme.TAB
        self.bgcolor = theme.RAISED_2 if on and form != "tab" else None
        self.expand, self.height = form == "tab", 56 if form == "tab" else theme.TOUCH
        if form == "line":
            self.content = ft.Row(self._pair, spacing=12)
            self.padding = ft.Padding.symmetric(horizontal=14)
        else:
            self.content = ft.Column(self._pair, spacing=2, alignment=ft.MainAxisAlignment.CENTER,
                                     horizontal_alignment=ft.CrossAxisAlignment.CENTER)
            self.padding = 0            # "AI Studio" in large letters needs all of a quarter of a small phone
            self.alignment = ft.Alignment.CENTER


class App:
    def __init__(self, page: ft.Page, control: Control | None = None):
        self.page, self.control = page, control or Control()
        self.files, self.awake = ft.FilePicker(), Awake()      # one of each for the whole life of the window
        self.clipboard, self.browser, self.places_of = ft.Clipboard(), ft.UrlLauncher(), ft.StoragePaths()
        self.reveal = reveal.show
        self.sheet: ft.AlertDialog | None = None
        self.settings_open: settings.Settings | None = None
        self.proof_open: settings.Proof | None = None
        self.faces = {"idle": Idle(self), "live": Live(self), "fleet": Fleet(self), "result": Result(self),
                      "studio": Studio(self), "karo": Karo(self)}
        self.places = {key: Place(name, icon, lambda _, key=key: self.go(key)) for key, name, icon in SPACES}
        self.gear = Place("Settings", ft.Icons.SETTINGS_OUTLINED, lambda _: self.settings())
        self.message = theme.body("", expand=True)
        self.told = ft.Container(ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, color=theme.ACCENT), self.message,
                                         theme.small(ft.Icons.CLOSE, "Close", lambda _: self.hush())], spacing=12),
                                 visible=False, border_radius=14, bgcolor=theme.RAISED_2,
                                 padding=ft.Padding.only(left=16, right=6, top=4, bottom=4))
        self.trouble_told = ft.Container(theme.card(
            theme.head("Something didn't work here"),
            theme.body("Your reports are safe, and nothing was sent. You can go on. If it happens again, copy the "
                      "details and report it."),
            ft.Row([theme.primary("Copy diagnostic details", self.does(self.copy_details), ft.Icons.CONTENT_COPY,
                                 height=theme.TOUCH),
                    theme.quiet("Report a problem", icon=ft.Icons.BUG_REPORT_OUTLINED, url=diagnostics.REPORT_BUG,
                               height=theme.TOUCH),
                    theme.link("Close", lambda _: self.go_on(), height=theme.TOUCH)],
                   wrap=True, spacing=12, run_spacing=12)), visible=False)
        self.body = ft.Container(expand=True)
        self.pill, self.scope = StatusPill(self), ScopeSwitcher(self)
        self.top = ft.Row([ft.Container(self.pill, expand=True, alignment=ft.Alignment.CENTER), self.scope], spacing=12)
        self.ambient, self.glows = theme.ambient()
        self.open_now, self.form = True, "line"
        self._shape, self._wide = None, 0.0     # what the faces are drawn for
        self.sets_up = "KAROPTIMUS_PROOF" not in os.environ     # the tools that try out this window fetch nothing
        self._toast_until = 0.0

    def show(self) -> None:
        self.brand = ft.Row([theme.monogram(28), theme.head("KarOptimus", 16)], spacing=10)
        self.side = ft.Container(border=ft.Border.only(right=ft.BorderSide(1, theme.LINE)), bgcolor=theme.SIDE)
        self.bottom = ft.Container(border=ft.Border.only(top=ft.BorderSide(1, theme.LINE)), bgcolor=theme.SIDE,
                                   padding=ft.Padding.symmetric(vertical=4, horizontal=4))
        self.room = ft.Container(ft.Column([self.top, self.told, self.trouble_told, self.body], expand=True, spacing=12,
                                           horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                                 left=0, right=0, top=0, bottom=0)
        self.canvas = ft.Container(ft.Stack([self.ambient, self.room], expand=True), expand=True,
                                   clip_behavior=ft.ClipBehavior.HARD_EDGE)     # nothing of a page over the sidebar
        middle = ft.Row([self.side, self.canvas], expand=True, spacing=0,
                        vertical_alignment=ft.CrossAxisAlignment.STRETCH)
        self.page.add(ft.SafeArea(ft.Column([middle, self.bottom], expand=True, spacing=0,
                                            horizontal_alignment=ft.CrossAxisAlignment.STRETCH), expand=True))
        self.page.on_resize = lambda _: self.fit()
        self.page.on_disconnect = self.page.on_close = lambda _: self.close()
        self.page.on_keyboard_event = self.key
        if self.page.on_error is None:
            self.page.on_error = lambda event: self.trouble(str(event.data))
        if ON_PHONE:
            self.page.on_app_lifecycle_state_change = self.leave
            self.page.views[0].on_confirm_pop = self.back
            self.control.state.message = self.control.what_is_due()
        self.fit()
        self.page.run_task(self.begin)
        self.page.run_task(self.beat)

    async def begin(self) -> None:
        """The last report of this machine, while the first screen is already there."""
        await self.do(self.control.open_latest)
        await asyncio.to_thread(self.control.desk.tidy)
        await asyncio.to_thread(self.control.talk.look)
        self.sync()                     # now the microphone may be there

    async def set_up(self) -> None:
        """Karo's parts, after a tap on Karo. Opening the app alone fetches not one byte."""
        if self.sets_up:
            await asyncio.to_thread(self.control.set_up)
            self.sync()

    async def set_up_now(self) -> None:
        """Somebody said yes to mobile data."""
        await asyncio.to_thread(self.control.set_up, True)

    def fit(self) -> None:
        """The spaces stand at the side of tablets and computers, and at the bottom of phones. Called again whenever
        somebody turns, folds or resizes it."""
        wide, high = self.page.width or theme.WIDE, self.page.height or theme.TALL
        band = sum(wide >= at for at in theme.BREAKS)
        before = self.form
        self.form = "tab" if wide < theme.WIDE or high < theme.TALL else "line"
        if (band, self.form) != self._shape or abs(wide - self._wide) >= RESIZED:
            self._wide = wide
            for face in self.faces.values():        # the ones behind it too, so they fit when somebody opens them
                face.reflow()
        self._shape = band, self.form
        if self.side.content is not None or self.bottom.content is not None:
            if before == self.form:             # the same places as before, only a little wider or narrower
                self.sync()
                return
        side = self.form != "tab"
        self.side.visible, self.bottom.visible = side, not side
        self.room.padding = ft.Padding.only(left=28, right=28, top=20, bottom=16) if side else \
            ft.Padding.only(left=14, right=14, top=10, bottom=8)
        places = [*self.places.values()]
        # One control can only stand in one place, so the other one lets go of it first.
        self.side.content = self.bottom.content = None
        self.page.update()
        if side:
            self.side.width, self.side.padding = theme.RAIL, 14
            self.side.content = ft.Column([
                ft.Container(self.brand, padding=ft.Padding.only(left=4, top=8, bottom=20)),
                *places, ft.Container(expand=True), self.gear], spacing=6,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        else:
            self.bottom.content = ft.Row([*places, self.gear], spacing=0)
        self.sync()

    # ---- Buttons ----

    def does(self, action: Callable, *arguments) -> Callable:
        """A handler for a button. Errors become a line for the person and never a red screen."""
        async def handle(_: ft.ControlEvent) -> None:
            await self.do(action, *arguments)
        return handle

    def run(self, action: Callable, *arguments) -> None:
        self.page.run_task(self.do, action, *arguments)

    def go(self, space: str) -> None:
        state = self.control.state
        if state.space == "karo" and space == "health" and not (state.asking or state.speaking):
            self.run(self.control.unload)       # nobody talks to him any more
        if space == "karo" and state.space != space:
            self.page.run_task(self.set_up)
        self.control.show(space)
        self.sync()

    async def key(self, event: ft.KeyboardEvent) -> None:
        """Ctrl or Cmd with 1, 2 and 3 for the spaces, R for the quick check, O for a report, D to speak and a comma for
        the settings. Esc closes a sheet by itself, and it cancels a recording. The settings list them."""
        if event.key == "Escape" and not self.sheet:
            self.control.talk.cancel()
        if not (event.ctrl or event.meta) or event.alt or event.shift or self.sheet:
            return
        if event.key in ("1", "2", "3"):
            self.go(SPACES[int(event.key) - 1][0])
        elif event.key.upper() == "R":
            await self.do(self.control.run, "l1")
        elif event.key.upper() == "O":
            await self.do(self.pick_report)
        elif event.key.upper() == "D":
            await self.speak()
        elif event.key in (",", "Comma"):
            self.settings()

    async def speak(self) -> None:
        """The same as a tap on the microphone, or on its tick."""
        mic = self.mic()
        if mic is None:
            return
        if mic.open:
            await mic.done()
        elif mic.button.visible and not mic.button.disabled:
            await self.do(mic.tap)

    def mic(self) -> Microphone | None:
        """The one of the field that stands on the screen."""
        space = self.control.state.space
        face = self.faces["studio"].view if space == "studio" else self.faces[space] if space == "karo" else None
        return getattr(face, "mic", None)

    # ---- Sheets ----

    def show_sheet(self, dialog: ft.AlertDialog) -> None:
        def gone(_: ft.ControlEvent) -> None:       # Esc, or a tap beside it
            if self.sheet is dialog:
                self.sheet = self.settings_open = self.proof_open = None
        dialog.on_dismiss = gone
        self.sheet = dialog
        self.page.show_dialog(dialog)

    def close_sheet(self, _: ft.ControlEvent | None = None) -> None:
        if self.sheet:
            self.sheet = self.settings_open = self.proof_open = None
            self.page.pop_dialog()

    def more_checks(self) -> None:
        self.show_sheet(settings.more_checks(self))

    def advice(self, test: dict, told: dict) -> None:
        self.show_sheet(settings.advice(self, test, told))

    def settings(self) -> None:
        self.control._read_schedule()
        opened = settings.Settings(self)
        self.show_sheet(opened.dialog)
        self.settings_open = opened
        self.sync()

    def proof(self) -> None:
        opened = settings.Proof(self)
        self.show_sheet(opened.dialog)
        self.proof_open = opened
        self.sync()

    def ask_first(self, title: str, text: str, yes: str, action: Callable,
                  other: tuple[str, Callable] | None = None, danger: bool = False) -> None:
        """`other`: a second way to go on, with its own button."""
        def goes(chosen: Callable) -> Callable:
            async def go(_: ft.ControlEvent) -> None:
                self.close_sheet()
                await self.do(chosen)
            return go
        self.show_sheet(ft.AlertDialog(
            title=theme.head(title, theme.SECTION), content=ft.Container(theme.body(text), width=420), modal=False,
            bgcolor=theme.RAISED, shape=ft.RoundedRectangleBorder(radius=20),
            actions=[theme.link("Not now", self.close_sheet, height=theme.TOUCH),
                     *([theme.quiet(other[0], goes(other[1]), height=theme.TOUCH)] if other else []),
                     theme.quiet(yes, goes(action), danger=True, height=theme.TOUCH) if danger else
                     theme.primary(yes, goes(action), height=theme.TOUCH)]))

    def toast(self, text: str) -> None:
        """A word that something is done. It goes by itself."""
        self.page.show_dialog(ft.SnackBar(ft.Text(text, color=theme.INK), bgcolor=theme.RAISED_2, width=320,
                                          duration=int(TOAST_S * 1000), behavior=ft.SnackBarBehavior.FLOATING,
                                          shape=ft.StadiumBorder(), elevation=0))

    # ---- When something breaks ----

    def trouble(self, error: BaseException | str) -> None:
        """The last net. An error that nobody expected becomes a calm card with a way on, and never a dead window."""
        print(f"karoptimus: {diagnostics.details(error)}", file=sys.stderr, flush=True)
        self.control.state.trouble = diagnostics.details(error)
        self.control.log.write("error", told=self.control.state.trouble)
        self.trouble_told.visible = True
        with contextlib.suppress(Exception):
            self.page.update()

    def go_on(self) -> None:
        self.trouble_told.visible = False
        self.sync()

    async def copy_details(self) -> None:
        await self.clipboard.set(self.control.state.trouble or diagnostics.details("none"))
        self.toast("Copied. Read it once before you post it.")

    async def copy_trace(self) -> None:
        await self.clipboard.set(self.control.debug_trace())
        self.toast("Copied the last lines. Read them once before you post them.")

    def hush(self) -> None:
        self.control.state.message = ""
        self.sync()

    # ---- Drawing ----

    def sync(self) -> None:
        try:
            self._sync()
        except Exception as error:
            self.trouble(error)

    def _toasts(self) -> None:
        """One after the other, each for three seconds. A sheet that is open comes first."""
        toasts = self.control.state.toasts
        if toasts and not self.sheet and time.monotonic() > self._toast_until:
            self._toast_until = time.monotonic() + TOAST_S + 0.5
            self.toast(toasts.pop(0))

    def _sync(self) -> None:
        state = self.control.state
        self.control.talk.seen(self.control.place)
        face = self.faces[state.view if state.space == "health" else state.space]
        if self.body.content is not face.root:          # a list that got shorter while nobody saw it breaks Flutter's
            self.body.content = face.root               # copy of it, so the face comes back before it changes
            self.page.update()
        face.sync()
        for key, place in self.places.items():
            place.show(key == state.space, self.form)
        self.gear.show(False, self.form)
        self.message.value, self.told.visible = state.message, bool(state.message)
        self.pill.sync()
        self.scope.sync()
        self.top.visible = self.pill.visible or self.scope.visible
        strong = self.faces["karo"].glow() if state.space == "karo" else GLOW_LIGHT if state.light else GLOW
        for light in self.glows:
            light.opacity = strong
        for opened in (self.settings_open, self.proof_open):
            if opened:
                opened.sync()
        self.page.theme_mode = ft.ThemeMode.LIGHT if state.light else ft.ThemeMode.DARK
        if ON_PHONE:        # the back key only leaves the app from the first screen, and when nothing runs
            self.page.views[0].can_pop = state.space == "health" and state.view == "idle"
        self.page.update()

    async def beat(self) -> None:
        while self.open_now:
            busy = self.control.desk.busy or self.control.talk.phase or self.control.state.speaking
            await asyncio.sleep(QUICK_BEAT_S if busy or self.control.state.asking else BEAT_S)
            state = self.control.state
            before = state.karo_gb, state.karo_loaded
            try:
                self.control.look_at_karo()
                news = self.control.deliver() | self.control.desk.look() | self.control.look_at_voice()
                if turn := self.control.next_offer():
                    self.page.run_task(self.do, self.control.go_on_with, turn)
                if news or busy or (state.karo_gb, state.karo_loaded) != before:
                    self.sync()
                self._toasts()
            except Exception as error:      # without this the window would never hear of anything again
                self.trouble(error)
            try:
                await self.awake.follow(state.working, self.control.library)
            except Exception as error:      # the work goes on without it, as long as the app stays on the screen
                print(f"awake: {type(error).__name__}: {error}", file=sys.stderr, flush=True)

    def leave(self, event: ft.AppLifecycleStateChangeEvent) -> None:
        if event.state in (ft.AppLifecycleState.HIDE, ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.DETACH):
            self.control.left_the_screen()
            self.page.run_task(self.control.put_away)

    async def back(self, _: ft.ControlEvent) -> None:
        await self.page.views[0].confirm_pop(self.control.back())
        self.sync()

    # ---- Work ----

    async def do(self, action: Callable, *arguments) -> None:
        """Everything a button starts goes through here, so that an error becomes a sentence."""
        task = asyncio.ensure_future(action(*arguments))
        await asyncio.sleep(0)          # the button shows at once that something began
        self.sync()
        try:
            await task
        except Busy as told:
            self.control.state.message = str(told) or "Something is running already. One thing at a time."
        except (OSError, ValueError, RuntimeError) as error:
            self.control.state.message = str(error)[:300]
        except Exception as error:
            self.trouble(error)
        self.sync()

    async def open(self, path: Path) -> None:
        self.control.open(path)
        self.control.set_scope(LOCAL)       # a report is about one machine
        self.control.state.space, self.control.state.showing = "health", True

    async def which_report(self) -> Path | None:
        files = await self.files.pick_files(dialog_title="Open a report", allowed_extensions=["zip"],
                                            file_type=ft.FilePickerFileType.CUSTOM)
        return Path(files[0].path) if files and files[0].path else None

    async def pick_report(self) -> None:
        if path := await self.which_report():
            await self.open(path)

    async def save(self, name: str, data: bytes) -> bool:
        """The person chooses a place. False if they changed their mind."""
        if ON_PHONE:                    # Android writes the file there itself
            return bool(await self.files.save_file(file_name=name, src_bytes=data))
        ending = name.rpartition(".")[2]
        target = await self.files.save_file(dialog_title=f"Save {name}", file_name=name, allowed_extensions=[ending],
                                            file_type=ft.FilePickerFileType.CUSTOM)
        if not target:
            return False
        path = Path(target)
        path = path if path.suffix else path.with_name(f"{path.name}.{ending}")
        await asyncio.to_thread(atomic.write, path, data)
        return True

    # ---- Out into the browser, and only on a tap ----

    async def browse(self, address: str) -> None:
        await self.browser.launch_url(address)

    async def star(self) -> None:
        self.control.stop_asking()
        await self.browse(diagnostics.REPOSITORY)

    async def downloads(self) -> Path | None:
        try:
            found = await self.places_of.get_downloads_directory()
        except Exception as error:      # a system without such a folder
            print(f"downloads: {type(error).__name__}", file=sys.stderr, flush=True)
            found = None
        return Path(found) if found else None

    async def share_by_hand(self) -> None:
        """A file for the person, the folder it lies in, and the page where they may drag it. KarOptimus sends it
        nowhere."""
        state = self.control.state
        if ON_PHONE:
            data = await asyncio.to_thread(self.control.by_hand)
            if await asyncio.to_thread(here.share_sheet(), asking.FILE, data, asking.CHOOSER):
                where = "in Downloads/KarOptimus"
            elif await self.save(asking.FILE, data):        # Android 8 and 9, or a phone without the shared folder
                where = "where you put it"
            else:
                return
            state.toasts.append("Saved · Ready to share")
            state.shared = f"{asking.FILE} is {where}. KarOptimus itself sent it nowhere. Thank you."
            self.control.stop_asking()
            return
        folder = await self.downloads()
        file = await asyncio.to_thread(self.control.hand_over, asking.FILE, folder)
        await asyncio.to_thread(self.reveal, file, here.NAME)
        self.control.stop_asking()
        state.toasts.append(asking.SAVED if file.parent == folder else "Saved · Ready to attach")
        state.shared = (f"{asking.FILE} is in {file.parent.name}. Look into it, then attach it to the page that "
                        "has just opened. Thank you.")
        await self.browse(diagnostics.SHARE_HARDWARE)

    async def run_part(self, part: str) -> None:
        """A part starts at once, unless one of its tests writes many gigabytes. That needs a yes of its own."""
        heavy_gb = self.control.heavy_write_gb(part)

        async def go(heavy_writes: bool) -> None:
            await self.control.run("l2", part, heavy_writes=heavy_writes)
        if heavy_gb is None:
            await go(False)
            return
        self.ask_first("Also the heavy write test?",
                       f"SSD-06 writes up to {heavy_gb:.1f} GB to find the speed behind the drive's fast lane. That "
                       "wears the drive a little, and the file is deleted afterwards. All other tests of the drive "
                       "run without it.", "Skip SSD-06", partial(go, False),
                       (f"Write up to {heavy_gb:.1f} GB", partial(go, True)))

    async def get(self, name: str) -> None:
        """One click. Only a line that costs money, or a full drive, says something first."""
        if costs := await asyncio.to_thread(self.control.before_get, name):
            async def go() -> None:
                self.control.get(name, metered_ok=True)
            self.ask_first("Use mobile data?", costs, "Download anyway", go)
        else:
            self.control.get(name)

    async def uninstall(self, name: str) -> None:
        """The sheet before everything of a model leaves this computer."""
        library = self.control.library
        entry = library.entries[name]
        title, action = title_of(entry), partial(self.control.uninstall, name)
        if "path" in entry:
            self.ask_first(f"Remove {title} from the list?", "Your file stays where it is.", "Remove", action,
                           danger=True)
            return
        freed = await asyncio.to_thread(library.frees, name)
        note = next((f" {one.note}." for one in library.installed(self.control.karo_names())
                     if one.name == name and one.note and not one.begun), "")
        self.ask_first(f"Remove {title} and free {told_size(freed)}?",
                       f"All of its files leave this {DEVICE}.{note} You can get it again at any time.", "Uninstall",
                       action, danger=True)

    async def prove(self, file: Path) -> None:
        await asyncio.to_thread(proof.write, file)
        self.close()
        await self.page.window.destroy()

    def close(self) -> None:
        if self.open_now:
            self.open_now = False
            self.control.close()


def configure_page(page: ft.Page) -> None:
    page.title = f"KarOptimus {__version__}"
    page.padding = 0
    page.theme, page.dark_theme = theme.themes()
    page.theme_mode, page.bgcolor = ft.ThemeMode.DARK, ft.Colors.SURFACE
    if not ON_PHONE:
        page.window.width, page.window.height = 1200, 800
        page.window.min_width, page.window.min_height = 380, 560


def no_window(page: ft.Page, error: Exception) -> None:
    """The smallest page that still helps. It uses nothing of ours that could break a second time."""
    told, clipboard = diagnostics.details(error), ft.Clipboard()
    print(f"karoptimus: {told}", file=sys.stderr, flush=True)

    async def copy(_: ft.ControlEvent) -> None:
        await clipboard.set(told)
    page.clean()
    page.add(ft.SafeArea(ft.Column([
        ft.Text("KarOptimus couldn't open its window", size=22, weight=ft.FontWeight.W_600),
        ft.Text("Nothing was changed and nothing was sent. Close it and open it again. If that doesn't help, copy the "
                "details and report the problem."),
        ft.Row([ft.FilledButton("Copy diagnostic details", on_click=copy),
                ft.OutlinedButton("Report a problem", url=diagnostics.REPORT_BUG)], wrap=True)], spacing=16),
        minimum_padding=24))


async def show_in_the_dock() -> None:
    await asyncio.to_thread(desktop_entry.show_our_sign)


def main(page: ft.Page) -> None:
    try:
        app = App(page)
        app.show()
    except Exception as error:      # not even the first screen came up
        no_window(page, error)
        return
    page.run_task(show_in_the_dock)
    if path := os.environ.get("KAROPTIMUS_OPEN"):       # a report to begin with
        page.run_task(app.do, app.open, Path(path))
    if path := os.environ.get("KAROPTIMUS_PROOF"):      # asked by tools/try_desktop.py
        page.run_task(app.prove, Path(path))


def entry(words: list[str] | None = None) -> None:
    """The command `karoptimus-gui`. `--help` and `--version` answer without a screen."""
    parser = argparse.ArgumentParser("karoptimus-gui", description="Opens the window of KarOptimus.")
    parser.add_argument("report", nargs="?", type=Path, help="a bundle to begin with, for example mine.zip")
    parser.add_argument("--version", action="version", version=f"karoptimus {__version__}")
    asked = parser.parse_args(words)
    if asked.report:
        os.environ["KAROPTIMUS_OPEN"] = str(asked.report.resolve())
    start()


def start() -> None:
    ft.run(main, before_main=configure_page, no_cdn=True)


if __name__ == "__main__":
    entry()
