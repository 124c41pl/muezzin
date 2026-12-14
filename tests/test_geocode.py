"""The one door in this package that opens outward, and what it is allowed to carry.

A lookup is the only request muezzin makes to a machine that is not on the owner's
network, and it carries a place someone typed - for a lot of people, their home. So the
things worth testing are not really about geography: that the request goes to exactly
one named host over an encrypted connection, that it is not followed when it is handed a
redirect, that it is made once rather than retried, that nothing about the question is
kept or repeated back in an error, and that the clock line - which no map actually knows
- is never invented.

None of these tests touch the network. The seam is `_open`, the single function that
would otherwise reach the internet, and everything above it is the part with the promises
in it.
"""
from __future__ import annotations

import json
import urllib.error

import pytest

from muezzin import geocode, places
from muezzin.cli import main

# Two answers in the shape Nominatim sends. The first names a zone; the second does
# not, and has to borrow one. Neither is anybody's house: a main street in a city that
# is already in the offline table.
ANSWER = json.dumps([
    {"display_name": "1200, Peach Street, Erie, Erie County, Pennsylvania, "
                      "United States",
     "lat": "42.1023456", "lon": "-80.0654321",
     "address": {"house_number": "1200", "road": "Peach Street", "city": "Erie",
                 "state": "Pennsylvania", "country_code": "us"},
     "extratags": {"timezone": "America/New_York"}},
    {"display_name": "Peach Street, Erie, Erie County, Pennsylvania, United States",
     "lat": "42.11", "lon": "-80.07", "address": {}, "extratags": {}},
]).encode()


class FakeNetwork:
    """Stands in for the one call that would leave this machine, and counts it."""

    def __init__(self, body=b"[]", error=None):
        self.calls: list[str] = []
        self.wanted: list[str] = []
        self.body = body
        self.error = error

    def __call__(self, url: str, accept: str = "application/json") -> bytes:
        self.calls.append(url)
        self.wanted.append(accept)
        if self.error is not None:
            raise self.error
        return self.body

    @property
    def asked(self) -> str:
        return " & ".join(self.calls)


@pytest.fixture
def offline(monkeypatch):
    """A network that answers nothing, so a test fails loudly if it reaches anyway."""
    net = FakeNetwork(error=AssertionError("a lookup test tried to reach the internet"))
    monkeypatch.setattr(geocode, "_open", net)
    return net


@pytest.fixture
def answering(monkeypatch):
    net = FakeNetwork(body=ANSWER)
    monkeypatch.setattr(geocode, "_open", net)
    return net


def test_the_default_lookup_needs_no_key_and_names_its_host():
    """The reason OpenStreetMap was chosen over the map companies, said in code."""
    assert geocode.endpoint() == "https://nominatim.openstreetmap.org"
    assert "key=" not in geocode.endpoint()
    agent = geocode.user_agent()
    assert "muezzin" in agent and "github.com/124c41pl" in agent
    assert "Python-urllib" not in agent, "the usage policy asks who is calling"


def test_the_contact_line_is_there_for_whoever_runs_this(monkeypatch):
    monkeypatch.setenv("MUEZZIN_CONTACT", "you@example.com")
    assert "you@example.com" in geocode.user_agent()


def test_asking_sends_one_request_to_one_host_with_the_question_in_it(answering):
    hits = geocode.search("1200 Peach Street, Erie, PA")
    assert len(answering.calls) == 1
    url = answering.calls[0]
    assert url.startswith("https://nominatim.openstreetmap.org/search?")
    assert "q=1200+Peach+Street" in url, "the question is what is being looked up"
    assert "key=" not in url and "token=" not in url
    assert hits and hits[0].label.startswith("1200, Peach Street")
    assert hits[0].latitude == pytest.approx(42.1023456, abs=1e-5)


def test_a_question_that_is_empty_sends_nothing(offline):
    with pytest.raises(geocode.GeocodeError):
        geocode.search("   ")
    assert offline.calls == []


def test_the_answer_is_read_as_places_not_as_json_rows(answering):
    hits = geocode.search("peach street erie")
    assert len(hits) == 2
    named, borrowed = hits
    assert named.timezone == "America/New_York"
    assert "lookup named" in named.zone_note
    # The second row carries no zone, so the nearest city in the offline table lends
    # its clock - and the note says that is what happened, rather than presenting it as
    # fact.
    assert borrowed.timezone == "America/New_York"
    assert "borrowed" in borrowed.zone_note and "Erie, Pennsylvania" in borrowed.zone_note


