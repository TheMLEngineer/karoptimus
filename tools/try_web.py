"""Opens the website in a real browser without a window, runs the 30-second check and looks at every page.

    python tools/try_web.py                       the check, and pictures of all pages into out/web_preview
    python tools/try_web.py --query nogpu         without the graphics card
    python tools/try_web.py --visible-gpu         asks Chrome for WebGPU on Linux, where it's often switched off

It needs a browser of the Chrome family and nothing else: the page is served from this folder to 127.0.0.1, and the
browser is asked through its own debugging port, in a profile that is thrown away afterwards.
"""

import argparse
import base64
import contextlib
import functools
import http.server
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).parents[1]
WEB = ROOT / "web"
PAGES = ("index", "privacy", "sample-report")
VIEWS = {"desktop": (1440, 900, False), "mobile": (390, 844, True), "small": (360, 740, True)}
NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "brave-browser", "msedge",
         "microsoft-edge")
PLACES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
          "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
          r"C:\Program Files\Google\Chrome\Application\chrome.exe",
          r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
FLAGS = ("--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio",
         "--disable-background-networking", "--disable-component-update", "--disable-sync", "--hide-scrollbars",
         "--remote-debugging-port=0")
WEBGPU_ON_LINUX = ("--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=vulkan")


def find_browser() -> str | None:
    return (os.environ.get("KAROPTIMUS_BROWSER") or next(filter(None, map(shutil.which, NAMES)), None)
            or next((place for place in PLACES if Path(place).is_file()), None))


class _Quiet(http.server.SimpleHTTPRequestHandler):
    asked: list[str] = []

    def log_message(self, *_: object) -> None:
        self.asked.append(self.path)


@contextlib.contextmanager
def served(folder: Path = WEB) -> Iterator[str]:
    """The folder on a free port of this computer, for as long as the block runs."""
    handler = functools.partial(_Quiet, directory=str(folder))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()


