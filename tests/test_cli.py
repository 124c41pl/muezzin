"""Command-line behaviour: a table a person can read, and a mistake they can act
on rather than a stack trace."""
from __future__ import annotations

import errno
import signal
import socket
from pathlib import Path

import pytest

from muezzin import backends, cli, net, scheduler, web
from muezzin.cli import STARTER, _fmt, main, panel_address, starter_warnings
from muezzin.config import load_profile


def test_a_time_that_rounds_up_carries_its_day_marker():
    """Times are deliberately not wrapped into one day, and the table marks that
    with +1. 23.9999 rounds to a whole hour, so it lands in tomorrow - and the
    marker has to follow the clock over, or the row says today at midnight."""
    assert _fmt(None) == "  --  "
    assert _fmt(5.0) == "05:00"
    assert _fmt(5.9999) == "06:00"
    assert _fmt(23.9999) == "00:00+1"
    assert _fmt(24.9999) == "01:00+1"
    assert _fmt(-0.0001) == "00:00-1"


def test_a_profile_that_is_not_readable_yaml_says_so(tmp_path, capsys):
    path = tmp_path / "muezzin.yaml"
    path.write_text("location: {latitude: 40.7, longitude: -74.0\n", encoding="utf-8")
    assert main(["times", "-c", str(path)]) == 2
    err = capsys.readouterr().err
    assert "not readable YAML" in err
    assert "Traceback" not in err, "a half-written file should not print a stack trace"