# A whole address is one hard question for a lookup. Measured on the public instance: the
# house and its street answer on their own, and the same line with the town in it answers
# with nothing at all, because the street is filed under the place it physically sits in
# rather than under the town name used in a posting address. So the words worth offering
# back are the words up to the road name - and they are only ever offered, never sent.
def test_the_words_worth_asking_again_are_the_words_up_to_the_road():
    assert geocode.shorter("109 garden cove ct orlando, florida") == "109 garden cove ct"
    assert geocode.shorter("1200 Peach Street, Erie, PA") == "1200 Peach Street"
    assert geocode.shorter("2456 w 12th st erie pa") == "2456 w 12th st"
    assert geocode.shorter("12 high street, bath, uk") == "12 high street"
    assert (geocode.shorter("1600 pennsylvania ave nw washington dc")
            == "1600 pennsylvania ave")


def test_nothing_is_offered_when_the_offer_would_not_be_an_address():
    # Already only the road, or a cut that would leave one word or a bare number: quieter
    # is better than a suggestion that sends somebody to a same-named street abroad.
    assert geocode.shorter("1200 Peach Street") is None
    assert geocode.shorter("Erie, Pennsylvania") is None
    assert geocode.shorter("5 rue de la paix, paris") is None
    assert geocode.shorter("Rue de la Paix 5, Paris") is None
    assert geocode.shorter("somewhere near the big lake") is None
    assert geocode.shorter("") is None
    assert geocode.shorter("   ") is None


def test_the_offer_costs_no_request_of_its_own(answering):
    # This is the whole shape of it: one ask leaves the house, and the shorter words are
    # printed beside the answer as something to press. Nothing here retries itself.
    geocode.search("1200 Peach Street, Erie, PA")
    assert len(answering.calls) == 1


# A postal code does what the name of a town cannot: it puts the question inside the area
# the street is filed in. Measured on the public instance, "2456 w 12th st erie pa" answered
# with five stretches of West 12th Street, none of them the door asked for, while "2456 w
# 12th st, 16508" answered with one row carrying house number 2456, in the township that
# holds it. Typing both a town and a code is the one combination measured to make things
# worse again - the town pulls the answer back to its own stretches - so the code goes in a
# box of its own and the words beside it stay short.
def test_a_postal_code_travels_with_the_words_in_the_same_one_request(answering):
    geocode.search("2456 w 12th st", "16508")
    assert len(answering.calls) == 1, "a code is not a second question"
    assert "q=2456+w+12th+st%2C+16508" in answering.calls[0]


def test_a_postal_code_can_be_the_whole_question(answering):
    # Coarse, and said to be coarse: a code alone answers for the whole code area, and the
    # same code exists in more than one country, so the page shows the label.
    geocode.search("", "16508")
    assert len(answering.calls) == 1
    assert "q=16508" in answering.calls[0]


def test_a_blank_code_leaves_the_question_as_it_was_written(answering):
    geocode.search("peach street", "   ")
    assert answering.calls[0].count("%2C") == 0, "no comma where nothing was added"
    assert "q=peach+street&" in answering.calls[0]


def test_nothing_leaves_the_house_when_neither_box_is_filled(offline):
    with pytest.raises(geocode.GeocodeError):
        geocode.search("", "  ")
    assert offline.calls == []


# The lookup server publishes one rule for everyone using the public instance: at most one
# request a second, counted for the application as a whole however many people are typing
# into it. Nothing in this package asks twice on purpose, but a search and then a look at
# one of its own answers are two asks inside the same second, so the door keeps a gap
# between them. The same page names autocomplete as a use that is not supported, from
# either side of the wire, which is why there is no box here that asks as you type.
def test_two_asks_in_a_row_take_turns(answering, monkeypatch):
    # The wait is watched rather than timed. Timing it was tried first, and the timing was
    # the flake: a Windows runner asked to hold for 0.35 seconds reported holding for
    # 0.344, because its clock and its sleep do not agree to the millisecond. What is worth
    # asserting is who waited and roughly how long, not how the wall clock came out.
    monkeypatch.setattr(geocode, "ASK_SPACING", 0.35)
    monkeypatch.setattr(geocode, "_last_ask", 0.0)
    waited = []
    monkeypatch.setattr(geocode.time, "sleep", lambda seconds: waited.append(seconds))
    geocode.search("peach street")
    geocode.search("peach street")
    assert len(answering.calls) == 2, "two asks still went out"
    assert len(waited) == 1, "the first ask waited for nothing"
    assert 0.3 < waited[0] <= 0.35, "the second ask waited for the first"


