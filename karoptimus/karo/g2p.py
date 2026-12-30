"""From words to sounds, for the voice of Karo. Plain Python, the same on every system, and nothing under the GPL.

A voice like Kokoro reads signs for sounds and no letters. Most programs get them from eSpeak, whose license doesn't fit
into this package. So English comes from the dictionary of Carnegie Mellon University (BSD-2-Clause, see NOTICE), packed
by tools/pack_words.py, and Hindi from its own letters, which say nearly everything. A word that the dictionary doesn't
know is taken apart, spelled, or read by rules.
"""

import lzma
import re
from functools import cache
from importlib import resources

from karoptimus.karo.language import detect_lang, written_in

__all__ = ["ENGLISH", "HINDI", "chunks", "detect_lang", "ids", "route", "sounds"]
ENGLISH, HINDI = "en", "hi"
MOST = 400              # signs in one breath. The voice takes 510 at most, and it's best well below

# The place of each sign in the list of the voice, from tokenizer.json of the pinned model
VOCAB = {";": 1, ":": 2, ",": 3, ".": 4, "!": 5, "?": 6, "—": 9, "…": 10, '"': 11, "(": 12, ")": 13, "“": 14,
         "”": 15, " ": 16, "\u0303": 17, "ʣ": 18, "ʥ": 19, "ʦ": 20, "ʨ": 21, "ᵝ": 22, "ꭧ": 23, "A": 24, "I": 25,
         "O": 31, "Q": 33, "S": 35, "T": 36, "W": 39, "Y": 41, "ᵊ": 42, "a": 43, "b": 44, "c": 45, "d": 46, "e": 47,
         "f": 48, "h": 50, "i": 51, "j": 52, "k": 53, "l": 54, "m": 55, "n": 56, "o": 57, "p": 58, "q": 59, "r": 60,
         "s": 61, "t": 62, "u": 63, "v": 64, "w": 65, "x": 66, "y": 67, "z": 68, "ɑ": 69, "ɐ": 70, "ɒ": 71, "æ": 72,
         "β": 75, "ɔ": 76, "ɕ": 77, "ç": 78, "ɖ": 80, "ð": 81, "ʤ": 82, "ə": 83, "ɚ": 85, "ɛ": 86, "ɜ": 87, "ɟ": 90,
         "ɡ": 92, "ɥ": 99, "ɨ": 101, "ɪ": 102, "ʝ": 103, "ɯ": 110, "ɰ": 111, "ŋ": 112, "ɳ": 113, "ɲ": 114, "ɴ": 115,
         "ø": 116, "ɸ": 118, "θ": 119, "œ": 120, "ɹ": 123, "ɾ": 125, "ɻ": 126, "ʁ": 128, "ɽ": 129, "ʂ": 130,
         "ʃ": 131, "ʈ": 132, "ʧ": 133, "ʊ": 135, "ʋ": 136, "ʌ": 138, "ɣ": 139, "ɤ": 140, "χ": 142, "ʎ": 143,
         "ʒ": 147, "ʔ": 148, "ˈ": 156, "ˌ": 157, "ː": 158, "ʰ": 162, "ʲ": 164, "↓": 169, "→": 171, "↗": 172,
         "↘": 173, "ᵻ": 177}


# ---- English ----

_UNITS = {"GB/s": "gigabytes per second", "MB/s": "megabytes per second", "tok/s": "tokens per second",
          "GB": "gigabytes", "MB": "megabytes", "TB": "terabytes", "KB": "kilobytes", "GiB": "gibibytes",
          "MHz": "megahertz", "GHz": "gigahertz", "ms": "milliseconds", "W": "watts", "Wh": "watt hours",
          "°C": "degrees", "°": "degrees", "%": "percent", "V": "volts", "s": "seconds", "x": "times", "×": "times"}