def test_a_config_option_pointed_at_a_directory_says_so(tmp_path, capsys):
    assert main(["times", "-c", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert err.strip() and "Traceback" not in err, "the user needs a sentence, not a trace"


def test_a_missing_profile_tells_the_user_to_start_one(tmp_path, capsys):
    assert main(["times", "-c", str(tmp_path / "nope.yaml")]) == 2
    assert "muezzin init" in capsys.readouterr().err


def test_the_starter_names_no_speaker_the_reader_does_not_own(tmp_path, capsys):
    """The example profile shows four kinds of output because it is
    documentation. The file handed to a new user must name none of them: an
    output pointed at somebody else's speaker fails at every prayer, and the
    person who installed us five minutes ago has not seen a device list yet."""
    path = tmp_path / "muezzin.yaml"
    assert main(["init", "-c", str(path)]) == 0
    profile = load_profile(path)
    assert profile.outputs == [], "a starter may not name a device"
    assert len(profile.events) >= 5, "and it should still describe the five prayers"
    live = [ln for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]
    assert not [ln for ln in live if "target:" in ln], "a live target is a stranger's speaker"
    assert not [ln for ln in live if "media:" in ln or "random:" in ln], \
        "and the file does not claim to have something to play either"
    out = capsys.readouterr().out
    assert (path.parent / "media").is_dir()
    assert "no speakers are configured" in out
    assert "nothing is assigned to play yet" in out, \
        "a first install has to be told, at the moment it happens, that the schedule " \
        "it was handed has no sound in it"


def test_the_starter_can_name_a_media_folder_that_is_not_next_to_it(tmp_path, capsys):
    """The starter's `media_dir: media` is relative to the profile, which is right
    for a folder you move around and wrong for a container, where the audio is
    mounted at a fixed path outside the config volume. Without a way to name the
    mount, every pulled image ships a profile whose library is an empty directory,
    and the person who copied four recordings into ./media is shown a list with
    nothing in it and no error anywhere to explain it."""
    path = tmp_path / "config" / "muezzin.yaml"
    media = tmp_path / "sounds"
    assert main(["init", "-c", str(path), "--media-dir", str(media)]) == 0
    assert media.is_dir(), "init makes the folder it just promised"
    assert load_profile(path).media_dir == media.resolve(), "and the profile means the same folder"
    text = path.read_text(encoding="utf-8")
    assert "media_dir: media\n" not in text, "the relative default is gone, not shadowed"
    assert "# drop your adhan recordings in here" in text, "the comment that says what it is for stays"
    assert str(media) in capsys.readouterr().out, "the message names the folder it made"


def test_the_starter_says_out_loud_what_is_still_missing(tmp_path):
    """The three mistakes a starter makes easy all produce no error at all: a city
    nobody chose, a schedule with nowhere to play, and a schedule with nothing to
    play. The last one is why the starter names no recording: an appointment pointing
    at a file that is not in the folder is indistinguishable, at 5 am, from a
    speaker that simply did not answer."""
    path = tmp_path / "muezzin.yaml"
    main(["init", "-c", str(path)])
    notes = starter_warnings(load_profile(path))
    assert any("New York" in n for n in notes), notes
    assert any("no speakers" in n for n in notes), notes
    assert any("nothing is assigned to play" in n for n in notes), notes

    text = path.read_text(encoding="utf-8")
    text = text.replace("latitude: 40.7128", "latitude: 25.7123")
    text = text.replace("longitude: -74.006", "longitude: 51.0753")
    text = text.replace("timezone: America/New_York", "timezone: Asia/Tehran")
    # uncomment the shape as written, then take out the one field this kind of
    # output does not use: a commented example that cannot be uncommented as it
    # stands is a commented example that teaches nothing
    text = text.replace("  # - name: house-group", "  - name: house-group")
    text = text.replace("  #   kind: google_cast", "    kind: pc_speakers")
    text = text.replace("\n  #   target: Whole-house group", "")
    text = text.replace("  #   volume: 0.5", "    volume: 0.5")
    # and give one prayer something to play, which is the third thing a starter
    # leaves undone and the third note above is about
    text = text.replace("  - name: fajr-adhan\n    at: fajr",
                        "  - name: fajr-adhan\n    at: fajr\n    random: 1")
    path.write_text(text, encoding="utf-8")
    set_up = load_profile(path)
    assert [o.name for o in set_up.outputs] == ["house-group"], "the shape uncomments cleanly"
    assert starter_warnings(set_up) == [], "a set-up profile gets lectured to nobody"


def test_a_starter_names_no_recording_it_did_not_put_there(tmp_path):
    """`muezzin init` makes an empty media_dir, so a starter whose five adhans said
    `media: [fajr.mp3]` was five appointments that fired on time into silence, on a
    machine where every part of the setup was correct. Unassigned is the honest
    starting state: the schedule exists, nothing pretends to be playing, and the log,
    the page and `times` all say the same thing about what is missing."""
    path = tmp_path / "muezzin.yaml"
    main(["init", "-c", str(path)])
    profile = load_profile(path)
    assert len(profile.events) == 5, "the five adhans are still written out"
    assert all(not ev.media and not ev.random for ev in profile.events), \
        "no event points at a recording this install did not put in the folder"
    assert profile.nothing_assigned()
    # the shape to copy is in the comments, so the state is a beginning and not a dead end
    text = path.read_text(encoding="utf-8")
    assert "media: [name.mp3]" in text and "random: 1" in text, \
        "the starter shows how to leave the state it starts in"
    # and a profile that did assign something stops saying so
    assigned_path = tmp_path / "assigned.yaml"
    assigned_path.write_text(STARTER.replace("  - name: fajr-adhan\n    at: fajr",
                                             "  - name: fajr-adhan\n    at: fajr\n"
                                             "    media: [fajr.mp3]"),
                             encoding="utf-8")
    assigned = load_profile(assigned_path)
    assert not [n for n in starter_warnings(assigned) if "nothing is assigned" in n], \
        "one named recording is enough to stop the note"


def test_the_starter_notes_reach_somebody_who_only_ran_the_table(tmp_path, capsys):
    """`times` is the first command a nervous user types, so the notes belong in
    its output - while the table on stdout stays a table that can be piped."""
    path = tmp_path / "muezzin.yaml"
    main(["init", "-c", str(path)])
    assert main(["times", "-c", str(path)]) == 0
    captured = capsys.readouterr()
    assert "New York" in captured.err and "no speakers" in captured.err
    assert "fajr" in captured.out
    assert "note:" not in captured.out, "the notes are not part of the table"


def test_the_table_shows_the_minutes_the_clocks_will_actually_show(tmp_path, capsys):
    """Santiago springs forward at midnight, so the midnight belonging to 2026-09-05
    falls inside an hour that no clock there showed. The row prints the reading that
    morning really had, which is the same moment the page and the daemon point at."""
    path = tmp_path / "muezzin.yaml"
    text = STARTER.replace("latitude: 40.7128", "latitude: -33.45")
    text = text.replace("longitude: -74.006", "longitude: -70.66")
    text = text.replace("timezone: America/New_York", "timezone: America/Santiago")
    path.write_text(text, encoding="utf-8")
    assert main(["times", "-c", str(path), "-d", "2026-09-05"]) == 0
    rows = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("2026-09-05")]
    assert rows, "no row for the date that was asked for"
    assert "01:41+1" in rows[0], f"the table printed {rows[0]!r}, which is not a clock reading"


def test_a_profile_that_changed_one_number_is_not_lectured(tmp_path):
    """The location note fires on the starter's exact placeholder triple, not on
    New York. A household that typed its own latitude - even in New York, and
    even leaving the timezone alone - has already told us what it needs."""
    path = tmp_path / "muezzin.yaml"
    path.write_text(STARTER.replace("latitude: 40.7128", "latitude: 40.7306"),
                    encoding="utf-8")
    notes = starter_warnings(load_profile(path))
    assert not [n for n in notes if "New York" in n], notes
    assert any("no speakers" in n for n in notes)


def test_both_starters_name_the_height_line_without_setting_it():
    """Elevation is the one line under `location` that moves a time by minutes rather
    than seconds - about six of them at the height Tehran sits at - and nothing in the
    program asks for it: the page's Where card has no box, and a lookup answers with a
    position rather than a height. So the only place a person learns the line exists is
    the profile they started from. It is commented out in both, because a height
    inherited from a sample is a wrong height quietly written into somebody's day."""

    root = Path(__file__).resolve().parents[1]
    example = (root / "config" / "example.yaml").read_text(encoding="utf-8")
    for text, where in ((STARTER, "the starter `muezzin init` writes"),
                        (example, "config/example.yaml")):
        assert "# elevation_m" in text, f"{where} never mentions the height line"
        assert "\nelevation_m" not in text, f"{where} sets a height nobody chose"


def test_the_docs_quote_times_the_example_profile_still_prints(capsys):
    """HOW-IT-WORKS reports what it watched a build answer, and the pair it quotes -
    `fajr 05:38 … isha 18:17` for 2027-01-01 - is the shipped example profile's answer,
    because that file is what the command in that section is run against. The profile is
    the thing people copy and edit, so a number moved there leaves the report describing
    a day nobody can reproduce, and the reader's own first command contradicts the page
    that documents it. The doc's sentence is a measurement, so this re-measures: same
    file, same date, and the two quoted clock times have to be the two printed ones."""
    import re

    root = Path(__file__).resolve().parents[1]
    doc = (root / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    quote = re.search(r"answers\s*`fajr (\d\d:\d\d)[^\n]*?isha (\d\d:\d\d)`\s*for "
                      r"(\d{4}-\d{2}-\d{2})", doc)
    assert quote, (
        "HOW-IT-WORKS no longer quotes the example profile's fajr and isha for a date, and "
        "this check is what keeps that quoted pair equal to what the file prints; if the "
        "sentence genuinely changed shape, re-point this pattern at it")
    day, fajr, isha = quote.group(3), quote.group(1), quote.group(2)
    assert main(["times", "-c", str(root / "config" / "example.yaml"), "--date", day]) == 0
    rows = [line.split() for line in capsys.readouterr().out.splitlines()
            if line.split()[:1] == [day]]
    assert rows, f"muezzin times printed no row for {day} from config/example.yaml"
    # the printed table is date, fajr, sunrise, dhuhr, asr, maghrib, isha, ...
    assert rows[0][1] == fajr, (
        f"HOW-IT-WORKS quotes fajr {fajr} for {day} and config/example.yaml prints "
        f"{rows[0][1]}: the section reports a run, and the run it reports no longer happens")
    assert rows[0][6] == isha, (
        f"HOW-IT-WORKS quotes isha {isha} for {day} and config/example.yaml prints "
        f"{rows[0][6]}: the section reports a run, and the run it reports no longer happens")


def test_a_starter_with_everything_switched_off_says_so(tmp_path):
    """Disabling every output is a thing the page lets you do, and the schedule
    then goes quiet with no other clue why."""
    path = tmp_path / "muezzin.yaml"
    path.write_text(STARTER.replace("  # - name: house-group", "  - name: pc")
                    .replace("  #   kind: google_cast", "    kind: pc_speakers")
                    .replace("  #   target: Whole-house group", "    enabled: false")
                    .replace("  #   volume: 0.5", ""), encoding="utf-8")
    notes = starter_warnings(load_profile(path))
    assert any("disabled" in n for n in notes), notes


SPEAKERS = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna}
media_dir: media
outputs:
  - name: study
    kind: google_cast
    target: Study speaker
  - name: porch
    kind: google_cast
    target: Porch speaker
    lead_seconds: 0
events:
  - name: fajr-adhan
    at: fajr
    media: [fajr.mp3]
"""


def test_next_says_the_sound_starts_a_few_seconds_early(tmp_path, capsys):
    """`next` is the command people trust, so it promises the same number the
    daemon keeps: the time stays the computed one, and the note says the recording
    reaches a speaker that has to be found on the network a little before it —
    twelve seconds for a Cast speaker, now that a group's rooms are asked for their
    levels as part of the same hand-off. A speaker told `lead_seconds: 0` gets no
    note, because it starts on the minute."""
    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS, encoding="utf-8")
    assert main(["next", "-c", str(path)]) == 0
    rows = [ln for ln in capsys.readouterr().out.splitlines() if "fajr-adhan" in ln]
    assert len(rows) >= 2, rows
    assert "(played 12 s early)" in rows[0], rows[0]
    assert "-> study, porch" in rows[0], "the slowest of the two is what gets paid for"
    quiet = SPEAKERS.replace("  - name: study\n    kind: google_cast\n    target: Study speaker\n", "")
    path.write_text(quiet, encoding="utf-8")
    assert main(["next", "-c", str(path)]) == 0
    line = next(ln for ln in capsys.readouterr().out.splitlines() if "fajr-adhan" in ln)
    assert "early" not in line, line


def test_next_says_which_rows_draw_from_the_library(tmp_path, capsys):
    """A row that draws from the media folder cannot name its recordings, because the
    drawing does not happen until the event fires. An empty bracket would read as a
    broken event, so `next` says how many it will draw - and names the recordings an
    event promises outright when it does both at once."""
    path = tmp_path / "muezzin.yaml"
    both = SPEAKERS.replace("    media: [fajr.mp3]", "    media: [fajr.mp3]\n    random: 3")
    path.write_text(both, encoding="utf-8")
    assert main(["next", "-c", str(path)]) == 0
    line = next(ln for ln in capsys.readouterr().out.splitlines() if "fajr-adhan" in ln)
    assert "[fajr.mp3 + 3 at random]" in line, line
    path.write_text(SPEAKERS.replace("    media: [fajr.mp3]", "    random: 2"),
                    encoding="utf-8")
    assert main(["next", "-c", str(path)]) == 0
    line = next(ln for ln in capsys.readouterr().out.splitlines() if "fajr-adhan" in ln)
    assert "[2 at random]" in line, line


def test_the_log_line_names_an_address_a_phone_can_reach():
    """The interface this process can see is the container's own, so the address the
    media server found inside a container is usually 127.0.0.1 - and the one line in
    the log whose whole job is "open this" then points a phone at a page that is not
    there. A real address gets the line on its own; a loopback one carries the
    correction and the port to use instead."""
    on_a_lan = panel_address("192.168.0.9", 8020, False)
    assert on_a_lan == "http://192.168.0.9:8020", "nothing to explain about a usable address"
    inside = panel_address("127.0.0.1", 8020, True)
    assert inside.startswith("http://127.0.0.1:8020 (read-only)"), inside
    second = inside.split("\n", 1)[1]
    assert "8020" in second and "your network" in second, "the port to dial from elsewhere"
    assert "container" in second, second


# ---- ports from the environment ---------------------------------------------
#
# The reason these exist is the second container. An image arrives with its
# arguments already written, so a person who already has muezzin on 8020 and wants
# a second one on the same machine has one knob left: the environment. What the
# tests below pin down is which of the two ways to say a port wins, and what a
# wrong one costs - because both answers are invisible until somebody's page is on
# a port they never chose.

def _starter(tmp_path):
    path = tmp_path / "muezzin.yaml"
    assert main(["init", "-c", str(path)]) == 0
    return path


def test_the_environment_moves_the_page_when_the_flag_names_no_number(tmp_path, monkeypatch):
    """`--web` bare means "the page runs, you pick the port", and the container's
    default command says exactly that. So MUEZZIN_WEB_PORT is the whole change
    needed to run a second daemon beside the first."""
    path = _starter(tmp_path)
    seen = {}
    monkeypatch.setattr(cli, "cmd_daemon", lambda *a, **k: seen.update(web=a[1]) or 0)
    monkeypatch.setenv("MUEZZIN_WEB_PORT", "8080")
    assert main(["daemon", "-c", str(path), "--web"]) == 0
    assert seen["web"] == 8080, "the container could not move off a port its neighbour has"


def test_a_port_said_out_loud_on_the_command_line_beats_the_environment(tmp_path, monkeypatch):
    """The other way round would be a compose file whose own `command:` is quietly
    overruled by a variable inherited from a shell profile or a CI runner."""
    path = _starter(tmp_path)
    seen = {}
    monkeypatch.setattr(cli, "cmd_daemon", lambda *a, **k: seen.update(web=a[1]) or 0)
    monkeypatch.setenv("MUEZZIN_WEB_PORT", "8080")
    assert main(["daemon", "-c", str(path), "--web", "9000"]) == 0
    assert seen["web"] == 9000, "an argument the person typed lost to a variable they did not"


def test_the_environment_names_a_port_but_never_opens_the_page(tmp_path, monkeypatch):
    """A variable chooses a number; the flag decides whether there is a page at all.
    The page has no login, so a variable set somewhere upstream must not be able to
    start one inside a container that was asked only to play."""
    path = _starter(tmp_path)
    seen = {}
    monkeypatch.setattr(cli, "cmd_daemon", lambda *a, **k: seen.update(web=a[1]) or 0)
    monkeypatch.setenv("MUEZZIN_WEB_PORT", "8080")
    assert main(["daemon", "-c", str(path)]) == 0
    assert seen["web"] is None, "an unauthenticated page appeared out of an environment variable"


def test_zero_in_the_variable_means_a_free_port_not_the_default(tmp_path, monkeypatch):
    """0 is an answer, not an absence, and it is the answer for whoever would rather
    not keep a port ledger for the two daemons on one machine. A parser that tested
    the variable for truthiness would quietly answer 8020 instead."""
    path = _starter(tmp_path)
    seen = {}
    monkeypatch.setattr(cli, "cmd_daemon", lambda *a, **k: seen.update(web=a[1]) or 0)
    monkeypatch.setattr(cli, "cmd_web", lambda *a, **k: seen.update(port=a[1]) or 0)
    monkeypatch.setenv("MUEZZIN_WEB_PORT", "0")
    assert main(["daemon", "-c", str(path), "--web"]) == 0
    assert seen["web"] == 0, "the variable said take a free port; the parser said 8020"
    assert main(["web", "-c", str(path)]) == 0
    assert seen["port"] == 0


def test_the_page_only_command_takes_its_port_from_the_environment(tmp_path, monkeypatch):
    """`muezzin web` carries a default rather than a flag, so the variable has to be
    read where that default is built."""
    path = _starter(tmp_path)
    seen = {}
    monkeypatch.setattr(cli, "cmd_web", lambda *a, **k: seen.update(port=a[1]) or 0)
    monkeypatch.setenv("MUEZZIN_WEB_PORT", "8080")
    assert main(["web", "-c", str(path)]) == 0
    assert seen["port"] == 8080


def test_two_boxes_on_one_machine_each_get_their_own_port(tmp_path, monkeypatch):
    """Boxes announce the port they answer on, so a moved port is not a lost
    speaker: discovery finds it either way. What has to differ is the port, and the
    name, and both are per-container choices."""
    seen = {}
    monkeypatch.setattr(cli, "cmd_box", lambda *a, **k: seen.update(port=a[1]) or 0)
    monkeypatch.delenv("MUEZZIN_BOX_PORT", raising=False)
    assert main(["box", "--name", "attic-box"]) == 0
    assert seen["port"] == 8090, "the ordinary default, so nothing changes for one box"
    monkeypatch.setenv("MUEZZIN_BOX_PORT", "8123")
    assert main(["box", "--name", "hall-box"]) == 0
    assert seen["port"] == 8123


def test_a_port_that_is_not_a_port_names_the_variable_it_came_out_of(tmp_path, capsys, monkeypatch):
    """Found at the socket this mistake is an OSError about an address family, with
    nothing in it naming what was typed; the value came from a box on a keyboard
    somewhere, so the message has to say so."""
    path = _starter(tmp_path)
    for wrong in ("eighty", "70000", "80.5"):
        monkeypatch.setenv("MUEZZIN_WEB_PORT", wrong)
        assert main(["times", "-c", str(path)]) == 2, wrong
        err = capsys.readouterr().err
        assert "MUEZZIN_WEB_PORT" in err and wrong in err, err
        assert "Traceback" not in err, err


# ---- the port somebody else already has ---------------------------------------

def _fake_clash(code: int) -> OSError:
    exc = OSError(f"a clash, as the operating system would report it (errno {code})")
    exc.errno = code
    return exc


@pytest.mark.parametrize("code", [errno.EADDRINUSE, errno.EACCES])
def test_a_port_this_machine_cannot_use_names_the_knob_that_moves_it(capsys, code):
    """"[Errno 98] Address already in use" is a true sentence that tells a person
    running a second muezzin nothing they can act on: this program has two ports,
    and neither of them is named in the operating system's message."""
    assert cli._port_busy(_fake_clash(code), "the control panel", 8020,
                          "MUEZZIN_WEB_PORT", "`--port <port>`") == 2
    err = capsys.readouterr().err
    assert "the control panel could not start on port 8020" in err, err
    assert "MUEZZIN_WEB_PORT" in err and "--port" in err, "the two places to say another port"
    assert "0" in err, "and the answer for whoever does not want a port ledger"
    if code == errno.EACCES:
        assert "1024" in err, "a privileged port needs a different sentence than a taken one"


def test_a_startup_error_that_is_not_a_port_clash_keeps_its_traceback():
    """A media folder that went missing is an OSError too, and dressing it up as a
    port problem would send a person to change a port that was never the trouble."""
    missing = FileNotFoundError(2, "No such file or directory")
    with pytest.raises(FileNotFoundError):
        cli._port_busy(missing, "the media server", 8010, "MUEZZIN_HTTP_PORT", "`http_port:`")


def test_the_second_container_on_a_machine_is_told_what_it_clashed_into(tmp_path, capsys,
                                                                       monkeypatch):
    """The real thing: hold a port, then ask muezzin's own servers for it.

    Checked through the panel rather than the scheduler because `daemon` would
    otherwise sit in run_forever. A platform whose sockets let the second bind
    through anyway has a different problem to solve, and the test above is what
    pins the wording, so this one says so out loud instead of failing.
    """
    held = socket.socket()
    held.bind(("0.0.0.0", 0))
    held.listen(1)
    port = held.getsockname()[1]
    try:
        probe = net.LANServer(("0.0.0.0", port), lambda *a: None)
    except OSError:
        probe = None
    else:
        probe.server_close()
        pytest.skip("this platform let a second server bind a listening port")
    finally:
        held.close()

    held = socket.socket()
    held.bind(("0.0.0.0", port))
    held.listen(1)
    path = _starter(tmp_path)
    monkeypatch.setenv("MUEZZIN_HTTP_PORT", "0")       # so the clash is the page's
    monkeypatch.setattr(web.WebPanel, "serve_forever", lambda self: None)
    try:
        assert main(["web", "-c", str(path), "--port", str(port)]) == 2
    finally:
        held.close()
    err = capsys.readouterr().err
    assert "control panel" in err and "MUEZZIN_WEB_PORT" in err, err
    assert "Traceback" not in err, "two containers on one machine is a normal day, not a crash"


def test_sigterm_raises_the_stop_ctrl_c_is_already_on():
    """Measured on the published ghcr.io/124c41pl/muezzin:0.1.6 image on
    2026-12-03: `docker stop -t 30` took 30.34 s and the container came back
    exited (137), which is the SIGKILL Docker sends when nothing stopped in time,
    and `docker kill --signal=TERM` left a fresh container running with nothing new
    in its log while `--signal=INT` ended the same container with exit code 0. The
    entrypoint execs - its bytes in the image match the repo's copy - and
    /proc/1/comm inside the container reads `muezzin`, so the daemon is PID 1, and
    PID 1 is the one process that is not handed the default action for a signal it
    has no handler for. Nothing in src/muezzin named SIGTERM at all that day, so
    every `docker stop`, `docker compose down` and container restart waited the
    default ten seconds and then cut the adhan off mid-play with no sentence in the
    log to say why. The fix joins the path Ctrl-C already takes, so this asks that
    the handler raise what that path catches."""
    before = signal.getsignal(signal.SIGTERM)
    try:
        cli.stop_on_sigterm()
        handler = signal.getsignal(signal.SIGTERM)
        assert handler is not before, "the long run has to put its own stop in place"
        assert callable(handler)
        with pytest.raises(KeyboardInterrupt):
            handler(signal.SIGTERM, None)
    finally:
        signal.signal(signal.SIGTERM, before)


def test_both_long_runs_put_the_stop_before_the_loop_they_mean_to_leave(tmp_path, monkeypatch,
                                                                       capsys):
    """A handler installed after the loop has started is one nobody reaches, and
    one installed before the ports are bound has nothing yet to let go of. So both
    long runs - the daemon, and the page on its own - ask for the stop directly
    before the loop they are meant to be stopped out of. Neither run is reached by a
    real SIGTERM in a test on Windows, where the signal is not sent, so what is
    checked here is that each run asks once, with a handler that stops the way
    Ctrl-C does, and that the run still gets to the end of itself after that."""
    path = _starter(tmp_path)
    seen = []
    real_signal = signal.signal          # the finally has to put the handler back
    monkeypatch.setattr(signal, "signal", lambda signum, handler: seen.append((signum, handler)))
    monkeypatch.setattr(scheduler.Runner, "run_forever", lambda self: None)
    monkeypatch.setattr(web.WebPanel, "serve_forever", lambda self: None)
    monkeypatch.setenv("MUEZZIN_HTTP_PORT", "0")       # the household daemon has 8010
    try:
        assert main(["daemon", "-c", str(path), "--web", "0"]) == 0
        assert main(["web", "-c", str(path), "--port", "0"]) == 0
    finally:
        real_signal(signal.SIGTERM, signal.SIG_DFL)
    term = [handler for signum, handler in seen if signum == signal.SIGTERM]
    assert len(term) == 2, f"the daemon and the page each ask once, saw {len(term)}"
    for handler in term:
        with pytest.raises(KeyboardInterrupt):
            handler(signal.SIGTERM, None)
    assert "control panel:" in capsys.readouterr().out, "the daemon still says where its page is"


NUMBER = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
WORDS = "|".join(sorted(NUMBER, key=len, reverse=True))
SPANS = {"week": 7, "month": 30}


def _flag_default(command: str, flag: str) -> int:
    """The default the subparser names in cli.py carry, read off the parser's own block
    rather than from a number written in this file."""
    import re

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "cli.py").read_text(
        encoding="utf-8")
    for block in re.split(r'sub\.add_parser\("', source):
        if not block.startswith(f'{command}"'):
            continue
        hit = re.search(rf'add_argument\("--{flag}", type=int, default=(\d+)\)', block)
        assert hit, f'{command} no longer carries --{flag} in the shape this test can read'
        return int(hit.group(1))
    raise AssertionError(f"cli.py no longer builds a {command} subparser this test can find")


