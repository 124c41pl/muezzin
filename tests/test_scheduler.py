"""Scheduler tests: the calendar arithmetic that turns prayer times into events
that fire at the right wall-clock instant, on the right day, in the right zone."""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from muezzin import calc, release_version
from muezzin.config import load_profile
from muezzin.scheduler import (
    PRAYER_KEYS,
    STATE_NAME,
    Runner,
    ScheduledEvent,
    _let_the_retired_go,
    _wall_clock,
    clock_hours,
    events_for_date,
    lead_of,
    printed_minute,
    tidy_is_safe,
    upcoming,
)

# 2026-11-09 is a Monday; 2026-11-10 is a Tuesday.
MONDAY = dt.date(2026, 11, 9)
TUESDAY = dt.date(2026, 11, 10)

BASE = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna, adjustments: {dhuhr: 0}}
media_dir: media
out_dir: "{out}"
http_port: 0
outputs:
  - name: outbox
    kind: file
    host: "{out}"
events:
  - name: fajr-adhan
    at: fajr
    media: [fajr.mp3]
  - name: dhuhr-nudge
    at: dhuhr
    offset_min: 5
    media: [dua.mp3]
  - name: friday-tune
    at: asr
    media: [dua.mp3]
    days: [fri]
"""


def profile_for(tmp_path, text: str | None = None):
    (tmp_path / "media").mkdir(exist_ok=True)
    for name in ("fajr.mp3", "dua.mp3"):
        (tmp_path / "media" / name).write_bytes(b"ID3\x03fake")
    out = tmp_path / "outbox"
    text = (text or BASE).replace("{out}", str(out).replace("\\", "/"))
    write(tmp_path, text)
    return load_profile(tmp_path / "muezzin.yaml"), out


def write(tmp_path, text: str):
    path = tmp_path / "muezzin.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_times_past_midnight_stay_on_the_next_day():
    when = _wall_clock(TUESDAY, 24.75, "America/New_York")
    assert (when.day, when.hour, when.minute) == (11, 0, 45)
    assert str(when.tzinfo) == "America/New_York"


def test_events_for_a_day_are_in_order_and_carry_offsets(tmp_path):
    profile, _ = profile_for(tmp_path)
    events = events_for_date(profile, TUESDAY)
    assert [e.event.name for e in events] == ["fajr-adhan", "dhuhr-nudge"]
    assert events[0].when < events[1].when
    times = calc.compute_times(profile.location, TUESDAY, profile.params,
                               asr_shadow=profile.asr_shadow, adjustments=profile.adjustments)
    # dhuhr + 5 min, as written in the YAML
    assert abs((events[1].when.hour * 60 + events[1].when.minute)
               - round(times.dhuhr * 60) - 5) <= 1


def test_day_filter_only_fires_on_that_weekday(tmp_path):
    profile, _ = profile_for(tmp_path)
    assert all(e.event.name != "friday-tune" for e in events_for_date(profile, TUESDAY))
    assert any(e.event.name == "friday-tune" for e in events_for_date(profile, dt.date(2026, 11, 13)))


def test_upcoming_skips_events_that_already_happened(tmp_path):
    profile, _ = profile_for(tmp_path)
    now = _wall_clock(TUESDAY, 6.0, "America/New_York")      # after fajr, before dhuhr
    rows = upcoming(profile, now=now, days=1)
    assert all(e.when >= now for e in rows), "past events must not fire late"
    tomorrow = TUESDAY + dt.timedelta(days=1)
    assert [e.event.name for e in rows if e.when.date() == TUESDAY] == ["dhuhr-nudge"]
    assert [e.event.name for e in rows if e.when.date() == tomorrow] == ["fajr-adhan", "dhuhr-nudge"]
    assert [e.when for e in rows] == sorted(e.when for e in rows)


def test_runner_copies_to_a_file_output_and_needs_no_media_server(tmp_path):
    """End-to-end without any audio device: profile -> scheduler -> backend."""

    profile, out = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        assert runner.media is None, "a file output should not open a media server port"
        events = events_for_date(profile, TUESDAY)
        for sev in events:
            runner.fire(sev)
        assert (out / "fajr.mp3").read_bytes() == b"ID3\x03fake"
        assert (out / "dua.mp3").exists()
    finally:
        runner.shutdown()


def test_a_failing_speaker_does_not_stop_the_others(tmp_path):
    """One dead speaker at 5 am must not silence the rest of the house."""

    text = BASE.replace(
        '  - name: outbox\n    kind: file\n    host: "{out}"',
        '  - name: outbox\n    kind: file\n    host: "{out}"\n'
        '  - name: broken\n    kind: lan_box\n    host: 127.0.0.1\n    port: 1',
    ).replace("media: [fajr.mp3]", "media: [fajr.mp3]\n    targets: [broken, outbox]")
    profile, out = profile_for(tmp_path, text)
    runner = Runner(profile)
    try:
        runner.fire(events_for_date(profile, TUESDAY)[0])
        assert (out / "fajr.mp3").exists(), "the working speaker still played"
    finally:
        runner.shutdown()


def random_profile(tmp_path, ask: str = "2"):
    """BASE plus an event that draws from the folder, with the two named recordings held
    back by `library: exclude:`. That leaves three recordings the drawing can reach, so
    whatever turns up in the out folder came out of the drawing and nowhere else."""
    text = BASE.replace(
        "media_dir: media",
        "media_dir: media\nlibrary:\n  exclude: [fajr.mp3, dua.mp3]",
    ) + f"  - name: maghrib-dua\n    at: maghrib\n    random: {ask}\n"
    profile, out = profile_for(tmp_path, text)
    for name in ("one.mp3", "two.mp3", "three.mp3"):
        (tmp_path / "media" / name).write_bytes(b"ID3\x03fake")
    return profile, out, next(e for e in events_for_date(profile, TUESDAY)
                              if e.event.name == "maghrib-dua")


def test_an_event_can_draw_what_it_plays_from_the_folder(tmp_path, caplog):
    """`random: 2` is answered when the event fires, not when the profile is read, so the
    recording that goes out is one of whatever is in the folder that day - and the log says
    which, because a household that cannot say what it heard has no way to like it or
    change it."""

    profile, out, sev = random_profile(tmp_path)
    runner = Runner(profile)
    try:
        with caplog.at_level(logging.INFO):
            runner.fire(sev)
        played = sorted(p.name for p in out.glob("*.mp3"))
        assert len(played) == 2, played
        assert set(played) <= {"one.mp3", "two.mp3", "three.mp3"}, \
            "fajr.mp3 and dua.mp3 are held back by library exclude:, so neither belongs here"
        assert "drew 2 from the library" in caplog.text
        assert all(name in caplog.text for name in played), "the log names what went out"
    finally:
        runner.shutdown()


def test_the_drawing_belongs_to_the_event_rather_than_to_each_speaker(tmp_path):
    """The pick is made once, for the event. Asked per speaker, a house with two of them
    would hear two different sequences starting at the same minute, which is not one call
    to prayer but two people arguing over the same loudspeaker."""

    text = BASE.replace(
        '  - name: outbox\n    kind: file\n    host: "{out}"',
        '  - name: outbox\n    kind: file\n    host: "{out}"\n'
        '  - name: outbox-again\n    kind: file\n    host: "{out}/second"',
    ).replace(
        "media_dir: media",
        "media_dir: media\nlibrary:\n  exclude: [fajr.mp3, dua.mp3]",
    ) + "  - name: maghrib-dua\n    at: maghrib\n    random: 2\n"
    profile, out = profile_for(tmp_path, text)
    for name in ("one.mp3", "two.mp3", "three.mp3"):
        (tmp_path / "media" / name).write_bytes(b"ID3\x03fake")
    runner = Runner(profile)
    try:
        sev = next(e for e in events_for_date(profile, TUESDAY) if e.event.name == "maghrib-dua")
        runner.fire(sev)
        first = sorted(p.name for p in out.glob("*.mp3"))
        second = sorted(p.name for p in (out / "second").glob("*.mp3"))
        assert len(first) == 2, first
        assert first == second, "both speakers were sent the same drawing, made once"
    finally:
        runner.shutdown()


def test_a_library_that_cannot_cover_the_ask_says_so(tmp_path, caplog):
    """`random: 9` over a folder that can offer three plays those three and writes the
    shortfall down. A number that quietly decides how long a morning lasts would otherwise
    look exactly like the plan working."""

    profile, out, sev = random_profile(tmp_path, ask="9")
    runner = Runner(profile)
    try:
        with caplog.at_level(logging.WARNING):
            runner.fire(sev)
        assert [p.name for p in sorted(out.glob("*.mp3"))] == ["one.mp3", "three.mp3", "two.mp3"]
        assert "wanted 9 recordings at random and got 3" in caplog.text, caplog.text
        assert "holds back 2 of them by name" in caplog.text, caplog.text
    finally:
        runner.shutdown()


def test_an_event_that_fires_over_an_empty_folder_says_so(tmp_path, caplog):
    """The loader refuses an event that names nothing and asks for nothing, so the only way
    to reach a fire with nothing to send is a media folder that has since been emptied or
    renamed. A schedule that ran and left the house quiet looks exactly like a schedule that
    worked, so the log has to name the empty folder."""

    profile, out, sev = random_profile(tmp_path, ask="2")
    for f in (tmp_path / "media").glob("*"):
        f.unlink()
    runner = Runner(profile)
    try:
        with caplog.at_level(logging.WARNING):
            runner.fire(sev)
        assert not list(out.glob("*.mp3")), "something was played, and there was nothing to play"
        assert "has nothing to play" in caplog.text, caplog.text
    finally:
        runner.shutdown()


def test_every_prayer_key_the_scheduler_knows_is_a_real_time():
    t = calc.compute_times(calc.Location(40.7128, -74.006, "America/New_York"),
                           TUESDAY, calc.PRESETS["isna"])
    for key in PRAYER_KEYS:
        assert hasattr(t, key), f"scheduler offers {key} but the engine does not compute it"


def test_an_edit_made_while_the_daemon_sleeps_reaches_the_schedule(tmp_path):
    """run_forever works out its queue and then sleeps for hours. An edit - a new
    event, a moved time, a deleted one - has to interrupt that sleep, or the day
    plays out the plan the user already replaced."""

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        before, woke = runner.generation, threading.Event()

        def waiter():
            # exactly what run_forever does between events
            if runner._sleep(120.0, runner.generation):
                woke.set()

        thread = threading.Thread(target=waiter, daemon=True)
        thread.start()
        path = write(tmp_path, BASE.replace("{out}", str(tmp_path / "outbox").replace("\\", "/"))
                     .replace("at: fajr", "at: dhuhr"))
        runner.reload(load_profile(path))
        assert runner.generation > before
        assert woke.wait(10), "the daemon is still sleeping on the queue it threw away"
    finally:
        runner.shutdown()


def test_a_reload_replaces_a_media_server_that_no_longer_matches(tmp_path):
    """Cast and lan_box outputs get their URLs from the media server. If
    media_dir or http_port changed, the old server hands speakers a URL for a
    file that is not there and the adhan is dropped with "not inside the media
    dir" - so reload() has to swap the server, not reuse it."""

    text = BASE.replace("kind: file", "kind: google_cast").replace(
        '    host: "{out}"', "    target: Study speaker")
    profile, _ = profile_for(tmp_path, text)
    runner = Runner(profile)
    try:
        first = runner.media
        assert first is not None and first.port, "a cast profile needs a media server to serve from"
        other = tmp_path / "other-media"
        other.mkdir()
        (other / "fajr.mp3").write_bytes(b"ID3\x03fake")
        path = write(tmp_path, text.replace("media_dir: media", "media_dir: other-media"))
        runner.reload(load_profile(path))
        assert runner.media is not first, "a stale media server would hand speakers the old URL"
        assert Path(runner.media.media_dir).name == "other-media"
    finally:
        runner.shutdown()


