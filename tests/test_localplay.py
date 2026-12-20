"""Local playback, the one part of the program that has to know which operating
system it is on.

Nothing here needs a speaker. The thing worth pinning down is the *choosing*:
which player a machine would use, what happens when it has none, and that a
player which fails produces a clean refusal instead of a stack trace. A house
should be able to run this on a Pi, a Windows PC or a Mac in a cupboard and get
the same behaviour out of whichever machine it landed on.
"""
from __future__ import annotations

import base64
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from muezzin import localplay
from muezzin.backends import BackendError, PcSpeakersBackend
from muezzin.box import Box

# the same stub trick the box tests use: instead of a speaker, a command that
# records what it was handed so the test can read it back. With `python -c`,
# sys.argv[0] is "-c", so argv[1] is the marker and argv[2:] is what we passed.
STUB = ("import sys,pathlib; pathlib.Path(sys.argv[1]).write_text("
        "sys.argv[2] + '|' + str(len(sys.argv) - 2))")


def pick(which: dict[str, str]):
    """Pretend this machine is a machine where exactly these commands exist."""
    return lambda name: which.get(name)


def test_windows_needs_nothing_installed(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(localplay.shutil, "which", pick({}))
    name, cmd = localplay.candidate()
    assert name == localplay.WINMM and cmd == []


def test_macos_uses_the_player_that_ships_with_it(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(localplay.shutil, "which", pick({"afplay": "/usr/bin/afplay"}))
    assert localplay.candidate() == ("afplay", ["afplay"])


def test_a_mac_without_afplay_says_so_about_macos(monkeypatch):
    """The advice has to be the advice for the machine you are actually on: a
    Linux install command on a Mac is a dead end and an insult to the reader."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(localplay.shutil, "which", pick({}))
    assert localplay.candidate() == ("none", [])
    advice = localplay.install_advice()
    assert "afplay" in advice and "apt" not in advice


def test_linux_takes_the_smallest_thing_that_plays_mp3(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(localplay.shutil,
                        "which", pick({"aplay": "/usr/bin/aplay", "mpg123": "/usr/bin/mpg123"}))
    assert localplay.candidate() == ("mpg123", ["mpg123", "-q"])


def test_a_linux_box_with_only_wav_playback_still_gets_an_answer(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(localplay.shutil, "which", pick({"paplay": "/usr/bin/paplay"}))
    assert localplay.candidate() == ("paplay", ["paplay"])


def test_a_machine_with_nothing_names_what_to_install(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(localplay.shutil, "which", pick({}))
    assert localplay.candidate() == ("none", [])
    advice = localplay.install_advice()
    assert "mpg123" in advice and "apt" in advice and "--player" in advice


def test_an_explicit_player_beats_the_guess(tmp_path):
    """--player is how a person with a player under another name gets their sound,
    and it is what the tests use in place of a speaker."""
    marker = tmp_path / "what-it-got"
    used = localplay.play_file(tmp_path / "fajr.mp3",
                               player=[sys.executable, "-c", STUB, str(marker)])
    assert used == Path(sys.executable).name
    # one file argument only, and it is the file we were asked to play
    got, extra = marker.read_text().split("|")
    assert Path(got).name == "fajr.mp3" and extra == "1"


def test_a_player_that_is_not_there_is_a_refusal_not_a_crash(tmp_path):
    with pytest.raises(localplay.LocalPlaybackError) as caught:
        localplay.play_file(tmp_path / "fajr.mp3", player=["no-such-player-anywhere"])
    assert "no-such-player-anywhere" in str(caught.value)


def test_a_player_that_refuses_the_file_says_which_exit_code(tmp_path):
    with pytest.raises(localplay.LocalPlaybackError) as caught:
        localplay.play_file(tmp_path / "fajr.mp3",
                            player=[sys.executable, "-c", "import sys; sys.exit(3)"])
    assert "exit 3" in str(caught.value)


def test_winmm_is_only_claimed_where_winmm_exists(monkeypatch, tmp_path):
    """The built-in path is chosen by platform, and the platform can be wrong in
    a test: the honest answer is a refusal, not a silent nothing."""
    monkeypatch.setattr(sys, "platform", "win32")
    if hasattr(localplay.ctypes, "windll"):
        pytest.skip("this really is Windows, where the built-in path should work")
    with pytest.raises(localplay.LocalPlaybackError) as caught:
        localplay.play_file(tmp_path / "fajr.mp3")
    assert "winmm" in str(caught.value)


def test_the_machine_speakers_report_their_name_in_the_error(tmp_path, monkeypatch):
    """An output's name is how a person finds which line of their profile to fix,
    so it has to be in the message that reaches the log."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(localplay.shutil, "which", pick({}))

    class Cfg:
        name = "attic-pc"
        volume = None

    wav = tmp_path / "test-chime.wav"
    wav.write_bytes(b"RIFF")
    with pytest.raises(BackendError) as caught:
        PcSpeakersBackend(Cfg()).play([wav])
    assert "attic-pc" in str(caught.value) and "mpg123" in str(caught.value)



def test_a_local_player_ended_by_the_stop_button_reports_a_stop_not_a_refusal(
        tmp_path, monkeypatch):
    """`muezzin stop`, and the page's stop button, end a file that was still going. A player
    that is told to stop nearly always comes back with a nonzero code, and the code right
    below this one reads any nonzero code as "the machine refused this recording". Without
    the distinction, every stop a person asked for would be logged as a failed adhan, and a
    household looking for whether the prayer was played would read a refusal that never
    happened."""

    class FakeProc:
        def __init__(self, args):
            self.returncode = 0

        def terminate(self):
            # a player told to stop comes back nonzero, which is the whole trap
            self.returncode = 1

        def wait(self, timeout=None):
            if self.returncode == 0:
                localplay.stop_all()   # the ask, arriving while the wait sits on it
            return self.returncode

    monkeypatch.setattr(localplay.subprocess, "Popen", FakeProc)
    clip = tmp_path / "adhan.wav"
    clip.write_bytes(b"RIFF")
    with pytest.raises(localplay.Stopped) as caught:
        localplay.play_file(clip, player=["stub-player", "-x"])
    assert "stopped playing adhan.wav when asked to" in str(caught.value), (
        f"the stop a person asked for is reported as something else: {caught.value}")

def test_a_box_refuses_before_it_fetches_anything(tmp_path):
    """No point pulling a recording across the house to find there is nothing to
    play it with."""
    b = Box("quiet-box", port=0)
    b.player_name, b.player_cmd = "none", []
    with pytest.raises(RuntimeError) as caught:
        b.play([], {})
    assert "no player" in str(caught.value).lower()


def test_a_box_with_a_player_hands_it_one_file(tmp_path):
    marker = tmp_path / "marker"
    b = Box("stub-box", port=0)
    b.player_name, b.player_cmd = "stub", [sys.executable, "-c", STUB, str(marker)]
    b.play([], {"maghrib.mp3": base64.b64encode(b"ID3" + bytes([3]) + b"audio").decode()})
    assert Path(marker.read_text().split("|")[0]).name == "maghrib.mp3"
    assert b.last["played"] == ["maghrib.mp3"]


class FakeWinmm:
    """Records the MCI commands this program would send, and can refuse one of
    them the way a real Windows audio path here did: `setvolume` answered 261,
    "the driver cannot recognize the specified command"."""

    def __init__(self, refuse=()):
        self.sent: list[str] = []
        self.refuse = set(refuse)

    def mciSendStringW(self, command, buf, size, hwnd):
        self.sent.append(command.split()[0])
        return 261 if command.split()[0] in self.refuse else 0

    def mciGetErrorStringW(self, rc, buf, size):
        buf.value = "The driver cannot recognize the specified command."


def use_fake_winmm(monkeypatch, refuse=()):
    winmm = FakeWinmm(refuse)
    fake_ctypes = SimpleNamespace(windll=SimpleNamespace(winmm=winmm),
                                  create_unicode_buffer=lambda size: SimpleNamespace(value=""))
    monkeypatch.setattr(localplay, "ctypes", fake_ctypes)
    monkeypatch.setattr(sys, "platform", "win32")
    return winmm


def test_the_machines_own_level_is_never_touched(tmp_path, monkeypatch):
    """`setvolume` is MCI's way of changing the level of the computer muezzin runs
    on. That level belongs to whoever is in the room, and the call was already
    unreliable on real hardware, so it is gone from the sequence rather than
    merely optional: open, play, close, in that order and nothing else."""
    winmm = use_fake_winmm(monkeypatch)
    assert localplay.play_file(tmp_path / "fajr.mp3") == localplay.WINMM
    assert winmm.sent == ["open", "play", "close"]
    assert "setvolume" not in winmm.sent


def test_the_file_is_closed_even_when_playback_fails(tmp_path, monkeypatch):
    """The daemon plays all day long; every failed attempt must not leave an alias
    and a file handle behind."""
    winmm = use_fake_winmm(monkeypatch, refuse={"play"})
    with pytest.raises(localplay.LocalPlaybackError):
        localplay.play_file(tmp_path / "fajr.mp3")
    assert winmm.sent == ["open", "play", "close"]


def test_a_local_player_that_refused_the_ask_to_stop_is_still_told_it_was_asked(
        tmp_path, monkeypatch, caplog):
    """`muezzin stop`, and the page's stop button, end with a count of how many players were
    silenced. A player that exited on its own in the moment between the file finishing and the
    ask complains when it is told to stop, and that complaint is not the daemon's problem: the
    house is already quiet. So it is logged at information level and left out of the count -
    while still being marked as asked, because the thread that was watching that player reads
    the mark to decide whether an exit was one it caused (which is nothing to report) or one
    that came from nowhere (which is a failed adhan). Mark only the successes and every
    self-exited player becomes a playback error in the log."""

    class Calm:
        def __init__(self):
            self.asked = False
            self.asks = 0

        def stop_with(self):
            self.asks += 1

    class Grumpy:
        def __init__(self):
            self.asked = False

        def stop_with(self):
            raise OSError("the player closed the door")

    calm, grumpy = Calm(), Grumpy()
    monkeypatch.setattr(localplay, "_playing", [calm, grumpy])
    with caplog.at_level(logging.INFO):
        assert localplay.stop_all() == 1, (
            "a player that had already gone was counted as one this call silenced")
    assert calm.asks == 1
    assert calm.asked and grumpy.asked, (
        "the player that refused was not marked as asked, so the thread watching it will read "
        "its exit as one that came from nowhere")
    assert "the player closed the door" in caplog.text, (
        "the complaint was dropped without a word, which is how a silent house stays a mystery")


def test_a_stalled_player_is_terminated_killed_and_named_in_the_refusal(tmp_path, monkeypatch):
    """A stream that stalls must not hold a speaker for the rest of the day. After
    PLAY_SECONDS the player is asked to terminate, and one that ignores even that is
    killed; what the log gets is the file's name and the ending, not a thread that
    never comes back."""

    class Stubborn:
        def __init__(self, args):
            self.calls = 0
            self.terminated = False
            self.killed = False

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

        def wait(self, timeout=None):
            self.calls += 1
            if self.calls < 3:
                # the long wait, and the short one after terminate: both time out
                raise localplay.subprocess.TimeoutExpired("stub-player", timeout)
            return 0

    made = []

    def launch(args):
        proc = Stubborn(args)
        made.append(proc)
        return proc

    monkeypatch.setattr(localplay.subprocess, "Popen", launch)
    clip = tmp_path / "tasbeeh.wav"
    clip.write_bytes(b"RIFF")
    with pytest.raises(localplay.LocalPlaybackError) as caught:
        localplay.play_file(clip, player=["stub-player"])
    assert made[0].terminated and made[0].killed, (
        "a player that ignored terminate was left alive")
    assert "still playing tasbeeh.wav" in str(caught.value)


def test_winmm_is_a_refusal_not_an_attribute_error_where_it_is_missing(monkeypatch, tmp_path):
    """The built-in path is chosen by platform, and the platform can be wrong: on a
    machine where ctypes has no windll at all, the honest answer is a refusal naming
    winmm, not an AttributeError leaking out of the playback path."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(localplay, "ctypes", SimpleNamespace())   # no windll here
    with pytest.raises(localplay.LocalPlaybackError) as caught:
        localplay.play_file(tmp_path / "fajr.mp3")
    assert "winmm is not available here" in str(caught.value)


def test_a_close_the_driver_refuses_does_not_fail_a_play_that_finished(tmp_path, monkeypatch):
    """The close after a winmm play is required=False on purpose: by the time it runs
    the file has finished (or the play has already failed), and a driver that refuses
    it has nothing left to fix. The refusal is a False the code ignores, not an
    exception that turns a finished adhan into a failure."""
    winmm = use_fake_winmm(monkeypatch, refuse={"close"})
    assert localplay.play_file(tmp_path / "fajr.mp3") == localplay.WINMM
    assert winmm.sent == ["open", "play", "close"]


def test_winmm_playback_cut_short_by_an_ask_reports_a_stop_not_a_refusal(tmp_path, monkeypatch):
    """The winmm path has no thread to interrupt - MCI's own stop releases the
    blocking play - but the thread sitting in it still has to tell the two endings
    apart. A stop that arrives while `play ... wait` is on it must come back as
    Stopped, the same as the command path's ask, or every stop pressed on a Windows
    machine is logged as a failed adhan."""

    class StoppingWinmm:
        def __init__(self):
            self.sent: list[str] = []

        def mciSendStringW(self, command, buf, size, hwnd):
            self.sent.append(command.split()[0])
            if command.split()[0] == "play":
                localplay.stop_all()   # the ask, arriving while play sits on it
            return 0

        def mciGetErrorStringW(self, rc, buf, size):
            buf.value = ""

    winmm = StoppingWinmm()
    monkeypatch.setattr(localplay, "ctypes", SimpleNamespace(
        windll=SimpleNamespace(winmm=winmm),
        create_unicode_buffer=lambda size: SimpleNamespace(value="")))
    monkeypatch.setattr(sys, "platform", "win32")
    clip = tmp_path / "adhan.wav"
    clip.write_bytes(b"RIFF")
    with pytest.raises(localplay.Stopped) as caught:
        localplay.play_file(clip)
    assert "winmm stopped playing adhan.wav when asked to" in str(caught.value), (
        f"the stop a person asked for is reported as something else: {caught.value}")
    assert winmm.sent == ["open", "play", "stop", "close"]