def test_the_days_the_readme_describes_are_the_days_the_flags_default():
    """The README's `next` paragraph prices the window a person gets for free - "That
    window is two days" - and then does the arithmetic for `times` out loud: "`--days 3`
    prints that day and the two that follow it". Both figures are argparse defaults and a
    loop bound in cli.py, and nothing in the suite connected the two sentences to the
    code they describe. A default changed on its own leaves the paragraph explaining a
    window nobody is handed.

    Each number is read from its own source: the defaults come off the parser blocks in
    cli.py, and the arithmetic has to close - the flag value the sentence names is one
    day plus the days it says follow it."""
    import re

    window = _flag_default("next", "days")
    single = _flag_default("times", "days")
    assert window >= 1 and single >= 1, f"the parser now defaults to {window}, {single}"

    flat = " ".join((Path(__file__).resolve().parent.parent / "README.md").read_text(
        encoding="utf-8").split())
    said = re.search(rf"That window is ({WORDS}) days", flat)
    assert said, ("the README no longer prices the window at all: "
                  + flat[flat.find("That window"):][:80])
    assert NUMBER[said.group(1)] == window, (
        f"the README says the window is {said.group(1)} days and `muezzin next` defaults "
        f"to {window}: the paragraph describes a span the command does not hand over")

    arith = re.search(rf"--days (\d+)[`']? prints that day and the ({WORDS}) that follow", flat)
    assert arith, "the README no longer does the times arithmetic in words"
    named, following = int(arith.group(1)), NUMBER[arith.group(2)]
    assert named == following + 1, (
        f"the sentence names --days {named} and {following} days after the first one: the "
        "count a person types and the span they are promised disagree")
    assert named != single, (
        f"--days {named} is described as the example while `times` already defaults to "
        f"{single}, so the illustration is no longer a change")

    widens = re.search(r"--days (\d+)[`']? widens it to the (week|month|" + WORDS + ")", flat)
    assert widens, "the README no longer names the widened span"
    assert int(widens.group(1)) == SPANS[widens.group(2)], (
        f"--days {widens.group(1)} is called the {widens.group(2)}: the widened span "
        "and the word for it part company")


def test_the_days_guard_moves_with_the_default():
    """The pairing is not a rule that `next` asks for two days: the fixtures show the
    sentence moving with the number. Built from pieces so this file cannot match its own
    patterns."""
    import re

    window = "That window is " + "three" + " days"
    follow = "--days " + "4" + " prints that day and the " + "three" + " that follow"
    assert re.search(rf"That window is ({WORDS}) days", window).group(1) == "three"
    hit = re.search(rf"--days (\d+) prints that day and the ({WORDS}) that follow", follow)
    assert int(hit.group(1)) == NUMBER[hit.group(2)] + 1, (
        "a default widened in the code and the paragraph together would not read as one "
        "sentence to this test")


