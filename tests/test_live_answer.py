"""Saying "Allow" or "No" instead of clicking."""

import asyncio

import pytest

from winaloftlive.live import answer


@pytest.mark.parametrize("text", ["Allow.", "Yes, allow it", "allow koro", "অ্যালাও করো", "अलाउ करो"])
def test_allow(text):
    assert answer.read(text) is True


@pytest.mark.parametrize("text", ["No.", "don't allow", "na, allow koro na", "না", "नहीं"])
def test_no_is_stronger(text):
    assert answer.read(text) is False


@pytest.mark.parametrize("text", ["", "Hello.", "yes", "ha", "allow the cookies on this site"])
def test_anything_else_leaves_the_question_open(text):
    assert answer.read(text) is None


@pytest.mark.parametrize(
    "can_allow, pieces, given",
    [(True, ["All", "ow."], [True]), (False, ["Allow."], []), (False, ["No."], [False])],
)
async def test_spoken_answer(monkeypatch, can_allow, pieces, given):
    monkeypatch.setattr(answer, "PAUSE_SECONDS", 0.01)
    got = []
    spoken = answer.SpokenAnswer(can_allow, got.append)
    for piece in pieces:
        spoken.add(piece)
    await asyncio.sleep(0.05)
    assert got == given
