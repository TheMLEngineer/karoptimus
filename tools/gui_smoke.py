"""Opens the real window once, walks through all five screens, and closes it again.

    python tools/gui_smoke.py REPORT.zip FOLDER_FOR_PICTURES [--size 390x844] [--real]

It also measures everything that can be pressed, in the way Flutter has laid it out. Less than 48 dp in height or in
width is too little for a finger and counts as an error, and so is anything that sticks out at the side.

With `--real` it also presses the buttons: a Pulse, a question to Karo, "Unload Model", and a quick check that is
cancelled in the middle. All of that is real work on the card.

It needs a desktop, so it isn't part of the tests. Exit code 0 means that every screen was drawn, that no handler
failed, and that the window's program has ended.
"""

import argparse
import asyncio
import sys
import time
import traceback
from collections.abc import Iterator
from pathlib import Path

import flet as ft

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app_flet.look import TOUCH  # noqa: E402
from app_flet.main import MENU, App, configure_page  # noqa: E402

PRESSED = (ft.FilledButton, ft.OutlinedButton, ft.TextButton, ft.IconButton, ft.Switch, ft.Dropdown, ft.TextField,
           ft.Chip)

failed: list[str] = []
parser = argparse.ArgumentParser()
parser.add_argument("report", type=Path)
parser.add_argument("folder", type=Path)
parser.add_argument("--size", default="1120x780")
parser.add_argument("--real", action="store_true")
asked = parser.parse_args()


def inside(control: object) -> Iterator[ft.Control]:
    """This control and everything visible in it."""
    if isinstance(control, list | tuple):
        for one in control:
            yield from inside(one)
    elif isinstance(control, ft.Control) and control.visible:
        yield control
        for field in ("content", "controls"):
            yield from inside(getattr(control, field, None))


def main(page: ft.Page) -> None:
    report, folder = asked.report.resolve(), asked.folder
    folder.mkdir(parents=True, exist_ok=True)
    page.enable_screenshots = True
    page.on_error = lambda event: failed.append(str(event.data))
    app = App(page)
    app.show()

    state = app.control.state

    async def measure(name: str) -> None:
        sizes: dict[int, tuple[ft.Control, float, float]] = {}
        for control in inside(app.screens[name].root):
            if isinstance(control, PRESSED) and control.on_size_change is None:
                control.on_size_change = lambda event, control=control: sizes.update(
                    {id(control): (control, event.width, event.height)})
        page.update()
        await asyncio.sleep(1)
        for control, width, height in sizes.values():
            if min(width, height) < TOUCH or width > page.width:
                failed.append(f"{name}: a {type(control).__name__} is {width:.0f} x {height:.0f} dp")
        print(f"{name}: {len(sizes)} things to press, the lowest is "
              f"{min((height for _, _, height in sizes.values()), default=0):.0f} dp high", flush=True)

    async def picture(name: str) -> None:
        await asyncio.sleep(1.5)
        data = await page.take_screenshot(pixel_ratio=1)
        (folder / f"{name}.png").write_bytes(data)
        print(f"{name}: {len(data)} bytes", flush=True)

    async def until(done, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not done():
            if time.monotonic() > end:
                raise TimeoutError("this took too long")
            await asyncio.sleep(0.1)

    async def press_buttons() -> None:
        app.go("karo")
        await app.do(app.control.pulse)
        await until(lambda: not state.working, 60)
        await picture("real_pulse")
        await app.do(app.control.ask, "Which test has a note, and what should I do first?")
        print("Karo:", state.chat[-1].text, state.egress, f"{state.karo_gb} GB", flush=True)
        await picture("real_karo")
        await app.do(app.control.unload)
        print(f"after Unload: {state.karo_gb} GB", flush=True)
        await app.do(app.control.run, "l1")
        await until(lambda: state.working and state.working.place >= 4 and state.working.readings, 60)
        await picture("real_run")
        live = app.screens["live"]
        if not (live.foot.visible and live.stop.visible and not live.stop.disabled):
            failed.append("nobody can cancel this run: the button is missing")
        begun = time.monotonic()
        app.control.cancel()
        await until(lambda: not state.working, 60)
        print(f"cancelled after {time.monotonic() - begun:.1f} s: {state.message}", flush=True)
        if state.karo_gb or not state.egress or state.egress["status"] != "OK":
            failed.append("Karo's proof or its memory isn't right")
        state.message = ""

    async def walk() -> None:
        try:
            await app.do(app.open, report)
            for name, _, _ in MENU:
                if name == "match":
                    app.control.find_ai()
                app.go(name)
                await measure(name)
                await picture(name)
            print(f"{page.width:.0f} x {page.height:.0f} dp, the menu stands "
                  f"{'at the side' if app.rail.visible else 'at the bottom'}", flush=True)
            if asked.real:
                await press_buttons()
            if app.control.state.message:
                failed.append(app.control.state.message)
        except Exception:
            failed.append(traceback.format_exc())
        finally:
            app.close()
            await page.window.destroy()
    page.run_task(walk)


def before(page: ft.Page) -> None:
    configure_page(page)
    page.window.min_width = page.window.min_height = None
    page.window.width, page.window.height = map(int, asked.size.split("x"))


if __name__ == "__main__":
    ft.run(main, before_main=before, no_cdn=True)
    print("\n".join(failed) or "ALL SCREENS DRAWN")
    sys.exit(bool(failed))