def test_a_failed_reload_leaves_the_daemon_able_to_play(tmp_path, monkeypatch):
    """A reload is where a config edit meets the live speakers. If building the
    new one half-fails, the running daemon must keep what it had - otherwise an
    edit made after midnight silently costs the house its Fajr."""

    profile, out = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        old_backends, old_media = dict(runner.backends), runner.media
        path = write(tmp_path, BASE.replace("{out}", str(tmp_path / "outbox").replace("\\", "/"))
                     + "hijri_offset: 1\n")
        monkeypatch.setattr(runner, "_build_backends",
                            lambda: (_ for _ in ()).throw(RuntimeError("a speaker refused to start")))
        with pytest.raises(RuntimeError, match="refused to start"):
            runner.reload(load_profile(path))
        assert runner.backends == old_backends, "the old players were thrown away anyway"
        assert runner.media is old_media
        runner.fire(events_for_date(profile, TUESDAY)[0])
        assert (out / "fajr.mp3").exists(), "the daemon still plays after a refused reload"
    finally:
        runner.shutdown()


def test_the_player_thread_picks_up_what_the_scheduler_queued(tmp_path):
    """run_forever queues an event and goes back to watching for the next one. If
    the queue is never drained - a player thread that died, an exception that was
    swallowed - every later adhan just sits in a list and the house is quiet."""

    profile, out = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        runner._pending.put(events_for_date(profile, TUESDAY)[0])
        deadline = time.time() + 5.0
        # the file lands a moment before the queue reports the job finished, so wait
        # on the queue rather than on the file: the queue is the claim being tested,
        # and a deadline is only a way of not waiting forever
        while runner._pending.unfinished_tasks and time.time() < deadline:
            time.sleep(0.05)
        assert (out / "fajr.mp3").exists(), "nothing on the queue was ever played"
        assert runner._pending.unfinished_tasks == 0
    finally:
        runner.shutdown()