# The gap is switched off for the rest of this file by conftest.py, because these tests
# answer at the door rather than reach a server. This line runs when the file is imported,
# before any of that, so it reads the length the real world is owed.
POLITENESS = geocode.ASK_SPACING


def test_the_gap_between_asks_respects_the_rule_the_server_states():
    assert POLITENESS >= 1.0, "one request a second, at least"
    assert "ASK_SPACING" in geocode.__all__


def test_a_time_zone_the_machine_does_not_know_is_not_repeated_back(monkeypatch):
    """A map can carry a nonsense zone tag; passing it through would put the profile in
    a state where every prayer time is a different distance from the truth."""
    body = json.dumps([{"display_name": "Some Field, Nowhere", "lat": "42.11",
                        "lon": "-80.07", "extratags": {"timezone": "Mars/Olympus_Mons"}}])
    net = FakeNetwork(body=body.encode())
    monkeypatch.setattr(geocode, "_open", net)
    hit = geocode.search("some field")[0]
    assert hit.timezone == "America/New_York", "borrowed from the nearest city"
    assert "Mars" not in hit.zone_note


def test_a_place_nowhere_near_a_known_city_refuses_to_guess_its_clock(monkeypatch):
    body = json.dumps([{"display_name": "Middle of the South Atlantic",
                        "lat": "-30.0", "lon": "-20.0", "extratags": {}}]).encode()
    monkeypatch.setattr(geocode, "_open", FakeNetwork(body=body))
    hit = geocode.search("south atlantic")[0]
    assert hit.timezone is None and not hit.known_zone
    with pytest.raises(geocode.RefusedLookup) as caught:
        hit.as_place()
    assert "timezone" in str(caught.value), "the fix is named, not hinted at"


def test_a_failed_lookup_does_not_repeat_the_question(monkeypatch):
    """Errors end up in terminals, logs and bug reports. The place someone typed should
    not ride along in one of those when nothing was learned from it."""
    secret = "1200 Peach Street Erie"
    net = FakeNetwork(error=urllib.error.URLError("timed out"))
    monkeypatch.setattr(geocode, "_open", net)
    with pytest.raises(geocode.NeedsInternet) as caught:
        geocode.search(secret)
    message = str(caught.value)
    assert secret not in message and "Erie" not in message
    assert "nominatim.openstreetmap.org" in message
    assert "not saved" in message and "profile" in message


def test_the_question_is_asked_once_even_when_it_fails(monkeypatch):
    """Retrying a lookup is how one mistyped name becomes three requests at a stranger,
    and the usage policy asks for at most one a second."""
    net = FakeNetwork(error=urllib.error.URLError("connection refused"))
    monkeypatch.setattr(geocode, "_open", net)
    with pytest.raises(geocode.NeedsInternet):
        geocode.search("erie")
    assert len(net.calls) == 1


def test_an_answer_that_is_not_a_list_of_places_is_refused(monkeypatch):
    """A captive-portal page or a proxy's error page arrives with a 200 and HTML in it.
    Reading a place out of that is how a wrong city ends up in a profile."""
    for body in (b"<html><body>sign in</body></html>", b"", b"[{\"nonsense\": true}]"):
        monkeypatch.setattr(geocode, "_open", FakeNetwork(body=body))
        if body == b"[{\"nonsense\": true}]":
            assert geocode.search("erie") == [], "a row without coordinates is dropped"
        else:
            with pytest.raises(geocode.RefusedLookup):
                geocode.search("erie")


def test_a_plain_http_lookup_is_refused_before_the_question_is_sent(monkeypatch, offline):
    """Plain HTTP carries the address in the clear to whoever is listening. A lookup on
    this machine or this network is allowed; anything else is not."""
    monkeypatch.setenv("MUEZZIN_GEOCODE", "http://geocoder.example.org")
    with pytest.raises(geocode.RefusedLookup) as caught:
        geocode.search("erie")
    assert "in the clear" in str(caught.value)
    assert offline.calls == []


