"""Hears "Allow" or "No" while a question is open.

Only a whole sentence made of "allow" and filler words means yes. A refusal anywhere in it means
no, because no must be easier than yes. Anything else leaves the question open.
"""

from __future__ import annotations

import asyncio
import unicodedata
from collections.abc import Callable

#: The words come in pieces. After this pause the sentence is complete.
PAUSE_SECONDS = 0.8
_ALLOW = frozenset(
    "allow allowed alao alaw elao "
    "অ্যালাও অ্যালাউ এলাও এলাউ আলাও আলাউ অ্যালাওড অ্যালো অনুমতি "
    "अलाउ अलाऊ अलाव अलाओ एलाउ एलाऊ एलाव अनुमति".split()
)
_FILLER = frozenset(
    "yes yeah yep ok okay please it this that sure i we you can do go ahead "
    "ha haa han haan hae hya hyan koro koren korun kore kor dao daw den din dilam dichhi dicchi "
    "ji karo kar kariye do de hai hain eta ata "
    "হ্যাঁ হ্যা হা হাঁ আচ্ছা ওকে ঠিক আছে করো কর করুন করে দাও দিন দেন দিলাম দিচ্ছি এটা জি "
    "हां हाँ हा जी ठीक है ओके करो कर करिए कीजिए दो दे दीजिए दिया यह ये".split()
)
_NO = frozenset(
    "no nope not dont don't never stop cancel deny denied refuse wait "
    "na nah naa noy thamo thamao thak bondho nahi nahin mat ruko "
    "না নো নয় থামো থামাও থাক বন্ধ বাতিল ক্যানসেল ক্যান্সেল স্টপ ডোন্ট নট "
    "नहीं नही ना नो मत रुको रुकिए बंद कैंसिल स्टॉप डोंट नॉट".split()
)


def _norm(word: str) -> str:
    return unicodedata.normalize("NFC", word)


_ALLOW, _FILLER, _NO = (frozenset(map(_norm, words)) for words in (_ALLOW, _FILLER, _NO))


def words_of(text: str) -> list[str]:
    """Return the words without punctuation. Vowel signs of Bengali and Hindi stay."""
    text = unicodedata.normalize("NFC", text.replace("’", "'").casefold())
    kept = "".join(
        char if char == "'" or unicodedata.category(char)[0] not in "PSC" else " " for char in text
    )
    return [word.strip("'") for word in kept.split() if word.strip("'")]


def read(text: str) -> bool | None:
    """Return True for yes, False for no, and None for anything else."""
    words = words_of(text)
    if any(word in _NO for word in words):
        return False
    if any(word in _ALLOW for word in words) and all(word in _ALLOW | _FILLER for word in words):
        return True
    return None


class SpokenAnswer:
    """Collects the words said while one question is open. Lives on the event loop."""

    def __init__(self, can_allow: bool, give: Callable[[bool], None]) -> None:
        """Listen for one question.

        Args:
            can_allow: Whether a voice may say yes. A video could say "allow" too, so paying,
                deleting and running something need a click.
            give: Gets the answer.
        """
        self._can_allow = can_allow
        self._give = give
        self._text = ""
        self._timer: asyncio.TimerHandle | None = None

    def add(self, piece: str) -> None:
        """Take the next words."""
        self._text += piece
        if self._timer:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(PAUSE_SECONDS, self._judge)

    def close(self) -> None:
        """The question is over. Late words don't count."""
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _judge(self) -> None:
        text, self._text = self._text, ""
        answer = read(text)
        if answer is False or (answer and self._can_allow):
            self._give(answer)