_UNIT = "|".join(sorted(map(re.escape, _UNITS), key=len, reverse=True))
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_LETTERS = {"a": "ˈA", "b": "bˈi", "c": "sˈi", "d": "dˈi", "e": "ˈi", "f": "ˈɛf", "g": "ʤˈi", "h": "ˈAʧ", "i": "ˈI",
            "j": "ʤˈA", "k": "kˈA", "l": "ˈɛl", "m": "ˈɛm", "n": "ˈɛn", "o": "ˈO", "p": "pˈi", "q": "kjˈu", "r": "ˈɑɹ",
            "s": "ˈɛs", "t": "tˈi", "u": "jˈu", "v": "vˈi", "w": "dˈʌbəlju", "x": "ˈɛks", "y": "wˈI", "z": "zˈi"}
# Words of this app that no dictionary knows, and the small words that are said without weight.
_OWN = {"karo": "kˈɑɹO", "karthik": "kˈɑɹtɪk", "karoptimus": "kˌɑɹˈɑptɪməs", "qwen": "kwˈɛn", "vram": "vˈiɹˌæm",
        "pcie": "pˌisˌiˌIˈi", "nvidia": "ɛnvˈɪdiə", "geforce": "ʤˈifˌɔɹs", "llama": "lˈɑmə", "offline": "ˈɔflˌIn",
        "wifi": "wˈIfˌI", "gemma": "ʤˈɛmə", "ok": "ˌOkˈA", "app": "ˈæp", "apps": "ˈæps", "ai": "ˌAˈI",
        "ram": "ɹˈæm", "ssd": "ˌɛsˌɛsdˈi", "gigabytes": "ɡˈɪɡəbˌIts", "megabytes": "mˈɛɡəbˌIts",
        "terabytes": "tˈɛɹəbˌIts", "namaste": "nˌʌməstˈA", "a": "ɐ", "an": "ən", "the": "ðə", "to": "tə",
        "of": "əv", "and": "ænd", "in": "ɪn", "is": "ɪz", "it": "ɪt", "for": "fɔɹ", "at": "æt", "as": "æz",
        "or": "ɔɹ", "are": "ɑɹ", "was": "wʌz", "your": "jʊɹ", "you": "ju", "its": "ɪts", "that": "ðæt",
        "with": "wɪð", "on": "ɔn", "by": "bI", "from": "fɹʌm", "be": "bi", "i": "I", "can": "kæn", "if": "ɪf",
        "but": "bʌt", "has": "hæz", "have": "hæv", "this": "ðɪs"}
_SPELLED = {"gpu", "cpu", "pc", "usb", "ui", "id", "npu", "amd", "rtx", "gtx", "gguf", "llm", "hdmi", "nvme"}


@cache
def _dictionary() -> dict[str, str]:
    packed = resources.files("karoptimus.karo").joinpath("words_en.xz").read_bytes()
    return dict(line.split("\t") for line in lzma.decompress(packed).decode("utf-8").splitlines())