def test_a_lookup_on_the_local_network_is_allowed(monkeypatch, answering):
    for target in ("http://atlas:8080", "http://192.168.0.50", "http://localhost"):
        monkeypatch.setenv("MUEZZIN_GEOCODE", target)
        geocode.search("erie")
    assert answering.calls[-1].startswith("http://localhost/search?"), "no trailing /"


def test_the_public_endpoint_over_https_is_taken_as_it_is_given(monkeypatch, answering):
    monkeypatch.setenv("MUEZZIN_GEOCODE", "https://nominatim.example.net/")
    geocode.search("erie")
    assert answering.calls[-1].startswith("https://nominatim.example.net/search?")


def test_a_redirect_is_not_followed_because_it_carries_the_question():
    """The real opener, a real socket, and an answer that says "go away and ask
    somebody else". Following that would send a household's address to a host that was
    never named, and an answer from there would still look like a place."""
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Redirecting(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Redirecting)
    port = server.server_address[1]
    import threading

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(geocode.RefusedLookup) as caught:
            geocode._ask(f"http://127.0.0.1:{port}/search?q=erie")
        assert "not followed" in str(caught.value)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_reverse_asks_about_the_numbers_it_was_given(answering):
    hits = geocode.reverse(42.1023, -80.0654)
    assert "lat=42.1023" in answering.calls[0] and "lon=-80.0654" in answering.calls[0]
    assert hits[0].known_zone


def test_what_a_point_is_near_is_answered_with_no_network_at_all(offline):
    """The part of "did I type the right numbers" that needs no stranger: the nearest
    cities muezzin already knows, with distance and direction."""
    near = geocode.nearest_named(42.1292, -80.0851, 3)
    assert [row["name"] for row in near] == [
        "Erie, Pennsylvania", "London, Ontario", "Cleveland, Ohio"]
    assert near[0]["km"] == pytest.approx(0.0, abs=1.0)
    assert near[2]["km"] > 100 and 0 <= near[2]["bearing"] < 360
    assert offline.calls == []


def test_the_nearest_places_agree_with_the_table_itself(offline):
    named = [item["name"] for item in geocode.nearest_named(40.7128, -74.006, 4)]
    scored = [place.label for place, _ in places.nearest(40.7128, -74.006, 4)]
    assert named == scored, "the page and the table say the same thing"
    assert places.nearest(40.7128, -74.006, 1)[0][1] < 1.0, "New York is near New York"


def test_a_point_on_the_other_side_of_the_world_is_named_as_far_away(offline):
    """The mistake this catches: a coordinate copied from a form that meant a different
    city. Saying "Accra, 4,487 km away" in front of the numbers is what makes it obvious,
    and that is arithmetic between two points on the table, not a lookup."""
    qom = geocode.nearest_named(34.6416, 50.8799, 1)[0]
    assert qom["name"] == "Qom, Iran" and qom["km"] < 1.0
    assert places.distance_km(40.7128, -74.006, 34.6416, 50.8799) > 9_500
    # A borrowed clock has to be a nearby clock: Accra is the closest city muezzin can
    # name to the middle of the South Atlantic, and 4,500 km is not somebody's clock.
    assert geocode.nearest_named(-30.0, -20.0, 1)[0]["km"] > geocode.ZONE_NEAR_KM


def test_the_command_writes_a_found_place_and_says_the_question_left(monkeypatch,
                                                                     tmp_path, capsys):
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    one = json.dumps([{"display_name": "Qom, Iran", "lat": "34.6416", "lon": "50.8799",
                       "extratags": {"timezone": "Asia/Tehran"}}]).encode()
    monkeypatch.setattr(geocode, "_open", FakeNetwork(body=one))
    assert main(["where", "--online", "--write", "qom, iran",
                 "-c", str(path)]) == 0
    text = path.read_text(encoding="utf-8")
    assert "latitude: 34.6416" in text and "Asia/Tehran" in text
    out = capsys.readouterr().out
    assert "nominatim.openstreetmap.org" in out, "the terminal says who was asked"


def test_the_command_offers_the_choices_instead_of_picking_one(monkeypatch, tmp_path,
                                                               capsys):
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    monkeypatch.setattr(geocode, "_open", FakeNetwork(body=ANSWER))
    assert main(["where", "--online", "peach street", "-c", str(path)]) == 2
    err = capsys.readouterr().err
    assert "1)" in err and "2)" in err, "the candidates are numbered so one can be picked"
    assert "not this program's call" in err
    assert "40.7128" in path.read_text(encoding="utf-8"), "nothing was written yet"
    # Picking one by number is how an ambiguous answer stops being a problem: the
    # program never chooses between two cities on someone's behalf.
    assert main(["where", "--online", "--choose", "2", "--write", "peach street",
                 "-c", str(path)]) == 0
    written = path.read_text(encoding="utf-8")
    assert "latitude: 42.11" in written and "longitude: -80.07" in written