def test_late_is_forgiven_up_to_a_point(tmp_path):
    """A speaker still busy with the previous call delays the next by minutes, and
    a morning where nothing was said is worse than one said a little late. An hour
    late makes a different claim about what time it is, so that one is refused."""

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        now = dt.datetime.now(dt.timezone.utc)
        late = ScheduledEvent(now - dt.timedelta(minutes=8), profile.events[0])
        way_late = ScheduledEvent(now - dt.timedelta(minutes=40), profile.events[0])
        assert runner._still_worth_saying(late, now=now)
        assert not runner._still_worth_saying(way_late, now=now)
        # something that has not come due yet is not late at all
        assert runner._still_worth_saying(ScheduledEvent(now + dt.timedelta(minutes=3),
                                                         profile.events[0]), now=now)
    finally:
        runner.shutdown()


def _heard_recently(profile, minutes: int) -> ScheduledEvent:
    """One of the profile's own events with its moment `minutes` in the past - the
    situation a daemon finds itself in when it has just been restarted a few minutes
    after a real call: an install finishing, a reboot, or the recovery restart."""
    return ScheduledEvent(dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes),
                          profile.events[0])


def test_a_daemon_that_restarts_says_the_last_adhan_only_once(tmp_path, caplog, monkeypatch):
    """The house heard one asr twice on 2026-11-30. It went out properly at 14:30:45;
    an install finished a minute later and its new daemon wrote `came due 9 min ago,
    playing it now` at 14:40:07, and a second install did the same at 14:42:27 with
    `12 min ago`. Looking fifteen minutes back is right for a speaker that was still
    busy with the previous call and wrong for a process that has just been born, so
    the daemon keeps a note of the moments it has dealt with beside its own profile -
    a file, because a variable dies with the process that is being replaced - and the
    next daemon reads it back before it opens its mouth."""
    from muezzin import scheduler as sched

    profile, out = profile_for(tmp_path)
    sev = _heard_recently(profile, 5)
    monkeypatch.setattr(sched, "upcoming", lambda p, now=None, days=2: [sev])
    state = tmp_path / STATE_NAME

    def one_daemon(seconds: float = 10.0) -> bool:
        """Run a daemon over that window and report whether the speakers got the
        recording, which for a file output is the copy landing in the outbox."""
        runner = Runner(profile)
        thread = threading.Thread(target=runner.run_forever, daemon=True)
        thread.start()
        try:
            deadline = time.time() + seconds
            while time.time() < deadline and not (out / "fajr.mp3").exists():
                time.sleep(0.05)
            runner.stop()
            thread.join(10)
        finally:
            runner.shutdown()
        return (out / "fajr.mp3").exists()

    with caplog.at_level(logging.INFO, logger="muezzin.scheduler"):
        assert one_daemon(), "a call five minutes late was not played the first time"
        note = json.loads(state.read_text(encoding="utf-8"))
        assert Runner._moment_key(sev) in (note.get("said") or {}), \
            f"the note beside the profile does not name the call it just made: {note!r}"

        # the speakers have heard it; now bring up another daemon over the same
        # window, which is what an install or a reboot does
        (out / "fajr.mp3").unlink()
        caplog.clear()
        assert not one_daemon(3.0), "a restarted daemon said the same adhan a second time"
        assert "was dealt with already; not saying it again" in caplog.text, \
            "the restarted daemon did not say out loud that it left the call alone"
        assert "moment(s) the speakers have already been through" in caplog.text, \
            "the restarted daemon read the note and never mentioned it"


def test_a_daemon_born_late_over_a_call_says_how_late_it_was(tmp_path, caplog, monkeypatch):
    """A daemon that starts up inside the grace window plays the call it missed - that is
    what the window is for - and the number it writes down is the whole explanation for a
    house that hears an adhan a quarter of an hour after the prayer time. The sentence is
    quoted in the incident notes for the double-asr of 2026-11-30, where it is the trail
    that showed the second one came from a new process and not a stuck speaker, so it has
    to say how late the call was and not merely that one is being played."""
    from muezzin import scheduler as sched

    profile, out = profile_for(tmp_path)
    sev = _heard_recently(profile, 9)
    monkeypatch.setattr(sched, "upcoming", lambda pr, now=None, days=2: [sev])
    runner = Runner(profile)
    thread = threading.Thread(target=runner.run_forever, daemon=True)
    try:
        with caplog.at_level(logging.WARNING, logger="muezzin.scheduler"):
            thread.start()
            deadline = time.time() + 10
            while time.time() < deadline and not (out / "fajr.mp3").exists():
                time.sleep(0.05)
            runner.stop()
            thread.join(10)
    finally:
        runner.shutdown()

    assert (out / "fajr.mp3").exists(), "a call nine minutes late was left unplayed"
    assert "came due 9 min ago, playing it now" in caplog.text, (
        f"the late call was played without saying how late it was: {caplog.text}")



def test_a_note_written_by_something_else_leaves_the_daemon_without_memory(tmp_path, caplog):
    """Two shapes of note are not the daemon's own, and both have to be refused out loud. A
    half-written file left by a crash is not JSON at all; and a file that parses but is a
    list, or a string, is somebody else's data sitting where ours belongs - which is what an
    editor accident or a restoring-over looks like. Either way the daemon has no memory of
    the day and must start that way with a warning naming the file: reading on would mean
    treating an unknown shape as an empty day, which repeats every call the house has heard."""

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        (tmp_path / STATE_NAME).write_text("{ this is not json", encoding="utf-8")
        with caplog.at_level(logging.WARNING, logger="muezzin.scheduler"):
            runner._read_state()
        assert "not something this program wrote" in caplog.text, (
            "a note that is not JSON at all was passed over without a word")
        assert str(tmp_path / STATE_NAME) in caplog.text, (
            "the warning did not name the file it could not make sense of")
        assert not runner._said and not runner._settled, (
            "the unreadable note still left marks behind")

        caplog.clear()
        (tmp_path / STATE_NAME).write_text('["not", "our", "note"]', encoding="utf-8")
        with caplog.at_level(logging.WARNING, logger="muezzin.scheduler"):
            runner._read_state()
        assert "holds list, not the note this program writes" in caplog.text, (
            "a note that parses but is not a note of ours was read as though it were: "
            f"{caplog.text}")
        assert not runner._said and not runner._settled
    finally:
        runner.shutdown()

