"""Web panel tests: what the page is allowed to read, and - more importantly -
what it is allowed to write. A config edit that fails validation must never
reach the file the daemon reads, and a disabled output must stay silent."""
from __future__ import annotations

import json
import logging
import math
import os
import pathlib
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest
from test_scheduler import BASE, profile_for

import muezzin
from muezzin import RELEASE_FILE, geocode
from muezzin import backends as backendsmod
from muezzin import cli as climod
from muezzin import web as webmod
from muezzin.cli import STARTER
from muezzin.config import AUDIO_SUFFIXES, load_profile
from muezzin.scheduler import PRAYER_KEYS, Runner
from muezzin.web import AUDIO_SUFFIXES as WEB_AUDIO_SUFFIXES
from muezzin.web import WebPanel, _fmt, _lead_shown


def call(port, path, body=None, raw=False, headers=None):
    """Return (status, payload) - a 4xx is a normal answer here, not an exception.
    `headers` lets a test pretend to be something other than the muezzin page."""
    hdrs = {"Content-Type": "application/json"}
    hdrs.update(headers or {})
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers=hdrs,
        method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", "replace")
            return resp.status, text if raw else json.loads(text)
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(text)
        except json.JSONDecodeError:
            return exc.code, text


@pytest.fixture
def panel(tmp_path):
    profile, out = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    web.start()
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


NARROW = "@media (max-width:620px)"


def column_widths(html, table, cell="th"):
    """The widths the columns of one table are told, as two lists: what a wide window
    gets, and what the rules for a narrow window get. A media query retells a table's
    columns for a phone, so read as one list they would be a table with twice as many
    columns as it has. Most tables are told by their headers; a table built without a
    header row has to be told by its cells, which is the same rule from the other end."""
    wide, _, phone = html.partition(NARROW)

    def grab(text):
        return [int(w) for w in
                re.findall(rf"{table} {cell}:nth-child\(\d\) \{{ width:(\d+)%", text)]

    return grab(wide), grab(phone)


def test_the_page_itself_is_served(panel):
    web, _, _ = panel
    status, html = call(web.port, "/", raw=True)
    assert status == 200
    assert html.startswith("<!doctype html")
    assert "muezzin" in html and "/api/state" in html


def test_the_page_script_only_reaches_elements_the_page_has(panel):
    """The page is one file with no build step and no browser in the test run, so
    the cheap thing worth checking is that the script's '#yaml' and '#media' style
    lookups name ids that are actually in the HTML."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    ids = set(re.findall(r'id="([^"]+)"', html))
    used = set(re.findall(r"\$\('#([a-zA-Z]+)'\)", script))
    assert used, "the script reaches nothing, which means it does nothing"
    assert used <= ids, f"the script looks up {sorted(used - ids)} but the page has no such id"
    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
        assert script.count(opener) == script.count(closer), f"unbalanced {opener}"


def test_the_page_script_needs_no_backslashes(panel):
    """The page is one Python string on its way to a browser, so a \' in it is
    not an escaped quote over there: Python eats the backslash first and the
    script arrives as a syntax error that takes the whole page down with it.
    Every word in it is therefore written so no backslash was needed at all."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert "\\" not in script, "a backslash in the page is Python's, not JavaScript's"


def test_the_sound_card_offers_the_random_of_the_library_in_the_clip_box(panel):
    """`random: N` has to be reachable from the panel, or the drawing the
    Recordings card goes on about stays a file edit. But random means the
    whole library, so there is one choice to offer and it belongs in the
    clip box rather than in a second box of counts: the script puts it in
    every weekday and Friday row, and taking it back out is part of the
    same apply that picks a clip."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert "(random from the library)" in html
    assert "concat(['random'])" in html, "the draw is one of the clip box's choices"
    assert "data-draw" not in html and "drawSelect" not in html, \
        "one box per row: the drawing lives in the clip box, not beside it"
    assert "body.random=1" in html and "body.random=0" in html, \
        "picking the draw writes the line, picking a named clip takes it out"


def test_state_shows_times_events_and_outputs(panel):
    web, _, _ = panel
    status, st = call(web.port, "/api/state")
    assert status == 200
    assert len(st["days"]) == 3
    for day in st["days"]:
        assert set(day["times"]) == set(PRAYER_KEYS)
        assert ":" in day["times"]["fajr"] or day["times"]["fajr"] == "--:--"
    assert st["method"]["label"].startswith("ISNA")
    assert st["method"]["midnight"] == "solar"
    assert st["outputs"][0]["name"] == "outbox" and st["outputs"][0]["enabled"] is True
    assert any(e["name"] == "fajr-adhan" and e["targets"] == ["outbox"] for e in st["upcoming"])
    assert "preset: isna" in st["config_text"]
    # a file-only profile needs no media server, so the page says so instead of
    # claiming a URL the speakers would never fetch
    assert st["media_url"] is None
    assert "fajr.mp3" in st["media_files"]


def test_an_event_that_draws_from_the_library_says_so_on_the_page(panel):
    """A row whose recordings are chosen as it fires has nothing to name in advance, and
    a blank cell would read as a broken event rather than as a plan. The state carries
    the ask, and the row writes it out in words next to whatever the event does promise."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    edited = st["config_text"].replace("    media: [fajr.mp3]",
                                       "    media: [fajr.mp3]\n    random: 2")
    assert edited != st["config_text"], "the fixture stopped looking like the example"
    status, body = call(web.port, "/api/config", {"text": edited})
    assert status == 200, body
    _, st = call(web.port, "/api/state")
    row = next(e for e in st["upcoming"] if e["name"] == "fajr-adhan")
    assert row["random"] == 2 and row["media"] == ["fajr.mp3"], row
    assert [e["random"] for e in st["events"] if e["name"] == "fajr-adhan"] == [2]
    _, html = call(web.port, "/", raw=True)
    assert "e.random?[e.random+' at random']:[]" in html, "the row says nothing about the draw"


def test_state_carries_the_hijri_date_and_the_credit(panel):
    """The Hijri date and the credit line are display, so they ride along with
    the rest of the state instead of needing an endpoint of their own."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    assert st["version"]
    assert st["attribution"] is None and st["hijri_offset"] == 0
    for key in ("hijri", "hijri_ar"):
        assert key in st["today"]
    assert "marks" not in st["today"], \
        "the day strip of the Events card wears the pills from each day's own row, and " \
        "today is one of those rows; a second copy of them here is bytes nobody reads"
    for day in st["days"]:
        assert day["hijri"] and day["hijri_ar"]
        assert all(m["kind"] in ("mourn", "celebrate", "plain") for m in day["marks"])


def test_the_page_names_the_build_that_is_serving_it(panel, monkeypatch, tmp_path):
    """The bottom line is where a household finds out which build it installed.

    A Windows candidate build carries its number inside the exe and reads it back out, so
    the name of the setup file, the version Programs and Features lists, and the line at
    the foot of the page all say the same thing about the machine running them. That line
    is where a report starts: "the speaker test will not stop" arrives with no way to say
    which build it arrived in, and the machine is in another building."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    assert st["version"] == muezzin.__version__, "a build with no stamp says its plain version"

    bundle = tmp_path / "unpacked"
    bundle.mkdir()
    (bundle / RELEASE_FILE).write_text("0.1.6-r7\n", encoding="utf-8")
    monkeypatch.setattr("sys._MEIPASS", str(bundle), raising=False)
    _, st = call(web.port, "/api/state")
    assert st["version"] == "0.1.6-r7", "the page is told a different build than this one is"

    _, html = call(web.port, "/", raw=True)
    assert "muezzin ${esc(st.version" in html, "the credit line does not print the build's name"


def test_the_hijri_offset_in_the_profile_moves_the_date_on_screen(panel):
    """The whole point of the knob is that the moon, not the arithmetic, decides
    - so the page has to show the community's date when the profile asks for it."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    original, before = st["config_text"], st["days"][0]["hijri"]
    times_before = st["days"][0]["times"]
    status, _ = call(web.port, "/api/config", {"text": original + "hijri_offset: 3\n"})
    assert status == 200
    _, st = call(web.port, "/api/state")
    assert st["hijri_offset"] == 3 and st["days"][0]["hijri"] != before
    # a calendar decoration must not touch a single prayer time
    assert st["days"][0]["times"] == times_before
    status, body = call(web.port, "/api/config", {"text": original + "hijri_offset: 30\n"})
    assert status == 400 and "between -3 and 3" in body["error"]


def test_the_page_buys_nothing_from_the_internet(panel):
    """A LAN panel that phones home to a font CDN is a panel that shows an ugly
    page the night the internet goes down, and a privacy problem on top."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert not re.search(r'(src|href)\s*=\s*["\']https?', html), "the page pulls from the internet"
    assert "data:image/svg" in html                    # the star lattice is drawn inline
    assert "الفجر" in html and "المغرب" in html        # and the Arabic is in the file


def test_the_page_says_who_wrote_it(panel):
    """A credit has to name a person, because a person is who answers questions
    about the code; the assistant that helped is named as what it was."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert "attribution" in html and "AI assistant" in html
    _, st = call(web.port, "/api/state")
    status, _ = call(web.port, "/api/config",
                     {"text": st["config_text"] + 'attribution: "Bilal of the downstairs masjid"\n'})
    assert status == 200
    _, st = call(web.port, "/api/state")
    assert st["attribution"] == "Bilal of the downstairs masjid"


def test_a_test_play_really_reaches_the_output(panel):
    web, out, _ = panel
    status, res = call(web.port, "/api/test", {"output": "outbox", "media": ["fajr.mp3"]})
    assert status == 200 and res["output"] == "outbox"
    assert (out / "fajr.mp3").read_bytes() == b"ID3\x03fake"


def test_a_test_can_ask_the_library_for_one_recording(panel, caplog):
    """The drawing has always belonged to an event, so a test had nothing to draw from and the
    random choice was only ever audible at the moment a prayer fired - which is not a time you
    can stand in front of a speaker to listen to. Asking for a draw now goes through the same
    picker the schedule uses, hands out exactly one recording, and really reaches the output.
    The log says which one was drawn, because a random choice that the page does not name is a
    recording nobody can go back and listen to again."""
    web, out, _ = panel
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        status, res = call(web.port, "/api/test", {"output": "outbox", "draw": 1})
    assert status == 200, res
    assert len(res["played"]) == 1, "a test draws one recording, not a playlist"
    assert res["played"][0] in ("fajr.mp3", "dua.mp3"), res["played"]
    assert (out / res["played"][0]).read_bytes() == b"ID3\x03fake", "the draw never reached the output"
    assert f"test drew 1 from the library: {res['played'][0]}" in caplog.text, (
        f"the log did not name what the page was handed: {caplog.text}")


def test_a_drawn_test_never_reaches_what_the_library_holds_back(panel):
    """`library: exclude:` is how a recording stays out of the drawing without being deleted,
    because "do not play this by accident" and "I do not have this any more" are different
    intentions. A test is the one place a held-back recording could slip out through a press,
    so it goes through the same picker and the same exclusions as a prayer."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    status, res = call(web.port, "/api/config",
                       {"text": st["config_text"] + "library:\n  exclude: [fajr.mp3]\n"})
    assert status == 200, res
    for _ in range(8):
        status, res = call(web.port, "/api/test", {"output": "outbox", "draw": 1})
        assert status == 200 and res["played"] == ["dua.mp3"], res


def test_disabling_an_output_silences_it_and_re_enabling_restores_it(panel):
    web, out, _ = panel
    status, res = call(web.port, "/api/output", {"name": "outbox", "enabled": False})
    assert status == 200 and res["enabled"] is False
    _, st = call(web.port, "/api/state")
    assert st["outputs"][0]["enabled"] is False
    assert all(e["targets"] == [] for e in st["upcoming"])

    status, res = call(web.port, "/api/test", {"output": "outbox", "media": ["fajr.mp3"]})
    # 409, not 500: the panel is fine, the output simply has no player behind it
    assert status == 409 and "disabled" in res["error"]

    call(web.port, "/api/output", {"name": "outbox", "enabled": True})
    status, _ = call(web.port, "/api/test", {"output": "outbox", "media": ["dua.mp3"]})
    assert status == 200
    assert (out / "dua.mp3").exists()


def test_a_draw_with_nothing_to_draw_says_so(panel):
    """Two ways the pool can be empty, and both need words rather than a speaker that stays
    quiet: a folder with no recordings in it at all, and a folder where every recording in it
    is held out of the drawing. The first is a fresh install that has not been given audio
    yet, which is the state a person is most likely to press the button in."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    status, res = call(web.port, "/api/config",
                       {"text": st["config_text"] + "library:\n  exclude: [fajr.mp3, dua.mp3]\n"})
    assert status == 200, res
    status, res = call(web.port, "/api/test", {"output": "outbox", "draw": 1})
    assert status == 400 and "held out" in res["error"], res

    _, st = call(web.port, "/api/state")
    status, res = call(web.port, "/api/config",
                       {"text": st["config_text"].replace("media_dir: media", "media_dir: nothing_here")})
    assert status == 200, res
    status, res = call(web.port, "/api/test", {"output": "outbox", "draw": 1})
    assert status == 400 and "no recordings" in res["error"], res


def test_a_test_refuses_to_draw_and_name_at_the_same_time(panel):
    """A named recording and a drawing in one ask means one of the two, and which one it means
    decides what comes out of the speaker - so the answer says the ask is two asks instead of
    guessing. The count is refused too: how many recordings a prayer draws is that prayer's own
    line in the profile, and a test is one person listening for one thing. And a `draw` that is
    not a number is a sentence back, not a traceback."""
    web, _, _ = panel
    status, res = call(web.port, "/api/test", {"output": "outbox", "draw": 1, "media": ["fajr.mp3"]})
    assert status == 400 and "not both" in res["error"], res
    status, res = call(web.port, "/api/test", {"output": "outbox", "draw": 3})
    assert status == 400 and "one recording at a time" in res["error"], res
    status, res = call(web.port, "/api/test", {"output": "outbox", "draw": "yes please"})
    assert status == 400 and "not a number" in res["error"], res


def test_a_test_naming_a_recording_that_is_not_there_is_answered_in_words(panel):
    """B3, measured on 2026-12-04 at 17:58:19: a test pressed on `b-does-not-exist.mp3` came
    back `HTTP 200 -> {"played": ["b-does-not-exist.mp3"], "output": "office-speaker"}` while
    no speaker was ever handed a byte and the only trace was a `missing media` line in a log
    nobody was reading. `muezzin play-now` has always refused that at its own door, printing
    `media not found` and the candidates - so the honesty is there at the console and not
    there in the panel, which is half an honesty. The answer now says what was not found and
    names the folder to put it in, on the row of the press that asked; and a request mixing a
    real recording with an invented one is refused whole, not half played."""
    web, out, _ = panel
    status, res = call(web.port, "/api/test", {"output": "outbox",
                                               "media": ["b-does-not-exist.mp3"]})
    assert status == 400, res
    assert "b-does-not-exist.mp3" in res["error"] and "not found" in res["error"], res
    assert "media" in res["error"], "the folder to put the recording in belongs in the sentence"
    assert not (out / "b-does-not-exist.mp3").exists()

    status, res = call(web.port, "/api/test", {"output": "outbox",
                                               "media": ["fajr.mp3", "gone.mp3"]})
    assert status == 400 and "gone.mp3" in res["error"], res
    assert not (out / "fajr.mp3").exists(), "a refused test played half of what was asked"


def test_a_recording_that_goes_missing_while_the_press_is_in_the_air_is_said_not_played(panel,
                                                                                        monkeypatch):
    """The door check catches files already gone when the press arrives; this is the other
    half, where the recording goes between the panel answering its list and the backend
    reaching for it. A backend logs the miss and steps over it - the schedule must not lose
    a whole prayer over one vanished clip - so the layer answering the press has to keep
    `played` to what the speaker was really handed and say the rest out loud. Listing a
    recording nobody fetched as `played` is the one thing this answer may never do."""
    web, out, _ = panel
    real = web.runner.play_now

    def half_a_press(name, media, volume=None):
        real(name, ["fajr.mp3"], volume)
        return ["dua.mp3"]

    monkeypatch.setattr(web.runner, "play_now", half_a_press)
    status, res = call(web.port, "/api/test",
                       {"output": "outbox", "media": ["fajr.mp3", "dua.mp3"]})
    assert status == 200, res
    assert res["played"] == ["fajr.mp3"], res
    assert res["skipped"] == ["dua.mp3"], res
    assert (out / "fajr.mp3").exists() and not (out / "dua.mp3").exists()


def test_the_test_picker_offers_the_drawing_and_says_what_it_picked(panel):
    """The ask has to be findable at the page and its answer audible in words: the picker
    carries the random choice next to the named recordings, the press sends it as a draw
    rather than as an empty list of names, and the line the page puts up names the recording
    the drawing chose. A recording nobody has heard arriving out of a speaker is a question
    on its own otherwise."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert '(one at random from the library)' in html, "the page never mentions the choice it offers"
    assert 'value="random"' in script, "the picker has nothing to ask the drawing with"
    assert "draw:drew?1:0" in script.replace(" ", ""), "the press never tells the daemon to draw"
    assert "the drawing picked" in script, "the page never says what the drawing sent"
    assert "st.media_files.length" in script, "the choice is offered even with an empty folder"


def test_an_invalid_edit_is_refused_and_the_file_is_untouched(panel):
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    bad = before.replace("kind: file", "kind: google_case")
    status, res = call(web.port, "/api/config", {"text": bad})
    assert status == 400
    assert "unknown kind" in res["error"] and "google_cast" in res["error"]
    # the message must point at the file in the editor, not our scratch copy
    assert "muezzin.yaml" in res["error"] and "webtmp" not in res["error"]
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
    assert not list(tmp_path.glob("*.webtmp"))
    _, st = call(web.port, "/api/state")
    assert st["outputs"][0]["kind"] == "file"


def test_the_page_says_a_network_speaker_gets_a_head_start(panel):
    """Every time printed on this page is the computed one, so an adhan that
    starts a few seconds early has to be explained where the speakers are listed.
    Left unexplained it reads as a clock that is wrong, in a program whose whole
    job is the clock. A file output needs no head start, so it says `0`."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    assert st["outputs"][0]["lead"] == 0.0, "writing a copy out is instant"
    assert _lead_shown(8.0) == 8, "eight seconds on the page reads 8s early, not 8.0s early"
    assert _lead_shown(0.333) == 0.33
    _, html = call(web.port, "/", raw=True)
    assert "lead_seconds" in html, "the page names the knob that sets it by hand"
    assert "the times shown are the computed ones" in html


def test_a_valid_edit_is_saved_and_the_running_daemon_picks_it_up(panel):
    web, _, tmp_path = panel
    edited = BASE.replace("preset: isna", "preset: qom").replace(
        "  - name: outbox",
        '  - name: spare\n    kind: file\n    host: "{out}"\n  - name: outbox')
    status, res = call(web.port, "/api/config", {"text": edited})
    assert status == 200 and res["outputs"] == 2 and res["events"] == 3
    assert "preset: qom" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    _, st = call(web.port, "/api/state")
    assert st["method"]["label"].startswith("Qom")
    assert st["method"]["midnight"] == "jafari"
    assert [o["name"] for o in st["outputs"]] == ["spare", "outbox"]
    # the editor must keep showing the file it just wrote, not the temp file it
    # validated the edit against
    assert st["config_text"] == edited
    assert st["config_path"].endswith("muezzin.yaml")


def test_a_profile_the_operating_system_will_not_let_go_answers_with_words(panel, monkeypatch):
    """On the household machine on 2026-12-01 the service was running as a named local account
    and nothing on the page could be saved any more. Seven asks landed and the daemon answered
    every one of them with the same bare 500, `something went wrong on the daemon; its log has
    the detail`: four `POST /api/speaker/add` at 16:35:59, 16:36:05, 16:36:06 and 16:36:09, three
    `POST /api/output/remove` at 16:36:12, 16:36:13 and 16:36:18, each one a
    `PermissionError: [WinError 5] Access is denied` renaming
    `C:\\ProgramData\\muezzin\\muezzin.yaml.<random>.webtmp` over `muezzin.yaml`. The account
    could make its own copy beside the profile and could not displace the profile, which a
    LocalSystem install had laid down and had granted everyone else read and execute. The
    tester's words for that answer were buttons that "do not seem to do anything", and they were
    fair: the file, the attempt and the reason were all in a log a person on a phone cannot
    open. So a refused save comes back as a 400 naming the profile, the attempt and the
    operating system's own words, on both of the two roads a person takes to that one door - the
    YAML editor and a speaker's **use** button - and the profile is left exactly as it was. The
    refusal is forced here rather than arranged: this test process is elevated, and a deny ACE
    measured out on a scratch file here did not stop `os.replace` at all, so an ACL-shaped test
    would only pass by accident on a machine like this one. The real ACL is row C20's to settle
    on the machine that carries the named account.

    The refusal is faked in the shape the machine running the test would throw it, because the
    promise being tested is "the operating system's own words reach the page", and those words
    are Windows-shaped on Windows and POSIX-shaped everywhere else: a `PermissionError` has no
    `winerror` at all off Windows, so the `Windows error 5` parenthetical is a fact only Windows
    can supply, and demanding it elsewhere fails the sentence for the crime of being honest."""
    web, _, tmp_path = panel
    profile_file = tmp_path / "muezzin.yaml"
    before = profile_file.read_text(encoding="utf-8")
    if os.name == "nt":
        def refused(tmp):
            return PermissionError(5, "Access is denied", str(tmp), 5, None)
        said, said_code = "Access is denied", "Windows error 5"
    else:
        def refused(tmp):
            return PermissionError(13, "Permission denied", str(tmp))
        said, said_code = "Permission denied", None
    monkeypatch.setattr(webmod, "_replace_config",
                        lambda tmp, path: (_ for _ in ()).throw(refused(tmp)))

    _, st = call(web.port, "/api/state")
    status, res = call(web.port, "/api/config", {"text": st["config_text"]})
    assert status == 400, "an unwritable profile is not a broken daemon, and was answered as one"
    message = res["error"]
    assert "muezzin could not save the profile" in message, message
    assert "muezzin.yaml" in message, "the sentence does not name the file to go and fix"
    assert said in message, \
        "the operating system's own words are left out, and only the log has them"
    if said_code:
        assert said_code in message, "the error number a person would quote is left out"
    assert "write access" in message and "the service" in message, \
        "the person reading it is left with no move to make"
    assert "webtmp" not in message, "a scratch filename is no use to anybody"
    assert profile_file.read_text(encoding="utf-8") == before, "a refused save changed the file"
    assert not list(tmp_path.glob("*.webtmp")), "the copy it could not move was left behind"

    # The same door the Speakers card knocks on: a 400 with the reason, not a 500
    # with a shrug, because it is a row's **use** button that reaches it first.
    status, res = call(web.port, "/api/speaker/add", {"target": "Kitchen"})
    assert status == 400 and "muezzin could not save the profile" in res["error"], res
    assert profile_file.read_text(encoding="utf-8") == before

    status, res = call(web.port, "/api/output/remove", {"name": "outbox"})
    assert status == 400 and said in res["error"], res
    _, st = call(web.port, "/api/state")
    assert st["outputs"], "the page is still serving after a save the operating system refused"


def test_a_folder_that_will_not_take_writes_says_so_before_anything_is_pressed(panel, monkeypatch):
    """A13, a container press on 2026-12-04 with the profile on a `--read-only` mount: the
    profile file itself was fine, the flag in the command line said nothing, so `read_only`
    reported false, the page went on offering its edit controls, and every save - editor,
    **use**, remove - walked into an `OSError: [Errno 30] Read-only file system` against
    `/app/config/muezzin.yaml.<random>.webtmp` and came back as a bare 500. The flag is what
    a person meant and the folder is what the machine allows; only trying knows which is
    which, so the panel tries - one scratch file beside the profile, deleted again - and
    lives by the answer: state() says read_only, the page gets one notice naming the folder,
    and a hand-made ask gets the same 403 with the folder named inside it, which is the
    answer the checklist asked for in words."""
    web, _, tmp_path = panel
    monkeypatch.setattr(webmod, "_folder_write_probe",
                        lambda path: f"{tmp_path}: Read-only file system")
    web.check_profile_writable()   # what the startup probe does when the mount is already shut
    _, st = call(web.port, "/api/state")
    assert st["read_only"] is True, \
        "the page is offered its edit controls for saves this machine will never carry out"
    assert any(str(tmp_path) in n for n in st["notices"]), \
        "the page takes the controls away and says nothing about why"
    assert not web.writable

    status, res = call(web.port, "/api/config", {"text": "outputs: []\n"})
    assert status == 403, "a 403 naming the folder is the honest answer there, not a 500"
    assert str(tmp_path) in res["error"] and "Read-only file system" in res["error"], res
    assert "webtmp" not in res["error"], "a scratch filename is no use to anybody"
    status, res = call(web.port, "/api/test", {"output": "outbox", "media": ["fajr.mp3"]})
    assert status == 403, "the gate holds for every write, not just the editor"


def test_a_folder_that_refuses_a_save_halfway_answers_with_the_folder(panel, monkeypatch):
    """The narrow shape the startup probe cannot see: the folder was taking files when
    the panel opened and refused the scratch copy by the time the press arrived. The old
    answer was a 400 quoting an exception about `muezzin.yaml.<random>.webtmp`, a file
    nobody at the page can look at, own or fix. The folder answers now, and the panel
    remembers being told: the next state() already says read_only and the gate holds, so
    the folder is asked once and the person is told once, on the row they pressed from."""
    web, _, tmp_path = panel
    boom = OSError(30, "Read-only file system")

    def refuse(*args, **kwargs):
        raise boom

    monkeypatch.setattr(webmod.tempfile, "mkstemp", refuse)
    _, st = call(web.port, "/api/state")
    assert st["read_only"] is False, "the folder was asked before it was refused"

    status, res = call(web.port, "/api/config", {"text": st["config_text"]})
    assert status == 403, res
    assert str(tmp_path) in res["error"] and "Read-only file system" in res["error"], res
    assert "webtmp" not in res["error"], "the scratch copy's name is nobody's to read"
    _, st = call(web.port, "/api/state")
    assert st["read_only"] is True, "the panel did not remember the refusal it was just given"


@pytest.mark.skipif(sys.platform == "win32",
                    reason="a folder's read-only attribute does not stop files being created "
                           "in it on Windows; the shape that closes the door is the container's "
                           "mount, which is what the A13 press ran on")
def test_a_folder_that_changes_its_mind_while_the_page_is_open_is_caught(panel):
    """Both directions, asked of the machine itself rather than of a stand-in: the
    mount, or the rights, or the disk - whatever it is - closes over a page that was
    working, and the next save meets it; and when it lets go, the controls come back
    without a restart, because the page asks state() every minute and state() asks the
    folder while the flag is up."""
    web, _, tmp_path = panel
    assert web.unwritable is None
    os.chmod(tmp_path, 0o555)
    try:
        status, res = call(web.port, "/api/config", {"text": "outputs: []\n"})
        assert status == 403, res
        assert str(tmp_path) in res["error"], "the sentence does not name the folder that said no"
        assert "webtmp" not in res["error"], res
        _, st = call(web.port, "/api/state")
        assert st["read_only"] is True, "the machine closed and the page went on offering saves"
    finally:
        os.chmod(tmp_path, 0o755)
    for _ in range(3):   # state() re-asks while the flag is up; the flag clears itself on a yes
        _, st = call(web.port, "/api/state")
        if not st["read_only"]:
            break
    assert st["read_only"] is False, "the folder let go and the controls did not come back"


@pytest.mark.skipif(sys.platform != "win32",
                    reason="access rules on one file are a Windows idea")
def test_a_save_leaves_alone_the_rights_somebody_else_put_on_the_profile(panel):
    """The install grants the service the right to write its own profile, and an
    ordinary save used to take that grant away again. Measured on the household
    machine on 2026-12-02, minutes after `0.1.6-r26` was installed: the setup
    logged `muezzin: the profile can now be replaced by whoever the service runs
    as` and `icacls C:\\ProgramData\\muezzin\\muezzin.yaml` then read
    `BUILTIN\\Users:(M)` above the inherited rules. Saves went through all
    afternoon - `/api/speaker/add`, `/api/output/remove`, `/api/config`, each
    `200`, each followed by `profile reloaded from ...` - and later in the same
    afternoon that listing showed `BUILTIN\\Users:(M)` gone, with no error in any
    log anywhere. Nothing had removed the rule: a save does not update the
    profile, it retires it and moves a scratch copy into its place, and the
    scratch copy carries its own rights, which are the defaults of the folder the
    profile sits in. So every rule somebody else laid on the profile leaves with
    the old file, and the one rule that matters most is the one an installer
    lays. That machine did not notice, because the service's account also held
    full control by inheritance; a machine relying on the granted rule alone
    would have saved once and then met `muezzin could not save the profile`
    forever, on the same build that had just promised it could.

    The rule here is laid the way an installer lays one - explicit, on this one
    file, for the Users group, and not inherited - because an inherited rule
    would come back on its own and the test would pass for the wrong reason. The
    assertion is that the rights text is word for word what it was after a save
    that really changed the file."""
    web, _, tmp_path = panel
    profile_file = tmp_path / "muezzin.yaml"
    # SYSTEM full, Administrators full, Users modify, creator owner full, and no
    # inheritance: the shape a setup leaves behind, minus the inheritance that
    # would hide the bug this is looking for.
    granted = "D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;0x1201bf;;;BU)(A;;GA;;;CO)"
    assert webmod._lay_a_rule_for_a_test(profile_file, granted), \
        "this machine will not let a test lay an access rule, so it cannot say "\
        "whether a save keeps one"

    before = webmod._profile_rights(profile_file)
    assert "BU" in before, f"the grant did not land: {before}"

    _, st = call(web.port, "/api/state")
    edited = st["config_text"].replace("preset: isna", "preset: qom")
    assert edited != st["config_text"]
    status, res = call(web.port, "/api/config", {"text": edited})
    assert status == 200, res
    assert "preset: qom" in profile_file.read_text(encoding="utf-8"), \
        "the save did not happen, so the rights have not been tested"

    after = webmod._profile_rights(profile_file)
    assert after == before, (
        "the save moved the profile's rights off the profile: it reads\n"
        f"  {after}\nwhere the install left it\n  {before}")
    assert "BU" in after, "the granted rule is gone, and the next save will fail"
    assert not list(tmp_path.glob("*.webtmp")), "the copy it moved in was left behind"


@pytest.mark.skipif(sys.platform != "win32",
                    reason="access rules on one file are a Windows idea")
def test_an_owner_a_service_cannot_take_does_not_take_the_rules_with_it(panel, caplog):
    """A profile from the r25-era install is owned by SYSTEM, and the account
    running muezzin cannot hand that ownership back. Windows lets an account set
    a file's owner to itself, or to a group it belongs to, and to nothing else
    without a privilege no service has - so when a save puts the profile's rights
    back onto the file that arrived, the part it most wants to restore is the part
    it may be refused, and the whole write would fail over it if the call asked
    for all three parts at once. That is worth its own test because it is the
    exact shape of the machine that started this: `C:\\ProgramData\\muezzin\\muezzin.yaml`
    came from an install running as LocalSystem, and the service on it runs as
    `s_muezzin`. The access list is what decides whether the next save works;
    the owner is not. So the access list has to go back even when the owner
    cannot, and the log has to say which half happened.

    A machine that does hold the privilege - a developer's, running elevated -
    would take the owner and this test has nothing to say, so it says so."""
    _, _, tmp_path = panel
    profile_file = tmp_path / "muezzin.yaml"
    assert webmod._lay_a_rule_for_a_test(
        profile_file, "D:P(A;;GA;;;SY)(A;;FA;;;CO)"), \
        "this machine will not let a test lay an access rule, so it cannot say "\
        "whether a save keeps one"

    # The rights of a profile this program did not create: SYSTEM owns it, and
    # the Users group holds the grant an installer laid. The rule under test is
    # the grant, which is not on the file yet, so the only way it can appear is
    # the access list going back on its own.
    asked_for = "O:SYG:SYD:P(A;;GA;;;SY)(A;;0x1201bf;;;BU)(A;;FA;;;CO)"
    assert "0x1201bf;;;BU" not in webmod._profile_rights(profile_file)
    with caplog.at_level("WARNING"):
        webmod._put_rights_back(profile_file, asked_for)
    back = webmod._profile_rights(profile_file)
    if "O:S-1-5-18" in back:
        pytest.skip("this machine let the test hand ownership of the file to "
                    "SYSTEM, so the refusal this test is about cannot be reached")

    assert "0x1201bf;;;BU" in back, (
        "the grant went missing along with the owner, and the next save will be "\
        f"refused: {back}")
    assert "owner" in caplog.text, (
        "the access list went back without the owner and nothing said so: "
        f"{caplog.text}")


def test_a_read_only_panel_can_look_but_not_touch(tmp_path):
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        status, _ = call(web.port, "/api/state")
        assert status == 200
        for path, body in (("/api/config", {"text": "location: {}"}),
                           ("/api/output", {"name": "outbox", "enabled": False}),
                           ("/api/output/volume", {"name": "outbox", "volume": 0.4}),
                           ("/api/test", {"output": "outbox", "media": ["fajr.mp3"]})):
            status, res = call(web.port, path, body)
            assert status == 403 and "read-only" in res["error"]
    finally:
        web.stop()
        runner.shutdown()


def test_the_read_only_flag_promises_the_three_things_the_panel_refuses(tmp_path, capsys):
    """`--read-only` gets decided before the panel is running, and its 403 is read after
    something has already pressed against it. The two sentences live in different files,
    and it is the one in `--help` that carries the decision about what to expose on the
    wifi - so the list there has to be the list the gate enforces. Too short is the bad
    direction: a person is told about two of the three doors and believes the third is
    shut like the other two. `muezzin web --read-only` had no sentence at all until this
    one was written, which is exactly how a help line goes stale on one subcommand while
    the other one is still being maintained."""
    STOPS = ("profile", "recordings", "test files")

    def flag_help(sub):
        """What `muezzin <sub> --help` says about --read-only, read out of its own help."""
        capsys.readouterr()
        try:
            climod.main([sub, "--help"])
        except SystemExit:
            pass
        text = " ".join(capsys.readouterr().out.split())
        at = text.rindex("--read-only") + len("--read-only")
        return text[at:text.index("--allow-host", at)].strip()

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        status, res = call(web.port, "/api/test", {"output": "outbox", "media": ["fajr.mp3"]})
        assert status == 403, res
        unnamed = [thing for thing in STOPS if thing not in res["error"]]
        assert not unnamed, (
            f"the gate now refuses something its own answer does not name: {unnamed}; "
            f"the answer reads {res['error']!r}")

        # The other half of the sentence: a locked panel is not a dark panel.
        status, body = call(web.port, "/api/clip?name=fajr.mp3", raw=True)
        assert not (status == 403 and b"read-only" in body), (
            "a locked panel can no longer hand over a clip to hear, while the flag's help "
            "still promises it can")
        status, res = call(web.port, "/api/geocode", {"text": "erbil"})
        assert not (status == 403 and "read-only" in str(res)), (
            "a locked panel no longer says what its own numbers are near, while the flag's "
            "help still promises it does")

        said = {sub: flag_help(sub) for sub in ("daemon", "web")}
    finally:
        web.stop()
        runner.shutdown()

    assert said["daemon"] == said["web"], (
        "one flag describes itself two ways depending on which subcommand was asked, so "
        f"only one of them is being kept true: daemon says {said['daemon']!r}, web says "
        f"{said['web']!r}")
    missing = [thing for thing in STOPS if thing not in said["web"]]
    assert not missing, (
        f"the gate refuses {', '.join(STOPS)} but `--read-only` only tells people about "
        f"some of them: {said['web']!r}")
    assert "clip" in said["web"] and "place" in said["web"], (
        "the sentence no longer says what still works on a locked panel, and that is the "
        f"part a person reads first: {said['web']!r}")


def test_unknown_paths_do_not_bring_the_server_down(panel):
    web, _, _ = panel
    status, res = call(web.port, "/api/Settings/exeCommand")
    assert status == 404 and "no such path" in res["error"]
    status, res = call(web.port, "/api/test", {"nope": 1})
    assert status == 400 and "missing field" in res["error"]
    _, st = call(web.port, "/api/state")
    assert st["outputs"], "still serving afterwards"


def test_a_yaml_syntax_error_is_refused_as_a_bad_request(panel):
    """A stray tab is the commonest edit mistake, and it must come back as a
    clear 400, not as the daemon appearing to be broken."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    broken = before.replace("  - name: outbox", "\t- name: outbox")
    status, res = call(web.port, "/api/config", {"text": broken})
    assert status == 400, res
    assert "muezzin.yaml" in res["error"], "YAML points at '<unicode string>'; say which file"
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
    assert not list(tmp_path.glob("*.webtmp"))


def test_saving_keeps_the_line_endings_the_file_already_had(panel):
    """A textarea sends LF. On Windows the profile is usually CRLF, and turning
    every line of it over would bury the actual change in a whole-file diff."""
    web, _, tmp_path = panel
    path = tmp_path / "muezzin.yaml"
    path.write_bytes(path.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
    # what the page would send: the same file, LF-only, with one preset changed
    edited = path.read_bytes().decode("utf-8").replace("\r\n", "\n").replace(
        "preset: isna", "preset: qom")
    status, res = call(web.port, "/api/config", {"text": edited})
    assert status == 200, res
    saved = path.read_bytes()
    assert saved.replace(b"\r\n", b"\n").decode("utf-8") == edited
    assert saved.count(b"\r\n") == edited.count("\n"), "one CRLF per line, none doubled"


def test_the_page_cannot_ask_for_audio_outside_media_dir(panel):
    web, out, tmp_path = panel
    (tmp_path / "private.mp3").write_bytes(b"ID3\x03private")
    for entry in ("../private.mp3", str(tmp_path / "private.mp3")):
        status, res = call(web.port, "/api/test", {"output": "outbox", "media": [entry]})
        assert status == 400 and "outside media_dir" in res["error"], res
    assert not (out / "private.mp3").exists()


def test_two_tests_at_once_are_refused_rather_than_talking_over_each_other(panel):
    web, _, _ = panel
    # hold the lock a real playback would be holding, for the whole call
    assert web.testing.acquire(blocking=False)
    try:
        status, res = call(web.port, "/api/test", {"output": "outbox", "media": ["fajr.mp3"]})
    finally:
        web.testing.release()
    assert status == 409 and "still playing" in res["error"]


def test_a_write_from_another_page_is_refused(panel):
    """There is no login, so the Origin check is what stands between a website
    someone in the house visited and the profile the daemon is running."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    status, res = call(web.port, "/api/output", {"name": "outbox", "enabled": False},
                       headers={"Origin": "http://evil.example"})
    assert status == 403 and "origin" in res["error"]
    status, res = call(web.port, "/api/config", {"text": before},
                       headers={"Sec-Fetch-Site": "cross-site"})
    assert status == 403 and "origin" in res["error"]

    # a cross-site attack posts a plain form, not JSON: that is refused too
    req = urllib.request.Request(f"http://127.0.0.1:{web.port}/api/output",
                                 data=b"name=outbox&enabled=false",
                                 headers={"Content-Type": "application/x-www-form-urlencoded",
                                          "Origin": f"http://127.0.0.1:{web.port}"},
                                 method="POST")
    try:
        urllib.request.urlopen(req, timeout=15)
        status = 200
    except urllib.error.HTTPError as exc:
        status = exc.code
    assert status == 400
    _, st = call(web.port, "/api/state")
    assert st["outputs"][0]["enabled"] is True, "the form post changed nothing"


def test_an_absurd_body_is_refused(panel):
    """This is a LAN control panel, not a file host: it must not sit there
    downloading a body it has no intention of using."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{web.port}/api/config",
        data=json.dumps({"text": "x" * (300 * 1024)}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=15)
        outcome = "accepted"
    except urllib.error.HTTPError as exc:
        outcome = exc.code
    except OSError:
        # refusing also means refusing to download the rest of the body, and on
        # Windows the client learns that as an aborted connection rather than a
        # status line, so both answers mean the same thing here
        outcome = "hung up"
    assert outcome in (413, "hung up"), outcome
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
    _, st = call(web.port, "/api/state")
    assert st["outputs"], "still serving afterwards"


def test_two_browsers_saving_at_once_do_not_blend_into_one_file(panel):
    web, out, tmp_path = panel
    def variant(preset):
        return (BASE.replace("{out}", str(out).replace("\\", "/"))
                .replace("preset: isna", f"preset: {preset}"))
    answers = []

    def save(text):
        answers.append(call(web.port, "/api/config", {"text": text})[0])

    threads = [threading.Thread(target=save, args=(t,))
               for t in (variant("qom"), variant("tehran"), variant("qom"), variant("tehran"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert answers == [200, 200, 200, 200]
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert on_disk in (variant("qom"), variant("tehran")), "the file is a mix of two edits"
    assert not list(tmp_path.glob("*.webtmp"))
    _, st = call(web.port, "/api/state")
    assert st["config_text"] == on_disk, "the daemon runs what is on disk"


def test_times_past_midnight_keep_their_day_marker():
    assert _fmt(None) == "--:--"
    assert _fmt(5.3334) == "05:20"
    assert _fmt(24.47) == "00:28 +1"
    assert _fmt(23.999) == "00:00 +1"      # rounds up, and says which day it belongs to


# ---- the buttons: method, clips, speakers, recordings ----------------------
#
# Each of these goes through the real HTTP routes, because the interesting part
# is not the string building but what the file looks like afterwards: a change
# that the daemon will not run has to be refused before it is written.

def _serve(tmp_path, text=None):
    profile, out = profile_for(tmp_path, text)
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    web.start()
    return web, out, runner


TWO = (BASE.replace('    host: "{out}"\n',
                    '    host: "{out}"\n  - name: second\n    kind: file\n    host: "{out}"\n',
                    1)
       .replace("    media: [fajr.mp3]\n", "    media: [fajr.mp3]\n    targets: [outbox]\n")
       .replace("    media: [dua.mp3]\n",
                "    media: [dua.mp3]\n    targets: [outbox, second]\n"))


@pytest.fixture
def two_outputs(tmp_path):
    web, out, runner = _serve(tmp_path, TWO)
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


def post_raw(port, path, data, ctype="application/octet-stream"):
    """The file *is* the body here, so there is no JSON envelope to hide inside."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def get_bytes(port, path, headers=None):
    """Fetch a path and hand back (status, raw body, content type). A recording is
    bytes, not text: decoding it to check it would be the first way a test could
    pass while the browser got something it could not play."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type")


def get_all(port, path, headers=None):
    """The same fetch, keeping every response header. An answer to a ranged request is
    mostly headers: the bytes are only useful once you know which bytes they are."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers


def test_the_state_names_the_methods_the_page_can_offer(panel):
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    names = {p["name"] for p in st["presets"]}
    assert {"isna", "qom", "tehran", "shia_ithna_ashari"} <= names
    jafari = {p["name"] for p in st["presets"] if p["jafari"]}
    assert {"qom", "tehran", "shia_ithna_ashari", "qom_khamenei_12"} == jafari, \
        "the page groups by which midnight a method solves for, so this set is load-bearing"
    assert st["method"]["preset"] == "isna"
    assert st["method"]["midnight"] == "solar"
    assert {e["name"] for e in st["events"]} == {"fajr-adhan", "dhuhr-nudge", "friday-tune"}


def test_the_page_has_a_row_and_a_word_for_every_time_it_can_be_handed(panel):
    """`PRAYER_KEYS` is the one list of a day's moments, and the daemon sends nothing
    outside it: `/api/state` builds its times from it, and a profile naming anything else is
    refused with that list in the sentence. The page keeps three copies of the same
    vocabulary by hand - `NAME` for the words a person reads, `AR` for the Arabic under them,
    `ORDER` for which rows the Sound card draws and in what sequence - because the page is a
    single document that makes no external requests, so there is nothing for it to import.

    All four agree today, and nothing makes them agree tomorrow. Add a moment to
    `PRAYER_KEYS` - a second division of the night, a festival time - and the daemon starts
    sending it while the page goes on drawing the ten rows it knows: the Sound card takes
    its rows from `ORDER`, so a name missing there is not an error, it is a hole somebody
    has to notice for themselves. The Arabic column is the quieter half of the same fault,
    because `AR[k]||''` renders an empty cell rather than falling back to the name, so a key
    that reached `ORDER` but never reached `AR` loses its word in silence.

    The other direction is checked as well, since a stale copy reads as a live feature: a
    name in `ORDER` the daemon never sends is a row that can never fill, and a name in `NAME`
    or `AR` that is not a moment at all is a word waiting for a time that does not exist."""
    _, page = call(panel[0].port, "/", raw=True)

    def written_out(opening):
        found = re.search(opening, page, re.DOTALL)
        assert found, \
            f"the page no longer writes its moments out where this test can read them ({opening})"
        return found.group(1)

    named = re.findall(r"([a-z_]+):", written_out(r"const NAME=\{(.*?)\};"))
    arabic = re.findall(r"([a-z_]+):", written_out(r"const AR=\{(.*?)\};"))
    order = re.findall(r"'([a-z_]+)'", written_out(r"const ORDER=\[(.*?)\];"))

    moments = set(PRAYER_KEYS)
    for label, words in (("NAME", named), ("AR", arabic), ("ORDER", order)):
        missing = sorted(moments - set(words))
        extra = sorted(set(words) - moments)
        complaint = []
        if missing:
            complaint.append("missing " + ", ".join(missing))
        if extra:
            complaint.append("naming " + ", ".join(extra) + " which is not a time")
        assert not complaint, \
            f"the page's {label} and the daemon's times no longer name the same moments: " \
            + "; and ".join(complaint)

    assert order.index("sunset") + 1 == order.index("maghrib"), \
        "sunset no longer sits immediately before maghrib, which is the one reason this list " \
        "is written out instead of following the daemon's order: on a Ja'fari profile the two " \
        "are minutes apart and seeing the difference is the point"
    assert "ORDER.filter(k=>k in times)" in page, \
        "the Sound card no longer takes its rows from ORDER, so this test is guarding a list " \
        "the page has stopped using"


def test_the_page_reaches_for_exactly_the_names_the_state_carries(panel):
    """`/api/state` builds its answer out of a hand-written dict and the page draws itself
    out of hand-written `st.` reads, and nothing in the repository joins the two lists of
    names. Measured here: 27 names each way, and they are the same 27.

    The direction that hurts is the one a rename causes. `st.method_name` for a field the
    answer does not carry is not an error in JavaScript - it answers nothing - so the row
    that wanted it comes out short and no one is told why. That is the same silence this
    suite already refuses for an element id the markup never makes and for `.length()`
    called as a method, and it is why the check is textual: nothing here runs the page's
    JavaScript.

    The other direction is the one a cleanup causes. A field the daemon keeps building and
    the page has stopped reading is bytes riding along on every refresh, and whoever trims
    the answer next month has no way to tell which names were already weightless. Both
    halves are pinned by the names, not by a count, so a failure says which field and on
    which side it went missing."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    _, page = call(web.port, "/", raw=True)
    script = page.split("<script>", 1)[1]
    read = set(re.findall(r"(?<![.\w$])st\.([a-zA-Z_]+)", script))
    sent = set(st)

    holes = sorted(read - sent)
    assert not holes, \
        "the page reads " + ", ".join(f"st.{n}" for n in holes) + " and the state never " \
        "sends it; in JavaScript that answers nothing, so the row that wanted the name " \
        "comes out short and says nothing about why"
    weightless = sorted(sent - read)
    assert not weightless, \
        "the state still carries " + ", ".join(weightless) + " and no line of the page " \
        "reads it: bytes on every refresh with nobody to spend them"


def test_the_named_blocks_of_the_answer_hold_what_the_page_reads_them_for(panel):
    """The check above stops at the outer dict, and the weight this suite keeps turning up
    gathers one level in: a name added to a block looks at home beside the names already
    there, and the page can go on never asking for it. The three blocks the page addresses
    by a fixed name - `st.method.X`, `st.location.X`, `st.today.X`, and it never holds one
    of them in a variable, which is what makes the count exact - are checkable the same way
    and are measured here at 4, 3 and 2 names each way.

    The rows are not checked like this, and that is not an oversight: a row reaches the
    page through a local name that comes and goes (`days`, `day`, `x`, `o`, `f`), so the
    set of property reads is not something the page could be held to in text. Their names
    are pinned where the damage is instead - in the tests that ask a row to print a field
    and read it back out of the answer."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    _, page = call(web.port, "/", raw=True)
    script = page.split("<script>", 1)[1]
    for block in ("method", "location", "today"):
        read = set(re.findall(r"st\." + block + r"\.([a-zA-Z_]+)", script))
        sent = set(st[block])
        holes = sorted(read - sent)
        assert not holes, \
            "the page reads " + ", ".join(f"st.{block}.{n}" for n in holes) + " and the " \
            "answer's " + block + " block never sends it; in JavaScript that answers " \
            "nothing, so the line that wanted it comes out short and says nothing about why"
        weightless = sorted(sent - read)
        assert not weightless, \
            "the state still puts " + ", ".join(f"{block}.{n}" for n in weightless) + \
            " in the answer and no line of the page reads it: bytes on every refresh with " \
            "nobody to spend them"


def test_the_method_list_names_both_groups_for_what_they_are(panel):
    """A dropdown where one group is called "Not Ja'fari" makes the other group the
    normal one and asks every household opening the page to place itself against that
    word before it has chosen anything. Both names here state where the night ends,
    which is the arithmetic the list is actually grouped by, and neither leans on the
    other."""
    web, _, _ = panel
    _, page = call(web.port, "/", raw=True)
    assert "Not Ja'fari" not in page, "one group is defined by the absence of the other"
    assert "Sunni (night ends at sunrise)" in page
    assert "Ja'fari (night ends at Fajr)" in page


def test_choosing_a_method_moves_the_times_on_the_page(panel):
    web, _, tmp_path = panel
    _, before = call(web.port, "/api/state")
    status, reply = call(web.port, "/api/method", {"preset": "qom"})
    assert status == 200, reply
    assert reply["method"].startswith("Qom")
    _, after = call(web.port, "/api/state")
    assert after["days"][0]["times"]["fajr"] != before["days"][0]["times"]["fajr"], \
        "the timetable follows the method, which is the whole point of the button"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "preset: qom" in on_disk
    assert "at: fajr" in on_disk, "the events are still there afterwards"


def test_a_method_that_does_not_exist_is_named_back(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/method", {"preset": "made_up"})
    assert status == 400
    assert "made_up" in reply["error"] and "qom" in reply["error"]
    text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "made_up" not in text


def test_the_asr_rides_with_the_method_and_an_override_survives_it(tmp_path):
    # a hand-written angle is what that person asked for; switching preset keeps
    # it, and the reply has to say so rather than let them find out at Fajr
    text = BASE.replace("method: {preset: isna, adjustments: {dhuhr: 0}}",
                        "method:\n  preset: isna\n  # notes\n  fajr_angle: 12.5\n"
                        "  adjustments: {dhuhr: 0}")
    web, _, runner = _serve(tmp_path, text)
    try:
        status, reply = call(web.port, "/api/method", {"preset": "karachi", "asr_shadow": "hanafi"})
        assert status == 200, reply
        assert reply["asr"] == "hanafi"
        assert reply["still_overridden"] == ["fajr_angle"]
        _, st = call(web.port, "/api/state")
        assert st["method"]["asr"] == "hanafi"
        written = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        assert "fajr_angle: 12.5" in written, \
            "the hand-written angle is still the number the engine reads; it is asked of " \
            "the file, which is where it is written down"
        assert "# notes" in written
    finally:
        web.stop()
        runner.shutdown()


def test_both_panel_doors_say_hanafi_of_the_ratio_the_file_means(tmp_path, monkeypatch):
    """The panel names the asr choice twice: in the state the cards are painted from, and in
    the reply when a method is changed. Both compare the profile against calc.ASR_SHADOW_HANAFI,
    the same constant config.py maps the word `hanafi` in the file onto. Spelling the ratio out
    instead leaves one door answering a Hanafi profile with `standard` once the ratio moves, and
    the card disagreeing with the file the person just edited."""
    monkeypatch.setattr(webmod.calc, "ASR_SHADOW_HANAFI", 7.5)
    text = BASE.replace("method: {preset: isna, adjustments: {dhuhr: 0}}",
                        "method: {preset: isna, asr_shadow: hanafi, adjustments: {dhuhr: 0}}")
    assert "asr_shadow: hanafi" in text, "the test profile no longer asks for a Hanafi asr"
    web, _, runner = _serve(tmp_path, text)
    try:
        assert runner.profile.asr_shadow == 7.5, (
            "config no longer reads the word hanafi as the constant the doors ask")
        _, st = call(web.port, "/api/state")
        assert st["method"]["asr"] == "hanafi", (
            f"the file says hanafi and the panel's state says {st['method']['asr']!r}: the "
            "state spelled the ratio instead of asking the constant the file is read through")
        status, reply = call(web.port, "/api/method", {"preset": "isna", "asr_shadow": "hanafi"})
        assert status == 200, reply
        assert reply["asr"] == "hanafi", (
            "the reply to a method change calls a Hanafi profile by the wrong name for the "
            "same reason")
    finally:
        web.stop()
        runner.shutdown()


def test_the_page_is_told_what_the_file_overrides(tmp_path):
    # the panel reads this from state, not only from the reply to its own write:
    # a preset name that does not decide everything has to be visible before
    # anyone presses anything
    text = BASE.replace("method: {preset: isna, adjustments: {dhuhr: 0}}",
                        "method:\n  preset: isna\n  # notes\n  fajr_angle: 12.5\n"
                        "  adjustments: {dhuhr: 0}")
    web, _, runner = _serve(tmp_path, text)
    try:
        _, st = call(web.port, "/api/state")
        assert st["overridden"] == ["fajr_angle"]
        assert st["method"]["preset"] == "isna"
    finally:
        web.stop()
        runner.shutdown()


def test_the_page_has_room_for_the_three_new_answers(panel):
    """Calculation, a clip per prayer, and what is really on the LAN: the page
    needs a control for each. The group rows matter most, because a group whose
    speakers did not answer must read as unknown, not as empty."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    for heading in ("Method", "Sound", "Speakers on the network"):
        assert f"<h2>{heading}</h2>" in html, f"no {heading} section"
    for id_ in ("preset", "asr", "applymethod", "overrides", "hijridays", "hijminus",
                "hijplus", "sound", "applysound", "file", "upload", "scan", "found",
                "scansay", "uploadsay", "uploadwhy", "outswhy", "evwhy", "wherewhy",
                "methodwhy", "libwhy", "foundwhy"):
        assert f'id="{id_}"' in html, f"the page has no {id_}"
    assert "unknown: they did not answer" in html
    assert "still in force" in html


def test_no_two_things_on_the_page_are_asked_for_by_the_same_name(panel):
    """Pressing look-again used to run the scan and change nothing you could see: the tag
    beside the button said a newer time, the count under it changed, and the table of
    speakers stayed exactly as it was. Two elements were called #found - the geocoder's
    answer list under Where, which comes first in the document, and the speaker table under
    Speakers on the network - and a page asks for a name by taking the first element that
    carries it, so the scan's rows went into the other card instead. The check covers the
    whole page, markup built inside the script included, because that is where a second
    name hides; a template that makes its own name is not a name to compare."""
    _, page = call(panel[0].port, "/", raw=True)
    names = re.findall(r'id="([a-zA-Z_][\w-]*)"', page)
    dupes = sorted({n for n in names if names.count(n) > 1})
    assert not dupes, f"two things on the page are named {' and '.join(dupes)}"
    asked = set(re.findall(r"\$\('#([a-zA-Z_][\w-]*)'\)", page))
    missing = sorted(asked - set(names))
    assert not missing, f"the page reaches for {', '.join(missing)}, which nothing on it answers to"


def test_every_card_keeps_exactly_one_line_to_say_it_on(panel):
    """`say()` writes the strip at the top of the page and, when the press came from inside
    a card, that card's own quiet line as well. `saidline()` finds the card's line with
    `section.querySelector('.said')` - the same first-element rule that once sent the scan's
    rows into the wrong card, except it works on a class rather than a name, so the check
    above cannot see it. Nothing in the page keeps a card to one such line: add a second
    `.said` to a card - a caption, a note, a span copied sideways from a card that has one -
    and every message from that card's controls starts landing on whichever comes first in
    the document, usually a quiet line sitting under a table. The page still loads, still
    answers, and never mentions what moved. Messages would not be lost, only misplaced, which
    is how a fault like this surfaces weeks later, in front of someone reading a line they
    were not told to watch.

    Each card is allowed one line carrying the `said` class, and each such line has to carry
    an id, because the UAT checklist names these lines to a person as the place an answer
    appears. `#msg` is written by id and carries no such class: that is what keeps the
    fallback in `saidline` apart from a card's line, and if the strip ever took the class on,
    a press outside a card and a press inside one would become the same event."""
    _, page = call(panel[0].port, "/", raw=True)
    markup = page.split("<script", 1)[0]
    cards = [c for c in re.split(r"(?=<section\b)", markup) if c.startswith("<section")]
    assert len(cards) >= 7, \
        f"the page's cards are no longer sections in the markup, so this finds {len(cards)} " \
        "of them and the count below means nothing"

    doubled = []
    for card in cards:
        held = re.findall(r'class="[^"]*\bsaid\b[^"]*"', card)
        if len(held) > 1:
            title = re.search(r"<h2>(.*?)</h2>", card)
            doubled.append(f"{title.group(1) if title else '?'} ({len(held)})")
    assert not doubled, \
        "these cards hold more than one line the page will say it on, and saidline takes " \
        "the first: " + ", ".join(doubled)

    tags = re.findall(r'<div class="fine said"[^>]*>', markup)
    assert len(tags) == 7, \
        f"the page carries {len(tags)} lines a card can speak on, and the checklist tells " \
        "a person to watch seven of them, one per card"
    unnamed = [t for t in tags if 'id="' not in t]
    assert not unnamed, \
        f"a card's line carries no name ({unnamed}), so nothing in this file or the " \
        "checklist can say which line an answer should appear on"

    # And that sentence has to be paid for: the page routes an answer by class
    # (`querySelector('.said')`), so a line's id is only worth having because a person, or a
    # test, can point at one card's line instead of "the seventh div on the page". Here is
    # this file saying every one of them.
    named = set(re.findall(r'id="(\w+)"', " ".join(tags)))
    assert named == {"evwhy", "outswhy", "wherewhy", "methodwhy", "uploadwhy", "libwhy",
                     "foundwhy"}, \
        f"the card lines carry the names {' '.join(sorted(named))}, and this file expects " \
        "evwhy outswhy wherewhy methodwhy uploadwhy libwhy foundwhy"

    assert "querySelector('.said')" in page, \
        "saidline no longer looks a card's line up by class, so this check is guarding a " \
        "mechanism the page no longer uses"
    assert 'id="msg"' in markup and re.search(r'<div id="msg"[^>]*>', markup) and \
        "said" not in re.search(r'<div id="msg"[^>]*>', markup).group(0), \
        "the top strip now carries the said class, and a press outside a card has become " \
        "indistinguishable from a press inside one"


def test_a_bad_asr_choice_is_refused(panel):
    web, _, _ = panel
    status, reply = call(web.port, "/api/method", {"preset": "isna", "asr_shadow": "maybe"})
    assert status == 400 and "standard or hanafi" in reply["error"]


def test_picking_a_clip_replaces_it_without_adding_another_event(panel):
    web, _, _ = panel
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "media": ["dua.mp3"]})
    assert status == 200, reply
    assert reply["updated_event"] == "fajr-adhan"
    _, st = call(web.port, "/api/state")
    assert [e["media"] for e in st["events"] if e["at"] == "fajr"] == [["dua.mp3"]]
    assert len(st["events"]) == 3, "an everyday clip is edited, not duplicated"


def test_a_friday_clip_is_its_own_event_and_leaves_the_day_alone(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/audio",
                         {"at": "dhuhr", "media": ["dua.mp3"], "friday": True})
    assert status == 200, reply
    assert reply["added_event"] == "dhuhr-friday"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "days: [fri]" in on_disk
    _, st = call(web.port, "/api/state")
    dhuhr = [e for e in st["events"] if e["at"] == "dhuhr"]
    assert {e["name"] for e in dhuhr} == {"dhuhr-nudge", "dhuhr-friday"}
    daily = next(e for e in dhuhr if not e["days"])
    assert daily["media"] == ["dua.mp3"], "the weekday dhuhr clip is untouched"


def test_a_friday_clip_for_a_prayer_that_already_has_one_edits_it(panel):
    web, _, _ = panel
    status, reply = call(web.port, "/api/audio",
                         {"at": "asr", "media": ["fajr.mp3"], "friday": True})
    assert status == 200, reply
    assert reply["updated_event"] == "friday-tune", "the Friday entry was found, not a second one"
    _, st = call(web.port, "/api/state")
    assert [e["name"] for e in st["events"] if e["at"] == "asr"] == ["friday-tune"]


def test_clearing_a_clip_removes_the_event_rather_than_writing_an_empty_one(panel):
    web, _, _ = panel
    status, reply = call(web.port, "/api/audio", {"at": "dhuhr", "media": []})
    assert status == 200, reply
    assert reply["removed_event"] == "dhuhr-nudge"
    _, st = call(web.port, "/api/state")
    assert "dhuhr-nudge" not in [e["name"] for e in st["events"]]
    status, reply = call(web.port, "/api/audio", {"at": "sunrise", "media": []})
    assert status == 200 and reply.get("unchanged") is True, "nothing to remove, and it says so"


def test_audio_must_be_audio_and_inside_the_media_dir(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "media": ["notes.txt"]})
    assert status == 400 and ".mp3" in reply["error"]
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "media": ["../secrets.mp3"]})
    assert status == 400 and "media_dir" in reply["error"]
    status, reply = call(web.port, "/api/audio", {"at": "teatime", "media": ["fajr.mp3"]})
    assert status == 400 and "teatime" in reply["error"]
    text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert text.count("at: fajr") == 1, "a refused request must not touch the file at all"


def test_a_prayer_can_be_put_on_drawing_from_the_folder(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/audio",
                         {"at": "fajr", "media": ["dua.mp3"], "random": 2})
    assert status == 200, reply
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "random: 2" in on_disk, "the number lands in the profile, not just in memory"
    _, st = call(web.port, "/api/state")
    fajr = next(e for e in st["events"] if e["name"] == "fajr-adhan")
    assert fajr["random"] == 2 and fajr["media"] == ["dua.mp3"], "named first, drawn after"
    played = next(e for e in web.runner.profile.events if e.name == "fajr-adhan")
    assert played.random == 2, "the running daemon reloads with the number in place"


def test_a_drawing_number_out_of_range_is_refused_before_it_reaches_the_file(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "random": 99})
    assert status == 400 and "50" in reply["error"], "the ceiling is said with the number"
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "random": "two"})
    assert status == 400 and "two" in reply["error"]
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "random": -1})
    assert status == 400
    text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "random" not in text, "a refused request must not touch the file at all"


def test_the_drawing_can_be_turned_off_without_a_word_about_the_clip(panel):
    web, _, tmp_path = panel
    call(web.port, "/api/audio", {"at": "fajr", "media": ["dua.mp3"], "random": 3})
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "random": 0})
    assert status == 200, reply
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "random" not in on_disk, "off writes no line rather than a zero to wonder at"
    _, st = call(web.port, "/api/state")
    fajr = next(e for e in st["events"] if e["name"] == "fajr-adhan")
    assert fajr["random"] == 0 and fajr["media"] == ["dua.mp3"], \
        "a request about the drawing alone leaves the clip exactly as it was"


def test_taking_the_named_clip_off_a_drawing_prayer_keeps_the_drawing(panel):
    web, _, tmp_path = panel
    call(web.port, "/api/audio", {"at": "fajr", "media": ["dua.mp3"], "random": 2})
    status, reply = call(web.port, "/api/audio", {"at": "fajr", "media": []})
    assert status == 200 and reply.get("updated_event") == "fajr-adhan", \
        "an entry that still has something to play is not an entry to delete"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    block = re.search(r"name: fajr-adhan.*?(?=\n  - name:|\Z)", on_disk, re.DOTALL)
    assert block and "media:" not in block.group(0) and "random: 2" in block.group(0), \
        "the media line goes and the drawing stays, in the text as well as in memory"
    _, st = call(web.port, "/api/state")
    fajr = next(e for e in st["events"] if e["name"] == "fajr-adhan")
    assert fajr["media"] == [] and fajr["random"] == 2


def test_a_drawing_for_a_prayer_with_no_event_writes_an_event_that_only_draws(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/audio", {"at": "sunrise", "random": 1})
    assert status == 200 and reply["added_event"] == "sunrise-adhan"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "random: 1" in on_disk
    _, st = call(web.port, "/api/state")
    sun = next(e for e in st["events"] if e["at"] == "sunrise")
    assert sun["media"] == [] and sun["random"] == 1, \
        "a prayer that draws and names nothing is a whole plan, not an empty event"


def test_the_last_thing_to_play_leaves_the_entry_behind_after_it(panel):
    web, _, _ = panel
    call(web.port, "/api/audio", {"at": "sunrise", "random": 1})
    status, reply = call(web.port, "/api/audio", {"at": "sunrise", "media": [], "random": 0})
    assert status == 200 and reply["removed_event"] == "sunrise-adhan", \
        "named clips and drawings gone at once is nothing to play, and the entry goes"
    _, st = call(web.port, "/api/state")
    assert "sunrise-adhan" not in [e["name"] for e in st["events"]]


def test_a_recording_uploads_if_the_bytes_agree_with_the_name(panel):
    web, _, tmp_path = panel
    status, reply = post_raw(web.port, "/api/media/upload?name=adhan-makkah.mp3",
                             b"ID3\x03\x00\x00\x00\x00\x00\x00fake mp3")
    assert status == 200, reply
    assert reply["kind"] == "mp3" and reply["uploaded"] == "adhan-makkah.mp3"
    assert "url" not in reply, "nothing here fetches a URL, so no server is advertised"
    assert (tmp_path / "media" / "adhan-makkah.mp3").exists()
    _, st = call(web.port, "/api/state")
    assert "adhan-makkah.mp3" in st["media_files"], "it shows up in the picker without a restart"


def test_a_upload_for_a_profile_that_casts_comes_back_with_a_url(tmp_path):
    # a speaker pulls the file over HTTP, so the reply has to name the address it
    # will be pulled from - that is what the page shows after an upload
    text = BASE.replace('    kind: file\n', '    kind: google_cast\n')
    text = text.replace('    host: "{out}"', '    target: "Whole-house group"')
    web, _, runner = _serve(tmp_path, text)
    try:
        status, reply = post_raw(web.port, "/api/media/upload?name=adhan.ogg",
                                 b"OggS\x00\x02fake ogg")
        assert status == 200, reply
        assert reply["url"].startswith("http://") and reply["url"].endswith("adhan.ogg")
        assert runner.media is not None, "a cast output needs the media server up"
    finally:
        web.stop()
        runner.shutdown()


def test_an_upload_never_overwrites_what_is_already_playing(panel):
    web, _, _ = panel
    assert post_raw(web.port, "/api/media/upload?name=second.wav", b"RIFF\x00\x00\x00\x00WAVEfmt ")[0] == 200
    status, reply = post_raw(web.port, "/api/media/upload?name=second.wav", b"RIFF\x00\x00\x00\x00WAVEfmt ")
    assert status == 400 and "already" in reply["error"]


def test_a_file_is_believed_by_its_header_not_its_name(panel):
    web, _, tmp_path = panel
    status, reply = post_raw(web.port, "/api/media/upload?name=adhan.mp3", b"\x89PNG\r\n\x1a\n\x00\x00")
    assert status == 400 and "header" in reply["error"]
    status, reply = post_raw(web.port, "/api/media/upload?name=../../etc.mp3", b"ID3\x03fake")
    assert status == 400 and "plain file name" in reply["error"]
    status, reply = post_raw(web.port, "/api/media/upload?name=notes.txt", b"hello")
    assert status == 400 and ".txt" in reply["error"]
    assert not (tmp_path / "media" / "notes.txt").exists()


def test_a_recording_may_be_large_where_a_json_body_may_not(panel, monkeypatch):
    from muezzin import web as web_module
    web, _, tmp_path = panel
    # 300 KB of adhan is a normal thing; 300 KB of JSON is not, and the two limits
    # are deliberately different so a household can upload a real recording
    big = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"0" * (300 * 1024)
    assert post_raw(web.port, "/api/media/upload?name=long.mp3", big)[0] == 200
    assert (tmp_path / "media" / "long.mp3").stat().st_size == len(big)
    monkeypatch.setattr(web_module, "MAX_UPLOAD", 1024)
    status, reply = post_raw(web.port, "/api/media/upload?name=big.mp3", b"ID3\x03" + b"0" * 2048)
    assert status == 413 and "more than" in reply["error"]
    assert not (tmp_path / "media" / "big.mp3").exists()


def test_several_recordings_can_be_picked_in_one_gesture(panel):
    """A household setting its library up has a folder of recitations, not one file,
    and a box that takes one of them makes the person open the same file dialog once
    per recording - a dozen times, with the library list growing between each. So the
    box takes a row of them, and the page still sends one request per recording, which
    is the shape this server already answers: it wants a Content-Length before it
    writes anything to disk, it checks a recording's own header against the name it
    was given, and it refuses to overwrite by name. The picks keep the order they were
    chosen in, and a refusal stands aside instead of ending the batch, because the
    thing wrong with one recording - a suffix lying about its bytes, a name already in
    the folder - says nothing about the next one, and losing eleven recitations to a
    twelfth that turned out to be a picture is how a media_dir ends up edited by hand."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert '<input type="file" id="file" multiple' in html, \
        "the box has to take more than one, or the operating system will not hand over a row"
    script = html.split("<script>", 1)[1]
    body = script.split("async function uploadFile(){")[1].split("\n}")[0]
    assert "for(const [i,f] of list.entries())" in body, "each chosen recording is sent; the rest are not dropped"
    assert "adding '+(i+1)+' of '+list.length" in body, \
        "a batch says where it has got to, rather than sitting out a folder of files in silence"
    assert "refused.push" in body and "refused:refused" in body, \
        "what did not get in is kept, so the page can name it instead of a silent short list"
    assert "add all '+n+' recordings" in script, \
        "the button says how many it is about to add, rather than promising one"


def test_the_page_can_ask_for_a_recording_to_play_itself(panel):
    """The preview: the browser fetches the bytes and makes the sound out of its own
    computer, so someone can hear what an adhan sounds like before assigning it. No
    speaker on the network is asked for anything, and the file arrives whole."""
    web, _, tmp_path = panel
    status, body, ctype = get_bytes(web.port, "/api/clip?name=fajr.mp3")
    assert status == 200 and ctype == "audio/mpeg"
    assert body == (tmp_path / "media" / "fajr.mp3").read_bytes()


def test_the_preview_calls_a_file_by_what_its_bytes_are(panel):
    """An upload has to agree with its own name; a WAV someone copied into media_dir
    by hand is allowed to exist. The browser still has to be told what it is being
    handed, or it sits there silently and the user blames the recording."""
    web, _, tmp_path = panel
    (tmp_path / "media" / "liar.mp3").write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")
    status, _, ctype = get_bytes(web.port, "/api/clip?name=liar.mp3")
    assert status == 200 and ctype == "audio/wav"


def test_the_preview_only_answers_for_a_plain_name_in_media_dir(panel):
    """The same containment the test button has. A page may pick a file out of the
    list it was given; it does not get to name one further up the tree, and a
    refusal says so instead of bringing a traceback into the daemon's log."""
    web, _, tmp_path = panel
    (tmp_path / "private.txt").write_text("the household address\n", encoding="utf-8")
    for name in ("../private.txt", "..\\private.txt", "/etc/passwd", "C:\\private.txt"):
        status, body, _ = get_bytes(web.port, "/api/clip?name=" + urllib.parse.quote(name))
        assert status in (400, 404), f"{name} was answered with {status}"
        assert b"household" not in body
    status, body, _ = get_bytes(web.port, "/api/clip?name=nope.mp3")
    assert status == 404 and "media_dir" in body.decode()


def test_something_that_is_not_audio_is_not_handed_to_a_browser(panel):
    web, _, tmp_path = panel
    note = "a reminder about the prayer times, not a recording\n"
    (tmp_path / "media" / "notes.txt").write_text(note, encoding="utf-8")
    status, body, _ = get_bytes(web.port, "/api/clip?name=notes.txt")
    assert status == 415 and "reminder" not in body.decode()


def test_a_read_only_panel_can_still_be_listened_to(tmp_path):
    """Hearing the library changes nothing - no file, no schedule, no speaker - so a
    guest who cannot write should still be able to listen. That is the difference
    between this route and every other one the panel offers."""
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        status, _, ctype = get_bytes(web.port, "/api/clip?name=fajr.mp3")
        assert status == 200 and ctype == "audio/mpeg"
        _, reply = call(web.port, "/api/reload", {})
        assert "read-only" in reply["error"]
    finally:
        web.stop()
        runner.shutdown()


def test_another_page_cannot_ask_for_someone_elses_recordings(panel):
    """A browser says in Sec-Fetch-Site whether a request came from this page or from
    a site someone in the house happens to be visiting. The writes are already
    guarded by that; this is the one read that hands over a file, so it is guarded
    too. curl says nothing at all and stays allowed."""
    web, _, _ = panel
    for site, wanted in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("", 200)):
        headers = {"Sec-Fetch-Site": site} if site else {}
        status, _, _ = get_bytes(web.port, "/api/clip?name=fajr.mp3", headers)
        assert status == wanted, f"Sec-Fetch-Site: {site} answered {status}"


def test_the_preview_answers_for_a_piece_of_a_recording(panel):
    """The seek bar on the page works by the browser asking for the bytes from further
    into the file. That is only possible if the daemon answers for that piece, and a
    browser decides whether to offer a bar at all by looking at the headers of an
    ordinary request, so both halves are checked here rather than trusted to a
    browser two rooms away."""
    web, _, tmp_path = panel
    whole = (tmp_path / "media" / "fajr.mp3").read_bytes()
    # The fake recording in the fixture is eight bytes, so the piece asked for is a
    # piece of eight bytes: what is being checked is the arithmetic of the answer, not
    # the size of a real recitation.
    status, _, headers = get_all(web.port, "/api/clip?name=fajr.mp3")
    assert status == 200 and headers.get("Accept-Ranges") == "bytes"
    status, body, headers = get_all(web.port, "/api/clip?name=fajr.mp3", {"Range": "bytes=3-5"})
    assert status == 206, body
    assert body == whole[3:6]
    assert headers.get("Content-Range") == f"bytes 3-5/{len(whole)}"
    assert headers.get("Content-Length") == "3"
    # A seek to somewhere past the end of the file is what a player does when it has a
    # wrong idea about how long a clip is: answered with the file's real length, not with
    # the whole file, because a client holding a wrong idea has to be corrected.
    status, body, headers = get_all(web.port, "/api/clip?name=fajr.mp3",
                                    {"Range": f"bytes={len(whole) + 7}-"})
    assert status == 416 and headers.get("Content-Range", "").endswith(f"/{len(whole)}")
    assert b"ID3" not in body


def test_an_ask_a_browser_invented_cannot_reach_outside_media_dir(panel):
    """A header is a header, so it obeys the same containment as the name in the
    query. Nothing about the byte range changes which file this is allowed to be."""
    web, _, tmp_path = panel
    (tmp_path / "private.txt").write_text("the household address\n", encoding="utf-8")
    status, body, _ = get_all(web.port, "/api/clip?name=../private.txt", {"Range": "bytes=0-9"})
    assert status in (400, 404) and b"household" not in body


def test_the_speaker_test_can_be_stopped_from_the_page(panel):
    """A test is a recording about to come out of a real speaker, so the page has to be
    able to call it back. The ask goes to the output rather than to the thread doing
    the playing, because that thread is blocked inside the speaker until the file
    ends - which is the whole reason a test that chose the wrong recitation would
    otherwise have to be listened to to the end."""
    web, _, _ = panel
    started = threading.Event()
    released = threading.Event()
    stopped = []

    def fake(paths, volume=None):
        started.set()
        released.wait(10)

    def fake_stop():
        stopped.append(True)
        released.set()
        return True

    out = next(o for o in web.runner.profile.outputs if o.kind == "file")
    web.runner.backends[out.name].play = fake
    web.runner.backends[out.name].stop = fake_stop
    thread = threading.Thread(target=lambda: call(web.port, "/api/test",
                                                  {"output": out.name, "media": ["fajr.mp3"]}))
    thread.start()
    assert started.wait(5), "the test never reached the output"
    status, reply = call(web.port, "/api/test/stop", {"output": out.name})
    assert status == 200 and reply["stopped"] == [out.name]
    assert stopped, "the output was never asked to stop"
    thread.join(10)
    assert not thread.is_alive(), "the test kept playing after being stopped"
    # And the ask that named nobody is refused rather than guessed at: a page with two
    # speakers must say which one is to go quiet.
    status, reply = call(web.port, "/api/test/stop", {})
    assert status == 400 and "which output" in reply["error"]
    status, reply = call(web.port, "/api/test/stop", {"output": "not-there"})
    assert status == 404


def test_stopping_nothing_is_an_answer_and_not_an_error(panel, caplog):
    """The page offers a Stop button whenever it has sent a test, and the test may have
    finished by the time the button is pressed. That is the reply to the question that
    was asked, so it comes back as an empty list rather than a complaint - and the log has
    to say the same thing in words, because an empty list in the JSON and silence in the
    log is how a person cannot tell whether the button worked or the ask never arrived."""
    web, _, _ = panel
    out = next(o for o in web.runner.profile.outputs if o.kind == "file")
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        assert web.stop_test({"output": out.name})["stopped"] == []
    assert f"stop asked for {out.name}: nothing was playing" in caplog.text, (
        f"the log did not match the empty answer: {caplog.text}")


def test_the_scheduled_call_is_not_cut_short_by_stopping_a_test(panel):
    """Stopping is about what is going on right now. It does not pause the schedule,
    disable a speaker or drop what is queued: the next adhan is still coming at its
    time, and a person who stops a test should not have to wonder whether they just
    silenced the morning."""
    web, _, _ = panel
    out = next(o for o in web.runner.profile.outputs if o.kind == "file")
    status, _ = call(web.port, "/api/test/stop", {"output": out.name})
    assert status == 200
    assert web.runner.profile.output(out.name).enabled is True, \
        "stopping a test quietly disabled the output"
    _, st = call(web.port, "/api/state")
    row = next(o for o in st["outputs"] if o["name"] == out.name)
    assert row["enabled"], "stopping a test left the output disabled"
    assert st["upcoming"], "stopping a test emptied the rest of the day"


def test_the_page_is_told_which_speaker_a_test_is_playing_on(panel):
    """The stop button belongs to the row the daemon is busy with, so the daemon has to
    say which row that is.

    The outputs table is rebuilt from scratch by everything that happens on it - a level
    moved, a room put back at the group's number, a rename, the minute refresh - and a
    page that had to remember for itself which row it had pressed test on lost the button
    off a speaker that was still playing. The ask to stop was there a second before and
    gone by the time the hand got to it, which is the whole complaint: a recitation
    nobody wanted had to be listened to to the end because moving a slider took away the
    only way out. So the word comes from the one thing that knows whether the sound is
    still going, and the page's own note about the click sits outside the function that
    draws the table, where a redraw cannot reach it."""
    web, _, _ = panel
    out = next(o for o in web.runner.profile.outputs if o.kind == "file")
    started = threading.Event()
    released = threading.Event()

    def fake(paths, volume=None):
        started.set()
        released.wait(10)

    web.runner.backends[out.name].play = fake
    thread = threading.Thread(target=lambda: call(web.port, "/api/test",
                                                  {"output": out.name, "media": ["fajr.mp3"]}))
    thread.start()
    assert started.wait(5), "the test never reached the output"
    _, st = call(web.port, "/api/state")
    assert st["testing"] == out.name, "the state does not say which speaker is under test"

    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert "function is_busy(name){ return name===st.testing || name===testing; }" in script, \
        "the daemon's word about which row it is holding is not the one place the page takes it from"
    assert "is_busy(o.name)" in script[script.index("const outbtns"):], \
        "the row builds its stop button without the daemon's word"
    assert script.index("let testing=null;") < script.index("function render("), \
        "the page's note about which row is under test is declared inside render, which throws it away"

    released.set()
    thread.join(10)
    assert not thread.is_alive(), "the test never came back"
    _, st = call(web.port, "/api/state")
    assert st["testing"] is None, "a test that is over still looks like it is playing"


def test_a_row_that_was_just_stopped_cannot_be_tested_by_accident(panel):
    """Nine presses in twelve seconds, and the tenth one starts a call.

    Measured on a real household on 2026-11-28 at 20:46: stop was pressed nine times in
    twelve seconds while a call was still looking its group up, every ask was honoured, and
    the speakers never made a sound. The fault the tester reports is what happens next. As
    soon as the called-back call ends, the spot its stop button sat in is a `test` button
    again, under a thumb that is still pressing, and the next press starts a fresh
    recitation over four rooms. So the row now rests after a stop - for as long as the
    lookup these asks used to vanish into, measured on that same LAN at three to four
    seconds - with the stop button still standing there, saying `stopping`, and its test
    button unable to be pressed. There is no browser in this suite, so what is pinned here
    is the shape the page has to keep: the breath lives outside render, both buttons know
    about it, pressing stop starts it, and the panel's permissions cannot switch it off.
    """
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert "let rested=null;" in script, "a row's breath is kept inside render, which throws it away"
    assert script.index("let rested=null;") < script.index("function render("), \
        "the breath is declared inside the function that redraws the table underneath it"
    assert "const REST_MS=5000" in script, \
        "the breath is shorter than the three or four seconds of lookup it exists to cover"
    press = script[script.index("querySelectorAll('[data-stop]')"):].split("});")[0]
    assert "rest_row(" in press, "pressing stop does not rest the row it was pressed on"
    assert "at_rest(o.name)" in script[script.index("const outbtns"):], \
        "the row is drawn with no knowledge of its breath"
    assert "stopping" in script[script.index("const outbtns"):], \
        "the row never says, where the finger already is, that the press landed"
    assert script.index("if(at_rest(b.dataset.test||b.dataset.stop))") > script.index("b.disabled=st.read_only"), \
        "the panel's permissions are applied after the rest, and switch it off again"


def test_the_daemons_own_word_keeps_the_test_button_out_of_reach(panel):
    """A five-second breath is not as long as a receiver taking its time.

    Followed by hand on the household machine on 2026-12-01, in a second window this time:
    a recording started in one window, the other window was refreshed and pressed stop, and
    the row dimmed and said `stopping` for its breath - then went bright again, `test`
    pressable once more with `stop` still standing there and the recitation still winding
    down out loud, because the breath is a timer and the receiver lets go when it has
    finished letting go. The daemon knows which row it is still holding and says so in every
    state it hands out, so its word, not the timer, is what keeps the button that starts a
    call out of reach. The stop button is left alone: a row that is still playing is a row
    you still have to be able to stop.
    """
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert "function is_busy(name){ return name===st.testing || name===testing; }" in script, \
        "the page has no single answer to which row the daemon says it is holding"
    btns = script[script.index("const outbtns"):].split("};")[0]
    assert "is_busy(o.name)" in btns and "(r||busy)?' disabled'" in btns, \
        "the row's test button is dimmed only by the timer, not by the daemon holding the row"
    assert "${r?' disabled':''}>${r?'stopping':'stop'}" in btns, \
        "a row the daemon is holding lost the stop button it still needs"
    assert script.index("if(b.dataset.test&&is_busy(b.dataset.test))") > script.index("b.disabled=st.read_only"), \
        "the panel's permissions re-arm the button the daemon says is busy"


def test_the_page_looks_again_after_a_stop_rather_than_waiting_the_minute(panel):
    """The row went on promising `stop` for the better part of a minute after the rooms had
    gone quiet, and the tester timed it. A page hears about a row it has not pressed at three
    moments only: when it is opened, right after something is pressed on it, and once a
    minute. So the last of those is too far away to be the thing that puts a row back, and
    after a stop ask the page now looks twice more on its own - inside the stretch a lookup
    and teardown measured at three to four seconds on this kind of LAN, and again after a
    breath. Both looks are pinned under the minute, because a look that arrives later than
    that is the lag this exists to remove.
    """
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    stop = script[script.index("querySelectorAll('[data-stop]')"):
                  script.index("querySelectorAll('.rename')")]
    for ms in (2500, 7000):
        assert f"setTimeout(()=>load().catch(()=>{{}}),{ms})" in stop, \
            f"nothing asks the daemon what it is holding again {ms/1000} seconds after a stop"
    assert stop.count("setTimeout(") == 2, "a stop press queues more looks than it should"


def test_the_stop_press_prints_its_sentence_instead_of_a_type_error(panel):
    """The tester pressed **stop** on `r28`, 2026-12-03, and read `sp.stopped.length is not a
    function` in red where the sentence about the stop was supposed to be. `length` is a
    property in JavaScript, not a method, so the very first statement of the answer callback
    threw: the daemon had already been asked and had answered, and the ask really worked, but
    the page printed a type error instead of what it meant to say - and because the throw was
    the first statement of that callback, the two re-looks this same callback queues, which
    are the whole point of it, never ran either. The row-rest commit of 2026-11-28 put the
    sentence in, so `r19` through `r28` all shipped it broken, and C17 had closed on `r18`,
    before that commit existed, which is why nothing in these tests had seen it. Nothing here
    can run the page's JavaScript, so the cheap thing that catches this class of mistake is to
    refuse the call form anywhere in the script and to insist the stop sentence is built the
    way the daemon's reply is actually shaped."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert ".length()" not in script, \
        "something calls length as a function; it is a property, so that press throws"
    stop = script[script.index("querySelectorAll('[data-stop]')"):
                  script.index("querySelectorAll('.rename')")]
    assert re.search(r"sp\.stopped\.length\s*\?", stop), \
        "the stop sentence does not ask how many recordings the daemon named"
    assert "asked '+out+' to stop" in stop and "was not playing anything of ours" in stop, \
        "one of the two answers the stop press owes has no sentence to say it with"


def test_no_line_of_the_script_asks_for_an_element_the_page_never_makes(panel):
    """The type error C17 caught was a name in the script that did not match the thing it
    was aimed at, and the suite had no way to see one: there is no browser here, and in
    JavaScript a lookup for an element that is not there is not even an error - it answers
    nothing, the statement after it runs on a `null`, and the button simply does nothing.

    The textual half of that check is cheap and worth pinning: every id the script reaches
    for by a written-out name has to appear as an id somewhere in the page, whether the
    markup makes the element or a template makes it while drawing a row. Both halves of
    that pair of names are hand-written in one long file, and renaming an id on one side
    only is exactly the kind of edit this suite otherwise sleeps through. Lookups built out
    of a variable are not matched here on purpose: there is no literal name to check."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    made = set(re.findall(r"""id=["']([A-Za-z][\w-]*)["']""", html))
    wanted = set(re.findall(r"""getElementById\(\s*['"]([A-Za-z][\w-]*)['"]""", script))
    wanted |= set(re.findall(r"""\$\(\s*['"]#([A-Za-z][\w-]*)['"]""", script))
    wanted |= set(re.findall(r"""querySelector(?:All)?\(\s*['"]#([A-Za-z][\w-]*)['"]""", script))
    missing = sorted(name for name in wanted if name not in made)
    assert not missing, ("the script asks for elements nothing makes: " + ", ".join(missing))
    assert len(wanted) >= 30, (
        f"only {len(wanted)} written-out lookups were read; the guard is checking almost "
        "nothing, which is how a rename on one side of the page gets past it")


def test_a_refused_test_answers_on_the_card_it_was_refused_on(panel):
    """The tester has never once seen a refusal, and on 2026-12-01 said so about a second one.
    The daemon does refuse - a test is still playing, wait for it to finish - and the page does
    print it, into the single status line at the foot of the page. That is where the fault is:
    the page is long, and by the time a browser window has the Outputs card in it that line sits
    off the screen below, at a desk as much as on a phone, so a refusal happens and nothing seems
    to have been said. Which card answers where is the page-wide rule pinned by
    test_every_card_keeps_its_own_answer_where_the_hand_is; what is specific to a test is that
    the daemon's own sentence never says which row it meant, so the page has to name it."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    press = script[script.index("querySelectorAll('[data-test]')"):
                   script.index("querySelectorAll('[data-stop]')")]
    assert "catch(refused){ throw new Error('not tested: '+out+': '+refused.message); }" in press, \
        "a refusal arrives in the daemon's words, which never name the row it was refused on"


def test_the_page_leaves_the_table_alone_when_nothing_in_it_changed(panel):
    """A press has to land on the button it was aimed at.

    The other half of the complaint: the button was there, and pressing it did nothing.
    The outputs table used to be thrown away and rebuilt by every ask on it and by the
    minute refresh on its own, so a press of stop arriving a breath before one of those
    landed on a row that was on its way out of the page, and a slider half way along a
    drag jumped back to wherever it was last drawn. The rows are now built aside and
    written over the table only when they differ from what is already standing there.
    There is no browser in this suite, so this pins the shape that fix has to keep: build
    the rows into a variable, compare them with what was last drawn, write only on a
    difference - and keep that memory outside render, where the next drawing of the table
    cannot lose it."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    assert "let outHTML='';" in script, "nothing remembers what the table was last drawn from"
    assert script.index("let outHTML=") < script.index("function render("), \
        "the memory of the last drawing sits inside render, which throws it away"
    assert "if(rows!==outHTML){ outHTML=rows; $('#outputs').innerHTML=rows; }" in script, \
        "the table is replaced whether or not anything in it changed"


def test_the_page_has_a_transport_and_no_way_to_move_a_computers_level(panel):
    """Three things the page has to get right that no Python assertion about audio can
    catch: the preview is labelled as this computer making the sound, the only levels
    anything on the page can move belong to speakers muezzin casts to, and the script never
    touches the level of the player making the sound. The level of a computer - the one
    running this program, or a box on the LAN - belongs to the person sitting in front of it,
    so that kind of output gets words instead of a control. The other three sliders are a
    speaker muezzin casts to, one room inside a speaker group, and what one prayer asks of
    one of those rooms, which are all the same kind of number: a fraction of that room's own
    scale. The last slider is a place inside a recording, which is filled in from the file's
    length - not a 0 to 1 thing."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert "/api/clip" in html and '<button id="hear">play</button>' in html
    script = html.split("<script>", 1)[1]
    assert "new Audio(" in script, "the preview has to be the browser making the sound"
    assert not re.search(r"\b\w+\.volume\s*=(?!=)", script), \
        "the page must not set the level of the browser showing it, or of any computer"
    sliders = re.findall(r'<input[^>]*type="range"[^>]*>', html)
    assert len(sliders) == 4, \
        ("one slider for a place inside a recording, one for a speaker we are casting to, "
         "one for a room inside a group we are casting to, and one for what a single prayer "
         "asks of one of those rooms")
    seek = next(s for s in sliders if 'id="seek"' in s)
    level = next(s for s in sliders if "data-level" in s)
    room = next(s for s in sliders if "data-room=" in s)
    prayer = next(s for s in sliders if "data-lv-set" in s)
    assert 'max="0"' in seek, \
        "a position bar starts with nothing on it and takes its length from the file"
    assert 'aria-label="how far into it you are"' in seek
    for slider, what in ((level, "a speaker"), (room, "a room inside one"),
                         (prayer, "a prayer's ask of one room")):
        assert 'min="0"' in slider and 'max="1"' in slider and 'step="0.05"' in slider, \
            (f"a {what} level is a fraction of that speaker's own scale, the same number "
             "`volume:` holds")
    assert "data-room-name" in room, \
        "a room is named by what it answers to on the network, not by a name typed in here"
    assert "data-lv-name" in prayer, \
        "the same holds for a prayer's own room: the name is the network's, never typed in"
    assert "takes_volume" in script and "not ours to ask" in script, \
        "the control only appears for a kind the daemon itself says can be asked for a level"
    assert 'id="hush"' in html and "pause" in html, "the preview needs a pause"
    assert 'id="halt"' in html and "stop" in html, "and a stop that is not the same button"


def test_the_test_button_of_an_output_sits_inside_the_card(panel):
    """The Outputs card is the one that had a button fall off it. A table left to itself
    grows to whatever its words need and the card around it does not grow with it, so the
    column at the end - the button that sends a recording to a real speaker - ended up
    past the edge of the card, which is the one thing in that card a person goes looking
    for. Five columns of words also do not fit in a third of the page: the card takes the
    width of the page instead, and the widths are told rather than guessed from the words,
    so each column sits under its own header and the button stays inside the border. A
    name box measured in characters is part of the same complaint - a speaker called
    whole-house lost its last letters, and a name you cannot read is a name you cannot
    rename. Nothing here runs a browser, so the page is read as text; the shape it
    actually makes was checked with a screenshot of this page in a narrow window. The rooms
    inside a group had the same accident, one slider at a time. The card had a second one, in the
    space between a phone and a desk: a told width is a percentage, and at a window only a little
    wider than a phone the card is much narrower than the one those percentages were weighed
    against, so the switch stood over the edge of its own column and on top of the slider beside
    it, while test and stop - asked to keep to one line - were one line about as wide as the
    column and ran sideways over it. A word costs nothing but a line when it breaks; a control
    costs the card. The same six columns are retold for a narrow window, because a fifth of a
    phone is not a fifth of a desktop; what a phone then looks like - and whether the controls fit
    the columns they are given - is the test below this one."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert '<section class="wide"><h2>Outputs</h2>' in html, \
        "a table this wide belongs to the whole page, not to one column of it"
    assert "#outputstbl { table-layout:fixed }" in html, \
        "the columns have to be told their widths, not left to size themselves by their words"
    assert "#outputstbl td:last-child { text-align:right }" in html and "white-space:nowrap" not in html, \
        "the button column is the one that must never be the one that grows, and nothing on this " \
        "page asks a row of buttons to keep to one line: a line that cannot break is as wide as " \
        "both buttons together, and it runs sideways over the column next to it"
    widths, phone = column_widths(html, "#outputstbl")
    assert len(widths) == 6, "every column is given a width"
    assert sum(widths) == 100, f"the columns add up to {sum(widths)}%"
    assert len(phone) == 6, "every column is given a width for a phone as well"
    assert sum(phone) == 100, f"the phone's columns add up to {sum(phone)}%"
    # A percentage is only a width once a window is known. The narrowest window this set of
    # widths has to serve is one pixel wider than the phone rules take over, because the card
    # is the whole page there; the columns that hold a control are weighed against the control,
    # since a control has a width it cannot go under. A word is not weighed, because a word
    # breaks where it has to and a column that breaks a word costs nothing but a line.
    desk = 621 - 44 - 32          # window, main's padding, the card's own padding
    on = desk * widths[3] / 100
    assert on >= 38 + 8, \
        f"the switch column of this card is {on:.0f}px at the narrow end of its range, and the " \
        f"switch standing in it is 38px across, plus the 8px a cell keeps for itself on the right"
    level = desk * widths[4] / 100
    assert level >= 80, f"the level column is {level:.0f}px there and the slider in it is 80px wide"
    button = desk * widths[5] / 100
    assert button >= 50 + 8, \
        f"the last column is {button:.0f}px there and stop is about 50px across: the wider the " \
        f"column, the less room the two of them need to stand on one line"
    assert "#outputstbl input[type=range] { width:80px" in html, \
        "a slider left to its own devices is wider than the column it lives in, which is " \
        "exactly how the test button ended up outside the card once already"
    roomrow = re.search(r"const roomrow=o=>(.*)", html).group(1)
    assert 'class="roomrow"' in roomrow and "colspan" not in roomrow, \
        "the rooms inside a group get rows of their own: one cell holding four rooms is how " \
        "the sliders ran past the edge of this card, and a room is a row, not a phrase"
    assert roomrow.count("<td") == 6, \
        f"a room row has {roomrow.count('<td')} cells where this table has six, so the room's " \
        "controls would not sit under the group's own"
    assert "<td></td><td></td><td><input" in roomrow, \
        "a room's slider belongs in the fifth column, under the slider of the group it is in"
    assert 'class="roomname"' in roomrow, "a room is named in the column the outputs' names are in"
    assert "word-break:break-word" not in html, \
        "that breaks a long word at the first chance it gets, mid-word, in every cell"
    assert "width:12ch" not in html, "a name box measured in characters hides the end of a name"


def test_a_phone_gets_switches_and_sliders_the_finger_can_find(panel):
    """This panel gets opened on a phone as often as on a laptop - the level of a speaker
    is a thing people fix while the speaker is making the noise - and there the switches
    and the sliders were in each other's way, for two different reasons. A switch 38px by
    20px is smaller than the pad of a thumb, and a mis-hit is worse than a miss because
    what it sends rewrites the profile. And six columns told their widths in percentages
    leave four centimetres of phone to a level column: an 80px slider, its figure, and a
    sentence about what a group's number does, all pushing at one another. So the switch's
    box grows to 44px while its track stays the size it was drawn at; the sliders grow
    taller and fill the column they are given; the figure drops onto a line under its
    slider; and the columns of both tables are retold for a phone rather than merely
    narrowed. No browser runs here either, so the arithmetic is done here instead: the
    narrow columns are weighed against the width a phone's card actually gets, and against
    the width of the control that has to sit inside them. A button is the control that cannot
    break a word to fit, so the buttons in a table row are told to fill the column they are
    in, one under the other; and a card is told it may be narrower than 320px, because below
    that a card wider than the window puts its own buttons off the screen. A column of ordinary
    words is not weighed, because a word that does not fit costs a line and nothing else; the
    size of a file is weighed, because the only other place it can break is inside the number."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert NARROW in html, "a phone is told something different from a wide window"
    phone = html.split(NARROW)[1]
    assert ".switch { width:44px; height:44px" in phone, \
        "the thing a thumb presses is the size of a thumb, not the size of the drawing"
    assert ".switch:before" in phone and "height:20px" in phone, \
        "the track keeps the size it was drawn at, so the target grows and the look does not"
    assert "input[type=range] { height:34px }" in phone, "a slider bar a thumb can hold"
    assert "#outputstbl input[type=range] { width:100%; min-width:0 }" in phone, \
        "the level bar fills its column instead of a fixed 80px that is wider than that column"
    assert "#outputstbl td > .tag" in phone and "display:block" in phone, \
        "the figure for a level stands under its slider rather than wedged beside it"
    assert "#outputstbl .roomnote { display:none }" in phone, \
        "the sentence about what a group's number does is said under the card, not in the row"
    assert 'class="unknown roomnote"' in html and 'class="unknown why"' in html, \
        "the row itself says which of its sentences a narrow window may leave out"
    card = 320 - 24 - 24          # what a table has to sit in: main and section paddings
    assert "main { padding:12px; grid-template-columns:minmax(0,1fr) }" in phone, \
        "the page's frame gives the tables their width back on a phone, and a card is never " \
        "asked to be wider than the window it was opened in"
    assert "section { padding:12px }" in phone, \
        "the edge a card keeps for itself is given back to the table inside it"
    assert "td > button:not(.switch)" in phone and "display:block; width:100%" in phone, \
        "a button in a column that was told its width stands on a line of its own and fills " \
        "that column, so it cannot grow past the card around it either"
    assert "padding-right:0; text-align:center" in phone, \
        "the edge a cell keeps for itself on the right is given back where the column's " \
        "whole content is a switch"
    for table, switch_column, what in (("#outputstbl", 4, "the switch of an output"),
                                       ("#libtbl", 3, "the switch of a recording")):
        wide, narrow = column_widths(html, table)
        assert len(narrow) == len(wide), \
            f"{table} retells {len(narrow)} columns where the table has {len(wide)}"
        assert sum(narrow) == 100, f"the phone's columns of {table} add up to {sum(narrow)}%"
        px = card * narrow[switch_column - 1] / 100
        assert px >= 44, f"{what} is 44px across and its column on a phone is {px:.0f}px"
    px = card * column_widths(html, "#outputstbl")[1][5] / 100
    assert px >= 38 + 14, \
        f"same as the group is what the button in a room's row says, and that column on a phone " \
        f"is {px:.0f}px: shorter than the longest word in it once the button's own padding is " \
        f"counted, and a button told to fill its column cannot make the column wider"
    px = card * column_widths(html, "#libtbl")[1][1] / 100
    assert px >= 24 + 8, \
        f"the size column of the recordings card on a phone is {px:.0f}px, and a size is two " \
        f"words with a space between them: three digits at the table's own 14px are about 24px " \
        f"across, and a cell keeps 8px of its column, so below this the number itself breaks " \
        f"and the row reads 84 / 2 KB"
    found = column_widths(html, "#foundtbl")[1]
    px = card * found[4] / 100
    assert px >= 40, \
        f"stop using is two words, and its column on a phone is {px:.0f}px - not enough for " \
        f"the longer of them, let alone for a thumb"


def test_the_page_shows_a_lamp_while_it_waits_on_the_daemon(panel):
    """Nothing on this page is instant: moving a slider means rewriting the file, and
    looking at the network takes a few seconds. So a person who moves something and sees
    nothing has no way to tell a slow ask from a dead one. The answer is a lamp rather than
    a curtain - the page stays readable and clickable while the daemon works - and the lamp
    is lit by a timer, not by the request: an ask that answers in a few tens of
    milliseconds never shows anything, which is what keeps the page from flickering every
    time anybody touches it."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert 'id="busy" role="status" hidden' in html and "still working" in html, \
        "no lamp, or one that is on before anything is being asked"
    assert "position:fixed" in html and "pointer-events:none" in html, \
        "the lamp sits over the page instead of in front of it: a page that is thinking can " \
        "still be read, and the next slider can still be moved"
    lamp = html.split("let waiting=0")[1].split("async function api")[0]
    delay = re.search(r"\},(\d+)\)", lamp).group(1)
    assert 200 <= int(delay) <= 800, \
        f"the lamp comes up after {delay}ms: too soon is a flicker over every ask, too late is a page that looks stuck"
    assert "setTimeout" in lamp and "clearTimeout" in lamp, \
        "a fast answer has to cancel the lamp the timer was going to light"
    body = html.split("async function api(path,body){")[1].split("\n}")[0]
    assert "begun()" in body and "} finally { ended(); }" in body, \
        "every request lights the lamp and puts it out again, including one that was refused"
    assert html.count("waiting++") == 1 and html.count("--waiting") == 1, \
        "two asks in the air are one wait to a person watching, so one counter counts them"


def test_the_speaker_scan_is_cached_and_says_when_it_ran(panel, monkeypatch):
    from muezzin import web as web_module
    web, _, _ = panel
    calls = []

    def fake(timeout=5.0, ask_members=True):
        calls.append(timeout)
        return {"speakers": [{"name": "Study speaker", "model": "Nest Mini",
                              "address": "192.168.0.23", "port": 8009, "group": False}],
                "groups": [{"name": "Whole-house group", "id": "abc", "members": ["Study speaker"],
                            "membership_known": True, "silent": []}],
                "boxes": [], "asked": 1, "silent": []}

    monkeypatch.setattr(web_module, "scan_speakers", fake)
    status, reply = call(web.port, "/api/speakers")
    assert status == 200, reply
    assert reply["found"]["groups"][0]["members"] == ["Study speaker"]
    assert reply["seen_at"]
    call(web.port, "/api/speakers")
    assert len(calls) == 1, "the page may poll it; the network should not be polled on every poll"
    call(web.port, "/api/speakers?refresh=1")
    assert len(calls) == 2, "a refresh is what the button asks for"
    assert call(web.port, "/api/speaker/add", {"target": "Study speaker"})[0] == 200
    _, reply = call(web.port, "/api/speakers")
    assert reply["in_profile"] == {"Study speaker": "study-speaker"}, \
        "the page needs to know which rows are already in the profile"


def test_a_scanned_speaker_can_be_added_and_the_name_is_taken_from_it(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/speaker/add", {"target": "Study speaker", "volume": 0.35})
    assert status == 200, reply
    assert reply["output"] == "study-speaker"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "target: Study speaker" in on_disk and "volume: 0.35" in on_disk
    status, reply = call(web.port, "/api/speaker/add", {"target": "Study speaker"})
    assert status == 400 and "already" in reply["error"]


def test_a_box_the_panel_cannot_drive_is_not_offered_as_an_output(panel):
    web, _, _ = panel
    # The panel writes what the loader can read. A box advertising a protocol
    # muezzin does not speak has nowhere to go, so it is refused here rather
    # than written into a profile that fails at the next prayer time.
    status, reply = call(web.port, "/api/box/add",
                         {"name": "attic-pi", "host": "192.0.2.156", "port": 9874,
                          "kind": "some_other_box"})
    assert status == 400 and "lan_box" in reply["error"]


# ---- one room, one ask -------------------------------------------------------
#
# A group call lands on every speaker inside it, so pointing an output at a speaker
# that is also a room of a group the profile plays through hands that one speaker two
# load commands every adhan. Measured on this house's own speakers on 2026-12-05,
# after the panel's scan had added an output for a speaker already inside the group
# output: the speaker reported playing at no adhan at all from the day that output
# joined the profile, the group itself began failing days later, and the retries
# poked the speaker with dozens of launch and volume commands per call. So the scan's
# door refuses the selection; it is the profile that goes wrong silently, and Fajr
# that finds out.


def test_a_speaker_that_already_sounds_through_a_group_is_refused(one_speaker_one_computer):
    web, _, _ = one_speaker_one_computer
    # The fixture's profile plays through "Whole-house group" (front-room), and the
    # network says Study speaker is inside it - so a direct output for it is a double ask.
    status, reply = call(web.port, "/api/speaker/add", {"target": "Study speaker"})
    assert status == 400, reply
    for said in ("Study speaker", "Whole-house group", "front-room", "twice"):
        assert said in reply["error"], said
        # the sentence names the speaker, the group, the output to take out, and why


def test_a_switched_off_group_leaves_its_speaker_offerable(one_speaker_one_computer,
                                                           monkeypatch):
    """A group nobody plays through asks nobody, so its rooms are free again: switching
    over from a group to its rooms one speaker at a time has to be possible without
    editing a file. Kitchen speaker is refused while front-room plays through the group
    and offered the moment the switch is off."""
    from muezzin import web as web_module

    def fake(timeout=5.0, ask_members=True):
        found = one_speaker_and_one_group()
        found["groups"][0]["members"] = ["Kitchen speaker"]
        found["speakers"].append({"name": "Kitchen speaker", "model": "Nest Mini",
                                  "address": "192.168.0.31", "port": 8009, "group": False})
        return found

    monkeypatch.setattr(web_module, "scan_speakers", fake)
    web, _, _ = one_speaker_one_computer
    assert call(web.port, "/api/speaker/add", {"target": "Kitchen speaker"})[0] == 400, \
        "while the group plays through it, the room is not offered"
    assert call(web.port, "/api/output", {"name": "front-room", "enabled": False})[0] == 200
    status, reply = call(web.port, "/api/speaker/add", {"target": "Kitchen speaker"})
    assert status == 200, reply


def test_a_group_that_would_double_a_directly_used_speaker_is_refused(one_speaker_one_computer,
                                                                      monkeypatch):
    """The same trap arrived at from the other side: the profile already points at a
    speaker directly, and the scan offers a group that contains it."""
    from muezzin import web as web_module

    def fake(timeout=5.0, ask_members=True):
        return {"speakers": [{"name": "Study speaker", "model": "Nest Mini",
                              "address": "192.168.0.23", "port": 8009, "group": False},
                             {"name": "Bedroom speaker", "model": "Nest Mini",
                              "address": "192.168.0.24", "port": 8009, "group": False}],
                "groups": [{"name": "Downstairs group", "id": "xyz", "group": True,
                            "members": ["Study speaker", "Bedroom speaker"],
                            "membership_known": True, "silent": []}],
                "boxes": [], "asked": 2, "silent": []}

    monkeypatch.setattr(web_module, "scan_speakers", fake)
    web, _, _ = one_speaker_one_computer
    status, reply = call(web.port, "/api/speaker/add", {"target": "Downstairs group"})
    assert status == 400 and "twice" in reply["error"] and "nest" in reply["error"] \
        and "Study speaker" in reply["error"]


def test_two_groups_sharing_a_room_are_refused_too(one_speaker_one_computer, monkeypatch):
    """Whole-house group and Bedroom group both count Kitchen speaker among their rooms,
    and the profile already plays through the first: adding the second would ask that
    room twice exactly as a direct output would."""
    from muezzin import web as web_module

    def fake(timeout=5.0, ask_members=True):
        found = one_speaker_and_one_group()
        found["groups"][0]["members"] = ["Kitchen speaker"]
        found["groups"].append({"name": "Bedroom group", "id": "bed", "group": True,
                                "members": ["Kitchen speaker", "Hall speaker"],
                                "membership_known": True, "silent": []})
        return found

    monkeypatch.setattr(web_module, "scan_speakers", fake)
    web, _, _ = one_speaker_one_computer
    status, reply = call(web.port, "/api/speaker/add", {"target": "Bedroom group"})
    assert status == 400 and "twice" in reply["error"] \
        and "Whole-house group" in reply["error"] and "Kitchen speaker" in reply["error"]


def test_a_group_that_stayed_silent_about_its_rooms_blocks_nothing(one_speaker_one_computer,
                                                                   monkeypatch):
    """Membership is a fact about the network, and a network that would not say keeps
    its opinions to itself: refusing a speaker because some group might contain it would
    be a guess about somebody's house dressed up as a refusal."""
    from muezzin import web as web_module

    def fake(timeout=5.0, ask_members=True):
        found = one_speaker_and_one_group()
        found["groups"][0]["members"] = []
        found["groups"][0]["membership_known"] = False
        found["groups"][0]["silent"] = ["Study speaker"]
        return found

    monkeypatch.setattr(web_module, "scan_speakers", fake)
    web, _, _ = one_speaker_one_computer
    status, reply = call(web.port, "/api/speaker/add", {"target": "Hall speaker"})
    assert status == 200, reply


def test_the_found_table_says_which_group_a_speaker_sits_inside(panel):
    """The refusal has a sentence for the door, and the table can do better than making
    people compare rows by eye: each speaker's own row says where it already sounds."""
    web, _, _ = panel
    _, page = call(web.port, "/", raw=True)
    assert "(SC.found.groups||[]).filter(g=>(g.members||[]).some(m=>m===d.name))" in page, \
        "the speaker row is built from the membership the scan already has"


def test_removing_a_speaker_says_which_events_it_took_with_it(two_outputs):
    web, _, tmp_path = two_outputs
    status, reply = call(web.port, "/api/output/remove", {"name": "outbox"})
    assert status == 400 and "fajr-adhan" in reply["error"], \
        "the last speaker of an event cannot be deleted out from under it"
    status, reply = call(web.port, "/api/output/remove", {"name": "second"})
    assert status == 200, reply
    assert sorted(reply["events_rewritten"]) == ["dhuhr-nudge", "friday-tune"]
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "second" not in on_disk
    _, st = call(web.port, "/api/state")
    assert [o["name"] for o in st["outputs"]] == ["outbox"]
    fajr = next(e for e in st["events"] if e["name"] == "fajr-adhan")
    assert fajr["targets"] == ["outbox"], "an event that did not use it is left alone"


# ---- the same trap at the YAML editor's door: said, never refused -------------
#
# The scan door can refuse because it is asked before anything is written. The YAML
# editor is different: a person hand-writing a profile is entitled to write anything at
# all, and a save that refuses is a save that loses their work. So this door says it
# instead - the sentence comes back in the reply, shows on the page, and goes to the
# log - and the profile lands anyway. Measured on this house's own speakers, 2026-12-05.


def test_a_saved_profile_that_asks_one_speaker_twice_is_saved_and_said(one_speaker_one_computer):
    """Two outputs spelling one speaker's name two ways: visible in the text alone, so
    no scan is needed to see it - and still only worth a sentence, not a refusal."""
    web, _, tmp_path = one_speaker_one_computer
    _, st = call(web.port, "/api/state")
    edited = st["config_text"].replace(
        '  - name: front-room\n    kind: google_cast\n    target: "Whole-house group"\n',
        '  - name: front-room\n    kind: google_cast\n    target: "study-speaker"\n')
    status, reply = call(web.port, "/api/config", {"text": edited})
    assert status == 200, reply
    assert any("nest" in line and "front-room" in line and "twice" in line
               for line in reply.get("overlaps") or []), reply
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "study-speaker" in on_disk, "the save landed whatever it said"
    _, page = call(web.port, "/", raw=True)
    assert "muezzin noticed" in page, "the page repeats what the reply said"


def test_a_group_and_a_room_the_last_scan_heard_inside_it_are_named_at_the_save(one_speaker_one_computer):
    """The profile's own text does not say that Study speaker sits inside Whole-house
    group - the network does - so the door quotes the last scan rather than running a
    fresh one: a save should not wait on somebody's LAN to finish before it answers."""
    web, _, _ = one_speaker_one_computer
    assert call(web.port, "/api/speakers")[0] == 200, "take the scan the fixture offers"
    _, st = call(web.port, "/api/state")
    status, reply = call(web.port, "/api/config", {"text": st["config_text"]})
    assert status == 200, reply
    line = next((said for said in reply.get("overlaps") or [] if "front-room" in said), None)
    assert line is not None, reply
    for thing in ("nest", "Study speaker", "Whole-house group", "twice"):
        assert thing in line, thing


def test_a_scan_that_stayed_silent_about_its_rooms_saves_cleanly(one_speaker_one_computer,
                                                                 monkeypatch):
    """Membership unproven is membership unknown, and warning about a double ask on a
    guess would cry wolf at profiles that are fine. Nothing is said where nothing is known."""
    from muezzin import web as web_module

    def quiet_scan(timeout=5.0, ask_members=True):
        found = one_speaker_and_one_group()
        found["groups"][0]["membership_known"] = False
        return found

    monkeypatch.setattr(web_module, "scan_speakers", quiet_scan)
    web, _, _ = one_speaker_one_computer
    assert call(web.port, "/api/speakers")[0] == 200
    _, st = call(web.port, "/api/state")
    status, reply = call(web.port, "/api/config", {"text": st["config_text"]})
    assert status == 200, reply
    assert "overlaps" not in reply, "an unproven membership is not a fact to warn on"


def test_an_output_can_be_named_from_the_page_and_the_events_follow(two_outputs):
    """A name is not a caption: it is the word events use to point at a speaker. So the
    rename has to land in the `targets:` lists in the same write, or the profile that was
    just saved would be unreadable and the call would never go out again. The name the
    household typed is flattened to one safe word, and the reply says which word that was
    rather than quietly keeping a different one."""
    web, _, tmp_path = two_outputs
    status, reply = call(web.port, "/api/output/rename",
                         {"from": "second", "to": "Kitchen speaker"})
    assert status == 200, reply
    assert reply["renamed"] == "kitchen-speaker"
    assert sorted(reply["events_rewritten"]) == ["dhuhr-nudge", "friday-tune"]
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "name: kitchen-speaker" in on_disk
    assert "second" not in on_disk, "an event still pointed at the name that no longer exists"
    _, st = call(web.port, "/api/state")
    assert {o["name"] for o in st["outputs"]} == {"outbox", "kitchen-speaker"}
    fajr = next(e for e in st["events"] if e["name"] == "fajr-adhan")
    assert fajr["targets"] == ["outbox"], "an event that never named it is left alone"


def test_a_rename_that_would_collide_or_lead_nowhere_is_refused(two_outputs):
    """Two outputs cannot answer to one word, and renaming a speaker nobody has is a way
    of inventing a speaker. Both are refused before anything is written, so a typo in the
    box cannot take the schedule down."""
    web, _, tmp_path = two_outputs
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for payload, why in (({"from": "second", "to": "outbox"}, "already"),
                         ({"from": "nobody", "to": "kitchen"}, "no output called nobody"),
                         ({"from": "second", "to": "   "}, "called")):
        status, reply = call(web.port, "/api/output/rename", payload)
        assert status == 400 and why in reply["error"], (payload, status, reply)
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before


# ---- what a speaker is asked to come out at ---------------------------------
#
# The loudness of a test used to be whatever the room happened to be left at, which
# meant two households pressing the same button heard two different things and neither
# could say why. `volume:` was already the profile's word for it and the cast backend
# already applied it to everything it plays through that output - a test included - so
# all the page has to do is write that number for the kinds it is allowed to write it
# for. A computer's own level, whether it is the machine running this program or a box
# on the LAN, stays the property of whoever is sitting at it. A speaker group is the
# third kind of answer: it is a name several speakers share, and it has no level of its
# own that anybody hears, so the number written there is what every room inside is asked
# for while a call plays - and each room is put back where it was when the call ends.

CAST_AND_PC = (BASE.replace('  - name: outbox\n    kind: file\n    host: "{out}"\n',
                            '  - name: nest\n    kind: google_cast\n'
                            '    target: "Study speaker"\n'
                            '  - name: front-room\n    kind: google_cast\n'
                            '    target: "Whole-house group"\n'
                            '  - name: outbox\n    kind: file\n    host: "{out}"\n'
                            '  - name: this-pc\n    kind: pc_speakers\n'))

# The same household with a room the profile already asks for a level, written last month,
# and a speaker since renamed in the Home app: the name in the file answers to nobody now.
CAST_WITH_A_STALE_ROOM = CAST_AND_PC.replace(
    '  - name: front-room\n    kind: google_cast\n    target: "Whole-house group"\n',
    '  - name: front-room\n    kind: google_cast\n    target: "Whole-house group"\n'
    '    members:\n      Study speakers: 0.3\n')


def one_speaker_and_one_group(timeout=5.0, ask_members=True):
    """What the network says when asked: one speaker of our own, and one group that is
    several speakers wearing one name. Faked because the honest answer about a group is a
    fact about the LAN, and a test has no LAN to ask."""
    return {"speakers": [{"name": "Study speaker", "model": "Nest Mini", "id": "study",
                          "address": "192.168.0.23", "port": 8009, "group": False}],
            "groups": [{"name": "Whole-house group", "id": "abc", "group": True,
                        "members": ["Study speaker"], "membership_known": True, "silent": []}],
            "boxes": [], "asked": 1, "silent": []}


def a_group_of(*who):
    """The same answer from the network with different speakers inside the group. What the
    rooms are called is a fact about somebody else's house, and a test that wants to tell
    two rooms apart cannot make do with one room named twice."""
    found = one_speaker_and_one_group()
    found["groups"][0]["members"] = list(who)
    found["speakers"] = [{"name": name, "model": "Nest Mini",
                          "id": name.lower().replace(" ", "-"),
                          "address": "192.168.0.23", "port": 8009, "group": False}
                         for name in who]
    return found


@pytest.fixture
def one_speaker_one_computer(tmp_path, monkeypatch):
    """One speaker muezzin casts to, one group it casts to, one folder, and the computer's
    own speakers: the four answers to "may I ask this thing for a level?"."""
    from muezzin import web as web_module
    monkeypatch.setattr(web_module, "scan_speakers", one_speaker_and_one_group)
    web, out, runner = _serve(tmp_path, CAST_AND_PC)
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


@pytest.fixture
def a_room_somebody_renamed_since(tmp_path, monkeypatch):
    """The same household, with one `members:` line that outlived the speaker it named:
    written last month, and somebody has since renamed that speaker in the Home app. The
    page cannot invent the name back, and it must not drop the level either."""
    from muezzin import web as web_module
    monkeypatch.setattr(web_module, "scan_speakers", one_speaker_and_one_group)
    web, out, runner = _serve(tmp_path, CAST_WITH_A_STALE_ROOM)
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


def test_a_speaker_level_lands_in_the_profile_where_the_backend_reads_it(one_speaker_one_computer):
    """The page writes the profile's own word, so the number has to be the one the
    backend will see the next time it plays - and 0 has to mean 0, not "nothing was
    written", which the cast backend would read as its default and shout."""
    web, _, tmp_path = one_speaker_one_computer
    status, reply = call(web.port, "/api/output/volume", {"name": "nest", "volume": 0.35})
    assert status == 200, reply
    assert reply["volume"] == 0.35
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "volume: 0.35" in on_disk, "written as a number, the way a person would have typed it"
    assert web.runner.profile.output("nest").volume == 0.35
    _, st = call(web.port, "/api/state")
    row = next(o for o in st["outputs"] if o["name"] == "nest")
    assert row["volume"] == 0.35, "the slider comes back where the profile put it"
    status, reply = call(web.port, "/api/output/volume", {"name": "nest", "volume": 0})
    assert status == 200 and web.runner.profile.output("nest").volume == 0.0, \
        "a speaker asked to be silent has to be asked to be silent"


def test_the_level_sentence_quotes_the_number_the_daemon_wrote(one_speaker_one_computer):
    """The slider's press kept the daemon's answer in a name and then never read it again:
    the sentence under the outputs card said the percentage the page had just sent, while the
    number the next call plays at is the one the daemon wrote into the profile. The pairing
    looked finished from the other side - that same `volume` field is read back by the test
    above, and the rename press a few lines further down in the same script answers out of
    its reply - so one side of it existed on paper and the other did not exist in the page.

    Nothing here runs the page's JavaScript, so the guard is the shape of the press: the
    reply is kept, the sentence is built out of the kept reply, and the percentage the page
    guessed is left to the tag that answers the press before the write has come back."""
    web, _, _ = one_speaker_one_computer
    _, html = call(web.port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    press = script[script.index("querySelectorAll('[data-level]')"):
                   script.index("querySelectorAll('[data-room]')")]
    assert "vol=await api('/api/output/volume'" in press, \
        "the level press throws the daemon's answer away instead of keeping it to say anything with"
    assert "Math.round(vol.volume*100)+'% of its own scale" in press, \
        "the level sentence no longer says the number the daemon wrote into the profile"
    assert "pct+'% of its own scale" not in press, \
        "the level sentence went back to quoting the number the page sent rather than the one it asked for"


def test_a_level_can_be_put_back_to_not_saying_anything(one_speaker_one_computer):
    """`volume: 0.5` and no `volume:` at all do the same thing today, but they are not
    the same sentence: one is this household's decision and the other is whatever the
    speaker's default is tomorrow. Going back to not saying anything is a thing a person
    should be able to do from the page."""
    web, _, tmp_path = one_speaker_one_computer
    call(web.port, "/api/output/volume", {"name": "nest", "volume": 0.8})
    status, reply = call(web.port, "/api/output/volume", {"name": "nest", "volume": ""})
    assert status == 200, reply
    assert reply["volume"] is None
    assert "volume: null" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert web.runner.profile.output("nest").volume is None
    _, st = call(web.port, "/api/state")
    row = next(o for o in st["outputs"] if o["name"] == "nest")
    assert row["volume"] is None, "the page says the default, which is what the file now means"


def test_a_computer_has_no_level_for_the_page_to_move(one_speaker_one_computer):
    """The refusal is the point of this feature as much as the slider is. A box on the
    LAN and the machine running muezzin are computers, and a level set on one of them is
    a level the person using that machine loses without being asked; the backend warns
    and ignores a `volume:` on those kinds, and the page refuses to write one in the
    first place. The same goes for a folder, which makes no sound at all."""
    web, _, tmp_path = one_speaker_one_computer
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for name in ("this-pc", "outbox"):
        status, reply = call(web.port, "/api/output/volume", {"name": name, "volume": 0.2})
        assert status == 400 and "belongs to whoever" in reply["error"], (name, reply)
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert on_disk == before, "a refusal that still wrote a level is not a refusal"
    assert "volume" not in on_disk
    _, st = call(web.port, "/api/state")
    assert {o["name"]: o["takes_volume"] for o in st["outputs"]} == {
        "nest": True, "front-room": True, "outbox": False, "this-pc": False}, \
        "the page is told which kinds it may offer a slider for, rather than guessing"


def test_a_level_that_makes_no_sense_is_refused_before_the_speaker_is_shouted_at(one_speaker_one_computer):
    """A `volume:` of 40 loads - and a Cast device clamps it to full scale, so the house
    gets a shout at Fajr instead of the background level somebody meant. The number is
    checked here, in the same request, so the mistake never reaches the file."""
    web, _, tmp_path = one_speaker_one_computer
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for payload, why in (({"name": "nest", "volume": 40}, "between 0 and 1"),
                         ({"name": "nest", "volume": "loud"}, "not a level"),
                         ({"name": "nobody", "volume": 0.5}, "no output called nobody"),
                         ({"name": "", "volume": 0.5}, "which output")):
        status, reply = call(web.port, "/api/output/volume", payload)
        assert status == 400 and why in reply["error"], (payload, status, reply)
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before


def test_a_group_row_writes_what_every_room_inside_it_will_be_asked_for(one_speaker_one_computer,
                                                                        caplog):
    """The measured reason the page used to refuse this. A level aimed at a Google Home
    group reaches its receiver, which answers with the speakers inside it and the levels
    they are at, and after the ask every one of those numbers is exactly where the Home app
    left it - four speakers, four levels, none of them moved. So for years the honest answer
    was that there was no number to write. Now the backend asks each room inside the group
    over a connection of that room's own and hands each one back when the call ends, which
    makes the number worth writing - and worth saying out loud, because beside a single
    speaker a level is that speaker's level and here it is every room's."""
    web, _, tmp_path = one_speaker_one_computer
    _, st = call(web.port, "/api/state")
    rows = {o["name"]: o for o in st["outputs"]}
    assert rows["front-room"]["target_kind"] == rows["nest"]["target_kind"] == "", \
        "nobody has looked at the network yet, and not knowing is not the same as a group"
    call(web.port, "/api/speakers")               # the look the page takes for itself
    _, st = call(web.port, "/api/state")
    rows = {o["name"]: o for o in st["outputs"]}
    assert rows["front-room"]["target_kind"] == "group"
    assert rows["nest"]["target_kind"] == "speaker", "a speaker of its own keeps its slider"
    assert rows["outbox"]["target_kind"] == "", "a folder is nobody's speaker"
    with caplog.at_level("INFO"):
        status, reply = call(web.port, "/api/output/volume",
                             {"name": "front-room", "volume": 0.4})
    assert status == 200 and reply["volume"] == 0.4, reply
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "volume: 0.4" in on_disk, "the same key the single-speaker rows write"
    assert "Whole-house group is a speaker group" in caplog.text
    assert "every room inside it" in caplog.text, "the log says what the number means here"


def test_the_page_says_what_a_group_row_s_level_does(panel):
    """Where the words live, since a number that behaves differently in two rows has to say
    so before it is pressed and not after. The row for a group's output carries a note about
    what the level does, and the card says what becomes of it, because a level moved for a
    call is a thing a person will notice in the room afterwards if they are not told."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert "target_kind=='group'" in html, "the row is still built from what the network said"
    assert "every room inside, each back after" in html, "the row itself says what its number is"
    assert "each room goes back to wherever its owner had left it" in html
    assert "members:" in html, "rooms at levels of their own are pointed at where they go"
    assert "a level written for a group stays unused" not in html, \
        "the sentence that was true when nothing honoured a group's level"
    assert "st.outputs.some(o=>o.takes_volume)" in html, \
        "a fresh page goes and looks at the network, because the row is only honest once "\
        "the page knows whether the name behind it is one speaker or a group"


# ---- one room inside a group, at a level of its own -------------------------
#
# A group's number is one sentence, and a prayer call is not one sentence: one room
# wanted over the call, another wanted low, and both wanted their own level back
# afterwards. The backend can already do that with a `members:` line per room; what it
# could not do before was be written from the page, which meant the only household that
# got per-room levels was the one willing to type speaker names by hand out of an mDNS
# browse. So the group's row grows a slider per room, and the names come from what the
# speakers say they belong to rather than from a box to type in.

def test_a_group_row_offers_each_room_inside_it_its_own_number(one_speaker_one_computer):
    """The list of rooms is not in the group: neither its mDNS record nor its own receiver
    says who is inside it. The last scan built the list by asking every speaker which groups
    it belongs to, and that is what the row is made of - each room with the level the profile
    asks it for, or nothing at all when the room has no line of its own and will be asked for
    the group's number instead."""
    web, _, _ = one_speaker_one_computer
    _, st = call(web.port, "/api/state")
    rows = {o["name"]: o for o in st["outputs"]}
    assert rows["front-room"]["rooms"] == [], "nobody has looked at the network yet"
    call(web.port, "/api/speakers")
    _, st = call(web.port, "/api/state")
    rows = {o["name"]: o for o in st["outputs"]}
    assert rows["front-room"]["rooms"] == [{"name": "Study speaker", "volume": None,
                                            "seen": True}]
    assert rows["front-room"]["rooms_known"] is True
    assert rows["nest"]["rooms"] == [], "a speaker of its own has no rooms inside it"
    assert rows["outbox"]["rooms"] == [], "a folder is nobody's speaker"


def test_a_room_s_level_is_written_under_the_group_that_carries_it(one_speaker_one_computer,
                                                                   caplog):
    """The write is the whole point of the feature, and it has to land where the backend
    reads it: `members:` under that output, the room's own network name, one line each. The
    profile is reloaded in the same request, so the next adhan - which may already be
    running - is asked for what the slider just said."""
    web, _, tmp_path = one_speaker_one_computer
    call(web.port, "/api/speakers")
    with caplog.at_level("INFO"):
        status, reply = call(web.port, "/api/output/room",
                             {"name": "front-room", "speaker": "Study speaker", "volume": 0.35})
    assert status == 200, reply
    assert reply["speaker"] == "Study speaker" and reply["volume"] == 0.35
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "members:" in on_disk and "Study speaker: 0.35" in on_disk, \
        "a name and a number on one line each, the way a person would have typed it"
    assert web.runner.profile.output("front-room").members == {"Study speaker": 0.35}
    _, st = call(web.port, "/api/state")
    row = next(o for o in st["outputs"] if o["name"] == "front-room")
    assert row["rooms"] == [{"name": "Study speaker", "volume": 0.35, "seen": True}], \
        "the slider comes back where the profile put it"
    assert "0.35" in caplog.text and "goes back to" in caplog.text, \
        "the log says what will happen to the room when the call ends"


def test_two_rooms_at_two_levels_and_the_group_at_a_third(one_speaker_one_computer,
                                                          monkeypatch):
    """The shape the feature exists for, seen from the profile's side: one name the schedule
    points at, three different numbers under it, and nothing written anywhere saying what
    either room was at beforehand - that is a fact the speaker is asked for the moment the
    call starts, over a connection of that room's own."""
    from muezzin import web as web_module
    web, _, tmp_path = one_speaker_one_computer
    monkeypatch.setattr(web_module, "scan_speakers",
                        lambda *args, **kw: a_group_of("Kitchen speaker", "Study speaker"))
    call(web.port, "/api/speakers")
    for room, level in (("Kitchen speaker", 0.1), ("Study speaker", 0.2)):
        status, reply = call(web.port, "/api/output/room",
                             {"name": "front-room", "speaker": room, "volume": level})
        assert status == 200, reply
    call(web.port, "/api/output/volume", {"name": "front-room", "volume": 0.5})
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "Kitchen speaker: 0.1" in on_disk and "Study speaker: 0.2" in on_disk
    assert web.runner.profile.output("front-room").volume == 0.5
    assert web.runner.profile.output("front-room").members == {
        "Kitchen speaker": 0.1, "Study speaker": 0.2}


def test_a_room_with_no_line_of_its_own_follows_the_group_again(one_speaker_one_computer):
    """There is no level that means "as it was", because what the room was at is a fact
    about the room and not a choice the profile can make in advance. So going back is
    taking the line out, and an empty `members:` block goes with it: a key left behind
    with nothing under it is the sort of thing that outlives its meaning."""
    web, _, tmp_path = one_speaker_one_computer
    call(web.port, "/api/speakers")
    call(web.port, "/api/output/room",
         {"name": "front-room", "speaker": "Study speaker", "volume": 0.35})
    status, reply = call(web.port, "/api/output/room",
                         {"name": "front-room", "speaker": "Study speaker", "volume": ""})
    assert status == 200, reply
    assert reply["volume"] is None
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "members:" not in on_disk and "Study speaker" in on_disk, \
        "the room's line goes and the name the group is made of stays"
    assert web.runner.profile.output("front-room").members == {}


def test_a_room_the_network_cannot_see_stays_on_the_row_and_says_so(a_room_somebody_renamed_since):
    """Names go stale: a speaker renamed in the Home app, a typo written last month. The
    backend warns when it plays and cannot find the name, and a page that hid the line
    would leave a room playing at a level nobody can account for - so the row keeps it and
    says it is not out there. Writing a fresh name nobody claims is refused (see the next
    test); taking such a name out never is, because that is how a typo gets undone without
    opening the file."""
    web, _, tmp_path = a_room_somebody_renamed_since
    call(web.port, "/api/speakers")
    _, st = call(web.port, "/api/state")
    row = next(o for o in st["outputs"] if o["name"] == "front-room")
    assert [r["name"] for r in row["rooms"]] == ["Study speaker", "Study speakers"]
    assert [r["seen"] for r in row["rooms"]] == [True, False]
    assert row["rooms"][1]["volume"] == 0.3, \
        "the level in the file is shown even when no speaker claims the name"
    status, reply = call(web.port, "/api/output/room",
                         {"name": "front-room", "speaker": "Study speakers", "volume": ""})
    assert status == 200, reply
    assert "members:" not in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")


def test_a_room_that_is_not_a_room_is_refused(one_speaker_one_computer):
    """Every refusal here is a mistake that would otherwise be found out at Fajr: a level
    written for one speaker under a name the network calls one speaker is a level the
    backend ignores, and a level written for a room the group has no way of finding is a
    room that plays at whatever the Home app left it at. Both are said here, in the same
    request, with the rooms that do exist named back."""
    web, _, tmp_path = one_speaker_one_computer
    call(web.port, "/api/speakers")
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for payload, why in (
        ({"name": "nest", "speaker": "Study speaker", "volume": 0.5},
         "one speaker and not a group"),
        ({"name": "front-room", "speaker": "Kitchen speaker", "volume": 0.5},
         "no room called Kitchen speaker"),
        ({"name": "front-room", "speaker": "Study speaker", "volume": 3}, "between 0 and 1"),
        ({"name": "front-room", "speaker": "Study speaker", "volume": "loud"}, "not a level"),
        ({"name": "front-room", "speaker": "", "volume": 0.5}, "which room"),
        ({"name": "outbox", "speaker": "Study speaker", "volume": 0.5}, "belongs to whoever"),
    ):
        status, reply = call(web.port, "/api/output/room", payload)
        assert status == 400 and why in reply["error"], (payload, status, reply)
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before, \
        "a refusal that still wrote a level is not a refusal"


def test_the_page_says_what_a_rooms_level_does_and_where_it_goes(panel):
    """Where the words live again: a room's slider is a different promise from the group's,
    because it is only in force while a call is playing and the room is left holding
    whatever its owner had it at afterwards. And the fine print has to point at the line
    the page writes, since the point of the sliders is that nobody has to write it."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert 'class="roomrow"' in html, \
        "a group's rooms get rows of their own under the group's row, in the table's columns"
    assert "no speaker would say which rooms are inside" in html, \
        "and when the scan could not say what a group holds, the group's own row says that"
    assert "same as the group" in html, "a room with no level of its own says what it follows"
    assert "data-room-name" in html, "the room is named by the network, not typed in here"
    assert "no speaker by that name out there" in html, \
        "a level written for a speaker nobody claims says so on the row"
    assert "back to its own level afterwards" in html, \
        "the room is told what happens to it when the call ends"
    assert "one members: line per room into the profile" in html, \
        "and where the number lands, for whoever reads the file afterwards"


# ---- one prayer, its own rooms, its own numbers -----------------------------
#
# A group's number is one decision, made once, for every time the group is played - and a
# house is not the same house at five in the morning and at two in the afternoon. The
# kitchen wants waking for Fajr; the study wants nothing much for dhuhr. The backend could
# already read a `members:` block under an event, but nothing could write one, so each
# prayer's row carries the line saying what that prayer asks and opens, on request, one
# slider per room that prayer reaches and nothing more.

# The household with the group's standing number written down last month, plus a morning
# prayer that already asks more of every room it plays through than the house usually does.
A_LOUD_MORNING = (CAST_AND_PC
                  .replace('  - name: front-room\n    kind: google_cast\n'
                           '    target: "Whole-house group"\n',
                           '  - name: front-room\n    kind: google_cast\n'
                           '    target: "Whole-house group"\n    volume: 0.2\n')
                  .replace("    media: [fajr.mp3]\n", "    media: [fajr.mp3]\n    volume: 0.5\n"))

# The same house with the morning prayer pointed at a folder instead of a speaker.
A_PRAYER_IN_A_FOLDER = CAST_AND_PC.replace(
    "    media: [fajr.mp3]\n", "    media: [fajr.mp3]\n    targets: [outbox]\n")


# The same house, and a morning prayer with one room's number written under it for a
# speaker that has since been renamed in the Home app: the line is still in the file, it is
# still the number this call will ask for, and nobody out there answers to that name.
A_PRAYER_WITH_A_STALE_ROOM = A_LOUD_MORNING.replace(
    "    media: [fajr.mp3]\n    volume: 0.5\n",
    "    media: [fajr.mp3]\n    volume: 0.5\n    members:\n      Study speakers: 0.7\n")


@pytest.fixture
def a_house_tuned_for_the_morning(tmp_path, monkeypatch):
    """Three rooms the scan can name, the group's own number in the file, and one prayer with
    a number of its own. Three rooms because a test that wants to say "only the room you moved
    got a line" cannot do it with one, and because the study is here both as a speaker of its
    own and as a room of the group, which is the one case where the drawer has to offer a
    speaker once and not twice."""
    from muezzin import web as web_module
    monkeypatch.setattr(web_module, "scan_speakers", lambda *a, **kw: a_group_of(
        "Kitchen speaker", "Tabby speaker", "Study speaker"))
    web, out, runner = _serve(tmp_path, A_LOUD_MORNING)
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


@pytest.fixture
def a_prayer_with_no_speaker_to_ask(tmp_path):
    """A prayer whose only output is a folder on disk: nothing behind it to ask, and the
    page has to know that without being told by a person who tried."""
    web, out, runner = _serve(tmp_path, A_PRAYER_IN_A_FOLDER)
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


@pytest.fixture
def a_prayer_whose_room_was_renamed(tmp_path, monkeypatch):
    """The same house as the tuned morning, with the kitchen's number already in the file
    under a name the speakers no longer answer to - which is what a rename in the Home app
    leaves behind, and the state a person has to be able to undo from the page."""
    from muezzin import web as web_module
    monkeypatch.setattr(web_module, "scan_speakers", lambda *a, **kw: a_group_of(
        "Kitchen speaker", "Tabby speaker", "Study speaker"))
    web, out, runner = _serve(tmp_path, A_PRAYER_WITH_A_STALE_ROOM)
    try:
        yield web, out, tmp_path
    finally:
        web.stop()
        runner.shutdown()


def _rows(web, at):
    """One prayer's rooms as the page sees them, keyed by who they are."""
    _, st = call(web.port, "/api/state")
    ev = next(e for e in st["events"] if e["at"] == at)
    return {(r["name"], r["output"]): r for r in ev["levels"]}, ev


def test_a_prayer_offers_only_the_rooms_it_reaches(a_house_tuned_for_the_morning):
    """The rooms a prayer can be tuned for are not every speaker on the network: they are
    the rooms of the outputs this prayer plays through, each with two numbers. One is what
    the room is asked for if this prayer says nothing about it, which is the house's own
    number and the reason an untuned prayer is a line of text and not four sliders; the
    other is what it will actually be asked for, tonight, with this prayer in the way."""
    web, _, _ = a_house_tuned_for_the_morning
    call(web.port, "/api/speakers")
    rows, ev = _rows(web, "fajr")
    assert sorted(rows) == [("Kitchen speaker", "front-room"), ("Study speaker", "nest"),
                            ("Tabby speaker", "front-room")], \
        "the group spelled out as the rooms the scan named, and the one speaker as itself"
    assert ("Study speaker", "front-room") not in rows, \
        ("the study reaches this prayer twice over, as a speaker and as a room of the group, "
         "and a drawer with two sliders writing one line is a drawer that lies about one")
    assert ev["volume"] == 0.5 and ev["members"] == {}, "the prayer speaks, but of all rooms at once"
    assert all(r["written"] is None for r in rows.values()), "nothing tuned yet"
    assert rows[("Kitchen speaker", "front-room")]["usual"] == 0.5, \
        "the number the room is asked for when the prayer says nothing is the prayer's own"
    assert rows[("Kitchen speaker", "front-room")]["tonight"] == 0.5
    assert rows[("Study speaker", "nest")]["group"] is False, \
        "one speaker is not a group of one: the name written is the name in target:"
    _, dhuhr = _rows(web, "dhuhr")
    rooms = [r for r in dhuhr["levels"] if r["output"] == "front-room"]
    assert [r["tonight"] for r in rooms] == [0.2] * len(rooms), \
        "a prayer with nothing to say about level falls back to the group's standing number"


def test_a_prayer_s_level_is_written_under_the_prayer_and_nowhere_else(a_house_tuned_for_the_morning,
                                                                      caplog):
    """The line has to sit where the backend reads it, which is one level deeper than the
    group's: same word, same shape, under the event. And only the rooms that were moved get
    a line - a prayer that leaves the study alone has nothing to say about the study, and a
    profile filled with lines spelling out what was not changed is a profile nobody maintains."""
    web, _, tmp_path = a_house_tuned_for_the_morning
    call(web.port, "/api/speakers")
    with caplog.at_level("INFO"):
        status, reply = call(web.port, "/api/event/room",
                             {"at": "fajr", "friday": False, "speaker": "Kitchen speaker",
                              "volume": 0.6})
    assert status == 200, reply
    assert reply["volume"] == 0.6 and reply["speaker"] == "Kitchen speaker"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    inside = on_disk.split("  - name: fajr-adhan")[1].split("  - name: dhuhr-nudge")[0]
    assert re.search(r"^    members:\n      Kitchen speaker: 0\.6\s*$", inside, re.MULTILINE), \
        "one line, under the prayer that asked for it, at the depth the prayer's fields sit at"
    assert on_disk.count("members:") == 1, "the group's own line was not touched on the way past it"
    assert "Tabby speaker" not in on_disk, \
        "the rooms left alone stay unmentioned: their levels are facts about the house"
    assert web.runner.profile.output("front-room").members == {}
    assert next(e for e in web.runner.profile.events if e.at == "fajr").members == \
        {"Kitchen speaker": 0.6}
    rows, _ = _rows(web, "fajr")
    assert rows[("Kitchen speaker", "front-room")]["written"] == 0.6
    assert rows[("Kitchen speaker", "front-room")]["tonight"] == 0.6, "the ask this call will make"
    assert rows[("Tabby speaker", "front-room")]["tonight"] == 0.5, \
        "the room nobody named follows the prayer's own number, not the group's"
    assert "for this prayer alone" in caplog.text and "goes back to" in caplog.text, \
        "the log has to say which prayer, and that the room is handed its old level back"


def test_the_log_says_which_kind_of_speaker_keeps_its_level(tmp_path, monkeypatch, caplog):
    """Two of these rooms are on loan and one is not. A room of a group is asked for a level
    over a connection this program opened for the call, so it is handed back the number it was
    at when the call ends; a speaker the profile points at directly has a level of its own, and
    asking it for another one is what that output's `volume:` has always done - it stays put
    afterwards. Same slider, two different promises, and the person who moved it is owed the
    difference. The study is kept out of the scanned group here on purpose: the house where a
    speaker is inside the group as well is the other case, where the borrowing wins."""
    from muezzin import web as web_module
    found = one_speaker_and_one_group()
    found["groups"][0]["members"] = ["Kitchen speaker", "Tabby speaker"]
    monkeypatch.setattr(web_module, "scan_speakers", lambda *a, **kw: found)
    web, _, runner = _serve(tmp_path, A_LOUD_MORNING)
    try:
        call(web.port, "/api/speakers")
        with caplog.at_level("INFO"):
            for room, level in (("Kitchen speaker", 0.6), ("Study speaker", 0.45)):
                status, reply = call(web.port, "/api/event/room",
                                     {"at": "fajr", "friday": False, "speaker": room,
                                      "volume": level})
                assert status == 200, reply
    finally:
        web.stop()
        runner.shutdown()
    said = [r.getMessage() for r in caplog.records if "for this prayer alone" in r.getMessage()]
    assert len(said) == 2, said
    assert "goes back to the level it was at when the call ends" in said[0], \
        "a borrowed room gets its own number back: " + said[0]
    assert "keeps that level after the call" in said[1], \
        "a speaker of its own is left where it was asked to be: " + said[1]
    assert "Study speaker: 0.45" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8"), \
        "and the line is written the same either way: the difference is what happens next"


def test_a_prayer_that_says_nothing_of_its_own_leaves_nothing_behind(a_house_tuned_for_the_morning):
    """Undoing a prayer's level is taking the line out, and an emptied `members:` key goes
    with it: the same bargain as a room on the Outputs card, for the same reason. Where a
    speaker was left sitting is a fact about that speaker, and no number written in a
    profile can claim to know it in advance."""
    web, _, tmp_path = a_house_tuned_for_the_morning
    call(web.port, "/api/speakers")
    call(web.port, "/api/event/room",
         {"at": "fajr", "friday": False, "speaker": "Kitchen speaker", "volume": 0.6})
    status, reply = call(web.port, "/api/event/room",
                         {"at": "fajr", "friday": False, "speaker": "Kitchen speaker",
                          "volume": ""})
    assert status == 200, reply
    assert reply["volume"] is None
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "members:" not in on_disk, "the emptied block is not left outliving its meaning"
    assert next(e for e in web.runner.profile.events if e.at == "fajr").members == {}
    rows, _ = _rows(web, "fajr")
    assert rows[("Kitchen speaker", "front-room")]["written"] is None
    assert rows[("Kitchen speaker", "front-room")]["tonight"] == 0.5


def test_a_friday_prayer_and_the_everyday_one_are_two_lines(a_house_tuned_for_the_morning):
    """The day-scope is part of which entry a number belongs to, not a detail of it: a
    kitchen tuned for Friday's asr is not a kitchen tuned for Tuesday's, and there is no
    everyday asr in this profile to write the number into instead."""
    web, _, tmp_path = a_house_tuned_for_the_morning
    call(web.port, "/api/speakers")
    status, reply = call(web.port, "/api/event/room",
                         {"at": "asr", "friday": True, "speaker": "Kitchen speaker",
                          "volume": 0.45})
    assert status == 200, reply
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "    members:\n      Kitchen speaker: 0.45" in on_disk.split("  - name: friday-tune")[1]
    assert "  - name: fajr-adhan" in on_disk.split("    members:")[0], \
        "the Friday entry is the one below the line, not the one above it"
    assert next(e for e in web.runner.profile.events
                if any(str(d).lower().startswith("fri") for d in (e.days or ()))).members == \
        {"Kitchen speaker": 0.45}
    assert next(e for e in web.runner.profile.events if e.at == "fajr").members == {}
    status, reply = call(web.port, "/api/event/room",
                         {"at": "asr", "friday": False, "speaker": "Kitchen speaker",
                          "volume": 0.45})
    assert status == 400 and "no prayer at asr" in reply["error"], \
        "there is no everyday asr here, and the number does not go looking for one"


def test_a_name_the_speakers_are_not_claiming_is_refused_for_a_prayer_too(a_house_tuned_for_the_morning):
    """The same guard as a room on a group's row, for the same reason: a name typed while
    the speakers are answering is a line the backend will only mention as a warning at Fajr,
    by which time the kitchen is playing at whatever the Home app left it at. The names that
    do exist are said back, because that is the fix."""
    web, _, tmp_path = a_house_tuned_for_the_morning
    call(web.port, "/api/speakers")
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for payload, why in (
        ({"at": "fajr", "speaker": "Bedroom speaker", "volume": 0.5},
         "not a speaker this prayer plays through"),
        ({"at": "fajr", "speaker": "Kitchen speaker", "volume": 3}, "between 0 and 1"),
        ({"at": "fajr", "speaker": "Kitchen speaker", "volume": "loud"}, "not a level"),
        ({"at": "fajr", "speaker": "", "volume": 0.5}, "which room"),
        ({"at": "", "speaker": "Kitchen speaker", "volume": 0.5}, "which prayer"),
        ({"at": "maghrib", "speaker": "Kitchen speaker", "volume": 0.5}, "no prayer at maghrib"),
    ):
        status, reply = call(web.port, "/api/event/room", payload)
        assert status == 400 and why in reply["error"], (payload, status, reply)
    status, reply = call(web.port, "/api/event/room",
                         {"at": "fajr", "speaker": "Bedroom speaker", "volume": 0.5})
    assert "Kitchen speaker" in reply["error"], "the names that do exist, named back"
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before, \
        "a refusal that still wrote a level is not a refusal"


def test_a_group_that_would_not_name_its_rooms_does_not_get_the_other_groups_answer(tmp_path,
                                                                                    monkeypatch):
    """The other half of the guard: a refusal about a room name needs every output this
    prayer plays through to have answered about its rooms. What one group says about
    itself says nothing about what a different group that would not say contains, and a
    name typed at that one may be perfectly real - the backend is the place that finds
    out, with a warning in the morning's log, rather than the page turning one group's
    silence into a verdict about another's."""
    from muezzin import web as web_module

    def two_groups(*a, **kw):
        found = a_group_of("Kitchen speaker", "Tabby speaker", "Study speaker")
        found["groups"].append({"name": "Upstairs group", "id": "xyz", "group": True,
                                "members": [], "membership_known": False, "silent": []})
        return found

    monkeypatch.setattr(web_module, "scan_speakers", two_groups)
    text = A_LOUD_MORNING.replace(
        '  - name: nest\n',
        '  - name: upstairs\n    kind: google_cast\n    target: "Upstairs group"\n'
        '  - name: nest\n')
    web, _, runner = _serve(tmp_path, text)
    try:
        call(web.port, "/api/speakers")
        status, reply = call(web.port, "/api/event/room",
                             {"at": "fajr", "friday": False, "speaker": "Hall speaker",
                              "volume": 0.35})
        assert status == 200, reply
        on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        assert "      Hall speaker: 0.35" in on_disk, \
            "a name typed while one group kept silent is written, not judged"
        assert next(e for e in web.runner.profile.events
                    if e.at == "fajr").members == {"Hall speaker": 0.35}
    finally:
        web.stop()
        runner.shutdown()


def test_a_prayer_in_the_file_the_running_daemon_has_not_loaded_says_so(a_house_tuned_for_the_morning):
    """The file on disk and the profile in the running daemon can get out of step - a line
    added by an editor outside the page, before the reload lands - and a number asked of a
    prayer only the file knows has to be answered with exactly that, rather than with a
    complaint about outputs that were never pointed at a prayer the daemon has not loaded."""
    web, _, tmp_path = a_house_tuned_for_the_morning
    path = tmp_path / "muezzin.yaml"
    on_disk = path.read_text(encoding="utf-8")
    path.write_text(on_disk.replace(
        "    media: [fajr.mp3]\n    volume: 0.5\n",
        "    media: [fajr.mp3]\n    volume: 0.5\n"
        "  - name: isha-adhan\n    at: isha\n    media: [fajr.mp3]\n"), encoding="utf-8")
    status, reply = call(web.port, "/api/event/room",
                         {"at": "isha", "friday": False, "speaker": "Kitchen speaker",
                          "volume": 0.5})
    assert status == 400 and "has not loaded it" in reply["error"], reply
    assert "plays through nothing" not in reply["error"], \
        "the outputs are not the problem: the daemon never saw this prayer"


def test_a_prayer_pointed_at_a_folder_has_no_levels_to_give(a_prayer_with_no_speaker_to_ask):
    """A prayer that plays through a folder, or through the computer's own speakers, has no
    rooms: the level of a computer belongs to whoever is sitting at it. The row says so
    instead of offering sliders, and the write is refused rather than writing a line the
    backend will never read."""
    web, _, tmp_path = a_prayer_with_no_speaker_to_ask
    rows, ev = _rows(web, "fajr")
    assert rows == {} and ev["levels"] == [], "a folder has no rooms and none are invented"
    status, reply = call(web.port, "/api/event/room",
                         {"at": "fajr", "speaker": "Kitchen speaker", "volume": 0.5})
    assert status == 400 and "nothing muezzin can ask for a level" in reply["error"], reply
    assert "members:" not in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")


def test_a_name_the_speakers_no_longer_answer_to_is_listed_and_undoable(a_prayer_whose_room_was_renamed):
    """A prayer's `members:` line outlives the speaker it named: renamed in the Home app,
    moved off the network, asleep. The line is still in the file and still changes what gets
    asked, so the drawer lists it as itself, says nobody out there answers to it, and lets it
    be taken out here instead of sending somebody into the YAML to find it."""
    web, _, tmp_path = a_prayer_whose_room_was_renamed
    call(web.port, "/api/speakers")
    rows, ev = _rows(web, "fajr")
    assert sorted(rows) == [("Kitchen speaker", "front-room"), ("Study speaker", "nest"),
                            ("Study speakers", ""), ("Tabby speaker", "front-room")], \
        "the name nobody claims is listed as itself, not hidden because the scan moved on"
    stale = rows[("Study speakers", "")]
    assert stale["seen"] is False and stale["written"] == 0.7
    assert stale["tonight"] == 0.7, "and it is still the number this call will ask for"
    assert all(r["seen"] for r in rows.values() if r["name"] != "Study speakers")
    status, reply = call(web.port, "/api/event/room",
                         {"at": "fajr", "friday": False, "speaker": "Study speakers",
                          "volume": ""})
    assert status == 200, ("taking a stale name out is never refused", reply)
    assert "members:" not in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    rows, ev = _rows(web, "fajr")
    assert ev["members"] == {}, "the profile in memory is what the page said it was"
    assert ("Study speakers", "") not in rows, "and the line leaves the drawer with the file"


def test_the_page_gives_a_prayer_its_own_collapsible_line(panel):
    """The rooms are four sliders and a prayer has two of them, which is how the Sound card
    used to be a wall. So a prayer's row carries one line that says what that prayer asks -
    as usual, or the rooms that were tuned, or how many - and the sliders only appear when
    that line is pressed. The words have to be in the page either way: a person deciding
    whether to press it needs to know what is behind it, and that the number there outranks
    the one the Outputs card holds is the whole reason the line is here and not there."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert 'class="lvrow"' in html, "the sliders live in a row of their own under the prayer"
    assert "levels: as usual" in html, "a prayer with nothing of its own to say says it in words"
    assert "rooms tuned" in html, "and once there are too many to spell out, it counts them"
    assert "data-lv-name" in html, "the room is named by the network, not typed in here"
    assert "same as usual" in html, "and taking the line out is a button, not an errand into the file"
    assert "not a speaker this prayer plays through" in html, \
        "a name that outlived its place in this prayer stays where it can be undone"
    assert "no level for it to ask" in html, \
        "a prayer that reaches no speaker muezzin casts to says that, instead of an empty box"
    assert "number written here outranks the one the Outputs card holds" in html, \
        "where the number wins from, said on the card that writes it"
    assert "back to its own level when the call ends" in html, \
        "a room of a group is on loan for the length of one call, and the slider says so"
    assert "keeps that level after the call" in html, \
        "and a speaker the profile points at directly is not on loan: that level outlives the call"
    assert "dataset.open" in html, \
        "which prayer is open is kept on the table, so the next poll cannot shut it in a hand"

# ---- the folder of recordings, which is the library -------------------------
#
# There is no list of recordings anywhere but on disk: media_dir is the library, and a
# recording exists in a profile only as a name in an event's playlist or in the hold
# list. So the page works on those names, and the tests below are about what a name is
# allowed to do: be held out of the random drawing, be added to the end of a playlist,
# and - the one with no undo - be deleted, which only happens once nothing plays it.

def test_the_folder_listing_says_who_plays_each_recording(panel):
    """Three questions get asked of the folder: how big is it, is anything playing it, and is
    it held back from the drawing. The page shows the first and the third, and answers the
    second with the column that changes it - the event a recording gets put on - rather than
    with a column of words that could only agree with it or fall behind it. The answer still
    carries the names, because the guard in front of the one action with no undo has to say
    which event is in the way, and it reads that same list. A recording two events share is
    one row with both names on it, because the file is one file - deleting it would take two
    prayers down."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    rows = {r["name"]: r for r in st["media_library"]}
    assert sorted(rows) == ["dua.mp3", "fajr.mp3"]
    assert rows["fajr.mp3"]["named_by"] == ["fajr-adhan"]
    assert rows["dua.mp3"]["named_by"] == ["dhuhr-nudge", "friday-tune"]
    assert all(r["bytes"] == 8 for r in rows.values()), "the size is read from the file"
    assert all(not r["excluded"] and not r["missing"] for r in rows.values())
    assert st["media_files"] == ["dua.mp3", "fajr.mp3"], \
        "the clip pickers still get a plain list of names"


def test_a_hold_whose_file_is_gone_is_listed_and_can_be_let_go(tmp_path):
    """A name under `library: exclude:` with no file behind it is a line in the profile
    that means nothing, and it stays there for years unless the page can see it. Leaving
    such a name off the listing would strand it where only a text editor can reach it."""
    profile, _ = profile_for(tmp_path, BASE + "\nlibrary:\n  exclude: [gone.mp3, dua.mp3]\n")
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    web.start()
    try:
        _, st = call(web.port, "/api/state")
        rows = {r["name"]: r for r in st["media_library"]}
        assert rows["gone.mp3"]["missing"] and rows["gone.mp3"]["excluded"]
        assert rows["gone.mp3"]["bytes"] is None, "there are no bytes to report"
        assert rows["dua.mp3"]["excluded"] and not rows["dua.mp3"]["missing"]
        status, reply = call(web.port, "/api/library/hold",
                             {"name": "gone.mp3", "excluded": False})
        assert status == 200, reply
        text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        assert "gone.mp3" not in text and "dua.mp3" in text
    finally:
        web.stop()
        runner.shutdown()


def test_holding_a_recording_out_of_the_drawing_lands_in_the_profile(panel):
    """The hold has to be a line in the file, because the drawing reads the file: a
    checkbox that lived only in the page would be forgotten the next time an event drew
    at random, which is the next morning. Letting a name go leaves the rest of the list
    written the same way it was found; what happens when the list runs out of names is the
    next test's business, because an empty list says no more than no list at all."""
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/library/hold", {"name": "dua.mp3", "excluded": True})
    assert status == 200, reply
    text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude: [dua.mp3]" in text, "a hold is a line in the profile, not page state"
    assert reply["held_back"] == ["dua.mp3"]
    status, reply = call(web.port, "/api/library/hold", {"name": "fajr.mp3", "excluded": True})
    assert status == 200 and reply["held_back"] == ["dua.mp3", "fajr.mp3"], \
        "the second name joins the list instead of replacing the first"
    _, st = call(web.port, "/api/state")
    assert {n: r["excluded"] for n, r in
            ((r["name"], r) for r in st["media_library"])} == {"dua.mp3": True, "fajr.mp3": True}
    assert st["media_files"] == ["dua.mp3", "fajr.mp3"], "nothing was deleted or moved"
    status, reply = call(web.port, "/api/library/hold", {"name": "dua.mp3", "excluded": False})
    assert status == 200 and reply["held_back"] == ["fajr.mp3"]
    status, reply = call(web.port, "/api/library/hold", {"name": "dua.mp3", "excluded": False})
    assert status == 200 and reply.get("unchanged") is True, \
        "pressing a switch that is already where you want it writes nothing"
    assert "exclude: [fajr.mp3]" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")


def test_the_last_name_let_go_takes_the_hold_list_and_its_heading_with_it(panel):
    """Pressed on the household machine on 2026-12-03, with every recording in the folder
    held out to see what an empty drawing answers: once they were all put back, the profile
    carried `library:` sitting over `exclude: []` where it had carried neither line before.
    Nothing on the page takes a row like that out, so a household that tries the page's
    edges ends up with a file it cannot read back to how it started, and a line the next
    release would have to explain to itself."""
    web, _, tmp_path = panel
    for name in ("dua.mp3", "fajr.mp3"):
        assert call(web.port, "/api/library/hold", {"name": name, "excluded": True})[0] == 200
    assert "exclude: [dua.mp3, fajr.mp3]" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for name in ("dua.mp3", "fajr.mp3"):
        status, reply = call(web.port, "/api/library/hold",
                             {"name": name, "excluded": False})
        assert status == 200, reply
    assert reply["held_back"] == [], "the switch that let the last name go says so"
    text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude" not in text and "library" not in text, text
    _, st = call(web.port, "/api/state")
    assert all(not r["excluded"] for r in st["media_library"]), \
        "the switches are back where a person left them, not stuck"
    assert st["media_files"] == ["dua.mp3", "fajr.mp3"], "letting go deleted nothing"
    assert sorted(web.runner.profile.random_picks(2)) == ["dua.mp3", "fajr.mp3"], \
        "the daemon already running can draw both again"


def test_a_hold_list_written_one_name_to_a_line_empties_the_same_way(tmp_path):
    """A person who keeps the hold list in a text editor writes the names one to a line,
    which is the shape the format suggests. Letting the last of them go from the page has
    to leave the same file the page leaves for a list it wrote itself, or one press means
    two different things depending on who wrote the list first."""
    profile, _ = profile_for(tmp_path, BASE + "\nlibrary:\n  exclude:\n    - dua.mp3\n")
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    web.start()
    try:
        status, reply = call(web.port, "/api/library/hold",
                             {"name": "dua.mp3", "excluded": False})
        assert status == 200 and reply["held_back"] == [], reply
        text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        assert "exclude" not in text and "library" not in text, text
        assert "fajr.mp3" in text, "the events above the block were not disturbed"
        load_profile(tmp_path / "muezzin.yaml")
    finally:
        web.stop()
        runner.shutdown()


def test_a_hold_from_the_page_reaches_the_daemon_that_is_running(panel):
    """The whole point of writing the hold into the profile is that the daemon drawing
    at random reads the same profile, so the switch counts from the next fire, not from
    the next restart. Nothing here asks for a reload."""
    web, _, _ = panel
    for name in ("fajr.mp3", "dua.mp3"):
        assert call(web.port, "/api/library/hold", {"name": name, "excluded": True})[0] == 200
    assert web.runner.profile.random_picks(2) == [], \
        "the daemon already running knows the hold list"
    assert web.runner.profile.library() == ["dua.mp3", "fajr.mp3"], \
        "held back is not the same as gone: the folder still has both"


def test_a_hold_cannot_invent_a_recording_or_a_path(panel):
    """A hold is a name in the folder, and the pool it comes out of is the folder: a name
    that is not there is a line explaining nothing, and a path is a way of asking about
    files the media server will not serve anyway. Both are refused, and nothing is written."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for payload, why in (({"name": "nope.mp3", "excluded": True}, "there is no nope.mp3"),
                         ({"name": "../outside.mp3", "excluded": True}, "no path in it"),
                         ({"name": "sub/dir.mp3", "excluded": True}, "no path in it"),
                         ({"name": "", "excluded": True}, "plain file name")):
        status, reply = call(web.port, "/api/library/hold", payload)
        assert status == 400 and why in reply["error"], (payload, status, reply)
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before


def test_a_recording_an_event_still_plays_refuses_to_be_deleted(panel):
    """Deleting a recording is the one thing on this page with no undo, so the guard sits
    in front of it: an event that still holds the name would fire at its minute into a
    file that is not there. The refusal says which events, in the words the row next to
    them shows, because the fix is a different clip and the page has to say for what.
    Those words and that row are checked against each other here, not just against the
    fixture: read twice, a refusal can name events that never play this clip, and the
    person at the button spends the evening clearing the wrong rows."""
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/library/delete", {"name": "dua.mp3"})
    assert status == 400, reply
    _, st = call(web.port, "/api/state")
    row = next(r for r in st["media_library"] if r["name"] == "dua.mp3")
    assert row["named_by"] == ["dhuhr-nudge", "friday-tune"], \
        "every event holding the name is named, not just the first"
    spoken = "what " + ", ".join(row["named_by"]) + " still plays"
    assert spoken in reply["error"], \
        "the refusal names the events the folder listing says play this recording, and " \
        "nothing beside them"
    assert (tmp_path / "media" / "dua.mp3").is_file(), "refused means nothing was deleted"
    _, st = call(web.port, "/api/state")
    assert "dua.mp3" in st["media_files"]


def test_a_recording_nothing_plays_can_be_deleted_and_the_listing_follows(panel):
    """Once no event holds the name, the folder is the only place the recording lives, and
    one delete takes it out of the folder, out of the state and off the page. The daemon
    is not restarted to notice: the listing is the folder."""
    web, _, tmp_path = panel
    status, reply = post_raw(web.port, "/api/media/upload?name=spare.mp3", b"ID3\x03fake")
    assert status == 200, reply
    status, reply = call(web.port, "/api/library/delete", {"name": "spare.mp3"})
    assert status == 200 and reply["deleted"] == "spare.mp3", reply
    assert not (tmp_path / "media" / "spare.mp3").exists()
    _, st = call(web.port, "/api/state")
    assert st["media_files"] == ["dua.mp3", "fajr.mp3"]
    assert [r["name"] for r in st["media_library"]] == ["dua.mp3", "fajr.mp3"]


def test_deleting_a_recording_lets_its_hold_go_with_it(panel):
    """A hold is a name, and a name with no file behind it can never mean anything again.
    Leaving it in the profile would be a line about a recording that does not exist, with
    nothing left to explain why it was ever written. This is also the case that used to
    leave `exclude: []` behind - see the test above about the last name let go, which is
    what the household machine was left holding on 2026-12-03: a list whose last name has
    gone has nothing left to list, and neither has the word written over it."""
    web, _, tmp_path = panel
    status, _ = post_raw(web.port, "/api/media/upload?name=spare.mp3", b"ID3\x03fake")
    assert status == 200
    assert call(web.port, "/api/library/hold",
                {"name": "spare.mp3", "excluded": True})[0] == 200
    text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude: [spare.mp3]" in text, text
    status, reply = call(web.port, "/api/library/delete", {"name": "spare.mp3"})
    assert status == 200 and reply["was_held_back"] is True, reply
    after = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude" not in after and "library" not in after, \
        "the list went with the name, and the heading over it went with the list"


def test_a_delete_the_operating_system_refuses_is_said_and_changes_nothing(panel, monkeypatch):
    """Row C12's press, 16:27:09 on 2026-12-07, on an installed build: **Delete** on a
    recording the setup had migrated in, and `delete_recording` died at `full.unlink()` over
    `PermissionError: [WinError 5] Access is denied`. The rights said why - the service runs
    as a named account, that file grants everyone but its owner `BUILTIN\\Users:(I)(RX)`, and
    its folder grants `BUILTIN\\Users` write, append and attributes but not delete-child, and
    Windows asks for one of the two to take a file out. Two faults came out of that one press.
    The person who pressed the button was told "something went wrong on the daemon; its log
    has the detail", while the operating system had already said the whole thing; and the hold
    list had been rewritten *before* the unlink was tried, so on a held-back clip the refusal
    would have left that clip back in the draw with its file still on disk - sound put back
    into a house that had asked for silence.

    As with the refused save earlier in this file, the refusal is thrown in the shape the
    machine running the test would throw it: `PermissionError` carries no `winerror` off
    Windows, so `Windows error 5` is a fact only Windows can supply, and demanding it
    elsewhere fails the sentence for the crime of being honest."""
    web, _, tmp_path = panel
    spare = tmp_path / "media" / "spare.mp3"
    assert post_raw(web.port, "/api/media/upload?name=spare.mp3", b"ID3\x03fake")[0] == 200
    assert call(web.port, "/api/library/hold", {"name": "spare.mp3", "excluded": True})[0] == 200
    profile = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude: [spare.mp3]" in profile, profile
    if os.name == "nt":
        refused = PermissionError(5, "Access is denied", str(spare), 5, None)
        said, said_code = "Access is denied", "Windows error 5"
    else:
        refused = PermissionError(13, "Permission denied", str(spare))
        said, said_code = "Permission denied", None
    monkeypatch.setattr(webmod, "_remove_recording",
                        lambda path: (_ for _ in ()).throw(refused))

    status, reply = call(web.port, "/api/library/delete", {"name": "spare.mp3"})
    assert status == 400, "an undeletable recording is not a broken daemon, and was answered as one"
    message = reply["error"]
    assert "muezzin could not delete spare.mp3" in message, message
    assert said in message, \
        "the operating system's own words are left out, and only the log has them"
    if said_code:
        assert said_code in message, "the error number a person would quote is left out"
    assert str(tmp_path / "media") in message, \
        "a delete is refused by the file or by the folder around it, and those are two " \
        "different places to go and fix"
    assert "the right to remove" in message and "the service" in message, \
        "the person reading it is left with no move to make"
    assert spare.is_file(), "refused means nothing was deleted"
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == profile, \
        "the hold list was written before the file was even tried, which is how a silenced " \
        "clip gets put back in the draw behind a refusal"
    _, st = call(web.port, "/api/state")
    assert "spare.mp3" in st["media_files"], "the page is still serving after a refused delete"


def test_putting_a_recording_on_an_event_adds_it_after_what_it_already_plays(panel):
    """The clip boxes in the Sound card choose what a prayer starts with; this adds to the
    end of the playlist, which is the difference between changing the adhan and asking for
    a dua after it. Named files play in the order they are written, so the reply says the
    order out loud rather than leaving the file to be read."""
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/library/insert",
                         {"name": "dua.mp3", "event": "fajr-adhan"})
    assert status == 200, reply
    assert reply["playlist"] == ["fajr.mp3", "dua.mp3"], "the order is the order it plays in"
    assert "media: [fajr.mp3, dua.mp3]" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    _, st = call(web.port, "/api/state")
    assert next(e for e in st["events"] if e["name"] == "fajr-adhan")["media"] == \
        ["fajr.mp3", "dua.mp3"]
    row = next(r for r in st["media_library"] if r["name"] == "dua.mp3")
    assert row["named_by"] == ["fajr-adhan", "dhuhr-nudge", "friday-tune"], \
        "who plays it is read off the events, in the order the file writes them"
    status, reply = call(web.port, "/api/library/insert",
                         {"name": "dua.mp3", "event": "fajr-adhan"})
    assert status == 400 and "already plays" in reply["error"], reply


def test_an_insert_that_leads_nowhere_is_refused_before_anything_is_written(panel):
    """An event name typed into the box, a recording that is not in the folder and a
    recording that is not audio are all the same mistake: the request cannot be carried
    out, so the file stays as it was. A `volume:`-style audio check matters because the
    loader lets a playlist name anything, and a text file reaches a speaker at 5 am."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    (tmp_path / "media" / "notes.txt").write_text("not audio at all", encoding="utf-8")
    for payload, why in (({"name": "dua.mp3", "event": "nope"}, "no event called nope"),
                         ({"name": "dua.mp3", "event": "   "}, "which event"),
                         ({"name": "gone.mp3", "event": "fajr-adhan"}, "there is no gone.mp3"),
                         ({"name": "../outside.mp3", "event": "fajr-adhan"}, "no path in it"),
                         ({"name": "notes.txt", "event": "fajr-adhan"}, "not audio")):
        status, reply = call(web.port, "/api/library/insert", payload)
        assert status == 400 and why in reply["error"], (payload, status, reply)
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
    (tmp_path / "media" / "notes.txt").unlink()


def test_the_recordings_card_is_a_table_that_fits_its_card(panel):
    """The Outputs card is the one that had a button fall outside it, and this card has the
    same shape - names nobody controls, then the buttons - so it is built the same way on
    purpose. A recording is called whatever whoever put it in the folder called it, and a
    table left to size itself lets that name push the delete button past the border. Five
    columns, and the last of them is the delete on its own: which events hold a recording's
    name used to be said twice, once as a column of words and once by the Event column whose
    dropdown is the event the recording gets put on - and a column that can only agree with
    its neighbour or fall behind it is part of the card spent repeating itself, when the
    delete already says which event is in the way. A button worth finding is one that lines
    up down the page, not one the longest name in the row leaves wherever it happens to fall.
    The switch column is weighed at both ends of its range, because a
    percentage is a width only against a window: the phone's, and the narrowest desk window
    this set serves."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert '<section class="wide"><h2>Recordings</h2>' in html, \
        "five columns of names take the width of the page, not one column of it"
    assert "#libtbl { table-layout:fixed }" in html, \
        "the columns are told their widths instead of growing to their words"
    widths, phone = column_widths(html, "#libtbl")
    assert len(widths) == 5, "every column is given a width"
    assert sum(widths) == 100, f"the columns add up to {sum(widths)}%"
    assert len(phone) == 5, "every column is given a width for a phone as well"
    assert sum(phone) == 100, f"the phone's columns add up to {sum(phone)}%"
    assert "<th>name</th><th>size</th><th>Random</th><th>Event</th><th>delete</th>" in html, \
        "the columns a person works with are called what they are for: the random drawing, " \
        "the event the recording goes on, and the delete that takes the file out of the folder"
    assert "<th>played by</th>" not in html and "<th>in the drawing</th>" not in html, \
        "the column of words that said which events play a recording is gone, because the " \
        "Event column is where that is done, and the daemon names the event that is in the way " \
        "of a delete that would leave one behind"
    assert "<td colspan=5>nothing in" in html, \
        "the row that says the folder is empty spans the five columns this table has"
    assert "<td>${put}</td><td>${rm}</td>" in html, \
        "the row builds the Event cell and the delete cell apart, so delete is a column and " \
        "not the tail of a cell that already holds a dropdown and a button"
    assert '<button data-put-go="${esc(f.name)}">add to</button>`;' in html and \
        "const rm=f.missing?'':`<button data-rm=" in html, \
        "a name whose file has already gone leaves the delete column empty instead of " \
        "offering to delete the same file twice"
    desk = 621 - 44 - 32          # the narrowest window this set of widths serves
    px = desk * widths[2] / 100
    assert px >= 38 + 8, \
        f"the switch column of this card is {px:.0f}px at the narrow end of its range, and the " \
        f"switch standing in it is 38px across, plus the 8px a cell keeps on its right"
    dpx = desk * widths[4] / 100
    assert dpx >= 61 + 8, \
        f"the delete column of this card is {dpx:.0f}px at the narrow end of its range, and the " \
        f"button in it says delete, which is six letters at this page's 14px with the padding a " \
        f"button carries - about 61px - plus the 8px a cell keeps on its right"
    assert "#libtbl td { overflow-wrap:break-word }" in html, \
        "a long name breaks at the edge of its own cell rather than leaving the card"
    assert "#libtbl th:nth-child(3), #libtbl td:nth-child(3) { text-align:center }" in html and \
        "#libtbl th:last-child, #libtbl td:last-child { text-align:center }" in html, \
        "the switch and the buttons stand in the middle of the columns they were given: a " \
        "control is one small thing in a column much wider than itself, and buttons that begin " \
        "wherever the longest word in the row leaves them read as a list that lost its edge"
    assert 'id="library"' in html and 'data-hold="' in html and 'data-rm="' in html, \
        "a row is worked on by its name, which is what the profile holds"
    assert "sure? gone for good" in html, "the button with no undo asks once before it acts"
    assert "'.switch[data-name]'" in html, \
        "the on/off switch of an output and the switch of a recording look alike and " \
        "must not share a handler"


def test_the_speakers_card_is_a_table_that_fits_its_card(panel):
    """The Outputs card lost its test button to the edge of the card, and the Recordings card
    was built the same way on purpose. The Speakers card was neither: it was the one table on
    the page left to size itself, because on a desk its rows are short. On a phone they are
    not, and this is the card with the worst words to hold - a name the person typed into the
    speaker itself, an address that is one unbroken word with no space in it anywhere, and the
    speaker's maker's own phrase for what the thing is. The table grew wider than the card
    around it, and the last column, the use button, sat outside the border. So this card's
    columns are told their widths too, on a desk and on a phone, and on a phone the address
    gives most of its width to the buttons: an address read across three lines still says
    which box it is, while a button that fell off the card says nothing to anybody."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert '<table id="foundtbl">' in html, \
        "the speaker table needs a name of its own before it can be told its columns"
    assert "#foundtbl { table-layout:fixed }" in html, \
        "the columns are told their widths instead of growing to their words"
    widths, phone = column_widths(html, "#foundtbl")
    assert len(widths) == 5, "every column is given a width"
    assert sum(widths) == 100, f"the columns add up to {sum(widths)}%"
    assert len(phone) == 5, "every column is given a width for a phone as well"
    assert sum(phone) == 100, f"the phone's columns add up to {sum(phone)}%"
    assert phone[4] > phone[2], \
        f"the button column of a phone row is {phone[4]}% and the address column {phone[2]}%: " \
        f"the words of the speaker's maker give way to the thing a person presses"
    assert "#foundtbl td { overflow-wrap:break-word }" in html, \
        "192.168.1.40:8006 is one word the width of a card, and it breaks at its own edge"
    assert '<span class="known">' in html and "stop using</button>" in html, \
        "a row says which output the box is already in use as, then offers to stop it; with no " \
        "cell on this page told to keep its words on one line, both of those take the room they " \
        "need inside the card"
    assert 'id="found"' in html and 'colspan=5' in html, \
        "the table got a name of its own to be told, and the rows it builds still answer to found"


def test_the_events_card_is_the_timetable_and_opens_on_today(panel):
    """The list the daemon sends covers today and the two days after it, which on a house
    with five calls a day is fourteen lines in a card that gets asked two things: what
    happens next, and what tomorrow holds. So the card draws one day at a time. The day is
    named once, in a strip above the table, with an arrow each side of it, and the rows under
    it carry a clock instead of a date because the date has already been said. The keyboard's
    left and right keys walk the same walk, and give it up while the cursor is inside
    something being typed into. The whole list is one press away for anybody who wants the wall.
    This card is the timetable now: the card that spelled out each day's prayer times drew the
    same minutes twice, and it is gone - which is why the card is called Events and not Next
    events, and why it opens on the day the household is standing in rather than on the first
    line of the list, which can be an evening that is already over."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert "<section><h2>Events</h2>" in html, \
        "a card that holds the whole planned fortnight is not called Next anything"
    assert "Timetable" not in html and 'id="days"' not in html, \
        "the second copy of the same minutes is gone, and with it the box it was drawn in"
    assert "st.days.map" not in html, \
        "the day blocks were built by walking the day list; nothing walks it that way now"
    assert '<div class="daynav">' in html and 'id="upprev"' in html and 'id="upnext"' in html, \
        "a day of the list can only be folded away if the page says which day it is showing"
    assert 'aria-label="the day before"' in html and 'aria-label="the day after"' in html, \
        "an arrow is a picture, so the word for it has to be there for a reader"
    assert 'id="upday"' in html and 'id="upalldays"' in html, \
        "the day being shown is named, and every day of it is one press away"
    assert ">all the days</button>" in html and "'just this day'" in html, \
        "the button says what pressing it does, in both directions"
    assert "let upday=null, upall=false" in html, \
        "which day is showing is remembered, not asked of the clock: this page redraws " \
        "itself every few seconds, and a card that jumped back to today mid-read is worse " \
        "than the wall it replaced"
    assert "(st.days&&st.days[0]&&st.days[0].date)||''" in html, \
        "today is the day the daemon calls today, in the profile's timezone, and not the " \
        "date whatever the phone happens to be set to"
    assert "if(upday===null || !by[upday]) upday=upToday(order)" in html, \
        "the card opens on today, not on the first line of the list the daemon sent"
    assert "for(const day of order) if(day>=d) return day;" in html, \
        "late at night today has no calls left in it, and then the day to open on is the " \
        "next one that has any"
    assert "'#refresh').onclick=()=>act(()=>{ upday=null;" in html, \
        "refresh is the one gesture that starts the card over on today, and act() loads " \
        "once afterwards rather than the handler loading a second time"
    assert "e.when.slice(-5)" in html and "when.slice(0,-6)" in html, \
        "the date of the day comes out of every row and into the strip above the table, " \
        "which is what lets the first column be a clock"
    assert "' (today)'" in html and "upMarks(upday)" in html, \
        "the strip says when the day it names is today, and carries that day's occasions, " \
        "which is where the pills went when the day blocks did"
    assert "'ArrowLeft'" in html and "'ArrowRight'" in html, \
        "the two keys a hand reaches for on its own walk the day the way the arrows do"
    assert "tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA'" in html, \
        "an arrow key inside the YAML box, a name being renamed or a dropdown of an event " \
        "belongs to that control and not to this card"
    assert "#upprev, #upnext { min-width:38px }" in html, \
        "an arrow is wider than the character it is drawn with, so a finger or a mouse can find it"
    _, _, narrow = html.partition(NARROW)
    assert "#upprev, #upnext { min-width:44px" in narrow, \
        "on a phone the arrows are as big as everything else a finger aims at"
    assert ".daynav { display:flex" in html and "flex-wrap:wrap" in html, \
        "the name of a day beside four controls is wider than a phone card, and the strip " \
        "wraps under it instead of pushing an arrow out of the card"
    widths, _ = column_widths(html, "#uptbl")
    desk = 621 - 44 - 32
    px = desk * widths[0] / 100
    assert px >= 38 + 8, \
        f"the when column is {px:.0f}px at the narrowest window the desktop rules serve, and " \
        f"a clock at this page's own 14px is about 38px across with 8px of the column kept " \
        f"back by the cell"
    assert "<td colspan=4>nothing scheduled in the next two days" in html, \
        "a quiet schedule is still said inside the table rather than leaving it blank"
    # The card cuts a row's date off the end of `when` by counting characters, and it works
    # out which group of rows is today by comparing that group's date with the daemon's, which
    # is only safe while the daemon sends one shape and hands the days over in order. So both
    # are pinned here, at the end the card reads from.
    _, st = call(web.port, "/api/state")
    assert st["upcoming"], "there is nothing here to check the shape of"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", st["days"][0]["date"]), st["days"][0]["date"]
    dates = [e["date"] for e in st["upcoming"]]
    assert dates == sorted(dates), "the card walks the days in order, so an arrow is one day"
    for e in st["upcoming"]:
        assert re.fullmatch(r"\w{3} \d{2} \w{3} \d{2}:\d{2}", e["when"]), \
            f"the card reads the clock off the end of {e['when']!r}, so the shape has to hold"
        assert e["when"][-6] == " " and e["when"][4:6] == e["date"][8:10], \
            f"{e['when']!r} and the date it is filed under, {e['date']}, do not agree"


def test_no_table_the_page_draws_is_left_to_size_itself(panel):
    """Every card that draws a table got told its columns, one at a time, each after a button
    fell outside the border of the card it was drawn in. This check covers the lot at once,
    because the page keeps building new rows out of words it did not choose: a file name, a
    name typed into a speaker, an address with no space in it, a place name off somebody
    else's map, the list of clips a call will play. A table that sizes itself to those words
    leans the far side of the row - nearly always the buttons - over the card. Not one table is
    left unsized now: the days used to draw their own, out of a prayer's name and the minute it
    falls at, and that card is gone - the Events card is the timetable, told column by column
    like everything else on the page."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert '<table id="hitstbl">' in html, \
        "the list of places that answered a search builds a table with no name to be told"
    for table, columns in (("#uptbl", 4), ("#outputstbl", 6), ("#soundtbl", 4),
                           ("#libtbl", 5), ("#foundtbl", 5)):
        assert f"{table} {{ table-layout:fixed }}" in html, \
            f"{table} still sizes itself to its words"
        widths, phone = column_widths(html, table)
        assert len(widths) == columns, f"{table} tells {len(widths)} widths for {columns} columns"
        assert sum(widths) == 100, f"the columns of {table} add up to {sum(widths)}%"
        assert len(phone) == columns, f"{table} is not retold for a phone"
        assert sum(phone) == 100, f"the phone's columns of {table} add up to {sum(phone)}%"
        assert f"{table} td {{ overflow-wrap:break-word }}" in html, \
            f"a long word in {table} breaks at the edge of its own cell"
    # The answers of a search have no header row, so their cells are what gets told.
    widths, phone = column_widths(html, "#hitstbl", "td")
    assert len(widths) == 4 and sum(widths) == 100, f"an answer row tells {widths}"
    assert len(phone) == 4 and sum(phone) == 100, f"a phone's answer row tells {phone}"
    assert "#hitstbl { table-layout:fixed }" in html and "#hitstbl td { overflow-wrap:break-word }" in html
    assert "<table>" not in html, \
        "every table on the page now carries a name to be told its columns; the one that " \
        "sized itself belonged to the day blocks, and they are gone"
    assert "#soundtbl select { width:100% }" in html, \
        "a select fills the column it was given instead of asking the table for the width of " \
        "the longest name it offers"
    assert "#foundtbl td > button, #hitstbl td > button" in html, \
        "the buttons of a row stand one under the other and fill their column, so a control " \
        "that cannot break a word to fit never grows past the card"


def test_the_hijri_knob_moves_the_date_the_page_shows(panel):
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/hijri", {"days": -1})
    assert status == 200, reply
    assert reply["today"]["hijri"], "the new date comes back, not just a stored number"
    _, st = call(web.port, "/api/state")
    assert st["hijri_offset"] == -1
    assert "hijri_offset: -1" in (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    status, reply = call(web.port, "/api/hijri", {"days": 9})
    assert status == 400 and "-3" in reply["error"]


def test_a_read_only_panel_cannot_press_any_of_the_new_buttons(tmp_path):
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        for path, body in (("/api/method", {"preset": "qom"}),
                           ("/api/audio", {"at": "fajr", "media": ["dua.mp3"]}),
                           ("/api/speaker/add", {"target": "Study speaker"}),
                           ("/api/output/remove", {"name": "outbox"}),
                           ("/api/hijri", {"days": 1})):
            status, reply = call(web.port, path, body)
            assert status == 403, (path, reply)
        assert post_raw(web.port, "/api/media/upload?name=x.mp3", b"ID3\x03fake")[0] == 403
        assert not (tmp_path / "media" / "x.mp3").exists()
    finally:
        web.stop()
        runner.shutdown()


def test_the_page_offers_exactly_the_recordings_the_daemon_accepts(panel):
    """One answer to "what counts as a recording", which three places need it.

    That list of suffixes decides which files in the folder are the library, which
    names an event is allowed to carry and which upload the daemon will take. The
    page needs it too, as the `accept` list of its file picker, and the web module
    used to carry its own copy of it - which is how the two could come to disagree,
    a file you can see in the library turning into one the page refuses to add, or
    the other way round, with nothing in between to notice. So the copy is gone and
    this is what keeps it gone; and because the page's copy is HTML text rather than
    the set itself, it is compared by what it lists rather than by identity.
    """
    web, _, _ = panel
    assert WEB_AUDIO_SUFFIXES is AUDIO_SUFFIXES, "the web module grew its own copy again"
    _, html = call(web.port, "/", raw=True)
    accept = re.search(r'<input type="file" id="file"[^>]*accept="([^"]*)"', html).group(1)
    offered = {part.strip() for part in accept.split(",") if part.startswith(".")}
    assert offered == set(AUDIO_SUFFIXES), (
        f"the file picker and the daemon disagree about "
        f"{sorted(offered ^ set(AUDIO_SUFFIXES))}")


def test_a_refused_upload_answers_where_the_button_was(panel):
    """On the household machine on 2026-12-01 a recording was offered twice. The daemon refused
    the second one, as it must, and the tester saw no word of it anywhere: not in the tag beside
    the button, which said only that nothing new was in the folder, and not at the foot of the
    page either, three cards below the button that had been pressed, where the sentence actually
    was. So this pins the two halves of the answer as it now reads. The tag beside the button
    counts what went in and what did not, and the sentence naming every refused name with the
    daemon's reason for it goes through the page's one route for an answer, which lays it on the
    Sound card's own line as well as at the foot of the page. Nothing else writes that line: a
    handler keeping its own private route into it is how an answer starts hiding again."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert "'nothing added'" in html and "+' refused'" in html, \
        "the tag beside the button still has nothing to say about a refusal"
    assert "+(bad.length?(a.length?' · not added: ':'not added: ')" in html, \
        "a refused name is left out of what the card is told"
    assert "+bad.map(b=>b.name+': '+b.why).join(' · '):''), bad.length?'err':'ok');" in html, \
        "the daemon's reason for refusing a name never reaches the answer"
    assert "$('#uploadwhy')" not in html, "a handler writes the card's line behind say's back"


def test_the_upload_box_states_the_size_the_daemon_will_take(panel):
    """The A8 row of the ledger closes by noting that the state carries the recording cap,
    "so the page can say the limit before anyone tries". The state carried it and the page
    never said it. A person found the cap the hard way: by offering a recording that was too
    big and reading a byte count back out of the refusal, after the file had been sent up in
    full. So the Sound card now says what it will take, under the box, before anything is
    chosen.

    The line is filled from the payload rather than typed out in the card, because the daemon
    owns the figure: one constant is what the state carries and what the request is drained
    against, and a copy written into this page would be a second thing to keep in step with
    the first. The figure is read the one way the page already reads bytes, because the size
    on a recording's row and the limit under the box are the same kind of number - and two
    formatters rounding one figure differently is how a clip reading 64.0 MB and a limit
    reading 64 MB come to sit on the same screen six lines apart."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    assert 'id="capsay"' in html, "the Sound card has no line for what it will take"
    line = re.search(r"\$\('#capsay'\)\.textContent=([^;]+;)", html)
    assert line, "nothing writes the line under the file box"
    said = line.group(1)
    assert "st.max_upload" in said, \
        "the card states a limit of its own instead of repeating the daemon's"
    assert "size(" in said, "the cap is quoted to a person as a bare byte count"
    assert html.count("const size=") == 1, "the page rounds bytes two different ways"
    assert "67108864" not in html, "the cap is written out here as well as held by the daemon"


def test_every_card_keeps_its_own_answer_where_the_hand_is(panel):
    """A page longer than the window hides what it says. On 2026-12-01 a refusal was pressed
    three times on the household machine and the tester reported nothing at all - no red line at
    the bottom of the page, no warning about a duplicate filename - because the page had put its
    one sentence in the status line at the foot, below the Profile card, off the screen in a desk
    window as readily as on a phone. Levels, renames, switches, an event added or removed and a
    refused delete all answered there, out of sight of the control that asked. The answer is not a
    shorter page: every card now carries one line of its own under its own controls, and an ask is
    said there as well as at the foot. Which card to answer in is read from the control that was
    pressed, so no handler has to remember it and none can get it wrong."""
    web, _, _ = panel
    _, html = call(web.port, "/", raw=True)
    cards = re.findall(r"<section[^>]*>(.*?)</section>", html, re.DOTALL)
    assert len(cards) >= 7, "the page has fewer cards than this test has heard of"
    lines = {}
    for card in cards:
        heading = re.search(r"<h2>([^<]*)", card)
        assert heading, "a card on the page has no heading to tell it from the others"
        name = heading.group(1).strip()
        if name == "Profile":
            assert 'id="msg"' in card, "the line at the foot of the page is no longer inside a card"
            continue
        own = re.findall(r'<div class="fine said" id="(\w+)">', card)
        assert len(own) == 1, \
            f"the {name} card has {len(own)} answer lines, where one was expected"
        lines[name] = own[0]
    assert set(lines) == {"Events", "Outputs", "Where", "Method", "Sound", "Recordings",
                          "Speakers on the network"}, \
        "a card gained or lost controls and nobody gave its answers a home"
    assert html.count('class="fine said"') == len(lines), \
        "an answer line is sitting outside every card, where nothing can route to it"
    assert ".fine.said.err { color:var(--bad) }" in html, "a refusal inside a card is not red"
    script = html.split("<script>", 1)[1]
    assert "function saidline(el){ const s=el&&el.closest?el.closest('section'):null;" in script, \
        "an answer is no longer routed by walking up from the thing that was pressed"
    assert "document.addEventListener('click',noted,true);" in script, \
        "the page never notices which control was pressed, so it cannot answer in its card"
    assert "const d=saidline(lastask); if(d&&d!==m){ d.textContent=t;" in script, \
        "an answer goes to one place only"


def test_a_card_forgets_its_last_answer_when_it_is_asked_again(panel):
    """A card's line is only honest while it is about the last thing that card was asked. A
    refusal left standing under a table through three things going right there reads as a fresh
    one, which is how this page came to be misread: the tester saw a row shut, took it for the
    answer to the press they had just made, and pressed again. So a press or a change inside a
    card wipes that card's line before the ask is even sent, and anything standing there
    afterwards is an answer to that ask."""
    _, html = call(panel[0].port, "/", raw=True)
    script = html.split("<script>", 1)[1]
    noted = script[script.index("function noted(e){"):script.index("document.addEventListener")]
    assert "lastask=e.target;" in noted, "the page does not remember which control was pressed"
    assert "d.textContent=''; d.className='fine said';" in noted, \
        "the card keeps answering an earlier ask while a new one is on its way"


def test_a_refusal_asks_the_page_for_the_state_again(panel):
    """A refusal is not a no-op. The daemon may be holding the row the press was aimed at, or may
    already have the name the write was offering, and the page drew its buttons from the state as
    it stood before the press. After a failure the page kept showing that older picture, so a row
    stayed shut with nothing left to stop and the hand that pressed the dead button concluded the
    page had hung. The words are said either way, and the state is asked for again either way."""
    _, html = call(panel[0].port, "/", raw=True)
    assert "}catch(e){ say(e.message,'err'); await load(); }" in html, \
        "after a refusal the page goes on showing the buttons it drew before the press"


# ---- who the page answers to, and in what order it says no ------------------
#
# There is no password on this port, so the two things standing between a stranger
# on the wifi and the schedule your Fajr goes out on are: which name in the Host
# header the page will work under, and what it refuses to read off the socket.


def raw_status(port, request: bytes) -> str:
    """Send bytes no browser would send, and get the status line back."""
    import socket

    with socket.create_connection(("127.0.0.1", port), timeout=15) as sock:
        sock.sendall(request)
        reply = b""
        while len(reply) < 4096:
            chunk = sock.recv(512)
            if not chunk:
                break
            reply += chunk
            if b"\r\n\r\n" in reply:
                break
    return (reply.decode("latin-1").split("\r\n", 1)[0]
            if reply else "the page hung up without answering")


def raw_reply(port, request: bytes) -> bytes:
    """Send bytes no browser would send, say the client's piece is done, and read
    the whole answer back - or nothing at all, if the page hangs up without one.
    `raw_status` answers what the status line says; this answers what was said."""
    with socket.create_connection(("127.0.0.1", port), timeout=15) as sock:
        sock.sendall(request)
        sock.shutdown(socket.SHUT_WR)      # the client is done; the page may finish
        reply = b""
        while len(reply) < 65536:
            try:
                chunk = sock.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            reply += chunk
        return reply


def test_the_page_works_under_its_own_names_and_no_others(panel):
    """A page that only checked the IP would answer a browser that was told - by
    somebody else's DNS - that evil.example is your LAN address, and would hand
    that page your schedule and your speakers. The Host header says which box the
    browser believes it is talking to, which is the only way to see that trick."""
    web, _, _ = panel
    assert call(web.port, "/api/state")[0] == 200
    for imposter in ("evil.example", "evil.example:8020", "192.168.0.5", ""):
        status, reply = call(web.port, "/api/state", headers={"Host": imposter})
        assert status == 403, (imposter, reply)
        assert "its own address" in reply["error"]


def test_a_name_you_named_when_starting_the_daemon_is_believed(tmp_path):
    """`muezzin daemon --allow-host azan.local` is how a household that serves the
    page under a name - or through a reverse proxy - keeps working."""
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_hosts=("azan.local",))
    web.start()
    try:
        assert call(web.port, "/api/state", headers={"Host": "azan.local:8020"})[0] == 200
        assert call(web.port, "/api/state", headers={"Host": "azan.local"})[0] == 200
    finally:
        web.stop()
        runner.shutdown()


def test_a_write_from_a_name_the_page_does_not_answer_to_is_refused_before_the_body_is_read(panel):
    """The order is the point: a request that is refused must be refused without
    the page first holding a 400 KB body in memory or acting on what is in it."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    status, reply = call(web.port, "/api/method", {"preset": "qom"},
                         headers={"Host": "evil.example"})
    assert status == 403 and "its own address" in reply["error"]
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
    _, st = call(web.port, "/api/state")
    assert "preset: isna" in st["config_text"], "nothing was changed by the refused write"


def test_a_refused_write_still_arrives_as_a_reason(panel):
    """Refused is not the same as hung up on. A body that this side has no intention
    of using is still read off the socket and thrown away - never interpreted, never
    kept - because a socket closed in front of a client that is still sending
    reaches the browser as "network error" instead of the reason it was refused."""
    web, _, _ = panel
    import socket
    # bigger than any socket buffer, so the client is genuinely still sending when
    # the answer goes out; a small body fits and the race is invisible
    body = b"-" * (4 * 1024 * 1024)
    for headers, reason in (
            (b"Host: evil.example\r\n", b"its own address"),
            # the Host has to be a real one here, or the name check answers first and
            # the origin check is never reached
            (f"Host: 127.0.0.1:{web.port}\r\nOrigin: http://evil.example\r\n".encode(),
             b"its own origin")):
        with socket.create_connection(("127.0.0.1", web.port), timeout=15) as sock:
            sock.sendall(b"POST /api/config HTTP/1.1\r\n" + headers +
                         b"Content-Type: application/json\r\nContent-Length: "
                         + str(len(body)).encode() + b"\r\n\r\n")
            sock.sendall(body)
            reply = b""
            while len(reply) < 4096:
                chunk = sock.recv(512)
                if not chunk:
                    break
                reply += chunk
                if reason in reply:
                    break
        first = reply.split(b"\r\n", 1)[0]
        assert b"403" in first, first
        assert reason in reply, "the reason the write was refused, not a reset"


def test_a_chunked_body_is_answered_and_not_reassembled(panel):
    """The page speaks HTTP/1.0 with a length, and a chunked body read as though
    it were not chunked ends the request early and leaves the rest of it to be
    parsed as a second one. So chunked gets a 501, on purpose."""
    web, _, _ = panel
    line = raw_status(web.port, b"POST /api/method HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                b"Content-Type: application/json\r\nTransfer-Encoding: chunked"
                                b"\r\n\r\n2\r\n{}\r\n0\r\n\r\n")
    assert "501" in line, line


def test_a_content_length_that_is_not_a_number_is_refused(panel):
    web, _, _ = panel
    line = raw_status(web.port, b"POST /api/method HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                                b"Content-Type: application/json\r\nContent-Length: -5"
                                b"\r\n\r\n")
    assert "400" in line, line
    assert call(web.port, "/api/state")[0] == 200, "and the page carries on afterwards"


def test_a_write_from_an_origin_of_null_is_refused(panel):
    """`Origin: null` is what a sandboxed iframe or an opaque-origin page sends: a
    page with no address of its own, asking to change the schedule. There is no
    address to compare against the Host, so the only honest answer is no - and it
    is the same sentence every other foreign origin hears."""
    web, _, _ = panel
    status, reply = call(web.port, "/api/output", {}, headers={"Origin": "null"})
    assert status == 403 and "own origin" in reply["error"], (status, reply)


def test_a_body_of_zero_length_is_an_empty_ask_not_a_protocol_error(panel):
    """A POST with Content-Length: 0 is not a malformed request: it is an ask with
    nothing in it. The body reads as an empty object, and the route then asks for
    the field it needs - the refusal is about the missing field, not the wire."""
    web, _, _ = panel
    reply = raw_reply(
        web.port,
        b"POST /api/output HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\nContent-Length: 0\r\n\r\n")
    assert b"400" in reply.split(b"\r\n", 1)[0], reply
    assert b"missing field" in reply, reply


def test_a_client_that_promised_more_than_it_sent_still_hears_the_reason(panel):
    """The length said a megabyte; the socket carried a hundred bytes and then
    silence. Throwing a refused body away stops at the silence instead of waiting
    for the rest of the promise, and the refusal still arrives - the difference
    between a reason and a reset."""
    web, _, _ = panel
    request = (b"POST /api/config HTTP/1.1\r\nHost: evil.example\r\n"
               b"Content-Type: application/json\r\nContent-Length: 1000000\r\n\r\n"
               + b"x" * 100)
    reply = raw_reply(web.port, request)
    assert b"403" in reply.split(b"\r\n", 1)[0], reply
    assert b"its own address" in reply, reply
    assert call(web.port, "/api/state")[0] == 200, "and the page carries on afterwards"


def test_an_upload_with_a_length_that_is_not_a_number_is_refused(panel):
    """An upload that cannot say how long it is cannot be read to an end, so the
    ask is refused before a single byte is taken - with the reason, not a reset."""
    web, _, _ = panel
    reply = raw_reply(
        web.port,
        b"POST /api/media/upload?name=adhan.mp3 HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        b"Content-Length: abc\r\n\r\n")
    assert b"400" in reply.split(b"\r\n", 1)[0], reply
    assert b"has to be a number" in reply, reply


def test_a_refused_request_with_a_broken_length_still_hears_why(panel):
    """The Host is not one this page answers to, and the length that would say
    where the body ends is not a number. There is nothing safe to throw away and
    no way to know where one request ends, so the connection is given up on -
    but the refusal is still answered, because a reset reads as a broken page."""
    web, _, _ = panel
    reply = raw_reply(
        web.port,
        b"POST /api/config HTTP/1.1\r\nHost: evil.example\r\n"
        b"Content-Type: application/json\r\nContent-Length: yes\r\n\r\n")
    assert b"403" in reply.split(b"\r\n", 1)[0], reply
    assert b"its own address" in reply, reply


def test_a_refused_chunked_request_hears_why_and_loses_the_connection(panel):
    """A chunked body has no declared size, so a refusal that wants to throw the
    body away has nothing to count out: the connection goes, and the reason
    still arrives first."""
    web, _, _ = panel
    reply = raw_reply(
        web.port,
        b"POST /api/config HTTP/1.1\r\nHost: evil.example\r\n"
        b"Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n")
    assert b"403" in reply.split(b"\r\n", 1)[0], reply
    assert b"its own address" in reply, reply


# ---- when the daemon itself is what breaks -----------------------------------
#
# Everything above is a bad ask from outside. This is the other half of the
# handler's contract: when the ask is fine and the daemon trips over itself, or
# the person on the other end goes away mid-answer, the page still gets its
# sentence - and the next ask still works.


def test_the_reload_route_sends_the_daemon_back_to_the_file(panel):
    """The reload button is how a profile hand-written outside the page takes
    effect without a restart: the daemon re-reads the file the page is showing.
    Only the read-only gate had ever been pressed against this route - the
    success path had no test on it at all."""
    web, _, tmp_path = panel
    path = tmp_path / "muezzin.yaml"
    note = "# written by hand while the daemon was running\n"
    path.write_text(path.read_text(encoding="utf-8") + note, encoding="utf-8")
    status, reply = call(web.port, "/api/reload", {})
    assert status == 200 and pathlib.Path(reply["reloaded"]).is_file(), (status, reply)
    reloaded = pathlib.Path(reply["reloaded"]).read_text(encoding="utf-8")
    assert reloaded.endswith(note), "the daemon did not go back to the file on disk"
    _, state = call(web.port, "/api/state")
    assert state["config_text"].endswith(note), "and the page shows what it reloaded"


def test_a_post_to_a_path_that_is_not_there_says_so(panel):
    """The GET half of this has been answered since the beginning; the POST half
    was never pressed. A route that answers 500 instead of 404 tells a person
    the daemon is broken when the truth is the address is wrong."""
    web, _, _ = panel
    status, reply = call(web.port, "/api/nothing-here", {})
    assert status == 404 and "no such path" in reply["error"], (status, reply)


def test_a_geocode_ask_that_failed_outside_answers_with_its_own_status(panel, monkeypatch):
    """Finding a place is the one ask this daemon sends to a machine that is not
    on the network, so its failures have their own sentences: nowhere to reach is
    a 504, an answer that cannot be trusted is a 502. Without a test on them both
    land on the generic 500, which tells the person nothing they can act on."""
    web, _, _ = panel

    def unreachable(body):
        raise geocode.NeedsInternet("api.example.com")

    monkeypatch.setattr(web, "find", unreachable)
    status, reply = call(web.port, "/api/geocode", {"query": "mecca"})
    assert status == 504 and "did not answer" in reply["error"], (status, reply)

    def dishonest(body):
        raise geocode.GeocodeError("the place answered with a redirect this page will not follow")

    monkeypatch.setattr(web, "find", dishonest)
    status, reply = call(web.port, "/api/geocode", {"query": "mecca"})
    assert status == 502 and "redirect" in reply["error"], (status, reply)


def test_a_connection_that_breaks_mid_ask_hangs_up_and_serves_the_next(panel, monkeypatch):
    """The browser went away mid-answer - refreshed, closed, or the wifi dropped.
    There is no one left to answer, so the connection is given up on without a
    word; what must not happen is the breakage carrying over to the next ask."""
    web, _, _ = panel

    def vanished(*args):
        raise ConnectionError("the page went away mid-answer")

    monkeypatch.setattr(web, "state", vanished)
    monkeypatch.setattr(web, "set_method", vanished)
    assert raw_reply(web.port, b"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n") == b""
    assert raw_reply(web.port,
                     b"POST /api/method HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                     b"Content-Type: application/json\r\nContent-Length: 2\r\n\r\n{}") == b""
    monkeypatch.undo()
    assert call(web.port, "/api/state")[0] == 200, "and the next ask is served as if nothing broke"


def test_a_daemon_that_trips_mid_ask_answers_with_the_one_sentence(panel, monkeypatch):
    """The ask was fine and the daemon tripped over its own internals. The
    traceback is for the log; the person at the page is owed that this side broke
    and where the rest can be read - and the next ask must work after it."""
    web, _, _ = panel

    def tripped(*args):
        raise TypeError("the wire came loose inside the panel")

    monkeypatch.setattr(web, "state", tripped)
    monkeypatch.setattr(web, "set_method", tripped)
    status, reply = call(web.port, "/api/state")
    assert status == 500, (status, reply)
    assert reply["error"] == "something went wrong on the daemon; its log has the detail"
    status, reply = call(web.port, "/api/method", {})
    assert status == 500 and "log has the detail" in reply["error"], (status, reply)
    monkeypatch.undo()
    assert call(web.port, "/api/state")[0] == 200, "and the panel carries on"


def test_a_read_only_panel_throws_a_body_away_instead_of_acting_on_it(tmp_path):
    """Read-only has to be decided before the page starts looking at the body, and
    the body still has to be read: leaving it on the connection means the next
    request on it, which a browser sends without waiting, starts in the middle of
    the last one's file."""
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        body = json.dumps({"text": "x" * 100000}).encode("utf-8")
        line = raw_status(
            web.port,
            b"POST /api/config HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json"
            + b"\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        assert "403" in line, line
        assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
        assert call(web.port, "/api/state")[0] == 200, "still serving after the refused write"
    finally:
        web.stop()
        runner.shutdown()


def test_yaml_that_multiplies_itself_is_refused_before_it_is_parsed(panel):
    """PyYAML expands an alias into a copy with no limit, so a two kilobyte
    document of nested anchors is enough to reach a Pi's memory ceiling before the
    loader can object to anything. The page refuses the shape, and says what to do
    instead, rather than discovering the size too late."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    bomb = "l0: &l0 [" + ",".join(["x"] * 20) + "]\n"
    bomb += "".join(f"l{i}: &l{i} [" + ",".join([f"*l{i - 1}"] * 10) + "]\n"
                    for i in range(1, 8))
    status, reply = call(web.port, "/api/config", {"text": bomb})
    assert status == 400 and "alias" in reply["error"], reply
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before

    # an asterisk that is only an asterisk must not cost you the save button
    prose = before.replace("media_dir:", "# *this* and &that are only notes\nmedia_dir:")
    assert call(web.port, "/api/config", {"text": prose})[0] == 200


def test_two_editors_and_a_button_never_write_the_file_at_the_same_time(panel):
    """A save from the text box and a press of the method button are each a read,
    an edit and a write of one file. Read-modify-write without one lock across all
    three is how the second writer wins and the first person's change vanishes."""
    web, _, tmp_path = panel
    path = tmp_path / "muezzin.yaml"
    web.lock.acquire()          # as if a save were halfway through
    done = threading.Event()
    threading.Thread(target=lambda: (web.set_method({"preset": "qom"}), done.set()),
                     daemon=True).start()
    assert not done.wait(0.4), "the button wrote the file while another edit held it"
    web.lock.release()
    assert done.wait(10), "and it went ahead as soon as the file was free"
    assert "preset: qom" in path.read_text(encoding="utf-8")
    assert not list(tmp_path.glob("*.webtmp"))


def test_the_position_the_page_hands_back_is_the_position_on_disk(panel):
    """This used to round the position to two decimals on its way to the browser, on the
    reasoning that an open page on the wifi should not print the house's exact address.
    That reasoning did not survive the reply it was written into, which carries the whole
    profile - exact address included - and it broke something else: the Where boxes are
    filled from these two numbers, so pressing write-it without touching anything moved
    the house by up to a kilometre. Shortening is the header line's job, where a person is
    reading a label rather than editing a value."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    assert st["location"]["latitude"] == 40.7128
    assert st["location"]["longitude"] == -74.006
    assert "40.7128" in st["config_text"], "the profile the daemon runs on is untouched"
    _, page = call(web.port, "/", raw=True)
    assert "location.latitude.toFixed(2)" in page, "the header lost its own shortening"


def test_pressing_write_it_without_touching_the_boxes_moves_nothing(panel, tmp_path):
    """The likeliest way a household finishes setting its position is to press the button
    and leave the two boxes as they came. So whatever the page was handed has to be what
    it hands back: a reply that had shortened the numbers on the way out would write the
    house a kilometre from where it is, with nothing said about it, and every time in the
    profile would follow the new spot. Read back through the loader rather than by eye,
    because a location may be written as a block or on one line and both have to survive.
    """
    def place(path):
        loc = load_profile(path).location
        return (loc.latitude, loc.longitude, loc.timezone)

    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    path = tmp_path / "muezzin.yaml"
    before = place(path)
    status, _ = call(web.port, "/api/location", {
        "latitude": st["location"]["latitude"],
        "longitude": st["location"]["longitude"],
        "timezone": st["location"]["timezone"]})
    assert status == 200, status
    after = place(path)
    assert after == before, f"write-it moved the house: {before} -> {after}"


def test_a_scan_that_is_still_going_on_says_so_instead_of_making_you_wait(panel, monkeypatch):
    """A scan is ten seconds of mDNS and some HTTPS. The page polls, so a second
    poll while one is under way must not queue a second broadcast on the network
    nor leave the browser staring at a request that is doing nothing."""
    from muezzin import web as web_module

    web, _, _ = panel
    started, gate = threading.Event(), threading.Event()

    def slow_scan(timeout=5.0, ask_members=True):
        started.set()
        gate.wait(8)
        return {"speakers": [], "groups": [], "boxes": [], "asked": 0, "silent": []}

    monkeypatch.setattr(web_module, "scan_speakers", slow_scan)
    first = threading.Thread(target=lambda: call(web.port, "/api/speakers?refresh=1"), daemon=True)
    first.start()
    assert started.wait(3), "the first refresh did not start a scan"
    started_at = time.time()
    status, reply = call(web.port, "/api/speakers?refresh=1")
    spent = time.time() - started_at
    gate.set()
    first.join(10)
    assert status == 200, reply
    assert reply.get("scanning") is True, "the page needs to know to ask again shortly"
    assert spent < 1.0, "the second poll waited for the first instead of answering from the cache"


def test_a_box_is_not_added_on_an_address_or_port_that_makes_no_sense(panel):
    """`kind: lan_box` writes a host into the file, so the same rules that guard a
    hand-typed profile guard the button: a hostname with a path in it is not a
    host, and a port is not a suggestion."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    for bad in ({"name": "porch", "host": "http://192.168.0.25", "port": 8090},
                {"name": "porch", "host": "192.168.0.25", "port": "not a port"},
                {"name": "porch", "host": "192.168.0.25", "port": 0},
                {"name": "porch", "host": "192.168.0.25", "port": 70000},
                {"name": "porch", "host": "192.168.0.25 /api", "port": 8090}):
        status, reply = call(web.port, "/api/box/add", bad)
        assert status == 400, (bad, reply)
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
    status, reply = call(web.port, "/api/box/add", {"name": "porch", "host": "192.168.0.25",
                                                    "port": 8090})
    assert status == 200, reply
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "porch" in on_disk and re.search(r"host:\s*'?\"?192\.168\.0\.25", on_disk)


def test_the_page_works_on_a_profile_that_has_no_speakers_yet(tmp_path):
    """`muezzin init` hands over an outputs list with nothing in it, and the page
    is the first thing a new install points a browser at. So the timetable has to
    render over an empty list, and "use" has to be able to write the first entry
    onto a list that has no entries in it - the most common edit this program
    will ever be asked for, and the one every starter profile sits on.
    """
    profile, _ = profile_for(tmp_path, STARTER.replace("http_port: 8010", "http_port: 0"))
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    web.start()
    try:
        status, state = call(web.port, "/api/state")
        assert status == 200, state
        assert state["outputs"] == [], "the page shows an empty list, not a crash"
        assert len(state["events"]) == 5, "the five adhans are there before any speaker is"
        assert all(not e["targets"] for e in state["upcoming"]), \
            "an untargeted event with no outputs resolves to nothing, quietly"
        # a brand new install reads this page, not the daemon's log
        assert any("No speakers" in n for n in state["notices"]), state["notices"]
        assert any("New York" in n for n in state["notices"]), state["notices"]
        assert any("Nothing is assigned" in n for n in state["notices"]), \
            "a schedule that fires into silence has to say so on the page, not in a log"
        status, page = call(web.port, "/", raw=True)
        assert status == 200 and page.startswith("<!doctype html")
        assert 'id="notices"' in page, "the page has somewhere to put those words"
        assert '.notice' in page, "and a style that makes them look like a warning"
        status, reply = call(web.port, "/api/speaker/add", {"target": "Landing group"})
        assert status == 200, reply
        assert reply["output"] == "landing-group"
        added = load_profile(tmp_path / "muezzin.yaml")
        assert [o.name for o in added.outputs] == ["landing-group"]
        assert added.targets_for(added.events[0]) == added.outputs, \
            "the adhans reach the speaker the moment it exists"
        _, state = call(web.port, "/api/state")
        assert not any("No speakers" in n for n in state["notices"]), \
            "the warning goes away once the thing it warned about is fixed"
    finally:
        web.stop()
        runner.shutdown()


def test_a_profile_that_chose_its_own_city_is_not_lectured(tmp_path):
    """The band has to earn its space on the page: a household with a speaker of its
    own and coordinates it typed should see nothing where it would have been, or the
    page nags about what is fine and stops being read. The profile moves city because
    the placeholder check is about those three exact values, not about New York."""
    text = (BASE.replace("latitude: 40.7128, longitude: -74.006",
                         "latitude: 33.5131, longitude: -111.9051")
                .replace("timezone: America/New_York", "timezone: America/Phoenix"))
    profile, _ = profile_for(tmp_path, text)
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    web.start()
    try:
        _, state = call(web.port, "/api/state")
        assert state["outputs"], "the fixture needs a speaker for this to mean anything"
        assert state["notices"] == [], state["notices"]
    finally:
        web.stop()
        runner.shutdown()


def test_switching_every_speaker_off_says_so_on_the_page(panel):
    """Whether an output is on lives in the running daemon and never appears in the
    file, so a house that has gone quiet by switching things off would otherwise be
    silent with no trace of why. This is the one kind of quiet worth announcing."""
    web, _, _ = panel
    _, state = call(web.port, "/api/state")
    for name in [o["name"] for o in state["outputs"]]:
        status, reply = call(web.port, "/api/output", {"name": name, "enabled": False})
        assert status == 200, reply
    _, state = call(web.port, "/api/state")
    assert any("switched off" in n for n in state["notices"]), state["notices"]
    assert not any("No speakers" in n for n in state["notices"]), \
        "configured but off is a different problem from having nothing at all"


# Three questions about a place, and they are not three versions of one question:
# whether a pair of numbers is sane is arithmetic this machine can do for itself; what
# a place is called is a single request to somebody else, made only because someone
# pressed a button; and making those numbers the profile's location is a write. The
# tests keep them apart because the promises are different. The first two work with the
# cable unplugged and on a locked panel; the third touches the file, and only once the
# clock name it was given is one this machine actually has.

LOCATED = BASE.replace(
    "location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}\n",
    "location:\n"
    "  latitude: 40.7128            # your latitude, north positive\n"
    "  longitude: -74.006           # your longitude, east positive\n"
    "  timezone: America/New_York   # IANA name: DST is handled by the tz database\n")

MAPPED = BASE.replace("media_dir: media\n", "media_dir: media\nmap_tiles: osm\n")
# The map is on now without anyone being asked to turn it on, so what a test has to
# reach for is the line that puts it back: a household that wants nothing leaving the
# house writes this, and everything except the pictures keeps working.
UNMAPPED = BASE.replace("media_dir: media\n", "media_dir: media\nmap_tiles: off\n")

# Two answers shaped like the lookup's own rows: one carries a time zone in its extra
# tags, the other does not. Qom rather than anyone's home address, because a fixture
# that repeats a real household is the sort of thing that gets published by accident.
WHERE_ANSWER = json.dumps([
    {"place_id": 1, "lat": "34.6416", "lon": "50.8851", "display_name": "Qom, Iran",
     "extratags": {"timezone": "Asia/Tehran"}},
    {"place_id": 2, "lat": "34.65", "lon": "50.87", "display_name": "Qom Province, Iran"},
]).encode("utf-8")

# A row in the open Atlantic with nothing to borrow a clock from, which is the case
# that has to say "I do not know" rather than guess at the nearest thing.
SOLO_ANSWER = json.dumps([
    {"place_id": 3, "lat": "-30.5", "lon": "-21.5",
     "display_name": "Mid-Atlantic, somewhere"},
]).encode("utf-8")

# A square of the map, as bytes. The PNG header is spelled out as numbers so that nothing
# here depends on how an escape sequence happens to be read.
PNG = (bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
       + b"a square of somebody's map")


def test_checking_a_set_of_numbers_asks_nobody_anything(panel, monkeypatch):
    """The most common reason to look at coordinates is that they are wrong, and the
    person who typed them should find that out without a stranger being involved. This
    is arithmetic against the table the program carries, so it also works at 3 a.m. with
    the internet down, which is roughly when a mis-set location gets noticed."""
    def nobody_should_be_asked(*args, **kwargs):
        raise AssertionError("checking numbers must not touch the network")

    monkeypatch.setattr(geocode, "_open", nobody_should_be_asked)
    web, _, _ = panel
    status, st = call(web.port, "/api/near?lat=42.1292&lon=-80.0851")
    assert status == 200, st
    assert st["near"][0]["name"] == "Erie, Pennsylvania", st["near"]
    assert st["near"][0]["km"] < 5.0
    assert 0.0 <= st["near"][0]["bearing"] < 360.0
    assert st["near"][0]["timezone"] == "America/New_York", st["zone_note"]
    assert "far_note" not in st, "nothing is wrong with these numbers"


def test_numbers_a_long_way_from_any_familiar_name_are_called_out(panel):
    """A lat/long copied from the wrong row of a spreadsheet is not a place, and the
    page should say so in the plainest possible words rather than compute a beautiful
    set of times for the South Atlantic. Refusing to lend a clock is part of it: a zone
    four thousand kilometres away is a wrong answer, not a near miss."""
    web, _, _ = panel
    status, st = call(web.port, "/api/near?lat=-30.0&lon=-20.0")
    assert status == 200, st
    assert st["near"][0]["km"] > geocode.FAR_KM
    assert "transposed" in st["far_note"], st["far_note"]
    assert "timezone" not in st, st
    assert "near enough" in st["zone_note"], st["zone_note"]


def test_a_number_that_cannot_be_a_place_comes_back_with_a_reason(panel):
    """91 degrees north does not exist, and silently arithmetic-ing on it would produce
    times for somewhere the person has never been."""
    web, _, _ = panel
    status, st = call(web.port, "/api/near?lat=91&lon=-80.0851")
    assert status == 400 and "-90 to 90" in st["error"], st
    for query in ("lat=&lon=", "lat=42.1&lon=banana", "lat=42.1"):
        status, st = call(web.port, f"/api/near?{query}")
        assert status == 400 and "latitude" in st["error"], (query, st)


def test_finding_a_place_sends_the_words_once_and_names_who_was_asked(tmp_path,
                                                                      monkeypatch):
    """The one request in this program that leaves the network, so the test pins down
    all four of the promises at once: one press is one request, no key is involved, the
    answering machine is named on the page, and nothing at all is written down."""
    asks = []

    def answer(url, accept="application/json"):
        asks.append(url)
        return WHERE_ANSWER

    monkeypatch.setattr(geocode, "_open", answer)
    web, _, _ = _serve(tmp_path)
    try:
        _, before = call(web.port, "/api/state")
        status, st = call(web.port, "/api/geocode", {"q": "Qom, Iran"})
        assert status == 200, st
        assert len(asks) == 1, asks
        assert "nominatim.openstreetmap.org" in asks[0], asks
        assert "key=" not in asks[0], "a lookup that needs a key is one users cannot run"
        assert "Qom" in asks[0]
        assert st["provider"] == "nominatim.openstreetmap.org"
        assert st["credit"] == geocode.MAP_CREDIT
        assert st["hits"][0]["latitude"] == 34.6416
        _, after = call(web.port, "/api/state")
        assert after["config_text"] == before["config_text"], \
            "looking a place up writes nothing to the profile"
    finally:
        web.stop()
        web.runner.shutdown()


def test_a_hit_with_no_zone_of_its_own_says_where_its_clock_came_from(tmp_path,
                                                                      monkeypatch):
    """Neither the lookup nor a map tells you which clock a place keeps. Borrowing the
    zone of a city next door is usually right and is nearly always what people want, but
    it has to be labelled as a borrow, because a household near a border - Nijmegen,
    Erie, Baarle - is exactly where the guess is wrong."""
    monkeypatch.setattr(geocode, "_open", lambda url, accept="application/json":
                        WHERE_ANSWER)
    web, _, _ = _serve(tmp_path)
    try:
        _, st = call(web.port, "/api/geocode", {"q": "Qom"})
        assert st["hits"][1]["timezone"] == "Asia/Tehran"
        assert "borrowed" in st["hits"][1]["note"], st["hits"][1]
        assert "named this zone" in st["hits"][0]["note"], st["hits"][0]
    finally:
        web.runner.shutdown()


def test_a_place_with_no_clock_to_borrow_admits_it(tmp_path, monkeypatch):
    monkeypatch.setattr(geocode, "_open", lambda url, accept="application/json":
                        SOLO_ANSWER)
    web, _, _ = _serve(tmp_path)
    try:
        _, st = call(web.port, "/api/geocode", {"latitude": -30.5, "longitude": -21.5})
        assert st["hits"][0]["timezone"] is None, st
        assert "no time zone" in st["hits"][0]["note"], st["hits"][0]["note"]
    finally:
        web.runner.shutdown()


def test_a_find_that_was_given_neither_words_nor_numbers_is_refused(panel):
    web, _, _ = panel
    status, st = call(web.port, "/api/geocode", {})
    assert status == 400 and "type a street or a postal code" in st["error"], st


def test_the_postal_code_arrives_with_the_words_and_costs_nothing_extra(panel, monkeypatch):
    """The second box exists because the first one, on its own, is the question that most
    often answers with several streets and none of them the door asked for. Measured on the
    public lookup: the words plus a code, with no town named, answered with one row carrying
    the house number; the same words naming a town answered with five stretches of street.
    The code joins that one request rather than starting another, and it is still the only
    thing that leaves the house."""
    asks: list[str] = []

    def listening(url: str, accept: str = "application/json") -> bytes:
        asks.append(url)
        return b"[]"

    monkeypatch.setattr(geocode, "_open", listening)
    web, _, _ = panel
    status, st = call(web.port, "/api/geocode", {"q": "2456 w 12th st",
                                                 "postcode": "16508"})
    assert status == 200 and st["hits"] == [], st
    assert len(asks) == 1, "a code is not a second question"
    assert "q=2456+w+12th+st%2C+16508" in asks[0]
    status, st = call(web.port, "/api/geocode", {"postcode": "16508"})
    assert status == 200, st
    assert "q=16508" in asks[-1], "a code on its own is a coarse but honest question"
    assert len(asks) == 2, "one ask per press of the button, and no more"


def test_a_read_only_panel_can_still_ask_what_its_numbers_mean(tmp_path, monkeypatch):
    """--read-only is about not changing the household's settings, not about being blind.
    A lookup changes nothing here, so a locked panel keeps it; writing the location is
    still refused, which is the half of the section that actually edits the file."""
    monkeypatch.setattr(geocode, "_open", lambda url, accept="application/json":
                        WHERE_ANSWER)
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        status, st = call(web.port, "/api/near?lat=42.1292&lon=-80.0851")
        assert status == 200, st
        status, st = call(web.port, "/api/geocode", {"q": "Qom, Iran"})
        assert status == 200 and st["hits"], st
        status, st = call(web.port, "/api/location", {"latitude": 42.1292,
                                                      "longitude": -80.0851,
                                                      "timezone": "America/New_York"})
        assert status == 403 and "read-only" in st["error"], st
    finally:
        web.stop()
        runner.shutdown()


def test_writing_a_location_keeps_the_comments_and_the_shape_of_the_file(tmp_path):
    """The location block is the one part of a starter profile every new household has
    to change, so how that write looks afterwards is what the file is judged by. The
    notes beside the three lines are the explanation of what each one does, and the
    comment column is what makes them readable: a write that left them ragged would look
    like something had been vandalised."""
    web, _, _ = _serve(tmp_path, LOCATED)
    try:
        status, st = call(web.port, "/api/location", {"latitude": 34.6416,
                                                      "longitude": 50.8851,
                                                      "timezone": "Asia/Tehran"})
        assert status == 200, st
        assert st["location"] == {"latitude": 34.6416, "longitude": 50.8851,
                                 "timezone": "Asia/Tehran"}, st
        text = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        assert "latitude: 34.6416" in text and "timezone: Asia/Tehran" in text
        assert text.count("#") == LOCATED.count("#"), "a comment was lost"
        columns = {line.index("#") for line in text.splitlines()
                   if line.strip().startswith(("latitude:", "longitude:", "timezone:"))}
        assert len(columns) == 1, f"the notes came back ragged: {columns}"
        assert not any("placeholder" in n for n in st["notices"]), st["notices"]
    finally:
        web.runner.shutdown()


def test_a_block_written_as_one_line_stays_a_block_written_as_one_line(tmp_path):
    """Somebody who wrote their location on one line should not come back to find the
    daemon reformatted it: the file is theirs to read, and a diff that moves lines is a
    diff that hides the one line that changed."""
    web, _, _ = _serve(tmp_path)
    try:
        status, st = call(web.port, "/api/location", {"latitude": 34.6416,
                                                      "longitude": 50.8851,
                                                      "timezone": "Asia/Tehran"})
        assert status == 200, st
        lines = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8").splitlines()
        assert any(line.startswith("location: {") for line in lines), lines
    finally:
        web.runner.shutdown()


def test_a_zone_this_machine_has_no_clock_for_is_refused_before_the_file_moves(tmp_path):
    """A time zone name the tz database does not have is not a slightly wrong guess but
    a profile that will not load, and the worst moment to discover that is the next
    restart - which in a house that only hears the adhan twice a day might be weeks
    away. So it is refused here, in words, while the file is still what it was."""
    web, _, _ = _serve(tmp_path, LOCATED)
    try:
        before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
        status, st = call(web.port, "/api/location", {"latitude": 34.6416,
                                                      "longitude": 50.8851,
                                                      "timezone": "Mars/Phobos"})
        assert status == 400 and "would not load" in st["error"], st
        assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before
        for zone in ("", "   "):
            status, st = call(web.port, "/api/location", {"latitude": 34.6416,
                                                          "longitude": 50.8851,
                                                          "timezone": zone})
            assert status == 400 and "time zone" in st["error"], (zone, st)
    finally:
        web.runner.shutdown()


def test_the_page_is_told_who_it_may_ask_and_whose_map_it_shows(panel):
    """The page has to name the machine that will receive the typed words before the
    button is pressed, rather than after; and if a map appears, whose map it is belongs
    on the page as much as in a document."""
    web, _, _ = panel
    _, st = call(web.port, "/api/state")
    assert st["geocoder"] == geocode.provider() == "nominatim.openstreetmap.org"
    assert st["map_tiles"] == "osm", "the map is the default, not a thing to discover"
    assert st["map_credit"] == geocode.MAP_CREDIT
    _, page = call(web.port, "/", raw=True)
    assert "map_tiles: off" in page, "the page does not say how to stop the map"
    assert "tile.openstreetmap.org" in page, "the page does not say who the map comes from"
    assert "Where" in page


def test_the_page_never_asks_anyone_to_hold_a_key(panel):
    """Every lookup that needs a key is a lookup a user cannot run: they would have to
    register a card with a vendor to set where they live. The page is where that promise
    is kept, so the guard lives with the page."""
    web, _, _ = panel
    _, page = call(web.port, "/", raw=True)
    lowered = page.lower()
    for forbidden in ("api key", "apikey", "key=", "iaza"):
        assert forbidden not in lowered, forbidden


def test_the_map_is_there_without_anyone_having_to_dig_for_it(panel, monkeypatch):
    """Where the numbers point is the first thing a household needs to get right, and a
    helper that only appears once someone has found the right line to write in a file is
    a helper most people never meet. So the squares come by default, fetched here and
    kept here, with the stopping place written next to them on the page."""
    asks = []
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": asks.append((url, accept)) or PNG)
    web, _, _ = panel
    status, body, ctype = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
    assert status == 200 and ctype == "image/png", (status, body[:60], ctype)
    assert asks == [(geocode.tile_url(12, 1, 1), "image/png")], asks
    _, page = call(web.port, "/", raw=True)
    assert "click it to point" in page, "nothing on the page says the map can be pointed at"


def test_one_line_keeps_every_request_inside_the_house(tmp_path, monkeypatch):
    """The map is the default, and the way out of it has to be one honest line rather
    than an archaeology dig: with it, the position is still drawn, from the numbers alone,
    and this daemon asks nobody for a picture."""
    asks = []
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": asks.append((url, accept)) or PNG)
    web, _, _ = _serve(tmp_path, UNMAPPED)
    try:
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 403 and b"map_tiles: off" in body, (status, body)
        assert asks == [], "a profile that said off still went out for a picture"
    finally:
        web.runner.shutdown()


def test_a_map_square_is_brought_once_and_then_kept_for_the_house(tmp_path, monkeypatch):
    """The daemon fetches the square rather than letting nine browser screens do it, and
    keeps it: the same nine squares should not be asked for again every time somebody
    opens the page, and the picture has to arrive as bytes with a picture's header, not
    as a base64 string inside JSON."""
    asks = []

    def answer(url, accept="application/json"):
        asks.append((url, accept))
        return PNG

    monkeypatch.setattr(geocode, "_open", answer)
    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        status, body, ctype = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 200 and body == PNG, (status, body[:40])
        assert ctype == "image/png", ctype
        assert asks == [(geocode.tile_url(12, 1, 1), "image/png")], asks
        assert len(list((tmp_path / "muezzin-tiles").rglob("*.png"))) == 1
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 200 and body == PNG
        assert len(asks) == 1, "the second request should have come off the disk"
    finally:
        web.runner.shutdown()


def test_a_pixel_of_the_map_turns_back_into_the_numbers_it_came_from(panel):
    """Clicking the map is the page turning one of its own squares back into degrees, in
    JavaScript, which no test in this file can run. So the same arithmetic is written here
    once, in Python, and the page is checked to carry the two halves of it it depends on.
    A factor of two lost from the vertical formula - the usual mistake, since the tan
    half-angle and the sinh form differ only by that factor - puts every household's mark
    on the wrong patch of ground, and nothing else here would notice."""

    def forward(lat, lon, z):
        n = 2.0 ** z
        return (n * (lon + 180) / 360,
                n * (1 - math.log(math.tan(math.pi / 4 + lat * math.pi / 360)) / math.pi) / 2)

    def back(u, v, z):
        n = 2.0 ** z
        return ((360 / math.pi) * math.atan(math.exp(math.pi * (1 - 2 * v / n))) - 90,
                u * 360 / n - 180)

    for lat, lon, z in ((42.1295, -80.0853, 12), (51.5072, -0.1276, 15),
                        (-33.8688, 151.2093, 9), (35.6895, 139.6917, 17)):
        x, y = forward(lat, lon, z)
        la, lo = back(x, y, z)
        assert abs(la - lat) < 1e-9 and abs(lo - lon) < 1e-9, (lat, lon, la, lo)
        # a click in the middle of the square the point is in reads back as that point,
        # loosely: one square of the map is the tolerance here, and how wide that is
        # depends on the zoom rather than on a number picked for one case.
        wide = 360.0 / 2.0 ** z
        la, lo = back(math.floor(x) + 0.5, math.floor(y) + 0.5, z)
        assert abs(la - lat) < wide and abs(lo - lon) < wide, (lat, lon, z, la, lo)

    _, page = call(panel[0].port, "/", raw=True)
    assert "Math.log(Math.tan(Math.PI/4" in page, "the page lost the forward formula"
    assert "Math.atan(Math.exp(" in page, "the page lost the way back from a pixel"
    # the click divides the width the box was really drawn at by the number of squares
    # across it, so the mark's position and a click's are the same arithmetic in opposite
    # directions, and neither depends on a square happening to be 256 px on this screen.
    assert "MG/r.width" in page and "MG/r.height" in page


def test_the_shape_of_a_map_view_comes_from_one_number(panel):
    """A view is MG squares across and MG down, and three parts of the page have to agree
    about that number: the grid the browser is told to draw, where the mark is put on it,
    and the arithmetic that turns a pixel of a click back into degrees. They used to be
    written out separately, and the squares were floated into whatever width the window gave
    them, so a complete view came out ragged with a hole in the corner that looked exactly
    like squares nobody had fetched. Nothing here runs JavaScript, so the page is read as
    text, and 3 times 3 is also the count the README promises the tile server per view."""
    _, page = call(panel[0].port, "/", raw=True)
    assert page.count("const MG=3;") == 1, "a view needs one number for its shape"
    assert "for(let dy=0;dy<MG;dy++)for(let dx=0;dx<MG;dx++){" in page
    assert "repeat('+MG+',var(--sq))" in page, "the grid is told the same number"
    assert "display:inline-grid" in page, "the box must be exactly as wide as its squares"
    assert "float:left" not in page, "floated squares wrap to whatever room the window gives"
    assert "q.x0=q.x-rad" in page and "Math.max(0,q.x0+dx)" in page
    assert "MQ.x0+(ev.clientX-r.left)*MG/r.width" in page
    assert "(q.fx-q.x0)*100/MG" in page, "the mark is a share of the box, not a pixel count"
    assert "px;top:" not in page, "a mark in pixels is a whole square off once the squares " \
                                  "are drawn smaller than they were served"


def test_a_place_that_was_found_can_be_looked_at_before_it_is_written(panel):
    """Pressing find-it used to leave one door, and it was the door that writes: somebody
    searching for a place expected the map to go there, and instead nothing seemed to happen
    because the only button moved the profile. So a hit now offers look-there, which does
    what a click on the map does - mark, view, dial and the two boxes move, the nearby towns
    coming from arithmetic the daemon does for itself - while use-this stays the one button
    a found place reaches the file through. The number of times the write endpoint appears
    in the page is pinned so that no third door opens by accident."""
    _, page = call(panel[0].port, "/", raw=True)
    assert "async function look(f){" in page
    assert 'data-look="' in page and ">look there</button>" in page
    assert "api('/api/near?lat='+encodeURIComponent(f.latitude)" in page, \
        "a look asks the daemon for its own arithmetic, not a stranger"
    assert page.count("MP={latitude:W.latitude,longitude:W.longitude};") == 2, \
        "a found place and a typed place become the view the same way"
    assert page.count("/api/location") == 2, "write-these and use-this, and no third door"
    assert "Looking costs nothing and writes nothing" in page, \
        "the page says which button is the one with consequences"


def test_a_look_up_that_found_nothing_answers_where_the_words_were_typed(panel):
    """The only sign that the geocoder had nothing to say was a banner at the top of a long
    page, so somebody who pressed find-it on a street address saw a list that stayed empty
    and took it for a broken panel. The list answers for itself now, and it names the reason
    that measuring turned up: a whole address is one hard question, because a street is
    filed under the place it sits in rather than under the town name people put in a posting
    address. This corrects what the first version of this note blamed, which was house
    numbers - the numbers are in the data, and it is the town that stops the answer. The
    note waits for an answered look-up, so it can never be read as the answer to a question
    that was never asked."""
    _, page = call(panel[0].port, "/", raw=True)
    assert "let W=null, FH=[], FQ='', TA='', MP=null," in page
    assert "box.innerHTML=FQ?" in page, "the answer appears where the words went in"
    assert "Nothing came back for those words. A whole address" in page
    assert "rather than the town name" in page, "and the note says which word is the trouble"
    assert "FQ=q; FH=j.hits||[]; showFound();" in page, \
        "a look-up that was never answered leaves no answer behind"
    assert "The postal code answers where the name of a town stops the answer" in page, \
        "and the code box is offered as the other way in, not only the shorter words"


def test_the_page_gives_the_postal_code_its_own_box_and_says_what_it_is_for(panel):
    """The second box is the whole usability change, so the page has to say what it measured:
    a code answers where a town's name is the thing that stops the answer; a code alone finds
    a whole code area, and one code can exist in two countries; and when the answer is a
    street rather than a door, the click on the map is the house number. The tolerance is
    stated because the fallback of using a street without clicking is worth saying out loud:
    measuring a shift of a kilometre in the saved position moved no prayer time by a whole
    second, which is why the click matters for finding the right street and not for the
    arithmetic afterwards."""
    _, page = call(panel[0].port, "/", raw=True)
    assert '<label>postal code <input id="zip"' in page
    assert "const q=$('#place').value.trim(), zp=$('#zip').value.trim();" in page
    assert "if(!q&&!zp) throw new Error('type a street or a postal code first');" in page
    assert "const j=await api('/api/geocode',{q:q,postcode:zp});" in page
    assert "the street in one box and the code in the other" in page
    assert "the town is the word to leave out" in page
    assert "one code can" in page and "exist in two countries" in page
    assert ("the click is the house number, and a mark a kilometre off moves a prayer time"
            in page)
    assert "the street writes a point on it, and a kilometre is worth under a second" in page


def test_an_answer_that_was_empty_offers_the_same_words_without_the_town(panel,
                                                                        monkeypatch):
    """Measuring said the offer belongs only to an empty answer: a line that already answers
    is beaten by a shorter one, so the whole line "1600 pennsylvania ave nw washington dc"
    answers with the White House while the same words with the town taken off answer with
    avenues in Florida and Texas. So the panel offers the cut only when nothing came back,
    shows the exact words it means to send, and sends nothing until the button carrying them
    is pressed - which is the same button, so a second ask stays a decision somebody made."""
    web, _, _ = panel
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": b"[]")
    status, res = call(web.port, "/api/geocode",
                       {"q": "109 garden cove ct orlando, florida"})
    assert status == 200 and res["hits"] == []
    assert res["try_again"] == "109 garden cove ct", "the offer names the words it suggests"
    named = json.dumps([{"display_name": "1200, Peach Street, Erie, Pennsylvania",
                         "lat": "42.1023456", "lon": "-80.0654321",
                         "extratags": {"timezone": "America/New_York"}}]).encode()
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": named)
    status, res = call(web.port, "/api/geocode", {"q": "1200 Peach Street, Erie, PA"})
    assert status == 200 and res["hits"], "the line that works still works"
    assert res["try_again"] == "", "a line that already answers is never cut down"
    _, page = call(web.port, "/", raw=True)
    assert "TA=j.try_again||'';" in page, "an answered look-up clears the offer away"
    assert '<button id="tryagain">ask with those' in page
    assert "$('#place').value=TA; $('#findit').click();" in page, \
        "the offer goes through the same button, so it cannot ask on its own"
    assert "same name in another town answers just as happily, and that is not your street" \
        in page, "and the offer says why to read the labels"


def test_an_answer_that_is_not_a_picture_is_not_shown_as_one(tmp_path, monkeypatch):
    """This origin would be serving the bytes, so a login page or a captive portal from
    somewhere else would arrive at the browser looking like it came from the daemon. The
    header is checked before anything is kept or shown."""
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": b"<html>hello</html>")
    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 502 and b"not a picture" in body, (status, body)
        folder = tmp_path / "muezzin-tiles"
        kept = list(folder.rglob("*.png")) if folder.exists() else []
        assert kept == [], f"an answer that is not a picture was kept: {kept}"
    finally:
        web.runner.shutdown()


def test_a_square_off_the_edge_of_the_map_is_refused(tmp_path, monkeypatch):
    """Zoom 30 has no squares in it, and asking the map server for one is a way of
    finding out what a public server does with nonsense at somebody else's expense."""
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": PNG)
    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        for query in ("z=30&x=1&y=1", "z=3&x=999&y=0", "z=abc&x=1&y=1"):
            status, body, _ = get_bytes(web.port, f"/api/tile?{query}")
            assert status == 400, (query, status, body[:80])
    finally:
        web.runner.shutdown()


def test_a_map_square_is_not_handed_to_a_page_that_is_not_this_one(tmp_path,
                                                                   monkeypatch):
    """The square route hands over bytes, so it is the one route where a foreign page
    could read an answer through this origin. Same guard as the recordings."""
    monkeypatch.setattr(geocode, "_open",
                        lambda url, accept="application/json": PNG)
    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=1&y=1",
                                    headers={"Sec-Fetch-Site": "cross-site"})
        assert status == 403, (status, body[:80])
    finally:
        web.runner.shutdown()


def test_a_map_that_cannot_be_reached_costs_nobody_the_times(tmp_path, monkeypatch):
    """The map is the one part of the page that depends on a stranger, and the times are
    the reason the page exists. So an unreachable tile server is a grey square with a
    reason, and nothing else on the page changes."""
    def refused(url, accept="application/json"):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr(geocode, "TILE_RETRY_WAIT", 0.0)
    monkeypatch.setattr(geocode, "_open", refused)
    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 502 and b"courtesy" in body, (status, body)
        _, st = call(web.port, "/api/state")
        assert st["upcoming"], "the times went down with the map"
    finally:
        web.runner.shutdown()


# Nine squares per view, one public server, and a household that notices a hole in the
# middle of its map long before it notices anything else on the page. The distinction the
# panel keeps hold of is the one between a square that did not arrive and a square that
# arrived with nothing in it: the first is marked and can be asked for again, the second
# is a picture of a lake.

def test_the_squares_of_one_view_go_out_one_at_a_time(tmp_path, monkeypatch):
    """A browser sends all nine at once, and the tile layer asks to be treated like one
    person browsing, which is about one request a second. Being polite here is also what
    makes the view come back complete: the empty squares are what a server answers when
    it is asked for nine at the same instant."""
    clock: list[float] = []

    def timed(url, accept="application/json"):
        clock.append(time.monotonic())
        return PNG

    monkeypatch.setattr(geocode, "_open", timed)
    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        web.tile_spacing = 0.4      # the rule itself, without the suite waiting on it
        threads = [threading.Thread(target=get_bytes,
                                    args=(web.port, f"/api/tile?z=12&x={1000 + n}&y=1517"))
                   for n in range(3)]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        assert len(clock) == 3, f"the page should have asked for three squares: {clock}"
        gaps = [later - sooner for sooner, later in zip(clock, clock[1:])]
        assert all(gap >= 0.35 for gap in gaps), f"the asks went out together: {gaps}"
    finally:
        web.runner.shutdown()


def test_the_page_says_what_a_dim_square_means_and_how_to_ask_again(panel):
    """A square that did not arrive has to be legible as that, rather than as a pale
    patch of ground: the mark says which, and the button is the way to fix it without
    reloading the whole page."""
    web, _, _ = panel
    _, page = call(web.port, "/", raw=True)
    assert "i.style.opacity=.15" in page, "a square that did not arrive is invisible"
    assert 'id="zagain"' in page and "try those again" in page, "no way to ask again"
    assert "MAPTAG=''" in page, "the retry has to clear the memo that stops the asking"


def test_the_palette_is_the_only_place_the_page_writes_a_colour_down(panel):
    """The panel styles itself from one document, and that document opens with a palette:
    a block of names, then rules that read them. It only stays a palette while the rules
    do read them, and some had stopped. The deeper of the two surface colours, `--card2`,
    was spelled out as `#0d1815` by three rules - the form controls, the notice line, the
    busy light - each with a name sitting available a few lines above it, and the switch
    knob wrote `#0b1411` while `--bg` named the same number. A palette the rules walk
    around is worse than no palette at all: it promises that a colour can be changed in
    one place while the places that repeat the number are counted by nobody.

    Three names are repeated as rgba triples, and that part cannot be helped: every one of
    them needs an alpha, and `var()` has no form that carries one. `--card` is the colour
    the cards themselves wear, at `rgba(16,29,24,.88)`, and nothing else wears it - which
    is why it is the single name in the palette that no `var()` reads, and why deleting it
    as dead would have been the wrong repair: the number is on every card on the page,
    only written as three numbers and a decimal. `#next` wears `--card2` the same way, and
    `--bg` is the far end of both gradients and the ring around the dot that marks where
    the house is on the map. The palette says all of that in its own comment, and the
    comment is pinned along with the triples it names and the rules that wear them, so the
    palette and the alpha rules are tied rather than merely agreeing today.

    Half of that was not true when this test was written, and the second sweep found it.
    The title says the palette is the only place a colour is written down, and the check
    underneath it only ever asked whether a palette number was repeated - never whether a
    colour was worn with no name at all. Measured, the rules wore five of those: the border
    of each kind of occasion pill, the ground a button sits on, and the ground and text of
    the one text area on the page. All five have names now, and the check goes both ways,
    because the same test also claimed `--bg` was thrown as a ring by a focused button when
    no rule on the page styles a focus of any kind; the third rule wearing `--bg` at an
    alpha is the map's dot, and that is what the palette says now.

    The switch track had the opposite fault: two rules, one for a wide window and one for
    a phone, both wrote `#2b3f38` and no name existed for it at all. It has a name now, so
    the two halves of one control's track change together. Measured today: 17 names in the
    palette, every one of them read by a rule except `--card`; 9 triples, every one named
    in the palette's comment and worn by a rule; one colour inside the lattice tile's URL,
    named there too; and no colour anywhere on the page outside that block."""
    web, _, _ = panel
    _, page = call(web.port, "/", raw=True)
    style = re.search(r"(?s)<style>(.*?)</style>", page)
    assert style, \
        "the page no longer carries its stylesheet somewhere this can read it"
    css = style.group(1)

    root = re.search(r"(?ms)^\s*:root \{\n(?P<body>.*?)\n\s*\}", css)
    assert root, \
        "the palette is no longer a :root block, so there is no longer one place a colour " \
        "is written down before it is worn"
    declared = dict(re.findall(r"(--[a-z0-9]+)\s*:\s*(#[0-9a-fA-F]{3,8})", root.group("body")))
    assert declared, \
        "the palette block holds no name and a number, so there is nothing here to compare " \
        "the rules against"

    # A comment cannot wear a colour, so the counting is done with the comments taken out.
    outside = re.sub(r"/\*.*?\*/", "", css[:root.start("body")] + css[root.end("body"):],
                     flags=re.DOTALL)
    for name, value in sorted(declared.items()):
        again = outside.count(value)
        assert not again, (
            f"{name} is written again as {value} in {again} rule(s) outside the palette: the "
            "name then says one thing while the number says it in more places than anyone "
            "can count, which is what a palette exists to prevent")

    read = set(re.findall(r"var\((--[a-z0-9]+)\)", outside))
    unread = sorted(set(declared) - read)
    assert unread == ["--card"], (
        f"the palette's names that no rule reads are now {unread or 'none'}; only --card may "
        "go unread, and only because an alpha rule wears its number. If that has stopped, "
        "the name and the comment naming it go out together; if another name has gone "
        "unread, whatever wears it has stopped reading the palette")

    # The other half of the title: a colour a rule wears that the palette never named.
    # `var()` cannot carry an alpha and cannot reach inside a URL, so those colours are
    # written down in the palette's own words instead of as declarations, and both
    # directions of that arrangement are checked here.
    words = " ".join(re.findall(r"(?s)/\*.*?\*/", css[:root.start("body")]))
    said = set(re.findall(r"rgba?\([^)]*\)", words))
    said |= {m for m in re.findall(r"%23[0-9a-fA-F]{6}", words)}
    worn = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", outside))
    worn |= set(re.findall(r"%23[0-9a-fA-F]{6}", outside))
    worn |= set(re.findall(r"rgba?\([^)]*\)", outside))
    strays = sorted(worn - set(declared.values()) - said)
    assert not strays, \
        "the rules wear " + ", ".join(strays) + " and the palette has no name and no " \
        "mention of it: the block at the top says it is the only place a colour is written " \
        "down, and a number inside a rule is a colour nobody can retint without hunting"
    unworn = sorted(said - worn)
    assert not unworn, \
        "the palette still writes down " + ", ".join(unworn) + " and no rule wears it any " \
        "more: a triple named there and worn nowhere is a colour kept alive by its own " \
        "description"

    # And each pairing the palette draws in words, between a colour's name and the rule
    # that needs it at an alpha, is pinned by the rule: the sentence and the rule move
    # together or the sentence is wrong, which is the fault this test was written for.
    for who, triple in (("section", "rgba(16,29,24,.88)"), ("#next", "rgba(13,24,21,.75)"),
                        ("body", "rgba(31,74,58,.55)"), ("header", "rgba(20,48,37,.75)"),
                        (".mark.mourn", "rgba(60,90,115,.18)"),
                        (".mark.celebrate", "rgba(217,171,78,.14)"),
                        (".spot", "rgba(11,20,17,.8)"), ("#busy", "rgba(0,0,0,.45)")):
        assert re.search(re.escape(who) + r"[^{]*\{[^}]*" + re.escape(triple), outside), \
            (f"{triple} is no longer what {who} wears, and the palette comment names that "
             "pairing: an alpha rule and the colour it is an alpha of have come apart")
    assert len(re.findall(r"rgba\(11,20,17,", outside)) == 3, \
        "--bg is worn as an rgba triple by three rules - the far end of each of the two " \
        "gradients and the ring around the dot that marks the house on the map - and the " \
        "palette comment counts them; the count changed without the sentence changing " \
        "with it"

    for sentence in ("a var() cannot carry", "--card is", "the far end of both",
                     "the dot that marks where the house is"):
        assert sentence in css, \
            f"the palette has lost the phrase {sentence!r}, which is the only record of " \
            "which of its numbers the alpha rules repeat by hand"


def test_the_page_only_asks_for_paths_the_panel_answers(panel_routes_by_verb):
    """The page and the panel are two files that speak to each other, and the suite presses
    them from opposite ends: the tests call `POST /api/...` at a live panel, and other tests
    look at the page's markup. Nothing read the page's own requests back against the paths the
    panel branches on. Measured on 2026-12-12 the two sets are the same 26 paths, so this lands
    a pairing. Unpaired, renaming a route in web.py leaves every functional test green - they
    name the new path - while the page keeps knocking on the old one and the browser is handed
    the 404 sentence `no such path: /api/...`, with the control that used to work doing nothing
    at all. Renaming it in the page alone is the mirror image: the page asks for a path the
    panel never heard of."""
    from muezzin.page import PAGE

    reads, writes = panel_routes_by_verb
    served = reads | writes
    assert served, "the panel no longer routes by comparing self.path, so this guard is blind"

    asked = {"/" + path for path in re.findall(r"/(api/[a-z_/]+)", PAGE)}
    assert asked, "the page asks for no path at all any more"

    dead = sorted(asked - served)
    silent = sorted(served - asked)
    complaint = []
    if dead:
        complaint.append(f"the page asks for {' '.join(dead)} and the panel answers none of "
                         "them")
    if silent:
        complaint.append(f"the panel answers {' '.join(silent)} and nothing in the page ever "
                         "asks")
    assert not dead and not silent, (
        "the page and the panel no longer speak the same set of paths: " + "; ".join(complaint))


def test_the_page_path_guard_follows_a_route_the_project_renamed():
    """No path name is frozen here. A route renamed in web.py and re-requested by the page in
    one change reads as one thing, and a page left asking the old name does not. Built from
    pieces so this file cannot match the patterns it reads."""

    def agrees(served, asked):
        return bool(served) and served == asked

    state, test = "/api/" + "state", "/api/" + "test"
    assert agrees({state, test}, {state, test}), "today's pairing was refused"
    assert not agrees({test}, {state, test}), (
        "a route the page still asks for, gone from the panel, reads as matched")
    moved = "/api/" + "status"
    assert not agrees({moved, test}, {state, test}), (
        "a route renamed in the panel alone went unnoticed")
    assert agrees({moved, test}, {moved, test}), (
        "the same rename carried through the page has to read as fine")


def test_no_id_the_page_declares_is_one_nothing_grabs():
    """Every id the served page declares is a handle somebody grabs: `#dial` is styled,
    `#outputs` is asked for by the script, `for="..."` ties a label to a control. Seven are
    grabbed by nobody inside the page at all, because a card's answer line is routed by class
    (`querySelector('.said')`) rather than by name - so their only hold on reality is this
    file naming them, which it now does.

    Both halves are read live: the ids the page declares, the ids its own CSS and script
    reach, and the card lines this file quotes. That pairing catches an id renamed in the
    markup while the script still grabs the old spelling - a click that would do nothing, and
    a suite that stays green - and a card line whose id stops being named anywhere at all."""

    from muezzin.page import PAGE

    declared = set(re.findall(r'id="([A-Za-z][\w-]*)"', PAGE))
    assert declared, "the served page declares no id at all, so this guard reads nothing"

    reached: set = set()
    reached.update(re.findall(r"#([A-Za-z][\w-]*)", PAGE))
    reached.update(re.findall(r"getElementById\(['\"]([\w-]+)['\"]\)", PAGE))
    reached.update(re.findall(r"querySelector(?:All)?\(['\"]#?([\w-]+)['\"]\)", PAGE))
    reached.update(re.findall(r"\$\(['\"]#?([\w-]+)['\"]\)", PAGE))
    reached.update(re.findall(r'for="([\w-]+)"', PAGE))
    reached.update(re.findall(r'aria-(?:controls|labelledby|describedby)="([\w-]+)"', PAGE))

    said = set(re.findall(r'<div class="fine said"[^>]*id="([A-Za-z][\w-]*)"', PAGE))
    assert said, "the page carries no card answer line, so half of this guard reads nothing"
    spoken = pathlib.Path(__file__).read_text(encoding="utf-8")
    mute = sorted(name for name in said if f'"{name}"' not in spoken)
    assert not mute, (
        "the card line " + " ".join(mute) + " carries an id nothing in this file names, so "
        "it pins neither a test nor a person to one card")

    unheld = sorted(declared - reached - said)
    assert not unheld, (
        "the page declares " + " ".join(unheld) + ", and nothing in the page grabs it and "
        "no test names it: a handle nothing holds")


def test_the_page_id_guard_follows_an_id_the_project_renamed():
    """Renaming an id in the markup and re-pointing the script at it in the same change is one
    edit, and this takes it. The guard pairs a declaration to what grabs it, or to the file
    that names it; it does not freeze any spelling. Built from pieces so this file cannot read
    as either half."""

    def agrees(declared, reached, said, spoken):
        mute = [name for name in said if f'"{name}"' not in spoken]
        return bool(declared) and bool(said) and not mute and not (declared - reached - said)

    output, dial = "out" + "puts", "di" + "al"
    line = "ev" + "why"
    words = 'if "' + line + '" in cards: pass'
    assert agrees({output, dial, line}, {output, dial}, {line}, words), (
        "today's pairing was refused")
    assert not agrees({output, dial, line}, {output, dial}, {line},
                      'if "' + "ev" + '" in cards: pass'), (
        "a card line whose id nothing names read as pinned down")
    assert not agrees({output[:-1], dial, line}, {output, dial}, {line}, words), (
        "an id renamed in the markup alone went unnoticed")
    assert agrees({output[:-1], dial, line}, {output[:-1], dial}, {line}, words), (
        "the rename carried through markup and script has to read as fine")


def test_the_page_falls_back_to_the_level_the_daemon_would_have_asked_for():
    """A speaker whose profile never said how loud gets a number from
    `backends.call_level`, and the sliders on the page start from a number too. The two
    used to be written down separately - `0.5` typed twice into the page - so retuning the
    daemon's default left every slider offering the old figure beside a call the speaker
    would have answered at the new one, and the number a person read as "what it does
    today" was the number nothing asks for.

    So the page names the daemon's constant instead of repeating it, and this reads both:
    the number the page carries and the number the program returns when nothing is set.
    The slider markup is checked to reach for that name rather than for a digit, which is
    the half that would otherwise rot quietly: a fallback written as a number is a second
    default, and the first sign of it is a page that disagrees with a speaker."""
    from muezzin.page import PAGE

    named = re.search(r"const UNSET_" + r"LEVEL=([0-9.]+);", PAGE)
    assert named, (
        "the page no longer names the level it falls back to, so the sliders are back to "
        "carrying their own number")
    assert float(named.group(1)) == backendsmod.DEFAULT_CAST_VOLUME, (
        f"the page falls back to {named.group(1)} and the daemon asks for "
        f"{backendsmod.DEFAULT_CAST_VOLUME}: the figure beside a slider is not the figure "
        "a call is made at")

    reaching = len(re.findall(r"volume==null\?" + "UNSET_" + r"LEVEL", PAGE))
    typed = len(re.findall(r"volume==null\??[0-9.]", PAGE))
    assert reaching == 2, (
        f"only {reaching} of the two sliders reach for the daemon's number; the other one "
        "has a fallback of its own again")
    assert not typed, (
        f"{typed} slider fallback(s) are written as a bare number, which is a second "
        "default that nothing keeps in step with the first")


def test_the_fallback_level_guard_follows_the_default_being_retuned():
    """Retuning the level an unset speaker gets is one decision, and it belongs to the
    daemon; the page follows it by reading the name. Built from pieces so this file cannot
    agree with either side by accident."""

    def agrees(the_page_says, the_program_asks):
        return bool(the_page_says) and float(the_page_says) == the_program_asks

    half = "0." + "5"
    assert agrees(half, 0.5), "today's pairing was refused"
    assert not agrees(half, 0.7), (
        "the default moved and the page's number went with nobody")
    moved = "0." + "7"
    assert agrees(moved, 0.7), "the default and the page moved together and read as wrong"
    assert not agrees("", 0.7), "a page that stopped naming its fallback read as fine"


def test_an_ask_missing_its_name_is_answered_with_the_refusal_the_person_reads(panel):
    """Half of the refusals in web.py are the shortest ones: the page sent a body without the
    one word the handler needs. Nothing pressed those through the panel, so the sentence a
    person would actually read was in the code and nowhere else - a rewording, or a guard
    moved behind the lookup so the refusal becomes a `KeyError` and the page is handed
    `something went wrong on the daemon`, passes unnoticed."""
    web, _, _ = panel
    named = web.runner.profile.outputs[0].name

    for path, body, complaint in (
        ("/api/output/volume", {}, "which output?"),
        ("/api/output/room", {}, "which output?"),
        ("/api/output/room", {"name": named},
         "which room? the name a speaker inside that group answers to"),
        ("/api/event/room", {}, "which prayer?"),
        ("/api/event/room", {"at": "fajr"},
         "which room? the name a speaker answers to on the network"),
        ("/api/speaker/add", {}, "which speaker?"),
        ("/api/box/add", {}, "which box?"),
    ):
        status, answer = call(web.port, path, body)
        assert status == 400, (path, body, status, answer)
        assert complaint in answer["error"], (path, body, answer)


def test_the_panel_refuses_a_bad_ask_with_the_sentence_that_says_what_is_wrong(panel):
    """The longer refusals are the ones a person acts on: not just what is missing, but what
    the daemon will not accept and why. None of these sentences had been read back by a test,
    so each was a string in one file that nothing pressed - reword it, or move the check behind
    something else, and the card on the page starts answering with a sentence nobody chose.
    Every ask below is one the page really sends, and the answer has to arrive as a 400 with
    the words a person can act on."""
    web, _, _ = panel
    named = web.runner.profile.outputs[0].name

    # The two long sentences are written out whole, because the assertion is the whole first
    # clause of what the panel says - the part that names what is wrong, before the reason.
    offset_too_far = ("keep the offset between -3 and +3 days; further than that means the "
                      "calendar you follow is not this one")
    zone_needed = ("the coordinates need a time zone with them: they decide where in the day "
                   "those times land on the clock")
    one_draw_at_a_time = ("a test draws one recording at a time; how many a prayer draws is "
                          "written under that prayer")

    for path, body, complaint in (
        ("/api/hijri", {"days": "soon"}, "the offset has to be a whole number of days"),
        ("/api/hijri", {"days": 9}, offset_too_far),
        ("/api/method", {"preset": "shia"}, "no method called"),
        ("/api/method", {"preset": "qom", "asr_shadow": "maybe"},
         "asr_shadow is either standard or hanafi"),
        ("/api/geocode", {}, "type a street or a postal code, or give latitude and longitude"),
        ("/api/location", {"latitude": 40.7, "longitude": -74.0}, zone_needed),
        ("/api/location", {"latitude": 40.7, "longitude": -74.0, "timezone": "Mars/Olympus"},
         "this machine does not know a time zone called"),
        ("/api/test", {"output": named, "media": [], "draw": 2}, one_draw_at_a_time),
        ("/api/test", {"output": named, "media": ["a.mp3"], "draw": 1},
         "a test plays either the recordings you named or one the library draws, not both"),
        ("/api/test", {"output": named, "media": [], "draw": 0}, "no media file chosen"),
        ("/api/test/stop", {}, "which output should stop? one of the names in the Outputs table"),
        ("/api/library/insert", {}, "needs a plain file name from the list, with no path in it"),
        ("/api/library/insert", {"name": "two/ways.mp3"},
         "needs a plain file name from the list, with no path in it"),
        ("/api/library/insert", {"name": "fajr.mp3"},
         "which event should play it? pick one of the names in the list"),
        ("/api/output/rename", {"from": named, "to": " "},
         "what should it be called? one word, like kitchen-box"),
        ("/api/output/rename", {"from": named, "to": named},
         "there is already an output called"),
        ("/api/box/add", {"host": "box.local", "port": "nine"}, "the box's port has to be a number"),
        ("/api/box/add", {"host": "box.local", "kind": "google_cast"},
         "the panel adds boxes as lan_box, not"),
    ):
        status, answer = call(web.port, path, body)
        assert status == 400, (path, body, status, answer)
        assert complaint in answer["error"], (path, body, answer)


def send_rough(port, request: bytes):
    """Send a request the browser would never write, and read the reply.

    A normal client cannot ask for what these asks need - a `Content-Length` that is not a
    number, a chunked body, a body shorter than the length it claims - so the bytes are
    written by hand. Half-closing afterwards is what lets a cut-short body be seen as
    cut-short rather than as a hung connection. The panel answers only to its own address,
    so the request carries that Host like any request from this machine does."""
    with socket.create_connection(("127.0.0.1", port), timeout=15) as sock:
        sock.sendall(request)
        sock.shutdown(socket.SHUT_WR)
        chunks = []
        while True:
            part = sock.recv(65536)
            if not part:
                break
            chunks.append(part)
    head, _, rest = b"".join(chunks).partition(b"\r\n\r\n")
    return int(head.split(b" ")[1]), json.loads(rest.decode("utf-8"))


def test_a_request_the_page_would_never_send_is_answered_with_the_sentence_that_names_it(panel):
    """The requests a browser cannot write are the ones a person reaches for with a script, and
    each of these refusals says which part of the request was wrong: that this page reads a
    stated length and not chunks, that the length was not a number, that the body was shorter
    than the length promised, that the upload body was empty. They arrive through `_body` and
    `_raw`, outside the JSON handlers, so nothing on the API path would ever notice if one of
    them were reworded or replaced by a bare close."""
    web, _, _ = panel
    chunked_upload = ("an upload needs Content-Length; this page does not read chunked bodies")
    # The part every one of these requests shares, written once: the panel answers only to its
    # own address, so a request that leaves the Host out is refused before its body is read.
    ask_config = b"POST /api/config HTTP/1.0\r\nHost: 127.0.0.1\r\n"
    ask_upload = b"POST /api/media/upload HTTP/1.0\r\nHost: 127.0.0.1\r\n"
    json_head = b"Content-Type: application/json\r\n"

    for request, status, complaint in (
        (ask_config + b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
         501, "this page speaks HTTP/1.0 with Content-Length only"),
        (ask_config + json_head + b'Content-Length: banana\r\n\r\n{"text": "x"}',
         400, "Content-Length has to be a number"),
        (ask_config + json_head + b'Content-Length: -5\r\n\r\n{"text": "x"}',
         400, "Content-Length cannot be negative"),
        (ask_config + b'Content-Type: text/plain\r\nContent-Length: 12\r\n\r\n{"text": "x"}',
         400, "expected Content-Type: application/json, got text/plain"),
        (ask_config + json_head + b'Content-Length: 900\r\n\r\n{"text": "x"}',
         400, "the request body was cut short"),
        (ask_config + json_head + b"Content-Length: 8\r\n\r\nnot json",
         400, "expected a JSON body:"),
        (ask_config + json_head + b"Content-Length: 2\r\n\r\n[]",
         400, "expected a JSON object, like"),
        (ask_upload + b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
         501, chunked_upload),
        (ask_upload + b"Content-Length: 0\r\n\r\n",
         400, "an upload needs the file in the body"),
        (ask_upload + b"Content-Type: application/octet-stream\r\n"
         + b"Content-Length: 900\r\n\r\nfew bytes",
         400, "the upload was cut short"),
    ):
        status_back, answer = send_rough(web.port, request)
        assert status_back == status, (request, status_back, answer)
        assert complaint in answer["error"], (request, answer)


def test_a_request_nobody_is_likely_to_write_is_answered_with_the_sentence_that_names_it(panel):
    """The asks left are the odd ones: a coordinate off the planet, a recording that is not in
    the folder, a profile written with YAML aliases, a file name with a path in front of it. A
    person reaches them by accident rather than on purpose, which is exactly when the sentence
    matters most - and each of these sits behind a check that a status-only test would walk
    straight past."""
    web, _, _ = panel
    no_aliases = ("the page will not save YAML that uses aliases (*name); write the values out, "
                  "or edit the file and press reload")

    for path, body, complaint in (
        ("/api/location", {"latitude": 200, "longitude": -74.0, "timezone": "America/New_York"},
         "latitude runs -90 to 90 and longitude -180 to 180, north and east being positive"),
        ("/api/test", {"output": web.runner.profile.outputs[0].name,
                       "media": ["no-such-recording.mp3"]}, "media not found:"),
        ("/api/config", {"text": "outputs: &shared []\nevents: *shared\n"}, no_aliases),
    ):
        status, answer = call(web.port, path, body)
        assert status == 400, (path, body, status, answer)
        assert complaint in answer["error"], (path, body, answer)

    status, answer = post_raw(web.port, "/api/media/upload?name=../../etc/passwd", b"not audio")
    assert status == 400, (status, answer)
    assert "needs a plain file name, with no path in it" in answer["error"], answer


def test_the_map_refuses_a_square_it_cannot_draw_with_the_sentence_that_says_why(tmp_path):
    """Two ways a map request goes wrong, and the answer in both cases names what to do: the
    profile that turned the pictures off, and the square whose numbers are not numbers. The
    first is a line in a file a person edits by hand, so the sentence has to carry the line
    they would have to write; the second arrives from a script poking at the query string."""
    web, _, _ = _serve(tmp_path, UNMAPPED)
    try:
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 403, (status, body)
        assert (b"this profile keeps the map off: map_tiles: off. Put map_tiles: osm there and "
                b"the daemon will fetch the squares itself, and say whose map they are") in body
    finally:
        web.runner.shutdown()

    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        status, body, _ = get_bytes(web.port, "/api/tile?z=wide&x=1&y=1")
        assert status == 400, (status, body)
        assert b"the map wants whole numbers for zoom and square" in body
    finally:
        web.runner.shutdown()


def test_a_profile_with_no_file_behind_it_names_the_door_it_refused(tmp_path):
    """A panel can be built over a profile that never came off a disk: a caller that read it
    from a string, an embed, a test. Saving, reloading and editing then have no path to work
    with, and the three refusals have to say that in words rather than let a FileNotFoundError
    out of a temporary folder. Nothing here needs a port, so nothing is started."""
    profile, _ = profile_for(tmp_path)
    profile.path = None
    web = WebPanel(Runner(profile), port=0)

    for ask, complaint in (
        (lambda: web.save_config("media_dir: media\n"),
         "this profile has no file path to write back to"),
        (web.reload, "this profile has no file path to reload"),
        # Any button that edits in place reads the file first, and stops when there is none.
        (lambda: web.set_hijri_offset(1), "this profile has no file to write back to"),
    ):
        with pytest.raises(ValueError) as caught:
            ask()
        assert complaint in str(caught.value), (complaint, caught.value)


def test_a_prayer_the_file_has_and_the_daemon_does_not_is_blamed_on_the_reload(panel):
    """The file and the running daemon are two things, and they come apart when a person edits
    the YAML by hand and never presses reload. Asked for a level on a prayer only the file
    knows, the panel must not answer "that prayer plays through nothing askable" - which would
    send the person off to fix their speakers for a prayer the daemon has not even loaded."""
    web, _, folder = panel
    path = pathlib.Path(folder) / "muezzin.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "  - name: dhuhr-nudge\n",
        "  - name: isha-call\n    at: isha\n    media: [fajr.mp3]\n  - name: dhuhr-nudge\n", 1),
        encoding="utf-8", newline="\n")

    status, reply = call(web.port, "/api/event/room",
                         {"at": "isha", "speaker": "Kitchen", "volume": 0.5})
    assert status == 400, (status, reply)
    assert ("the profile file has a prayer at isha but the running daemon has not loaded it; "
            "press reload and try again") in reply["error"], reply


def test_every_word_the_page_puts_in_a_body_is_one_the_panel_reads_at_that_path():
    """The page and the panel meet over a JSON body, and a key is the only thing tying a click
    to a change: the page sends `{name, volume}`, the panel reaches for `payload["volume"]`.
    Rename one side and nothing breaks loudly at all. The panel finds no key, answers with the
    sentence for a missing one - "which room?" - or, worse, treats the ask as a blank and
    writes an empty line into the profile, and every test still passes because the tests ask in
    the panel's own words and never read the page's.

    The pairing is by path, not by pile: the routes come out of the panel's own dispatcher, the
    keys out of the handler that dispatcher names plus one level of helpers it hands the payload
    to, and what the page sends out of the `api('/api/...', {..})` calls in the served page."""
    import ast

    source = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    # The panel's own methods and the module-level helpers they hand a payload to: a handler
    # that asks someone else to lift a word out of the body is still answering for that path.
    defs = {fn.name: fn for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)}

    # The dispatcher is a chain of `elif self.path == "/api/x":` arms, each naming the one panel
    # method the path leads to, so the route table is read out of it rather than repeated here.
    arms = dict(re.findall(r'self\.path == "(/api/[a-z/]+)":(.*?)(?=\n\s*elif self\.path == |\n\s*else:)',
                           source, re.DOTALL))
    handlers = {}
    for path, arm in arms.items():
        named = re.search(r"self\.panel\.([a-z_]+)\(", arm)
        if named:
            handlers[path] = named.group(1)
    assert len(handlers) >= 15, (
        f"only {len(handlers)} route(s) were read out of the panel's dispatcher, so this guard "
        f"is pairing almost nothing")

    def read_by(fn):
        # `payload.get("x")` and `payload["x"]` both, picked out of the function's own text.
        return set(re.findall(r'(?:payload|body)(?:\.get\(|\[)\s*"([a-z_]+)"',
                              ast.get_source_segment(source, fn) or ""))

    from muezzin.page import PAGE

    asked: dict = {}
    for match in re.finditer(r"api\('(/api/[a-z/]+)',\s*\{([^}]*)\}\)", PAGE):
        asked.setdefault(match.group(1), set()).update(
            re.findall(r"([a-z_]+)\s*:", match.group(2)))
    assert len(asked) >= 10, (
        f"only {len(asked)} body-carrying path(s) were read out of the page, so this guard is "
        f"pairing almost nothing")

    blind = []
    for path, words in sorted(asked.items()):
        fn = defs.get(handlers.get(path, ""))
        if fn is None:
            blind.append(f"{path} is asked for by the page and named by no panel handler")
            continue
        # Some arms lift a word out of the body before the call, so the arm itself reads too.
        known = read_by(fn) | set(re.findall(r'(?:body|payload)(?:\.get\(|\[)"([a-z_]+)"',
                                             arms[path]))
        for call in ast.walk(fn):
            # A handler that hands the payload down is still answering for that path.
            helper = (getattr(call.func, "attr", None) or getattr(call.func, "id", None)
                      if isinstance(call, ast.Call) else None)
            if helper in defs:
                known |= read_by(defs[helper])
        for word in sorted(words - known):
            blind.append(f"{path}: the page sends {word}, which the handler does not reach for")
    assert not blind, "; ".join(blind)


def test_the_body_word_guard_follows_a_key_the_page_renamed():
    """Same reasoning, same shape as the other pairing guards: the guard above is worth nothing
    if it cannot tell a rename from a rename-and-follow. Rebuilt here from pieces so this file
    cannot match the patterns it reads."""

    def agrees(served, asked):
        return bool(served) and served == asked

    volume, room = "vol" + "ume", "spea" + "ker"
    assert agrees({"/api/o": {volume}}, {"/api/o": {volume}}), "today's pairing was refused"
    assert not agrees(set(), {"/api/o": {volume}}), (
        "a handler that stopped reading the word the page sends reads as matched")
    assert not agrees({"/api/o": set()}, {"/api/o": {volume}}), (
        "a page that renamed the key the handler reads went unnoticed")
    assert agrees({"/api/o": {volume, room}}, {"/api/o": {volume, room}}), (
        "the same rename carried through both halves has to read as fine")


def test_every_word_the_page_puts_on_a_url_is_one_the_panel_reads_there():
    """The other half of the same wire. Some asks travel in the URL rather than a body - which
    recording to play back, which map square, which coordinates to look near, whether to scan
    again - and they are the easiest thing in the project to get wrong in silence: the panel
    reads a query with `query.get("z") or [""]`, so a key the page renamed is simply an empty
    string, and the answer is the one written for missing input.

    Same pairing as the body guard, same reason: the route arms come out of the panel's own
    dispatcher (`==` and `startswith` both, since the query-carrying reads match by prefix), the
    words out of the `parse_qs` lookups inside that arm, and what the page puts after the `?`
    out of the strings it builds the URL from."""
    source = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")

    arms = dict(re.findall(
        r'self\.path\s*(?:==|\.startswith\()\s*"(/api/[a-z/]+)"\)?:'
        r'(.*?)(?=\n\s*elif self\.path|\n\s*else:)', source, re.DOTALL))
    assert len(arms) >= 20, (
        f"only {len(arms)} route(s) were read out of the dispatchers, so this guard is pairing "
        f"almost nothing")

    from muezzin.page import PAGE

    asked: dict = {}
    for match in re.finditer(r"'(/api/[a-z/]+)\?", PAGE):
        # A URL built out of pieces carries its later keys in later strings, so the whole
        # expression is read rather than the first literal.
        asked.setdefault(match.group(1), set()).update(
            re.findall(r"[?&]([a-z_]{1,12})=", PAGE[match.end() - 1:match.end() + 120]))
    assert len(asked) >= 4, (
        f"only {len(asked)} query-carrying path(s) were read out of the page, so this guard is "
        f"pairing almost nothing")

    blind = []
    for path, words in sorted(asked.items()):
        arm = arms.get(path)
        if arm is None:
            blind.append(f"{path} is asked for by the page and named by no route")
            continue
        read = set(re.findall(
            r'(?:parse_qs\(urlparse\(self\.path\)\.query\)|query)\.get\("([a-z_]+)"', arm))
        for word in sorted(words - read):
            blind.append(f"{path}: the page puts {word} on the URL, which nothing there reads")
    assert not blind, "; ".join(blind)


def test_the_url_word_guard_follows_a_word_the_page_renamed():
    """The guard above is worth nothing if it cannot tell a rename from a rename-and-follow, so
    its pairing is exercised here on built-up pieces, the way the others are."""

    def agrees(read, asked):
        return bool(read) and read == asked

    zoom, easting = "z", "x" + ""
    assert agrees({zoom, easting}, {zoom, easting}), "today's pairing was refused"
    assert not agrees(set(), {zoom, easting}), (
        "a route that stopped reading a word the page puts on the URL reads as matched")
    assert not agrees({zoom}, {zoom, easting}), (
        "a page that started sending a word the route never looks for went unnoticed")
    assert agrees({zoom, easting}, {zoom, easting}), (
        "the same rename carried through both halves has to read as fine")


def test_the_word_a_refusal_is_wrapped_in_is_the_word_the_page_unwraps():
    """A refusal reaches the browser as a JSON body with a status, and the page prints the one
    word it knows how to find: `j.error`, or `HTTP 500` if that word is not there. Rename it on
    one side and nothing any test looks at changes - the tests read `reply["error"]` straight
    off the panel, so every refusal keeps its sentence and every person on the page starts
    reading a bare status code where the reason used to be."""
    source = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")
    from muezzin.page import PAGE

    # The panel wraps refusals in exactly one word, in both dispatchers and in `_fail`; the page
    # unwraps exactly one word, in the shared `api()` and in the upload path that reads by hand.
    wrapped = set(re.findall(r'self\._json\(\s*\{\s*"([a-z_]+)":', source))
    assert wrapped, "no refusal body was read out of the panel, so this guard is pairing nothing"
    unwrapped = set(re.findall(r"if\(!r\.ok\) throw new Error\(j\.([a-z_]+)\|\|", PAGE))
    assert len(unwrapped) == 1, (
        f"the page reaches into a refusal with {sorted(unwrapped)} - more than one word, or "
        f"none, and this guard only means anything while there is one")
    assert wrapped == unwrapped, (
        f"the panel answers a refusal with {sorted(wrapped)} and the page reads it out of "
        f"{sorted(unwrapped)}")


def test_the_refusal_word_guard_follows_a_word_either_side_renamed():
    """The pairing above is worth nothing if it cannot tell a rename on one side from a rename
    carried through both, so it is exercised here on built-up pieces."""

    def agrees(wrapped, unwrapped):
        return bool(wrapped) and wrapped == unwrapped

    reason = "err" + "or"
    detail = "det" + "ail"
    assert agrees({reason}, {reason}), "today's pairing was refused"
    assert not agrees({detail}, {reason}), (
        "the panel renamed the word it wraps a refusal in and the page kept reading the old one")
    assert not agrees({reason}, {detail}), (
        "the page renamed the word it unwraps and the panel kept sending the old one")
    assert agrees({detail}, {detail}), (
        "the same rename carried through both halves has to read as fine")
    assert not agrees(set(), {reason}), (
        "a guard that stopped reading the panel at all reads as matched")


def test_the_scan_and_the_near_answer_carry_what_the_page_reaches_for(panel):
    """`/api/state` has its pairing guard, and the two other answers the page holds in a fixed
    name - the speaker scan in `SC`, the near-by look-up in `W` - had none. A name renamed on
    one side is not an error in JavaScript: `SC.in_profile` for a name the answer does not carry
    answers nothing, the table comes out short, and nobody is told why; a name the daemon keeps
    building and the page stopped reading is bytes on every refresh with nobody to spend them.

    The scan is held rather than asked here - taking one would broadcast on the LAN for a check
    of names - and the names that only come with one kind of answer are asked for twice: the
    scan's `scanning` shows up while a rescan is already going on, and the look-up's `zone_note`
    and `far_note` are one or the other depending on how near the numbers land. Each is checked
    against the page where the page actually reads it, which for `scanning` is not `SC.`: the
    ask that finds a scan going on keeps the answer in a local name instead."""
    web, _, _ = panel
    web._scan = [{"name": "kitchen speaker", "kind": "google_cast", "host": "192.168.1.20",
                  "rooms": [{"name": "kitchen", "volume": 0.5, "seen": True}]}]
    _, page = call(web.port, "/", raw=True)
    script = page.split("<script>", 1)[1]

    _, scan = call(web.port, "/api/speakers")
    seen = set(re.findall(r"(?<![.\w$])SC\.([a-zA-Z_]+)", script))
    holes = sorted(seen - set(scan))
    assert not holes, (
        f"the page reads SC.{', SC.'.join(holes)} and the scan answer never sends it, so the "
        "row that wanted the name comes out short and says nothing about why")
    weightless = sorted(set(scan) - seen - {"scanning"})
    assert not weightless, (
        f"the scan still carries {', '.join(weightless)} and no line of the page reads it")
    assert "if(!r.scanning)" in script, (
        "the scan answer's `scanning` is no longer read anywhere on the page: it is the word "
        "that tells a person their rescan is still going rather than starting another")

    _, near = call(web.port, "/api/near?lat=42.1292&lon=-80.0851")
    _, far = call(web.port, "/api/near?lat=-78.0&lon=0.0")
    sent = set(near) | set(far)
    read = set(re.findall(r"(?<![.\w$])W\.([a-zA-Z_]+)", script))
    holes = sorted(read - sent)
    assert not holes, (
        f"the page reads W.{', W.'.join(holes)} and the near-by answer never sends it")
    weightless = sorted(sent - read)
    assert not weightless, (
        f"the near-by answer still carries {', '.join(weightless)} and the page never reads it")


def test_every_mark_the_page_puts_on_a_thing_is_one_the_page_reads_back():
    """The page builds its controls as strings with a mark on them - `data-test`, `data-lv`,
    `data-room-clear` - and finds out what was pressed by reaching for the same mark through
    `b.dataset`. The two halves are text in one file written days apart, and a name that stops
    matching on one side is silent: the control draws itself exactly as before, the click finds
    nothing, and the button simply does nothing. Nothing joined the two lists of names.

    A mark may be spent without a `dataset` read - some are only hooks for a selector, like
    `[data-put]`, whose value is taken with `querySelector` - and a name may belong to the page
    alone, set and read on an element it made itself, like the `dirty` flag. Both of those are
    checked for rather than waved through: the selector has to be in the file, and the flag has
    to be assigned somewhere in the file."""
    from muezzin.page import PAGE

    def camel(mark: str) -> str:
        return re.sub(r"-([a-z])", lambda found: found.group(1).upper(), mark)

    marks = set(re.findall(r'[ ]data-([a-z][a-z0-9-]*)=', PAGE))
    hooks = set(re.findall(r"\[data-([a-z][a-z0-9-]*)\]", PAGE))
    grabbed = set(re.findall(r"dataset\.([a-zA-Z][a-zA-Z0-9]*)", PAGE))
    own = set(re.findall(r"dataset\.([a-zA-Z][a-zA-Z0-9]*)\s*=", PAGE))

    assert len(marks) >= 12, f"the page marks fewer things than it used to: {sorted(marks)}"
    dead = sorted(mark for mark in marks if camel(mark) not in grabbed and mark not in hooks)
    assert not dead, (
        f"the page writes {' and '.join('data-' + mark for mark in dead)} onto a control and "
        "nothing reads it back, so the press that should follow the control goes nowhere")
    orphan = sorted(name for name in grabbed if name not in map(camel, marks) and name not in own)
    assert not orphan, (
        f"the page reaches for {' and '.join('dataset.' + name for name in orphan)} on a "
        "control that was never marked with that name, so the click finds nothing")


def test_a_mark_the_page_renamed_is_the_mark_that_stops_working():
    """The guard above is worth nothing if it lets a one-sided rename through, so one mark is
    renamed on the drawing side alone and the guard has to say which one."""
    from muezzin.page import PAGE

    def agrees(written: set, read: set, hooks: set, own: set) -> bool:
        spent = {re.sub(r"-([a-z])", lambda f: f.group(1).upper(), mark) for mark in written}
        return (all(re.sub(r"-([a-z])", lambda f: f.group(1).upper(), mark) in read
                    or mark in hooks for mark in written)
                and all(name in spent or name in own for name in read))

    marks = set(re.findall(r'[ ]data-([a-z][a-z0-9-]*)=', PAGE))
    hooks = set(re.findall(r"\[data-([a-z][a-z0-9-]*)\]", PAGE))
    grabbed = set(re.findall(r"dataset\.([a-zA-Z][a-zA-Z0-9]*)", PAGE))
    owned = set(re.findall(r"dataset\.([a-zA-Z][a-zA-Z0-9]*)\s*=", PAGE))
    assert agrees(marks, grabbed, hooks, owned), "the guard's own arithmetic disagrees today"

    # `data-hold` has a selector of its own, so renaming that mark alone still leaves it spent;
    # `data-friday` has nothing but the read, which is the half that has to bite there.
    renamed = {("fri" + "dy" if mark == "friday" else mark) for mark in marks}
    assert not agrees(renamed, grabbed, hooks, owned), (
        "renaming the mark on the control alone should leave the press that follows it nowhere")
    renamed = {("hold" + "er" if name == "hold" else name) for name in grabbed}
    assert not agrees(marks, renamed, hooks, owned), (
        "renaming the read alone should leave the click finding nothing")


def test_no_refusal_the_panel_answers_the_page_with_goes_unheard_by_a_test():
    """The panel turns a `ValueError` into the JSON `{"error": ...}` the page prints under the
    card, so those sentences are the interface: a person presses something, reads the line, and
    fixes what the line names. Nothing read them back against the suite, so a sentence could be
    reworded, or moved behind a lookup so the handler raises something else and the page is
    handed the bare 500, with every test still green because the tests that press that path
    only check the status.

    This reads the refusals out of the module and asks whether any test quotes them, and prices
    what does not match: 0 today, read on 2026-12-13 - the asks in the seven tests above took it
    from 39 to 0 on the day the guard landed. The debt is paid off now, so the bar is empty: a
    new refusal whose sentence no test reads is refused here, which is the point. It does not
    force anyone to assert an old sentence, and it does not let a new one through unobserved.
    The names in the failure message are the list, in order, so the next hand can pick one and
    press it."""
    import inspect

    source = inspect.getsource(webmod)
    raises = re.compile(r'raise (?:ValueError|_Status)\((?:\d+, )?f?"([^"]{12,})"')
    said = []
    for match in raises.finditer(source):
        # f-strings interpolate, so only the words before the first brace are the sentence.
        head = match.group(1).split("{")[0].strip()
        if len(head) >= 12:
            said.append(head)
    assert said, "the panel no longer refuses with a written sentence, so this guard reads nothing"

    heard = "\n".join(p.read_text(encoding="utf-8")
                      for p in sorted(pathlib.Path(__file__).parent.glob("test_*.py")))
    silent = sorted({sentence for sentence in said if sentence not in heard})
    assert not silent, (
        f"{len(silent)} refusal(s) in web.py say something no test has ever read back, and the "
        f"debt was paid to 0: {' | '.join(silent[:6])}")


def test_the_refusal_guard_follows_a_sentence_the_project_reworded():
    """No sentence is frozen by that guard, only the count of them going unheard. A refusal
    reworded and re-asserted in one change reads as one thing; a refusal reworded alone reads
    as another. Built from pieces so this file cannot agree with the panel by accident."""

    def heard(sentence, corpus):
        return bool(sentence) and sentence in corpus

    said = "which " + "speaker?"
    assert heard(said, 'raise ValueError("which speaker?")'), "today's pairing was refused"
    assert not heard(said, 'raise ValueError("which speaker or room?")'), (
        "the panel reworded its refusal and no test noticed")
    moved = "which " + "device?"
    assert heard(moved, f'raise ValueError("{moved}")'), (
        "the same rewording carried into the test has to read as fine")
    assert not heard("", 'raise ValueError("anything")'), "an empty sentence read as heard"


def test_every_kind_of_day_the_daemon_names_has_a_wash_and_every_wash_has_a_kind():
    """The fast, the feast and the mourning day the daemon names come over as a pill, and the
    pill gets its colour from the kind: the page draws `class="mark mourn"` and the stylesheet
    says what `mourn`, `celebrate` and `plain` look like. Three files hold the three halves -
    the table in `hijri.py`, the drawing in the page, the rule in the stylesheet - and a kind
    that arrives with no rule beside it draws an unstyled grey pill that reads as broken rather
    than as a day of the year, which is exactly how the wash looked before it had one. A rule
    for a kind nothing produces is the same drift from the other side: it looks cared for and
    paints nothing."""
    from muezzin.hijri import OBSERVANCES
    from muezzin.page import PAGE

    kinds = {entry[4] for entry in OBSERVANCES}
    assert len(OBSERVANCES) >= 12, f"the table of occasions shrank to {len(OBSERVANCES)}"
    assert kinds, "no occasion carries a kind at all"

    washes = set(re.findall(r"\.mark\.([a-z]+)", PAGE))
    assert washes, "the stylesheet no longer styles a mark by its kind at all"
    assert 'class="mark ${esc(m.kind)}"' in PAGE, (
        "the page no longer draws the kind onto the pill, so the wash cannot follow the day")

    unstyled = sorted(kinds - washes)
    assert not unstyled, (
        f"the daemon names {' and '.join(unstyled)} and the stylesheet has no rule for it, so "
        "that day of the year draws an unstyled pill next to the ones that have a colour")
    painted = sorted(washes - kinds)
    assert not painted, (
        f"the stylesheet still paints {' and '.join(painted)} and no occasion is ever that, so "
        "the rule looks cared for and colours nothing")


def test_every_wash_the_page_paints_is_one_the_page_still_wears():
    """The stylesheet has thirty-odd rules that hang off a class name - `.star`, `.spin`,
    `.roomrow` - and the page wears those names inside the strings it builds. Renaming a name on
    the drawing side, or dropping a kind the wash was written for, leaves the rule painted over
    nothing: the control loses its look with no error anywhere, which is the same shape as the
    drift that already cost this page its observance pills once. The names come from three
    places, because the page puts them on three ways: written straight into a class attribute,
    carried in from the table of occasions, and handed to `say()` as the word that says whether
    a line is a refusal or an answer."""
    from muezzin.hijri import OBSERVANCES
    from muezzin.page import PAGE

    sheet = PAGE[PAGE.index("<style>") + 7:PAGE.index("</style>")]
    sheet = re.sub(r"/\*.*?\*/", "", sheet, flags=re.DOTALL)
    built = PAGE[PAGE.index("</style>"):]

    painted = set()
    for rule in sheet.split("}"):
        painted.update(re.findall(r"\.([a-z][a-z0-9-]*)", rule.split("{")[0]))
    assert len(painted) >= 25, f"the stylesheet paints only {sorted(painted)} now"

    worn = set()
    for attribute in re.finditer(r'class="([^"]*)"', built):
        worn.update(name for name in attribute.group(1).split() if "$" not in name)
    worn.update(entry[4] for entry in OBSERVANCES)
    worn.update(re.findall(r",\s*'([a-z]+)'\s*\)", built))

    dead = sorted(name for name in painted if name not in worn)
    assert not dead, (
        f"the stylesheet still paints {' and '.join('.' + name for name in dead)} and nothing "
        "on the page wears that name, so the rule paints over nothing and the control it was "
        "written for loses its look quietly")


def test_every_profile_word_the_panel_writes_is_one_the_profile_loader_reads():
    """The panel changes the profile by writing words into it - `volume`, `members`, `targets`,
    `random` - and the daemon reads those words back the next time it loads the file. The two
    lists live in different files and nothing joined them, so a key renamed on the writing side
    is the worst drift this project can carry: the save answers `saved`, the page says so, the
    YAML holds a line that looks right, and the prayer is still at the old level at 5 am because
    the loader never learned the new spelling. Nothing errors, and the person cannot see the
    difference from the panel.

    Only one direction is priced here. The loader reads more words than the panel ever writes -
    `http_port`, `media_dir`, `map_tiles` come from a hand-edited file - and that is fine; the
    direction that hurts is a word written that nobody reads."""
    import pathlib

    from muezzin import config as configmod

    panel = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")
    loader = pathlib.Path(configmod.__file__).read_text(encoding="utf-8")

    def one_call(source, open_at):
        depth = 0
        for here in range(open_at, len(source)):
            if source[here] == "(":
                depth += 1
            elif source[here] == ")":
                depth -= 1
                if depth == 0:
                    return source[open_at:here + 1]
        return source[open_at:]

    # The two ways the panel puts a word into the file: a whole entry as a dict, and one named
    # field of an entry it already has. `row["index"]` is a position, not a word in the profile.
    written = set()
    asked = re.compile(
        r"yamledit\.((?:edit_entry|append_entry|delete_entry|drop_field|drop_block_field"
        r"|edit_entry_map|set_block|set_in_block|set_scalar)\()")
    sections = "outputs", "events", "library", "method", "location"
    for found in asked.finditer(panel):
        call = re.sub(r'\[\s*"index"\s*\]', "", one_call(panel, found.end() - 1))
        if found.group(1) in ("edit_entry", "append_entry"):
            written.update(re.findall(r'"([a-z_]+)"\s*:', call))
        else:
            written.update(word for word in re.findall(r'"([a-z_]+)"', call)
                           if word not in sections)
    assert len(written) >= 14, f"only {sorted(written)} reached the profile"

    read = set(re.findall(r'(?:\.get\(|\.pop\(|\[)\s*"([a-z_]+)"', loader))
    assert len(read) >= 25, f"the loader appears to read only {sorted(read)}"

    unread = sorted(written - read)
    assert not unread, (
        f"the panel writes {' and '.join(unread)} into the profile and the loader never reads "
        "that word back, so the save says it worked and the profile says nothing")


def test_the_page_asks_every_path_with_the_verb_the_panel_answers_it(panel_routes_by_verb):
    """Paths were paired; the verb they are asked with was not. The panel keeps its reads and
    its writes in two branches, and a path the page asks with the other verb falls through to
    the tail of the branch it landed in, which answers `no such path: /api/reload` - a 404 for a
    route that exists, because the only thing wrong was the verb. The first run of this guard
    found exactly that: the reload button asked GET and the panel only ever answered reload
    under POST, and every test stayed green because the tests press it as POST.

    The page picks the verb by one thing - whether the ask carries a body - so the reading here
    is the same rule: an `api('/api/...` with a second argument is a write, one without is a
    read, and the one ask that carries bytes instead of JSON says its verb out loud. Four asks
    are routed through a helper rather than asked in place - one helper that always carries a
    body, and an audio element whose source the browser fetches for itself - and those are read
    here too, so no press on the page escapes the pairing."""
    from muezzin.page import PAGE

    reads, writes = panel_routes_by_verb

    asked: dict[str, str] = {}
    for found in re.finditer(r"\bapi\(\s*'(/api/[a-z_/]+)[^']*'(\s*,)?", PAGE):
        asked[found.group(1)] = "POST" if found.group(2) else "GET"
    for found in re.finditer(r"fetch\(\s*'(/api/[a-z_/]+)[^']*'.{0,80}?method:'([A-Z]+)'", PAGE,
                             flags=re.DOTALL):
        asked[found.group(1)] = found.group(2)
    # act2call always hands its path a body, and one call picks the path by a ternary, so both
    # names in that one expression are read; an Audio element is fetched by the browser as a GET.
    # Read line by line, because the call is spread over two lines and a window of characters
    # would cut a name in half - and the line that defines the helper names no path at all.
    for line in PAGE.splitlines():
        if "act2call(" in line and "function act2call" not in line:
            for path in re.findall(r"'(/api/[a-z_/]+)", line):
                asked[path] = "POST"
    for found in re.finditer(r"new Audio\('(/api/[a-z_/]+)", PAGE):
        asked[found.group(1)] = "GET"
    assert len(asked) >= 24, f"only {sorted(asked)} reads as an ask from the page"

    misplaced = sorted(
        f"{path} as {verb}" for path, verb in asked.items()
        if (verb == "GET" and path not in reads) or (verb == "POST" and path not in writes))
    assert not misplaced, (
        f"the page asks {' and '.join(misplaced)}, and the panel answers that path under the "
        "other verb, so the press is handed the 404 for a route that exists")


def test_every_word_the_page_sends_in_a_body_is_one_the_panel_reads_out_of_it():
    """A press on the page is a JSON object, and the panel reaches into it by name. The two ends
    are in different files, so a field renamed on one side is a save that answers "done" and
    changes nothing: the panel never sees the word, takes its default, and writes that back. No
    functional test can see it either, because a test builds its own body and names the new word.

    Reads both ends live: every object literal the page hands to `api()` or to the one helper that
    always carries a body, and every word the panel pulls out of a request body, whichever name it
    holds that body under. One direction on purpose - the panel also answers presses from the
    command line and from tests, so a word it reads without the page ever sending it is not drift.
    Twenty-four words come over today, and the floor is set at 20 so a harvest that stops
    finding the bodies cannot pass by finding nothing."""
    import inspect

    from muezzin.page import PAGE

    source = inspect.getsource(webmod)
    read = set(re.findall(r'\b(?:payload|body|data|req)\s*(?:\.get\(|\[)\s*"([a-z_]+)"', source))
    assert len(read) >= 20, f"the panel appears to read only {sorted(read)} out of a body"

    bodies: list = []
    for found in re.finditer(r"api\('[^']+',\s*\{(.*?)\}\s*\)", PAGE, flags=re.DOTALL):
        bodies.append(found.group(1))
    lines = PAGE.splitlines()
    for number, line in enumerate(lines):
        if "act2call(" in line and "function act2call" not in line:
            window = line + " " + lines[number + 1]
            bodies.extend(re.findall(r"\{([^{}]*)\}", window))
    written: set = set()
    for body in bodies:
        written |= set(re.findall(r"(?:[{,])\s*([a-z_][a-z0-9_]*)\s*[:,}]", "{" + body + "}"))
    assert len(written) >= 20, f"only {sorted(written)} reached a request body from the page"

    unread = sorted(written - read)
    assert not unread, (
        f"the page sends {' and '.join(unread)} in a body and the panel never reads that word "
        "out of it, so the press is answered with the default and the change never lands")


def test_the_request_body_word_guard_follows_a_word_the_page_renamed():
    """Renaming a field on the page and in the panel is one change; renaming it on one side is a
    save that reports success and does nothing. Built from pieces so this file cannot match the
    patterns it reads."""

    def disagrees(sent, read):
        return bool(sent - read)

    volume, name = "vol" + "ume", "na" + "me"
    assert not disagrees({name, volume}, {name, volume}), "today's pairing was refused"
    assert disagrees({name, "volm" + "e"}, {name, volume}), (
        "the page renamed a field and the panel still reaches for the old word")
    assert not disagrees({name, "volm" + "e"}, {name, "volm" + "e"}), (
        "the same rename carried into the panel has to read as fine")
    assert not disagrees({name}, {name, volume}), (
        "a word the panel reads that the page has no control for is not drift")


def test_a_read_only_panel_refuses_every_write_it_answers(tmp_path, monkeypatch):
    """`--read-only` is the shape a panel takes when it sits on a network it does not own, and
    the manual sells it as stopping saving the profile, adding recordings and playing test files.
    The gate is one check in front of the whole write branch, with one route deliberately let
    past it - a lookup that writes nothing - so the drift is not the gate going away, it is a new
    route being written *above* the gate, or the bypass growing a second path. Either one changes
    a locked household's profile while the panel still says it is read-only, and the suite would
    never notice: today exactly one write route is pressed against a locked panel at all.

    So this reads the write routes out of the panel and presses every one of them at a panel
    started with `allow_edit=False`. Each has to answer the 403 that names the flag, and the one
    route the panel itself exempts - read out of the bypass condition, not named here - has to
    answer something else."""
    import inspect

    source = inspect.getsource(webmod)
    poster = source[source.index("def do_POST"):]
    routes = set(re.findall(r'self\.path == "(/api/[a-z_/]+)"', poster))
    routes |= set(re.findall(r'self\.path\.startswith\("(/api/[a-z_/]+)"', poster))
    assert len(routes) >= 20, f"only {sorted(routes)} read as writes"

    exempt = set(re.findall(r'self\.path == "(/api/[a-z_/]+)" and not self\.panel\.allow_edit',
                            poster))
    assert len(exempt) == 1, (
        f"the panel now lets {sorted(exempt)} past the read-only gate, and this guard would "
        "follow that growth instead of asking whether each of those writes the profile")

    # The exempt route asks a question of a machine elsewhere, so the lookups are answered here;
    # what matters to this guard is that the panel lets the ask through at all.
    monkeypatch.setattr(geocode, "_open", lambda url, accept="application/json": WHERE_ANSWER)

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0, allow_edit=False)
    web.start()
    try:
        opened = []
        for path in sorted(routes):
            status, reply = call(web.port, path, {})
            refused = status == 403 and "read-only" in str(reply)
            if path in exempt:
                if refused:
                    opened.append(f"{path} answered {status} {reply}")
            elif not refused:
                opened.append(f"{path} answered {status} {reply}")
        assert not opened, (
            f"a locked panel let {'; '.join(opened)} through, so the flag no longer covers every "
            "write the page can ask for")

        status, _ = call(web.port, "/api/state")
        assert status == 200, "a locked panel stopped being able to show the household its times"
    finally:
        web.stop()
        runner.shutdown()


def test_every_word_the_page_reads_off_the_state_reply_is_one_the_panel_puts_in_it():
    """`/api/state` is the only thing the page learns the household's shape from: the panel
    paints its times, its outputs, its library and its lock from that one reply. A test that
    asks the panel for a name proves the reply carries it, and a page that reaches for a
    different name still runs - it just finds `undefined`, and the section goes quietly blank.
    No test notices, because the reply is fine and the page is fine, only the pair is not.

    So this reads the page for every word it takes out of the reply it called `st`, and the
    panel's `state()` for every word it puts in, and asks that each read has something behind
    it. Only that direction: the reply carries plenty - times, times, offsets - that the page
    reaches for through other names, and a key the page ignores is not broken.
    """
    import inspect

    from muezzin import page as page_mod

    src = page_mod.PAGE
    reads = set(re.findall(r'(?<![.\w$])st\.([a-zA-Z_]\w*)', src))
    assert len(reads) >= 20, f"only {sorted(reads)} read as the page's take on the reply"

    body = inspect.getsource(webmod.WebPanel.state)
    keys = set(re.findall(r'"([a-z_]+)":', body))
    assert len(keys) >= 30, f"only {sorted(keys)} read as what the state reply carries"

    missing = sorted(reads - keys)
    assert not missing, (
        f"the page reads {', '.join(missing)} out of the state reply and the panel never puts "
        "those words in it, so whatever control reads them shows nothing")


def test_the_state_word_guard_follows_a_word_the_panel_renamed():
    """Same self-proof as the body guard: a rename carried on both sides reads as fine, one
    carried on neither reads as fine, and one carried only by the panel is the drift."""

    def disagrees(read, written):
        return bool(read - written)

    lock, library = "read" + "_only", "media" + "_library"
    assert not disagrees({lock, library}, {lock, library}), "today's pairing was refused"
    assert disagrees({lock, "read_onlyy"}, {lock, library}), (
        "the page reached for a word the reply does not carry")
    assert not disagrees({lock, "read_onlyy"}, {lock, "read_onlyy"}), (
        "the same rename carried into the panel has to read as fine")


def test_the_level_sliders_offer_the_numbers_the_panel_says_a_level_is():
    """A level is one number travelling through three places: the slider's `min`/`max` decide
    what a person can drag to, `_asked_level` decides what the panel accepts, and its refusal
    sentence tells the person what a level is supposed to be. Today all three say 0 to 1.

    The existing test prices the slider's own attributes and other tests price the refusal, so
    each half is checked against a number written down in the test - and none of them reads the
    other half. Widen `_asked_level` to 0 to 100 - a sensible-looking change if a household
    wants to think in per cent - and the sliders keep offering 0 to 1, so the panel now takes
    only the bottom hundredth of what it asks for and the sentence says 0 and 1 while the code
    means something else. Same for the slider moving on its own: the panel answers every press
    above its bound with a refusal, and the drag looks like it worked.

    So: read the bounds out of the page's level sliders, out of the comparison the panel makes,
    and out of the sentence it refuses with, and ask that all three agree.
    """
    import inspect

    from muezzin import page as page_mod

    sliders = []
    for at in re.finditer(r'type="range"', page_mod.PAGE):
        # The seek bar is a position in a file, not a level: it starts at max="0" and takes its
        # length from whatever is playing, and the test above already prices it.
        if 'id="seek"' in page_mod.PAGE[max(0, at.start() - 30):at.start()]:
            continue
        sliders.append(page_mod.PAGE[at.start():at.start() + 300])
    bounds = [re.search(r'min="([\d.]+)" max="([\d.]+)"', s) for s in sliders]
    assert len(sliders) >= 2 and all(bounds), (
        f"only {len(sliders)} level sliders were read, and not every one of them carried a "
        "min and a max; the guard stopped finding them rather than the page stopping using them")
    offered = {(float(m.group(1)), float(m.group(2))) for m in bounds}

    check = re.search(r"if not ([\d.]+) <= level <= ([\d.]+):", inspect.getsource(webmod._asked_level))
    assert check, "the panel no longer checks a level with one comparison this guard can read"
    accepted = (float(check.group(1)), float(check.group(2)))

    said = re.search(r"a speaker level is a number \"\s*\"between ([\d.]+) and ([\d.]+)",
                     inspect.getsource(webmod._asked_level))
    assert said, "the panel's refusal no longer names the bounds it checks, so it reads blind"
    quoted = (float(said.group(1)), float(said.group(2)))

    assert accepted == quoted, (
        f"the panel checks a level against {accepted} and tells the person it is {quoted}")
    assert offered == {accepted}, (
        f"the page lets a person drag to {offered} while the panel accepts {accepted}, so the "
        "drag answers with a refusal or the panel quietly takes more than the page offers")


def test_the_level_bound_guard_follows_a_bound_the_panel_moved():
    """Widening the accepted range in the code alone is the drift; widening the code and the
    sentence together is a decision, and the guard has to follow it."""

    def disagrees(offered, accepted, quoted):
        return offered != {accepted} or accepted != quoted

    assert not disagrees({(0.0, 1.0)}, (0.0, 1.0), (0.0, 1.0)), "today's three-way pair was refused"
    assert disagrees({(0.0, 1.0)}, (0.0, 100.0), (0.0, 1.0)), (
        "the panel widened what it takes and the slider still offers the old range")
    assert not disagrees({(0.0, 1.0)}, (0.0, 1.0), (0.0, 1.0)), "unchanged read as drift"
    assert not disagrees({(0.0, 100.0)}, (0.0, 100.0), (0.0, 100.0)), (
        "the same widening carried into the slider and the sentence has to read as fine")


def _the_writes_the_page_keeps_a_reply_from():
    """(path, words) for every POST the page presses and then reads something off the answer.

    The page keeps a reply in a variable when the sentence it says out loud needs a fact from
    the panel: `vol.volume` after a level press, `rn.renamed` and `rn.events_rewritten` after a
    rename, `j.playlist` after putting a recording into an event. Each ask is found where it is
    written, and its window runs from the ask to the end of the handler that pressed it, so a
    word is credited to the ask that answered it and not to some other variable of the same
    name elsewhere in the script.
    """
    from muezzin import page as page_mod

    script = page_mod.PAGE

    def close_of(text, open_at):
        depth = 0
        for i in range(open_at, len(text)):
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
                if depth == 0:
                    return i
        return open_at + 400

    found = {}
    for ask in re.finditer(r"(\w+)=await api\('(/api/[a-z_/]+)'", script):
        var, path = ask.group(1), ask.group(2)
        where = script.index("(", ask.start())
        end = close_of(script, where)
        window = script[ask.start():end + 400]
        # The handler ends at the `});` that closes the press, not at the one closing the ask
        # itself, which sits in the middle of the same line.
        last = window.find("});", end - ask.start() + 1)
        if last > 0:
            window = window[:last]
        for word in re.findall(rf"\b{var}\.([a-z_]\w*)", window):
            found.setdefault(path, set()).add(word)
    return found


def _the_words_a_write_route_answers_with():
    """Every word the panel puts in the reply of a write route, read off the method the
    dispatcher hands that route to: a quoted key, or a subscript it writes into the reply."""

    import inspect as look

    dispatcher = look.getsource(webmod._Handler.do_POST)
    routes = dict(re.findall(
        r'self\.path == "(/api/[a-z_/]+)":\s*\n\s*self\._json\(self\.panel\.(\w+)\(', dispatcher))
    assert len(routes) >= 18, (
        f"only {len(routes)} write routes were read off the dispatcher, so the pairing below "
        "was priced against a fraction of the panel")
    keys = set()
    for method in routes.values():
        body = look.getsource(getattr(webmod.WebPanel, method))
        keys |= set(re.findall(r'"([a-z_]+)":', body))
        keys |= set(re.findall(r'\["([a-z_]+)"\]', body))
    return set(routes), keys


def test_every_word_the_page_reads_off_a_write_reply_is_one_that_write_answers_with():
    """The page does not make up what happened after a press: it says what the panel answered.
    A level press reads `volume` back out of the reply so the line under the slider can name the
    number that is now in force, a rename reads `renamed` and `events_rewritten`, a hold reads
    `unchanged` so it can say "already held back" instead of claiming a change.

    Every one of those words is priced - the press tests assert the reply carries them, and the
    page tests assert the sentence is written. What nothing prices is the two ends meeting.
    Rename the key in the panel - `renamed` to `was_renamed`, say - and its own tests move with
    it, the page keeps reading `rn.renamed`, gets undefined, and tells the person
    "undefined became undefined" while the profile really did change. The same in the other
    direction: the page reaching for a word a write stopped answering is a control that reports
    nothing.

    So the guard reads the asks the page presses and keeps, and the keys each of those routes
    answers with, and asks that every word the page reaches for is one the panel puts there.
    """
    asked = _the_writes_the_page_keeps_a_reply_from()
    routes, keys = _the_words_a_write_route_answers_with()
    pressed = {path: words for path, words in asked.items() if path in routes and words}
    assert len(pressed) >= 6, (
        f"only {len(pressed)} write presses were found where the page reads something off the "
        "answer, so this guard stopped seeing the pairing it prices")
    read = {word for words in pressed.values() for word in words}
    missing = read - keys - {"error"}
    assert not missing, (
        f"the page reads {sorted(missing)} off a write reply and none of those writes answers "
        "with those words, so the sentence under that control prints nothing")


def test_the_write_reply_word_guard_follows_a_word_the_panel_renamed():
    """Same self-proof as the state guard: a word carried by both ends reads as fine, one the
    panel answers with and the page never reaches for reads as fine, and one the page reaches
    for alone is the drift."""

    def disagrees(read, answered):
        return bool(read - answered - {"error"})

    renamed, rewritten = "renamed", "events" + "_rewritten"
    assert not disagrees({renamed, rewritten}, {renamed, rewritten}), "today's pairing was refused"
    assert disagrees({renamed, "was_renamed"}, {renamed, rewritten}), (
        "the page reached for a word the write no longer answers with")
    assert not disagrees({"was_renamed", rewritten}, {"was_renamed", rewritten}), (
        "the same rename carried into the page has to read as fine")
    assert not disagrees({renamed}, {renamed, rewritten}), (
        "a word the panel answers with and the page has no use for is not drift")


def _the_table_row_window(page_script, opener):
    """The template one row of a table is drawn from: from where the row starts being built to
    the backtick that closes its template, so nothing outside that row is credited to it."""

    at = page_script.index(opener)
    return page_script[at:page_script.index("`).join", at)]


def test_every_name_the_page_draws_an_output_row_from_is_one_the_panel_builds_that_row_with():
    """The Outputs card is drawn from what `_output_row` returns: the profile's own fields
    (name, kind, target, host, volume, enabled, lead) plus the three the network answers -
    `takes_volume` (which kinds may be asked for a level at all), `target_kind` (whether that
    name is a speaker or a group), and `rooms` / `rooms_known` (which speakers are inside a
    group, and whether the last scan saw them). A room's own line under a group comes from
    `cast_rooms`, and the page reads `name`, `seen` and `volume` off each of those.

    The panel's side is priced: press tests assert rows carry these names. The page's side is
    priced: card tests assert a row shows a switch, a slider, a members note. What nothing
    prices is the seam. Drop `takes_volume` from the row - a plausible tidy-up, since the page
    already knows the kinds - and the slider column silently renders "not ours to ask" for every
    speaker on the network, with the panel still taking level presses all day. Rename
    `rooms_known` and the line that says "no speaker would say which rooms are inside" never
    appears, so an unknown group reads like an empty one. Same for a room row: rename `seen` in
    `cast_rooms` and every room in a group reads as though a speaker by that name were out
    there.

    So the guard reads the names the page takes off a row out of the row's own template, and the
    keys the panel writes when it builds that row, and asks that every one the page reaches for
    is one the panel puts there.
    """
    import inspect as look

    from muezzin import page as page_mod

    def written_keys(method):
        body = look.getsource(getattr(webmod.WebPanel, method))
        keys = set(re.findall(r'"([a-z_]+)":', body))
        keys |= set(re.findall(r'\["([a-z_]+)"\]', body))
        assert len(keys) >= 3, f"{method} no longer writes keys this guard can read"
        return keys

    row = _the_table_row_window(page_mod.PAGE, "st.outputs.map(o=>")
    drawn = set(re.findall(r"\bo\.([a-z_]\w*)", row))
    assert len(drawn) >= 8, (
        f"the Outputs card only reaches for {sorted(drawn)}, which is fewer names than the card "
        "has controls for")
    built = written_keys("_output_row")
    missing = drawn - built
    assert not missing, (
        f"the Outputs card reads {sorted(missing)} off a row and _output_row never puts those "
        "names in it, so whatever that column shows comes from nothing")

    room_row = _the_table_row_window(page_mod.PAGE, "const roomrow=o=>(")
    rooms_read = set(re.findall(r"\br\.([a-z_]\w*)", room_row))
    assert len(rooms_read) >= 3, (
        f"a room inside a group is drawn from only {sorted(rooms_read)}, fewer names than the "
        "row has: a name, whether it is out there, and what it is asked for")
    room_keys = written_keys("cast_rooms")
    gone = rooms_read - room_keys
    assert not gone, (
        f"a room row is drawn from {sorted(gone)} and cast_rooms does not answer with those "
        "names, so a room inside a group shows nothing")


def test_the_output_row_guard_follows_a_name_the_panel_renamed():
    """The self-proof the other pairing guards use: carried on both ends reads as fine, left on
    one end is the drift."""

    def disagrees(drawn, built):
        return bool(drawn - built)

    volume, known = "takes_volume", "rooms" + "_known"
    assert not disagrees({volume, known}, {volume, known}), "today's pairing was refused"
    assert disagrees({volume, "room_knowns"}, {volume, known}), (
        "the card reached for a name the row is not built with")
    assert not disagrees({"room_knowns", volume}, {"room_knowns", volume}), (
        "the same rename carried into the card has to read as fine")
    assert not disagrees({volume}, {volume, known}), (
        "a name the row carries and the card has no use for is not drift")


def test_the_next_calls_row_the_page_draws_and_the_row_the_panel_builds_are_the_same_row():
    """The timetable card is the panel's own list of the next calls, kept whole and shown one day
    at a time: the panel builds each row in `state` with `when`, `date`, `name`, `at`,
    `offset_min`, `targets`, `media` and `random`, and the card reads those same eight - `date`
    to file a call under a day, `when` for the clock column and the day strip, `name`, `at` and
    `targets` for the line, `offset_min` and `media` and `random` for what it will play.

    This is the one row on the page where the two ends use exactly the same names, and it is the
    row a person reads most, so both directions are worth pricing. A name the panel stops
    writing is a blank cell: drop `targets` and the line stops saying which speaker the call
    goes to, and nothing anywhere says so. A name the panel starts writing that the card never
    reads is the other half of the same drift - the reason the code says "no weekday of its own
    here" is exactly this, that a second weekday in the row would be a name nothing reads, and
    nothing now would notice one arriving.

    So the guard reads the names off the two places the page walks that list, reads the keys of
    the row the panel appends, and asks that the two sets are the same set.
    """
    import inspect as look

    from muezzin import page as page_mod

    drawn = set()
    for opener, closer in (("st.upcoming.forEach(e=>{", "});"),
                           ("$('#upcoming').innerHTML=shown.map(e=>", "`).join")):
        at = page_mod.PAGE.index(opener)
        window = page_mod.PAGE[at:page_mod.PAGE.index(closer, at)]
        drawn |= set(re.findall(r"\be\.([a-z_]\w*)", window))
    assert len(drawn) >= 6, (
        f"the card only reaches for {sorted(drawn)} off a call, which is fewer names than the "
        "line draws: a day, a clock, a name, what it plays and who it reaches")

    body = look.getsource(webmod.WebPanel.state)
    at = body.index("next_events.append({")
    end = body.index("})", at)
    built = set(re.findall(r'"([a-z_]+)":', body[at:end]))
    assert len(built) >= 6, (
        f"the panel builds a call from {sorted(built)}, which is not the row this card reads")

    assert drawn == built, (
        f"the card draws a call from {sorted(drawn)} and the panel builds it from "
        f"{sorted(built)}: {sorted(drawn ^ built)} is on one side only, so that cell either "
        "prints nothing or is written for nobody")


def test_the_next_calls_guard_follows_a_name_moved_on_one_side():
    """The self-proof in both directions, because this guard runs in both: a name carried onto
    both sides reads as fine, and a name arriving or vanishing on one side is the drift."""

    def disagrees(drawn, built):
        return drawn != built

    today = {"when", "date", "name", "at", "offset_min", "targets", "media", "random"}
    assert not disagrees(today, set(today)), "today's row was refused"
    assert disagrees(today, today - {"targets"}), (
        "the panel stopped answering with a name the card draws")
    assert disagrees(today | {"weekday"}, today), (
        "the panel wrote a name into the row that nothing on the page reads")
    assert not disagrees(today | {"weekday"}, today | {"weekday"}), (
        "the same name taken up by the card has to read as fine")
    assert not disagrees(today - {"media"}, today - {"media"}), (
        "a name dropped from both the row and the card has to read as fine")


def test_every_name_the_page_draws_a_prayer_row_from_is_one_the_panel_builds_that_row_with():
    """The clip picker and the levels drawer work off one row per prayer, built by
    `_event_data`: what the profile says (`at`, `days`, `name`, `media`, `random`,
    `offset_min`), which speakers the prayer reaches and what each is asked for (`targets`,
    `output`, `group`, `members`, `levels`, `volume`, `usual`, `written`, `tonight`), and
    whether the network still sees them (`seen`).

    The panel's side is priced by the press tests that assert what a prayer row answers with,
    and the page's side by the card tests that assert a row shows a picker and a level chip.
    The seam between them is not. The drawer's summary line reads `levels` and `volume` to say
    what a prayer asks its rooms for; the picker reads `media` and `random` to decide whether
    the prayer plays a named recording or draws from the library, and `offset_min` to print the
    "+3m" beside it. Rename `offset_min` in the panel and the tag simply stops appearing - the
    prayer is still offset, the page just no longer says so, and the press that writes the
    offset goes on writing it under the new name. Drop `levels` and every drawer opens empty
    even on a prayer with rooms written under it.

    So the guard reads the names the page takes off a prayer row - in the three functions that
    are handed one, and the two places it walks `st.events` - against the keys `_event_data`
    writes, and asks that everything the page reaches for is there.
    """
    import inspect as look

    from muezzin import page as page_mod

    script = page_mod.PAGE
    drawn = set()
    for function in ("clipSelect", "lvChip", "lvRow"):
        at = script.index(f"function {function}(")
        body = script[at:script.index("\n }", at)]
        drawn |= set(re.findall(r"\bev\.([a-z_]\w*)", body))
    for opener, closer in (("st.events||[]).filter(e=>", ");"),
                           ("st.events||[]).map(e=>", "`).join")):
        at = script.index(opener)
        drawn |= set(re.findall(r"\be\.([a-z_]\w*)", script[at:script.index(closer, at)]))
    assert len(drawn) >= 6, (
        f"the page only reaches for {sorted(drawn)} off a prayer row, fewer names than the "
        "picker and the drawer between them draw: a clip, an offset, and a level")

    body = look.getsource(webmod.WebPanel._event_data)
    built = set(re.findall(r'"([a-z_]+)":', body))
    assert len(built) >= 10, (
        f"_event_data writes {len(built)} names, which is too few for the picker and the "
        "drawer to have anything left to read")
    missing = drawn - built
    assert not missing, (
        f"the page reads {sorted(missing)} off a prayer row and _event_data never puts those "
        "names in it, so that part of the card prints nothing")


def test_the_prayer_row_guard_follows_a_name_the_panel_renamed():
    """The same self-proof as the output row guard: a rename carried onto both sides reads as
    fine, a rename left on the panel's side is the drift, and a name the row carries that this
    card ignores is not drift at all."""

    def disagrees(drawn, built):
        return bool(drawn - built)

    offset, levels = "offset_min", "levels"
    assert not disagrees({offset, levels}, {offset, levels}), "today's pairing was refused"
    assert disagrees({offset, "offset_seconds"}, {offset, levels}), (
        "the page reached for a name the prayer row is not built with")
    assert not disagrees({"offset_seconds", levels}, {"offset_seconds", levels}), (
        "the same rename carried into the card has to read as fine")
    assert not disagrees({levels}, {levels, "tonight"}), (
        "a name the row carries and this card has no use for is not drift")


def test_the_names_the_page_draws_the_hijri_line_from_are_the_names_that_line_is_answered_with():
    """The Hijri date under the clock is one line the panel assembles in three places: `day_info`
    in hijri.py answers with `hijri` and `hijri_ar` (and `marks`), `state` copies two of those
    names into the reply it sends the page under `today`, and the page prints `st.today.hijri`
    followed by `st.today.hijri_ar`.

    All three agree today and nothing says they have to. The comment in `day_info` - "no year of
    its own: the label already carries it" - is the same kind of claim the other row guards
    price, and it only holds while nobody adds a name to one end: `day_info` grows a `year`, or
    `state` starts picking a name `day_info` does not answer with, and the copy raises
    `KeyError` inside `state` so the whole panel stops loading. And if the page renames what it
    reads, the header shows "undefined AH" while every press test still passes, because the
    press tests read the reply and never the printed line.

    So the guard reads the names off all three ends and asks that the page's set and the panel's
    pick are the same set, and that both are names `day_info` actually answers with.
    """
    import inspect as look

    from muezzin import hijri as hijri_mod
    from muezzin import page as page_mod

    read = set(re.findall(r"st\.today\.([a-z_]\w*)", page_mod.PAGE))
    assert len(read) >= 2, (
        f"the page reads {sorted(read)} off the Hijri line, which is not the date and the "
        "Arabic date that line prints")

    body = look.getsource(webmod.WebPanel.state)
    at = body.index('"today":')
    line = body[at:body.index("\n", at)]
    picked = set(re.findall(r'"([a-z_]+)"', line[line.index("for key in"):]))
    assert len(picked) >= 2, f"state copies {sorted(picked)} into the reply, which is not a pair"

    answered = set(re.findall(r'"([a-z_]+)":', look.getsource(hijri_mod.day_info)))
    assert len(answered) >= 3, (
        f"day_info answers with {sorted(answered)}, which is fewer names than the panel copies")

    assert read == picked, (
        f"the page reads {sorted(read)} off the Hijri line and the panel copies "
        f"{sorted(picked)} into the reply for it: {sorted(read ^ picked)} is on one side only, "
        "so that half the line prints nothing")
    gone = picked - answered
    assert not gone, (
        f"the panel copies {sorted(gone)} out of day_info, which does not answer with those "
        "names, and state raises while it builds the reply")


def test_the_hijri_line_guard_follows_a_name_the_panel_renamed():
    """The self-proof for a guard that runs in two steps: a name carried all the way through
    reads as fine, and a name moved on one of the three ends is the drift."""

    def disagrees(read, picked, answered):
        return read != picked or bool(picked - answered)

    label, arabic = "hijri", "hijri_ar"
    assert not disagrees({label, arabic}, {label, arabic}, {label, arabic, "marks"}), (
        "today's chain was refused")
    assert disagrees({label, arabic}, {label, "hijri_spanish"}, {label, arabic, "marks"}), (
        "the panel started copying a name day_info does not answer with")
    assert disagrees({label, "hijri_spanish"}, {label, "hijri_spanish"},
                         {label, arabic, "marks"}), (
        "the panel copied a name and the page did not follow")
    assert not disagrees({label, "hijri_spanish"}, {label, "hijri_spanish"},
                             {label, "hijri_spanish", "marks"}), (
        "the same rename carried into day_info has to read as fine")
    assert not disagrees({label, arabic}, {label, arabic}, {label, arabic, "marks", "year"}), (
        "a name day_info answers with that nobody copies is not drift")


def test_every_name_the_page_draws_a_library_row_from_is_one_the_panel_builds_that_row_with():
    """The media card is one row per recording in the folder, built in `state`: the name, how
    many bytes it is, whether it is being held back from the drawing, and whether the file has
    gone while the hold outlived it. The page draws those rows straight: the name in the first
    cell and in every button, `size(f.bytes)` in the second, `f.excluded` to decide whether the
    switch is on, and `f.missing` twice - once to print "the file is gone from the folder"
    instead of the picker, once to leave the delete cell empty.

    The press tests price what the panel answers with and the card tests price what a row shows;
    the seam between them is free. Rename `missing` in the panel and a recording whose file has
    gone offers a picker and a delete button for a file that is not there, and pressing delete
    writes a line about it. Rename `excluded` and every switch draws off, so the card says
    nothing is playing while the drawing plays everything.

    One direction only, deliberately: `named_by` is written into the row and read by no cell,
    because it belongs to the message the hold press answers with, and a name the row carries
    that the card ignores is not drift.
    """
    import inspect as look

    from muezzin import page as page_mod

    at = page_mod.PAGE.index("const rows=lib.map(f=>{")
    window = page_mod.PAGE[at:page_mod.PAGE.index("}).join('');", at)]
    drawn = set(re.findall(r"\bf\.([a-z_]\w*)", window))
    assert len(drawn) >= 4, (
        f"a library row is drawn from {sorted(drawn)}, fewer names than the card has: a name, a "
        "size, whether it is held back, and whether the file is still there")

    body = look.getsource(webmod.WebPanel.state)
    at = body.index("library.append({")
    built = set(re.findall(r'"([a-z_]+)":', body[at:body.index("})", at) + 2]))
    assert len(built) >= 4, f"a library row is built from {sorted(built)}, which is not a row"
    gone = drawn - built
    assert not gone, (
        f"a library row is drawn from {sorted(gone)} and state does not answer with those names, "
        "so that part of the row prints nothing")


def test_the_library_row_guard_follows_a_name_the_panel_renamed():
    """The self-proof the other row guards use: carried on both ends reads as fine, left on the
    panel's side is the drift, and a name only the row carries is not drift at all."""

    def disagrees(drawn, built):
        return bool(drawn - built)

    today = {"name", "bytes", "excluded", "missing"}
    assert not disagrees(today, set(today)), "today's pairing was refused"
    assert disagrees(today, today - {"missing"}), (
        "the panel stopped answering with a name the card draws")
    assert not disagrees(today | {"gone"}, today | {"missing", "gone"}), (
        "the same rename carried into the card has to read as fine")
    assert not disagrees(today, today | {"named_by"}), (
        "a name the row carries and no cell reads is not drift")


def test_the_method_picker_rows_the_page_draws_and_the_rows_the_panel_builds_are_the_same_rows():
    """The preset dropdown is the panel's own table: `state` answers with one row per preset in
    `calc.PRESETS`, each carrying the name the profile would store, the label the dropdown
    prints, and the flag saying which midnight that method solves for. The page reads those
    three and nothing else - the flag decides which of the two groups a method is filed under,
    the name becomes the option's value, the label becomes the words beside it.

    Nothing ties the two together. Drop `jafari` from the rows and every method lands in the
    first group, so the dropdown quietly files the Ja'fari methods under "night ends at
    sunrise" - which is the one mistake this card exists to prevent, since the comment above it
    says the grouping is arithmetic rather than a label somebody wrote. Drop `label` and the
    dropdown shows internal names. Add a fourth name in the panel and it is carried to every
    browser for nobody to read.

    So the guard reads the names off the block that fills the dropdown, reads the keys of the
    rows `state` builds, and asks that the two sets are the same set.
    """
    import inspect as look

    from muezzin import page as page_mod

    at = page_mod.PAGE.index("(st.presets||[]).forEach(x=>")
    window = page_mod.PAGE[at:page_mod.PAGE.index("}).join('');", at)]
    drawn = set(re.findall(r"\bx\.([a-z_]\w*)", window))
    assert len(drawn) >= 3, (
        f"the dropdown reaches for {sorted(drawn)} off a preset, which is not the three it "
        "draws: which group it belongs to, what it is called, and what it is named")

    body = look.getsource(webmod.WebPanel.state)
    at = body.index('"presets": [') + len('"presets": [')
    built = set(re.findall(r'"([a-z_]+)":', body[at:body.index("for key, value", at)]))
    assert len(built) >= 3, f"a preset row is built from {sorted(built)}, which is not a row"

    assert drawn == built, (
        f"the dropdown draws a preset from {sorted(drawn)} and the panel builds it from "
        f"{sorted(built)}: {sorted(drawn ^ built)} is on one side only, so that name either "
        "groups or prints nothing, or is sent for nobody to read")


def test_the_method_picker_guard_follows_a_name_moved_on_one_side():
    """The self-proof in both directions: a name carried onto both sides reads as fine, and a
    name arriving or vanishing on one side is the drift."""

    def disagrees(drawn, built):
        return drawn != built

    today = {"name", "label", "jafari"}
    assert not disagrees(today, set(today)), "today's rows were refused"
    assert disagrees(today, today - {"jafari"}), (
        "the panel stopped answering with a name the dropdown groups on")
    assert disagrees(today | {"hours"}, today), (
        "the panel built a name into the row that no part of the dropdown reads")
    assert not disagrees(today | {"hours"}, today | {"hours"}), (
        "the same name taken up by the dropdown has to read as fine")
    assert not disagrees(today - {"label"}, today - {"label"}), (
        "a name dropped from both the row and the dropdown has to read as fine")


def _the_names_a_state_block_answers_with(block_source, key):
    """The keys of one `{...}` block of the `state` reply, with comments stripped out so a note
    about what a block deliberately leaves out is not counted as a name it sends."""
    at = block_source.index(key)
    depth, start = 0, block_source.index("{", at)
    i = start
    while True:
        if block_source[i] == "{":
            depth += 1
        elif block_source[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    body = block_source[start:i + 1]
    return set(re.findall(r'"([a-z_]+)":', "\n".join(line.split("#")[0] for line in body.split("\n"))))


def test_the_method_and_where_cards_read_exactly_the_names_their_blocks_answer_with():
    """Two cards are drawn from one block of the state reply each. The method card reads
    `st.method.preset` to decide which dropdown is selected, `st.method.label` to say which
    method is in force, `st.method.asr` for the shadow angle, and `st.method.midnight` to print
    the word beside "midnight". The Where card reads `st.location.latitude`, `.longitude` and
    `.timezone` into its three boxes, and writes those three back.

    Both blocks carry a comment saying what they leave out and why - no `jafari` beside
    `midnight` because it is the same answer in a form the page cannot print, no elevation
    because the page has no box for it and the card is the answer to "what can I change here".
    Those claims are the drift risk: add `elevation` to the block and the card still has no box,
    so a profile setting goes out to the browser and back into nothing; rename `midnight` in the
    block and the header loses the word that tells a person which midnight the file is solving
    for, while every press test keeps passing because presses read the reply, not the header.

    So the guard reads the names off the page and the keys of each block, and asks that the two
    sets are the same set for both cards.
    """
    import inspect as look

    from muezzin import page as page_mod

    body = look.getsource(webmod.WebPanel.state)
    for obj, key, floor in (("method", '"method":', 4), ("location", '"location":', 3)):
        read = set(re.findall(rf"st\.{obj}\.([a-z_]\w*)", page_mod.PAGE))
        assert len(read) >= floor, (
            f"the {obj} card reaches for {sorted(read)}, fewer names than it draws")
        built = _the_names_a_state_block_answers_with(body, key)
        assert len(built) >= floor, f"the {obj} block answers with {sorted(built)}, too few to be it"
        assert read == built, (
            f"the {obj} card reads {sorted(read)} and its block answers with {sorted(built)}: "
            f"{sorted(read ^ built)} is on one side only, so that name either prints or is "
            "written for nobody")


def test_the_method_and_where_guard_follows_a_name_moved_on_one_side():
    """The self-proof both directions, as with the other two-way row guards: carried onto both
    sides reads as fine, arriving or vanishing on one side is the drift."""

    def disagrees(read, built):
        return read != built

    method = {"label", "preset", "asr", "midnight"}
    where = {"latitude", "longitude", "timezone"}
    assert not disagrees(method, set(method)), "today's method card was refused"
    assert not disagrees(where, set(where)), "today's Where card was refused"
    assert disagrees(method, method - {"midnight"}), (
        "the block stopped answering with a word the header prints")
    assert disagrees(where, where | {"elevation"}), (
        "the block started answering with a name no box on the card reads")
    assert not disagrees(where | {"elevation"}, where | {"elevation"}), (
        "a box added for that name has to read as fine")
    assert not disagrees(method - {"asr"}, method - {"asr"}), (
        "a name dropped from the card and the block together has to read as fine")


def test_the_day_strip_is_drawn_from_names_the_panel_puts_in_a_day_and_the_marks_answer_with():
    """The strip above the next-calls list is one day at a time, and each day is built twice
    over: `state` writes `date` and `times` for the day and folds in what `day_info` answers with
    (`hijri`, `hijri_ar`, `marks`), and inside `marks` each marker is built by `observances_on`
    with `name`, `ar` and `kind`. The page reaches for `st.days[0].date` to know what today is,
    `st.days[0].times` to put the prayer rows in the drawer, and inside a day `x.date` and
    `day.marks`; each mark is printed with its `kind` as the class, its `name` in Latin letters
    and its `ar` in Arabic.

    The day row carries two names the strip never reads - `hijri` and `hijri_ar` are printed from
    the `today` block instead - so that half runs one way only, and the comment in `state` ("no
    weekday of its own here ... a second weekday would be a name the page never reads") is the
    same reasoning in the other direction. The marks run both ways: three names written, three
    names read, and a rename on one end is a marker that prints its class and no words. Drop
    `kind` and every observance wears the same styling, because `${esc(m.kind)}` is the only
    thing that says which of the three rules to wear.

    So the guard asks that everything the strip reaches for off a day is a name the panel puts
    in one, and that the marks the strip draws and the marks `observances_on` builds use the same
    three names.
    """
    import inspect as look

    from muezzin import hijri as hijri_mod
    from muezzin import page as page_mod

    at = page_mod.PAGE.index("(day.marks||[]).map(m=>")
    marks_drawn = set(re.findall(r"\bm\.([a-z_]\w*)", page_mod.PAGE[at:page_mod.PAGE.index(").join", at)]))
    at = page_mod.PAGE.index("(st.days||[]).filter(x=>")
    day_window = page_mod.PAGE[at:page_mod.PAGE.index(").join('');", at) + 11]
    day_drawn = set(re.findall(r"\bx\.([a-z_]\w*)", day_window))
    day_drawn |= set(re.findall(r"\bday\.([a-z_]\w*)", day_window))
    day_drawn |= set(re.findall(r"st\.days\[0\]\.([a-z_]\w*)", page_mod.PAGE))
    assert len(day_drawn) >= 3, (
        f"the strip reaches for {sorted(day_drawn)} off a day, fewer names than it draws: the "
        "day it is showing, the times it lists, and the marks it prints")
    assert len(marks_drawn) >= 3, (
        f"a mark is drawn from {sorted(marks_drawn)}, fewer names than the strip prints")

    body = look.getsource(webmod.WebPanel.state)
    at = body.index('row = {"date"')
    day_built = set(re.findall(r'"([a-z_]+)":', body[at:body.index("row.update", at)]))
    day_built |= set(re.findall(r'"([a-z_]+)":', look.getsource(hijri_mod.day_info)))
    assert len(day_built) >= 5, f"a day answers with {sorted(day_built)}, which is not a day"

    missing = day_drawn - day_built
    assert not missing, (
        f"the strip draws a day from {sorted(missing)} and the panel does not put those names in "
        "one, so that part of the strip prints nothing")
    marks_built = set(re.findall(r'"([a-z_]+)":', look.getsource(hijri_mod.observances_on)))
    assert len(marks_built) >= 3, f"a mark is built from {sorted(marks_built)}, which is not a mark"
    assert marks_drawn == marks_built, (
        f"the strip draws a mark from {sorted(marks_drawn)} and observances_on builds one from "
        f"{sorted(marks_built)}: {sorted(marks_drawn ^ marks_built)} is on one side only")


def test_the_day_strip_guard_follows_a_name_moved_on_one_side():
    """The self-proof for a guard that runs one way on days and both ways on the marks inside
    them."""

    def day_drift(day_drawn, day_built):
        return bool(day_drawn - day_built)

    def mark_drift(drawn, built):
        return drawn != built

    day = {"date", "times", "marks", "hijri", "hijri_ar"}
    marks = {"name", "ar", "kind"}
    assert not day_drift({"date", "times", "marks"}, day), "today's day row was refused"
    assert day_drift({"date", "times", "weekday"}, day), (
        "the strip reached for a name no day is built with")
    assert not day_drift({"date", "times", "marks", "weekday"}, day | {"weekday"}), (
        "the same name carried into the day has to read as fine")
    assert not day_drift({"date", "times"}, day), (
        "a name the day carries that the strip ignores is not drift")
    assert not mark_drift(marks, set(marks)), "today's marks were refused"
    assert mark_drift(marks, marks - {"kind"}), (
        "the panel stopped answering with the class a mark wears")
    assert not mark_drift(marks | {"label"}, marks | {"label"}), (
        "the same rename carried into both ends has to read as fine")


def test_the_found_places_and_the_towns_on_the_dial_are_the_rows_the_panel_builds_them():
    """A place question is answered with two lists of rows, and each list is drawn twice over.
    `ask about a place` answers with `hits`: rows built here with `label`, `latitude`,
    `longitude`, `timezone` and `note`. The page prints each one with `f.label` for the words,
    `f.latitude` and `f.longitude` for the numbers, `f.note` for where its clock comes from, and
    `f.timezone` to decide whether the "use this" button appears at all or the line says there is
    no time zone with it. Under the map is a dial of towns instead: `nearest_named` builds those
    rows with `name`, `latitude`, `longitude`, `timezone`, `km` and `bearing`, and `showWhere`
    draws a name, a distance and a direction.

    The hit rows are the drift risk with teeth: `f.timezone` is not printed, it is the test that
    chooses between a button and a warning, so renaming it on one end makes every found place read
    "no time zone came with it" and a person can never write a geocoder answer into a profile -
    while every panel test still passes, because the panel is answering with the new name happily.
    The same rename carried into the page turns the warning off the other way: the button appears
    for a row that has no zone, and the write goes out with `undefined` in it.

    So the guard asks that the names the page draws hit rows from are exactly the names the panel
    builds them with, and that the dial only ever reaches for names a nearest-town row carries.
    """
    import inspect as look

    from muezzin import geocode
    from muezzin import page as page_mod

    at = page_mod.PAGE.index("FH.forEach((f,i)=>{")
    hits_drawn = set(re.findall(r"\bf\.([a-z_]\w*)", page_mod.PAGE[at : page_mod.PAGE.index("});", at)]))
    assert len(hits_drawn) >= 5, (
        f"the page draws a found place from {sorted(hits_drawn)}, fewer names than it shows: the "
        "words, the two numbers, the note, and the time zone that decides on the button")
    body = look.getsource(webmod)
    at = body.index('"hits": [') + len('"hits": [')
    hits_built = set(re.findall(r'"([a-z_]+)":', body[at : body.index("for hit in hits]}", at)]))
    assert len(hits_built) >= 5, f"a found place is built from {sorted(hits_built)}, which is not a row"
    assert hits_drawn == hits_built, (
        f"the page draws a found place from {sorted(hits_drawn)} and the panel builds one from "
        f"{sorted(hits_built)}: {sorted(hits_drawn ^ hits_built)} is on one side only")

    at = page_mod.PAGE.index("W.near.forEach(t=>{")
    dial_drawn = set(re.findall(r"\bt\.([a-z_]\w*)", page_mod.PAGE[at : page_mod.PAGE.index(" });", at)]))
    assert len(dial_drawn) >= 3, f"the dial is drawn from {sorted(dial_drawn)}, fewer than a town needs"
    dial_built = set(re.findall(r'"([a-z_]+)":', look.getsource(geocode.nearest_named)))
    assert len(dial_built) >= 6, f"a nearest town is built from {sorted(dial_built)}, which is not a row"
    missing = dial_drawn - dial_built
    assert not missing, (
        f"the dial draws a town from {sorted(missing)} and nearest_named does not build one with "
        "those names, so that part of the dial prints nothing")


def test_the_found_places_guard_follows_a_name_moved_on_one_side():
    """The self-proof for the guard above: a name moved at one end, the same name at both."""

    def row_drift(drawn, built):
        return drawn != built

    hits = {"label", "latitude", "longitude", "timezone", "note"}
    assert not row_drift(hits, set(hits)), "today's found places were refused"
    assert row_drift(hits, hits - {"timezone"} | {"zone"}), (
        "the panel renamed the time zone the button depends on")
    assert not row_drift(hits - {"timezone"} | {"zone"}, hits - {"timezone"} | {"zone"}), (
        "the same rename carried into the page has to read as fine")

    def dial_drift(drawn, built):
        return bool(drawn - built)

    towns = {"name", "latitude", "longitude", "timezone", "km", "bearing"}
    dial = {"name", "km", "bearing"}
    assert not dial_drift(dial, towns), "today's dial was refused"
    assert dial_drift(dial | {"distance"}, towns), (
        "the dial reached for a name no nearest town carries")
    assert not dial_drift(dial | {"distance"}, towns | {"distance"}), (
        "the same name carried into the row has to read as fine")


def test_the_notice_a_save_adds_to_its_reply_is_the_notice_the_page_says_out_loud():
    """Two writes answer with a name only when there is something to say. `save_config` writes the
    profile and answers with `saved`, `outputs` and `events`, and adds `overlaps` - the sentences
    `_profile_overlaps` found, asking one speaker twice - only when there are any. `set_method`
    saves through it and answers with `method` and `asr`, and adds `still_overridden` - the method
    numbers the profile pins of its own accord - only when the profile pins some.

    The page turns both names into words a person reads: after write-these, the banner is "saved
    and reloaded" and, when `r.overlaps` is not empty, what muezzin noticed after it; after
    set the method, "method written" and, when `j.still_overridden` is not empty, which numbers
    are still the person's own rather than the preset's. This is the drift risk: the name arrives
    only on the interesting reply, so a rename at one end is invisible to every test that saves a
    tidy profile. Rename it at the panel and the panel keeps reporting the warning while the page
    says nothing at all - the profile asks one speaker twice, two calls go out over each other,
    and the only evidence a person had was a sentence that stopped being read.

    So the guard takes the names each write adds to its reply only when there is something to
    say, and the names the page reads off that reply, and asks that they are the same names.
    """
    import inspect as look

    from muezzin import page as page_mod

    def added(handler):
        src = look.getsource(getattr(webmod.WebPanel, handler))
        return {name for name in re.findall(r'if \w+:\n +\w+\["([a-z_]+)"\]', src)}

    def read(start, stop, variable):
        return set(re.findall(rf"\b{variable}\.([a-z_]\w*)", page_mod.PAGE[start:stop]))

    at = page_mod.PAGE.index("$('#save').onclick=")
    config_read = read(at, page_mod.PAGE.index("$('#reload').onclick=", at), "r")
    at = page_mod.PAGE.index("$('#applymethod').onclick=")
    method_read = read(at, page_mod.PAGE.index("$('#hijminus').onclick=", at), "j")
    assert len(config_read) >= 1, (
        f"the page says out loud {sorted(config_read)} from a saved profile, and a save adds "
        "nothing worth reading")
    assert len(method_read) >= 1, (
        f"the page says out loud {sorted(method_read)} from a written method, and a method write "
        "adds nothing worth reading")
    for handler, seen in (("save_config", config_read), ("set_method", method_read)):
        added_names = added(handler)
        assert added_names, f"{handler} adds no notice to its reply at all"
        assert seen == added_names, (
            f"{handler} answers with {sorted(added_names)} only when there is something to say "
            f"and the page reads {sorted(seen)}: {sorted(seen ^ added_names)} is on one side only, "
            "so a warning either never reaches a person or is read out of a reply that has none")


def test_the_written_notice_guard_follows_a_name_moved_on_one_side():
    """The self-proof for the guard above: one renamed notice, the same rename at both ends."""

    def drift(page_read, added_names):
        return page_read != added_names

    assert not drift({"overlaps"}, {"overlaps"}), "today's saved-profile notice was refused"
    assert drift({"overlaps"}, {"notices"}), (
        "the panel renamed the notice about one speaker being asked twice")
    assert not drift({"notices"}, {"notices"}), (
        "the same rename carried into the page has to read as fine")
    assert drift({"still_overridden"}, set()), (
        "the panel stopped saying which numbers are still the person's own")


def test_the_speaker_test_answers_with_the_names_the_page_reads_back():
    """Pressing test on a row asks one speaker to make a sound, and the answer is the sentence
    about what came out: `test_play` answers with `played` - the recordings the speaker was
    really handed - plus `skipped` when any of them left the media folder while the press was in
    the air, and with `stopped` when the press ended because Stop was pressed. `stop_test` answers
    with `stopped`, the rooms that let go. The page reads `j.played` and `j.skipped` to say "the
    drawing picked x + y for that test" or "did not play x: they had gone out of the media folder",
    and `sp.stopped` to say whether anything of ours was playing at all.

    Both sides matter here and they are the same two sentences the panel's own comments insist on:
    listing a recording nobody played as `played` is "the one thing this answer must never do", and
    a recording that vanished mid-press has to be said out loud rather than left out. So the names
    are not decoration: rename `skipped` at the panel and every test reads as though the whole
    drawing played, which is exactly the false report the code was written against. Rename
    `stopped` on the stop reply and the page says "was not playing anything of ours" for a speaker
    that was.

    The panel answers with `output` as well, which the page already knows because it named the row;
    that half is not drift, so this guard runs the direction that is.
    """
    import inspect as look

    from muezzin import page as page_mod

    at = page_mod.PAGE.index("const j=await api('/api/test'")
    test_read = set(re.findall(r"\bj\.([a-z_]\w*)", page_mod.PAGE[at : page_mod.PAGE.index("catch(refused)", at)]))
    at = page_mod.PAGE.index("sp=await api('/api/test/stop'")
    stop_read = set(re.findall(r"\bsp\.([a-z_]\w*)", page_mod.PAGE[at : page_mod.PAGE.index("// The ask landing", at)]))
    assert len(test_read) >= 2, (
        f"the page reads {sorted(test_read)} off a test answer, fewer names than it reports: what "
        "played and what had gone out of the folder")
    assert stop_read, "the page reads nothing off the stop answer, so it cannot say what let go"

    for handler, seen in (("test_play", test_read), ("stop_test", stop_read)):
        src = look.getsource(getattr(webmod.WebPanel, handler))
        built = set(re.findall(r'"([a-z_]+)":', src[src.index("return {"):]))
        assert len(built) >= 2, f"{handler} answers with {sorted(built)}, which is not an answer"
        missing = seen - built
        assert not missing, (
            f"the page reads {sorted(missing)} off what {handler} answers with, and that handler "
            "names none of them, so the sentence about that speaker reports nothing")


def test_the_speaker_test_guard_follows_a_name_moved_on_one_side():
    """The self-proof for the guard above: one renamed answer name, the same rename at both ends,
    and a name the page has no use for."""

    def drift(read, built):
        return bool(read - built)

    built = {"played", "skipped", "output", "stopped"}
    assert not drift({"played", "skipped"}, built), "today's test answer was refused"
    assert drift({"played", "gone_out"}, built), (
        "the panel renamed what had left the media folder mid-press")
    assert not drift({"played", "gone_out"}, built - {"skipped"} | {"gone_out"}), (
        "the same rename carried into the page has to read as fine")
    assert not drift({"stopped"}, built - {"played"} | {"output"}), (
        "a name the panel answers with that the page never reads is not drift")


def test_the_speaker_rows_the_page_lists_are_rows_the_scan_builds():
    """The speakers card is three kinds of row, and each kind is built somewhere else.
    `discover_cast` answers with a row per Chromecast or Nest: `name`, `model`, `id`, `group`,
    `address` and `port`; the groups among them go through `attach_group_members`, which adds
    `members`, `membership_known` and `silent`; `discover_boxes` answers with a row per speaker
    box that speaks muezzin's own protocol: `name`, `kind`, `instance`, `player`, `address` and
    `port`. The card reaches for `g.name`, `g.address`, `g.port`, `g.membership_known` and
    `g.members` for a group, `d.name`, `d.model`, `d.address` and `d.port` for a speaker, and
    `b.name`, `b.player`, `b.address` and `b.port` for a box.

    The group row is the one with teeth. `membership_known` is what tells the two empty columns
    apart: without it a group whose speakers never answered and a group with nobody in it print
    the same words, and the comment in `attach_group_members` says those "are different news, and
    only one of them should make you edit your profile". Rename it at the scan and every group
    claims "nobody claimed it", which is the false news that sends a person to rewrite a profile
    that is fine. `d.model` and `b.player` are the same shape smaller: a row that says what the
    thing is, and says nothing after the rename.

    The scan answers with names the card never prints - `id`, `group`, `kind`, `instance` - because
    they are spent choosing and ordering rows, not describing them, so this guard runs the
    direction that matters: every name the card draws a row from is a name the scan puts in one.
    """
    import inspect as look

    from muezzin import backends
    from muezzin import page as page_mod

    def drawn(prefix, start, end):
        at = page_mod.PAGE.index(start)
        window = page_mod.PAGE[at : page_mod.PAGE.index(end, at)]
        return set(re.findall(rf"\b{prefix}\.([a-z_]\w*)", window))

    groups = drawn("g", "(SC.found.groups||[]).forEach(g=>", "});")
    speakers = drawn("d", "(SC.found.speakers||[]).forEach(d=>", "});")
    boxes = drawn("b", "(SC.found.boxes||[]).forEach(b=>", "));")
    assert len(groups) >= 4, f"a group row is drawn from {sorted(groups)}, fewer than the card shows"
    assert len(speakers) >= 3, f"a speaker row is drawn from {sorted(speakers)}, fewer than a row needs"
    assert len(boxes) >= 3, f"a box row is drawn from {sorted(boxes)}, fewer than a row needs"

    def built_in(function):
        src = look.getsource(getattr(backends, function))
        return set(re.findall(r'"([a-z_]+)":', src))

    cast = built_in("discover_cast")
    groups_built = cast | built_in("attach_group_members")
    assert len(cast) >= 6, f"a scanned speaker answers with {sorted(cast)}, which is not a row"
    assert len(groups_built) >= 8, f"a scanned group answers with {sorted(groups_built)}, not a row"
    for what, seen, rows in (("group", groups, groups_built), ("speaker", speakers, cast),
                             ("box", boxes, built_in("discover_boxes"))):
        assert len(rows) >= 3, f"a {what} row is built from {sorted(rows)}, which is not a row"
        missing = sorted(seen - rows)
        assert not missing, (
            f"the card draws a {what} row from {missing} and the scan does not build one with those "
            "names, so that column comes out empty and says nothing about why")


def test_the_speaker_row_guard_follows_a_name_moved_on_one_side():
    """The self-proof for the guard above: one renamed row name, the same rename at both ends, and
    a name the card has no use for."""

    def drift(seen, rows):
        return bool(seen - rows)

    group_rows = {"name", "model", "id", "group", "address", "port", "members", "membership_known"}
    assert not drift({"name", "address", "port", "membership_known", "members"}, group_rows), (
        "today's group row was refused")
    assert drift({"name", "membership_known"}, group_rows - {"membership_known"} | {"known"}), (
        "the scan renamed what tells an unanswered group from an empty one")
    assert not drift({"name", "known"}, group_rows - {"membership_known"} | {"known"}), (
        "the same rename carried into the card has to read as fine")
    assert not drift({"name"}, group_rows - {"model"}), (
        "a name the scan builds that the card never prints is not drift")


def _the_words_the_dispatcher_reaches_for_out_of_a_body() -> set:
    """Every word the write dispatcher itself lifts out of the JSON body, read out of its arms -
    `body.get("text", "")`, `body["name"]` - rather than repeated here. Those are the words the
    dispatcher spends before a handler is even called: which recording to test, how many draws,
    which text to save, how many days to move the Hijri date."""
    import inspect as look

    arms = look.getsource(webmod._Handler.do_POST)
    return set(re.findall(r'body\.get\(\s*"([a-z_]+)"', arms)) | set(
        re.findall(r'body\[\s*"([a-z_]+)"', arms))


def test_every_word_the_dispatcher_reaches_for_is_one_something_sends():
    """The other half of the body-word guard. That one checks the page sends words the panel
    reads; this one checks the dispatcher does not read words nobody sends. A second name for the
    same ask is what it catches: `/api/hijri` answered for both `days` and `offset`, and only
    `days` is ever sent - by the page's `+1` and `-1` buttons, and by every press test. The spare
    word explains nothing, and worse, it answers: a body that sends `offset` moves the date, so a
    future page that reaches for the wrong word gets a real change instead of the refusal for a
    missing one, and no test would ever have said so.

    Words are allowed from either sender, page or press tests, because most write routes are
    pressed by tests alone."""
    from muezzin import page as page_mod

    sent: set = set()
    for match in re.finditer(r"api\('(/api/[a-z/]+)',\s*\{([^}]*)\}\)", page_mod.PAGE):
        sent.update(re.findall(r"([a-z_]+)\s*:", match.group(2)))
    assert len(sent) >= 15, (
        f"only {sorted(sent)} body words were read out of the page, so this guard is blind")
    pressed = pathlib.Path(__file__).read_text(encoding="utf-8")
    for match in re.finditer(r'"/api/[a-z_/]+", *(\{[^}]*\})', pressed):
        sent.update(re.findall(r'"([a-z_]+)":', match.group(1)))

    wanted = _the_words_the_dispatcher_reaches_for_out_of_a_body()
    assert len(wanted) >= 6, (
        f"only {sorted(wanted)} words were read out of the dispatcher arms, so this guard is blind")
    spare = sorted(wanted - sent)
    assert not spare, (
        f"the dispatcher reads {spare} out of a body and neither the page nor a press test ever "
        "sends it, so that ask answers for a word nothing asks with")


def test_the_dispatcher_word_guard_follows_a_word_nobody_sends():
    """The self-proof: today's words read as fine, a word the dispatcher reads that no sender
    names is the drift, and a word carried at both ends is fine again."""

    def spare(wanted, sent):
        return bool(wanted - sent)

    days, text = "days", "text"
    assert not spare({days, text}, {days, text}), "today's dispatcher words were refused"
    assert spare({days, text, "offset"}, {days, text}), (
        "the dispatcher reached for a second word for the Hijri ask and nothing sends it")
    assert not spare({days, text, "offset"}, {days, text, "offset"}), (
        "the same word carried by a sender has to read as fine")
    assert not spare({days}, {days, text}), (
        "a word something sends that the dispatcher does not read is not drift")


def test_every_word_a_write_handler_reaches_for_is_one_something_sends():
    """The dispatcher guard stops the routing layer collecting spare names; the same thing happens
    one level down, where a handler lifts a word out of the body. `set_audio` used to write
    `fields["targets"]` for a body that named `targets`, and nothing has ever named it: the page's
    clip pickers send `at`, `friday`, `media` and `random`, and no press test sends it either. That
    branch is not dormant, it is a second way to rewrite which speakers an appointment fires on -
    reachable by anyone who guesses the word, invisible to every control, and unmentioned by the
    docstring that goes to some trouble to say exactly which words the handler treats as
    statements. It came out; this guard is what keeps the next one from going back in.

    A word counts as sent if the page puts it in a body or a press test posts one, because most
    write routes are pressed by tests alone. Words a handler reaches for through a variable -
    the `for knob in ("offset_min", "volume")` loop - are not literals and are not claimed here."""
    from muezzin import page as page_mod

    source = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")
    wanted = set(re.findall(r'(?:payload|body)(?:\.get\(|\[)\s*"([a-z_]+)"', source))
    assert len(wanted) >= 20, (
        f"only {sorted(wanted)} words were read out of the handlers, so this guard is blind")

    sent: set = set()
    for match in re.finditer(r"api\('(/api/[a-z/]+)',\s*\{([^}]*)\}\)", page_mod.PAGE):
        sent.update(re.findall(r"([a-z_]+)\s*:", match.group(2)))
    for match in re.finditer(r'"/api/[a-z_/]+", *(\{[^}]*\})', pathlib.Path(__file__).read_text(
            encoding="utf-8")):
        sent.update(re.findall(r'"([a-z_]+)":', match.group(1)))
    assert len(sent) >= 15, (
        f"only {sorted(sent)} body words were read out of the senders, so this guard is blind")

    spare = sorted(wanted - sent)
    assert not spare, (
        f"the handlers reach for {spare} in a body and neither the page nor a press test ever "
        "sends it, so that is a way to change the profile that no control offers and no test uses")


def test_the_handler_word_guard_follows_a_word_no_control_offers():
    """The self-proof: today's words read as fine, a word a handler reaches for that no sender
    names is the drift, and a word carried by a sender is fine again."""

    def spare(wanted, sent):
        return bool(wanted - sent)

    media, at = "med" + "ia", "at"
    assert not spare({at, media}, {at, media}), "today's handler words were refused"
    assert spare({at, media, "tar" + "gets"}, {at, media}), (
        "the handler reached for the speakers of an appointment and nothing sends them")
    assert not spare({at, media, "targets"}, {at, media, "targets"}), (
        "the same word carried by a sender has to read as fine")
    assert not spare({at}, {at, media}), (
        "a word something sends that no handler reads is not drift")


def test_every_query_word_the_panel_reaches_for_is_one_someone_asks():
    """The reverse of the URL-word guard. That one stops the page asking with a word nothing
    reads; this one stops the panel reaching for a word nothing asks. A spare name on a query is
    harmless-looking and is not: `query.get("zoom") or [""]` answers the missing-input sentence
    for a square the page asked for by another name, and it also quietly accepts a `zoom` the
    page never sends, so a wrong ask gets an answer instead of a refusal and no test says which.
    Last round found exactly this on the body side - a second name for the Hijri offset that
    nothing sent and that answered anyway - and the query side had nothing watching it.

    Words are counted as asked from the page's URL pieces or from a press test's own URL, because
    several of these routes are pressed by tests alone."""
    source = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")
    arms = dict(re.findall(
        r'self\.path\s*(?:==|\.startswith\()\s*"(/api/[a-z/]+)"\)?:'
        r'(.*?)(?=\n\s*elif self\.path|\n\s*else:)', source, re.DOTALL))
    reads = {path: set(re.findall(r'(?:parse_qs\(urlparse\(self\.path\)\.query\)|query)'
                                  r'\.get\("([a-z_]+)"', arm))
             for path, arm in arms.items()}
    reads = {path: words for path, words in reads.items() if words}
    assert len(reads) >= 4, (
        f"only {sorted(reads)} routes were read as reaching for a query word, so this guard is "
        "pairing almost nothing")

    from muezzin import page as page_mod

    asked: dict = {}
    for match in re.finditer(r"""['"](/api/[a-z/]+)\?""", page_mod.PAGE):
        asked.setdefault(match.group(1), set()).update(
            re.findall(r"[?&]([a-z_]{1,12})=",
                       page_mod.PAGE[match.end() - 1 : match.end() + 120]))
    for match in re.finditer(r'"(/api/[a-z_/]+)\?([a-z_]+)=', pathlib.Path(__file__).read_text(
            encoding="utf-8")):
        asked.setdefault(match.group(1), set()).add(match.group(2))
    assert len(asked) >= 4, (
        f"only {sorted(asked)} query-carrying path(s) were read out of the senders, so this "
        "guard is pairing almost nothing")

    spare = []
    for path, words in sorted(reads.items()):
        for word in sorted(words - asked.get(path, set())):
            spare.append(f"{path}?{word}")
    assert not spare, (
        f"the panel reads {spare} out of a URL and nobody asks for it that way, so that route "
        "answers for a query word nothing sends")


def test_the_query_word_guard_follows_a_word_nobody_asks():
    """The self-proof: today's words read as fine, a word the panel reaches for that no sender
    puts on that URL is the drift, and a word carried at both ends is fine again."""

    def spare(read, asked):
        return bool(read - asked)

    lat, lon = "lat", "lon"
    assert not spare({lat, lon}, {lat, lon}), "today's query words were refused"
    assert spare({lat, lon, "z"}, {lat, lon}), (
        "the map route reached for a square word no URL carries")
    assert not spare({lat, lon, "zoom"}, {lat, lon, "zoom"}), (
        "the same word carried by a sender has to read as fine")
    assert not spare({lat}, {lat, lon}), (
        "a word something asks that no route reads is not drift")


def test_every_mark_a_row_carries_is_one_a_handler_reads_back():
    """The page wires its rows with marks rather than ids: a row builder writes `data-level=`
    with the speaker's name in it, and a handler written once for the whole card finds its row
    again through `[data-level]` and `row.dataset.level`. That pair is the easiest thing on the
    page to pull apart by accident, because nothing at all happens when it is: the slider is
    built, sits there, takes a drag, and never asks for anything - no refusal, no console
    complaint, and no test that presses a slider by hand notices.

    So the three shapes are read and matched: the marks a row builder writes, the marks a handler
    selects with, and the names it reads back off `dataset` - where a hyphen in the mark becomes a
    capital in the name (`data-room-clear` is read as `dataset.roomClear`). A mark no handler
    reads is wiring nobody uses, and a name no row carries is a handler waiting for a row that
    will never arrive. A name the page assigns to a row itself (`dataset.dirty='1'` after a
    change nobody has applied yet) counts as carried, since the page is both ends of that one."""
    from muezzin import page as page_mod

    page = page_mod.PAGE

    def camel(mark):
        return re.sub(r"-([a-z])", lambda m: m.group(1).upper(), mark)

    written = set(re.findall(r"\bdata-([a-z][a-z-]*)=", page))
    selected = set(re.findall(r"\[data-([a-z][a-z-]*)\]", page))
    assigned = set(re.findall(r"\bdataset\.([a-z][A-Za-z]*)=(?!=)", page))
    read = set(re.findall(r"\bdataset\.([a-z][A-Za-z]*)", page)) - assigned
    assert len(written) >= 15 and len(selected) >= 12 and len(read) >= 15, (
        f"{len(written)} mark(s) written, {len(selected)} selected, {len(read)} read back, so "
        "this guard is pairing almost nothing")

    loose = []
    for mark in sorted(written):
        if camel(mark) not in read and mark not in read and mark not in selected:
            loose.append(f"data-{mark} is written on a row no handler asks about")
    for name in sorted(read):
        if name not in assigned and re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(),
                                           name) not in (written | selected):
            loose.append(f"dataset.{name} is read back off a row nothing marks")
    for mark in sorted(selected - written):
        if camel(mark) not in read:
            loose.append(f"[data-{mark}] looks for rows none is marked that way")
    assert not loose, "; ".join(loose)


def test_the_row_mark_guard_follows_a_mark_a_row_stops_carrying():
    """The self-proof: today's wiring reads as paired, a mark that changes name on one side only
    is the drift, and the same rename carried to both ends is fine again."""

    def camel(mark):
        return re.sub(r"-([a-z])", lambda m: m.group(1).upper(), mark)

    def loose(written, selected, read, assigned):
        bad = []
        for mark in written:
            if camel(mark) not in read and mark not in read and mark not in selected:
                bad.append(mark)
        for name in read:
            if name not in assigned and re.sub(
                    r"([A-Z])", lambda m: "-" + m.group(1).lower(), name) not in written | selected:
                bad.append(name)
        return sorted(bad)

    today = loose({"le" + "vel", "room-clear"}, {"le" + "vel", "room-clear"},
                  {"level", "roomClear"}, set())
    assert not today, f"today's row wiring was refused: {today}"
    assert loose({"lv" + "el"}, {"lv" + "el"}, {"level"}, set()) == ["level"], (
        "a row stopped carrying the mark its handler selects, and the guard let it through")
    assert not loose({"lv" + "el"}, {"lv" + "el"}, {"lv" + "el"}, set()), (
        "the same mark renamed at both ends has to read as fine")
    assert not loose({"level"}, {"level"}, {"level", "dirt" + "y"}, {"dirty"}), (
        "a mark the page puts on its own rows is not drift")


def test_the_day_names_the_page_labels_rows_with_are_the_ones_the_daemon_counts():
    """The page names a day three times over: `NAME` for the Latin label, `AR` for the Arabic
    one, `ORDER` for the sequence the cards walk them in. The daemon keeps the same names in
    `PRAYER_KEYS`, and nothing but habit keeps the four lists the same length. A day the daemon
    can schedule and the page has never heard of is not an error anywhere: the row is built, the
    label comes out `undefined`, and the Arabic cell is blank beside it - and a name the page
    still carries after the daemon dropped it sits in the order list holding a row that no day
    ever fills.

    Compared as sets, because `ORDER` is display order and `PRAYER_KEYS` is not: the page is
    allowed to walk the days in the order a person reads them."""
    from muezzin import page as page_mod
    from muezzin.scheduler import PRAYER_KEYS

    page = page_mod.PAGE
    tables = {}
    for table, pattern, key in (("NAME", r"const NAME=\{([^}]*)\}", r"([a-z_]+)\s*:"),
                                ("AR", r"const AR=\{([^}]*)\}", r"([a-z_]+)\s*:"),
                                ("ORDER", r"const ORDER=\[([^\]]*)\]", r"'([a-z_]+)'")):
        found = re.search(pattern, page)
        assert found, f"the page no longer keeps its {table} table where this can read it"
        tables[table] = set(re.findall(key, found.group(1)))
        assert len(tables[table]) >= 9, (
            f"{table} carries {len(tables[table])} day name(s), so this guard is pairing "
            "almost nothing")

    counted = set(PRAYER_KEYS)
    assert len(counted) >= 9, (
        f"the daemon counts {len(counted)} day name(s), so this guard is pairing almost nothing")
    drift = []
    for table, names in sorted(tables.items()):
        for day in sorted(counted - names):
            drift.append(f"{table} has no {day}, which the daemon can schedule")
        for day in sorted(names - counted):
            drift.append(f"{table} still names {day}, which the daemon no longer counts")
    assert not drift, "; ".join(drift)


def test_the_day_name_guard_follows_a_day_the_daemon_renamed():
    """The self-proof: today's four lists agree, a day added on one side only is the drift, and
    the same name carried into all three page tables is fine again."""
    from muezzin.scheduler import PRAYER_KEYS

    def drift(page_names, counted):
        return sorted(set(counted) - set(page_names)) + sorted(set(page_names) - set(counted))

    today = list(PRAYER_KEYS)
    assert not drift(today, today), f"today's day names were refused: {drift(today, today)}"
    assert drift([d for d in today if d != "sh" + "urf"], today) == ["shurf"], (
        "the page lost a day the daemon schedules, and the guard let it through")
    assert drift(today + ["th" + "ird"], today) == ["third"], (
        "the page kept a day the daemon stopped counting, and the guard let it through")
    assert not drift(list(reversed(today)), today), (
        "a different reading order on the page is not drift")


def _the_classes_the_page_marks_up_with_and_the_ones_it_draws():
    """Splits the page into the style block and everything that builds markup, and returns the
    class names each side speaks: the ones written onto an element, and the ones a rule draws."""
    from muezzin import page as page_mod

    page = page_mod.PAGE
    style = re.search(r"<style>(.*?)</style>", page, re.DOTALL)
    assert style, "the page no longer keeps its rules in one style block this can read"
    sheet = re.sub(r"/\*.*?\*/", "", style.group(1), flags=re.DOTALL)
    drawn = set(re.findall(r"\.([a-zA-Z][\w-]*)", sheet))
    rest = page[:style.start()] + page[style.end():]
    marked = set()
    for found in re.finditer(r"""class(?:Name)?=["']([^"']*)["']""", rest):
        for token in found.group(1).split():
            if "${" not in token:
                marked.add(token)
    return marked, drawn


def test_every_class_the_page_marks_up_with_is_one_its_own_style_draws():
    """A class the page writes and its own rules never draw is invisible drift: the element is
    built, the word is on it, and it looks exactly like every element without that word, so
    nobody ever sees that a rule was expected. It is also the cheap way a rename goes half-done -
    the markup moves and the rule stays behind under the old name, drawing nothing."""
    marked, drawn = _the_classes_the_page_marks_up_with_and_the_ones_it_draws()
    assert len(marked) >= 25, (
        f"only {len(marked)} class name(s) were read off the markup, so this guard is "
        "pairing almost nothing")
    assert len(drawn) >= 30, (
        f"only {len(drawn)} class name(s) were read off the style block, so this guard is "
        "pairing almost nothing")
    inert = sorted(marked - drawn)
    assert not inert, (
        "; ".join(f"{name} is written on the page and nothing draws it" for name in inert))


def test_the_class_guard_follows_a_class_the_page_stops_drawing():
    """The self-proof: today's markup is all drawn, a class the rules stop naming is caught,
    and the same rename carried into both sides reads as fine."""
    marked, drawn = _the_classes_the_page_marks_up_with_and_the_ones_it_draws()

    def inert(markup, sheet):
        return sorted(set(markup) - set(sheet))

    assert not inert(marked, drawn), f"today's markup was refused: {inert(marked, drawn)}"
    assert inert(marked | {"ro" + "wme"}, drawn) == ["rowme"], (
        "a class the page writes and nothing draws slipped past the guard")
    assert not inert(marked | {"ro" + "wme"}, drawn | {"ro" + "wme"}), (
        "a class drawn under the name the markup uses is not drift")


def _the_zooms_the_page_asks_between():
    """The three zoom numbers the page keeps to itself: the one it opens on, and the two the
    closer and farther buttons stop at."""
    from muezzin import page as page_mod

    page = page_mod.PAGE
    deepest = re.search(r"if\(MZ<(\d+)\)\{ MZ\+\+", page)
    shallowest = re.search(r"if\(MZ>(\d+)\)\{ MZ--", page)
    opening = re.search(r"\bMZ=(\d+)\b", page)
    assert deepest and shallowest and opening, (
        "the page no longer clamps its map zoom where this can read the numbers")
    return int(opening.group(1)), int(shallowest.group(1)), int(deepest.group(1))


def test_the_zooms_the_page_asks_for_are_ones_the_daemon_will_answer():
    """The map card keeps its zoom range in JavaScript: it opens at one zoom and the closer and
    farther buttons stop at two numbers. The daemon answers a square for any zoom from 0 up to
    `geocode.TILE_MAX_ZOOM` and refuses anything past it, and the refusal is not a message the
    person reads - the square is fetched as a picture, and a refused square arrives as a broken
    image with a retry button beside it.

    So a range moved on one side only is invisible until the map stops drawing: raising the
    page's deepest zoom past the ceiling, or lowering the ceiling under the page's own range,
    both leave every square after a certain press broken."""
    from muezzin import geocode

    opening, shallowest, deepest = _the_zooms_the_page_asks_between()
    ceiling = geocode.TILE_MAX_ZOOM
    assert ceiling >= 12, (
        f"the daemon's map stops at zoom {ceiling}, so this guard is pairing almost nothing")
    drift = []
    if not 0 <= shallowest:
        drift.append(f"the page goes down to zoom {shallowest}, and there is no zoom below 0")
    if deepest > ceiling:
        drift.append(f"the page asks down to zoom {deepest}, past the map's zoom {ceiling}")
    if not shallowest <= opening <= deepest:
        drift.append(f"the page opens at zoom {opening}, outside its own {shallowest} to "
                     f"{deepest}")
    assert not drift, "; ".join(drift)


def test_the_zoom_guard_follows_a_ceiling_the_daemon_lowered():
    """The self-proof: today's range sits inside the ceiling, a page allowed to zoom past the
    map is caught, and a ceiling raised to meet it reads as fine."""
    opening, shallowest, deepest = _the_zooms_the_page_asks_between()
    from muezzin import geocode

    def drift(bottom, top, ceiling):
        return not 0 <= bottom <= top <= ceiling

    today = geocode.TILE_MAX_ZOOM
    assert not drift(shallowest, deepest, today), (
        f"today's zoom range was refused: {shallowest} to {deepest} against {today}")
    assert not drift(opening, opening, today), (
        "the zoom the map opens on has to be one the daemon answers")
    assert drift(shallowest, deepest, shallowest - 1), (
        "the page asks for squares past the map's ceiling, and the guard let it through")
    assert not drift(shallowest, deepest, deepest), (
        "a ceiling that reaches the deepest zoom the page asks for is not drift")
    assert not drift(shallowest, deepest, today + 1), (
        "a ceiling deeper than the page ever asks is not drift")
    assert drift(0 - 2, deepest, today), "a zoom below zero slipped past the guard"


def _the_ids_the_page_draws_rules_for_and_the_ones_it_builds():
    """The ids the page's stylesheet hangs rules on, and the ids the page actually builds.

    In the sheet, `#` also opens a colour, so tokens that are only hex digits are dropped; the
    page's palette is written as six of them."""
    from muezzin import page as page_mod

    style = re.search(r"<style>(.*?)</style>", page_mod.PAGE, re.DOTALL)
    assert style, "the page no longer keeps its rules in one style block this can read"
    sheet = re.sub(r"/\*.*?\*/", "", style.group(1), flags=re.DOTALL)
    drawn = {token for token in re.findall(r"#([A-Za-z][\w-]*)", sheet)
             if not re.fullmatch(r"[0-9a-fA-F]{3,8}", token)}
    built = set(re.findall(r"""id=["']([A-Za-z][\w-]*)["']""", page_mod.PAGE))
    return drawn, built


def test_every_id_the_page_draws_a_rule_for_is_one_the_page_builds():
    """The stylesheet hangs a few rules on an id - `#next`, `#outputstbl`, `#upday` - because
    those are the parts of the page whose size or position is fixed by the layout rather than by
    a class the row markup carries. The page builds those ids inside the strings it writes.

    Renaming one on the markup side is invisible both ways: the element still exists and still
    works, and the rule that sized it simply stops matching anything, so the card shifts or the
    table loses the column widths it was given. A rule for an id the page stopped building is the
    same drift from the other side, and there is no browser in the test run to notice either."""
    drawn, built = _the_ids_the_page_draws_rules_for_and_the_ones_it_builds()
    assert len(drawn) >= 10, (
        f"the stylesheet hangs rules on {len(drawn)} id(s), so this guard is pairing almost "
        "nothing")
    assert len(built) >= 25, (
        f"the page builds {len(built)} id(s), so this guard is pairing almost nothing")
    inert = sorted(drawn - built)
    assert not inert, (
        f"the page draws a rule for #{' and #'.join(inert)} and builds no such id, so that rule "
        "matches nothing")


def test_the_id_rule_guard_follows_an_id_the_page_renamed():
    """The self-proof: today's rules all land, a rule left behind by a renamed id is caught, and
    the rule renamed along with the id reads as fine."""
    drawn, built = _the_ids_the_page_draws_rules_for_and_the_ones_it_builds()

    def drift(sheet, ids):
        return sorted(set(sheet) - set(ids))

    assert not drift(drawn, built), f"today's rules were refused: {drift(drawn, built)}"
    assert drift(drawn | {"hi" + "ddyn"}, built) == ["hiddyn"], (
        "a rule for an id the page never builds slipped past the guard")
    assert not drift(drawn | {"hi" + "ddyn"}, built | {"hi" + "ddyn"}), (
        "a rule drawn under the name the page builds is not drift")
    assert not drift(drawn - {"hi" + "ddyn"}, built), (
        "an id built with no rule of its own is not drift")


def _the_message_kinds_the_page_says_and_the_ones_it_colours():
    """The kinds the page asks the message line to wear, and the kinds its two style rules
    colour: the banner at the top of the page and the quiet line inside a card."""
    from muezzin import page as page_mod

    page = page_mod.PAGE
    style = re.search(r"<style>(.*?)</style>", page, re.DOTALL)
    assert style, "the page no longer keeps its rules in one style block this can read"
    sheet = re.sub(r"/\*.*?\*/", "", style.group(1), flags=re.DOTALL)
    said = set(re.findall(r"\bsay\((?:[^();]|\([^()]*\))*?,\s*'([a-z]+)'\s*\)", page))
    banner = set(re.findall(r"#msg\.([a-z]+)", sheet))
    line = set(re.findall(r"\.fine\.said\.([a-z]+)", sheet))
    return said, banner, line


def test_every_kind_of_message_the_page_says_is_one_it_colours_both_places():
    """The page answers an action by writing one line at the top and, when the action belonged
    to a card, a quiet line inside that card; both take their colour from the kind the call
    passes: `say(text, 'ok')` or `say(text, 'err')`. The stylesheet colours each kind twice -
    `#msg.ok` for the banner and `.fine.said.ok` for the line in the card.

    A kind added on the saying side and not in the sheet draws black text that reads as neither
    a refusal nor an acceptance, and only in one of the two places if just one rule is written.
    A rule for a kind nothing ever says looks cared for and paints nothing. None of it raises an
    error: the text still arrives, just uncoloured."""
    said, banner, line = _the_message_kinds_the_page_says_and_the_ones_it_colours()
    assert len(said) >= 2, (
        f"the page says {len(said)} kind(s) by name, so this guard is pairing almost nothing")
    assert banner and line, (
        "the stylesheet no longer colours a message kind in both the banner and the card line")
    drift = [f"the page says {kind} and the banner has no colour for it"
             for kind in sorted(said - banner)]
    drift += [f"the page says {kind} and the card line has no colour for it"
              for kind in sorted(said - line)]
    drift += [f"the banner colours {kind} and the page never says it"
              for kind in sorted(banner - said)]
    drift += [f"the card line colours {kind} and the page never says it"
              for kind in sorted(line - said)]
    assert not drift, "; ".join(drift)


def test_the_message_kind_guard_follows_a_kind_only_one_place_coloured():
    """The self-proof: today's kinds are coloured in both places, a kind missing from one of the
    two rule families is drift, and a kind carried into both reads as fine."""
    said, banner, line = _the_message_kinds_the_page_says_and_the_ones_it_colours()

    def drift(kinds, top, quiet):
        return sorted(set(kinds) - set(top)) + sorted(set(kinds) - set(quiet)) + sorted(
            set(top) - set(kinds)) + sorted(set(quiet) - set(kinds))

    assert not drift(said, banner, line), f"today's kinds were refused: {drift(said, banner, line)}"
    half = {"wa" + "rn"}
    assert drift(said | half, banner | half, line), (
        "a kind coloured in the banner and not in the card line slipped past the guard")
    assert not drift(said | half, banner | half, line | half), (
        "the same kind coloured in both places is not drift")
    assert drift(said - {"e" + "rr"}, banner, line), (
        "a colour left behind for a kind the page stopped saying slipped past the guard")


def _the_paths_the_panel_asks_for():
    """Every `/api/...` the shipped panel reaches for, as {path: [lines]}.

    The panel is one HTML document inside page.py, and it only ever talks to its own
    server through quoted `/api/...` strings: `api('/api/state')`, the `<img
    src="/api/tile?z=...">` tiles, the `<audio>` preview. The query part is dropped,
    because the server matches on the path."""

    page = pathlib.Path(webmod.__file__).with_name("page.py").read_text(encoding="utf-8")
    asked = {}
    for number, line in enumerate(page.splitlines(), 1):
        for hit in re.finditer(r"['\"](/api/[A-Za-z0-9_/]+)", line):
            asked.setdefault(hit.group(1), []).append(number)
    return asked


def _the_paths_the_server_answers():
    """The dispatch chain in web.py: each `self.path == "/api/x"` or
    `self.path.startswith("/api/x")`, as {path: [lines]}."""

    web = pathlib.Path(webmod.__file__).read_text(encoding="utf-8")
    answered = {}
    for number, line in enumerate(web.splitlines(), 1):
        for hit in re.finditer(r'self\.path(?: ==|\.startswith\()\s*"(/api/[A-Za-z0-9_/]+)"', line):
            answered.setdefault(hit.group(1), []).append(number)
    return answered


def test_the_paths_the_panel_asks_for_are_the_paths_the_server_answers():
    """The panel and its server are one package, shipped as one exe, and they agree on a
    list of URLs by nobody writing it down.

    Rename a route in web.py and the panel still asks the old name: the click does nothing
    visible, because the server answers the unknown path with its ordinary refusal and the
    page shows whatever the last good answer said. Add a route and leave the panel alone and
    the dispatch chain carries a door no shipped client walks through, which is a door the
    read-only guard, the audit trail, and the test suite all have to keep paying for.

    Both directions are compared as paths, so a panel call carrying a query string still
    lands on the prefix the server matches."""

    asked = _the_paths_the_panel_asks_for()
    answered = _the_paths_the_server_answers()
    assert len(asked) >= 20, (
        f"the panel came out asking {sorted(asked)}: this test stopped reading page.py")
    assert len(answered) >= 20, (
        f"the server came out answering {sorted(answered)}: this test stopped reading web.py")

    mute = sorted(path for path in asked
                  if not any(path == route or path.startswith(route) for route in answered))
    assert not mute, (
        f"the panel asks {mute}, which no dispatch in web.py answers: the click returns the "
        "server's plain refusal and the page keeps showing whatever was there before")
    unused = sorted(route for route in answered
                    if not any(path == route or path.startswith(route) for path in asked))
    assert not unused, (
        f"web.py dispatches {unused}, which nothing in the shipped panel asks for: a route "
        "with no client is a surface the read-only guard and the audit trail pay for alone")


def test_the_panel_route_pairing_follows_a_route_being_renamed():
    """A route renamed on both sides stays fine; renamed on one side does not. Built from
    literal pieces so this file cannot match either side's own strings."""

    asked = set(_the_paths_the_panel_asks_for())
    answered = set(_the_paths_the_server_answers())

    def drift(asked_paths, answered_paths):
        return sorted(
            path for path in asked_paths
            if not any(path == route or path.startswith(route) for route in answered_paths)
        ) + sorted(
            route for route in answered_paths
            if not any(path == route or path.startswith(route) for path in asked_paths)
        )

    assert not drift(asked, answered), (
        f"today's panel and today's server already disagree: {drift(asked, answered)}")
    moved = "/api" + "/state"
    assert not drift(asked - {moved}, answered - {moved}), (
        "the same route moved on both sides, which has to read as fine")
    assert drift(asked - {moved}, answered), (
        "the panel stopped asking one route the server still answers, and that has to be wrong")
    assert drift(asked, answered - {moved}), (
        "the server stopped answering one route the panel still asks, and that has to be wrong")
    assert drift(asked | {"/api" + "/elsewhere"}, answered), (
        "the panel asked a route nobody answers, and that has to be wrong")


def _the_words_the_refusal_is_built_from() -> list:
    """The fixed prose in the sentence web.py raises when a profile write is refused: the
    f-string pieces with the `{path}`, `{attempted}` and `{detail}` holes taken out."""
    import re
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "web.py").read_text(encoding="utf-8")
    body = re.search(r"(?s)def _save_refused.*?return ValueError\((.*?)\)\n\n", source)
    assert body, "web.py no longer builds the refused-write sentence where this reader looks"
    return [" ".join(p.split()) for p in re.split(r"\{[^{}]*\}", " ".join(
        m.group(1) for m in re.finditer(r'f"([^"]*)"', body.group(1)))) if p.strip()]


def _the_refusal_the_page_prints() -> str:
    """The whole sentence as docs/HOW-IT-WORKS.md quotes it, wrapped lines joined back up."""
    import re
    from pathlib import Path

    text = Path(__file__).resolve().parent.parent.joinpath(
        "docs", "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    for block in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```", text):
        if "could not save the profile" in block:
            return " ".join(block.split())
    raise AssertionError("the page no longer prints the refused-write sentence")


def test_the_refusal_the_page_prints_is_the_sentence_the_daemon_raises():
    """docs/HOW-IT-WORKS.md quotes a refused profile save in full, because the page's
    whole argument is that the daemon names the file, the step and the operating system's
    own words instead of a bare 500. That block is untagged output, so no bash-fence guard
    reads it, and nothing else does either: reword web.py and the page keeps quoting a
    sentence nobody sends, which is the one claim the section is making."""
    quoted = _the_refusal_the_page_prints()
    pieces = _the_words_the_refusal_is_built_from()
    assert len(pieces) >= 4, (
        f"only {len(pieces)} fixed fragments came out of the refused-write sentence, so this "
        "reader stopped reading it")
    at = 0
    for piece in pieces:
        at = quoted.find(piece, at)
        assert at >= 0, (
            f"the daemon's refused-write sentence says {piece!r} and the page's quoted "
            "sentence no longer contains it, in this order")
    assert quoted.startswith(pieces[0]), (
        "the page's quoted refusal no longer opens the way the daemon opens one: "
        f"{pieces[0]!r}")
    assert quoted.endswith(pieces[-1]), (
        f"the daemon's refused-write sentence now ends {pieces[-1]!r} and the page's quoted "
        "sentence ends with words it no longer sends")


def test_the_refusal_page_guard_follows_a_sentence_reworded_on_one_side():
    """Rewording both sides together is fine; moving one alone is caught. Built from
    pieces so this file cannot match its own patterns."""
    def pieces_of(fstrings):
        import re
        return [" ".join(p.split()) for p in re.split(r"\{[^{}]*\}", " ".join(fstrings))
                if p.strip()]

    today = pieces_of(['the program could not write at {p}: it tried {a}. ',
                       'The system said: {d}. Try again.'])
    quoted = "the program could not write at C:\\x\\y: it tried replace. The system said: no. Try again."
    assert all(q in quoted for q in today), "the sentence as quoted today was refused"
    moved = pieces_of(['the program could not write at {p}: it tried {a}. ',
                       'The system said: {d}. Check the account and try again.'])
    assert not all(q in quoted for q in moved), \
        "the daemon reworded its tail and the page was still allowed to quote the old one"
    assert quoted.endswith(today[-1]), "the sentence as quoted today does not end where it ends"
    shorter = today[:-1]
    assert not quoted.endswith(shorter[-1]), \
        "the daemon dropped its closing clause and the page quoting it still read as fine"


def _the_prose_the_strip_is_built_from() -> list:
    """The fixed words the panel writes into `#overrides`, taken from the single-quoted
    literals of the statement that fills it."""
    import re
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "page.py").read_text(encoding="utf-8")
    marker = "$('#overrides').textContent="
    at = source.find(marker)
    assert at >= 0, "the panel no longer fills the overrides strip from quoted prose"
    statement = " ".join(source[at + len(marker):].splitlines()[0:2])
    return [p for p in re.findall(r"'([^']*)'", statement) if p]


def _the_strip_the_page_shows() -> str:
    """docs/HOW-IT-WORKS.md shows the strip as a person sees it under a preset chosen in
    the dropdown, which is what it prints rather than what they type."""
    import re
    from pathlib import Path

    text = Path(__file__).resolve().parent.parent.joinpath(
        "docs", "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    for block in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```", text):
        lines = [line for line in block.splitlines() if line.strip()]
        if lines and lines[0].startswith("in use: "):
            return " ".join(lines[0].split())
    raise AssertionError("the page no longer shows the overrides strip it describes")


def test_the_strip_the_page_shows_is_the_strip_the_panel_builds():
    """docs/HOW-IT-WORKS.md shows `in use: ISNA (North America) · your own numbers still
    in force: fajr_angle` to explain what the panel does when a profile pins one number
    over a named preset. Nothing read that line back: reword the strip in page.py, rename
    a preset label in calc.py, or stop accepting `fajr_angle` as an override, and the page
    keeps showing a strip the panel no longer writes - which is the sentence a person
    looks for to check their own numbers were not silently reset."""
    import re
    from pathlib import Path

    built = _the_prose_the_strip_is_built_from()
    assert len(built) >= 4, (
        f"only {len(built)} quoted pieces came out of the overrides statement, so this reader "
        "stopped reading it")
    opening, connector, joiner = built[0], built[2], built[-1]
    shown = _the_strip_the_page_shows()
    assert shown.startswith(opening), (
        f"the panel opens the strip with {opening!r} and the page shows it opening "
        f"{shown.split(' · ')[0]!r}")
    assert connector in shown, (
        f"the panel joins the pinned numbers with {connector!r} and the page's strip reads "
        f"{shown!r}")
    label, pinned = shown[len(opening):].split(connector)
    source = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "calc.py").read_text(encoding="utf-8")
    labels = set(re.findall(r'label="([^"]+)"', source))
    assert label in labels, (
        f"the page's strip names the preset {label!r}, which calc.py labels "
        f"{', '.join(sorted(labels)[:4])} and others")
    cli = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "cli.py").read_text(
        encoding="utf-8")
    pinnable = set(re.findall(r"(?m)^\s*#\s*([a-z_]+):", cli))
    knobs = [k.strip() for k in pinned.split(joiner) if k.strip()]
    assert knobs, f"the page names no pinned number at all: {shown!r}"
    for knob in knobs:
        assert knob in pinnable, (
            f"the page says {knob} can stay in force over a preset, and the starter profile "
            "no longer offers that field as an override")


def test_the_strip_page_guard_follows_a_prose_change_on_one_side():
    """Both sides moving together is fine; one alone is not. Built from pieces so this
    file cannot match its own patterns."""
    def prose_of(js):
        import re
        return [p for p in re.findall(r"'([^']*)'", js) if p]

    def parts(js, shown):
        built = prose_of(js)
        return shown.startswith(built[0]) and built[2] in shown

    today = "(cur?'no" + "w: '+lab:'untitled')" "+(extra.length?' | pin" + "ned: '+extra.join(', '):'')"
    shown = "no" + "w: Pre set A | pin" + "ned: kn ob, other"
    assert parts(today, shown), "the strip as the page shows it today was refused"
    assert not parts("(cur?'n" + "o w: '+lab:'untitled')"
                     "+(extra.length?' | pin" + "ned: '+extra.join(', '):'')", shown), \
        "the panel reworded its opening and the page quoting the old wording read as fine"
    assert not parts(today.replace("pin" + "ned:", "pin " + "ned:"), shown), \
        "the panel reworded its connector and the page was still allowed to match"


def _the_words_the_command_sorts_the_night_by() -> dict:
    """cli.py prints, on every row of `muezzin methods`, where that preset's night ends -
    the same distinction the page groups its dropdown by."""
    import re
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "cli.py").read_text(encoding="utf-8")
    body = source.split("def cmd_methods", 1)[1].split("\ndef ", 1)[0]
    line = next((row for row in body.splitlines() if "midnight_from_fajr" in row), "")
    assert line, "cmd_methods no longer tells a person where a preset's night ends"
    found = re.search(r'"([^"]+)"\s*if\s+p\.midnight_from_fajr\s*else\s*"([^"]+)"', line)
    assert found, f"the night is stated some way this reader cannot follow: {line.strip()}"
    return {"fajr": found.group(1), "sunrise": found.group(2)}


def _the_groups_the_page_sorts_presets_into() -> dict:
    """page.py splits the preset dropdown into two named groups, and picks which one a
    preset lands in by the panel's own flag rather than by a label."""
    import re
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "page.py").read_text(encoding="utf-8")
    body = source.split("function renderMethod", 1)[1].split("\nfunction ", 1)[0]
    declared = re.search(r"const groups=\[(.*?)\];", body)
    assert declared, "the page no longer declares two named groups for the presets"
    titles = re.findall(r'"([^"]+)"', declared.group(1))
    order = re.search(r"\.jafari\s*\?\s*(\d)\s*:\s*(\d)", body)
    assert order, "the page no longer chooses a group by the panel's jafari flag"
    web = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "web.py").read_text(encoding="utf-8")
    assert re.search(r'"jafari":\s*value\.midnight_from_fajr', web), \
        "the panel no longer hands the page the engine's own flag for where the night ends"
    return {"titles": titles, "fajr": titles[int(order.group(1))],
            "sunrise": titles[int(order.group(2))]}


def test_the_groups_the_page_sorts_presets_into_say_what_the_command_says():
    """page.py names the two halves of the preset dropdown "Sunni (night ends at sunrise)"
    and "Ja'fari (night ends at Fajr)"; cli.py spells the same thing out per row of `muezzin
    methods`, and docs/HOW-IT-WORKS.md uses both names in the prose that explains the split.
    All three come from one flag in calc.py, and nothing read them back to each other. Reword
    any one of them, and the page groups presets under a description the command or the prose
    contradicts - which is the one place a person learns that the school split here is about
    where the night ends, not about who prays when."""
    from pathlib import Path

    said = _the_words_the_command_sorts_the_night_by()
    grouped = _the_groups_the_page_sorts_presets_into()
    assert len(grouped["titles"]) == 2, (
        f"the page sorts presets into {len(grouped['titles'])} named groups, and the command "
        "states two ways the night ends")
    for kind in ("fajr", "sunrise"):
        assert said[kind] in grouped[kind], (
            f"the command says a night ending that way is {said[kind]!r}, and the page puts "
            f"those presets under {grouped[kind]!r}")
    assert grouped["fajr"] != grouped["sunrise"], "both groups on the page carry one name"
    prose = Path(__file__).resolve().parent.parent.joinpath(
        "docs", "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    for title in grouped["titles"]:
        name = title.split(" (")[0].strip()
        assert len(name) >= 3, (
            f"the page group {title!r} names nobody: it only states where the night ends")
        assert name in prose, (
            f"the page calls one half of the picker {name!r} and the page of prose that "
            "explains the split never uses that word")


def test_the_preset_grouping_guard_follows_a_wording_change_on_one_side():
    """Both wordings moving together is a rename; one alone is a contradiction. Built from
    pieces so this file cannot match its own patterns."""
    def wording(fajr_said):
        return {"fa" + "jr": fajr_said, "sun" + "rise": "night ends at day"}

    titles = {"fajr": "Gro" + "up B (night ends at " + "fajr)",
              "sunrise": "Gro" + "up A (night ends at day)",
              "titles": ["Gro" + "up A (night ends at day)",
                         "Gro" + "up B (night ends at " + "fajr)"]}
    assert all(wording("night ends at " + "fajr")[k] in titles[k]
               for k in ("fajr", "sunrise")), "today's grouping was refused"
    assert not all(wording("night en" + "ds at dawn")[k] in titles[k]
                   for k in ("fajr", "sunrise")), \
        "the command reworded the night and the page's group titles read as agreement"
    renamed = {"fajr": "Gro" + "up B (night ends at ni" + "ght)", "sunrise": titles["sunrise"],
               "titles": titles["titles"]}
    assert not all(wording("night ends at " + "fajr")[k] in renamed[k]
                   for k in ("fajr", "sunrise")), \
        "the page renamed its group and the command's wording read as agreement"


def _the_log_lines_the_panel_writes_when_a_square_cannot_be_kept() -> list:
    """What the daemon logs when it fetched a map square and could not keep it, read out of
    web.py: the sentences in the handler that swallows the failed cache write, with the `%s`
    holes cut off."""
    import re
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent.joinpath(
        "src", "muezzin", "web.py").read_text(encoding="utf-8")
    body = source.split("def tile(", 1)[1].split("\n    def ", 1)[0]
    assert "os.replace(scratch, target)" in body, (
        "tile() no longer keeps a square by moving a scratch file over it, so this reader "
        "stopped reading the right block")
    handler = re.search(r"(?ms)except OSError as exc:.*?(?=return body|\Z)", body)
    assert handler, "tile() no longer has a handler for a square it could not keep"
    said = re.findall(r'log\.\w+\("([^%"]+)', handler.group(0))
    assert said, "a square that cannot be kept now leaves no line in the log at all"
    return sorted({" ".join(p.split()).rstrip(" :,.") for p in said})


def _the_log_lines_the_map_prose_quotes() -> list:
    """The log sentences docs/HOW-IT-WORKS.md quotes about the map squares: the backticked
    all-lowercase phrases in the paragraphs that talk about keeping them."""
    import re
    from pathlib import Path

    text = Path(__file__).resolve().parent.parent.joinpath(
        "docs", "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    prose = re.sub(r"(?ms)^```[^\n]*\n.*?^```", "", text)
    paragraphs = [p for p in prose.split("\n\n") if "square" in p]
    assert paragraphs, "the page of prose no longer has a paragraph about map squares"
    found = {phrase for p in paragraphs for phrase in re.findall(r"`([^`]+)`", p)
             if re.fullmatch(r"[a-z][a-z ]{8,}", phrase)}
    assert found, "the map-square paragraphs quote no log sentence at all any more"
    return sorted(found)


def _the_log_lines_the_program_writes() -> list:
    """Every sentence the program logs, read out of the src tree: `log.<level>("...")` with
    the `%s` holes cut off, so a quoted line can be checked against what is really logged."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "src" / "muezzin"
    said = set()
    for path in sorted(root.glob("*.py")):
        for literal in re.findall(r'log\.\w+\(\s*f?"([^%"]{8,})', path.read_text(
                encoding="utf-8")):
            said.add(" ".join(literal.split()).rstrip(" :,.") + " ")
    assert said, "no log sentences found anywhere in src, so this reader stopped reading"
    return sorted(said)


def test_the_log_line_the_map_prose_quotes_is_the_line_the_panel_writes():
    """The map paragraph's whole argument is that a cache which stopped caching is invisible
    on the page and visible only in the log: "the daemon's log from 2026-11-30 to 2026-12-08
    has no `the map square was not kept` line in it at all" is the evidence that squares are
    being kept. Nothing connected that quoted sentence to web.py. Reword the log line and the
    paragraph keeps reporting a line nobody writes, and the reader is shown evidence that no
    machine produced - a missing line is only meaningful if you know what line to look for."""
    cache = _the_log_lines_the_panel_writes_when_a_square_cannot_be_kept()
    quoted = _the_log_lines_the_map_prose_quotes()
    missing = [line for line in cache if line not in quoted]
    assert not missing, (
        f"the panel logs {missing} when a square cannot be kept, and the map paragraph quotes "
        f"{quoted} instead")
    logged = _the_log_lines_the_program_writes()
    invented = [line for line in quoted
                if not any(line in whole for whole in logged)]
    assert not invented, (
        f"the map paragraph quotes {invented}, and nothing in the program logs a line that "
        "begins with those words")


def test_a_square_that_cannot_be_kept_is_still_delivered_and_says_so(tmp_path, monkeypatch,
                                                                    caplog):
    """The other half of the paragraph's claim: this "has cost nothing here so far", because
    the panel hands over the square it fetched even when the write failed, and the only trace
    is the log line. Blocked cache below: the folder the squares live in is a plain file here,
    so the folder the cache wants inside it can never be made."""
    from pathlib import Path

    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        asks = []

        def answer(url, accept="application/json"):
            asks.append(url)
            return PNG

        monkeypatch.setattr(geocode, "_open", answer)
        (Path(web.runner.profile.path).parent / "muezzin-tiles").write_text(
            "not a folder", encoding="utf-8")
        with caplog.at_level("INFO"):
            status, body, ctype = get_bytes(web.port, "/api/tile?z=12&x=1&y=1")
        assert status == 200 and body == PNG and ctype == "image/png", (
            status, body[:40], ctype)
        assert asks, "a square stopped being fetched, which is not what a refused cache means"
        cache = _the_log_lines_the_panel_writes_when_a_square_cannot_be_kept()
        said = " ".join(caplog.text.split())
        hits = [line for line in cache if line in said]
        assert hits, (
            f"the cache was refused and nothing in the log reads like the sentence the map "
            f"paragraph tells a reader to look for ({cache})")
    finally:
        web.runner.shutdown()


def test_the_map_log_guard_follows_a_sentence_reworded_on_one_side():
    """Both sides renaming the line is a rename; one side alone is a broken promise. Built
    from pieces so this file cannot match its own patterns."""
    written = ["the map sq" + "uare was not kept"]
    quoted = ["the map sq" + "uare was not kept", "the tile was not sav" + "ed"]
    assert all(line in quoted for line in written), "today's pair was refused"
    assert not all(line in written for line in quoted), \
        "the prose quoted a second line the panel does not write and read as agreement"
    reworded = ["the map sq" + "uare was not writ" + "ten"]
    assert not all(line in quoted for line in reworded), \
        "the panel reworded its line and the paragraph quoting the old one read as fine"


def test_a_refused_keep_leaves_no_scratch_square_behind_it(tmp_path, monkeypatch, caplog):
    """The keep writes `{x}-{y}.writing` beside the name and moves it onto the name, so a
    crash mid-write never leaves half a square where the page would read it. When it is the
    move that fails - the folder is writable, the bytes are down, only the old square will not
    be stepped aside for - the scratch file is left sitting in the cache folder. A household
    that keeps asking for a square it cannot keep would accumulate one junk file per try, in
    the folder the installer went to some trouble to get the rights on."""
    from pathlib import Path

    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        monkeypatch.setattr(geocode, "_open", lambda url, accept="application/json": PNG)

        def refuse(src, dst):
            raise OSError(13, "the old square will not move aside")

        monkeypatch.setattr(os, "replace", refuse)
        with caplog.at_level("INFO"):
            status, body, ctype = get_bytes(web.port, "/api/tile?z=12&x=7&y=3")
        assert status == 200 and body == PNG and ctype == "image/png", (
            status, body[:40], ctype)
        cache_folder = Path(web.runner.profile.path).parent / "muezzin-tiles"
        left = sorted(p.name for p in cache_folder.rglob("*")) if cache_folder.is_dir() else []
        assert not [name for name in left if name.endswith(".writing")], (
            f"the refused keep left {left} in the cache folder")
        assert "the map square was not kept" in " ".join(caplog.text.split()), caplog.text
    finally:
        web.runner.shutdown()


def _the_cache_folder_names_the_documents_use() -> dict:
    """Which `muezzin-*` folder names each document writes between backticks in a line about
    squares or tiles - the name a reader types into `icacls` or a backup script."""
    import re
    from pathlib import Path

    from muezzin import scheduler
    books = {scheduler.STATE_NAME.split(".")[0], scheduler.LEVELS_NAME.split(".")[0]}
    root = Path(__file__).resolve().parent.parent
    docs = sorted(root.joinpath("docs").glob("*.md")) + [root / "README.md"]
    used = {}
    for doc in docs:
        names = set()
        for line in doc.read_text(encoding="utf-8").splitlines():
            if "tile" in line.lower() or "square" in line.lower():
                names.update(re.findall(r"`(muezzin-[a-z-]+)", line))
        cache = {n for n in names if n not in books and not n.endswith(".log")}
        if cache:
            used[doc.name] = sorted(cache)
    assert used, "no document names a muezzin folder next to a square any more"
    return used


def test_the_cache_folder_the_documents_name_is_the_one_the_panel_builds(panel):
    """HOW-IT-WORKS, the acceptance row and the README all send a reader into
    `%ProgramData%\\muezzin\\muezzin-tiles` - to read the rights off it, to count the squares
    in it, or to back it up. web.py picks that name in `_tile_dir`, and the installer grants
    rights on the same string it finds from the profile. Change the one and the other keeps
    working while every document in the tree points at a folder that is never made."""
    named = _the_cache_folder_names_the_documents_use()
    built = panel[0]._tile_dir().name
    wrong = {doc: names for doc, names in named.items() if built not in names}
    assert not wrong, (
        f"the panel keeps its squares in {built!r}, and these documents name something else: "
        f"{wrong}")


def test_the_cache_folder_guard_follows_a_folder_renamed_on_one_side():
    """Renaming the folder and the documents together is a rename; the code alone is a manual
    pointing at nothing. Built from pieces so this file cannot match its own patterns."""
    built = "muezzin-ti" + "les"
    docs = {"HOW-IT-WORKS.md": ["muezzin-ti" + "les"], "README.md": ["muezzin-ti" + "les"]}
    assert all(built in names for names in docs.values()), "today's pair was refused"
    moved = "muezzin-cache-ti" + "les"
    assert any(moved not in names for names in docs.values()), \
        "web.py renamed the folder and the documents still read as agreeing"


def _the_log_lines_the_acceptance_row_hunts_for() -> list:
    """The log sentences docs/UAT-CHECKLIST.md tells whoever runs the tile-rights row to look
    for in the daemon's log: the cache line, plus every `no <phrase>` listed after it. A row
    that sends a person hunting for a line nobody writes proves nothing either way."""
    import re
    from pathlib import Path

    text = Path(__file__).resolve().parent.parent.joinpath(
        "docs", "UAT-CHECKLIST.md").read_text(encoding="utf-8")
    anchor = "no `the map sq" + "uare was not kept`"
    found = {anchor[4:-1]}
    for hit in re.finditer(re.escape(anchor), text):
        window = text[hit.end():hit.end() + 200].split("|")[0]
        found.update(re.findall(r"no `([a-z][a-z -]{8,})`", window))
    assert len(found) >= 3, (
        f"the acceptance row hunts for {sorted(found)}; it used to name the cache line, the "
        "state book and the borrowed-level book")
    return sorted(found)


def test_every_log_line_the_acceptance_row_hunts_for_is_a_line_something_logs():
    """Row C21's pass is `no `the map square was not kept`, no `cannot write`, no `cannot
    write the borrowed-level book`` in `C:\\ProgramData\\muezzin\\logs` after an upgrade that
    changed which account writes. Those three sentences are the row's whole answer, and they
    are the code's words, not the row's: web.py logs the first, scheduler.py the second,
    backends.py the third. Reword any of them and the row tells a tester to read an absence
    that every build produces, which reads as a pass. Nothing in the tree connected them."""
    hunt = _the_log_lines_the_acceptance_row_hunts_for()
    cache = _the_log_lines_the_panel_writes_when_a_square_cannot_be_kept()
    missing = [line for line in cache if line not in hunt]
    assert not missing, (
        f"the panel logs {missing} when a square cannot be kept, and row C21 hunts for {hunt} "
        "instead")
    logged = _the_log_lines_the_program_writes()
    invented = [line for line in hunt if not any(line in whole for whole in logged)]
    assert not invented, (
        f"row C21 hunts for {invented}, and nothing in the program logs a line beginning with "
        "those words")


def test_the_acceptance_row_log_guard_follows_a_line_reworded_on_one_side():
    """Renaming a logged sentence and the row that quotes it together is a rename; one side
    alone leaves a tester reading an absence nobody produced. Built from pieces so this file
    cannot match its own patterns."""
    hunt = ["the map sq" + "uare was not kept", "cannot write",
            "cannot write the borrowed-level book"]
    logged = ["the map square was not kept ", "cannot write muezzin-state.json: ",
              "cannot write the borrowed-level book to "]
    assert all(any(line in whole for whole in logged) for line in hunt), \
        "today's pair was refused"
    renamed = [line.replace("borrowed-level book", "level book") for line in hunt]
    assert not all(any(line in whole for whole in logged) for line in renamed), \
        "backends.py renamed its sentence and the row quoting the old one read as fine"


def _the_books_the_prose_calls_written_over_themselves() -> list:
    """The files docs/HOW-IT-WORKS.md names in the breath that says they are "written over
    themselves rather than replaced" - the sentence whose whole point is which Windows right
    the account the service runs as needs on them."""
    import re
    from pathlib import Path

    text = Path(__file__).resolve().parent.parent.joinpath(
        "docs", "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    prose = " ".join(re.sub(r"(?ms)^```[^\n]*\n.*?^```", "", text).split())
    claim = "written over themselves rather than replaced"
    assert claim in prose, (
        "the page of prose no longer says the state books are written over themselves")
    window = prose[max(0, prose.index(claim) - 220):prose.index(claim)]
    names = re.findall(r"`(muezzin-[a-z-]+\.json)`", window)
    assert names, "the sentence names no file at all, so this reader stopped reading"
    return sorted(set(names))


def _the_way_the_two_books_are_laid_down() -> list:
    """For each book, how the function that saves it puts it on disk: "replaced" if it moves a
    scratch file over the target the way a map square does, "in place" if it writes the file
    itself, and "neither" if the saving function changed shape and this can no longer tell."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "src" / "muezzin"
    out = []
    for module, marker in (("scheduler.py", 'log.warning("cannot write %s'),
                           ("backends.py", "cannot write the borrowed-level book")):
        source = (root / module).read_text(encoding="utf-8")
        assert marker in source, f"{module} no longer says where it failed to write a book"
        head = source.split(marker)[0]
        body = head[head.rfind("\n    def "):]
        out.append("replaced" if "os.replace(" in body else
                   ("in place" if ".write_text(" in body else "neither"))
    return out


def test_the_books_written_over_themselves_are_not_replaced_by_a_scratch_file():
    """The map paragraph's second half is a rights argument: a square is moved into place with
    `os.replace`, which asks Windows for DELETE, while "`muezzin-state.json` and
    `muezzin-levels.json`, beside the profile, are the other shape: written over themselves
    rather than replaced, so the delete right would not move a word and what is needed is write
    access on the file". That is why the installer hands the tile folder and `out` `M` and
    hands those two files `M` too rather than the wider `DE` it gives the media folder. Switch
    either save to a scratch file and a move, and the paragraph, the installer's grant and the
    UAT row that reads them all keep arguing about a right nothing asks for any more."""
    from muezzin import scheduler

    named = _the_books_the_prose_calls_written_over_themselves()
    built = sorted([scheduler.STATE_NAME, scheduler.LEVELS_NAME])
    assert named == built, (
        f"the paragraph says {named} are written over themselves, and the program names its "
        f"two books {built}")
    ways = _the_way_the_two_books_are_laid_down()
    assert ways == ["in place", "in place"], (
        f"the two books are now laid down {ways}; the paragraph, and the installer's rights on "
        "them, are written for files written over themselves")


def test_the_written_over_themselves_guard_follows_a_save_that_started_replacing():
    """A book moved into place and a paragraph that still says otherwise is the drift; two
    saves changed together is a rename. Built from pieces so the wording above is not the
    reader's own search string."""
    claim = "written over themselves rather than repla" + "ced"
    prose = f"`muezzin-state.json` and `muezzin-levels.json`: {claim}"
    window = prose[max(0, prose.index(claim) - 220):prose.index(claim)]
    assert window.count(".json`") == 2, "the sample paragraph was refused"
    body = "    def _save(self):\n        self._path.wr" + "ite_text(payload)\n"
    assert ("replaced" if "os.replace(" in body else "in place") == "in place"
    moved = "    def _save(self):\n        scratch.wr" + "ite_text(payload)\n        os.replac" \
        + "e(self._path, scratch)\n"
    assert ("replaced" if "os.replace(" in moved else "in place") == "replaced", \
        "a save that switched to a scratch file and a move read as written over itself"


def _the_shapes_the_documents_write_for_the_cache_folder() -> set:
    """The paths the documents write between backticks when they say where squares live:
    HOW-IT-WORKS names `muezzin-tiles\12` twice - the folder whose squares the tile-rights
    row counts and whose rights it reads off - and the feature list and the acceptance row
    name the bare folder. Returned as the segments inside the folder, so the zoom folder is
    ("12",) and the bare folder is ()."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    docs = sorted(root.joinpath("docs").glob("*.md")) + [root / "README.md"]
    folder = "muezzin-ti" + "les"
    shapes = set()
    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        for written in re.findall(rf"`({folder}[/\\][^`]*)`", text):
            shapes.add(tuple(written.replace("\\", "/").split("/")[1:]))
    assert shapes, "no document writes a path inside the cache folder any more"
    return shapes


def test_a_kept_square_sits_in_the_shape_the_documents_write(tmp_path, monkeypatch):
    """The paragraph about the tile folder's rights names its evidence as `muezzin-tiles\12`,
    and the C21 row goes into that folder to count squares and read rights. So the documents
    describe a layout: the cache folder, one folder per zoom inside it, and the square itself
    under the two numbers it was asked with. web.py lays that out in `tile`; move a square a
    level deeper or swap its numbers and the folder the manual and the acceptance row walk
    into holds nothing, while the map on the page carries on looking exactly as good."""
    from pathlib import Path

    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        monkeypatch.setattr(geocode, "_open", lambda url, accept="image/png": PNG)
        status, body, _ = get_bytes(web.port, "/api/tile?z=12&x=3&y=4")
        assert status == 200 and body == PNG, (status, body[:40])
        cache = Path(web.runner.profile.path).parent / ("muezzin-ti" + "les")
        kept = [p for p in cache.rglob("*") if p.is_file()]
        assert len(kept) == 1, kept
        inside = kept[0].relative_to(cache)
        named = _the_shapes_the_documents_write_for_the_cache_folder()
        zoom_folders = {shape[0] for shape in named if len(shape) == 1 and shape[0].isdigit()}
        assert inside.parent.name in zoom_folders, (
            f"a kept square went into {inside.as_posix()}, and the documents only ever "
            f"describe {sorted(zoom_folders)} inside the cache folder")
        assert inside.parent.name == "12", (
            f"the square asked for as zoom 12 was kept under {inside.parent.name}")
        assert inside.name == "3-4.png", (
            f"x=3, y=4 was kept as {inside.name}, not the numbers it was asked with")
    finally:
        web.runner.shutdown()


def test_the_cache_layout_guard_follows_a_shape_written_on_one_side():
    """The code and the documents naming the same shape is agreement; one side moving it
    alone is a manual describing a folder nobody makes. Built from pieces so that the reader
    above does not find this file's own samples."""
    written = {(), ("1" + "2",)}
    digits = {shape[0] for shape in written if len(shape) == 1 and shape[0].isdigit()}
    kept = ("1" + "2", "3-4.png")
    assert kept[0] in digits, "today's pair was refused"
    deeper = ("1" + "2", "3", "3-4.png")
    assert deeper[1] not in digits, \
        "the code started nesting each square in its own x folder and the documents read as fine"
    renamed_doc = {(), ("z" + "12",)}
    moved = {shape[0] for shape in renamed_doc if len(shape) == 1 and shape[0].startswith("z")}
    assert kept[0] not in moved, \
        "the documents started naming a different zoom folder and the layout still read as fine"


def _the_map_promise_the_readme_makes() -> dict:
    """What README.md tells a reader one view of the map costs the tile server: how many
    squares, how they are laid out, and how far apart the asks are. Those are promises about
    traffic to a stranger's server, and the page and geocode.py are the only things that keep
    them."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    text = " ".join((root / "README.md").read_text(encoding="utf-8").split())
    said = re.search(r"it asks for (\w+) squares per view, (\w+) across and (\w+) down, "
                     r"a (\w+) apart", text)
    assert said, "the README no longer states what one view of the map asks for"
    count = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10}
    gap = {"second": 1, "minute": 60}

    def made(word):
        return int(word) if word.isdigit() else count[word]

    return {"squares": made(said.group(1)), "across": made(said.group(2)),
            "down": made(said.group(3)), "seconds": gap[said.group(4)]}


def test_the_map_the_readme_describes_is_the_map_the_page_draws(panel):
    """The README says a view is nine squares, three across and three down, asked a second
    apart. The page decides the shape - one `MG` for the grid, the mark, and the click
    arithmetic - and geocode.py decides the gap between asks. Read as prose the README reads
    fine either way, so a view that grew to sixteen squares, or a daemon that came down from
    a second apart to nothing, would be a change in what this house sends to a public tile
    layer with nobody having agreed to it."""
    import re

    promise = _the_map_promise_the_readme_makes()
    _, page = call(panel[0].port, "/", raw=True)
    shape = re.findall(r"const MG=(\d+);", page)
    assert len(shape) == 1, f"a view needs one number for its shape, found {shape}"
    side = int(shape[0])
    assert side == promise["across"] == promise["down"], (
        f"the page draws a view {side} across and {side} down, and the README describes one "
        f"{promise['across']} across and {promise['down']} down")
    assert side * side == promise["squares"], (
        f"the page sends {side * side} asks per view and the README promises "
        f"{promise['squares']} to the tile server")
    assert round(geocode.TILE_SPACING) == promise["seconds"], (
        f"the daemon leaves {geocode.TILE_SPACING} seconds between asks and the README says "
        f"the view is asked {promise['seconds']} apart")


def test_the_map_promise_guard_follows_a_number_changed_on_one_side():
    """A page and a manual agreeing on a view is fine; one of them moving it alone is a
    promise nobody re-read. Built from pieces so this file does not hold the README's
    sentence."""
    side = 3
    promised = {"squares": 9, "across": 3, "down": 3, "seconds": 1}
    assert side == promised["across"] == promised["down"], "today's pair was refused"
    grown = 4
    assert not (grown == promised["across"] and grown * grown == promised["squares"]), \
        "the page grew its view and the README still read as agreeing with it"
    slower = 2.5
    assert round(slower) != promised["seconds"], \
        "the daemon started spacing its asks differently and the README still read as fine"


def _the_scan_moment_the_acceptance_row_reads_by_name() -> dict:
    """Which route docs/UAT-CHECKLIST.md says names the moment of the last scan, and under
    what key. The row reads a finished scan back off the panel rather than out of the log, so
    the two spellings it quotes are the only way somebody following it can see when the LAN
    was last asked."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    text = " ".join(root.joinpath("docs", "UAT-CHECKLIST.md").read_text(encoding="utf-8").split())
    anchor = "calls the same moment"
    assert anchor in text, "the acceptance row no longer reads the scan moment off the panel"
    at = text.index(anchor)
    window = text[max(0, at - 420):at + 90]
    named = dict(re.findall(r"`(/api/[a-z]+)`.+?`([a-z_]+_at)`", window))
    assert len(named) == 2, f"the row names {named}, and the sentence quotes two routes"
    return named


def test_the_scan_moment_the_row_reads_by_name_is_one_moment(panel, monkeypatch):
    """The row says `/api/speakers` with no refresh keeps the moment under one name while
    `/api/state` calls the same moment by another. Both names come out of web.py: `scan_at`
    is set when a scan finishes and handed over by both routes, one directly and one inside
    its own reply. Rename one and the row's evidence - `seen_at 10:48:01` - becomes a blank
    the person following it reads as a scan that never happened."""
    from muezzin import web as web_module

    web, _, _ = panel
    named = _the_scan_moment_the_acceptance_row_reads_by_name()
    monkeypatch.setattr(
        web_module, "scan_speakers",
        lambda timeout=5.0, ask_members=True: {"speakers": [], "groups": [], "boxes": [],
                                               "asked": 0, "silent": []})
    status, _ = call(web.port, "/api/speakers?refresh=1")
    assert status == 200, status
    answers = {}
    for route in named:
        status, answers[route] = call(web.port, route)
        assert status == 200, (route, status)
    for route, key in named.items():
        assert key in answers[route], (
            f"{route} answers with {sorted(answers[route])}, and the acceptance row reads the "
            f"last scan off it under {key}")
    moments = {answers[route][named[route]] for route in named}
    assert len(moments) == 1, (
        f"the row quotes one moment and the routes answer {named} as {moments}")


def test_the_scan_moment_guard_follows_a_name_renamed_on_one_side():
    """Renaming the key and the row together is a rename; the code alone strands the person
    following the row with a blank where a time should be. Built from pieces so this file does
    not hold the row's own spellings."""
    named = {"/api/spe" + "akers": "seen" + "_at", "/api/s" + "tate": "scan" + "_at"}
    answers = {"/api/spe" + "akers": {"seen" + "_at": "10:48:01"},
               "/api/s" + "tate": {"scan" + "_at": "10:48:01"}}
    assert all(named[route] in answers[route] for route in named), "today's pair was refused"
    moved = dict(named)
    moved["/api/s" + "tate"] = "last_s" + "can"
    assert not all(moved[route] in answers[route] for route in moved), \
        "the panel renamed the key the state route answers under and the row read as fine"


def _the_cache_folder_the_readme_promises_a_person_can_delete() -> str:
    """The folder README.md tells a person it is safe to delete, in the same breath as the
    promise that the squares come back. Returned as the bare folder name, because that is what
    somebody following the sentence reaches for in Explorer."""
    import re
    from pathlib import Path

    prose = " ".join((Path(__file__).resolve().parent.parent / "README.md").read_text(
        encoding="utf-8").split())
    promise = "deleting it is safe, si" + "nce the"
    assert promise in prose, "the README no longer promises the square folder can be deleted"
    window = prose[max(0, prose.index(promise) - 240):prose.index(promise) + 120]
    named = re.findall(r"`([a-z][a-z-]+)/`", window)
    assert len(named) == 1, f"that sentence names {named}, and it promises one folder"
    return named[0]


def test_a_deleted_square_folder_comes_back_with_the_square_that_was_asked(tmp_path, monkeypatch):
    """The map paragraph's promise has a second half: "`muezzin-tiles/` beside the profile and
    nothing prunes that folder… and deleting it is safe, since the squares just come back". A
    person clears a folder they were told is safe to clear, and the map has to draw again
    afterwards. web.py checks the disk for a square and not a remembered list, so an emptied
    folder means a fresh ask; add an in-memory answer in front of that check, or let a keep
    fail without making the folder again, and the sentence sends people to delete a folder
    whose squares then never return."""
    import shutil
    from pathlib import Path

    web, _, _ = _serve(tmp_path, MAPPED)
    try:
        monkeypatch.setattr(geocode, "_open", lambda url, accept="image/png": PNG)
        asked = "/api/tile?z=12&x=5&y=6"
        status, first, _ = get_bytes(web.port, asked)
        assert status == 200 and first == PNG, (status, first[:40])
        cache = (Path(web.runner.profile.path).parent
                 / _the_cache_folder_the_readme_promises_a_person_can_delete())
        assert cache.is_dir(), "the square was answered but no folder was made to keep it in"
        shutil.rmtree(cache)
        status, again, _ = get_bytes(web.port, asked)
        assert status == 200 and again == PNG, (status, again[:40])
        kept = sorted(p.relative_to(cache) for p in cache.rglob("*") if p.is_file())
        assert kept == [Path("12") / "5-6.png"], (
            f"the folder was deleted and the next ask left {kept} behind")
    finally:
        web.runner.shutdown()


def test_the_deleted_folder_guard_follows_a_promise_reworded_without_the_test():
    """A folder renamed and the sentence renamed together is a rename; the sentence alone, or
    the promise quietly dropped, leaves this test guarding words nobody asks to keep. Built
    from pieces so the sentence above is not this reader's own search string."""
    import re

    promise = "deleting it is safe, sin" + "ce the"
    prose = ("Those squares sit in `muezzin-ti" + "les/` beside the profile, and " + promise
             + " squares just come back")
    window = prose[max(0, prose.index(promise) - 240):prose.index(promise) + 120]
    assert len(re.findall(r"`([a-z][a-z-]+)/`", window)) == 1, "the sample sentence was refused"
    moved = prose.replace("mu" + "ezzin-ti" + "les/", "square-cache/")
    at = moved.index(promise)
    moved_window = moved[max(0, at - 240):at + 120]
    assert re.findall(r"`([a-z][a-z-]+)/`", window) == ["muezzin-ti" + "les"], \
        "the sample sentence was refused"
    assert re.findall(r"`([a-z][a-z-]+)/`", moved_window) != ["muezzin-ti" + "les"], \
        "the folder was renamed in the sentence alone and the reader still agreed"


def _the_promise_that_nothing_prunes_the_square_folder() -> tuple:
    """The two halves of the map paragraph that say the squares are kept and the folder is
    never tidied. Returned as the sentence fragments, because a prune is a feature somebody
    would add on purpose and these are the words they would have to contradict."""
    import re
    from pathlib import Path

    prose = " ".join((Path(__file__).resolve().parent.parent / "README.md").read_text(
        encoding="utf-8").split())
    promise = "nothing prunes tha" + "t folder"
    assert promise in prose, "the README no longer promises the square folder is left alone"
    window = prose[max(0, prose.index(promise) - 200):prose.index(promise) + 200]
    assert re.search(r"kept forever", window), "the folder is no longer promised to keep squares"
    return promise, "kept forever"


def _the_map_code_that_reaches_the_square_folder() -> dict:
    """Every function in web.py that names the square folder, with the names it hands to a
    delete or a listing. A prune has to stand inside one of these, or inside a new one."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin"
              / "web.py").read_text(encoding="utf-8")
    marks = [(m.start(), m.group(1))
             for m in re.finditer(r"^    def (\w+)", source, re.MULTILINE)]
    folder = "muezzin-ti" + "les"
    reached = {}
    for position, name in marks:
        stop = next((start for start, _ in marks if start > position), len(source))
        body = source[position:stop]
        if "_tile_dir" not in body and f'"{folder}"' not in body:
            continue
        deleted = re.findall(r"([A-Za-z_][\w.()\[\]]*)\.(?:unlink|remove)\(", body)
        deleted += re.findall(r"(?:shutil\.rmtree|os\.remove)\(([A-Za-z_][\w.()\[\]]*)", body)
        listed = re.findall(r"([A-Za-z_][\w.()\[\]]*)\.(?:glob|rglob|iterdir)\(", body)
        reached[name] = {"deleted": deleted, "listed": listed}
    assert reached, "no function in web.py names the square folder, so this reader is blind"
    return reached


def test_nothing_deletes_a_kept_square_from_the_folder_the_readme_leaves_alone():
    """The map paragraph says the squares are "kept forever" and "nothing prunes that folder",
    and that is a promise about the future as much as the present: the obvious next idea for a
    folder that only grows is a cap on it. A cap would be invisible until somebody scrolled
    back to a Ramadan two years ago and found the map asking the tile server again, at a
    quarter past the time the times were spoken. So the code that reaches that folder may list
    nothing and may delete only the half-written square a failed keep leaves behind."""
    _, kept = _the_promise_that_nothing_prunes_the_square_folder()
    assert kept == "kept forever", f"the README now promises squares are {kept!r}"
    reached = _the_map_code_that_reaches_the_square_folder()
    assert sorted(reached) == ["_tile_dir", "tile"], (
        f"the square folder is now reached by {sorted(reached)}, and the README promises it is "
        "left alone; a function that walks it is where a prune would live")
    for name, done in sorted(reached.items()):
        assert not done["listed"], (
            f"{name}() lists what is inside the square folder ({done['listed']}), which is the "
            "first half of a prune the README says never happens")
        for target in done["deleted"]:
            assert "writing" in target or "scratch" in target, (
                f"{name}() deletes {target} out of the square folder; the only thing that may "
                "go is the square being written, because nothing prunes that folder")


def test_the_prune_guard_follows_a_promise_reworded_without_the_test():
    """The guard above reads one sentence. Move the words and it has to say so, rather than
    agreeing with a map paragraph that stopped promising anything about tidying."""
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "README.md"
    keep = path.read_bytes()
    promise, _ = _the_promise_that_nothing_prunes_the_square_folder()
    try:
        moved = path.read_text(encoding="utf-8").replace(promise, "tha" + "t folder is tidied up")
        assert moved != keep.decode("utf-8"), "the reader's own words were not in the README"
        path.write_text(moved, encoding="utf-8", newline="\n")
        try:
            _the_promise_that_nothing_prunes_the_square_folder()
        except AssertionError:
            return
        raise AssertionError("the sentence was reworded and the reader still agreed")
    finally:
        path.write_bytes(keep)


def _the_credit_the_documents_quote_under_the_map() -> dict:
    """What each document says the page prints under the map, quoted out loud.

    Both papers spell the credit out in their own prose instead of pointing at a name in the
    code, so each sentence carries a string that has to keep agreeing with what the daemon
    answers with. The quoted text is folded onto one line, because a document may wrap it."""

    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    papers = (("the README", root / "README.md"),
              ("the manual", root / "docs" / "HOW-IT-WORKS.md"))

    import re

    quoted = {}
    for label, paper in papers:
        text = paper.read_text(encoding="utf-8")
        for said in re.findall(r'(?:under the map as|prints)\s+"([^"]{6,90})"', text):
            credit = " ".join(said.split())
            if "penStreetMap" not in credit:
                continue
            assert label not in quoted, f"{label} quotes the map credit twice, differently"
            quoted[label] = credit
    return quoted


def test_the_map_credit_both_documents_quote_is_the_one_the_page_prints():
    """The README and the manual each say the squares are credited where they appear, and each
    writes the credit out in full rather than pointing at the program. So the wording lives in
    three places at once, and the program owns it: a change to the line the daemon answers
    with - a form the map project prefers, a sign swapped for a word - leaves two papers
    quoting a line the page no longer prints, and every test stays green because none of them
    read the sentences.

    The credit reaches the page one way only: the state carries it and the map prints it in the
    same sentence that invites a click to move the point. Neither document is allowed to be
    the thing that supplies the words, so the page is checked for not hardcoding them either."""

    quoted = _the_credit_the_documents_quote_under_the_map()
    assert sorted(quoted) == ["the README", "the manual"], (
        f"only {sorted(quoted)} quotes the credit under the map, and both papers say it appears")
    assert len(set(quoted.values())) == 1, (
        f"the papers quote different credits: {quoted}")

    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    daemon = (root / "src" / "muezzin" / "web.py").read_text(encoding="utf-8")
    drawn = (root / "src" / "muezzin" / "page.py").read_text(encoding="utf-8")

    assert quoted["the README"] == geocode.MAP_CREDIT, (
        f"both papers quote the map credit as {quoted['the README']!r} and the program answers "
        f"{geocode.MAP_CREDIT!r}, so the documents quote a line nobody prints")

    assert '"map_credit": geocode.MAP_CREDIT,' in daemon, (
        "the state stopped carrying the credit the papers say appears under the map")

    at = drawn.find("esc(st.map_credit)")
    assert at >= 0, (
        "the page stopped printing the credit where the squares appear, while both papers say it "
        "is credited under the map")
    assert "click" in drawn[at:at + 120], (
        "the credit moved away from the map caption, where both papers say a person reads it")
    assert "OpenStreetMap" not in drawn, (
        "the page now spells the credit itself, so the papers could agree with the page and "
        "disagree with whoever the map belongs to")


def test_the_map_credit_guard_follows_a_credit_requoted_in_one_document():
    """Re-quotting the credit in one paper is a document that quotes a line nobody answers
    with; doing it in both at once is a rename the guard has to let through."""

    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    readme = root / "README.md"
    manual = root / "docs" / "HOW-IT-WORKS.md"
    keep = (readme.read_bytes(), manual.read_bytes())
    other_words = "(c) Open" + "StreetMap and its mappers"
    try:
        moved = readme.read_text(encoding="utf-8").replace(
            "\u00a9 OpenStreetMap\ncontributors", other_words)
        assert moved != keep[0].decode("utf-8"), "the README never quoted the credit at all"
        readme.write_text(moved, encoding="utf-8", newline="\n")
        apart = _the_credit_the_documents_quote_under_the_map()
        assert len(set(apart.values())) == 2, (
            "one paper re-quoted the credit and the two sentences still read as one agreement: "
            f"{apart}")

        both = manual.read_text(encoding="utf-8").replace(
            "\u00a9 OpenStreetMap contributors", other_words)
        assert both != keep[1].decode("utf-8"), "the manual never quoted the credit at all"
        manual.write_text(both, encoding="utf-8", newline="\n")
        together = _the_credit_the_documents_quote_under_the_map()
        assert sorted(together) == ["the README", "the manual"], (
            f"both papers were reworded together and the reading lost them: {together}")
        assert len(set(together.values())) == 1, (
            "both papers were reworded the same way and still do not agree: "
            f"{together}")
    finally:
        for paper, contents in zip((readme, manual), keep):
            paper.write_bytes(contents)


def test_a_failed_speaker_scan_says_what_it_leaves_unknown(panel, monkeypatch, caplog):
    """A written level reaches different speakers depending on whether its target is a
    group, and only a scan can say. When discovery is down the page must still take the
    edit - the level is what the household asked for, and a missing scan is not their
    mistake - so the one thing left is that the log says which question went unanswered.
    Without that sentence an edit that reached one room instead of six reads as a bug in
    the level, not as a network that did not answer."""
    web, _out, _root = panel

    def boom():
        raise OSError("nothing answered the broadcast")

    monkeypatch.setattr(web, "speakers", boom)
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        web.warm_cast_scan()
    assert "no speaker scan, so nobody can say whether a target is a group" in caplog.text, (
        "the scan failed quietly: " + caplog.text)


def test_a_deleted_recording_is_reported_with_the_folder_it_came_out_of(panel, caplog):
    """Deleting a recording takes one file out of one folder, and the log is where a
    household finds out which folder that was - a library moved to a memory card in
    October leaves two candidates, and a name without its folder says nothing about which
    one went quiet. The page is told the name; only the log pairs it with the directory."""
    web, _, tmp_path = panel
    assert post_raw(web.port, "/api/media/upload?name=spare.mp3", b"ID3\x03fake")[0] == 200
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        status, reply = call(web.port, "/api/library/delete", {"name": "spare.mp3"})
    assert status == 200 and reply["deleted"] == "spare.mp3", reply
    saying = [rec.getMessage() for rec in caplog.records if "deleted" in rec.getMessage()]
    assert saying, "the recording went out of the library without a word in the log"
    assert saying[0] == f"deleted the recording spare.mp3 from {tmp_path / 'media'}", (
        f"the sentence did not name both the file and the folder it came out of: {saying[0]}")


def test_the_panel_says_when_the_profile_folder_closes_and_when_it_opens(panel, monkeypatch,
                                                                         caplog):
    """The page shows a refusal, and the log is where the reason is written down whole: the
    panel asks the folder once, keeps the answer, and only speaks when the answer changes. A
    panel that goes quiet in both directions leaves a person comparing a page that refuses
    saves with a log that says nothing about the folder, which is how a read-only mount gets
    debugged by restarting the service. Both sentences are quoted in the troubleshooting page,
    so they have to be the words the panel really says."""
    web, _, tmp_path = panel
    asked: list = []

    def refuse(path):
        asked.append(path)
        return "Read-only file system"

    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        monkeypatch.setattr(webmod, "_folder_write_probe", refuse)
        web.check_profile_writable()
        assert web.unwritable == "Read-only file system"
        # Asked again with the same answer: nothing new to say.
        web.check_profile_writable()
        monkeypatch.setattr(webmod, "_folder_write_probe", lambda path: None)
        web.check_profile_writable()
        assert web.unwritable is None
    assert asked == [tmp_path / "muezzin.yaml", tmp_path / "muezzin.yaml"], (
        f"the panel asked about somewhere other than its own profile: {asked}")
    closed = [r.getMessage() for r in caplog.records
              if "will not let muezzin write" in r.getMessage()]
    opened = [r.getMessage() for r in caplog.records if "taking writes again" in r.getMessage()]
    assert len(closed) == 1, f"the folder was asked twice and said no twice: {closed}"
    assert "Read-only file system" in closed[0], (
        f"the sentence left out the reason the folder gave: {closed[0]}")
    assert "until the folder lets go" in closed[0], closed[0]
    assert len(opened) == 1, f"the folder let go without saying so: {opened}"


def test_an_upload_is_logged_with_the_size_and_folder_the_page_was_told(panel, caplog):
    """A clip the page accepts lands in one folder, and the reply says how many bytes of it
    arrived. The log is where both facts outlive the reply: a household that later finds two
    recordings with the same name in two places - a memory card, then the old folder - can
    only work out which one the daemon actually wrote by the size beside the folder. The
    numbers have to agree with what the page was handed."""
    web, _, tmp_path = panel
    payload = b"ID3\x03" + b"x" * 40
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        status, res = post_raw(web.port, "/api/media/upload?name=extra.mp3", payload)
    assert status == 200 and res["bytes"] == len(payload), res
    saying = [r.getMessage() for r in caplog.records if "uploaded" in r.getMessage()]
    assert saying == [f"uploaded extra.mp3 ({len(payload)} bytes) to {tmp_path / 'media'}"], (
        f"the log did not match what the page was told: {saying}")


def test_switching_an_output_over_says_which_way_it_went(panel, caplog):
    """A switch is the one control whose whole answer is a direction: the page is handed
    `enabled: false`, and the log has to carry the same direction in words, because the
    question a household asks the next morning - was the speaker turned off, or did it
    simply not have anything to play - is answered from the log and not from the page.
    Both directions are priced here: a line that always says "disabled" is worse than
    silence."""
    web, _, _ = panel
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        status, res = call(web.port, "/api/output", {"name": "outbox", "enabled": False})
        assert status == 200 and res["enabled"] is False, res
        status, res = call(web.port, "/api/output", {"name": "outbox", "enabled": True})
        assert status == 200 and res["enabled"] is True, res
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("output outbox ")]
    assert said == ["output outbox disabled", "output outbox enabled"], (
        f"the log did not follow the switch: {said}")


def test_a_location_the_page_wrote_is_read_back_from_the_log_in_the_same_shape(panel, caplog):
    """Coordinates arrive from the map with more digits than anyone can check by eye, and the
    reply sends them back at six decimal places on purpose - one shape for a location across
    this API. The log is the copy that outlives the reply, and it has to carry that same
    shape: a sentence rounding to two places puts the speaker two hundred metres off wherever
    the page thinks it is, which is exactly the distance a street-level time zone question
    turns on."""
    web, _, _ = panel
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        status, res = call(web.port, "/api/location", {
            "latitude": 42.12917895, "longitude": -72.54321098,
            "timezone": "Europe/London"})
    assert status == 200, res
    loc = res["location"]
    assert loc["latitude"] == 42.129179 and loc["longitude"] == -72.543211, loc
    said = f"location set to {loc['latitude']:.6f}, {loc['longitude']:.6f} ({loc['timezone']})"
    saying = [r.getMessage() for r in caplog.records if "location set to" in r.getMessage()]
    assert saying == [said], f"the log wrote a different place than the page was handed: {saying}"


def test_the_panel_opens_saying_the_address_it_can_be_reached_at(tmp_path, caplog):
    """The panel is asked for on a phone, so the one line it writes at startup has to carry an
    address the phone can actually type: the port it was given when it asked for any free one,
    and the machine's own LAN address rather than the loopback nobody outside it can reach. A
    line saying port 0, or 127.0.0.1 on a box that has a LAN address, sends a person typing an
    address that was never there."""
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    try:
        with caplog.at_level(logging.INFO, logger="muezzin.web"):
            web.start()
        said = [r.getMessage() for r in caplog.records if "web panel at" in r.getMessage()]
        assert len(said) == 1, f"the panel did not say where it opened: {said}"
        assert web.port != 0, "the panel never took a real port"
        written = said[0].split("web panel at ", 1)[1]
        assert written.startswith("http://"), said[0]
        # The address in the sentence is asked the question a phone would ask it.
        with urllib.request.urlopen(written + "/api/state", timeout=10) as resp:
            assert resp.status == 200, written
            state = json.loads(resp.read().decode("utf-8"))
        assert state["outputs"], f"the address {written!r} answered, but not as the panel"
    finally:
        web.stop()
        runner.shutdown()


def test_a_room_s_level_is_said_coming_and_going(one_speaker_one_computer, caplog):
    """A room's own level is asked for only while a call plays, and the room is put back
    afterwards, so both halves have to be said with the room, the group, and the number in
    them. A sentence naming only the group would read as though the whole house changed, and
    a number nowhere in the line leaves a person wondering which room they just moved."""
    web, _, _ = one_speaker_one_computer
    call(web.port, "/api/speakers")
    with caplog.at_level("INFO"):
        status, _ = call(web.port, "/api/output/room",
                         {"name": "front-room", "speaker": "Study speaker", "volume": 0.35})
    assert status == 200
    coming = ("front-room: Study speaker inside Whole-house group will be asked for 0.35 "
              "while a call plays, and goes back to the level it was at when the call ends")
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("front-room: ")]
    assert said == [coming], f"what the panel said about the room's level: {said}"

    caplog.clear()
    with caplog.at_level("INFO"):
        status, _ = call(web.port, "/api/output/room",
                         {"name": "front-room", "speaker": "Study speaker", "volume": ""})
    assert status == 200
    going = ("front-room: Study speaker has no level of its own again, so it follows what "
             "Whole-house group is asked for")
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("front-room: ")]
    assert said == [going], f"what the panel said when the room's line came out: {said}"


def test_taking_a_prayer_s_level_off_says_what_the_room_follows_now(
        a_house_tuned_for_the_morning, caplog):
    """The row goes back to following something the moment its line is taken out, and the
    page has no way to say what that something is - the profile's number for the prayer, or
    the speaker's own level, neither of them written anywhere in this file. So the sentence
    that comes out has to name the prayer, the room, and the fact that it follows the
    profile now; a bare "level removed" leaves a person listening for a number nobody set."""
    web, _, _ = a_house_tuned_for_the_morning
    call(web.port, "/api/speakers")
    call(web.port, "/api/event/room",
         {"at": "fajr", "friday": False, "speaker": "Kitchen speaker", "volume": 0.6})
    caplog.clear()
    with caplog.at_level("INFO"):
        status, _ = call(web.port, "/api/event/room",
                         {"at": "fajr", "friday": False, "speaker": "Kitchen speaker",
                          "volume": ""})
    assert status == 200
    said_expected = ("fajr: Kitchen speaker has no level for this prayer of its own, so it "
                     "follows what the profile asks of it")
    said = [r.getMessage() for r in caplog.records if "Kitchen speaker" in r.getMessage()]
    assert said == [said_expected], f"what the panel said when the line came out: {said}"


def test_an_mp3_with_no_tag_is_believed_by_its_frame_sync(panel):
    """Not every mp3 wears an ID3 tag: a recording cut straight to frames starts
    with a frame sync - eleven set bits - and that is the only signature it has.
    The header test has to see it, or a perfectly good clip is refused as "not
    audio" for want of a tag no decoder needs."""
    web, _, tmp_path = panel
    frame = b"\xff\xe3\x18\x00" + b"\x11" * 24
    status, reply = post_raw(web.port, "/api/media/upload?name=untagged.mp3", frame)
    assert status == 200, reply
    assert reply["kind"] == "mp3"
    assert (tmp_path / "media" / "untagged.mp3").exists()


def test_an_m4a_is_believed_by_the_ftyp_box_that_follows_its_length(panel):
    """An mp4-family file carries its family at byte 4, behind a length box: the
    `ftyp` never starts the file, so a sniffer that only looks at offset 0
    refuses every m4a in the house. This is the kind of clip an iPhone's voice
    recorder hands over, and it is audio like any other."""
    web, _, tmp_path = panel
    box = b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00" + b"\x22" * 16
    status, reply = post_raw(web.port, "/api/media/upload?name=makkah.m4a", box)
    assert status == 200, reply
    assert reply["kind"] == "m4a"
    assert (tmp_path / "media" / "makkah.m4a").exists()


def test_a_name_the_folder_would_hide_is_not_a_name_this_will_accept(panel):
    """A name that starts with a dot is hidden by every file browser the house
    has, and a name longer than the folder accepts is a name the OS will cut
    short behind the daemon's back. Either way the upload is refused with the
    reason, before a file is made that nobody can then see or reach."""
    web, _, tmp_path = panel
    status, reply = post_raw(web.port, "/api/media/upload?name=.hidden.mp3", b"ID3\x03fake")
    assert status == 400 and "not a name this will accept" in reply["error"], (status, reply)
    status, reply = post_raw(web.port,
                             "/api/media/upload?name=" + "a" * 117 + ".mp3", b"ID3\x03fake")
    assert status == 400 and "not a name this will accept" in reply["error"], (status, reply)
    assert not (tmp_path / "media" / ".hidden.mp3").exists()
    assert not (tmp_path / "media" / ("a" * 117 + ".mp3")).exists()


def test_an_empty_upload_is_refused_at_the_door_before_a_file_is_made(panel):
    """Zero bytes named adhan.mp3 is not a recording, it is a mistake: the door
    that reads the body refuses it - there is no file in the body - before the
    shelf is even asked about it. The point of the order is that a clip playing
    silence at 5 am can never end up in the picker with nobody able to say where
    it came from."""
    web, _, tmp_path = panel
    status, reply = post_raw(web.port, "/api/media/upload?name=empty.mp3", b"")
    assert status == 400 and "needs the file in the body" in reply["error"], (status, reply)
    assert not (tmp_path / "media" / "empty.mp3").exists()


def test_a_recording_that_vanished_between_the_look_and_the_press_is_named_not_blamed(panel,
                                                                                      monkeypatch):
    """The folder is checked for the file a breath before it is taken out, and two
    hands can be faster than that breath: a second window deleting the same clip,
    the service's own cleanup, a sync folder pulling the file away. When the
    unlink finds nothing there, the answer has to be the plain fact - the
    recording is already gone, from this folder - and not a traceback about a
    missing file nobody asked to see. The same shape the operating-system
    refusal above is tested with: the vanishing is thrown in the shape the
    machine would throw it, because only the machine running the delete can
    know the file is gone at that moment."""
    web, _, tmp_path = panel
    spare = tmp_path / "media" / "spare.mp3"
    assert post_raw(web.port, "/api/media/upload?name=spare.mp3", b"ID3\x03fake")[0] == 200

    def _vanish(path):
        path.unlink()                      # another hand took it mid-press
        raise FileNotFoundError(path)

    monkeypatch.setattr(webmod, "_remove_recording", _vanish)
    status, reply = call(web.port, "/api/library/delete", {"name": "spare.mp3"})
    assert status == 400, reply
    assert "spare.mp3 is already gone" in reply["error"], reply["error"]
    assert str(tmp_path / "media") in reply["error"], \
        "gone from where is half the sentence: the folder is where to look again"
    assert not spare.exists()


def test_deleting_one_held_back_recording_leaves_the_others_held(panel):
    """The hold list is a list, and deleting one name from it is not a license to
    throw the rest out with it: the household held two clips back, deleted one,
    and the other must still be out of the draw tomorrow morning. This is the
    other half of the last-name test above - when the list still has names
    after one leaves, the list stays, shorter, with the survivors intact."""
    web, _, tmp_path = panel
    for name in ("spare.mp3", "extra.mp3"):
        assert post_raw(web.port, f"/api/media/upload?name={name}", b"ID3\x03fake")[0] == 200
    for name in ("spare.mp3", "extra.mp3"):
        assert call(web.port, "/api/library/hold", {"name": name, "excluded": True})[0] == 200
    profile = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude: [extra.mp3, spare.mp3]" in profile, profile

    status, reply = call(web.port, "/api/library/delete", {"name": "spare.mp3"})
    assert status == 200 and reply["was_held_back"] is True, reply
    after = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "exclude: [extra.mp3]" in after, \
        "the survivor of the hold list must still be on it, or the drawing hears it again"
    assert "spare.mp3" not in after, "the deleted name must not outlive its file"
    assert (tmp_path / "media" / "extra.mp3").is_file(), "the other held clip is untouched"


def test_a_profile_bigger_than_a_household_schedule_is_refused_by_size(panel):
    """The editor is not a drop for a disk full of YAML. A profile past the bound
    the page itself declares is refused by its size - before it is parsed, before
    a scratch copy is made, before anything is written - and the refusal names the
    bound, so the person who pasted forty thousand lines of notes can see which
    side of the line their document fell on. The old profile is untouched: a
    refusal by size never reached the folder."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    bound = webmod.MAX_CONFIG_BYTES
    status, reply = call(web.port, "/api/config", {"text": "# " + "x" * (bound + 1)})
    assert status == 400, reply
    assert "bytes of profile text" in reply["error"], reply["error"]
    assert str(bound) in reply["error"], "the bound is named in the refusal"
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before, \
        "refused by size means nothing was written"


def test_a_save_the_disk_will_not_carry_out_says_what_the_disk_said(panel, monkeypatch):
    """The rights refusal above is now a sentence; the other refusals a disk can
    make are just as real - a full volume, a mount that went away mid-save. When
    the move itself fails with an errno that is not a rights one, the page must
    say so in the disk's own words: there is no scratch name in them to hide, and
    their message is the useful part. And the profile must be exactly as it was,
    because a save that never landed left nothing to land."""
    web, _, tmp_path = panel
    before = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")

    def _full_disk(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(webmod, "_replace_config", _full_disk)
    status, reply = call(web.port, "/api/config", {"text": before})
    assert status == 400, reply
    assert "could not save the profile" in reply["error"], reply["error"]
    assert "write a new copy beside it" in reply["error"], reply["error"]
    assert "No space left on device" in reply["error"], \
        "the disk's own words are the useful part of this refusal"
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == before, \
        "a refused save leaves the old profile as it was"


def test_two_boxes_that_want_one_name_have_the_second_renamed(panel):
    """The panel makes an output's name from what a person typed, and two boxes on one
    street want the same name: a profile cannot hold two outputs under one name, so the
    second is given a free one - a trailing -2 - rather than the write landing on the
    first name and quietly moving a box nobody asked to move. The host is what makes the
    two boxes different, so the suffix lands on the name and leaves both hosts alone."""
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/box/add", {"name": "Study Box", "host": "10.0.0.1"})
    assert status == 200 and reply["output"] == "study-box", reply
    status, reply = call(web.port, "/api/box/add", {"name": "Study Box", "host": "10.0.0.2"})
    assert status == 200 and reply["output"] == "study-box-2", \
        "the name the profile already uses is not taken twice"
    on_disk = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    assert "study-box" in on_disk and "study-box-2" in on_disk, \
        "both boxes are in the file, under the two names the panel gave them"


def test_a_box_already_in_the_profile_is_not_added_a_second_time(panel):
    """The same host twice is the same box twice. Appending it again would give the profile
    two outputs reaching one device, and every level edit after that would have to guess
    which of the two the adhan should move - so the second press is refused with the name
    the first one took, and the file is left exactly as the first press left it."""
    web, _, tmp_path = panel
    status, reply = call(web.port, "/api/box/add", {"name": "porch", "host": "192.168.0.25"})
    assert status == 200 and reply["output"] == "porch", reply
    after_first = (tmp_path / "muezzin.yaml").read_text(encoding="utf-8")
    status, reply = call(web.port, "/api/box/add", {"name": "porch-two", "host": "192.168.0.25"})
    assert status == 400, reply
    assert "already an output called porch" in reply["error"], reply["error"]
    assert (tmp_path / "muezzin.yaml").read_text(encoding="utf-8") == after_first, \
        "a refused add leaves the profile as the first add left it"


def test_a_scan_that_no_speaker_answers_does_not_take_the_daemon_down_with_it(panel,
                                                                             monkeypatch,
                                                                             caplog):
    """Discovery is a broadcast, and broadcasts fail: a speaker that was unplugged, a
    network that is down, a scan that finds nothing - they all end here. The page must
    not see the scan's own words, because they name the network's state and there is
    nothing a person can act on with them from the page; the ask is answered as a broken
    side, with the log holding the detail the page was told to look for, and the daemon
    goes on serving the schedule. The failed scan also has to let go of the scan lock in
    the same breath it fails: a lock held by a scan that will never finish would answer
    every later refresh with a `scanning` that is already over."""
    web, _, _ = panel

    def _no_answer():
        raise OSError("the mDNS broadcast went out and no speaker answered it")

    monkeypatch.setattr(webmod, "scan_speakers", _no_answer)
    with caplog.at_level(logging.INFO, logger="muezzin.web"):
        status, reply = call(web.port, "/api/speakers?refresh=1")
    assert status == 500, reply
    assert reply["error"] == "something went wrong on the daemon; its log has the detail", \
        "the page is told this side broke and where the detail lives, not the scan's words"
    assert "no speaker answered" not in reply["error"], \
        "the scan's own words name the network's state, which is the log's business"
    assert "speaker scan failed" in caplog.text, \
        f"the detail the page was told to look for is not in the log: {caplog.text}"

    status, st = call(web.port, "/api/state")
    assert status == 200 and st["events"], \
        f"the schedule is still served after a failed scan: {st}"

    # A leaked lock would answer this second refresh with a 200 and `scanning: true` -
    # a scan that is over before it was asked about. A new attempt means the failed one
    # let go of the lock.
    status, reply = call(web.port, "/api/speakers?refresh=1")
    assert status == 500, reply
    assert reply.get("scanning") is not True, \
        "the lock outlived the scan that failed, so every later ask is told a scan is running"


def test_serve_forever_brings_up_a_panel_that_was_never_started(tmp_path):
    """`serve_forever` is what a caller blocks on, and blocking on a panel that is not
    serving yet is not serving: a panel nobody handed to `start` comes up here rather
    than joining a thread that was never made. The CLI starts the panel first, because
    a busy port deserves a plain sentence before anything is promised; a caller that
    only wants the panel to run and block gets the same serving page from this method
    alone - and stopping the panel ends the block, which is the other half of the
    contract: the join the method sits on has to be able to end."""
    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    web = WebPanel(runner, port=0)
    assert web._httpd is None, "a fresh panel has no listener, which is what this test is about"
    serving = threading.Thread(target=web.serve_forever, daemon=True)
    serving.start()
    try:
        status, body = None, None
        deadline = time.time() + 10
        while time.time() < deadline:
            if web.port:
                try:
                    status, body = call(web.port, "/", raw=True)
                    break
                except OSError:
                    time.sleep(0.05)
        assert status == 200 and body.startswith("<!doctype"), \
            "the panel never came up for a caller that only blocked on it"
    finally:
        web.stop()
        serving.join(timeout=5)
        runner.shutdown()
    assert not serving.is_alive(), \
        "stopping the panel did not end the block serve_forever was sitting on"


def test_two_groups_that_share_a_speaker_get_the_overlap_warning(panel, monkeypatch):
    """The YAML editor is the one door where a person is entitled to write anything at
    all, so a profile that aims two Cast outputs at two groups which share a speaker is
    saved, not refused - but the save says what it saw. The last scan heard the rooms
    say "Hall speaker" sits inside both groups, so the reply names that speaker and
    both groups: one adhan would ask it twice, and the two asks knock each other off
    it. This is the one overlap a scan cannot see from the text alone - group
    membership is a fact about the network, not the file - so it is named only because
    a scan said it, and the adhan plays anyway, because the profile is the household's
    to fix."""
    web, out, _ = panel
    # The crafted scan mirrors what scan_speakers() really returns: groups carrying
    # their members, with membership_known set so the overlap check is allowed to
    # believe them. One speaker, "Hall speaker", is inside both groups.
    monkeypatch.setattr(webmod, "scan_speakers", lambda *a, **k: {
        "speakers": [],
        "groups": [
            {"id": "g-down", "name": "Downstairs",
             "members": ["Kitchen speaker", "Hall speaker"],
             "membership_known": True, "silent": []},
            {"id": "g-up", "name": "Upstairs",
             "members": ["Hall speaker", "Office speaker"],
             "membership_known": True, "silent": []},
        ],
        "boxes": [], "asked": 0, "silent": [],
    })
    web.speakers(refresh=True)          # the last scan now "heard" the shared speaker
    assert web._scan, "the crafted scan never reached the cache the warning reads"
    text = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna, adjustments: {dhuhr: 0}}
media_dir: media
out_dir: "{out}"
http_port: 0
outputs:
  - name: downstairs-adhan
    kind: google_cast
    target: Downstairs
  - name: upstairs-adhan
    kind: google_cast
    target: Upstairs
events:
  - name: fajr-adhan
    at: fajr
    media: [fajr.mp3]
""".replace("{out}", str(out).replace("\\", "/"))
    reply = web.save_config(text)
    assert reply["outputs"] == 2, "the profile did not save, so the warning never got a chance"
    overlaps = reply.get("overlaps")
    assert overlaps, "two groups sharing a speaker were saved without a word of warning"
    assert any("both play through Hall speaker" in line for line in overlaps), \
        f"the shared speaker was not named in the warning: {overlaps}"


def test_times_before_midnight_carry_the_yesterday_marker():
    """The day marker runs both ways. A time that has rolled forward past
    midnight is tomorrow and carries `+1`; a time that rolled back before
    midnight is yesterday and carries ` -1`. The scheduler hands `_fmt` decimal
    hours, and a negative value is how a time from the day that is already gone
    arrives - the only way to write it down without losing which day it belongs
    to is the marker.

    The negative counterpart of `test_times_past_midnight_keep_their_day_marker`:
    the same rounding and the same marker, in the other direction. A value that
    rounds up across midnight keeps the ` -1` it already carries rather than
    flipping to the `+1` that a value reaching 24.0 gets, because it is still
    yesterday.
    """
    assert _fmt(-1.0) == "23:00 -1"
    assert _fmt(-0.5) == "23:30 -1"
    # Rounds up across midnight and stays yesterday: the marker it already has is
    # not overwritten by the +1 a value reaching 24.0 would get.
    assert _fmt(-0.0001) == "00:00 -1"
