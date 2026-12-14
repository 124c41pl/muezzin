"""One thing every test file needs, said once instead of twenty times.

The lookup door in this package keeps a gap between the questions it sends, because the
public lookup server asks applications for at most one request a second. No test here
sends a question anywhere: they answer at the door itself, one level below it. So the gap
would be a suite that waits twenty seconds for nothing, and it is switched off for the
run. The rule itself is not forgotten: one test shortens it on purpose and watches the
waiting happen, and another pins the length the server asks for.
"""
from __future__ import annotations

import pytest

from muezzin import geocode


@pytest.fixture(autouse=True)
def no_waiting_for_questions_that_are_answered_locally(monkeypatch):
    """The gap only matters when a real second is at stake, which in tests it never is."""
    monkeypatch.setattr(geocode, "ASK_SPACING", 0.0)


@pytest.fixture
def panel_routes_by_verb() -> tuple:
    """The paths the panel answers as reads and as writes, taken out of the two branches of
    `do_GET` and `do_POST`.

    Two guards need these arms: one compares them with what the page asks and with what verb
    it asks it, the other with the `GET /api/...` calls the documents tell a person to press by
    hand. The shape of an arm - what counts as a route in that branch - is what decides which
    routes either guard can see, so writing it twice means two guards can quietly disagree
    about the panel while both pass."""

    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "web.py")
    text = source.read_text(encoding="utf-8")
    getter = text[text.index("def do_GET"):text.index("def do_POST")]
    poster = text[text.index("def do_POST"):]

    def arms(branch):
        found = set(re.findall(r'self\.path == "(/api/[a-z_/]+)"', branch))
        found |= set(re.findall(r'self\.path\.startswith\("(/api/[a-z_/]+)"', branch))
        return found

    reads, writes = arms(getter), arms(poster)
    assert reads and writes, (
        "the panel no longer splits its routes into a read branch and a write branch, so both "
        "guards that lean on this are reading blind")
    return reads, writes