def test_saving_the_page_does_not_make_a_passed_call_fire_again(tmp_path):
    """Saving the YAML reloads the profile, and the reload used to erase the mark of
    where the day had got to - reasoning that fits an event that has moved to a new
    minute and not one that has not, so a save in the minutes after a call brought
    that call back. What is remembered is now the moment, event and minute together:
    a moved event is a new moment and still fires, an untouched one is not."""

    profile, _ = profile_for(tmp_path)
    sev = _heard_recently(profile, 4)
    runner = Runner(profile)
    try:
        runner._note_said(sev)
        runner.reload(load_profile(tmp_path / "muezzin.yaml"))
        assert runner._dealt_with(sev), \
            "saving the page forgot that the call had already been said"
        moved = ScheduledEvent(sev.when + dt.timedelta(minutes=1), sev.event)
        assert not runner._dealt_with(moved), \
            "an event that moved to a new minute was treated as one already heard"
        note = json.loads((tmp_path / STATE_NAME).read_text(encoding="utf-8"))
        assert Runner._moment_key(sev) in (note.get("said") or {}), \
            "the save left the note behind, so a restart after it would repeat the call"
    finally:
        runner.shutdown()


def test_a_daemon_that_cannot_keep_its_note_says_so(tmp_path, caplog):
    """The note is the whole answer to a repeated adhan, and the machine most likely
    to lose it is a service running as a named account in a folder another account
    set up - the hole the installer leaves open. A daemon that cannot keep its note
    has to say that, because the alternative is one that quietly goes back to
    repeating the house's last call every time it restarts."""

    profile, _ = profile_for(tmp_path)
    # standing where the note belongs is a portable way to be unable to read it or
    # write it, on any system, without inventing an account to do it with
    (tmp_path / STATE_NAME).mkdir()
    sev = _heard_recently(profile, 3)
    runner = Runner(profile)
    try:
        with caplog.at_level(logging.WARNING, logger="muezzin.scheduler"):
            runner._note_said(sev)
        assert "cannot read" in caplog.text, "a note that could not be read was not mentioned"
        assert "cannot write" in caplog.text, "a note that could not be written was not mentioned"
        assert "will be played again" in caplog.text, \
            "the daemon did not say what losing the note costs"
        assert runner._dealt_with(sev), \
            "a note it could not keep left the daemon unsure of what it had already said"
    finally:
        runner.shutdown()


def test_the_note_does_not_carry_moments_past_the_grace_window(tmp_path):
    """A moment refused for being too late answers no question after the grace window
    has passed, and this file is rewritten on every call: without a shelf life it
    grows for as long as the machine lives, on the one folder the service has to be
    able to write. The file is also written by hand here, because a person does
    sometimes open these things, and an entry that is not a moment is none of the
    daemon's business."""

    profile, _ = profile_for(tmp_path)
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=9)
    (tmp_path / STATE_NAME).write_text(json.dumps(
        {"said": {f"asr-adhan@{old.isoformat()}": old.isoformat(),
                  "maghrib-adhan@whenever": "not a moment at all"},
         "settled": {}}), encoding="utf-8")
    runner = Runner(profile)
    try:
        assert runner._said == {}, "the note carried a moment from nine days ago"
        assert runner._settled == {}
    finally:
        runner.shutdown()


PAST_MIDNIGHT = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna, adjustments: {isha: 420}}
media_dir: media
out_dir: "{out}"
http_port: 0
outputs:
  - name: outbox
    kind: file
    host: "{out}"
events:
  - name: late-isha
    at: isha
    media: [dua.mp3]
"""


def test_a_time_written_on_yesterday_s_row_is_still_coming(tmp_path):
    """A high-latitude maghrib at 00:38, or an isha pushed past midnight, is
    written on the previous day with a day marker of +1. A window that starts at
    today never reads that row, so the moment passes with the house silent."""
    profile, _ = profile_for(tmp_path, PAST_MIDNIGHT)
    rows = events_for_date(profile, MONDAY)
    assert rows[0].when.date() == TUESDAY, "the event belongs to yesterday's row"

    now = _wall_clock(TUESDAY, 0.25, "America/New_York")     # ten past midnight
    due = upcoming(profile, now=now, days=1)
    late = [e for e in due if e.event.name == "late-isha"]
    assert late, "the isha that spills past midnight was never scheduled"
    assert late[0].when.date() == TUESDAY
    assert now < late[0].when < _wall_clock(TUESDAY, 2.0, "America/New_York")
    assert all(e.when >= now for e in due)


def test_a_config_save_while_a_speaker_is_busy_does_not_cut_the_note_short(tmp_path,
                                                                          monkeypatch):
    """reload() used to close the old players on the panel thread. Closing a Cast
    backend stops the stream it is holding, so saving the YAML in the middle of an
    adhan ended the adhan. The old players now wait until the player thread is
    between plays - and the panel still returns straight away."""

    profile, out = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        old_backend = runner.backends["outbox"]
        closed = []
        monkeypatch.setattr(old_backend, "close", lambda: closed.append(True))
        started, hold = threading.Event(), threading.Event()
        real_play = old_backend.play

        def slow_play(paths, volume, members=None):
            started.set()
            assert hold.wait(10), "the play was cut off"
            real_play(paths, volume, members)

        monkeypatch.setattr(old_backend, "play", slow_play)
        runner._pending.put(events_for_date(profile, TUESDAY)[0])
        assert started.wait(5), "the player thread never started"

        path = write(tmp_path, BASE.replace("{out}", str(tmp_path / "outbox").replace("\\", "/"))
                     + "hijri_offset: 1\n")
        done = []

        def timed_reload():
            runner.reload(load_profile(path))
            done.append(True)

        thread = threading.Thread(target=timed_reload, daemon=True)
        thread.start()
        thread.join(5)
        assert done, "saving the config blocked on the speaker"
        assert not closed, "the old player was closed while it was still playing"

        hold.set()
        deadline = time.time() + 5.0
        while not closed and time.time() < deadline:
            time.sleep(0.05)
        assert closed, "the retired player was never shut down"
        assert (out / "fajr.mp3").read_bytes() == b"ID3\x03fake", "the whole adhan was played"
    finally:
        runner.shutdown()


def test_disabling_an_output_waits_for_the_note_it_was_playing(tmp_path, monkeypatch):
    """The panel's toggle takes a speaker out of service. If it yanks the player
    away mid-stream the last thing the house hears is half a call to prayer."""

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        backend = runner.backends["outbox"]
        closed = []
        monkeypatch.setattr(backend, "close", lambda: closed.append(True))
        started, hold = threading.Event(), threading.Event()
        monkeypatch.setattr(backend, "play",
                            lambda paths, volume, members=None: (started.set(), hold.wait(10)))
        runner._pending.put(events_for_date(profile, TUESDAY)[0])
        assert started.wait(5), "the player thread never started"

        runner.set_enabled("outbox", False)
        assert "outbox" not in runner.backends, "the output is off from the panel's point of view"
        assert not closed, "the player was closed while it was still playing"
        hold.set()
        deadline = time.time() + 5.0
        while not closed and time.time() < deadline:
            time.sleep(0.05)
        assert closed, "the retired player was never shut down"
    finally:
        runner.shutdown()


SLOW_HOUSE = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna, adjustments: {dhuhr: 0}}
media_dir: media
out_dir: "{out}"
http_port: 0
outputs:
  - name: nest
    kind: google_cast
    target: Study speaker
  - name: box
    kind: lan_box
    host: 127.0.0.1
  - name: drawer
    kind: file
    host: "{out}"
  - name: porch
    kind: google_cast
    target: Porch speaker
    lead_seconds: 0
events:
  - name: fajr-adhan
    at: fajr
    media: [fajr.mp3]
"""


