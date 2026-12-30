"""The loudspeaker of a phone, through Android's AudioTrack, and the voice that Android brings along itself.

That second one costs no space, so Karo can speak before its own voice is there. Many of Android's voices ask a server.
Those are never taken: without one that works on the phone itself, Karo stays silent.
"""

import time
from collections.abc import Iterable

from karoptimus.adapters.android import api
from karoptimus.adapters.shared.speaker import BEAT_S, SPARE_S, WIDTH, GoOn

MUSIC, ONE_CHANNEL, SIXTEEN_BITS, STREAM, AT_ONCE, READY = 3, 4, 2, 1, 1, 1     # AudioManager and AudioTrack
KEEPS_S = 0.5           # how much sound Android holds, so a busy phone doesn't stutter
PIECE = 8192
ANSWERS_WITHIN_S = 4.0  # how long Android's own voice may take to wake up
ADD, PLACES = 1, {"en": ("en", "US"), "hi": ("hi", "IN")}        # TextToSpeech.QUEUE_ADD
CALM = 0.95             # a little slower than usual


def there() -> bool:
    return bool(api.ask(lambda java: True))


# ---- A sound of our own ----

def play(pieces: Iterable[bytes], rate: int, go_on: GoOn) -> bool:
    def opened(java: api.Java) -> object:
        kind = java.find("android.media.AudioTrack")
        least = kind.getMinBufferSize(rate, ONE_CHANNEL, SIXTEEN_BITS)
        made = kind(MUSIC, rate, ONE_CHANNEL, SIXTEEN_BITS, max(least, int(KEEPS_S * rate) * WIDTH), STREAM)
        if made.getState() != READY:
            made.release()
            return None
        made.play()
        return made
    track = api.ask(opened)
    if track is None:
        return False
    sent = 0
    try:
        for sound in pieces:
            while sound:
                if not go_on():
                    return True
                taken = api.ask(lambda _, part=sound[:PIECE]: track.write(part, 0, len(part), AT_ONCE))
                if taken < 0:
                    return False
                sent, sound = sent + taken, sound[taken:]
                if not taken:
                    time.sleep(BEAT_S)
            if not go_on():
                return True
        api.ask(lambda _: track.stop())             # it still plays what it has
        until = time.monotonic() + KEEPS_S + SPARE_S
        while go_on() and time.monotonic() < until:
            if api.ask(lambda _: track.getPlaybackHeadPosition()) >= sent // WIDTH:
                break
            time.sleep(BEAT_S)
        return True
    finally:
        def closed(_: api.Java) -> None:
            track.pause()
            track.flush()
            track.release()
        api.ask(closed)


# ---- Android's own voice ----

class Own:
    """TextToSpeech, only with a voice that needs no network. Without a listener it's asked until it's awake."""

    def __init__(self):
        self._engine = api.ask(lambda java: java.find("android.speech.tts.TextToSpeech")(java.context, None))
        self._language = ""

    def _choose(self, java: api.Java, language: str) -> bool:
        place = java.find("java.util.Locale")(*PLACES[language])
        voices = self._engine.getVoices()
        if voices is None:
            return False
        fitting = [voice for voice in voices.toArray() if not voice.isNetworkConnectionRequired()
                   and voice.getLocale().getLanguage() == place.getLanguage()
                   and "notInstalled" not in (voice.getFeatures().toArray() if voice.getFeatures() else ())]
        if not fitting:
            return False
        # Android doesn't tell who sounds how. Google's names of calm women's voices are known, then the country counts.
        def rank(voice: object) -> tuple:
            name = voice.getName().lower()
            return (not any(known in name for known in ("tpf", "sfg", "hia", "hic")),
                    voice.getLocale().getCountry() != place.getCountry(), -voice.getQuality(), name)
        self._engine.setVoice(min(fitting, key=rank))
        self._engine.setSpeechRate(CALM)
        return True

    def say(self, text: str, language: str, go_on: GoOn) -> bool:
        """Comes back when it's silent again. False: there's no voice for this language on this phone."""
        if self._engine is None:
            return False
        until = time.monotonic() + ANSWERS_WITHIN_S
        while self._language != language:
            if api.ask(lambda java: self._choose(java, language)):
                self._language = language
            elif time.monotonic() > until or not go_on():
                return False
            else:
                time.sleep(BEAT_S * 5)
        code = api.ask(lambda java: self._engine.speak(java.find("java.lang.String")(text), ADD, None, "karo"))
        if code != 0:
            return False
        time.sleep(BEAT_S * 10)                     # until then it may not say yet that it speaks
        while api.ask(lambda _: self._engine.isSpeaking()):
            if not go_on():
                api.ask(lambda _: self._engine.stop())
                break
            time.sleep(BEAT_S)
        return True

    def close(self) -> None:
        engine, self._engine = self._engine, None
        if engine is not None:
            api.ask(lambda _: engine.shutdown())
