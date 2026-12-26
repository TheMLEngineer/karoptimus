"""One window for Linux, Windows, macOS and Android. `karoptimus-gui` or `python -m app_flet` opens it."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from pathlib import Path

try:
    import flet as ft
except ImportError as error:
    raise SystemExit("The window needs Flet. Install karoptimus with its extra \"gui\", see docs/INSTALL.md: "
                     "karoptimus[gui]") from error

from app_flet import look
from app_flet.awake import Awake
from app_flet.control import Busy, Control
from app_flet.screens import SCREENS
from karoptimus import __version__
from karoptimus.adapters import here

ON_PHONE = here.NAME == "android"
BEAT_S = 0.3            # the window looks into the mailbox about three times a second
MENU = (("choose", "Choose", ft.Icons.PLAYLIST_PLAY), ("live", "Live run", ft.Icons.SPEED),
        ("report", "Report", ft.Icons.FACT_CHECK_OUTLINED), ("match", "AI", ft.Icons.AUTO_AWESOME_OUTLINED),
        ("karo", "Karo", ft.Icons.FORUM_OUTLINED))


class App:
    def __init__(self, page: ft.Page, control: Control | None = None):
        self.page, self.control = page, control or Control()
        self.files, self.awake = ft.FilePicker(), Awake()      # one of each for the whole life of the window
        self.screens = {screen.name: screen(self) for screen in SCREENS}
        names = [name for name, _, _ in MENU]
        self.rail = ft.NavigationRail(
            destinations=[ft.NavigationRailDestination(icon=icon, label=label) for _, label, icon in MENU],
            label_type=ft.NavigationRailLabelType.ALL, bgcolor=ft.Colors.SURFACE,
            on_change=lambda event: self.go(names[event.control.selected_index]))
        self.bar = ft.NavigationBar(
            destinations=[ft.NavigationBarDestination(icon=icon, label=label) for _, label, icon in MENU],
            on_change=lambda event: self.go(names[event.control.selected_index]))
        self.message = ft.Text("", expand=True)
        self.told = ft.Container(ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE), self.message, ft.IconButton(
            ft.Icons.CLOSE, tooltip="Close", on_click=lambda _: self.hush())]), visible=False, border_radius=8,
            padding=ft.Padding.symmetric(vertical=4, horizontal=16), bgcolor=ft.Colors.SECONDARY_CONTAINER)
        self.body = ft.Container(expand=True)
        self.line = ft.VerticalDivider(width=1)
        self.open_now = True

    def show(self) -> None:
        self.room = ft.Container(ft.Column([self.told, self.body], expand=True), expand=True)
        self.page.add(ft.SafeArea(ft.Row([self.rail, self.line, self.room],
            expand=True, vertical_alignment=ft.CrossAxisAlignment.STRETCH), expand=True))
        self.page.on_resize = lambda _: self.fit()
        self.page.on_disconnect = self.page.on_close = lambda _: self.close()
        if ON_PHONE:
            self.page.on_app_lifecycle_state_change = self.leave
            self.page.views[0].on_confirm_pop = self.back
            self.control.open_latest()
        self.fit()
        self.page.run_task(self.beat)

    def fit(self) -> None:
        """A menu at the side on tablets and computers, and at the bottom on phones. Called again whenever somebody
        turns, folds or resizes it."""
        wide = (self.page.width or look.WIDE) >= look.WIDE and (self.page.height or look.TALL) >= look.TALL
        self.room.padding = 20 if wide else 12
        self.rail.visible = self.line.visible = wide
        self.page.navigation_bar = None if wide else self.bar
        self.sync()

    def go(self, screen: str) -> None:
        self.control.show(screen)
        self.sync()

    def hush(self) -> None:
        self.control.state.message = ""
        self.sync()

    def sync(self) -> None:
        state = self.control.state
        screen = self.screens[state.screen]
        screen.sync()
        self.rail.selected_index = self.bar.selected_index = [name for name, _, _ in MENU].index(state.screen)
        self.message.value, self.told.visible = state.message, bool(state.message)
        self.body.content = screen.root
        if ON_PHONE:        # the back key only leaves the app from the first screen, and when nothing runs
            self.page.views[0].can_pop = state.screen == "choose" and state.working is None
        self.page.update()

    async def beat(self) -> None:
        while self.open_now:
            await asyncio.sleep(BEAT_S)
            state = self.control.state
            before = state.karo_gb, state.karo_loaded
            self.control.look_at_karo()
            if self.control.deliver() or (state.karo_gb, state.karo_loaded) != before:
                self.sync()
            try:
                await self.awake.follow(state.working)
            except Exception as error:      # the work goes on without it, as long as the app stays on the screen
                print(f"awake: {type(error).__name__}: {error}", file=sys.stderr, flush=True)

    def leave(self, event: ft.AppLifecycleStateChangeEvent) -> None:
        if event.state in (ft.AppLifecycleState.HIDE, ft.AppLifecycleState.PAUSE):
            self.control.left_the_screen()

    async def back(self, _: ft.ControlEvent) -> None:
        await self.page.views[0].confirm_pop(self.control.back())
        self.sync()

    async def do(self, action: Callable, *arguments) -> None:
        """Everything a button starts goes through here, so that an error becomes a sentence."""
        task = asyncio.ensure_future(action(*arguments))
        await asyncio.sleep(0)          # the button shows at once that something began
        self.sync()
        try:
            await task
        except Busy:
            self.control.state.message = "Something is running already. One thing at a time, or both would be wrong."
        except (OSError, ValueError, RuntimeError) as error:
            self.control.state.message = str(error)[:300]
        self.sync()

    async def open(self, path: Path) -> None:
        self.control.open(path)
        self.control.state.screen = "report"

    def ask_first(self, title: str, text: str, yes: str, action: Callable) -> None:
        async def go(_: ft.ControlEvent) -> None:
            self.page.pop_dialog()
            await self.do(action)
        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text(title), content=ft.Text(text), modal=True,
            actions=[ft.TextButton("Not now", on_click=lambda _: self.page.pop_dialog()),
                     ft.FilledButton(yes, on_click=go)]))

    async def download(self, name: str, text: str | None, action: Callable) -> None:
        """Looks at the room and at the line before anything is fetched. `action` gets True if the person has agreed
        to pay for the line. `text` is None where the button has said everything already."""
        costs = self.control.before_download(name)

        async def go() -> None:
            await action(costs is not None)
        if costs:
            self.ask_first("Use mobile data?", costs, "Download anyway", go)
        elif text:
            self.ask_first(f"Download {name}?", text, "Download", go)
        else:
            await go()

    def close(self) -> None:
        if self.open_now:
            self.open_now = False
            self.control.close()


def configure_page(page: ft.Page) -> None:
    page.title = f"KarOptimus {__version__}"
    page.padding = 0
    page.theme, page.dark_theme = look.themes()
    page.theme_mode = ft.ThemeMode.SYSTEM
    if not ON_PHONE:
        page.window.width, page.window.height = 1120, 780
        page.window.min_width, page.window.min_height = 380, 560


def main(page: ft.Page) -> None:
    app = App(page)
    app.show()
    if path := os.environ.get("KAROPTIMUS_OPEN"):       # a report to begin with
        page.run_task(app.do, app.open, Path(path))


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