def test_the_slowest_speaker_an_event_wants_sets_the_lead(tmp_path, monkeypatch):
    """A speaker on the network has to be found by name, connected to, and told to
    fetch a file before anyone hears a note, and that costs seconds nobody can know
    in advance. So the moment is paid for a little early, by as much as the slowest
    speaker this event wants needs. A Cast target pays for the rooms behind it as
    well: a group's level is borrowed from each speaker inside it, which is another
    round of asking done at the same time as finding the group. What a profile says
    for one speaker beats what its kind usually costs, and `lead_seconds: 0` is an
    answer, not an absence: exactly on the minute."""
    from muezzin import scheduler

    profile, _ = profile_for(tmp_path, SLOW_HOUSE)
    assert lead_of([profile.output("nest")]) == 12.0, \
        "a Nest on the LAN pays the Cast number whether or not it has rooms behind it: " \
        "membership is a fact about the network, and the lead is paid before anyone knows"
    assert lead_of([profile.output("box")]) == 1.0        # a box one request away
    assert lead_of([profile.output("drawer")]) == 0.0     # writing a file is instant
    assert lead_of([profile.output("porch")]) == 0.0      # told to be exactly on time
    assert lead_of([]) == 0.0

    monkeypatch.setattr(Runner, "_build_backends", lambda self: {})
    runner = Runner(profile)
    try:
        sev = events_for_date(profile, TUESDAY)[0]
        names = [o.name for o in profile.targets_for(sev.event)]
        assert names == ["nest", "box", "drawer", "porch"]
        assert runner.lead(sev) == 12.0, "the slowest target is the one that gets paid for"
    finally:
        runner.shutdown()

    # closing a parked player means talking to a speaker, and a speaker that has
    # gone quiet answers slowly, so that work stops when the moment is close
    assert tidy_is_safe(1000.0, 0.0)
    assert not tidy_is_safe(scheduler.IDLE_TIDY - 1.0, 0.0)


def test_a_parked_player_waits_for_a_quiet_moment(tmp_path, monkeypatch):
    """The daemon spends its life asleep between calls, and that is where it shuts
    down the players a reload parked. Half a minute before Fajr is not a quiet
    moment: that talk with a sleeping speaker is on its own long enough to be the
    reason the house hears the call late."""

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        closed = []

        def tidy_and_wake():
            closed.append(True)
            runner._stop.set()            # end the sleep just after the first tidy

        monkeypatch.setattr(runner, "_close_retired", tidy_and_wake)
        monkeypatch.setattr(runner._stop, "wait", lambda seconds: None)   # no real waiting
        runner._sleep(4.0, runner.generation)
        assert not closed, "the speakers were tidied up four seconds before a call"
        runner._sleep(45.0, runner.generation)
        assert closed, "with 45 seconds to spare the parked player should have been closed"
    finally:
        runner.shutdown()


def test_stop_follows_the_player_a_reload_parked(tmp_path, monkeypatch):
    """A household pressed stop thirty-five times and was told each time that nothing
    of theirs was playing, while a recitation was two minutes deep into four rooms.
    Measured on their LAN on 2026-11-28: a test began on a group at 17:20:12, four
    saves of the profile by 17:20:23 - the group's level slider, then a room under it -
    moved that player out of service while it was still streaming, and stop only ever
    asked the player the saves had replaced, whose idea of what is live is empty.
    Parking that player rather than closing it is correct, because closing one mid-call
    would truncate the adhan; the fault is that the parked one was the only thing still
    making a sound and nothing was asking it."""


    profile, _ = profile_for(tmp_path)

    class Player:
        def __init__(self, name, answers):
            self.cfg = SimpleNamespace(name=name)
            self.answers = answers
            self.asks = 0

        def stop(self):
            self.asks += 1
            return self.answers

        def close(self):
            pass

    monkeypatch.setattr(Runner, "_build_backends", lambda self: {})
    runner = Runner(profile)
    try:
        replaced = Player("outbox", False)    # what `backends` holds now: nothing of ours
        streaming = Player("outbox", True)    # parked by a save, still carrying the file
        elsewhere = Player("kitchen", True)   # parked, but never this output's to stop
        runner.backends["outbox"] = replaced
        runner._retired.extend([streaming, elsewhere])

        assert runner.stop_playing("outbox") == ["outbox"]
        assert streaming.asks == 1, "the player still streaming is the one the ask is for"
        assert replaced.asks == 1, \
            "the current one is asked too, and not skipped at the first yes: stopping " \
            "at the first true answer would leave a second player streaming anyway"
        assert elsewhere.asks == 0, "a parked player belongs to the output it was built for"

        with pytest.raises(ValueError, match="no output named"):
            runner.stop_playing("nowhere")
    finally:
        runner.shutdown()


