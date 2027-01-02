"""Speaks into the microphone of this machine and looks at the text that KarOptimus writes down.

    python tools/try_microphone.py --wired

For test machines whose sound output leads straight back into their input, such as those of GitHub with a virtual sound
card. A known recording is played (John F. Kennedy in 1961, public domain), and the real recorder, the real engine and
the real model have to understand it. Nothing is imitated. On Linux it uses a sound device of its own, which reads the
recording from a file, so nobody's microphone is opened there.

Exit code 0: the sentence is right, a second recording can be cancelled, and nothing is left running.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from karoptimus.adapters import here  # noqa: E402
from karoptimus.adapters.shared.microphone import RATE, WIDTH  # noqa: E402
from karoptimus.runtimes import dictation, manager  # noqa: E402
from karoptimus.shells.app.proof import recorded  # noqa: E402
from tools.try_desktop import fetch_speech  # noqa: E402

RIGHT = "ask not what your country can do for you ask what you can do for your country"


def words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split())


def device_of_a_file(sound: bytes, folder: Path):
    """For Linux: ALSA's own device that reads a file. It has no clock, so the recorder is slowed down to one."""
    (folder / "sound.raw").write_bytes(sound)
    (folder / "asound.conf").write_text(
        f'pcm.!default {{ type file slave.pcm {{ type null }} file "/dev/null" infile "{folder / "sound.raw"}" '
        'format "raw" }\n', encoding="utf-8")
    os.environ["ALSA_CONFIG_PATH"] = str(folder / "asound.conf")
    from karoptimus.adapters.linux import microphone
    microphone.PROGRAMS = microphone.PROGRAMS[:1]       # arecord. The others don't read this setting

    def record(hear, go_on):
        def slowly(piece: bytes) -> None:
            hear(piece)
            time.sleep(len(piece) / (RATE * WIDTH))
        microphone.record(slowly, go_on)
    return record


def play(file: Path) -> subprocess.Popen:
    windows = "import sys, winsound; winsound.PlaySound(sys.argv[1], winsound.SND_FILENAME)"
    command = ["afplay", str(file)] if here.NAME == "macos" else [sys.executable, "-c", windows, str(file)]
    return subprocess.Popen(command, shell=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wired", action="store_true", required=True,
                        help="the sound output of this machine leads into its input, and nobody sits in front of it")
    parser.add_argument("--model", default=dictation.BASE, choices=sorted(dictation.ENTRIES))
    asked, wrong = parser.parse_args(), []
    print("chosen for this machine:", dictation.chosen_here(), "| possible:", dictation.possible())
    entry = dictation.ENTRIES[asked.model]
    done = manager.get(entry)
    if done.status != "ok":
        sys.exit(f"{done.status}: {done.detail}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        file = Path(name) / "sample.wav"
        fetch_speech(file)
        sound = recorded(file)
        record = device_of_a_file(sound, Path(name)) if here.NAME == "linux" else None
        recording = dictation.Recording(entry, record=record)
        recording.begin()
        until = time.monotonic() + 20
        while not recording.hears and not recording.ended and time.monotonic() < until:
            time.sleep(0.02)
        player = play(file) if record is None and recording.hears else None
        until = time.monotonic() + len(sound) / (RATE * WIDTH) + (3 if player else -0.2)
        while not recording.ended and time.monotonic() < until:
            time.sleep(0.05)
        print(f"{recording.seconds:.1f} s of sound, loudest {max(recording.levels, default=0):.4f}")
        began = time.monotonic()
        try:
            text = recording.finish()
        except Exception as error:
            sys.exit(f"{type(error).__name__}: {error} {error.__cause__ or ''}")
        finally:
            if player:
                player.kill()       # it has long said everything
                player.wait(10)
        print(f"after {time.monotonic() - began:.1f} s: {text!r}")
        print(recording.proof())
        if RIGHT not in words(text):
            wrong.append("the sentence isn't the one that was spoken")
        if recording.proof().status != "OK":
            wrong.append("the door wasn't closed")
        other = dictation.Recording(entry, record=record)
        other.begin()
        time.sleep(0.5)
        other.cancel()
        time.sleep(5)
        if other._worker or any(thread.is_alive() for thread in other._threads):
            wrong.append("a cancelled recording goes on")
    print("\n".join(wrong) or "Understood.")
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