def _whole(number: int) -> str:
    if number < 20:
        return _ONES[number]
    if number < 100:
        return _TENS[number // 10] + (f" {_ONES[number % 10]}" if number % 10 else "")
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if number >= size:
            rest = number % size
            return f"{_whole(number // size)} {name}{f' {_whole(rest)}' if rest else ''}"
    raise AssertionError(number)


def _number(found: re.Match) -> str:
    whole, _, part = found[0].replace(",", "").partition(".")
    if len(whole) > 12:
        return " ".join(_ONES[int(one)] for one in whole)
    if not part and "," not in found[0] and len(whole) == 4 and whole[1:] != "000" and whole[2] != "0":
        return f"{_whole(int(whole[:2]))} {_whole(int(whole[2:]))}"         # a year, or a card such as 4090
    return _whole(int(whole)) + (" point " + " ".join(_ONES[int(one)] for one in part) if part else "")


_FIGURE = r"(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?"


def _in_words(text: str) -> str:
    text = re.sub(r"(?<=\d)\s?[–-]\s?(?=\d)", " to ", text)
    text = re.sub(rf"({_FIGURE})\s?({_UNIT})(?![A-Za-z])", lambda one: f"{one[1]} {_UNITS[one[2]]}", text)
    text = re.sub(r"\b1 (gigabyte|megabyte|degree|second|watt|token|volt)s\b", r"1 \1", text)
    text = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", text)
    text = re.sub(_FIGURE, _number, text)
    return text.replace("&", " and ").replace("+", " plus ").replace("/", " ").replace("’", "'")


# Letters to sounds, the longest first. Only for what nothing else could read.
_RULES = [("tion", "ʃən"), ("sion", "ʒən"), ("ough", "O"), ("augh", "ɔ"), ("eigh", "A"), ("igh", "I"), ("tch", "ʧ"),
          ("sch", "sk"), ("dge", "ʤ"), ("ch", "ʧ"), ("sh", "ʃ"), ("th", "θ"), ("ph", "f"), ("wh", "w"), ("ck", "k"),
          ("ng", "ŋ"), ("qu", "kw"), ("kn", "n"), ("wr", "ɹ"), ("ee", "i"), ("ea", "i"), ("oo", "u"), ("ou", "W"),
          ("ow", "O"), ("oa", "O"), ("oi", "Y"), ("oy", "Y"), ("ai", "A"), ("ay", "A"), ("ei", "A"), ("ey", "i"),
          ("au", "ɔ"), ("aw", "ɔ"), ("ie", "i"), ("ue", "u"), ("ew", "u"), ("ar", "ɑɹ"), ("er", "əɹ"), ("ir", "ɜɹ"),
          ("or", "ɔɹ"), ("ur", "ɜɹ"), ("a", "æ"), ("b", "b"), ("c", "k"), ("d", "d"), ("e", "ɛ"), ("f", "f"),
          ("g", "ɡ"), ("h", "h"), ("i", "ɪ"), ("j", "ʤ"), ("k", "k"), ("l", "l"), ("m", "m"), ("n", "n"), ("o", "ɑ"),
          ("p", "p"), ("q", "k"), ("r", "ɹ"), ("s", "s"), ("t", "t"), ("u", "ʌ"), ("v", "v"), ("w", "w"), ("x", "ks"),
          ("y", "i"), ("z", "z")]
_LONG = {"a": "A", "e": "i", "i": "I", "o": "O", "u": "u"}
_VOWELS = "AIOWYiuɑæɔəɛɜɪʊʌɐ"


def _by_rules(word: str) -> str:
    told, at, marked = "", 0, False
    word = re.sub(r"([bcdfgklmnprstz])\1", r"\1", word)
    while at < len(word):
        rest = word[at:]
        if (long := re.match(r"([aeiou])[bcdfgklmnprstvz]e$", rest)):
            letters, sound = long[1], _LONG[long[1]]
        elif at and rest == "e":
            break
        elif rest[0] == "c" and rest[1:2] in ("e", "i", "y"):
            letters, sound = "c", "s"
        else:
            letters, sound = next(((letters, sound) for letters, sound in _RULES if rest.startswith(letters)),
                                  (rest[0], ""))
        if sound and sound[0] in _VOWELS and not marked:
            sound, marked = "ˈ" + sound, True
        told += sound
        at += len(letters)
    return told


def _plural(stem: str) -> str:
    return stem + ("ᵻz" if stem[-1] in "szʃʒʧʤ" else "s" if stem[-1] in "ptkfθ" else "z")


def _past(stem: str) -> str:
    return stem + ("ᵻd" if stem[-1] in "td" else "t" if stem[-1] in "pkfθsʃʧ" else "d")


@cache
def _known(word: str) -> str | None:
    if word in _OWN:
        return _OWN[word]
    if word in _SPELLED:
        return "".join(_LETTERS[one].replace("ˈ", "ˌ" if at < len(word) - 1 else "ˈ") for at, one in enumerate(word))
    return _dictionary().get(word)


@cache
def _english(word: str) -> str:
    """One word in small letters."""
    if found := _known(word):
        return found
    for end, change in (("'s", _plural), ("es", _plural), ("s", _plural), ("ed", _past),
                        ("ing", lambda stem: stem + "ɪŋ"), ("ly", lambda stem: stem + "li")):
        if word.endswith(end) and len(word) > len(end) + 2:
            stem = word[:-len(end)]
            if found := _known(stem) or (_known(stem + "e") if end in ("ed", "ing", "es") else None):
                return change(found)
    for at in range(3, len(word) - 2):              # two words in one, such as "waveform"
        if (first := _known(word[:at])) and (second := _known(word[at:])):
            return first + second.replace("ˈ", "ˌ")
    if not re.search(r"[aeiouy]", word):
        return "".join(_LETTERS.get(one, "") for one in word)
    return _by_rules(word)


def _spoken_english(text: str) -> str:
    said = []
    for piece in re.findall(r"[A-Za-z][A-Za-z'.]*[A-Za-z]|[A-Za-z]|[;:,.!?…—()“”\"]|\s+|-", _in_words(text)):
        if not piece[0].isalpha():
            said.append(" " if piece.isspace() or piece == "-" else piece)
            continue
        small = piece.lower()
        if piece.isupper() and 1 < len(piece) <= 5 and not _known(small):
            said.append("".join(_LETTERS.get(one, "") for one in small))
        else:
            said.append(_english(small))
    told = re.sub(r"ðə(?= ˈ?ˌ?[AIOWYiuɑæɔəɛɜɪʌ])", "ði", "".join(said))
    return re.sub(r"(?<=[AIOWYiuɑæɔəɛɜɪʊʌɹ])t(?=[əɪi])", "ɾ", told)         # "water", as Americans say it


# ---- Hindi ----

_CONSONANTS = {"क": "k", "ख": "kʰ", "ग": "ɡ", "घ": "ɡʰ", "ङ": "ŋ", "च": "ʧ", "छ": "ʧʰ", "ज": "ʤ", "झ": "ʤʰ", "ञ": "ɲ",
               "ट": "ʈ", "ठ": "ʈʰ", "ड": "ɖ", "ढ": "ɖʰ", "ण": "ɳ", "त": "t", "थ": "tʰ", "द": "d", "ध": "dʰ", "न": "n",
               "प": "p", "फ": "pʰ", "ब": "b", "भ": "bʰ", "म": "m", "य": "j", "र": "ɾ", "ल": "l", "ळ": "l", "व": "ʋ",
               "श": "ʃ", "ष": "ʂ", "स": "s", "ह": "h", "क़": "k", "ख़": "x", "ग़": "ɣ", "ज़": "z", "फ़": "f",
               "ड़": "ɽ", "ढ़": "ɽʰ", "य़": "j"}
_FREE = {"अ": "ə", "आ": "aː", "इ": "ɪ", "ई": "iː", "उ": "ʊ", "ऊ": "uː", "ऋ": "ɾɪ", "ए": "eː", "ऐ": "ɛː", "ओ": "oː",
         "औ": "ɔː", "ऑ": "ɔ", "ऍ": "æ"}
_MATRAS = {"ा": "aː", "ि": "ɪ", "ी": "iː", "ु": "ʊ", "ू": "uː", "ृ": "ɾɪ", "े": "eː", "ै": "ɛː", "ो": "oː", "ौ": "ɔː",
           "ॉ": "ɔ", "ॅ": "æ"}
_HALANT, _NUKTA, _DOT, _MOON, _VISARGA = "्", "़", "ं", "ँ", "ः"
_NASALS = {**dict.fromkeys("कखगघ", "ŋ"), **dict.fromkeys("चछजझ", "n"), **dict.fromkeys("टठडढ", "ɳ"),
           **dict.fromkeys("तथदधसशरलव", "n"), **dict.fromkeys("पफबभम", "m")}
_HINDI_OWN = {"यह": "jˈeː", "वह": "ʋˈoː", "है": "hɛː", "हैं": "hɛ\u0303ː", "और": "ɔːɾ", "में": "mẽː", "का": "kaː",
              "की": "kiː", "के": "keː", "को": "koː", "से": "seː", "ने": "neː", "न": "nə", "व": "ʋə", "हूँ": "hũː",
              "नहीं": "nəhˈiː\u0303"}
_HINDI_NUMBERS = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस "
    "पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस "
    "तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ "
    "इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर "
    "उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे "
    "छियानवे सत्तानवे अट्ठानवे निन्यानवे").split()