def test_a_line_that_found_nothing_is_offered_back_shorter(monkeypatch, tmp_path, capsys):
    # A town name in the middle of an address is the part most often to stop an answer,
    # so the terminal names the shorter ask rather than leaving the person to guess which
    # of their own words were the problem. One request went out, and the offer is only
    # words on a screen: pressing it again is what asks a second time.
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    net = FakeNetwork(body=b"[]")
    monkeypatch.setattr(geocode, "_open", net)
    assert main(["where", "--online", "109 garden cove ct orlando, florida",
                 "-c", str(path)]) == 2
    err = capsys.readouterr().err
    assert 'muezzin where --online "109 garden cove ct"' in err
    assert "same name in another town" in err, "the offer comes with the reason to read it"
    assert len(net.calls) == 1, "offering a shorter ask does not make one"
    assert "40.7128" in path.read_text(encoding="utf-8"), "nothing was written"


def test_the_command_asks_with_a_postal_code_and_gets_the_door(monkeypatch, tmp_path,
                                                              capsys):
    # The measured case kept in a test, so the claim in the help text stays a claim about
    # something that happened: with a code in place of the town, one row comes back and it
    # carries the house number that was asked for.
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    door = json.dumps([{"display_name": "2456, West 12th Street, Millcreek Township, "
                                      "Erie County, Pennsylvania, 16505, United States",
                        "lat": "42.103688", "lon": "-80.135211",
                        "address": {"house_number": "2456", "road": "West 12th Street",
                                    "postcode": "16505"},
                        "extratags": {}}]).encode()
    net = FakeNetwork(body=door)
    monkeypatch.setattr(geocode, "_open", net)
    assert main(["where", "--online", "2456 w 12th st", "--postcode", "16508",
                 "--write", "-c", str(path)]) == 0
    assert len(net.calls) == 1, "the code travels with the words, not after them"
    assert "q=2456+w+12th+st%2C+16508" in net.calls[0]
    written = path.read_text(encoding="utf-8")
    assert "latitude: 42.103688" in written and "America/New_York" in written


def test_the_line_the_command_prints_to_type_back_keeps_the_code(monkeypatch, tmp_path,
                                                                capsys):
    # A hint that drops the code is a hint to ask a different question, and the different
    # question is the one that answers with several streets.
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    monkeypatch.setattr(geocode, "_open", FakeNetwork(body=json.dumps(
        [{"display_name": "2456, West 12th Street, Millcreek Township, Pennsylvania",
          "lat": "42.103688", "lon": "-80.135211",
          "extratags": {"timezone": "America/New_York"}}]).encode()))
    assert main(["where", "--online", "2456 w 12th st", "--postcode", "16508",
                 "-c", str(path)]) == 0
    out = capsys.readouterr().out
    assert '--online --postcode "16508" --write "2456 w 12th st"' in out


def test_a_postal_code_alongside_the_offline_table_says_what_it_does_not_do(monkeypatch,
                                                                          tmp_path, capsys):
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    assert main(["where", "erie", "--postcode", "16508", "-c", str(path)]) == 0
    assert "goes with --online only" in capsys.readouterr().err


def test_the_command_refuses_a_choice_that_was_not_offered(monkeypatch, tmp_path, capsys):
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    monkeypatch.setattr(geocode, "_open", FakeNetwork(body=ANSWER))
    assert main(["where", "--online", "--choose", "9", "--write", "peach street",
                 "-c", str(path)]) == 2
    assert "not one of the 2 answers" in capsys.readouterr().err
    assert "40.7128" in path.read_text(encoding="utf-8")


