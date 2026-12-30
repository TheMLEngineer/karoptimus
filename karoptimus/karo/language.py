"""Which language is this? Plain rules and no model: the letters tell Hindi, and a few common words tell Hinglish."""

import re

DEVANAGARI = re.compile(r"[\u0900-\u097f]")
# Hindi in Latin letters. Only words that are no English ones, so "main" and "to" are missing here.
_HINGLISH = re.compile(r"\b(mera|meri|mere|mujhe|kya|kyu|kyun|kyon|kaise|kaisa|kaisi|hai|hain|nahi|nahin|theek|thik|"
                       r"accha|acha|batao|bata|karo|karna|kar|sakta|sakte|sakti|yeh|woh|aur|kitna|kitni|kitne|kaun|"
                       r"chahiye|matlab|samjhao|samjha|garam|abhi|hua|raha|rahi|ho|haal|aap|aapka|aapke|aapki|aapko|ke|ki|ko|"
                       r"toh|karein|lekin|koi|kuch|thoda|thodi|isliye|agar|tak|bhi|mein|liye|chahein|rakhein|bahut|"
                       r"tayyar|taiyar|pehle|bilkul|gaya|gayi|hue|hui|jo|woh|sab|zyada)\b", re.IGNORECASE)


def detect_lang(sentence: str) -> str:
    """For a voice: "hi" for a sentence in Devanagari, else "en"."""
    return "hi" if DEVANAGARI.search(sentence) else "en"


def written_in(question: str) -> str:
    """For an answer: "hi", "hinglish" or "en". One such word alone may be a name, as Karo is one."""
    if DEVANAGARI.search(question):
        return "hi"
    return "hinglish" if len({word.lower() for word in _HINGLISH.findall(question)}) >= 2 else "en"