_HINDI_UNITS = {"GB/s": "गीगाबाइट प्रति सेकंड", "MB/s": "मेगाबाइट प्रति सेकंड", "tok/s": "टोकन प्रति सेकंड", "GB": "गीगाबाइट",
                "MB": "मेगाबाइट", "TB": "टेराबाइट", "°C": "डिग्री", "°": "डिग्री", "%": "प्रतिशत", "W": "वॉट", "V": "वोल्ट",
                "ms": "मिलीसेकंड", "MHz": "मेगाहर्ट्ज़", "GHz": "गीगाहर्ट्ज़"}
# Hindi in English letters, as people chat. Only words that the letters alone would get wrong, or English would take.
_CHAT = {"hai": "है", "hain": "हैं", "main": "मैं", "mein": "में", "me": "में", "aap": "आप", "aapka": "आपका",
         "aapke": "आपके", "aapki": "आपकी", "aapko": "आपको", "ka": "का", "ki": "की", "ke": "के", "ko": "को",
         "se": "से", "ne": "ने", "aur": "और", "nahi": "नहीं", "nahin": "नहीं", "theek": "ठीक", "thik": "ठीक",
         "yeh": "यह", "ye": "यह", "woh": "वह", "wo": "वह", "kya": "क्या", "kyu": "क्यों", "kyun": "क्यों",
         "kyunki": "क्योंकि", "isliye": "इसलिए", "thoda": "थोड़ा", "thodi": "थोड़ी", "garam": "गरम", "tak": "तक",
         "par": "पर", "pe": "पे", "bhi": "भी", "hi": "ही", "to": "तो", "toh": "तो", "ho": "हो", "hua": "हुआ",
         "hui": "हुई", "hue": "हुए", "gaya": "गया", "gayi": "गई", "kar": "कर", "karo": "करो", "karein": "करें",
         "karna": "करना", "sakte": "सकते", "sakta": "सकता", "sakti": "सकती", "sab": "सब", "kuch": "कुछ",
         "koi": "कोई", "liye": "लिए", "lekin": "लेकिन", "agar": "अगर", "pehle": "पहले", "abhi": "अभी", "tha": "था",
         "thi": "थी", "the": "थे", "jo": "जो", "ek": "एक", "do": "दो", "is": "इस", "us": "उस", "mera": "मेरा",
         "meri": "मेरी", "mere": "मेरे", "rahega": "रहेगा", "raha": "रहा", "rahi": "रही", "rahe": "रहे",
         "bilkul": "बिल्कुल", "bas": "बस", "accha": "अच्छा", "acha": "अच्छा", "tayyar": "तैयार", "taiyar": "तैयार",
         "chahein": "चाहें", "rakhein": "रखें", "pahuncha": "पहुँचा", "samay": "समय", "zyada": "ज़्यादा"}