def _ports_the_parser_stands_on():
    """The two ports the command line falls back to when nothing else names one, read out
    of cli.py: the page's `--web` bare value and `--port` default, and the box's `--port`."""
    import re

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "cli.py").read_text(
        encoding="utf-8")
    figures = {}
    for name, pattern in (("web bare", r'const=(\d+) if web_env is None'),
                          ("web default", r'default=(\d+) if web_env is None'),
                          ("box default", r'default=(\d+) if box_env is None')):
        hit = re.search(pattern, source)
        assert hit, (f"cli.py no longer falls back to a port in the shape this test "
                     f"reads: {name}")
        figures[name] = int(hit.group(1))
    return figures


def test_the_page_port_the_documents_dial_is_the_port_the_page_stands_on():
    """The README tells a person what to type into a phone's browser in four places - the
    diagram's `http://this-host:8020`, "the page on :8020", "serves one page on port 8020",
    and the address to open from a phone - and the parser's own help repeats the number back
    ("8020, or MUEZZIN_WEB_PORT when that is set"). Every one of them is a copy of a figure
    in cli.py, and a default moved in code alone would leave a document sending people to a
    port nothing answers on, with the sentence beside it still reading fine.

    The image's `EXPOSE` pair is pinned to the same defaults elsewhere, and so is the
    Start-menu entry the installer writes: `Filename: "http://127.0.0.1:8020/"` is the one
    address in the repository somebody clicks instead of typing, and it is checked here too.
    Numbers that are deliberately not the default - the compose examples dialling
    8021, or `--web 8080` for a second container - are not touched: they name a choice the
    reader is making, not the port the program falls back to."""
    import re

    figures = _ports_the_parser_stands_on()
    page = figures["web default"]
    assert figures["web bare"] == page, (
        f"`--web` with no number means {figures['web bare']} while `web` answers on "
        f"{page} by default: the two ways of starting the page part company")

    help_text = (Path(__file__).resolve().parent.parent / "src" / "muezzin"
                 / "cli.py").read_text(encoding="utf-8")
    said = re.findall(r"(\d{4}), or MUEZZIN_WEB_PORT", help_text)
    assert said and set(said) == {str(page)}, (
        f"the help text names {said} as the fallback page port and the parser falls back to "
        f"{page}")
    boxes = re.findall(r"(\d{4}), or MUEZZIN_BOX_PORT", help_text)
    assert boxes and set(boxes) == {str(figures["box default"])}, (
        f"the box help names {boxes} and the parser falls back to {figures['box default']}")

    flat = " ".join((Path(__file__).resolve().parent.parent / "README.md").read_text(
        encoding="utf-8").split())
    anchors = [r"the page on :(\d+)", r"serves one page on port (\d+)",
               r"http://this-host:(\d+)", r"http://<the machine's LAN address>:(\d+)",
               r"http://<the machine's address on your network>:(\d+)"]
    dialled = []
    for anchor in anchors:
        hit = re.findall(anchor, flat)
        assert hit, f"the README no longer says what to dial: {anchor}"
        dialled += [int(number) for number in hit]
    assert set(dialled) == {page}, (
        f"the README sends a reader to {sorted(set(dialled))} and the page stands on "
        f"{page}: the address in the document is one nothing is listening on")

    # The installer's Start-menu entry dials the same number, and it is the one address in
    # the repository that a person clicks instead of typing: a default moved in the parser
    # leaves the shortcut opening a page nothing answers on, with the setup page beside it
    # still describing the panel as installed.
    setup = (Path(__file__).resolve().parent.parent / "packaging" / "windows-service"
             / "muezzin-setup.iss").read_text(encoding="utf-8-sig")
    clicked = [int(number) for number in
               re.findall(r'"http://127\.0\.0\.1:(\d+)/"', setup)]
    assert clicked, "the setup no longer puts a page address in the Start menu"
    assert set(clicked) == {page}, (
        f"the installer's shortcut opens 127.0.0.1:{sorted(set(clicked))} and the page "
        f"answers on {page}: the icon is a shortcut to a port nothing is listening on")


def test_the_page_port_guard_follows_a_moved_port():
    """Nothing here insists the page runs on 8020. A port moved in the parser and dialled
    the same way in the document reads as one sentence to this test. Built from pieces so
    this file cannot match its own patterns."""
    import re

    moved = "with the page on :" + "8123"
    assert re.findall(r"the page on :(\d+)", moved) == ["8123"]
    assert set(map(int, re.findall(r"the page on :(\d+)", moved))) == {8123}, (
        "a document dialling the moved port was refused")
    behind = "with the page on :" + "8020"
    assert set(map(int, re.findall(r"the page on :(\d+)", behind))) != {8123}, \
        "the old address still read as current after the port moved"
    shortcut = 'Filename: "http://127.0.0.1:' + "8123" + '/"'
    assert set(map(int, re.findall(r'"http://127\.0\.0\.1:(\d+)/"', shortcut))) == {8123}, (
        "the shortcut dialling the moved port was refused")
    stale = 'Filename: "http://127.0.0.1:' + "8020" + '/"'
    assert set(map(int, re.findall(r'"http://127\.0\.0\.1:(\d+)/"', stale))) != {8123}, \
        "an icon left dialling the old port still read as current after the port moved"


def test_the_port_a_box_answers_on_is_the_port_the_daemon_dials():
    """A speaker on another machine is one number spoken in four places: the box program's
    own default, the parser's fallback for `box --port`, and two copies inside the daemon of
    "assume this port when the output's `port:` is empty" - one on the way to play a file,
    one on the way to stop one. Nothing read them back against each other, so a default
    moved on one side leaves the box listening on one port while the daemon POSTs to another:
    the ad says the speaker is there, every adhan fails, and the error names a connection
    nobody can see the reason for.

    A device entry that names its own port outranks all of this and is tested elsewhere;
    what is pinned here is the fallback the three pieces share when it does not."""
    import inspect
    import re

    from muezzin import box as box_module

    SRC = Path(__file__).resolve().parent.parent / "src" / "muezzin"
    answers = inspect.signature(box_module.Box.__init__).parameters["port"].default

    listening = (SRC / "box.py").read_text(encoding="utf-8")
    declared = re.findall(r"def __init__\(self, name: str, port: int = (\d+)", listening)
    assert declared == [str(answers)], (
        f"box.py's signature no longer spells its own default port: {declared}")

    dialling = re.findall(r"self\.cfg\.port or (\d+)",
                          (SRC / "backends.py").read_text(encoding="utf-8"))
    assert len(dialling) >= 2, (
        f"only {len(dialling)} of the daemon's two places that assume a box port still "
        "assume in a shape this test can read: the other half is now unpinned")
    assert set(dialling) == {str(answers)}, (
        f"the daemon dials {sorted(set(dialling))} when a device names no port, and a box "
        f"answers on {answers}: one of the two is dialling a speaker nobody is listening on")

    assert _ports_the_parser_stands_on()["box default"] == answers, (
        f"`box --port` falls back to {_ports_the_parser_stands_on()['box default']} and the "
        f"box itself stands on {answers}")


def test_the_box_port_guard_follows_a_moved_port():
    """The guard does not hold 8090 in place. A port moved in the box, the parser and both
    daemon call sites reads as one number to it. Built from pieces so this file cannot match
    its own patterns."""
    import re

    moved = "self.cfg.port or " + "8123"
    assert re.findall(r"self\.cfg\.port or (\d+)", moved + "\n" + moved) == ["8123", "8123"]
    assert set(re.findall(r"self\.cfg\.port or (\d+)", moved)) == {"8123"}, (
        "a box port carried through every copy was refused")
    behind = "self.cfg.port or " + "8090"
    assert set(re.findall(r"self\.cfg\.port or (\d+)", behind)) != {"8123"}, (
        "a daemon still dialling the old port read as moved")


def test_the_times_header_says_hanafi_of_the_ratio_the_file_means(tmp_path, capsys, monkeypatch):
    """Four places tell a person which asr a profile is using: the header of `muezzin
    times`, the line the daemon logs at start, the panel's state, and the reply to a method
    change. config.py turns the word `hanafi` in the file into calc.ASR_SHADOW_HANAFI, and
    those four doors decide the word by comparing the profile against that same constant.
    Each of them used to compare against the number 2.0 spelled out instead, so a ratio
    moved in one place left three doors calling a Hanafi profile standard, the page
    disagreeing with the file it just read. So move the ratio once and every door follows."""
    import re

    from muezzin import calc

    monkeypatch.setattr(calc, "ASR_SHADOW_HANAFI", 7.5)
    root = Path(__file__).resolve().parents[1]
    example = (root / "config" / "example.yaml").read_text(encoding="utf-8")
    text = re.sub(r"(?m)^( *asr_shadow:\s*)\w+", r"\g<1>hanafi", example, count=1)
    assert text != example, "config/example.yaml no longer carries an asr_shadow line"
    path = tmp_path / "muezzin.yaml"
    path.write_text(text, encoding="utf-8")
    assert main(["times", "-c", str(path), "--date", "2027-01-01"]) == 0
    printed = capsys.readouterr().out
    assert "asr=hanafi" in printed, (
        "the file says hanafi, the ratio the parser answers with is 7.5, and the header of "
        "the table still calls it standard: the door spelled the old number instead of "
        "asking the constant that file is read through")


def test_the_asr_word_guard_follows_a_moved_shadow_ratio():
    """The guard above does not hold 2.0 in place. A ratio moved once, with every door that
    prints the word reading it from the same constant, reads as one number to it. Built from
    pieces so this file cannot match its own patterns."""
    import re

    moved = 'asr = "hanafi" if profile.asr_shadow == ' + "7.5" + ' else "standard"'
    assert set(re.findall(r"asr_shadow == ([\d.]+)", moved + "\n" + moved)) == {"7.5"}, (
        "an asr label carried through every door was refused")
    behind = 'asr = "hanafi" if profile.asr_shadow == ' + "2.0" + ' else "standard"'
    assert set(re.findall(r"asr_shadow == ([\d.]+)", behind)) != {"7.5"}, (
        "a door still spelling the old ratio read as moved")


def _what_the_starter_has(starter: str):
    """(location lines, commented output lines, event entries) counted off the starter text."""

    def under(name: str):
        lines = starter.splitlines()
        start = next((i for i, ln in enumerate(lines) if ln.rstrip() == f"{name}:"), None)
        assert start is not None, f"the starter has no `{name}:` block to count"
        body = []
        for line in lines[start + 1:]:
            if line.strip() and not line[:1].isspace() and not line.lstrip().startswith("-"):
                break
            body.append(line)
        return body

    location = [ln for ln in under("location") if ln.strip() and not ln.lstrip().startswith("#")]
    commented = []
    for line in under("outputs"):
        if not line.strip():
            break          # the commented entry is one block; the prose after it is another
        if line.lstrip().startswith("#"):
            commented.append(line)
    events = [ln for ln in under("events") if ln.lstrip().startswith("- name:")]
    return len(location), len(commented), len(events)