def test_a_retired_player_that_will_not_close_is_named_and_the_rest_still_go(caplog):
    """A reload retires whatever it replaced: an output's player, and possibly the media
    server that was serving URLs to it. They are closed under whichever name they answer to,
    and one that raises on the way out is written down and walked around - a reload that
    stopped halfway would leave the schedule holding half the old players and half the new,
    which is the state nobody is looking at when they check whether the change worked. So
    both halves matter: the name in the log, and everything after the failure still closed."""

    class Stuck:
        def close(self):
            raise OSError("the socket is still held")

    class Closed:
        asks = 0

        def close(self):
            self.asks += 1

    class OnlyStops:
        """A media server: it has no `close`, only `stop`, and is retired under that name."""

        asks = 0

        def stop(self):
            self.asks += 1

    closed, stopper = Closed(), OnlyStops()
    retired = [closed, Stuck(), stopper]
    with caplog.at_level(logging.WARNING):
        _let_the_retired_go(retired)

    assert retired == [], "the list was left holding a thing it had already tried to close"
    assert closed.asks == 1
    assert stopper.asks == 1, (
        "a retired thing that only answers to `stop` was not stopped")
    assert "did not close cleanly" in caplog.text, caplog.text
    assert "the socket is still held" in caplog.text, (
        "the complaint was swallowed without naming what would not let go")


def test_two_speakers_hear_the_call_at_the_same_instant(tmp_path):
    """One speaker that spends six seconds being found on the network used to make
    the wired box in the kitchen start six seconds behind it, so the house heard
    the adhan twice, badly out of step. Each speaker is handed the recording on its
    own thread, and the event still counts as unfinished until the last one is
    done, so a test click cannot interrupt a call that is going out."""

    text = BASE.replace('    host: "{out}"',
                        '    host: "{out}"\n  - name: slow\n    kind: file\n    host: "{out}"')
    profile, _ = profile_for(tmp_path, text)
    runner = Runner(profile)
    try:
        order, hold = [], threading.Event()

        class Slow:
            def play(self, paths, volume=None, members=None):
                order.append("slow in")
                hold.wait(10)
                order.append("slow out")

            def close(self):
                pass

        class Quick:
            def play(self, paths, volume=None, members=None):
                order.append("quick")

            def close(self):
                pass

        runner.backends = {"slow": Slow(), "outbox": Quick()}
        sev = events_for_date(profile, TUESDAY)[0]
        runner._pending.put(sev)
        deadline = time.time() + 5.0
        while "quick" not in order and time.time() < deadline:
            time.sleep(0.05)
        assert "quick" in order, "one slow speaker held the other one back"
        assert runner._pending.unfinished_tasks, "the call was counted as finished while a " \
                                                 "speaker was still playing it"
        hold.set()
        deadline = time.time() + 5.0
        while runner._pending.unfinished_tasks and time.time() < deadline:
            time.sleep(0.05)
        assert not runner._pending.unfinished_tasks
        assert order.count("slow out") == 1, "the slow speaker was cut off"
    finally:
        runner.shutdown()


SOON = """
location: {latitude: 40.7128, longitude: -74.006, timezone: America/New_York}
method: {preset: isna, adjustments: {dhuhr: 0}}
media_dir: media
out_dir: "{out}"
http_port: 0
outputs:
  - name: drawer
    kind: file
    host: "{out}"
    lead_seconds: {lead}
events:
  - name: dhuhr-call
    at: dhuhr
    offset_min: {shift}
    media: [dua.mp3]
"""