# English words in Hindi letters, and the letters themselves, as people in India say them.
_LOANS = {"ऑफलाइन": "ˈɔflaːˌɪn", "ऑनलाइन": "ˈɔnlaːˌɪn", "लैपटॉप": "lˈɛːpʈɔp", "प्रोसेसर": "pɾoːsˈeːsəɾ",
          "ग्राफिक्स": "ɡɾˈaːfɪks", "फोन": "fˈoːn", "फ़ोन": "fˈoːn", "डिग्री": "ɖˈɪɡɾiː",
          "गीगाबाइट": "ɡˈiːɡaːbˌaːɪʈ", "मेगाबाइट": "mˈeːɡaːbˌaːɪʈ", "साफ": "sˈaːf", "सख्त": "sˈʌxt",
          "मेज": "mˈeːz", "चार्ज": "ʧˈaːɾʤ", "बैटरी": "bˈɛːʈɾiː", "मेमोरी": "mˈemoːɾiː",
          "परफॉर्मेंस": "pəɾfˈɔːɾmens", "प्रोफाइल": "pɾoːfˈaːɪl", "फैन": "fˈɛːn", "फ्री": "fɾˈiː",
          "फाइल": "fˈaːɪl"}
_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "ए बी सी डी ई एफ़ जी एच आई जे के एल एम एन ओ पी क्यू आर एस टी यू वी डब्ल्यू एक्स वाई ज़ेड").split(), strict=True))
_ENGLISH_TO_HINDI = str.maketrans({"ɹ": "ɾ", "w": "ʋ", "θ": "t"})