def test_the_command_reads_numbers_and_names_the_cities_near_them(tmp_path, capsys,
                                                                 monkeypatch):
    """The whole point of --coords is offline: a person with numbers from their phone
    finds out what muezzin would make of them without asking anybody."""
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    assert main(["where", "--coords", "42.1292,-80.0851", "-c", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Erie, Pennsylvania" in out and "0 km away" in out
    assert "Cleveland, Ohio" in out and "km away" in out
    assert "40.7128" in path.read_text(encoding="utf-8"), "--write was not asked for"


def test_numbers_from_the_wrong_side_of_the_world_are_called_far(tmp_path, capsys,
                                                                monkeypatch):
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    assert main(["where", "--coords", "-30.0,-20.0", "--write", "-c", str(path)]) == 2
    err = capsys.readouterr().err
    assert "long way from anywhere" in err and "timezone" in err
    assert "40.7128" in path.read_text(encoding="utf-8"), "nothing was written"


def test_numbers_south_of_the_equator_are_typed_the_way_they_read(tmp_path, capsys,
                                                                 monkeypatch):
    """A leading dash is a latitude, not a switch. argparse reads one as another option,
    which would have this program answer "expected one argument" to a question about
    Sydney, Australia - and only on some Python versions, which is worse."""
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    assert main(["where", "--coords", "-33.8683,151.2093", "--write",
                 "-c", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Sydney, Australia" in out and "0 km away" in out
    written = path.read_text(encoding="utf-8")
    assert "-33.86" in written and "Australia/Sydney" in written


def test_the_command_refuses_numbers_it_cannot_read(tmp_path, capsys, monkeypatch):
    path = tmp_path / "muezzin.yaml"
    monkeypatch.chdir(tmp_path)
    main(["init"])
    for bad in ("42.1", "42.1,-80.0,7", "42.1 -80.0", "91,-80.0", "north,east"):
        assert main(["where", "--coords", bad, "-c", str(path)]) == 2, bad
    assert "42.1292,-80.0851" in capsys.readouterr().err


# The map squares and the clock line are the two things a lookup cannot be trusted
# with. The squares arrive as bytes somebody else chose, so they get looked at before
# anyone is shown them; the clock does not arrive at all, so it is never implied.

# A PNG header, then a square of somebody's map. The header is spelled as numbers
# because an escape sequence in a test file is a thing a person can misread.
PICTURE = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b"a square of map"


class AnsweredTwice:
    """A server that gives one answer to the first ask and another to the second."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[str] = []

    def __call__(self, url: str, accept: str = "application/json") -> bytes:
        self.calls.append(url)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, BaseException):
            raise reply
        return reply


def test_the_two_distances_are_named_because_two_places_need_them():
    """How far a clock may be borrowed from, and how far away stops being believable."""
    assert geocode.ZONE_NEAR_KM < geocode.FAR_KM, "borrowing stops before giving up does"
    assert geocode.ZONE_NEAR_KM == 150.0 and geocode.FAR_KM == 300.0


def test_a_zone_counts_as_known_only_if_this_machine_can_open_its_clock():
    assert geocode.zone_known("America/New_York")
    assert not geocode.zone_known("Mars/Phobos")
    assert not geocode.zone_known("")
    assert not geocode.zone_known(None), "an absent line is not a zone to load"


def test_the_map_addresses_are_the_only_ones_this_code_will_use():
    assert geocode.tile_url(0, 0, 0) == "https://tile.openstreetmap.org/0/0/0.png"
    assert geocode.tile_url(geocode.TILE_MAX_ZOOM, 0, 0).startswith(geocode.TILE_HOST)
    assert geocode.tile_url(12, 3456, 1721).endswith("/12/3456/1721.png")


def test_a_square_off_the_edge_of_the_map_is_refused_before_anyone_is_asked(offline):
    """The numbers come out of a browser, so the door checks them instead of hoping."""
    for bad in ((30, 0, 0), (-1, 0, 0), (0, 1, 0), (2, 4, 0), (2, 0, 4), (2, -1, 0)):
        with pytest.raises(geocode.TileMissing):
            geocode.tile_url(*bad)
    assert offline.calls == [], "a square that does not exist is not worth a request"


def test_a_square_is_asked_for_as_a_picture_and_only_once(monkeypatch):
    net = FakeNetwork(body=PICTURE)
    monkeypatch.setattr(geocode, "_open", net)
    assert geocode.fetch_tile(12, 3456, 1721) == PICTURE
    assert net.calls == [geocode.tile_url(12, 3456, 1721)]
    assert net.wanted == ["image/png"], "the ask says what kind of bytes it expects"


def test_bytes_that_are_not_a_picture_are_not_handed_to_a_browser(monkeypatch):
    """A captive portal or a proxy's error page answers with a 200 and HTML inside it,
    and those bytes would then be shown from this page's own address."""
    for disguise in (b"GIF89a, not a png", b"<!doctype html>a door, not a map", b""):
        monkeypatch.setattr(geocode, "_open", FakeNetwork(body=disguise))
        with pytest.raises(geocode.TileMissing) as caught:
            geocode.fetch_tile(1, 1, 1)
        assert "not a picture" in str(caught.value)


def test_a_map_that_is_not_there_costs_nobody_the_times(monkeypatch):
    monkeypatch.setattr(geocode, "TILE_RETRY_WAIT", 0.0)
    monkeypatch.setattr(geocode, "_open",
                        FakeNetwork(error=urllib.error.URLError("no route")))
    with pytest.raises(geocode.TileMissing) as caught:
        geocode.fetch_tile(12, 3456, 1721)
    note = str(caught.value)
    assert "tile.openstreetmap.org did not answer" in note
    assert "the times do not need it" in note, "a grey square must not read as a bad time"


def test_a_square_somebody_refused_says_who_refused_it(monkeypatch):
    refused = urllib.error.HTTPError(geocode.TILE_HOST, 404, "not here", {}, None)
    monkeypatch.setattr(geocode, "_open", FakeNetwork(error=refused))
    with pytest.raises(geocode.TileMissing) as caught:
        geocode.fetch_tile(1, 1, 1)
    assert "404" in str(caught.value)


def test_a_map_server_that_cannot_be_verified_is_not_listened_to(monkeypatch):
    monkeypatch.setattr(geocode, "_open",
                        FakeNetwork(error=urllib.error.URLError("certificate check failed")))
    with pytest.raises(geocode.TileMissing) as caught:
        geocode.fetch_tile(1, 1, 1)
    assert "could not be verified" in str(caught.value)


# A view of the page is nine squares, and a browser sends all nine at once, which is how
# a map layer meant for one person browsing ends up refusing to answer at all. The tests
# here are about the difference between a server that is busy and a server that said no:
# only the first is worth asking again, and only once.

def test_a_square_that_was_refused_is_not_chased(monkeypatch):
    """A clean no is a no. The second ask exists for a server that stumbled, not for one
    that does not have that square, and asking it anyway is traffic nobody asked for."""
    refused = urllib.error.HTTPError(geocode.TILE_HOST, 403, "go away", {}, None)
    net = FakeNetwork(error=refused)
    monkeypatch.setattr(geocode, "_open", net)
    with pytest.raises(geocode.TileMissing):
        geocode.fetch_tile(12, 3456, 1721)
    assert len(net.calls) == 1, "a refusal is answered once, not hunted"


def test_a_busy_square_is_asked_for_once_more_and_not_a_third_time(monkeypatch):
    """One second chance is the whole policy: enough for a server that slipped between
    answering nine squares, nowhere near enough to be the reason it slips again."""
    monkeypatch.setattr(geocode, "TILE_RETRY_WAIT", 0.0)
    busy = urllib.error.HTTPError(geocode.TILE_HOST, 503, "busy", {}, None)
    net = AnsweredTwice(busy, PICTURE)
    monkeypatch.setattr(geocode, "_open", net)
    assert geocode.fetch_tile(12, 3456, 1721) == PICTURE
    assert len(net.calls) == 2, "the second ask is the last one"


def test_a_square_with_almost_nothing_in_it_is_still_the_answer(monkeypatch):
    """Measured rather than guessed: the square of lake west of Erie is 103 bytes at
    zoom 12, because at that zoom it is water and a flat colour compresses to nearly
    nothing, while the square beside it with a shoreline in it is 4,687 bytes. So a
    small picture is believed, and asked for once. A rule built on size would have this
    program nagging a stranger for something it was already handed."""
    lake = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b"x" * 95
    net = FakeNetwork(body=lake)
    monkeypatch.setattr(geocode, "_open", net)
    assert len(geocode.fetch_tile(12, 1135, 1517)) == 103
    assert len(net.calls) == 1, "a small square is not evidence of anything failing"


def test_a_square_that_never_arrives_says_it_was_asked_twice(monkeypatch):
    monkeypatch.setattr(geocode, "TILE_RETRY_WAIT", 0.0)
    busy = urllib.error.HTTPError(geocode.TILE_HOST, 502, "bad gateway", {}, None)
    net = AnsweredTwice(busy)
    monkeypatch.setattr(geocode, "_open", net)
    with pytest.raises(geocode.TileMissing) as caught:
        geocode.fetch_tile(12, 3456, 1721)
    assert len(net.calls) == 2
    note = str(caught.value)
    assert "busy" in note and "the times do not need it" in note


def _the_measured_square_sizes_the_prose_quotes() -> dict:
    """The two byte counts README.md and docs/HOW-IT-WORKS.md quote when they argue a small
    square is not evidence of anything: the lake square west of Erie at zoom 12 and the one
    beside it with a shoreline in it. Returned per document, because the two documents quote
    the same measurement in their own words."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    quotes = {}
    for name in ("README.md", "docs/HOW-IT-WORKS.md"):
        prose = " ".join(root.joinpath(*name.split("/")).read_text(encoding="utf-8").split())
        assert "lake west of Erie" in prose, f"{name} no longer quotes the Erie measurement"
        at = prose.index("lake west of Erie")
        window = prose[at:at + 260]
        numbers = [int(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{3})*", window)]
        sizes = [n for n in numbers if n > 12]          # zoom 12 is the square, not its size
        assert len(sizes) == 2, f"{name} quotes {sizes}, and the measurement is two squares"
        quotes[name] = tuple(sizes)
    return quotes


def _the_sizes_the_code_quotes_for_having_no_size_rule() -> tuple:
    """The same two counts, in the comment beside the tile code that says there is
    deliberately no rule about how big a square ought to be. The comment is the reason the
    rule is absent, and it is written in terms of that measurement."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin"
              / "geocode.py").read_text(encoding="utf-8")
    anchor = "no rule here about how big a square"
    assert anchor in source, "geocode.py no longer says why it has no size rule"
    at = source.index(anchor)
    window = source[max(0, at - 80):at + 340]
    numbers = [int(n.replace(",", "")) for n in re.findall(r"\d{1,3}(?:,\d{3})*", window)]
    sizes = [n for n in numbers if n > 12]
    assert len(sizes) == 2, f"that comment quotes {sizes}, and the measurement is two squares"
    return tuple(sizes)


def test_the_measurement_behind_the_absent_size_rule_is_one_measurement():
    """README.md: "the square of lake west of Erie is 103 bytes at zoom 12 and the one beside
    it, with a shoreline in it, is 4,687", docs/HOW-IT-WORKS.md: the same two squares at the
    same zoom, and a comment in geocode.py: "the measurement says not to have one". Three
    copies of one number pair, and the code's copy is the argument for a rule that is
    deliberately absent. Re-measure in one place and the other two argue from a figure nobody
    took, which is how a size threshold comes back on the strength of a stale pair."""
    quoted = _the_measured_square_sizes_the_prose_quotes()
    written = _the_sizes_the_code_quotes_for_having_no_size_rule()
    every = set(quoted.values()) | {written}
    assert len(every) == 1, (
        f"the documents quote {quoted} and the comment beside the tile code quotes {written}; "
        "they are supposed to be one measurement")
    small, large = written
    assert small < large, (
        f"the comment quotes {written}, and the point of it is a flat square smaller than a "
        "shoreline one")


def test_the_code_that_quotes_the_measurement_still_has_no_size_rule():
    """The comment says the absence is deliberate. Add a byte floor to the fetch and the
    comment, both documents and the household's map all start lying: the daemon would ask a
    stranger again for a square it had already been handed."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "src" / "muezzin"
              / "geocode.py").read_text(encoding="utf-8")
    starts = [source.index(f"def {name}") for name in ("_one_tile", "fetch_tile")]
    body = source[min(starts):max(starts) + 2000]
    judged = re.findall(r"len\([a-z_]+\)\s*[<>=!]", body)
    assert not judged, (
        f"the tile fetch now judges a square by its size ({judged}), which is the rule the "
        "comment and both documents say was measured away")


def test_the_measurement_guard_follows_a_figure_remeasured_on_one_side():
    """Re-measuring every copy together is a correction; one copy alone leaves two documents
    quoting a number nobody took. Built from pieces so this file does not hold the pair."""
    small, large = 103, 4_687
    quoted = {"README.md": (small, large), "docs/HOW-IT-WORKS.md": (small, large)}
    written = (small, large)
    assert len(set(quoted.values()) | {written}) == 1, "today's copies were refused"
    moved = dict(quoted)
    moved["README.md"] = (small + 12, large)
    assert len(set(moved.values()) | {written}) == 2, \
        "one document re-measured and the guard still called it one measurement"