def test_the_sound_goes_out_before_the_time_it_belongs_to(tmp_path):
    """The promise the lead exists for: the first note is in the air at the
    computed time rather than a few seconds after it, because the daemon woke late
    and the speaker then needed seconds to find itself on the network. `when` is
    not moved - the page and `muezzin next` still print the time the sun gives."""


    now = dt.datetime.now(ZoneInfo("America/New_York"))
    today = now.date()
    base = calc.compute_times(calc.Location(40.7128, -74.006, "America/New_York"),
                              today, calc.PRESETS["isna"])
    due = _wall_clock(today, base.dhuhr, "America/New_York", base.utc_offset_hours)
    # `offset_min:` only comes in whole minutes, so nudge dhuhr to somewhere in the
    # next minute or so and let the lead pay for the rest of the way to a moment
    # about six seconds from now
    shift = int((now + dt.timedelta(seconds=30) - due).total_seconds() // 60) + 1
    when = due + dt.timedelta(minutes=shift)
    lead = (when - (now + dt.timedelta(seconds=6))).total_seconds()
    assert 0.0 < lead < 600.0, f"the test put the call at {lead:.0f} s out, which does not fit"

    profile, _ = profile_for(tmp_path, SOON.replace("{shift}", str(shift))
                             .replace("{lead}", f"{lead:.3f}"))
    sev = events_for_date(profile, today)[0]
    assert abs((sev.when - when).total_seconds()) < 1.0, "the call is not where the test put it"

    runner = Runner(profile)
    played = []

    class Stamp:
        def play(self, paths, volume=None, members=None):
            played.append(dt.datetime.now(dt.timezone.utc))

        def close(self):
            pass

    runner.backends = {"drawer": Stamp()}
    thread = threading.Thread(target=runner.run_forever, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 20.0
        while not played and time.time() < deadline:
            time.sleep(0.05)
    finally:
        runner.stop()
        thread.join(10)
        runner.shutdown()

    assert played, "the daemon never handed the recording to the speaker"
    early = (sev.when.astimezone(dt.timezone.utc) - played[0]).total_seconds()
    assert early > 0.0, f"the call started {abs(early):.1f} s after the time it belongs to"
    assert abs(early - lead) < 4.0, f"started {early:.1f} s early, wanted {lead:.1f} s"


# --- the two days a year the zone moves its own clock -------------------------
#
# The engine solves a whole day against one civil offset, the one the zone had at the
# middle of it, and the numbers that come out are hours on that scale. Most days the
# clock on the wall agrees with that scale, and nothing about it matters. Twice a year it
# does not, and then a number can name a minute no clock ever showed, or one that showed
# twice. The tests below are about paying for that difference.

SPRING = dt.date(2026, 3, 8)      # 02:00 -> 03:00 in America/New_York
FALLBACK = dt.date(2026, 11, 1)   # 02:00 -> 01:00: an hour that happens twice
HALF_HOUR = dt.date(2026, 10, 4)  # 02:00 -> 02:30 in Australia/Lord_Howe
ERIE = calc.Location(42.0995, -80.0565, "America/New_York")
SANTIAGO = calc.Location(-33.45, -70.66, "America/Santiago")


def test_a_day_carries_the_offset_its_zone_had_at_its_midday():
    """The scale the numbers sit on travels with them, instead of being guessed at."""
    for day, offset in ((SPRING, -4.0), (FALLBACK, -5.0), (dt.date(2026, 1, 15), -5.0)):
        times = calc.compute_times(ERIE, day, calc.PRESETS["isna"])
        assert times.utc_offset_hours == offset, f"{day} was solved on the wrong scale"


def test_a_morning_that_jumps_forward_fires_at_the_instant_the_sun_meant():
    """Half past two on that scale is a minute no clock showed, but it is still a real
    moment, and it is the moment the speakers are supposed to sound at."""
    when = _wall_clock(SPRING, 2.5, "America/New_York", -4.0)
    # The scale runs an hour ahead of the clock that was still on the wall at that
    # moment, so the reading it had was half past one, not half past three.
    assert (when.day, when.hour, when.minute) == (8, 1, 30)
    assert when.utcoffset() == dt.timedelta(hours=-5)
    # Read as a wall clock instead - which is what this code used to do - the same
    # number names a moment an hour later: a call an hour late, once a year.
    late = _wall_clock(SPRING, 2.5, "America/New_York")
    assert late - when == dt.timedelta(hours=1)
    assert late.strftime("%H:%M") == "02:30", "02:30 is the minute that morning skipped"


def test_an_hour_that_comes_around_twice_still_names_one_moment():
    """On a 25-hour day one reading happens twice, and the offset a number was measured
    against is what says which pass through that hour it means."""
    first = _wall_clock(FALLBACK, 1.5, "America/New_York", -4.0)
    again = _wall_clock(FALLBACK, 1.5, "America/New_York", -5.0)
    assert first.utcoffset() == dt.timedelta(hours=-4)
    assert again.utcoffset() == dt.timedelta(hours=-5)
    assert (first.hour, first.minute) == (again.hour, again.minute) == (1, 30)
    # Two datetimes sharing one tzinfo subtract as their wall fields, so the instants
    # themselves are what has to be compared.
    first_utc = first.astimezone(dt.timezone.utc)
    again_utc = again.astimezone(dt.timezone.utc)
    assert again_utc - first_utc == dt.timedelta(hours=1)


def test_a_zone_that_moves_by_half_an_hour_moves_by_half_an_hour():
    """Lord Howe Island shifts its clocks by thirty minutes, so the error there was
    thirty minutes rather than an hour. The fix is the arithmetic, not a constant."""
    when = _wall_clock(HALF_HOUR, 2.0, "Australia/Lord_Howe", 11.0)
    assert (when.hour, when.minute) == (1, 30)
    assert when.utcoffset() == dt.timedelta(hours=10, minutes=30)
    late = _wall_clock(HALF_HOUR, 2.0, "Australia/Lord_Howe")
    assert late - when == dt.timedelta(minutes=30)


def test_an_ordinary_day_comes_back_with_the_numbers_it_went_in_with():
    """The other 364 days of the year: a wall reading and the value are the same thing,
    and a timetable that has always been right stays exactly as it was."""
    times = calc.compute_times(ERIE, dt.date(2026, 6, 21), calc.PRESETS["isna"])
    shown = clock_hours(times, ERIE.timezone)
    given = {k for k in PRAYER_KEYS if getattr(times, k, None) is not None}
    assert set(shown) == given, "a time that exists is never dropped on the way to the page"
    for key in given:
        assert shown[key] == pytest.approx(getattr(times, key), abs=1.0 / 3600)


def test_a_midnight_inside_the_gap_is_fired_when_the_sun_says_it_is():
    """Chile springs forward at midnight, so the midnight belonging to 2026-09-05 falls
    in an hour that no clock in Santiago showed. The instant is the one the sun was at,
    and the row printed for that day names the reading that instant really had."""

    day = dt.date(2026, 9, 5)
    times = calc.compute_times(SANTIAGO, day, calc.PRESETS["isna"])
    assert times.utc_offset_hours == -4.0
    when = _wall_clock(day, times.midnight, SANTIAGO.timezone, times.utc_offset_hours)
    assert (when.day, when.hour, when.minute) == (6, 1, 41)
    assert when.utcoffset() == dt.timedelta(hours=-3)
    # Read the old way it was scheduled for 00:41 on the morning it lands on, a minute
    # that morning did not have.
    assert _wall_clock(day, times.midnight, SANTIAGO.timezone).strftime("%H:%M") == "00:41"
    midnight = dt.datetime(2026, 9, 5, tzinfo=ZoneInfo(SANTIAGO.timezone))
    shown = clock_hours(times, SANTIAGO.timezone)["midnight"]
    assert abs(shown * 3600.0 - (when - midnight).total_seconds()) < 2.0
    assert shown > 24.0, "it belongs to the next morning, and the table says +1"


SANTIAGO_YAML = """
location: {latitude: -33.45, longitude: -70.66, timezone: America/Santiago}
method: {preset: isna}
media_dir: media
out_dir: "{out}"
http_port: 0
outputs:
  - name: outbox
    kind: file
    host: "{out}"
events:
  - name: midnight-call
    at: midnight
    media: [fajr.mp3]
"""


def test_the_row_a_person_reads_and_the_call_that_fires_are_one_event(tmp_path):
    """The whole promise a timetable makes, on the awkward day: the minute in the column
    and the moment the speakers sound are the same event, not an hour apart."""

    day = dt.date(2026, 9, 5)
    profile, _ = profile_for(tmp_path, SANTIAGO_YAML)
    fired = events_for_date(profile, day)
    assert [e.event.name for e in fired] == ["midnight-call"]
    times = calc.compute_times(profile.location, day, profile.params,
                               asr_shadow=profile.asr_shadow,
                               adjustments=profile.adjustments)
    shown = clock_hours(times, profile.location.timezone)["midnight"]
    midnight = dt.datetime(day.year, day.month, day.day,
                           tzinfo=ZoneInfo(profile.location.timezone))
    assert abs(shown * 3600.0 - (fired[0].when - midnight).total_seconds()) < 2.0


def test_the_line_the_daemon_opens_with_says_which_build_it_is(tmp_path, caplog):
    """The one question a report about a machine nobody can walk over to is able to answer
    is which build that machine is running. The page answers it, and so does the entry in
    Installed apps - and neither of those is reachable from a machine whose page will not
    open. Measured on 2026-11-28 on a service that had been running since the day before: the
    line the daemon wrote as it started named the place and the method but not the build, and
    the file its stdout was pointed at held nought bytes, so on that machine the number could
    not be read from anywhere a person was actually standing."""

    profile, _ = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        # The opening line comes before the loop, and the stop flag is what a real service
        # sets on its way out: set it first and this reads the opening line without sitting
        # in the loop until the next fajr.
        runner._stop.set()
        with caplog.at_level(logging.INFO, logger="muezzin.scheduler"):
            runner.run_forever()
        assert release_version() in caplog.messages[0], \
            f"the daemon opens without saying which build it is: {caplog.messages[0]!r}"
    finally:
        runner.shutdown()


def test_an_appointment_is_named_by_the_minute_it_is_nearest_to():
    """A6, measured in a real house on 2026-12-03: maghrib's moment fell at 16:48:52, so
    the page's prayer table printed 16:49 while the page's own list of what is coming
    printed 16:48. One profile, one screen, two minutes, and nothing on it saying which
    minute the rooms would start making noise in. A table has always rounded a decimal
    hour; an appointment line used to cut the seconds off instead. Both say the nearest
    minute now, and this is the reading of that minute kept honest about hours and days.
    """

    zone = ZoneInfo("America/New_York")
    at = dt.datetime(2026, 12, 3, 16, 48, 52, tzinfo=zone)
    assert printed_minute(at).strftime("%H:%M") == "16:49"
    assert printed_minute(at.replace(second=29)).strftime("%H:%M") == "16:48"
    # Exactly on the half-minute goes up, whichever way a float happened to land: true
    # night on this same day fell at 23:28:30.6 and the tables were saying 23:29.
    assert printed_minute(at.replace(minute=28, second=30)).strftime("%H:%M") == "16:29"
    # The nearest minute can be in the next hour, and for a late isha the next day: 16:59:41
    # is a five o'clock call, and 23:59:41 belongs to tomorrow's date.
    next_hour = at.replace(minute=59, second=41)
    next_day = dt.datetime(2026, 12, 3, 23, 59, 41, tzinfo=zone)
    assert printed_minute(next_hour).strftime("%H:%M") == "17:00"
    moved = printed_minute(next_day)
    assert (moved.day, moved.strftime("%H:%M")) == (4, "00:00")
    for moment in (at, next_hour, next_day):
        shifted = (printed_minute(moment) - moment).total_seconds()
        assert abs(shifted) <= 30.0, "a reading moved the call it was meant to describe"


def test_the_table_and_the_appointment_line_cannot_name_two_minutes_for_one_call():
    """The disagreement was between two surfaces, so the pin goes between two surfaces: for
    every prayer a table row prints, that row's minute is the minute the appointment line
    prints, and the table's day marker agrees with the date the line lands on. Sweeping
    ordinary days and one where the zone moved its own clock, and counting so the sweep
    cannot quietly stop covering the cases that used to disagree - a moment whose seconds
    reached 30, like this house's maghrib at :52 on 2026-12-03.
    """
    from muezzin import cli, web

    swept = 0
    half_past = 0
    for loc, day, preset in ((ERIE, dt.date(2026, 12, 3), "isna"),
                             (ERIE, dt.date(2026, 6, 21), "isna"),
                             (SANTIAGO, dt.date(2026, 9, 5), "isna"),
                             (SANTIAGO, dt.date(2026, 12, 21), "isna")):
        times = calc.compute_times(loc, day, calc.PRESETS[preset])
        hours = clock_hours(times, loc.timezone)
        for key in PRAYER_KEYS:
            raw = getattr(times, key, None)
            if raw is None or key not in hours:
                continue
            swept += 1
            when = _wall_clock(day, raw, loc.timezone, times.utc_offset_hours)
            half_past += 1 if when.second * 1_000_000 + when.microsecond >= 30_000_000 else 0
            line = printed_minute(when)
            table = cli._fmt(hours[key])
            # The page's own table is the other half of the original pair.
            assert web._fmt(hours[key])[:5] == table[:5], f"{loc.timezone} {day} {key}"
            assert line.strftime("%H:%M") == table[:5], (
                f"{loc.timezone} {day} {key}: a table row says {table} while the "
                f"appointment line says {line.strftime('%H:%M')}")
            marker = "+" if "+1" in table else "-" if "-1" in table else ""
            off = (line.date() - day).days
            assert marker == ("+" if off > 0 else "-" if off < 0 else ""), (
                f"{loc.timezone} {day} {key}: the table marks it {table!r} but the line "
                f"lands on {line.date()}")
    assert swept > 20, f"the sweep stopped covering days: {swept} rows"
    assert half_past > 4, f"the sweep stopped reaching the half-minute cases: {half_past}"


def test_an_event_whose_only_speaker_was_switched_off_says_who_it_skipped(tmp_path, caplog):
    """Switching a speaker off from the panel is a thing people do before bed, and an event
    that used to reach it now reaches nothing. The schedule still runs, the log is the only
    trace left, and "the daemon is quiet" looks the same as "the daemon worked"."""

    profile, out = profile_for(tmp_path)
    runner = Runner(profile)
    try:
        runner.set_enabled("outbox", False)
        with caplog.at_level(logging.WARNING):
            runner.fire(events_for_date(profile, TUESDAY)[0])
        assert not list(out.glob("*")), (
            "an output that is off still received the adhan; the guard below is about a fire "
            "that should reach nothing")
        assert "no enabled output matched" in caplog.text, caplog.text
        assert "fajr-adhan" in caplog.text, (
            "the log did not name the event that reached nothing")
        assert "(all)" in caplog.text, (
            "an event with no `targets:` line has to be reported as aimed at everything, or a "
            "quiet morning leaves no clue about which output was missing")
    finally:
        runner.shutdown()


def test_an_output_named_as_a_target_with_no_player_behind_it_does_not_silence_the_rest(
        tmp_path, caplog):
    """The profile can name an output that this daemon has no player for - switched off in
    the file, or left out of the set the daemon built. The house still has to hear the adhan
    from the speakers that do have a player, and the log has to say which name stayed quiet
    instead of the fire dying on a lookup."""

    text = BASE.replace(
        '  - name: outbox\n    kind: file\n    host: "{out}"',
        '  - name: outbox\n    kind: file\n    host: "{out}"\n'
        '  - name: porch\n    kind: file\n    host: "{out}/porch"',
    ).replace("media: [fajr.mp3]", "media: [fajr.mp3]\n    targets: [porch, outbox]")
    profile, out = profile_for(tmp_path, text)
    porch = out / "porch"
    assert {o.name for o in profile.outputs} == {"outbox", "porch"}, (
        "this profile stopped having the two outputs the test needs")
    runner = Runner(profile)
    try:
        del runner.backends["outbox"]
        with caplog.at_level(logging.WARNING):
            runner.fire(events_for_date(profile, TUESDAY)[0])
        assert (porch / "fajr.mp3").exists(), (
            "one output with no player behind it took the whole event down with it")
        assert not (out / "fajr.mp3").exists(), "the nameless output played anyway"
        assert "outbox" in caplog.text, caplog.text
        assert "no player" in caplog.text, (
            "the log did not say that the missing player is why this one stayed quiet")
    finally:
        runner.shutdown()