def _hindi(word: str) -> str:
    """One word in Devanagari. The letters say all but one thing: where the short a between two consonants is silent."""
    if found := _HINDI_OWN.get(word) or _LOANS.get(word):
        return found
    letters = list(re.sub(rf"(.){_NUKTA}", lambda one: {"क": "क़", "ख": "ख़", "ग": "ग़", "ज": "ज़", "फ": "फ़", "ड": "ड़",
                                                      "ढ": "ढ़"}.get(one[1], one[1]), word))
    heard: list[list[str]] = []             # [sound, kind]: c consonant, v vowel, s a short a that may be silent
    for at, letter in enumerate(letters):
        behind = letters[at + 1] if at + 1 < len(letters) else ""
        if letter in _CONSONANTS:
            heard.append([_CONSONANTS[letter], "c"])
            if behind not in _MATRAS and behind != _HALANT:
                heard.append(["ə", "s"])
        elif letter in _MATRAS or letter in _FREE:
            heard.append([(_MATRAS | _FREE)[letter], "v"])
        elif letter in (_DOT, _MOON) and heard:
            if letter == _DOT and behind in _NASALS:
                heard[-1][1] = "v"
                heard.append([_NASALS[behind], "c"])
            else:
                heard[-1] = [heard[-1][0][0] + "\u0303" + heard[-1][0][1:], "v"]
        elif letter == _VISARGA:
            heard.append(["h", "c"])
    if len(heard) > 2 and heard[-1][1] == "s" and not (heard[-3][1] == "c" and heard[-2][0] in ("j", "ʋ", "ɾ")):
        heard.pop()                     # but it's heard in "सामान्य" and "मित्र", where two consonants meet before it
    for at in range(len(heard) - 3, 1, -1):         # from the end: silent between vowel, consonant, and the same again
        if heard[at][1] == "s" and [kind for _, kind in heard[at - 2:at + 3]] in (
                ["v", "c", "s", "c", "v"], ["s", "c", "s", "c", "v"]):
            heard[at] = ["", "x"]
    places = [at for at, (_, kind) in enumerate(heard) if kind in "vs"]
    if places:                                      # the weight lies on the last long vowel but the very last
        heavy = [at for at in places[:-1] if "ː" in heard[at][0]]
        only = places[-1] if "ː" in heard[places[-1]][0] and len(places) == 2 and not heavy else places[0]
        at = heavy[-1] if heavy else only
        heard[at][0] = "ˈ" + ("ʌ" if heard[at][0] == "ə" else heard[at][0])
    return "".join(sound for sound, _ in heard)


_BY_EAR = [("chh", "छ"), ("kh", "ख"), ("gh", "घ"), ("ch", "च"), ("jh", "झ"), ("th", "थ"), ("dh", "ध"), ("ph", "फ"),
           ("bh", "भ"), ("sh", "श"), ("k", "क"), ("g", "ग"), ("j", "ज"), ("t", "त"), ("d", "द"), ("n", "न"), ("p", "प"),
           ("b", "ब"), ("m", "म"), ("y", "य"), ("r", "र"), ("l", "ल"), ("v", "व"), ("w", "व"), ("s", "स"), ("h", "ह"),
           ("z", "ज़"), ("f", "फ़"), ("q", "क"), ("c", "क"), ("x", "क्स")]
_VOWELS_BY_EAR = [("aa", "ा", "आ"), ("ee", "ी", "ई"), ("oo", "ू", "ऊ"), ("ai", "ै", "ऐ"), ("au", "ौ", "औ"),
                  ("i", "ि", "इ"), ("u", "ु", "उ"), ("e", "े", "ए"), ("o", "ो", "ओ"), ("a", "", "अ")]


def _to_devanagari(word: str) -> str:
    told, at, after = "", 0, False          # `after`: a consonant came last
    while at < len(word):
        rest = word[at:]
        vowel = next((one for one in _VOWELS_BY_EAR if rest.startswith(one[0])), None)
        if vowel:
            last = at + len(vowel[0]) == len(word)
            told += (("ा" if last and vowel[0] == "a" else "ी" if last and vowel[0] == "i" else vowel[1]) if after
                     else vowel[2])
            at, after = at + len(vowel[0]), False
            continue
        letters, sign = next((one for one in _BY_EAR if rest.startswith(one[0])), (rest[0], ""))
        told += (_HALANT if after and sign else "") + sign
        at, after = at + len(letters), bool(sign) or after
    return told