class Browser:
    """One tab of a headless browser. Only what we need of its protocol: a command, its answer, and the events."""

    def __init__(self, program: str, flags: tuple[str, ...] = ()) -> None:
        self.folder = tempfile.mkdtemp(prefix="karoptimus-web-")
        rootless = ("--no-sandbox",) if hasattr(os, "geteuid") and os.geteuid() == 0 else ()
        self.process = subprocess.Popen([program, *FLAGS, *flags, *rootless, f"--user-data-dir={self.folder}",
                                         "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.events: list[dict] = []
        self.number = 0
        try:
            self.line = self._connect()
            for part in ("Page", "Runtime", "Network", "Log"):
                self.ask(f"{part}.enable")
        except BaseException:
            self.close()
            raise

    def _connect(self) -> socket.socket:
        told, end = Path(self.folder) / "DevToolsActivePort", time.monotonic() + 40
        while not told.is_file() or not told.read_text().strip():
            if self.process.poll() is not None or time.monotonic() > end:
                raise RuntimeError("the browser didn't start")
            time.sleep(0.1)
        port = int(told.read_text().split()[0])
        while True:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as answer:
                tabs = [tab for tab in json.load(answer) if tab["type"] == "page"]
            if tabs:
                break
            time.sleep(0.1)
        return self._knock(port, re.sub(r"^ws://[^/]+", "", tabs[0]["webSocketDebuggerUrl"]))

    def _knock(self, port: int, path: str) -> socket.socket:
        line = socket.create_connection(("127.0.0.1", port), timeout=200)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        line.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        self.rest = b""
        while b"\r\n\r\n" not in self.rest:
            self.rest += line.recv(4096)
        head, _, self.rest = self.rest.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise RuntimeError("the browser refused the debugging line")
        return line

    def _take(self, count: int) -> bytes:
        while len(self.rest) < count:
            more = self.line.recv(1 << 16)
            if not more:
                raise RuntimeError("the browser closed the line")
            self.rest += more
        taken, self.rest = self.rest[:count], self.rest[count:]
        return taken

    def _message(self) -> dict:
        whole = b""
        while True:
            first, size = self._take(2)
            size &= 0x7F
            if size > 125:
                size, = struct.unpack(">H" if size == 126 else ">Q", self._take(2 if size == 126 else 8))
            data = self._take(size)
            if first & 0x0F in (0, 1):
                whole += data
                if first & 0x80:
                    return json.loads(whole)

    def _send(self, message: dict) -> None:
        data = json.dumps(message).encode()
        mask, size = secrets.token_bytes(4), len(data)
        head = bytes([0x81]) + (bytes([0x80 | size]) if size < 126 else bytes([0xFE]) + struct.pack(">H", size)
                                if size < 65536 else bytes([0xFF]) + struct.pack(">Q", size))
        self.line.sendall(head + mask + bytes(byte ^ mask[place % 4] for place, byte in enumerate(data)))

    def ask(self, method: str, **parameters: object) -> dict:
        self.number += 1
        self._send({"id": self.number, "method": method, "params": parameters})
        while True:
            message = self._message()
            if message.get("id") == self.number:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']['message']}")
                return message["result"]
            self.events.append(message)

    def run(self, script: str) -> object:
        """The value of a piece of JavaScript. A promise is waited for."""
        answer = self.ask("Runtime.evaluate", expression=script, awaitPromise=True, returnByValue=True,
                          userGesture=True)
        if "exceptionDetails" in answer:
            details = answer["exceptionDetails"]
            raise RuntimeError(details.get("exception", {}).get("description", details["text"]))
        return answer["result"].get("value")

    def open(self, address: str) -> None:
        self.run("globalThis.before = true")        # gone as soon as the new page is there
        self.ask("Page.navigate", url=address)
        self.wait("!globalThis.before && document.readyState === 'complete'", 30)

    def wait(self, script: str, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not self.run(script):
            if time.monotonic() > end:
                raise TimeoutError(f"still not true after {seconds:.0f} s: {script}")
            time.sleep(0.2)

    def view(self, width: int, height: int, mobile: bool) -> None:
        self.ask("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=mobile)

    def picture(self, path: Path, whole: bool = False) -> None:
        path.write_bytes(base64.b64decode(self.ask("Page.captureScreenshot", format="png",
                                                   captureBeyondViewport=whole)["data"]))

    def complaints(self) -> list[str]:
        """Errors that the page or its own rules reported."""
        self.run("0")
        found = [event["params"]["entry"]["text"] for event in self.events if event.get("method") == "Log.entryAdded"
                 and event["params"]["entry"]["level"] == "error"]
        return found + [event["params"]["exceptionDetails"]["text"] for event in self.events
                        if event.get("method") == "Runtime.exceptionThrown"]

    def addresses(self) -> list[str]:
        """Everything that this tab asked for."""
        return [event["params"]["request"]["url"] for event in self.events
                if event.get("method") == "Network.requestWillBeSent"]

    def refused(self) -> list[str]:
        """Every request that failed, or that a server answered with 400 or more."""
        self.run("0")
        told = [(event.get("method"), event.get("params", {})) for event in self.events]
        asked = {of["requestId"]: of["request"]["url"] for name, of in told if name == "Network.requestWillBeSent"}
        return ([f"{of['response']['status']} {of['response']['url']}" for name, of in told
                 if name == "Network.responseReceived" and of["response"]["status"] >= 400]
                + [f"{of['errorText']} {asked.get(of['requestId'], '')}" for name, of in told
                   if name == "Network.loadingFailed" and not of.get("canceled")])

    def choose_file(self, selector: str, path: Path) -> None:
        """What a visitor does with the button of a file field."""
        root = self.ask("DOM.getDocument")["root"]["nodeId"]
        field = self.ask("DOM.querySelector", nodeId=root, selector=selector)["nodeId"]
        self.ask("DOM.setFileInputFiles", nodeId=field, files=[str(path)])

    def save_into(self, folder: Path) -> None:
        """Downloads go there without a question, and a button may write to the clipboard, as after a real click."""
        self.ask("Browser.setDownloadBehavior", behavior="allow", downloadPath=str(folder))
        self.ask("Browser.grantPermissions", permissions=["clipboardReadWrite", "clipboardSanitizedWrite"])
        self.ask("Emulation.setFocusEmulationEnabled", enabled=True)        # a page in the background may not copy

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.ask("Browser.close")
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        if hasattr(self, "line"):
            self.line.close()
        shutil.rmtree(self.folder, ignore_errors=True)


class Firefox(Browser):
    """The same tab in Firefox, through WebDriver BiDi. Firefox out of a snap can't be ended by a signal, so it is asked
    to close, and it may only write below the home folder. That's why its profile lies in out/."""

    def __init__(self, program: str) -> None:
        (ROOT / "out").mkdir(exist_ok=True)
        self.folder = tempfile.mkdtemp(prefix="firefox-", dir=ROOT / "out")
        self.saved = Path(self.folder) / "saved"
        self.saved.mkdir()
        wishes = {"browser.download.folderList": 2, "browser.download.dir": str(self.saved),
                  "browser.download.always_ask_before_handling_new_types": False,
                  "datareporting.policy.dataSubmissionEnabled": False, "app.update.enabled": False}
        (Path(self.folder) / "user.js").write_text("".join(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n"
                                                           for name, value in wishes.items()), encoding="utf-8")
        self.process = subprocess.Popen([program, "--headless", "--no-remote", "--profile", self.folder,
                                         "--remote-debugging-port", "0"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE, text=True)
        self.events, self.number = [], 0
        try:
            self.line = self._connect()
            self.ask("session.new", capabilities={})
            self.tab = self.ask("browsingContext.create", type="tab")["context"]
            self.ask("session.subscribe", events=["log.entryAdded", "network.beforeRequestSent",
                                                  "network.responseCompleted", "network.fetchError"])
        except BaseException:
            self.close()
            raise

    def _connect(self) -> socket.socket:
        port = None
        for told in self.process.stderr:
            if found := re.search(r"WebDriver BiDi listening on ws://127\.0\.0\.1:(\d+)", told):
                port = int(found[1])
                break
        if port is None:
            raise RuntimeError("the browser didn't start")
        threading.Thread(target=lambda: [None for _ in self.process.stderr], daemon=True).start()
        return self._knock(port, "/session")

    def ask(self, method: str, **parameters: object) -> dict:
        self.number += 1
        self._send({"id": self.number, "method": method, "params": parameters})
        while True:
            message = self._message()
            if message.get("id") == self.number:
                if message.get("type") == "error":
                    raise RuntimeError(f"{method}: {message['message']}")
                return message["result"]
            self.events.append(message)

    def run(self, script: str) -> object:
        answer = self.ask("script.evaluate", target={"context": self.tab}, awaitPromise=True, userActivation=True,
                          expression=f"(async () => JSON.stringify(await (0, eval)({json.dumps(script)})))()")
        if answer["type"] == "exception":
            raise RuntimeError(answer["exceptionDetails"]["text"])
        value = answer["result"].get("value")
        return None if value is None else json.loads(value)

    def open(self, address: str) -> None:
        self.ask("browsingContext.navigate", context=self.tab, url=address, wait="complete")

    def view(self, width: int, height: int, mobile: bool = False) -> None:
        self.ask("browsingContext.setViewport", context=self.tab, viewport={"width": width, "height": height})

    def picture(self, path: Path, whole: bool = False) -> None:
        path.write_bytes(base64.b64decode(self.ask("browsingContext.captureScreenshot", context=self.tab,
                                                   origin="document" if whole else "viewport")["data"]))

    def _told(self, method: str) -> list[dict]:
        return [event["params"] for event in self.events if event.get("method") == method]

    def complaints(self) -> list[str]:
        self.run("0")
        return [f"{entry['text']} {(entry.get('source') or {}).get('url', '')}".strip()
                for entry in self._told("log.entryAdded") if entry["level"] == "error"]

    def addresses(self) -> list[str]:
        return [of["request"]["url"] for of in self._told("network.beforeRequestSent")]

    def refused(self) -> list[str]:
        self.run("0")
        return ([f"{of['response']['status']} {of['response']['url']}" for of in self._told("network.responseCompleted")
                 if of["response"]["status"] >= 400]
                + [f"{of['errorText']} {of['request']['url']}" for of in self._told("network.fetchError")])

    def choose_file(self, selector: str, path: Path) -> None:
        found = self.ask("browsingContext.locateNodes", context=self.tab,
                         locator={"type": "css", "value": selector})["nodes"]
        self.ask("input.setFiles", context=self.tab, element={"sharedId": found[0]["sharedId"]}, files=[str(path)])

    def save_into(self, folder: Path) -> None:
        """Firefox saves into its own folder. `folder` becomes another name for it."""
        folder.rmdir()
        folder.symlink_to(self.saved, target_is_directory=True)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.ask("browser.close")
        try:
            self.process.wait(30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.process.wait(10)
        if hasattr(self, "line"):
            self.line.close()
        shutil.rmtree(self.folder, ignore_errors=True)


# What Firefox and Safari don't offer, or not everywhere. The check has to end with a valid report all the same.
BARE = """for (const name of ["gpu", "deviceMemory", "userAgentData", "clipboard"])
  Object.defineProperty(navigator, name, { value: undefined, configurable: true });"""


def run_check(browser: Browser, home: str, query: str = "", seconds: float = 120, again: bool = False,
              bare: bool = False) -> dict:
    """Presses the button and waits. The answer holds the report, the lines, the telemetry and the seconds. `again`
    stays on the page, so the run has the one before to look back at."""
    if not again:
        browser.open(f"{home}/index.html{'?' + query if query else ''}")
    browser.wait("!document.getElementById('start').disabled", 20)
    if bare:
        browser.run(BARE)
    start = time.monotonic()
    browser.run("globalThis.karoptimus = undefined; document.getElementById('start').click()")
    browser.wait("globalThis.karoptimus !== undefined", seconds)
    found = browser.run("globalThis.karoptimus")
    if "error" in found:
        raise RuntimeError(found["error"])
    return found | {"seconds": time.monotonic() - start}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "web_preview")
    parser.add_argument("--query", default="", help="plain, nogpu or short, joined with &")
    parser.add_argument("--visible-gpu", action="store_true")
    parser.add_argument("--pictures-only", action="store_true")
    asked = parser.parse_args()
    program = find_browser()
    if not program:
        print("No browser of the Chrome family found. KAROPTIMUS_BROWSER can name one.")
        return 1
    asked.out.mkdir(parents=True, exist_ok=True)
    flags = WEBGPU_ON_LINUX if asked.visible_gpu else ()
    with served() as home, contextlib.closing(Browser(program, flags)) as browser:
        for page in PAGES:
            for name, view in VIEWS.items():
                browser.view(*view)
                browser.open(f"{home}/{page}.html")
                time.sleep(3.4 if page == "index" else 0.2)         # until the drawing has come to rest
                browser.picture(asked.out / f"{page}-{name}.png", whole=True)
                wide = browser.run("document.documentElement.scrollWidth") - view[0]    # innerWidth would grow
                if wide > 0:
                    print(f"{page} on {name}: {wide} pixels too wide")
        if not asked.pictures_only:
            browser.view(*VIEWS["desktop"])
            found = run_check(browser, home, asked.query)
            (asked.out / "web_report.json").write_text(found["text"], encoding="utf-8")
            (asked.out / "telemetry.jsonl").write_text(found["telemetry"], encoding="utf-8")
            print(f"{found['seconds']:.1f} s. {found['report']['verdict']['line']}")
            for test in found["report"]["tests"]:
                told = ", ".join(f"{metric['name']} {metric['value']}" for metric in test["metrics"])
                print(f"{test['id']:8} {test['status']:12}{test.get('reason_code', ''):14} {told}")
                print(f"{'':9}{test['coverage']}")
            for name, view in VIEWS.items():
                browser.view(*view)
                time.sleep(0.8)
                browser.picture(asked.out / f"result-{name}.png", whole=True)
        for complaint in browser.complaints():
            print("complaint:", complaint)
        own = (home, "blob:", "data:", "about:")
        foreign = [address for address in browser.addresses() if not address.startswith(own)]
        print(f"requests to other servers: {len(foreign)}", *foreign[:5])
    return 0


if __name__ == "__main__":
    sys.exit(main())