def test_the_starter_counts_what_a_person_would_count_in_it():
    """`muezzin init` hands this text over, and three of its sentences count the text:
    cli.py:89 says "the three lines under `location`", :116 tells a reader to delete the
    `# ` marks on "the four lines below" before naming a speaker by hand, and :128-130 says
    none of "these five" name a recording and that naming files would "hand over five
    appointments". Measured against the same string today: three location lines, four
    commented output lines, five events.

    Those counts are the part that goes stale on its own. Add a commented `lead_seconds`
    line to the sample output and the sentence still tells a person to delete four marks, so
    the fifth line stays commented out and the entry they wrote is refused for a `# ` they
    were never told about; add a sixth prayer and the sentence explaining why nothing is
    named still points at five. Nothing reads those words, so neither drift was a failing
    test. Each spelled count is compared with the block it counts, and a sentence that stops
    existing counts as drift too."""

    import re

    words = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
    location, commented, events = _what_the_starter_has(STARTER)

    said = re.search(r"The (\w+) lines under `location`", STARTER)
    assert said, "the starter no longer counts the lines under `location`"
    assert words[said.group(1)] == location, (
        f"the starter says {said.group(1)} lines under `location`, and it has {location}")

    said = re.search(r"the (\w+) lines below", STARTER)
    assert said, "the starter no longer counts the commented lines it tells a reader to keep"
    assert words[said.group(1)] == commented, (
        f"the starter tells a person to delete the `# ` marks on {said.group(1)} lines, and "
        f"{commented} are commented out under `outputs`")

    spelled = [a or b for a, b in
               re.findall(r"None of these (\w+) name a recording|hands over (\w+) appointments",
                          STARTER)]
    assert spelled, "the starter no longer counts its own appointments"
    assert all(words[word] == events for word in spelled), (
        f"the starter says {' and '.join(spelled)} appointments while `events` lists {events}")


def test_the_starter_count_guard_moves_with_a_prayer_added():
    """Pairing, not a frozen five: a sixth appointment with the sentence left at five reads
    wrong, and the same appointment with the sentence carried to six is one change. Built
    from pieces so this file cannot match its own patterns."""

    import re

    words = {"five": 5, "six": 6}

    def agrees(counted: int) -> bool:
        sentence = "None of the" + "se " + counted + " name a recording"
        found = re.search(r"None of these (\w+) name a recording", sentence)
        return bool(found) and words[found.group(1)] == 6

    assert not agrees("five"), (
        "a sixth appointment with the sentence still saying five read as counted")
    assert agrees("six"), (
        "the same appointment, with the sentence carried along, has to read as one change")


def _the_exit_codes_the_setup_notes_promise(text: str):
    """(first init, init again, daemon on a missing file) as the setup notes spell them."""

    import re

    first = re.search(r"exit (\d+) writing the profile and the `media` folder", text)
    again = re.search(r"exit (\d+) the\s+second time", text)
    missing = re.search(r"does\s+not exist>` exits (\d+)", text)
    assert first and again and missing, (
        "the setup notes no longer spell the three exit codes in a shape this test can read")
    return int(first.group(1)), int(again.group(1)), int(missing.group(1))


def test_the_setup_notes_promise_the_exit_codes_init_and_daemon_really_return(tmp_path):
    """packaging/windows-service/README.md:86-89 is the argument for why the wizard runs
    `muezzin init` for itself before registering the service: "`muezzin init -c <path>` ...
    exit 0 writing the profile and the `media` folder, exit 1 the second time rather than
    rewriting it. And `muezzin daemon -c <a file that does not exist>` exits 2." The last one
    is the whole reason for the order: pointed at nothing the daemon leaves at once, and
    WinSW reads "leaves at once" as a crash and restarts it forever.

    The three numbers are the part that can drift alone. `init` already existed as a refusal
    that printed a line and fell through with 0, and a code that started reporting a missing
    profile as 1 instead of 2 would still leave the wizard's own check looking like success:
    the service registers, WinSW restart-storms, and the note that explains the ordering now
    describes a program nobody runs. Nothing compared the sentence with the exit status, so
    neither drift was a failing test. So the three promised codes are read out of the note
    and compared with what the commands return, including the `media` folder the first one
    promises to create."""


    root = Path(__file__).resolve().parent.parent
    note = (root / "packaging" / "windows-service" / "README.md").read_text(encoding="utf-8")
    wrote, refused, missing = _the_exit_codes_the_setup_notes_promise(note)

    path = tmp_path / "muezzin.yaml"
    assert main(["init", "-c", str(path), "--media-dir", str(tmp_path / "media")]) == wrote, (
        f"the setup notes say a first `init` leaves {wrote}, and it left something else")
    assert path.exists() and (tmp_path / "media").is_dir(), (
        "the note promises exit 0 comes with a profile and the `media` folder, and one is "
        "missing")
    assert main(["init", "-c", str(path), "--media-dir", str(tmp_path / "media")]) == refused, (
        f"the note says a second `init` refuses with {refused}, so the wizard can run it over "
        "an existing install; it answered differently, and the wizard's check is now reading "
        "a code it was not written for")

    assert main(["daemon", "-c", str(tmp_path / "nope.yaml")]) == missing, (
        f"the note says a daemon pointed at a file that does not exist exits {missing}, and "
        "that number is why the wizard runs init before registering the service")


def test_the_promised_exit_code_guard_follows_a_refusal_that_moved():
    """Pairing, not a frozen 1: a refusal code moved in the note, with the program answering
    the same way, reads as one change to this test; a note left behind reads as drift. Built
    from pieces so this file cannot match its own patterns."""

    shape = ("exit " + "0" + " writing the profile and the `media` folder, exit " + "2"
             + " the\nsecond time rather than rewriting it. And `muezzin daemon -c <a file "
             "that does\n not exist>` exits " + "2")
    assert _the_exit_codes_the_setup_notes_promise(shape) == (0, 2, 2), (
        "a note and a refusal both moved to 2 read as a mismatch")
    behind = ("exit " + "0" + " writing the profile and the `media` folder, exit " + "1"
              + " the\nsecond time rather than rewriting it. And `muezzin daemon -c <a file "
              "that does\n not exist>` exits " + "2")
    assert _the_exit_codes_the_setup_notes_promise(behind) != (0, 2, 2), (
        "a note still promising 1 while the refusal answers 2 read as agreeing")


def _the_header_the_devices_command_prints() -> list:
    """The column labels `muezzin devices` writes above its rows - one header per table the
    command can print, speakers then boxes - read out of cli.py."""
    import re

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "cli.py").read_text(
        encoding="utf-8")
    lines = [row for row in source.splitlines()
             if re.match(r"""\s*print\(f"\{'[a-z /]+':<\d+\}""", row)]
    assert lines, "cli.py no longer prints a column header built from padded labels"
    headers = []
    for line in lines:
        labels = re.findall(r"""\{'([^']*)':<""", line)
        tail = re.search(r"""\} ([a-z /]+)"\)\s*$""", line)
        assert tail, f"the header line ends somewhere this reader cannot follow: {line.strip()}"
        headers.append(labels + [tail.group(1)])
    return headers