def _hindi_whole(number: int) -> str:
    if number < 100:
        return _HINDI_NUMBERS[number]
    for size, name in ((10**7, "करोड़"), (10**5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if number >= size:
            rest = number % size
            return f"{_hindi_whole(number // size)} {name}{f' {_hindi_whole(rest)}' if rest else ''}"
    raise AssertionError(number)


def _hindi_number(found: re.Match) -> str:
    whole, _, part = found[0].replace(",", "").partition(".")
    return _hindi_whole(int(whole[:12])) + (
        " दशमलव " + " ".join(_HINDI_NUMBERS[int(one)] for one in part) if part else "")


def _spoken_hindi(text: str) -> str:
    text = text.translate({ord("०") + one: str(one) for one in range(10)}).replace("।", ".").replace("॥", ".")
    text = re.sub(r"(?<=\d)\s?[–-]\s?(?=\d)", " से ", text)
    units = "|".join(sorted(map(re.escape, _HINDI_UNITS), key=len, reverse=True))
    text = re.sub(rf"({_FIGURE})\s?({units})(?![A-Za-z])", lambda one: f"{one[1]} {_HINDI_UNITS[one[2]]}", text)
    text = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", text)
    text = re.sub(_FIGURE, _hindi_number, text).replace("&", " और ")
    said = []
    for piece in re.findall(r"[\u0900-\u0963\u0970-\u097f]+|[A-Za-z][A-Za-z']*|[;:,.!?…—()“”\"]|\s+|-", text):
        small = piece.lower()
        if "\u0900" <= piece[0] <= "\u097f":
            said.append(_hindi(piece))
        elif not piece[0].isalpha():
            said.append(" " if piece.isspace() or piece == "-" else piece)
        elif small in _CHAT and not piece.isupper():
            said.append(_hindi(_CHAT[small]))
        elif piece.isupper() and len(piece) <= 5 and small not in ("ram", "ok"):
            said.append(" ".join(_hindi(_NAMES[one]) for one in small if one in _NAMES))
        elif _known(small):
            said.append(_spoken_english(piece).translate(_ENGLISH_TO_HINDI))
        else:
            said.append(_hindi(_to_devanagari(small)))
    return "".join(said)


# ---- For the voice ----

def route(sentence: str, language: str = "auto") -> str:
    """Which voice says this sentence. Hinglish is Hindi in English letters, so the Hindi voice says that too."""
    if language in (ENGLISH, HINDI):
        return HINDI if detect_lang(sentence) == HINDI else language     # no English voice can read Devanagari
    return ENGLISH if written_in(sentence) == ENGLISH else HINDI


def sounds(sentence: str, language: str = ENGLISH) -> str:
    """The signs for the sounds of a sentence."""
    told = _spoken_hindi(sentence) if language == HINDI else _spoken_english(sentence)
    return re.sub(r"\s+", " ", "".join(one for one in told if one in VOCAB)).strip()


def ids(signs: str) -> list[int]:
    return [VOCAB[one] for one in signs if one in VOCAB]


def chunks(text: str) -> list[str]:
    """Sentences, and a long one in parts at its commas, so the first words come soon and nothing is too long."""
    text = re.sub(r"[*_`#>]+|^\s*[-•]\s+", " ", text, flags=re.MULTILINE)
    found = []
    for sentence in re.split(r"(?<=[.!?।…])[\"')”]*\s+|\n+", text):
        part = ""
        for piece in re.split(r"(?<=[,;:—])\s+", " ".join(sentence.split())):
            while len(piece) > MOST // 2:           # a single endless word or list without a comma
                cut = piece.rfind(" ", 1, MOST // 2)
                cut = cut if cut > 0 else MOST // 2
                found += [part] if part else []
                part, found, piece = "", [*found, piece[:cut].strip()], piece[cut:].strip()
            if part and len(part) + len(piece) > MOST // 2:
                found.append(part)
                part = ""
            part = f"{part} {piece}".strip()
        found += [part] if part else []
    return [one for one in found if re.search(r"\w", one)]
