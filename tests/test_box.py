"""The box protocol: what the daemon sends and what a speaker box accepts, on
whichever machine each of them landed on. Kept device-free so it runs anywhere."""
from __future__ import annotations

import base64
import json
import logging
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from muezzin import localplay
from muezzin.box import Box

# a stub "player": copy the file it was handed to a marker path so the test can
# see exactly what reached the speaker
STUB = "import shutil,sys; shutil.copyfile(sys.argv[2], sys.argv[1])"

# a "player" that says when it started and then keeps the sound going, so a test can
# ask for it to stop while it is genuinely still playing
SLEEPER = ("import sys,pathlib,time; pathlib.Path(sys.argv[1]).write_text('started'); "
           "time.sleep(30)")


@pytest.fixture
def box(tmp_path):
    marker = tmp_path / "marker"
    b = Box("test-box", port=0)
    b.player_name = "stub"
    b.player_cmd = [sys.executable, "-c", STUB, str(marker)]
    b.start()
    yield b, marker
    b.shutdown()


def post(box, payload, path="/play"):
    req = urllib.request.Request(f"http://127.0.0.1:{box.port}{path}",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status, resp.read()


def get(box, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{box.port}{path}", timeout=10) as resp:
        return resp.status, resp.read()


def test_ping_answers(box):
    b, _ = box
    assert get(b, "/ping") == (200, b"Pong")


def test_box_decodes_an_inlined_file_and_hands_the_player_a_real_file(box):
    """Small media goes as base64 so a box that cannot route back to the daemon
    still gets it. The body also carries a volume, as a daemon written before the
    rule that a box's own level is none of the network's business would send one:
    it arrives, changes nothing, and is not remembered."""
    b, marker = box
    payload = {"files": {"fajr.mp3": base64.b64encode(b"ID3\x03real-audio").decode()}, "volume": 0.4}
    status, body = post(b, payload)
    assert status == 200 and body == b"ok"
    assert marker.read_bytes() == b"ID3\x03real-audio"
    assert b.last["played"] == ["fajr.mp3"]
    assert "volume" not in b.last, "a stray volume must not be remembered as if it did something"


def test_box_fetches_a_url_instead_of_waiting_for_an_upload(box):
    """Big recordings stream: the daemon sends a URL and the speaker pulls it."""
    b, marker = box

    def fake_download(url, directory):
        dest = Path(directory) / "long-recording.mp3"
        dest.write_bytes(b"from-the-media-server")
        return dest

    b._download = fake_download
    status, _ = post(b, {"urls": ["http://192.168.0.5:8010/long-recording.mp3"]})
    assert status == 200
    assert marker.read_bytes() == b"from-the-media-server"


def test_path_in_a_filename_is_not_followed_outside_the_temp_dir(box):
    """A crafted name must not make the box write into the filesystem."""
    b, _ = box
    evil = "../../../../Windows/TMPCLEANME"
    status, _ = post(b, {"files": {evil: base64.b64encode(b"x").decode()}})
    assert status == 200
    assert b.last["played"] == ["TMPCLEANME"]      # basename only, inside the temp dir


def test_a_box_that_is_playing_can_be_told_to_go_quiet(box):
    """A test that came out of the wrong speaker has to be callable back. The daemon
    cannot interrupt its own `/play` request - it is sitting inside it until the
    recording ends - so the ask travels over a second connection, and the box ends the
    player it is holding and answers with the same word the page shows, so a stopped
    test is never reported to a person as a speaker that broke."""
    b, marker = box
    b.player_cmd = [sys.executable, "-c", SLEEPER, str(marker)]
    answers = []
    playing = threading.Thread(target=lambda: answers.append(
        post(b, {"files": {"fajr.mp3": base64.b64encode(b"ID3\x03fake-audio").decode()}})),
        daemon=True)
    playing.start()
    deadline = time.time() + 20
    while not marker.exists() and time.time() < deadline:
        time.sleep(0.1)
    assert marker.read_text() == "started", "the stub player never got as far as playing"
    status, body = post(b, {}, "/stop")
    assert status == 200, body
    assert json.loads(body) == {"stopped": 1}
    playing.join(30)
    assert not playing.is_alive(), "the box was still playing after being told to stop"
    assert answers and answers[0][1] == b"stopped", \
        "a playback that was stopped is neither an ok nor an error"
    assert b.last["played"] == [], "a recording nobody heard to the end is not counted as played"
    assert get(b, "/ping") == (200, b"Pong"), "the box survived being interrupted"


def test_a_box_with_nothing_playing_answers_that_it_stopped_nothing(box):
    """Stop is a question as much as it is an order. A page whose stop button turns
    red when the sound had already ended on its own teaches people not to press it."""
    b, _ = box
    status, body = post(b, {}, "/stop")
    assert status == 200, body
    assert json.loads(body) == {"stopped": 0}


def test_bad_json_is_a_400_not_a_dead_box(box):
    b, _ = box
    req = urllib.request.Request(f"http://127.0.0.1:{b.port}/play", data=b"{not json",
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=10)
        raise AssertionError("expected 400")
    except urllib.error.HTTPError as exc:
        assert exc.code == 400
    assert get(b, "/ping") == (200, b"Pong"), "the box survived a bad request"


def test_unknown_paths_are_404(box):
    b, _ = box
    assert get(b, "/status")[0] == 200
    with pytest.raises(urllib.error.HTTPError) as exc:
        get(b, "/api/exeCommand")
    assert exc.value.code == 404, "the box exposes exactly the verbs it documents"


# ---- what a stranger on the wifi may not ask a $25 speaker to do ----

@pytest.fixture
def guarded(tmp_path):
    """A box that was told which machine serves the daemon's media, which is the
    only reason `urls:` is a safe thing to accept at all."""
    marker = tmp_path / "marker"
    b = Box("guarded-box", port=0,
            allow_hosts=("192.168.0.5", "media.home.local", ".media.home.local"))
    b.player_name = "stub"
    b.player_cmd = [sys.executable, "-c", STUB, str(marker)]
    b.start()
    yield b, marker
    b.shutdown()


def post_status(b, payload):
    """(status, did it raise) - the refusals are expected answers here."""
    try:
        return post(b, payload)[0]
    except urllib.error.HTTPError as exc:
        return exc.code


def test_a_url_from_anywhere_else_is_not_fetched(guarded, caplog):
    """`urls:` asks the box to make a request. Pointed at a router admin page, a
    cloud metadata address or a phone, that is no longer a speaker feature."""
    b, marker = guarded
    for bad in ("http://evil.example/fajr.mp3", "http://192.168.0.6:8010/fajr.mp3",
                "http://169.254.169.254/latest/meta-data/", "http://[::1]:631/printers"):
        assert post_status(b, {"urls": [bad]}) == 400
    assert "allow-host" in caplog.text
    assert not marker.exists(), "a refused URL must never reach the player"


def test_only_http_and_https_are_fetchable(guarded, caplog):
    b, _ = guarded
    assert post_status(b, {"urls": ["file:///etc/passwd"]}) == 400
    assert post_status(b, {"urls": ["ftp://192.168.0.5/fajr.mp3"]}) == 400
    assert "only http and https" in caplog.text


def test_an_allowed_name_can_cover_the_machine_under_it(guarded):
    """`--allow-host 192.168.0.5` is one machine. A name that starts with a dot
    is that name and anything beneath it, which is how a household that serves
    its media at daem0n.media.local survives the box being rebuilt; the dot is
    what stops a bare name from quietly becoming a wildcard."""
    b, _ = guarded
    for host in ("192.168.0.5", "media.home.local", "daem0n.media.home.local"):
        assert b._allowed(host), host
    for host in ("192.168.0.6", "home.local", "media.home.local.evil.example", ""):
        assert not b._allowed(host), host


def test_one_play_is_a_couple_of_files_not_a_thousand(guarded, caplog):
    b, _ = guarded
    many = [f"http://192.168.0.5:8010/{i}.mp3" for i in range(21)]
    assert post_status(b, {"urls": many}) == 400
    assert "at most" in caplog.text


def test_an_inline_file_bigger_than_the_cap_is_refused_before_it_lands(guarded, caplog, monkeypatch):
    """A base64 blob is decoded into memory; without a cap a 20 MB Pi has to be
    asked nicely to run out of it."""
    from muezzin import box as box_module

    monkeypatch.setattr(box_module, "MAX_FILE_BYTES", 1024)
    b, marker = guarded
    big = base64.b64encode(b"x" * 4096).decode()
    assert post_status(b, {"files": {"big.mp3": big}}) == 400
    assert "too big" in caplog.text and not marker.exists()


def test_a_file_name_that_is_not_a_plain_file_name_is_refused(guarded):
    """Names end up on a command line for the player, and hidden or decorated
    ones are not what a recording is called."""
    b, marker = guarded
    for bad in ("../../.secret", "fajr;rm -rf.mp3", "fajr%00.mp3", "x" * 200 + ".mp3"):
        assert post_status(b, {"files": {bad: base64.b64encode(b"x").decode()}}) == 400
    assert not marker.exists()


def test_an_empty_body_is_refused(box):
    """A POST with nothing in it is a scanner, not a playback request; answer it
    without pretending to have played something."""
    b, _ = box
    req = urllib.request.Request(f"http://127.0.0.1:{b.port}/play", data=b"",
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=10)
        raise AssertionError("expected 400")
    except urllib.error.HTTPError as exc:
        assert exc.code == 400
    assert get(b, "/ping") == (200, b"Pong")


def test_a_chunked_request_is_answered_and_closed(box):
    """The box speaks HTTP/1.0 with a length, because that is what it can hold in
    memory on a Pi. Chunked means "I will send you an unbounded body", so it is a
    501, not a slow hang."""
    import socket

    b, _ = box
    with socket.create_connection(("127.0.0.1", b.port), timeout=10) as sock:
        sock.sendall(b"POST /play HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"
                     b"5\r\nhello\r\n0\r\n\r\n")
        reply = sock.recv(4096).decode("latin-1")
    assert reply.startswith(("HTTP/1.0 501", "HTTP/1.1 501")), reply.splitlines()[0]


def _the_protocol_the_page_prints(text: str) -> dict:
    """What docs/HOW-IT-WORKS.md tells a third-party implementer the wire looks like.

    The block is untagged because it is what the box answers rather than what a person
    types, and it is the only description of the protocol outside the code: {"/ping":
    {"GET"}, "/play": {"POST"}, ...} plus, in the same entry, the JSON keys the page
    names for that route (and the bare word it names for /ping)."""
    import re

    block = re.search(r"(?ms)^```[^\n]*\n(GET\s+/\S+\s*->.*?)^```", text)
    assert block, "the page no longer prints the wire protocol in a block of its own"
    routes = {}
    current = None
    for line in block.group(1).splitlines():
        hit = re.match(r"^(GET|POST)\s+(/\S+)\s*->\s*(.*)$", line.strip())
        if hit:
            current = hit.group(2)
            routes[current] = {"verb": hit.group(1), "text": hit.group(3)}
        elif current:                       # a body wrapped over two lines
            routes[current]["text"] += " " + line.strip()
    for entry in routes.values():
        entry["keys"] = set(re.findall(r'"([a-z_]+)":', entry["text"]))
        entry["word"] = entry["text"].strip() if not entry["keys"] else None
    return routes


def _the_protocol_the_box_answers(source: str) -> dict:
    """The same shape read out of box.py: which verb handles which path, and which JSON
    keys travel on it. Verbs come from the do_GET / do_POST halves; keys from the
    json.dumps a route answers with and the data.get calls a route reads."""
    import re

    halves = {}
    for verb in ("GET", "POST"):
        hit = re.search(rf"(?ms)def do_{verb}\(self\):(.*)?(?=\n    def |\Z)", source)
        halves[verb] = hit.group(1) if hit else ""
    routes = {}
    for verb, half in halves.items():
        starts = [(m.group(1), m.start())
                  for m in re.finditer(r'self\.path\s*[!=]=\s*"(/[^"]*)"', half)]
        for index, (path, start) in enumerate(starts):
            upto = starts[index + 1][1] if index + 1 < len(starts) else len(half)
            region = half[start:upto]
            keys = set(re.findall(r'"([a-z_]+)":', region))
            keys |= set(re.findall(r'\.get\("([a-z_]+)"', region))
            word = None
            plain = re.search(r'_send\(200,\s*"([A-Za-z][A-Za-z ]*)"', region)
            if plain and not keys:
                word = plain.group(1)
            routes[path] = {"verb": verb, "keys": keys, "word": word}
    return routes


def test_the_protocol_the_page_prints_is_the_protocol_the_box_answers():
    """docs/HOW-IT-WORKS.md prints four lines a person pastes into curl: `GET /ping ->
    Pong`, `GET /status -> {"name":..., "player":..., "last":...}`, `POST /play ->
    {"urls": [...], "files": {...}}` and `POST /stop -> {"stopped": 1}`. It is the only
    description of the box wire outside the code, and nothing read it back: a route
    renamed, a verb moved from GET to POST, or a key renamed in a json.dumps leaves the
    page teaching a protocol the device on the other end of the wire refuses, and the
    suite goes on passing because every behavioural test speaks to the box the way the
    code now is."""
    page = _the_protocol_the_page_prints(
        (Path(__file__).resolve().parents[1] / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8"))
    answers = _the_protocol_the_box_answers(
        Path(__file__).resolve().parents[1].joinpath("src", "muezzin", "box.py").read_text(encoding="utf-8"))
    assert len(page) >= 4 and len(answers) >= 4, (
        f"the page prints {len(page)} routes and the box answers {len(answers)}; one of the "
        "two readers stopped reading")

    missing = sorted(set(page) - set(answers))
    assert not missing, (
        f"the page tells a third party to call {' and '.join(missing)}, which box.py has no "
        "handler for")
    extra = sorted(p for p in set(answers) - set(page) if p != "/stop")
    assert not extra, (
        f"the box answers {' and '.join(extra)} and the page never mentions it, so the only "
        "protocol description outside the code is short one route")

    for path in sorted(set(page) & set(answers)):
        assert page[path]["verb"] == answers[path]["verb"], (
            f"the page sends {page[path]['verb']} {path} while the box handles it under "
            f"{answers[path]['verb']}")
        if page[path]["word"]:
            assert page[path]["word"] == answers[path]["word"], (
                f"the page says {path} answers {page[path]['word']!r} and the box answers "
                f"{answers[path]['word']!r}")
        else:
            assert answers[path]["word"] is None, (
                f"the page names JSON keys for {path} and the box sends a bare word")
        stray = sorted(page[path]["keys"] - answers[path]["keys"])
        assert not stray, (
            f"the page sends {' and '.join(stray)} for {path}, which the box never reads or "
            "returns for that route")


def test_the_protocol_pairing_follows_a_key_renamed_on_one_side_only():
    """Both sides move and the guard is not a freeze: a route the page adds and the box
    builds reads fine, and one half moving alone reads wrong. Built from pieces so this
    file cannot match its own patterns."""
    shown = ('GET  /pi' + 'ng    -> Pong\n'
             'POST /pl' + 'ay    -> {"ur' + 'ls": ["http://h/fajr.mp3"]}\n')
    page = _the_protocol_the_page_prints("```text\n" + shown + "```")
    code = ('def do_GET(self):\n    if self.path == "/pi' + 'ng":\n'
            '        self._send(200, "Po' + 'ng")\n\n'
            'def do_POST(self):\n    if self.path == "/pl' + 'ay":\n'
            '        box.play(list(data.get("ur' + 'ls") or []))\n')
    answers = _the_protocol_the_box_answers(code)
    assert set(page) == {"/ping", "/play"} == set(answers)
    assert page["/ping"]["word"] == answers["/ping"]["word"]
    assert page["/play"]["keys"] == answers["/play"]["keys"]

    renamed = _the_protocol_the_box_answers(
        code.replace('data.get("ur' + 'ls")', 'data.get("cli' + 'ps")'))
    assert page["/play"]["keys"] - renamed["/play"]["keys"], \
        "the box stopped reading the key the page still sends and the pairing let it through"
    moved = _the_protocol_the_box_answers(
        code.replace('if self.path == "/pi' + 'ng"', 'if self.path == "/po' + 'ng"'))
    assert set(page) != set(moved), \
        "a route renamed on one side only read as agreement"
    flipped = _the_protocol_the_box_answers(
        code.replace('def do_GE' + 'T', 'def do_PO' + 'ST'))
    assert page["/ping"]["verb"] != flipped["/ping"]["verb"], \
        "a route moved from GET to POST and the page still said GET"


def _a_zeroconf_that_remembers(monkeypatch, ip="192.168.0.44"):
    """Stand in for the mDNS library on both ends at once, so a box's announcement can be read
    back by the scanner on the other side of the LAN without a network."""

    import socket
    import types

    from muezzin import backends

    shelf = []

    class ServiceInfo:
        def __init__(self, service_type, name, addresses=None, port=0, properties=None,
                     server=""):
            self.service_type = service_type
            self.name = name
            self.addresses = list(addresses or [])
            self.port = port
            # the real library hands properties over as bytes, and the scanner decodes them
            self.properties = {k.encode(): v.encode()
                               for k, v in (properties or {}).items()}
            self.server = server

        def parsed_addresses(self):
            return [socket.inet_ntoa(a) for a in self.addresses]

    class Zeroconf:
        def register_service(self, info):
            shelf.append(info)

        def unregister_service(self, info):
            if info in shelf:
                shelf.remove(info)

        def get_service_info(self, service_type, name):
            for info in shelf:
                if info.service_type == service_type and info.name == name:
                    return info
            return None

        def close(self):
            pass

    class ServiceBrowser:
        def __init__(self, zc, service_type, listener):
            for info in shelf:
                if info.service_type == service_type:
                    listener.add_service(zc, service_type, info.name)

        def cancel(self):
            pass

    module = types.ModuleType("zeroconf")
    module.ServiceInfo = ServiceInfo
    module.Zeroconf = Zeroconf
    module.ServiceBrowser = ServiceBrowser
    module.ServiceListener = object
    monkeypatch.setitem(sys.modules, "zeroconf", module)
    monkeypatch.setattr(backends, "local_ip", lambda: ip)
    return shelf


def test_a_box_announces_itself_under_the_words_the_daemon_listens_for(monkeypatch):
    """The box and the daemon never agree on a meeting point out loud: one writes an mDNS record
    in box.py, the other reads one in backends.py, and the agreement is four property names, a
    service type, and an address. A key renamed on one side alone leaves the box running,
    answering pings, and invisible to `muezzin devices` - and the row it should have been in
    simply never appears."""

    from muezzin import backends

    _a_zeroconf_that_remembers(monkeypatch, ip="192.168.0.44")
    box = Box("attic-pi", 8090, player="mpv %f")
    box.advertise()
    rows = backends.discover_boxes(timeout=0.01)
    assert len(rows) == 1, rows
    row = rows[0]
    assert row["name"] == "attic-pi", f"the name in the record was not the one read: {row}"
    assert row["player"] == "mpv", f"the player was not read across: {row}"
    assert row["port"] == 8090, row
    assert row["address"] == "192.168.0.44", f"the address never made the trip: {row}"
    assert row["kind"] == "muezzin_box", row


def test_a_box_without_the_announcement_library_says_it_will_not_be_found(
        monkeypatch, caplog):
    """A Pi with zeroconf missing still serves: it can be added by address, and the person
    installing it needs to be told now that `muezzin devices` will come back empty, rather than
    discovering it at the first missed adhan."""

    monkeypatch.setitem(sys.modules, "zeroconf", None)
    box = Box("attic-pi", 8090, player="mpv %f")
    box.advertise()
    assert "zeroconf not installed" in caplog.text, caplog.text
    assert "discoverable" in caplog.text, "the warning did not say what was lost"
    assert box._zeroconf is None, "the box thinks it announced itself"


def test_the_box_reports_the_port_it_actually_got_and_the_player_behind_it(tmp_path, caplog):
    """The line a person reads to point a phone at the box: its name, the port it is
    listening on, and which player stands behind it. The port is the part that can lie -
    asking for port 0 asks the operating system for one, and the number in the log has to
    be the one that came back, not the one that was asked for. A zero there is a line that
    sends someone to a port nobody is listening on."""
    b = Box("stub-box", port=0)
    b.player_name, b.player_cmd = "stub", [sys.executable, "-c", "raise SystemExit(0)"]
    with caplog.at_level(logging.INFO, logger="muezzin.box"):
        b.start()
    try:
        line = next(rec.getMessage() for rec in caplog.records if "listening on port"
                    in rec.getMessage())
        assert "stub-box" in line
        assert f"(player: {b.player_name})" in line, (
            "the line did not name the player, which is the half a person reads when the "
            f"box answers and stays silent: {line}")
        assert f"port {b.port} " in line + " ", (
            f"the log named a different port than the box bound: {line}")
        assert b.port != 0, "the box was left on the port it asked for instead of the one it got"
    finally:
        b.stop()


def test_a_box_that_failed_halfway_still_says_what_it_got_through(box, caplog):
    """`/status` is where a household looks to see what the speaker in the hall actually
    did this morning, and the answer has to survive a playback that went wrong partway
    through a list. The first recording was heard; the second was refused by the player.
    Losing the record of the first one is how a morning reads as silent when the adhan did
    go out - and how the person checking concludes the whole day was missed."""
    b, _marker = box
    b.player_cmd = [sys.executable, "-c",
                    "import sys\nraise SystemExit(1 if 'bad' in sys.argv[1] else 0)"]
    with (caplog.at_level(logging.INFO, logger="muezzin.box"),
          pytest.raises(localplay.LocalPlaybackError)):
        b.play([], {"good.mp3": base64.b64encode(b"ID3" + bytes([3]) + b"audio").decode(),
                    "bad.mp3": base64.b64encode(b"ID3" + bytes([3]) + b"audio").decode()})
    assert b.last["played"] == ["good.mp3"], (
        f"the box forgot what it had already played: {b.last}")
    assert "playing good.mp3 on this box (player: stub)" in caplog.text, (
        "the box did not say which recording went to which player, which is what a person "
        "reads when the speaker stayed quiet")