def _the_header_the_page_shows() -> list:
    """The same labels as docs/HOW-IT-WORKS.md shows them, in the block that is what the
    command printed rather than what a person types, and which no bash-fence guard reads.
    Only blocks that carry an address:port row are tables; inside one, a header is a line of
    three or more lowercase-word fields, which is what separates it from the rows."""
    import re

    text = (Path(__file__).resolve().parent.parent / "docs" / "HOW-IT-WORKS.md").read_text(
        encoding="utf-8")
    tables = [block for block in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```", text)
              if re.search(r"\d+\.\d+\.\d+\.\d+:\d+", block)]
    assert tables, "no fenced block in the page carries an address:port row any more"
    headers = []
    for block in tables:
        for line in block.splitlines():
            fields = re.split(r"\s{2,}", line.strip())
            if len(fields) >= 3 and all(re.fullmatch(r"[a-z][a-z /]*", f) for f in fields):
                headers.append(fields)
    return headers


def test_the_devices_table_the_page_shows_has_the_columns_the_command_prints():
    """docs/HOW-IT-WORKS.md shows both whole `muezzin devices` tables so a reader can see
    which column a `target:` name comes from, which rows are groups, and what a `host:`
    looks like for a box. They sit in an untagged fence, so the bash-fence guards in
    test_docs never look at them, and nothing else read them either: add a column to the
    command, drop one, or rename one, and the page goes on teaching a table the command no
    longer prints - a reader then points an output at whatever now stands in the column
    they were told to read. Both tables are priced, because the command prints two headers
    and a guard over only one of them leaves the box half of the output unguarded."""
    printed, shown = _the_header_the_devices_command_prints(), _the_header_the_page_shows()
    assert printed == shown, (
        f"the command's headers read {' / '.join(' | '.join(h) for h in printed)} and the page "
        f"shows {' / '.join(' | '.join(h) for h in shown)}: one of the two moved and the other "
        "did not follow")


def test_the_devices_page_guard_follows_a_column_that_moved():
    """The labels are not a frozen list either: a column the command gains is fine as long
    as the page gains it too, and a half-change is not - in either of its two tables. Built
    from pieces so this file cannot match its own patterns."""
    import re

    def shown_as(*lines):
        return [re.split(r"\s{2,}", line.strip()) for line in lines
                if not any(ch.isdigit() for ch in line)]

    printed = [["speaker / group", "mo" + "del", "gro" + "up", "add" + "ress"],
               ["bo" + "x", "prot" + "ocol", "play" + "er", "add" + "ress"]]
    both = ("speaker / group       mo" + "del            gro" + "up   add" + "ress",
            "bo" + "x              prot" + "ocol        play" + "er    add" + "ress")
    assert printed == shown_as(*both), "the tables as the page shows them today were refused"
    assert printed != shown_as(both[0], "bo" + "x              prot" + "ocol        add" + "ress"), \
        "a box column dropped from the page alone read as agreement"
    assert printed != shown_as("speaker / group       mak" + "er             gro" + "up   add"
                               + "ress", both[1]), \
        "a speaker column renamed on the page alone read as agreement"
    assert printed != shown_as(*both[:1]), \
        "the box table vanishing from the page read as agreement"


def _the_columns_cmd_devices_pads() -> list:
    """One entry per table cmd_devices prints: (column widths from its header line, the same
    widths from the row line under it, and the truncation caps the row line applies)."""
    import re

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "cli.py").read_text(
        encoding="utf-8")
    body = source.split("def cmd_devices", 1)[1].split("\ndef ", 1)[0]
    statements, pending = [], None
    for line in body.splitlines():
        if re.match(r"\s*print\(f\"", line):
            pending = line
        elif pending is not None and re.match(r'\s*f"', line):
            pending += line
        elif pending is not None:
            statements.append(pending)
            pending = None
    if pending is not None:
        statements.append(pending)
    tables = []
    for index, statement in enumerate(statements):
        fields = re.findall(r"\{([^{}]*)\}", statement)
        if not fields or not all(re.fullmatch(r"'[a-z /]+':<\d+", f) for f in fields):
            continue
        if index + 1 >= len(statements):
            continue
        tables.append((re.findall(r":<(\d+)", statement),
                       re.findall(r":<(\d+)", statements[index + 1]),
                       re.findall(r"\[:\s*(\d+)\]", statements[index + 1])))
    return tables


def test_the_devices_columns_are_padded_to_the_width_they_are_cut_at():
    """`muezzin devices` says how wide a column is twice over: `{'model':<26}` above the
    rows and `{d['model'][:26]:<26}` in them, and the same pair again for the box table.
    Nothing read those numbers back to each other, so changing one of the four or six of
    them leaves the tables printing ragged - the label sitting over the wrong column, or a
    long name running into the next field - on a command whose whole job is to be read off
    a terminal while a person points a speaker at a profile."""
    tables = _the_columns_cmd_devices_pads()
    assert len(tables) == 2, (
        f"cmd_devices prints {len(tables)} padded tables and the page shows two: speakers "
        "and boxes")
    for header, row, caps in tables:
        assert header == row, (
            f"the header pads its columns to {header} and the rows under it to {row}")
        assert caps, "the rows no longer cut long names at all, so they overrun their columns"
        assert all(cap in header for cap in caps), (
            f"the rows cut their fields at {caps}, which are not among the column widths "
            f"{header}")


def test_the_devices_padding_guard_follows_a_width_changed_on_one_side():
    """Both numbers moving together is a column resize; one alone is ragged output. Built
    from pieces so this file cannot match its own patterns."""
    import re

    def read(header_line, row_line):
        return (re.findall(r":<(\d+)", header_line), re.findall(r":<(\d+)", row_line),
                re.findall(r"\[:\s*(\d+)\]", row_line))

    today = read("{'na" + "me':<28} {'mod" + "el':<26}",
                 "{d['na" + "me'][:28]:<28} {d['mod" + "el'][:26]:<26}")
    assert today[0] == today[1] and all(c in today[0] for c in today[2]), \
        "the table as it prints today was refused"
    resized = read("{'na" + "me':<30} {'mod" + "el':<26}",
                   "{d['na" + "me'][:30]:<30} {d['mod" + "el'][:26]:<26}")
    assert resized[0] == resized[1] and all(c in resized[0] for c in resized[2]), \
        "a column widened on both sides was refused"
    half = read("{'na" + "me':<30} {'mod" + "el':<26}",
                "{d['na" + "me'][:28]:<28} {d['mod" + "el'][:26]:<26}")
    assert half[0] != half[1], "the header widened a column the rows did not follow"
    cut = read("{'na" + "me':<28} {'mod" + "el':<26}",
               "{d['na" + "me'][:34]:<28} {d['mod" + "el'][:26]:<26}")
    assert not all(c in cut[0] for c in cut[2]), \
        "a row cutting a field past its own column read as fine"


def _the_advice_the_devices_command_prints() -> list:
    """The "-> use ... as `field:` on an output of kind ..." lines cmd_devices prints under
    each table: what a person is told to type into the profile after running it."""
    import re

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "cli.py").read_text(
        encoding="utf-8")
    body = source.split("def cmd_devices", 1)[1].split("\ndef ", 1)[0]
    found = re.findall(r"use the [a-z ]+ as `([a-z_]+):` on an output of kind ([a-z_]+)", body)
    assert found, "cmd_devices no longer tells a person what to type after reading the table"
    return [{"field": field, "kind": kind} for field, kind in found]


def _the_field_each_kind_reads() -> dict:
    """Which profile field each output kind's own backend actually looks at, read out of
    backends.py: the KINDS table and the `self.cfg.*` each class touches."""
    import re

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin" / "backends.py").read_text(
        encoding="utf-8")
    table = re.search(r"KINDS = \{(.*?)\}", source, re.DOTALL)
    assert table, "backends.py no longer maps output kinds to backend classes"
    classes = dict(re.findall(r'"([a-z_]+)":\s*(\w+)', table.group(1)))
    bodies = {m.group(1): m.group(0)
              for m in re.finditer(r"(?ms)^class (\w+)\(.*?(?=^class |\Z)", source)}
    return {kind: set(re.findall(r"self\.cfg\.([a-z_]+)", bodies[cls]))
            for kind, cls in classes.items() if cls in bodies}


def _the_output_shapes_the_docs_write() -> dict:
    """Every output the docs' example profiles write down, as kind -> the fields used with
    it, read out of the yaml fences in README.md and docs/HOW-IT-WORKS.md."""
    import re

    pairs: dict = {}
    for name in (("README.md",), ("docs", "HOW-IT-WORKS.md")):
        text = (Path(__file__).resolve().parent.parent.joinpath(*name)).read_text(
            encoding="utf-8")
        for block in re.findall(r"(?ms)^```ya?ml\n(.*?)^```", text):
            for entry in re.split(r"(?m)^\s*-\s+name:", block)[1:]:
                kind = re.search(r"(?m)^\s*kind:\s*([a-z_]+)", entry)
                if not kind:
                    continue
                fields = set(re.findall(r"(?m)^\s*(target|host):", entry))
                pairs.setdefault(kind.group(1), set()).update(fields)
    assert pairs, "no example profile in the docs names an output kind any more"
    return pairs


def test_the_devices_command_advises_the_field_the_kind_reads():
    """`muezzin devices` ends by telling a person what to type: "use the name as `target:`
    on an output of kind google_cast", "use the address as `host:` on an output of kind
    lan_box". Nothing checked those sentences against the code or against the example
    profiles: rename the field a backend reads, retitle a kind, or move an example profile
    onto a different field, and the command keeps sending people to a profile line that is
    ignored - the failure mode being silence, since a field no backend looks at produces no
    error, just a speaker that never plays."""
    advised = _the_advice_the_devices_command_prints()
    assert len(advised) == 2, (
        f"cmd_devices prints {len(advised)} follow-up instructions and the two tables it "
        "prints call for one each")
    reads = _the_field_each_kind_reads()
    written = _the_output_shapes_the_docs_write()
    for entry in advised:
        field, kind = entry["field"], entry["kind"]
        assert kind in reads, (
            f"the command sends a person to kind {kind!r}, which backends.py does not know "
            f"({', '.join(sorted(reads))})")
        assert field in reads[kind], (
            f"the command says to write {field!r} for kind {kind!r}, and that kind's backend "
            f"reads {', '.join(sorted(reads[kind])) or 'nothing off the output'}")
        assert field in written.get(kind, set()), (
            f"the command says {kind!r} takes {field!r}, and no example profile in the docs "
            f"writes {kind!r} with that field")
        extras = written[kind] - {a["field"] for a in advised if a["kind"] == kind}
        assert not extras, (
            f"the docs write {kind!r} with {sorted(extras)}, which the command never tells "
            "a person about")


def test_the_devices_advice_guard_follows_a_field_that_moved():
    """A field renamed everywhere is a rename; a field renamed in one of the three places is
    a dead instruction. Built from pieces so this file cannot match its own patterns."""
    advice = [{"field": "ta" + "rget", "kind": "cas" + "t"},
              {"field": "ho" + "st", "kind": "bo" + "x"}]
    reads = {"cas" + "t": {"ta" + "rget", "vo" + "lume"}, "bo" + "x": {"ho" + "st"}}
    written = {"cas" + "t": {"ta" + "rget"}, "bo" + "x": {"ho" + "st"}}
    assert all(a["field"] in reads[a["kind"]] and a["field"] in written[a["kind"]]
               for a in advice), "today's advice was refused"
    moved = {"cas" + "t": {"ai" + "m", "vo" + "lume"}, "bo" + "x": {"ho" + "st"}}
    assert not all(a["field"] in moved[a["kind"]] for a in advice), \
        "the backend renamed the field it reads and the command's sentence read as fine"
    retyped = {"cas" + "t": {"ai" + "m"}, "bo" + "x": {"ho" + "st"}}
    assert not all(a["field"] in retyped.get(a["kind"], set()) for a in advice), \
        "the example profiles moved to another field and the command's sentence read as fine"


def test_play_now_refuses_an_output_that_is_not_configured(tmp_path, capsys):
    """`play-now` is the command a person reaches for when a speaker is not making sound, and
    the name they type at it is one they read off the page a minute earlier. A name that is not
    in the profile is the kind of mistake that could answer with a traceback or, worse, with
    exit 0 and no sound at all; the door answers 2, names what was asked for, and prints the
    outputs that do exist so the next try is typed from that line."""

    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS, encoding="utf-8")
    assert main(["play-now", "-c", str(path), "--to", "study-room", "fajr.mp3"]) == 2
    err = capsys.readouterr().err
    assert "no such output(s)" in err, err
    assert "study-room" in err, "the refusal did not name the output a person mistyped"
    assert "Configured: study, porch" in err, (
        f"the refusal did not list what the profile does have, so it cannot be re-typed: {err}")
    assert "Traceback" not in err, "a mistyped output name should not print a stack trace"


def test_play_now_refuses_a_recording_that_is_not_in_the_folder(tmp_path, capsys):
    """The other half of the same door: media_dir holds the files by name, and a name typed at
    the command is not always the name on disk. The refusal says which file and where it looked,
    because `media not found` without the folder is the message that sends someone to check the
    speaker instead of the spelling."""

    media = tmp_path / "media"
    media.mkdir()
    (media / "fajr.mp3").write_bytes(b"not really sound")
    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS.replace("media_dir: media", f"media_dir: {media}"),
                    encoding="utf-8")
    assert main(["play-now", "-c", str(path), "--to", "study", "fajr-old.mp3"]) == 2
    err = capsys.readouterr().err
    assert "media not found" in err, err
    assert "fajr-old.mp3" in err, "the refusal did not name the recording it could not find"
    assert str(media) in err, (
        f"the refusal did not say which folder it searched, so the fix is a guess: {err}")
    assert "Traceback" not in err, "a missing recording should not print a stack trace"


def test_play_now_door_guard_follows_a_refusal_that_reworded_itself(tmp_path, capsys):
    """The two guards above read the command's own sentences, so a rewording that drops the
    listing of configured outputs, or the folder it searched, breaks a promise rather than
    changing a style. The words are assembled from pieces here so this file cannot be matching
    its own copy of them."""

    profile = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna}
media_dir: media
outputs:
  - name: study
    kind: file
    host: out
events: []
"""
    path = tmp_path / "muezzin.yaml"
    path.write_text(profile, encoding="utf-8")
    asked = main(["play-now", "-c", str(path), "--to", "else" + "where", "fajr.mp3"])
    assert asked == 2, "the door stopped refusing an output the profile does not have"
    err = capsys.readouterr().err
    listed = "Config" + "ured: study"
    assert listed in err, (
        f"the door stopped listing the outputs the profile has ({listed!r}): {err}")


ONE_FILE_OUTPUT = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna}
media_dir: MEDIA_HERE
out_dir: OUT_HERE
outputs:
  - name: study
    kind: file
    host: OUT_HERE
events: []
"""


def _a_folder_of_its_own(profile_text: str, media, out) -> str:
    """The same profile with the two folders pointed at a test directory."""

    return (profile_text.replace("MEDIA_HERE", str(media))
            .replace("OUT_HERE", str(out)))


def _a_recording_ready_to_play(tmp_path):
    """One media folder holding one recording, one profile that plays it through a `file`
    output into a folder of its own, and the path to that profile. Three presses of the
    `play-now` door need exactly this setup, and each of them used to write it out by hand."""

    media, out = tmp_path / "media", tmp_path / "sent"
    media.mkdir()
    (media / "fajr.mp3").write_bytes(b"not really sound")
    path = tmp_path / "muezzin.yaml"
    path.write_text(_a_folder_of_its_own(ONE_FILE_OUTPUT, media, out), encoding="utf-8")
    return media, out, path


def test_play_now_reports_the_sound_it_actually_sent(tmp_path, capsys):
    """The other side of the same door, and the side a person needs once the refusals are
    ruled out: the command names the output it played through and what kind it is, the shape
    the checklist quotes for a speaker in a real room. A line that drops the kind, or counts a
    silent output as a success, is the difference between hearing a call and reading a lie. The
    `file` kind answers here without a network - it copies the recording into a folder, and the
    copy is the proof the ask reached the backend rather than only the print statement."""

    _, out, path = _a_recording_ready_to_play(tmp_path)
    assert main(["play-now", "-c", str(path), "--to", "study", "fajr.mp3"]) == 0
    said = capsys.readouterr().out
    assert "played on study (file)" in said, said
    assert (out / "fajr.mp3").read_bytes() == b"not really sound", (
        "the command said it played, and the output never received the recording")


def test_play_now_says_which_output_refused_to_play(tmp_path, capsys, monkeypatch):
    """A backend that raises is not a silent success. The command names the output, names its
    kind, says FAILED, repeats the reason the backend gave, and hands back exit 1 - the whole
    point of the command is to say which speaker in the house is the broken one."""

    _, _, path = _a_recording_ready_to_play(tmp_path)

    class _Refusing:
        def __init__(self, cfg):
            self.cfg = cfg

        def play(self, files, volume=None):
            raise RuntimeError("the speaker did not answer")

    monkeypatch.setattr(backends, "build", lambda cfg, server=None: _Refusing(cfg))
    assert main(["play-now", "-c", str(path), "--to", "study", "fajr.mp3"]) == 1
    err = capsys.readouterr().err
    assert "FAILED on study (file)" in err, err
    assert "the speaker did not answer" in err, (
        f"the command swallowed the reason the backend gave: {err}")


def test_play_now_refuses_to_call_a_vanished_recording_played(tmp_path, capsys,
                                                              monkeypatch):
    """The door checked the names; a file can still vanish while the command runs. The backend
    reports what it skipped, and the command must not print `played on` over a recording nobody
    fetched. It answers exit 1, names the folder that no longer holds it, and names the file."""

    media, _, path = _a_recording_ready_to_play(tmp_path)

    class _Vanished:
        def __init__(self, cfg):
            self.cfg = cfg

        def play(self, files, volume=None):
            return list(files)

    monkeypatch.setattr(backends, "build", lambda cfg, server=None: _Vanished(cfg))
    assert main(["play-now", "-c", str(path), "--to", "study", "fajr.mp3"]) == 1
    said = capsys.readouterr()
    err = said.err
    assert "FAILED on study (file)" in err, err
    assert "none of" in err and "any more" in err, (
        f"the refusal did not say the recording left the folder mid-run: {err}")
    assert str(media) in err, (
        f"the refusal did not name the folder it was playing out of: {err}")
    assert "played on" not in said.out, (
        f"the command printed a success line for a recording nobody fetched: {said.out}")


def test_play_now_names_the_recording_that_left_mid_run_and_the_one_that_played(
        tmp_path, capsys, monkeypatch):
    """The half-way case between those two presses, and the one nobody asked about: the
    backend plays some of the files and reports the rest as gone. The command has to say both
    things in one line - that the output did play, and which recording it did not fetch - and
    answer exit 0, because the call the house heard was heard. A line that trims the skipped
    names away leaves a person hunting through the folder for the recording that went quiet,
    and a line that drops `played on` reads like the whole ask failed."""

    media, out, path = _a_recording_ready_to_play(tmp_path)
    (media / "isha.mp3").write_bytes(b"also not sound")

    class _HalfGone:
        def __init__(self, cfg):
            self.cfg = cfg

        def play(self, files, volume=None):
            return [f for f in files if f.name == "isha.mp3"]

    monkeypatch.setattr(backends, "build", lambda cfg, server=None: _HalfGone(cfg))
    assert main(["play-now", "-c", str(path), "--to", "study",
                 "fajr.mp3", "isha.mp3"]) == 0
    said = capsys.readouterr()
    assert "played on study (file)" in said.out, said.out
    assert "isha.mp3" in said.out, (
        f"the line did not name the recording that had left the folder: {said.out}")
    assert "skipped" in said.out, (
        f"the line did not say the recording was skipped rather than played: {said.out}")
    assert str(media) in said.out, (
        f"the line did not name the folder it was playing out of: {said.out}")
    assert not (out / "isha.mp3").exists(), (
        "the skipped recording was written as though it had played")


def test_devices_says_what_to_check_when_the_scan_comes_back_empty(monkeypatch, capsys):
    """The most common answer `muezzin devices` gives a new household is nothing found, and the
    command's whole use at that moment is the sentence after it: same LAN, mDNS not blocked by a
    Windows "public" network profile, the Wi-Fi not client-isolated. Trim that advice and the
    person is left with a blank screen and no next step, while the hardware is fine. The empty
    answer also has to stay an empty answer - exit 1 and no table header, so a script reading
    the output cannot mistake the silence for a list of zero speakers."""

    def an_empty_scan(timeout=5.0, ask_members=True):
        return {"speakers": [], "groups": [], "boxes": [], "asked": 0, "silent": []}

    monkeypatch.setattr(backends, "scan_speakers", an_empty_scan)
    assert cli.cmd_devices(1.0) == 1
    printed = capsys.readouterr().out
    assert "no Cast/Nest speakers and no muezzin boxes found" in printed, printed
    assert "speaker / group" not in printed and "address" not in printed, (
        f"the empty scan printed a table anyway: {printed}")
    for hint in ("same LAN", "mDNS", "client-isolated"):
        assert hint in printed, (
            f"the empty answer dropped the thing to check: {hint}")


class _ABoxThatStops:
    """A stand-in for the box server that answers at once, so the command's own words can be
    read without a network, a player, or a thread. It records whether it was shut down, which
    is the part that is easy to lose: the banner promises Ctrl-C works, and a box left holding
    its port after the console has gone is a machine that has to be rebooted."""

    def __init__(self, name, port, player=None, allow_hosts=()):
        self.name, self.port, self.allow_hosts = name, port, allow_hosts
        self.player_name = "none"
        self.stopped = False

    def run_forever(self):
        raise KeyboardInterrupt

    def shutdown(self):
        self.stopped = True


def _make_the_box_answer(cli_module, monkeypatch, player_name="none"):
    made = {}

    class _StandingIn(_ABoxThatStops):
        def __init__(self, name, port, player=None, allow_hosts=()):
            super().__init__(name, port, player, allow_hosts)
            self.player_name = player_name
            made["box"] = self

    monkeypatch.setattr("muezzin.box.Box", _StandingIn)
    return made


def test_the_box_command_says_what_it_is_playing_on_and_what_it_will_not_do(
        monkeypatch, capsys):
    """`muezzin box` runs on a machine nobody is sitting in front of, usually over SSH, and the
    first thing a person does is read its opening lines and decide whether this is the box they
    meant and whether it can hear the media server. Three things are promised there: which box
    on which port with which player; that no player was found and what to pass; and that a box
    without `--allow-host` will not fetch URLs. Drop the second and the machine plays silence
    with no hint that `--player` exists; drop the third and the daemon hands out URLs that the
    box quietly ignores, which reads as a broken speaker."""

    _make_the_box_answer(cli, monkeypatch)
    assert cli.cmd_box("attic-pi", 8090, None) == 0
    said = capsys.readouterr()
    assert "muezzin box 'attic-pi' on port 8090" in said.out, said.out
    assert "player: none" in said.out, said.out
    assert "Ctrl-C" in said.out, said.out
    assert "no player found on this machine" in said.err, said.err
    assert "--player" in said.err, f"the warning never mentioned the flag that fixes it: {said.err}"
    assert "this box will not fetch URLs" in said.err, said.err
    assert "--allow-host" in said.err, said.err


def test_the_box_command_says_quietly_when_a_player_and_a_host_are_both_there(
        monkeypatch, capsys):
    """The same door the other way: with a player found and an address allowed, the two warnings
    have to stop. A box that prints "no player found" on a machine that has one sends somebody
    installing it down a path that does not apply, and the note about fetching URLs beside a box
    that was told to fetch them is the sentence that made the row in the ledger a lie."""

    made = _make_the_box_answer(cli, monkeypatch, player_name="mpv")
    assert cli.cmd_box("attic-pi", 8090, None, ("192.168.0.5",)) == 0
    said = capsys.readouterr()
    assert "player: mpv" in said.out, said.out
    assert said.err == "", f"the box warned about something it was given: {said.err!r}"
    assert made["box"].allow_hosts == ("192.168.0.5",), "the ask never reached the box"
    assert made["box"].stopped, "the box was left holding its port after the command returned"


def test_the_box_command_shuts_the_box_down_when_the_person_presses_ctrl_c(
        monkeypatch, capsys):
    """The banner says Ctrl-C to stop, and that is a promise about the port: a box process that
    exits without shutting down can leave the port held and the machine needing a reboot before
    the next try. The command answers the interrupt with a word and exit 0, and shuts the box
    down on the way out."""

    made = _make_the_box_answer(cli, monkeypatch, player_name="mpv")
    assert cli.cmd_box("attic-pi", 8090, None, ("192.168.0.5",)) == 0
    said = capsys.readouterr()
    assert "stopping" in said.out, "the command said nothing when the interrupt arrived"
    assert made["box"].stopped, "Ctrl-C left the box holding its port"
    assert "muezzin box" in said.out, "the banner never arrived before the box stopped"


def test_next_refuses_a_profile_that_schedules_nothing(tmp_path, capsys):
    """The other side of the command a household trusts: a profile with no `events:` at all -
    typed by hand, or a starter copied before anybody filled it in - has nothing to show, and
    the answer has to say so instead of printing a header over an empty screen. Exit 1, because
    a script that pipes `next` into something must not read the silence as a day with no calls,
    and the sentence names both places to look: the `events:` block, and the window this press
    asked for."""

    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS.split("events:", 1)[0], encoding="utf-8")
    assert main(["next", "-c", str(path)]) == 1
    said = capsys.readouterr()
    assert "nothing scheduled" in said.out, said.out
    assert "events:" in said.out, f"the refusal never named the block to fix: {said.out}"
    assert "->" not in said.out and "fajr-adhan" not in said.out, (
        f"a profile with no events printed a row anyway: {said.out}")


def test_the_postcode_door_asks_for_the_door_it_belongs_to(tmp_path, capsys):
    """`--postcode` is a half of `--online`, and the offline table only knows city names. A
    person who types the code without the door gets an answer for some other city if the
    command stays quiet about it, and a timetable for the wrong city looks exactly like a
    timetable for theirs - which is the one failure this whole command is here to prevent."""

    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS, encoding="utf-8")
    assert main(["where", "orlando", "-c", str(path), "--postcode", "SW1A 1AA"]) == 0
    said = capsys.readouterr()
    assert "--postcode goes with --online only" in said.err, said.err
    assert "city name" in said.err, f"the note did not say why: {said.err}"
    assert "--online" in said.err, f"the note did not name the door to use: {said.err}"


def test_the_timetable_header_names_the_place_the_table_was_computed_for(tmp_path, capsys):
    """The two lines above the timetable are the only place the command says what it read out
    of the file: the coordinates, the clock, the school of asr, and the rule that decides what
    a northern night means. A header carried over from a default - or from the starter's city,
    which is a real city with plausible numbers - leaves a person reading a table for somewhere
    they do not live, with every time in it looking reasonable. So the header is pressed against
    a profile whose location was deliberately swapped: the printed lines have to name the new
    place, and must not name the one that was edited out."""

    root = Path(__file__).resolve().parents[1]
    example = (root / "config" / "example.yaml").read_text(encoding="utf-8")
    moved = (example.replace("latitude: 35.6892            # Tehran", "latitude: -33.8688")
             .replace("longitude: 51.3890", "longitude: 151.2093")
             .replace("timezone: Asia/Tehran", "timezone: Australia/Sydney"))
    assert moved != example, "config/example.yaml no longer carries the Tehran location"
    path = tmp_path / "muezzin.yaml"
    path.write_text(moved, encoding="utf-8")
    assert main(["times", "-c", str(path), "--date", "2027-01-01"]) == 0
    header = capsys.readouterr().out.split("date ")[0]
    assert "-33.8688, 151.2093 Australia/Sydney" in header, (
        f"the header did not name the place in this file: {header}")
    assert "35.6892" not in header and "Asia/Tehran" not in header, (
        f"the header still names a city this profile does not have: {header}")
    assert "hl rule:" in header, (
        f"the header never said which night rule the table used: {header}")


class _AWebPanelThatServes:
    """Stand-in for the control panel, so the command can be read without a socket."""

    def __init__(self, runner, *, port, allow_edit, allow_hosts):
        self.runner = runner
        self.port = port
        self.allow_edit = allow_edit
        self.allow_hosts = allow_hosts
        self.started = False
        self.stopped = False
        self.unwritable = False

    def start(self):
        self.started = True

    def serve_forever(self):
        raise KeyboardInterrupt

    def stop(self):
        self.stopped = True


def _make_the_panel_answer(monkeypatch, tmp_path, where="192.168.0.9"):
    """Let `muezzin web` run for real against a panel and a runner that only record."""

    made = {}

    class _StandingIn(_AWebPanelThatServes):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made["panel"] = self

    monkeypatch.setattr("muezzin.web.WebPanel", _StandingIn)

    class _Media:
        host_ip = where

    class _Runner:
        media = _Media()

        def __init__(self):
            self.gone = False

        def shutdown(self):
            self.gone = True

    runner = _Runner()
    made["runner"] = runner
    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS, encoding="utf-8")
    profile = load_profile(path)
    monkeypatch.setattr(cli, "_profile_and_runner", lambda _p: (profile, runner, 0))
    return path, made


def test_the_web_command_says_it_is_a_panel_and_not_a_scheduler(monkeypatch, tmp_path,
                                                                capsys):
    """`muezzin web` is the one command a person starts from a phone while the real daemon runs
    elsewhere, and the line that tells them this window will not play the adhan is printed once,
    under the URL. Pressed, the panel opened and closed in every test through a stub; nothing
    ever read the sentence. Lose it and somebody edits a profile from a laptop, sees the panel
    working, and waits for an adhan this command was never going to play."""

    path, made = _make_the_panel_answer(monkeypatch, tmp_path)
    assert cli.cmd_web(path, 8020, False) == 0
    said = capsys.readouterr()
    assert "no scheduler here" in said.out, said.out
    assert "muezzin daemon --web" in said.out, (
        f"the line never named the command that does play: {said.out}")
    assert "http://192.168.0.9:8020" in said.out, said.out
    assert "(read-only)" not in said.out, said.out
    assert "stopping" in said.out, said.out
    assert made["panel"].started, "the panel was never started"
    assert made["panel"].stopped, "the panel was left holding its port"
    assert made["runner"].gone, "the media server was left running"


def test_the_web_command_says_so_when_it_was_asked_not_to_write(monkeypatch, tmp_path,
                                                                capsys):
    """The read-only word is the only signal a phone gets that its edits will not stick, and it
    has to come with the ask actually reaching the panel - a panel that printed the word and
    still accepted the edit would be worse than one that printed nothing."""

    path, made = _make_the_panel_answer(monkeypatch, tmp_path)
    assert cli.cmd_web(path, 8020, True, ("192.168.0.5",)) == 0
    said = capsys.readouterr()
    assert "(read-only)" in said.out, said.out
    assert made["panel"].allow_edit is False, "the panel was left writable"
    assert made["panel"].allow_hosts == ("192.168.0.5",), "the ask never reached the panel"


def _make_the_daemon_answer(monkeypatch, tmp_path, dies=None):
    """Let `muezzin daemon` run for real over a runner that records, with the panel stood in by
    the helper above."""

    made = {}

    class _Media:
        host_ip = "192.168.0.9"

    class _Runner:
        media = _Media()

        def __init__(self):
            self.gone = False

        def shutdown(self):
            self.gone = True

        def run_forever(self):
            made["ran"] = True
            if dies is not None:
                raise dies

    runner = _Runner()
    made["runner"] = runner
    _panel_path, panel_made = _make_the_panel_answer(monkeypatch, tmp_path)
    path = tmp_path / "muezzin.yaml"
    path.write_text(SPEAKERS, encoding="utf-8")
    profile = load_profile(path)
    monkeypatch.setattr(cli, "_profile_and_runner", lambda _p: (profile, runner, 0))
    return path, made, panel_made


def test_a_daemon_that_fell_over_comes_back_non_zero(monkeypatch, tmp_path, capsys,
                                                     caplog):
    """The worst bug in this program is an adhan that quietly stopped: a service unit told to
    restart on failure cannot restart a daemon that exited 0 while its scheduler was dying, and
    the house finds out at Fajr. So a crash in the scheduler loop has to leave a non-zero exit,
    a trace in the log, and one line on stderr telling whoever started it where to read. None of
    that had ever been reached: every other press of `daemon` stubbed the command itself."""

    boom = RuntimeError("a speaker went away mid-maghrib")
    path, made, _panel = _make_the_daemon_answer(monkeypatch, tmp_path, dies=boom)
    with caplog.at_level("WARNING"):
        assert cli.cmd_daemon(path) == 1
    assert made["ran"], "the scheduler loop was never entered"
    said = capsys.readouterr()
    assert "the scheduler stopped" in said.err, said.err
    assert "scheduler stopped" in caplog.text, "no trace went to the log"
    assert made["runner"].gone, "the media server outlived the scheduler"


def test_a_daemon_stopped_by_hand_comes_back_zero_with_its_ports(monkeypatch, tmp_path,
                                                                 capsys):
    """The same loop, asked for: Ctrl-C, or a container stop that raises the same interrupt. The
    exit has to read as "asked for" - 0, so a supervisor stops trying to restart it - and both
    doors it opened, the panel and the media server, have to be let go of, or the next start
    fails on a port nobody can see anyone using."""

    path, made, panel_made = _make_the_daemon_answer(monkeypatch, tmp_path,
                                                     dies=KeyboardInterrupt())
    assert cli.cmd_daemon(path, web_port=8020) == 0
    said = capsys.readouterr()
    assert "stopping" in said.out, said.out
    assert "control panel: http://192.168.0.9:8020" in said.out, said.out
    assert panel_made["panel"].stopped, "the panel was left holding its port"
    assert made["runner"].gone, "the media server was left holding its port"
