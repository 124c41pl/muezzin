"""Container files are documentation that runs.

These checks are cheap, and they live next to the code because the two mistakes
they prevent are the boring kind that only show up after a release: a Dockerfile
that COPYs a path the repo no longer has, and a compose file that quietly drops
the mount or the network mode the speaker discovery depends on. Nothing here
needs a Docker daemon.
"""
from __future__ import annotations

import dataclasses
import inspect
import json
import re
import shlex
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path

import yaml

from muezzin import __version__, web
from muezzin.config import Profile

ROOT = Path(__file__).resolve().parents[1]


def _copy_lines(text: str) -> list[list[str]]:
    """The COPY instructions in a Dockerfile, as argument lists."""
    return [line.strip().split()[1:] for line in text.splitlines()
            if line.strip().upper().startswith("COPY ")]


def test_the_image_copies_only_paths_this_repo_has():
    """A COPY that names a deleted directory is a build that fails on someone
    else's machine an hour after the commit that seemed fine here."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copies = _copy_lines(text)
    assert copies, "the Dockerfile copies nothing, so it builds an image with no muezzin in it"
    for parts in copies:
        for src in parts[:-1] if len(parts) > 1 else parts:
            if src.startswith("--"):               # a COPY --from=stage flag
                continue
            assert (ROOT / src).exists(), f"COPY {parts}: this repo has no {src}"


def test_the_container_does_not_run_as_root():
    """It listens on the LAN and reads whatever the profile points it at; staying
    an ordinary user is cheap insurance when something in that chain is wrong."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "useradd" in text and "USER azan" in text


def test_the_image_ships_no_code_that_is_not_mine():
    """This directory also holds private notes, personal configs and working
    material gathered while looking at another program's installer. None of it is
    muezzin's, and none of it may leave this repo inside an image."""
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for blocked in (".git/", ".venv/", "research/", "notes/", "tests/", "notes/FINDINGS.md"):
        assert blocked in ignore, f".dockerignore does not exclude {blocked}"


def _named_paths_in_the_docker_ignore(text):
    """The .dockerignore lines that name one path, rather than a pattern of names."""

    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#") and "*" not in line]


def _an_ignore_entry_names_something_here(entry, root=ROOT):
    """Whether a .dockerignore entry still corresponds to something in this repository.

    A trailing slash makes it a directory pattern, which Docker applies at every depth,
    so `__pycache__/` counts while the folder is anywhere in the tree. Without the
    slash the entry names one path at the top of the build context."""

    name = entry.rstrip("/")
    if (root / name).exists():
        return True
    if entry.endswith("/"):
        return any(directory.name == name and ".venv" not in directory.parts
                   for directory in root.rglob(name))
    return False


def test_every_path_the_docker_ignore_names_is_still_a_path_here():
    """.dockerignore:1-4 says what it is for: "version control, the virtualenv, the
    tests, and the private notes and working material in this directory", and it names
    the working material path by path. The list is the only record of what the image is
    refusing to carry, so an entry outlives the folder it was written for and still
    reads as a decision somebody made.

    Four of these entries named folders this repository no longer has - `tools/`,
    `extracted/`, `extracted2/`, `issdir/` - and `FINDINGS.md` names a file that now
    lives under `notes/`, which is excluded a line above it. Nothing notices: a pattern
    for a folder that is not there excludes nothing, and the person reading the file
    learns that unpacked binaries were dealt with when the folder that held them is
    gone. Meanwhile the entry that would exclude the *next* such folder is the dead one
    with the old name.

    Patterns with a wildcard are left alone: `*.exe` and `__pycache__/` guard against a
    thing that may appear, which is a different claim from naming a folder that exists.
    """

    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    named = _named_paths_in_the_docker_ignore(ignore)
    assert len(named) >= 10, f"only {named} paths are named by name in .dockerignore"
    missing = [entry for entry in named if not _an_ignore_entry_names_something_here(entry)]
    assert not missing, (
        f".dockerignore excludes {missing}, which this repository no longer holds: the "
        "line excludes nothing, and the file still reads as though that material is "
        "here and has been kept out of the image")


def test_the_docker_ignore_guard_follows_a_folder_that_was_renamed(tmp_path):
    """A working folder renamed on disk and in .dockerignore in the same pass is a
    rename; the list is paired to the directory, not pinned to one name."""

    (tmp_path / "notes").mkdir()
    (tmp_path / "research").mkdir()
    (tmp_path / "src" / "__pycache__").mkdir(parents=True)

    def stale(entries, root):
        return [entry for entry in entries if not _an_ignore_entry_names_something_here(
            entry, root)]

    shipped = ["notes/", "research/", "tests/", "__pycache__/"]
    assert stale(shipped, tmp_path) == ["tests/"], (
        f"the reading does not match this checkout: {stale(shipped, tmp_path)}")

    (tmp_path / "notes").rename(tmp_path / "fieldnotes")
    assert sorted(stale(shipped, tmp_path)) == ["notes/", "tests/"], (
        "a folder renamed on disk leaves the entry naming nothing, and nothing notices")

    renamed = [entry if entry != "notes/" else "fieldnotes/" for entry in shipped]
    (tmp_path / "tests").mkdir()
    assert stale(renamed, tmp_path) == [], (
        "the same rename carried through the folder and the file has to read as fine")


def test_the_compose_file_parses_and_keeps_what_discovery_needs():
    doc = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = doc["services"]
    main = services["muezzin"]
    assert main["build"] == "."
    assert main["network_mode"] == "host", "speaker discovery needs the LAN, not a bridge"
    mounts = " ".join(main["volumes"])
    assert "/app/config" in mounts and "/app/media" in mounts, "your profile and audio must be mounted"
    assert "ports" not in main, "with host networking a port mapping is silently ignored"
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "Docker Desktop" in text, "the one thing Windows users hit must be said out loud"


def test_a_service_type_named_in_the_prose_is_one_the_code_actually_uses():
    """The reason the compose file asks for host networking is mDNS, and the
    sentence that says so names the two service types a stuck person would look
    for with an mDNS browser or a packet capture. One of them was written as
    `_cast._tcp`, which is not a service type anything advertises, so that
    troubleshooting step searched for traffic that was never there. A name in the
    prose has to be a name in the code.
    """
    prose = ["docker-compose.yml", "Dockerfile", "README.md", "SECURITY.md",
             "docs/HOW-IT-WORKS.md", "config/README.md"]
    named: set[str] = set()
    for rel in prose:
        named.update(re.findall(r"_[a-z]+(?:\._sub)?\._tcp", (ROOT / rel).read_text(encoding="utf-8")))
    assert named, "no service type is named in any document, so this check proves nothing"
    used: set[str] = set()
    for rel in ("src/muezzin/backends.py", "src/muezzin/box.py"):
        used.update(re.findall(r'"(_[a-z]+\._tcp)', (ROOT / rel).read_text(encoding="utf-8")))
    assert used, "the code browses or advertises no service type at all, so this check proves nothing"
    unknown = sorted(named - used)
    assert not unknown, (f"documents name mDNS service types the code never browses or advertises: "
                         f"{unknown}; the code uses {sorted(used)}")


def _instruction(text: str, word: str) -> str:
    """The Dockerfile's single ENTRYPOINT or CMD line, or a loud failure."""
    lines = [line.strip() for line in text.splitlines() if line.strip().upper().startswith(word)]
    assert len(lines) == 1, f"the Dockerfile should hold exactly one {word}, found {len(lines)}"
    return lines[0]


def test_the_container_lets_the_page_finish_the_setup():
    """Everything that sets a household up — the map, the postal-code box, the
    speaker scan, the upload — is on the page, and the image is what a person
    pulls before they own a profile. Defaulting that page to read-only shipped a
    container that could only ever display somebody else's timetable, with the fix
    hidden in a flag nobody read; the comment beside it even named the flag that
    does the opposite. So writing is the default, and what has to stay in this file
    is the reason: the page has no login, and `--read-only` is the variant for a
    network you would not hand your schedule to."""
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    cmd = _instruction(docker, "CMD")
    assert "daemon" in cmd and "--web" in cmd, "the default has to run the daemon and the page"
    assert "muezzin.yaml" in cmd, "and read the profile from the folder compose mounts"
    assert "--read-only" not in cmd, "the page must be able to save the profile being set up"
    assert "--read-only" in docker, "the locked variant belongs in the comment next to it"
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "--read-only" in compose, "a hardened box needs the shape ready to uncomment"
    assert "login" in docker + compose, "the cost of a writable page is stated, not implied"


def test_a_second_container_can_move_the_ports_without_rewriting_the_command():
    """The machine that already runs muezzin is the one that has to change a port.

    A container can set its environment without being handed the argument list, but
    an argument that already carries a number outranks a variable — that is the
    whole reason a `command:` in somebody's own compose file still wins. So a port
    pinned in this image's CMD turns MUEZZIN_WEB_PORT into a no-op for exactly the
    person who needs it, and nothing in the build says so: they set the variable,
    the page answers on 8020 anyway, and the second container fails on the port the
    first one is holding. A bare `--web` is what keeps the knob turned.

    The names belong in the README for the same reason they belong in the image: the
    alternative to documenting them is that they exist and nobody reaches for them.
    """
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    cmd = _instruction(docker, "CMD")
    assert '"--web"]' in cmd, "the image pins its own page port, so the environment cannot move it"
    for name in ("MUEZZIN_WEB_PORT", "MUEZZIN_HTTP_PORT"):
        assert name in docker, f"the image says nothing about {name}"
        assert name in (ROOT / "README.md").read_text(encoding="utf-8"), f"{name} is undocumented"


def test_the_image_declares_the_ports_the_container_stands_on():
    """`EXPOSE 8020 8010`, the sentence naming which is which, and the compose file's
    first-run instruction are all prose, and the numbers they repeat come from the program:
    what a daemon with no `MUEZZIN_WEB_PORT` set and no `http_port:` in its profile actually
    binds. Nothing read them back, so a moved default would leave the image advertising the
    door it no longer uses - `docker inspect` reporting one pair while the container answers
    on another, and the sentence that tells a person what to dial sending them to a port
    nothing is listening on. The media server's own default is pinned to the profile's on the
    Windows side, so these two halves together join every number a container repeats."""
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    declared = re.findall(r"(?m)^EXPOSE ((?:\d+ )*\d+)\s*$", docker)
    assert declared, "the image stopped declaring which ports it answers on"
    ports = [int(p) for p in declared[0].split()]

    told = re.search(r"# (\d+) is the panel, (\d+) the media server", docker)
    assert told, "the image no longer says which of its two ports is which"

    page = inspect.signature(web.WebPanel.__init__).parameters["port"].default
    recordings = next(f.default for f in dataclasses.fields(Profile)
                      if f.name == "http_port")
    assert sorted(ports) == sorted([page, recordings]), (
        f"the image declares {ports}, but a container nobody configures answers on {page} "
        f"for the page and {recordings} for the recordings")
    assert [int(p) for p in told.groups()] == [page, recordings], (
        f"the image calls {told.group(1)} the panel and {told.group(2)} the media server, "
        f"while the program answers on {page} and {recordings}")

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    dial = re.search(r"open http://<this machine>:(\d+)", compose)
    assert dial, "the compose file no longer tells a person what to dial on first run"
    assert int(dial.group(1)) == page, (
        f"the compose file sends a browser to {dial.group(1)}, where the page is on {page}")


def test_the_first_run_of_a_container_has_a_profile_to_read():
    """A daemon pointed at an empty volume answers with a usage error and exits 2,
    which on `docker compose up` reads as a broken image rather than as a step
    nobody told you about. So the image writes the starter itself, once.

    The starter command is the first thing the container runs, and this check used to
    pin its spelling as the literal `--media-dir /app/media`. That pinned the wrong
    thing twice over: renaming the flag on `init` left the check green while the script
    handed the program an argument it no longer takes, and renaming it in the program
    and the script together - a rename, not a break - failed here anyway. So the argv
    is read out of the script and asked of the program instead, and the path keeps its
    own check because the mounted folder is the point of the flag."""
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    script = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert _instruction(docker, "ENTRYPOINT") == 'ENTRYPOINT ["/app/docker-entrypoint.sh"]'
    assert "docker-entrypoint.sh /app/" in docker, "the script has to be in the image"
    assert "chmod 755" in docker, "a script nobody may execute is a container that never starts"
    assert "-c \"$CONFIG\"" in script and "/app/media" in script, \
        "the starter must name the mounted audio folder, not a path inside the config volume"
    argv = _the_command_the_entrypoint_runs(script)
    mismatched = _arguments_the_program_takes(argv, _the_help_the_program_gives("init"))
    assert not mismatched, (
        f"the entrypoint passes {mismatched} to `muezzin init`, which does not list them: "
        "a fresh container stops at its first command with unrecognized arguments")
    assert "[ ! -f" in script, "a profile that already exists is never written over"
    # exec is not style: without it this script is PID 1, `docker stop` waits out
    # its timeout instead of stopping, and an adhan that was mid-play gets killed.
    assert "exec muezzin" in script, "the daemon must be the process Docker sends signals to"


def test_the_script_the_container_runs_survives_a_windows_clone():
    """The entrypoint is the one file here that an operating system executes rather
    than reads, and the kernel takes the shebang as the name of an interpreter. Give
    that file Windows endings and the name it asks for is `/bin/sh` with a carriage
    return on the end, which is not a thing that exists: the container answers
    "no such file or directory" and dies before muezzin starts, in front of somebody
    who followed our own build-the-image instructions and changed nothing wrong.
    `core.autocrlf=true`, the usual setting on Windows, is what does it to a clone."""
    script = (ROOT / "docker-entrypoint.sh").read_bytes()
    assert b"\r" not in script, "a carriage return in a shell script names an interpreter that is not there"
    assert script.startswith(b"#!/bin/sh\n"), "the shebang has to end where the line does"
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.sh" in attributes and "eol=lf" in attributes, \
        "nothing else in this suite can notice a clone that cannot boot"


def test_the_published_tag_is_the_one_the_readme_promises():
    """The registry tag must be the version, not the git tag.

    Publishing the git ref name puts a `v`-prefixed tag on ghcr while every
    instruction in the README says to pull the bare version, and the build stays
    green the whole time: the failure belongs to whoever follows the
    instructions a week later, with no way to tell that the recipe and the
    pantry disagree. Nothing else in this suite reads the workflow, so this is
    the only check that can notice.
    """

    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8"))
    steps = doc["jobs"]["build"]["steps"]
    pushed = "\n".join(step["with"]["tags"] for step in steps
                       if step.get("with", {}).get("tags"))
    assert "env.IMAGE_TAG" in pushed, "the published tag must be the version, not the git tag"
    assert "ref_name" not in pushed, "the workflow publishes a v-prefixed tag while the docs promise the bare version"
    guard = "\n".join(step.get("run", "") for step in steps)
    assert "IMAGE_TAG" in guard and "GITHUB_ENV" in guard, "IMAGE_TAG is never set, so the tag is empty"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"docker pull ghcr.io/124c41pl/muezzin:{__version__}" in readme, \
        "the README must tell people to pull the version this package actually is"
    assert "ghcr.io/124c41pl/muezzin:v" not in readme, "no v-prefixed tag is ever published"


def test_no_deployment_file_holds_on_to_the_previous_image():
    """A release commit used to touch six files, and then it touched three.

    `chore(release): 0.1.6` updated the README, config/README, docker-compose,
    docs/HOW-IT-WORKS, pyproject and `__init__`. The 0.2.0 equivalent updated
    three of them, so three files went on naming the image a person would have to
    delete before running the release they were reading about: compose tagged
    whatever it built with the old number, and the container chapter told its
    reader to pull the old number two documents away from a README that said
    otherwise. Suite green, build green, release notes correct, and a stale
    recipe that stays stale until somebody's speaker refuses to play.

    Only tag-shaped mentions count: `muezzin:` with three numbers after it, which
    is how a line picks an artifact. The dated rows in docs/UAT-CHECKLIST.md and
    the packaging notes record what was pressed and what a candidate build would
    be named, so they are deliberately not in this list.
    """

    stale = []
    for name in ("README.md", "docker-compose.yml", "config/README.md", "docs/HOW-IT-WORKS.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for found in re.finditer(r"muezzin:(\d+\.\d+\.\d+)\b", text):
            if found.group(1) != __version__:
                line = text[:found.start()].count("\n") + 1
                stale.append(f"{name}:{line} names :{found.group(1)}")
    assert not stale, "a deployment document pins an image that is not this release: " + ", ".join(stale)


def test_the_image_can_also_be_published_by_hand():
    """A tag push is not the only day this build matters.

    A base image with a hole in it has to be republished under the version
    people already pull, and a repository recreated under the same name can take
    its tags as a push that fires nothing at all: the registry still answers, the
    releases still read perfectly, and nowhere does anything say the pipeline
    behind them has never run once. A hand-started run fixes either case without
    inventing a version number to force one through.

    Both ways this can be wrong are invisible next to a green check mark. A
    hand-started run that builds the branch it was started from publishes a
    version number built from other code, and a hand-started run of an older tag
    also republishes `latest`, which is what everybody who pulls without naming a
    version ends up with.
    """
    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8"))
    triggers = doc.get("on") or doc.get(True)  # `on` is a boolean key under YAML 1.1
    assert "workflow_dispatch" in triggers, "the image cannot be rebuilt without inventing a release"
    assert "tag" in triggers["workflow_dispatch"]["inputs"], \
        "a hand-started run with no tag builds the branch it was started from and publishes a version number"

    steps = doc["jobs"]["build"]["steps"]
    checkout = next(step for step in steps if str(step.get("uses", "")).startswith("actions/checkout"))
    ref = checkout.get("with", {}).get("ref", "")
    assert "inputs.tag" in ref or "outputs." in ref, \
        "a hand-started run checks out the branch it was dispatched from, not the tag it names"

    guards = [step for step in steps if "latest" in step.get("run", "")]
    assert guards, "nothing stops a hand-built older version taking over latest"
    assert any("inputs.tag" in str(step.get("if", "")) or "outputs." in str(step.get("if", "")) for step in guards), \
        "the latest guard runs on tag pushes too, where there is no input to compare against"


def test_a_mistyped_tag_is_refused_before_anything_is_fetched():
    """A typo in the tag box should read like a typo, not like a git crash.

    The first hand-started run of this workflow was asked for `v.0.1.4`, one dot
    too many. Nothing in the workflow noticed, the mistyped name was handed to
    the checkout action as a ref, and what came back was three retries ending in
    "The process '/usr/bin/git' failed with exit code 1": a log full of
    machinery that never once mentions the tag, the box it came from, or what
    either of them should have held. The whole run was spent finding out that a
    string was wrong.
    """
    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8"))
    steps = doc["jobs"]["build"]["steps"]
    shape = [i for i, step in enumerate(steps) if "is not a tag" in step.get("run", "")]
    assert shape, "a mistyped tag becomes a git crash instead of one sentence naming what was typed"

    checkout_at = next(i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/checkout"))
    assert shape[0] < checkout_at, "the tag is examined after it has already been handed to git"

    guard = steps[shape[0]]
    assert "workflow_dispatch" in str(guard.get("if", "")), \
        "a tag push has no tag box, so this guard would fail every release build"

    checkout = steps[checkout_at]
    assert "steps." in checkout.get("with", {}).get("ref", ""), \
        "the tag reaches the ref as typed, spaces and all, and git calls that a ref that does not exist"
    assert "GITHUB_OUTPUT" in guard["run"], \
        "the cleaned-up tag has nowhere to go, so the checkout still receives the raw box"


def test_the_workflows_only_use_functions_github_understands():
    """An unknown function in an expression fails the file, not the line.

    The tag guard started life as `trim(inputs.tag)`, which reads like ordinary
    code and is not: GitHub expressions ship a short list of functions, and one
    that isn't on it does not fail the step that mentions it. It makes the whole
    workflow unreadable, and the only sign is a run against the merge named after
    the file's path instead of its name, with no jobs at all to open. Python's
    YAML parser, which is what these tests use, is happy with it, so the mistake
    reached the default branch and sat there red.
    """
    known = {
        "contains", "endswith", "startswith", "format", "join", "tojson", "fromjson",
        "hashfiles", "success", "failure", "always", "cancelled", "bool", "int", "string",
    }
    for workflow in ("ci.yml", "image.yml"):
        text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
        for expression in re.findall(r"\$\{\{(.+?)\}\}", text, re.DOTALL):
            for call in re.findall(r"([A-Za-z_][\w-]*)\s*\(", expression):
                assert call.lower() in known, (
                    f"{workflow}: GitHub has no {call}(), so the whole file stops parsing and "
                    f"the run that follows carries no jobs to read the error in"
                )


VERSION_LIST = re.compile(r"3\.\d+(?:\s*(?:,|and|or|/)\s*3\.\d+)*")
VERSION = re.compile(r"3\.\d+")


def _ci_runs():
    """The versions the pytest job's matrix names, and the one the lint job runs on,
    read out of the workflow itself."""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    matrix = doc["jobs"]["pytest"]["strategy"]["matrix"]["python-version"]
    lint = [step["with"]["python-version"] for step in doc["jobs"]["lint"]["steps"]
            if step.get("uses", "").startswith("actions/setup-python")]
    return [str(v) for v in matrix], [str(v) for v in lint]


def _versions_a_sentence_names(text: str, where: str, anchor: str):
    """The version list written right after `anchor`, as it stands in the file."""
    flat = " ".join(text.split())
    hit = re.search(anchor + r"\s*(" + VERSION_LIST.pattern + ")", flat)
    assert hit, f"{where} no longer says it where this test reads it: {anchor}"
    return hit.group(1)


def test_the_readme_promises_the_python_the_installer_of_choice_runs_on():
    """The install section is the sentence a person reads before they have anything
    installed, and it used to carry a figure nothing in the tree agreed with: `Python
    3.10+ (3.11 through 3.15 are what it is tested on)`. The workflow matrix runs 3.10
    and 3.12, HOW-IT-WORKS says 3.10 and 3.12, and 3.13 through 3.15 appear nowhere as
    a run. The claim also named the floor as tested while the sentence in HOW-IT-WORKS
    that records a real 3.10 failure was the accurate one.

    So the floor the README offers has to be the floor `pyproject.toml` promises and the
    lowest thing CI runs, and the versions README and HOW-IT-WORKS say CI runs have to be
    the versions the matrix names. The pairing runs both ways: a matrix that grows and a
    README that moves with it stay green, and either half left behind goes red."""
    matrix, lint = _ci_runs()
    assert len(matrix) >= 2 and len(lint) == 1, f"the matrix is not shaped as read: {matrix}"
    promises = re.search(r'requires-python\s*=\s*">=\s*(3\.\d+)"',
                         (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert promises, "pyproject.toml no longer states a floor this test can read"
    floor = promises.group(1)
    assert floor == min(matrix), (
        f"pyproject.toml promises {floor} and the lowest version CI runs is {min(matrix)}: "
        "the version the package says it installs on is never installed by anything")

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    how = (ROOT / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    floor_line = re.search(r"Python (3\.\d+) or newer", " ".join(readme.split()))
    assert floor_line, "the README's install section no longer states a floor"
    assert floor_line.group(1) == floor, (
        f"the README tells a person {floor_line.group(1)} and pyproject promises {floor}")
    for where, named in (
            ("README.md", _versions_a_sentence_names(readme, "README.md",
                                                     r"CI runs the suite on")),
            ("docs/HOW-IT-WORKS.md", _versions_a_sentence_names(
                how, "docs/HOW-IT-WORKS.md",
                r"CI runs the suite and the oracle[^.]*on Python")),
    ):
        claimed = set(VERSION.findall(named))
        assert claimed == set(matrix), (
            f"{where} says CI runs {named} and the matrix runs {matrix}: the run a person "
            "is told about is not the run they would be reading a failure from")


def test_the_python_promise_guard_moves_with_the_matrix():
    """A ban would freeze the matrix at two versions; what is wanted is that the promise
    and the workflow stay the same fact. Both fixtures are built from pieces so this file
    does not contain a sentence that matches its own patterns."""
    joined = "CI runs the suite " + "on "
    two = joined + "3." + "10 and 3." + "12"
    three = joined + "3." + "10, 3." + "12 and 3." + "13"
    assert set(VERSION.findall(two)) == {"3." + "10", "3." + "12"}, (
        "the sentence a carried-through edit would write is not the one this test reads")
    assert set(VERSION.findall(three)) != set(VERSION.findall(two)), (
        "a version added to the matrix and not to the prose would still pass")


def _as_tuple(text: str):
    return tuple(int(part) for part in text.split("."))


def test_the_interpreter_figures_in_pyproject_and_the_dockerfile_agree():
    """One file states the floor four times over, and a second file picks an interpreter.

    `pyproject.toml` says `requires-python = ">=3.10"`, lists 3.10, 3.11 and 3.12 as the
    versions it is written for, and sets ruff's `target-version = "py310"` - the comment
    above that line says the target is "the floor stated in requires-python above", which
    is a pairing this suite had never checked. The Dockerfile starts from
    `python:3.12-slim`, the one interpreter in the tree that is chosen by a build rather
    than by a person.

    So: the lint target is the floor, the versions claimed on the package index include
    the floor, every version CI installs, and the one the image runs, and none of them is
    below the floor the same file promises. Raising `requires-python` and forgetting the
    lint target, or shipping an image older than the floor, is a metadata lie rather than
    a bug, and those are the kind that outlive every test."""
    py = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    floor = re.search(r'requires-python\s*=\s*">=\s*(3\.\d+)"', py)
    assert floor, "pyproject.toml no longer states a floor this test can read"
    floor = floor.group(1)
    target = re.search(r'target-version = "py(3)(\d+)"', py)
    assert target, "pyproject.toml no longer states a lint target this test can read"
    lint_target = f"{target.group(1)}.{target.group(2)}"
    assert lint_target == floor, (
        f"ruff rewrites for {lint_target} while the package promises {floor}: the file's "
        "own comment says the target is the floor, and a newer target accepts syntax the "
        "floor cannot parse")

    claimed = set(re.findall(r'Programming Language :: Python :: (3\.\d+)"', py))
    assert floor in claimed, f"the package index is told nothing about {floor}, the floor"
    matrix, lint = _ci_runs()
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    image = re.search(r"FROM python:(3\.\d+)", docker)
    assert image, "the Dockerfile no longer names an interpreter this test can read"
    runs = set(matrix) | set(lint) | {image.group(1)}
    missing = sorted(runs - claimed, key=_as_tuple)
    assert not missing, (
        f"CI or the image runs {missing}, which the package index is not told about: the "
        f"upload is a claim about {sorted(claimed, key=_as_tuple)}")
    below = sorted((v for v in claimed if _as_tuple(v) < _as_tuple(floor)), key=_as_tuple)
    assert not below, (
        f"the package index claims {below}, which `requires-python` refuses to install: "
        "the two lines sit eleven lines apart in one file")


def _the_container_folders_the_documented_run_mounts(rel: str) -> list[str]:
    """The right-hand side of every `-v host:container` in a docker run a document shows.

    Both blocks wrap over three lines with a trailing backslash, so the flags have to be
    rejoined before the mounts can be read off them.
    """
    text = (ROOT / rel).read_text(encoding="utf-8")
    joined = re.sub(r"\\\s*\n", " ", text)
    mounted: list[str] = []
    for line in joined.splitlines():
        if "docker run" not in line:
            continue
        mounted += re.findall(r"-v\s+\S*:([/\w.-]+)", line)
    return mounted


def _the_folders_the_container_reads(entry: str) -> tuple[str, str]:
    """Where the entrypoint writes the starter profile, and where it points the audio.

    The assignment and the flag, not a guess: the line that says `CONFIG=...` and the
    `--media-dir` on the `muezzin init` that follows it.
    """
    profile = re.search(r'^CONFIG=(/\S+)/[^/\s]+$', entry, re.MULTILINE)
    audio = re.search(r'--media-dir\s+(/[/\w.-]+)', entry)
    assert profile and audio, (
        "the entrypoint no longer names both the profile path and the media folder it "
        "points the starter at, so there is no pair of folders to check a mount against")
    return profile.group(1), audio.group(1)


def _the_folders_the_image_builds(dockerfile: str) -> list[str]:
    """Every container folder a RUN instruction in the Dockerfile mkdirs."""
    built: list[str] = []
    for line in re.findall(r"^RUN(.*)", dockerfile, re.MULTILINE | re.DOTALL):
        for mkdir in re.findall(r"mkdir -p ([^\\&;]+)", line):
            built += [p for p in mkdir.split() if p.startswith("/")]
    return sorted(set(built))


def test_what_a_person_mounts_is_what_the_container_reads():
    r"""Two documents tell a person to type a docker run, and nothing joined its mounts to
    the folders the image actually reads.

    README.md:388-390 and docs/HOW-IT-WORKS.md:1101-1103 both mount the profile folder and
    the audio folder, docker-compose.yml:27-29 mounts the same two plus the output folder,
    and the names on the container side are not decoration: docker-entrypoint.sh:17 writes
    the starter profile at `$CONFIG` (line 20 points its media at the audio mount) and
    Dockerfile:67 starts the daemon with `-c` naming that same path. So the container-side
    name is a promise shared by four files.

    Rename it on one side and the documented command still starts a container that comes up
    healthy: the bind mounts a folder nothing reads, the daemon writes its starter into a
    path only the image owns, and the page shows a timetable for a place nobody chose. The
    person's `./config` stays empty and no error names the mismatch, because neither side is
    wrong on its own. Nothing in this file read a docker run line at all.

    What this asks for is that the folders the container reads are the folders the documents
    mount, not that the mount paths never move: carrying a move through the entrypoint, the
    Dockerfile, the compose file and both documents keeps it, and the companion below drives
    that with a folder name built from pieces so this file cannot match its own patterns."""
    entry = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))

    profile_dir, media_dir = _the_folders_the_container_reads(entry)
    built = _the_folders_the_image_builds(dockerfile)
    docs = {"README.md": _the_container_folders_the_documented_run_mounts("README.md"),
            "docs/HOW-IT-WORKS.md": _the_container_folders_the_documented_run_mounts(
                "docs/HOW-IT-WORKS.md")}
    service = [v.split(":")[-1] for v in compose["services"]["muezzin"]["volumes"]]

    for name, mounted in docs.items():
        assert mounted, f"{name} shows no docker run with a mount, so this pairing is vacuous"
        missing = sorted(f for f in (profile_dir, media_dir) if f not in mounted)
        assert not missing, (
            f"{name} mounts {sorted(mounted)}, but the container reads its profile from "
            f"{profile_dir} and its audio from {media_dir}: {missing} is never mounted, so "
            "the documented command starts a container that cannot see either folder")
        extra = sorted(f for f in mounted if f not in built)
        assert not extra, (
            f"{name} mounts {extra}, a folder no instruction in the Dockerfile creates; the "
            f"image makes {sorted(built)}")
    unmounted = sorted(f for f in (profile_dir, media_dir) if f not in service)
    assert not unmounted, (
        f"docker-compose.yml mounts {sorted(service)} while the container reads "
        f"{profile_dir} and {media_dir}: {unmounted} is missing, so `docker compose up` "
        "starts the same broken pair the documents would have")


def test_the_documented_mount_guard_follows_a_folder_the_image_moved():
    """A container folder that moves everywhere is a rename, not a broken document."""

    def current(doc_mounts, built, profile_dir, media_dir, compose_mounts):
        for mounted in doc_mounts.values():
            if any(f not in mounted for f in (profile_dir, media_dir)):
                return False
            if any(f not in built for f in mounted):
                return False
        return all(f in compose_mounts for f in (profile_dir, media_dir))

    root = "/ap" + "p"
    audio = root + "/me" + "dia"
    profile = root + "/con" + "fig"
    shown = {"a": [profile, audio], "b": [profile, audio]}
    assert current(shown, [profile, audio, root + "/o" + "ut"], profile, audio,
                   [profile, audio, root + "/o" + "ut"]) is True
    moved = "/sr" + "v"
    assert current({k: [v.replace(root, moved) for v in vs] for k, vs in shown.items()},
                   [x.replace(root, moved) for x in [profile, audio, root + "/o" + "ut"]],
                   moved + "/con" + "fig", moved + "/me" + "dia",
                   [x.replace(root, moved) for x in [profile, audio, root + "/o" + "ut"]]
                   ) is True, "a folder renamed in every file at once must not be reported"
    assert current({k: [v.replace(root, moved) for v in vs] for k, vs in shown.items()},
                   [profile, audio, root + "/o" + "ut"],
                   profile, audio,
                   [profile, audio, root + "/o" + "ut"]) is False, (
        "documents mounting a folder the image never builds has to be reported")


def _the_repository_a_remote_names(url):
    """owner/repo, from whichever URL a clone fetches from."""

    path = url.strip().removesuffix("/")
    if path.startswith("git@") or ":" in path.split("/")[0]:
        path = path.split(":", 1)[1]
    path = path.removesuffix(".git").rstrip("/")
    parts = [p for p in path.split("/") if p]
    return "/".join(parts[-2:]).lower()


def _the_address_the_build_pushes(workflow, remote):
    """The registry path the publish step names, with `github.repository` resolved."""

    env = workflow.get("env") or {}
    name = str(env.get("IMAGE", ""))
    if "github.repository" in name:
        name = _the_repository_a_remote_names(remote)
    return f"{env.get('REGISTRY', '')}/{name}".lower()


def test_the_image_the_documents_name_is_the_one_the_workflow_publishes():
    """Nine lines across three documents say to pull one address; the build names it too.

    `image.yml:29-30` puts the artifact together out of `REGISTRY` and
    `github.repository`, and README, docs/HOW-IT-WORKS and docker-compose each
    spell the result out as `ghcr.io/` followed by owner and repository. The two
    halves are written by different hands and nothing had ever compared them, so
    the address is a promise held only by whoever happens to remember it.

    The quiet direction is a repository that moves, is renamed, or is recreated
    under a different owner - the same case `image.yml:11-13` already names as a
    reason a hand-started run exists. The build keeps publishing, the registry
    keeps answering for whoever has the old address saved, and every instruction
    a person follows from the README ends in "manifest unknown" with no line in
    this repository saying why.

    Only the address is compared, never the tag: the tag has its own guard.
    """

    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "image.yml").read_text(
        encoding="utf-8"))
    remote = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    assert remote.returncode == 0, "this clone has no origin, so nothing can say where it is"
    published = _the_address_the_build_pushes(workflow, remote.stdout)
    assert published.count("/") == 2 and published.startswith("ghcr.io/"), (
        f"the workflow publishes {published}, which is not a registry address")

    named = set()
    for name in ("README.md", "docs/HOW-IT-WORKS.md", "docker-compose.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        named |= {found.group(1).rstrip("/")
                  for found in re.finditer(r"(ghcr\.io/[A-Za-z0-9._/-]+?)(?::\d|[\s\"`'])",
                                           text)}
    assert named, "no document names an image for a person to pull"
    off = sorted(address for address in named if address != published)
    assert not off, (
        f"the documents name {' and '.join(off)} while the build pushes {published}; a person "
        "following them gets a manifest unknown and no word about why")


def test_the_published_address_guard_follows_a_repository_that_moved():
    """An address rewritten in the documents along with the repository is not stale."""

    def current(published, named):
        return bool(named) and all(address == published for address in named)

    here = "ghcr.io/" + "one/two"
    assert current(here, {here}), "a document matching the build was refused"
    moved = "ghcr.io/" + "three/two"
    assert not current(moved, {here}), (
        "documents left naming the repository the build no longer pushes read as fine")
    assert current(moved, {moved}), (
        "an address rewritten with the repository has to read as fine")


def _the_systems_the_matrix_runs_on():
    """The runner images the pytest job builds on, as the workflow spells them."""

    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    return [str(entry) for entry in doc["jobs"]["pytest"]["strategy"]["matrix"]["os"]]


def _the_systems_a_sentence_names(text, anchor):
    """The operating systems written into a sentence, lowered and split on commas."""

    flat = " ".join(text.split())
    hit = re.search(anchor + r"([a-zA-Z, ]+?), on Python", flat)
    assert hit, f"the document no longer says it where this test reads it: {anchor}"
    words = re.split(r",|\band\b", hit.group(1))
    return {word.strip().lower() for word in words if word.strip()}


def test_the_systems_the_document_credits_ci_with_are_the_ones_the_matrix_names():
    """docs/HOW-IT-WORKS.md:1261 promises three operating systems, and the matrix is the
    only file that can keep that promise.

    The sentence reads "CI runs the suite and the oracle on ubuntu, windows and macOS",
    and the paragraph under it spends two measured readings on the differences between
    them - a Windows `PermissionError` carrying a `winerror` no other system has, a mac
    reaching a file through `afplay`. `ci.yml:48` is what decides whether any of that is
    tested, and nothing in this suite had ever read it: cutting `macos-latest` to save
    runner minutes is an ordinary edit, the job names stop mentioning a mac, every check
    stays green, and the document goes on explaining what the mac job proved.

    So the systems the document names have to be the systems the workflow names, with
    only the `-latest` suffix between them. Versions are left to the guard above, which
    already pairs those.
    """

    runs = _the_systems_the_matrix_runs_on()
    assert len(runs) >= 2, f"the pytest matrix is not shaped as this test reads it: {runs}"
    how = (ROOT / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    named = _the_systems_a_sentence_names(how, r"CI runs the suite and the oracle on ")
    expected = {entry.split("-")[0].lower() for entry in runs}
    assert named == expected, (
        f"the document says CI runs on {' and '.join(sorted(named))} while the matrix runs "
        f"{' and '.join(sorted(expected))}: the systems a reader is told a failure was "
        "seen on are not the systems anything looks at")


def test_the_system_guard_follows_a_runner_the_project_dropped():
    """A runner cut from the matrix, with the sentence rewritten in the same edit, is a
    decision rather than a stale claim."""

    def current(matrix, sentence):
        expected = {entry.split("-")[0].lower() for entry in matrix}
        named = _the_systems_a_sentence_names(sentence, "CI runs the suite and the oracle on ")
        return bool(expected) and named == expected

    three = "CI runs the suite and the oracle on " + "ubuntu, windows and macOS, on Python"
    assert current(["ubuntu-latest", "windows-latest", "macos-latest"], three) is True, (
        "the sentence as written today was refused")
    dropped = ["ubuntu-latest", "windows-latest"]
    assert current(dropped, three) is False, (
        "a mac cut from the matrix while the document still promises one reads as fine")
    rewritten = "CI runs the suite and the oracle on " + "ubuntu and windows, on Python"
    assert current(dropped, rewritten) is True, (
        "a document rewritten in the same edit as the matrix has to read as fine")


def _the_platforms_the_build_makes():
    """The platforms the publish step names, as `linux/amd64` strings."""

    text = (ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(text)
    steps = doc["jobs"]["build"]["steps"]
    named = [str(step["with"]["platforms"]) for step in steps
             if step.get("with", {}).get("platforms")]
    assert len(named) == 1, f"the workflow names platforms in {len(named)} steps, not one"
    return {part.strip() for part in named[0].split(",") if part.strip()}


def test_the_architectures_the_document_promises_are_the_ones_the_build_makes():
    """docs/HOW-IT-WORKS.md:1180 promises a Pi owner an arm64 image; the publish step is
    the only thing that makes one.

    The sentence is "`image.yml` builds `linux/amd64` and `linux/arm64` when you push a
    `v*` tag", eleven lines above the `docker pull` this section tells a reader to run -
    and the same document has a whole chapter on running the daemon on a Raspberry Pi,
    with README:22 and README:376 promising a Pi as a supported machine. The build says
    `platforms: linux/amd64,linux/arm64` at `image.yml:121`, and no test had ever read
    that line.

    Cutting arm64 is an edit someone under QEMU timeouts or a slow nightly would have
    every reason to make. It is invisible at the moment it happens: the build goes green
    with one fewer row in its own matrix, the amd64 image publishes exactly as before, and
    the failure belongs to the Pi owner who types the documented pull and gets a
    manifest unknown, three months later, with no line in this repository saying the arm
    image stopped existing.

    So the architectures the document names have to be the architectures the step names.
    """

    made = _the_platforms_the_build_makes()
    assert len(made) >= 1, f"the publish step's platforms are not shaped as read: {made}"
    how = (ROOT / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    hit = re.search(r"`\.github/workflows/image\.yml` builds ([a-z0-9/,` and]+?) when you push",
                    " ".join(how.split()))
    assert hit, "the image section no longer names the architectures where this test reads them"
    promised = {part.strip().strip("`")
                for part in re.split(r",|\band\b", hit.group(1)) if part.strip()}
    assert promised, "the image section names no architecture at all"
    assert promised == made, (
        f"the document promises {' and '.join(sorted(promised))} while the build makes "
        f"{' and '.join(sorted(made))}: whoever pulls for the missing one gets a manifest "
        "unknown with a green build beside it")


def test_the_architecture_guard_follows_a_platform_the_build_dropped():
    """An arm64 image cut, with the sentence rewritten in the same edit, says something
    different rather than something stale."""

    def current(made, sentence):
        hit = re.search(r"builds ([a-z0-9/,` and]+?) when you push", " ".join(sentence.split()))
        if not hit:
            return False
        promised = {part.strip().strip("`")
                    for part in re.split(r",|\band\b", hit.group(1)) if part.strip()}
        return bool(made) and promised == made

    both = "builds `linux/amd64` and `linux/arm64` when you push a tag"
    assert current({"linux/amd64", "linux/arm" + "64"}, both) is True, (
        "the sentence as written today was refused")
    one = {"linux/amd64"}
    assert current(one, both) is False, (
        "an architecture the build no longer makes still reads as promised")
    rewritten = "builds `linux/amd64` when you push a tag"
    assert current(one, rewritten) is True, (
        "a sentence rewritten with the build has to read as fine")


def _step_signs_in_to_a_registry(step):
    """Whether a workflow step is the registry sign-in, action or shell alike."""

    words = (str(step.get("name", "")) + " " + str(step.get("uses", ""))
             + " " + str(step.get("run", ""))).lower()
    return "login" in words or "sign in" in words


def _the_step_that_tries_to_refuse_a_version_mismatch(steps):
    """The one step in the build that reads pyproject.toml, if there is one."""

    reads = [i for i, step in enumerate(steps) if "pyproject.toml" in step.get("run", "")]
    return reads


def test_the_build_refuses_a_tag_and_a_version_that_disagree():
    """docs/HOW-IT-WORKS.md:1195 tells the reader the workflow refuses; one shell step
    decides whether it does.

    The sentence is "`latest` is published too, and the workflow refuses to build if the
    tag and the version in `pyproject.toml` disagree." The mechanism is `image.yml:72-81`:
    the tag is stripped of its `v`, `grep -m1 '^version = ' pyproject.toml` reads what the
    commit thinks it is, and a mismatch ends the run. Nothing in this suite had checked
    that the mechanism is still there, still reaches pyproject.toml in the form that file
    actually writes, and still sits where refusing can stop a publish.

    Both ways this rots quietly. Soften the step - drop the exit, or let it only print -
    and a release built from a commit whose version line was never bumped publishes an
    image tagged one number ahead of its own code, under `latest`, which is what everybody
    who pulls without naming a version gets. Reformat the version line in pyproject.toml
    and the grep finds nothing, so every release build refuses with an empty string while
    the documents go on saying a release is what a `v*` push produces.

    So: the step exists, its grep pattern is a pattern the real pyproject.toml answers to
    exactly once, it exits nonzero rather than reporting, and it runs before anything
    signs in to the registry.
    """

    text = (ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["build"]["steps"]
    reads = _the_step_that_tries_to_refuse_a_version_mismatch(steps)
    assert len(reads) == 1, (
        f"{len(reads)} steps read pyproject.toml, where the documents promise one that "
        "settles the version")
    step = steps[reads[0]]
    body = step["run"]
    assert "exit 1" in body, (
        "the version check only mentions the mismatch: a release whose tag and version "
        "disagree still publishes, under latest, one number ahead of its own code")

    pattern = re.search(r"grep -m1 '([^']+)' pyproject\.toml", body)
    assert pattern, (
        "the version is no longer read out of pyproject.toml in a form this can check")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines()
    matched = [line for line in pyproject if re.match(pattern.group(1), line)]
    assert len(matched) == 1, (
        f"the build's grep for {pattern.group(1)!r} answers {len(matched)} lines in "
        "pyproject.toml: an empty answer makes every release build refuse with a blank "
        "version, and the documents still say a v* push publishes one")
    quoted = matched[0].split('"')
    assert len(quoted) >= 3 and re.fullmatch(r"\d+\.\d+\.\d+", quoted[1]), (
        f"the line the build reads is {matched[0]!r}, and `cut -d'\"' -f2` on it hands the "
        "comparison something that is not a version")

    login_at = [i for i, step in enumerate(steps) if _step_signs_in_to_a_registry(step)]
    assert login_at, "the build no longer signs in to a registry, so nothing publishes anyway"
    assert reads[0] < login_at[0], (
        "the version check runs after the registry sign-in, so a refused build has already "
        "been offered to the registry")


def test_the_refusal_guard_follows_a_version_line_rewritten_in_both_files():
    """A version line reformatted, with the build's grep moved in the same edit, is a
    change of style rather than a release that silently stops happening."""

    def current(run_body, pyproject_lines):
        if "exit 1" not in run_body:
            return False
        pattern = re.search(r"grep -m1 '([^']+)' pyproject\.toml", run_body)
        if not pattern:
            return False
        matched = [line for line in pyproject_lines if re.match(pattern.group(1), line)]
        if len(matched) != 1:
            return False
        quoted = matched[0].split('"')
        return bool(len(quoted) >= 3 and re.fullmatch(r"\d+\.\d+\.\d+", quoted[1]))

    body = "want=\"$(grep -m1 '^version = ' pyproject.toml | cut -d'\"' -f2)\"; exit 1"
    spaced = ['[project]', 'version = "0.2.0"', '']
    assert current(body, spaced) is True, "the arrangement the build ships today was refused"
    assert current(body.replace("exit 1", "echo looked"), spaced) is False, (
        "a check that only reports a mismatch reads as a refusal")
    squashed = ['[project]', 'version="0.2.0"', '']
    assert current(body, squashed) is False, (
        "a version line the build can no longer read still looks like a release")
    moved = body.replace("'^version = '", "'^version='")
    assert current(moved, squashed) is True, (
        "a grep moved along with the reformatted line has to read as fine")


def _the_version_the_package_claims():
    """The version `pyproject.toml` states, which is also what the image build compares a
    release tag against."""

    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    stated = re.findall(r'(?m)^version = "([^"]+)"', text)
    assert len(stated) == 1, f"pyproject.toml states the version {len(stated)} times"
    return stated[0]


def _the_tags_the_documents_tell_a_person_to_pull():
    """`[(file, line, tag)]` for every `muezzin:<version>` a live document names."""

    where = ["README.md", "docker-compose.yml", "config/README.md", "docs/HOW-IT-WORKS.md"]
    found = []
    for rel in where:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            found.extend((rel, number, tag)
                         for tag in re.findall(r"muezzin:(\d+\.\d+\.\d+)", line))
    return found


def test_the_tag_a_person_is_told_to_pull_is_the_version_the_package_ships():
    """Fourteen places tell a reader which image to pull or run: README.md:386, :390, :454,
    :465 and :492, docker-compose.yml:24 and twice on :65, config/README.md:9, and
    docs/HOW-IT-WORKS.md:1108, :1150, :1191, :1194 and :1196. Every one of them spells the
    number out - `muezzin:0.2.0` - and `image.yml:72-81` publishes whatever version
    `pyproject.toml` states under the tag that was pushed.

    The build refuses a tag that disagrees with pyproject.toml, so the published image is
    never wrong about its own version. Nothing joined the documents to that number. Bumping
    the version for a release - the edit the refusal exists to catch on the CI side - left
    all fourteen pointing at the previous image, including this repository's own compose
    file: `docker compose up` on a fresh clone pulls a year-old image while the tree beside
    it is the new code, and the pull command in README hands everyone else the same stale
    tag. The suite stayed green, because the only version guard reads pyproject.toml alone.

    So every tag a live document names has to equal the version the package states.
    `docs/UAT-CHECKLIST.md` is deliberately left out of the list: its tag belongs to the
    dated record of what was tested against which build, and it says so at :16."""

    stated = _the_version_the_package_claims()
    named = _the_tags_the_documents_tell_a_person_to_pull()
    assert len(named) >= 10, (
        f"only {len(named)} documents name an image tag, and the README, the compose file "
        "and the long document each told a person which one to pull")
    stale = [(rel, number, tag) for rel, number, tag in named if tag != stated]
    assert not stale, (
        f"pyproject.toml states {stated} while "
        f"{', '.join(f'{rel}:{number} says {tag}' for rel, number, tag in stale)}: whoever "
        "follows that line runs or pulls an image that is not this code, and the compose "
        "file in this repository pulls it beside this tree")


def test_the_pull_tag_guard_follows_a_version_released_in_one_edit():
    """Pairing, not a freeze: the version bumped in pyproject.toml alone reads wrong, the
    same bump carried through every document that names a tag is a release, and it has to
    pass. Built from pieces so this file cannot match its own patterns."""

    def agrees(stated, tags):
        return bool(tags) and all(tag == stated for tag in tags)

    shipped = "0" + ".2.0"
    assert agrees(shipped, [shipped] * 13), "the tag every document names today was refused"
    assert not agrees("0" + ".3.0", [shipped] * 13), (
        "a release bumped the version while the documents still tell a person to pull the "
        "old image")
    released = "0" + ".3.0"
    assert agrees(released, [released] * 13), (
        "the same release carried through every tag is one change, and it has to pass")


def _the_secrets_a_workflow_reaches_for(text):
    """Every `secrets.X` a workflow body mentions, as names."""

    return set(re.findall(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)", text))


def test_the_image_build_signs_in_with_the_token_the_documents_say_it_uses():
    """The workflow header and docs/HOW-IT-WORKS.md:1181 both say no personal token is
    involved; one line decides whether that is still true.

    `image.yml:2-4` opens with "No personal token: the workflow signs in to the registry
    with GITHUB_TOKEN, which is scoped to this run", and the long document repeats it
    almost verbatim. The mechanism is `image.yml:115`, `password: ${{ secrets.GITHUB_TOKEN
    }}`, next to `packages: write` at `:26` - which is what makes the built-in token
    enough in the first place. Nothing in this suite had read either.

    The direction that matters is a debugging session at the registry: a maintainer hits
    one 403 and pastes a `secrets.GHCR_PAT` into the login step. It works, the release
    publishes, and from then on a credential that outlives every run and reaches past
    this repository sits in the repository settings, while two documents keep telling
    the next reader that nothing personal is involved. The other direction is the
    permission line going away: a personal token would still work, so the build stays
    green for whoever has one, while the documented path - push a tag, the run's own
    token publishes it - starts failing at the push with a permission error.

    So the only secret the workflow may reach for is `GITHUB_TOKEN`, and the permissions
    block has to carry `packages: write`.
    """

    text = (ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8")
    reached = _the_secrets_a_workflow_reaches_for(text)
    assert reached == {"GITHUB" + "_TOKEN"}, (
        f"the build reaches for {sorted(reached)} while the header and the document both "
        "say the run's own token is the only credential: a personal access token outlives "
        "the run that uses it")

    doc = yaml.safe_load(text)
    grants = doc.get("permissions") or {}
    assert isinstance(grants, dict) and grants.get("packages") == "write", (
        "nothing grants packages: write, so the token the documents promise is not enough "
        "to publish and the documented release path fails at the push")
    assert grants.get("contents") in ("read", "write"), (
        "the build reads the tree it is building without saying so in permissions")

    logins = [step for step in doc["jobs"]["build"]["steps"]
              if _step_signs_in_to_a_registry(step)]
    assert logins, "the build never signs in, so nothing it builds is ever published"


def test_the_token_guard_follows_a_login_moved_into_a_shell_step():
    """A sign-in rewritten as `docker login`, still with the run's own token and still
    granted packages, is the same arrangement stated differently."""

    def current(workflow_body, grants):
        return (_the_secrets_a_workflow_reaches_for(workflow_body) == {"GITHUB" + "_TOKEN"}
                and grants.get("packages") == "write")

    action = "password: ${{ secrets.GITHUB" + "_TOKEN }}"
    today = {"contents": "read", "packages": "write"}
    assert current(action, today) is True, "the arrangement the build ships today was refused"
    pat = action.replace("GITHUB" + "_TOKEN", "GHCR_PAT")
    assert current(pat, today) is False, (
        "a personal token in the login step reads as the run's own token")
    shell = "docker login -u actor -p ${{ secrets.GITHUB" + "_TOKEN }}"
    assert current(shell, today) is True, (
        "the same token handed over in a shell step has to read as fine")
    assert current(action, {"contents": "read"}) is False, (
        "the token without the grant that makes it enough reads as enough")


def _the_command_a_commented_service_would_run(text):
    """The argv of the commented-out `command:` in docker-compose.yml, if it is there.

    The bridge variant is a block of commented YAML, so `yaml.safe_load` never sees it;
    its continuation lines are joined and read as the JSON flow sequence they are.
    """

    lines = text.splitlines()
    start = [i for i, line in enumerate(lines) if line.strip().startswith("#")
             and "command:" in line]
    assert len(start) == 1, (
        f"{len(start)} commented command lines in the compose file, where the locked "
        "variant is supposed to be exactly one ready-to-uncomment shape")
    gathered = lines[start[0]].strip().lstrip("#").strip()
    i = start[0]
    while not gathered.endswith("]"):
        i += 1
        assert i < len(lines) and lines[i].strip().startswith("#"), (
            "the commented command stops mid-argument, so nobody can uncomment a whole thing")
        gathered += " " + lines[i].strip().lstrip("#").strip()
    return json.loads(gathered[len("command:"):].strip())


def _a_flag_the_program_lists(flag, help_text):
    """Whether a `--flag` appears in help output as itself, not as a prefix of another.

    `--allow-host` is a substring of `--allow-hosts`, so a plain containment test lets a
    renamed flag pass on both sides at once. The end of the token is matched against what
    argparse can put after it: nothing, a space, or the `=` of a value.
    """

    return re.search(re.escape(flag) + r"(?![A-Za-z0-9_-])", help_text) is not None


def test_the_commented_compose_shape_names_arguments_the_program_takes():
    """docker-compose.yml:70-71 hands over a commented service whose whole point is that
    somebody uncomments it; nothing had checked its argv against the program.

    The shape is `command: ["web", "-c", "/app/config/muezzin.yaml", "--port", "8020",
    "--read-only", "--allow-host", "192.168.0.5"]`, and the comment above it spends two
    paragraphs on why `--allow-host` is there: behind a published port the browser's Host
    header names the machine, which is not an address the container knows it has, so the
    rebinding guard answers 403. That prose makes the line look reviewed.

    Rename or drop one of those flags and the file is still valid YAML, the commented
    block is still invisible to every YAML parse in this suite, and the only person who
    finds out is the one who uncomments it: the container exits at once with
    `unrecognized arguments`, next to a comment that just explained at length why the
    flag matters. A subcommand that stops existing fails the same way, quietly, for
    whoever wants a read-only panel on an untrusted network.

    So the argv is read out of the comment, and the program's own `--help` for that
    subcommand has to know every flag it names.
    """

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    argv = _the_command_a_commented_service_would_run(compose)
    assert argv and argv[0] not in ("", "-"), (
        "the commented service carries no command to run")
    sub = argv[0]
    flags = [token for token in argv if token.startswith("--")]
    assert flags, "the commented shape has no flag to pair, so this check is vacuous"

    listing = subprocess.run([sys.executable, "-m", "muezzin", "--help"], capture_output=True,
                             text=True, cwd=ROOT, check=False).stdout
    assert sub in listing, (
        f"`muezzin {sub}` is not a subcommand the program lists, so the commented shape "
        "starts a container that exits at once")
    help_text = subprocess.run([sys.executable, "-m", "muezzin", sub, "--help"],
                               capture_output=True, text=True, cwd=ROOT, check=False).stdout
    unknown = [flag for flag in flags if not _a_flag_the_program_lists(flag, help_text)]
    assert not unknown, (
        f"the commented compose shape passes {unknown} to `muezzin {sub}`, which does not "
        "list them: uncommenting it exits with unrecognized arguments while the comment "
        "above still explains why the flag matters")


def _the_ports_the_commented_service_publishes(text):
    """`[(host, container)]` for every mapping in the commented-out bridge service.

    The block is commented YAML, so this strips the leading `#` from its lines and reads the
    `- "host:container"` entries the way compose would.
    """

    commented = [line.strip().lstrip("#").strip() for line in text.splitlines()
                 if line.strip().startswith("#")]
    return [(int(host), int(container))
            for host, container in
            re.findall(r'^-\s*"([\d.\[\]]+):(\d+)"$', "\n".join(commented), re.MULTILINE)]


def test_the_compose_port_published_to_the_lan_is_the_one_that_service_listens_on():
    """`docker-compose.yml:67` publishes `"8080:8020"` and :70-71 runs that same service with
    `--port 8020`; the comment at :53 explains that the left half is what a phone dials.
    Measured, both halves say 8020 today.

    The documents' compose examples are already paired this way - the container half of a
    published mapping has to be a port that example's own command names - but that guard reads
    README.md and docs/HOW-IT-WORKS.md, and this file is the one people uncomment. Nothing
    joined its mapping to its command. Move the page port in the uncommented command and the
    published mapping keeps forwarding to the old one: the container answers, `docker compose
    up` reports no problem, and the phone on the LAN gets a connection refused while the
    comment above still explains at length why the remapping is free.

    So the container half of each mapping in the commented service has to be the port that
    service's own command puts the page on. The host half is left alone on purpose: it is
    whatever free port the reader's own machine has, which is the whole point of the shape.
    """

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    mapping = _the_ports_the_commented_service_publishes(compose)
    assert mapping, "the commented bridge service publishes no port, so nothing dials it"

    argv = _the_command_a_commented_service_would_run(compose)
    named = re.findall(r"--port(?:=|\s+)(\d+)", " ".join(argv))
    assert named, f"the commented command {argv} names no page port at all"
    page = int(named[0])
    assert len(mapping) == 1, (
        f"{len(mapping)} mappings in one commented service: two published ports is two "
        "answers to what a phone dials")
    host, container = mapping[0]
    assert container == page, (
        f"the commented service publishes {host}:{container} but runs `--port {page}`: the "
        "port forwarded is one nothing inside the container answers on")


def test_the_published_port_guard_moves_with_the_uncommented_service():
    """Pairing, not a frozen 8020: the command moved alone reads wrong, and the same move
    carried into the published mapping is one edit that has to pass. Built from pieces so
    this file cannot match its own patterns."""

    def forwards(argv, mapping):
        named = re.findall(r"--port(?:=|\s+)(\d+)", " ".join(argv))
        return bool(named) and all(int(container) == int(named[0])
                                   for _, container in mapping)

    shape = (["web", "--port", "80" + "20"], [("80" + "80", "80" + "20")])
    assert forwards(*shape), "the commented service as shipped was refused"
    assert not forwards(["web", "--port", "81" + "23"], shape[1]), (
        "the command moved to a new page port while the published mapping still forwards "
        "the old one")
    moved = (["web", "--port", "81" + "23"], [("80" + "80", "81" + "23")])
    assert forwards(*moved), (
        "the same move carried through the mapping is one change, and it has to pass")


def _the_command_the_entrypoint_runs(script):
    """The argv of the `muezzin init` line docker-entrypoint.sh runs on a fresh volume."""

    line = re.findall(r"(?m)^\s*(?:if\s+!)?\s*muezzin\s+init\s+(.+?);?\s*(?:then\s*)?$", script)
    assert len(line) == 1, (
        f"{len(line)} `muezzin init` lines in the entrypoint, where writing the starter "
        "once is supposed to be exactly one command")
    return ["init"] + shlex.split(line[0])


def _the_help_the_program_gives(*args):
    """What `python -m muezzin <args> --help` prints, straight from this checkout."""

    listing = subprocess.run([sys.executable, "-m", "muezzin", *args, "--help"],
                             capture_output=True, text=True, cwd=ROOT, check=False)
    assert listing.returncode == 0, (
        f"`muezzin {' '.join(args)} --help` failed, so nothing downstream can be checked")
    return listing.stdout


def _arguments_the_program_takes(argv, help_text):
    """Flags in an argv that the subcommand's own help output does not list."""

    return [token for token in argv[1:] if token.startswith("--")
            and not _a_flag_the_program_lists(token, help_text)]


def test_the_compose_argv_guard_follows_a_flag_the_program_renamed():
    """A flag renamed in the program and in the commented shape together is a rename,
    not a broken recipe."""

    def current(argv, help_text):
        flags = [token for token in argv if token.startswith("--")]
        return bool(flags) and all(_a_flag_the_program_lists(f, help_text) for f in flags)

    argv = ["web", "-c", "x.yaml", "--port", "8020", "--read-only", "--allow-host", "h"]
    help_today = "usage: muezzin web [-h] --port PORT --read-only --allow-host HOST"
    assert current(argv, help_today) is True, (
        "the shape the compose file ships today was refused")
    help_renamed = help_today.replace("--allow-host", "--host-allowed")
    assert current(argv, help_renamed) is False, (
        "a flag the program no longer takes still reads as runnable")
    assert current([a.replace("--allow-host", "--host-allowed") for a in argv],
                   help_renamed) is True, (
        "the same rename carried through both files has to read as fine")


def test_the_entrypoint_guard_follows_a_flag_the_program_renamed():
    """The entrypoint is paired to what `init` takes, not to one spelling of it: a flag
    renamed in the program and in the script together still starts a container."""

    script_today = '    if ! muezzin init -c "$CONFIG" --media-dir /app/media; then\n'
    help_today = "usage: muezzin init [-h] -c FILE --media-dir DIR"
    argv = _the_command_the_entrypoint_runs(script_today)
    assert argv == ["init", "-c", "$CONFIG", "--media-dir", "/app/media"], argv
    assert _arguments_the_program_takes(argv, help_today) == [], (
        "the command the entrypoint runs today was refused")

    help_renamed = help_today.replace("--media-dir", "--media-folder")
    assert _arguments_the_program_takes(argv, help_renamed) == ["--media-dir"], (
        "the script still names a flag the program no longer takes, and a fresh container "
        "exits before it writes anything")

    renamed = script_today.replace("--media-dir", "--media-folder")
    assert _arguments_the_program_takes(_the_command_the_entrypoint_runs(renamed),
                                        help_renamed) == [], (
        "the same rename carried through both files has to read as fine")


def _a_check_command(line: str) -> str | None:
    """One shell line reduced to the command that decides it.

    `python -m pytest -v --durations=15` in the workflow and `pytest -q` in a
    document are the same check, so both reduce to `pytest`; the flags are what
    differs and the target is what has to match.
    """

    line = line.strip()
    if "#" in line:
        line = line.split("#", 1)[0].strip()
    if not line or "pip install" in line:
        return None
    tokens = line.split()
    if tokens[0] in ("python", "python3"):
        tokens = tokens[1:]
        if tokens[:1] == ["-m"]:
            tokens = tokens[1:]
    kept = []
    for token in tokens:
        if token.startswith("-") or token == "#":
            break
        kept.append(token)
    return " ".join(kept) or None


def _the_check_commands_ci_runs() -> list[str]:
    """Every command the test workflow runs to check something, reduced that way."""

    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load(workflow)
    commands = []
    for job in doc["jobs"].values():
        for step in job["steps"]:
            for line in (step.get("run") or "").splitlines():
                made = _a_check_command(line)
                if made:
                    commands.append(made)
    return commands


def _the_commands_a_heading_tells_you_to_run(rel: str, heading: str) -> set[str]:
    """The commands inside the fenced blocks under one heading of a document."""

    lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
    start = [i for i, line in enumerate(lines) if line.strip() == heading]
    assert len(start) == 1, f"{rel} spells {heading!r} on {len(start)} lines, not one"
    commands = set()
    inside = False
    for line in lines[start[0] + 1:]:
        if line.startswith("## "):
            break
        if line.strip().startswith("```"):
            inside = not inside
            continue
        if inside:
            made = _a_check_command(line)
            if made:
                commands.add(made)
    return commands


def test_every_check_the_workflow_runs_is_one_the_documents_tell_you_to_run():
    """README.md:726 and docs/HOW-IT-WORKS.md:1249 are the "am I green?" list a
    contributor works from; `.github/workflows/ci.yml` is what answers.

    The workflow checks six commands. The documents name two of them: `pytest` and
    `python tests/crosscheck.py`. Missing are `python -m ruff check`, which the lint
    job fails a push on even though `.[dev]` installs ruff and `[tool.ruff]` in
    pyproject.toml is the rule set being enforced, and the three `muezzin` lines
    that prove `config/example.yaml` still loads - a check with its own step name
    in the workflow ("the shipped example profile really loads") and no line
    anywhere telling a person it exists or how to run it locally.

    So a contributor who runs what the documents list, sees it pass, and pushes
    learns about the other half from a red check they had no way to run first. And
    the pairing runs the other way: a document that tells you to run a check CI no
    longer runs promises a verdict nothing produces.
    """

    run_by_ci = _the_check_commands_ci_runs()
    assert len(run_by_ci) >= 4, f"the workflow's run steps are not shaped as read: {run_by_ci}"
    told = _the_commands_a_heading_tells_you_to_run("README.md", "## Development") | \
        _the_commands_a_heading_tells_you_to_run("docs/HOW-IT-WORKS.md",
                                                 "## How the engine is checked")
    assert told, "neither development section lists a command to run"
    unspoken = sorted({command for command in run_by_ci if command not in told})
    not_run = sorted(command for command in told if command not in set(run_by_ci))
    assert not unspoken, (
        f"ci.yml checks {' and '.join(unspoken)}, which no document tells anyone to run: "
        "the failure a contributor meets on the runner is one they were never given the "
        "command to meet at home")
    assert not not_run, (
        f"the documents tell you to run {' and '.join(not_run)}, which no CI step runs: "
        "a check a person is told decides something no longer decides anything")


def test_the_ci_check_guard_follows_a_script_the_project_renamed():
    """The list is paired to the workflow, not frozen at today's two spellings: a
    renamed script, or a check dropped from both files in one edit, reads as fine."""

    def verdict(run_by_ci, told):
        unspoken = {command for command in run_by_ci if command not in told}
        not_run = {command for command in told if command not in set(run_by_ci)}
        return sorted(unspoken), sorted(not_run)

    today = ["pytest", "tests/crosscheck.py", "ruff check", "muezzin methods"]
    documented = {"pytest", "tests/crosscheck.py", "ruff check", "muezzin methods"}
    assert verdict(today, documented) == ([], []), "the list as the files have it was refused"

    renamed = [command.replace("tests/crosscheck.py", "tests/oracle.py")
               for command in today]
    assert verdict(renamed, documented) == (["tests/oracle.py"], ["tests/crosscheck.py"]), (
        "a script renamed in the workflow while the documents still name the old path "
        "still reads as runnable")
    moved = {command.replace("tests/crosscheck.py", "tests/oracle.py")
             for command in documented}
    assert verdict(renamed, moved) == ([], []), (
        "the same rename carried through both files has to read as fine")

    dropped = [command for command in today if command != "ruff check"]
    assert verdict(dropped, documented) == ([], ["ruff check"]), (
        "a check removed from the workflow while the documents still promise it reads "
        "as checked")
    assert verdict(dropped, documented - {"ruff check"}) == ([], []), (
        "the same check taken out of both files in one edit has to read as fine")


def _the_lint_line_the_workflow_runs(workflow: str) -> str:
    """The one run step that invokes ruff, spelled exactly as the workflow spells it."""

    doc = yaml.safe_load(workflow)
    lines = []
    for job in doc["jobs"].values():
        for step in job["steps"]:
            for line in (step.get("run") or "").splitlines():
                if _a_check_command(line) == "ruff check":
                    lines.append(line.strip())
    assert len(lines) == 1, f"the workflow's lint step is not shaped as read: {lines}"
    return lines[0]


def test_the_lint_rule_set_is_the_whole_promise_because_the_job_passes_no_flags():
    """pyproject.toml:63-65 makes the claim in its own comment: "The CI lint job passes no
    flags, so this file is the whole promise and a contributor running ruff locally is held
    to exactly the same thing." ci.yml:35 is the line it is about - `run: python -m ruff
    check`, bare.

    The comment is the only reason to trust `[tool.ruff]` as the full rule set: it says the
    select list at :85 and the deliberate no-E501 below it are what the red check is
    actually enforcing. Add a `--select`, `--ignore` or `--config` to the step and the file
    stops being the promise: a contributor runs `python -m ruff check` at home, sees clean,
    and the runner turns red on findings their own command was never asked about - or, the
    other way, a rule dropped from the file is still enforced on the runner and nobody can
    see why. Nothing read the step back against the sentence, so that drift was a passing
    test. The claim and the line are checked against each other rather than frozen: a
    workflow that gains a flag and a comment that says so read as one change."""

    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    rules = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    line = _the_lint_line_the_workflow_runs(ci)
    claimed = bool(re.search(r"The CI lint job passes no flags", rules))
    bare = line == "python -m ruff check"
    assert claimed == bare, (
        f"pyproject.toml {'says' if claimed else 'no longer says'} the CI lint job passes no "
        f"flags, and ci.yml runs {line!r}"
        + (" : the step carries flags the rule file does not know about, so a local run is "
           "not the check the runner makes" if claimed and not bare else
           " : the job runs bare while the rule file no longer claims it does, so nothing "
           "says the select list is the whole promise"))


def test_the_lint_flags_guard_follows_a_flag_added_to_the_job():
    """Pairing, not a ban on flags: a step that carries one, with the sentence in the rule
    file changed to say so, reads as one change. Built from pieces so this file cannot match
    its own patterns."""

    def says_no_flags(claim: bool, line: str) -> bool:
        return claim == (line == "python -m ruff " + "check")

    bare = "python -m ruff " + "check"
    assert says_no_flags(True, bare), "the pair as the two files have it was refused"
    assert not says_no_flags(True, bare + " --select E4,F"), (
        "a step given a flag while the rule file still promises none read as agreeing")
    assert says_no_flags(False, bare + " --select E4,F"), (
        "the same flag, with the sentence carried along, has to read as one change")


def _the_folders_the_shipped_profile_names(text: str) -> list[str]:
    """The folders `config/example.yaml` points the program at, as spelled there."""

    found = re.findall(r'(?m)^(media_dir|out_dir):\s*(\S+)\s*$', text)
    assert len(found) == 2, (
        f"the shipped example names {len(found)} of the two folders this test reads "
        "(media_dir, out_dir), so the pairing has stopped being readable")
    return [folder for _, folder in found]


def test_the_shipped_example_names_folders_the_container_mounts():
    """`config/example.yaml` is the profile a container starts from, and it writes its two
    folders as paths inside the image: `media_dir: /app/media`, `out_dir: /app/out`. Those
    are only real because docker-compose.yml mounts something at exactly those names.

    Nothing joined the two files. The compose test here asserts the strings `/app/config`
    and `/app/media` appear among the mounts, which is about the compose file alone; the
    profile's own two lines were never compared to a single mount. Change a mount target in
    compose - to `/srv/media`, or a per-household path - and the image still builds, the
    compose file still parses, and the profile the example ships points at a folder that is
    empty or missing, so the panel lists no audio and a `kind: file` output writes where
    nothing will read it back.

    So the two folder names in the shipped profile have to be mount targets in the compose
    service. A mount renamed in both files at once stays green; one half moved goes red."""

    example = (ROOT / "config" / "example.yaml").read_text(encoding="utf-8")
    named = _the_folders_the_shipped_profile_names(example)
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"]["muezzin"]["volumes"]
    mounts = [str(volume).split(":")[-1] for volume in service]
    assert mounts, "the compose service mounts nothing, so this pairing reads nothing"
    astray = sorted(folder for folder in named if folder not in mounts)
    assert not astray, (
        f"config/example.yaml points the program at {astray}, which docker-compose.yml "
        f"mounts nowhere ({sorted(mounts)}): the folder exists in the profile and not in "
        "the container, so the audio folder is empty and the out folder is not shared")


def test_the_mount_guard_follows_a_path_both_files_move():
    """The pairing is not a ban on `/app/media`. A folder moved in the compose file and in
    the shipped example together reads as fine, which is what makes this a pairing."""

    def verdict(named, mounts):
        return sorted(folder for folder in named if folder not in mounts)

    today = ["/app/media", "/app/out"]
    mounted = ["/app/config", "/app/media", "/app/out"]
    assert verdict(today, mounted) == [], "the example as shipped was refused"
    assert verdict(today, ["/app/config", "/srv/media", "/app/out"]) == ["/app/media"], (
        "a mount target moved in compose alone read as mounted")
    moved = ["/app/config", "/srv/" + "media", "/srv/" + "out"]
    assert verdict(["/srv/media", "/srv/out"], moved) == [], (
        "the same folder moved in the compose file and in the profile together is a move, "
        "and it has to read as fine")


def test_the_uid_the_entrypoint_blames_is_the_uid_the_image_sets():
    """When the starter profile cannot be written, docker-entrypoint.sh prints one line
    that tells a person what to check: "$CONFIG has to sit in a folder this container can
    write; muezzin runs as uid 10001 in this image." That number is the whole diagnostic -
    it is what they compare a volume's ownership against - and the image decides it on a
    different line, in the Dockerfile's `useradd --create-home --uid 10001 azan`.

    Nothing joined them. The tests here read the entrypoint for the init command it runs
    and the two paths it names, and read the Dockerfile for its instructions, and no test
    had ever looked at the uid either file states. Measured on 2026-12-12 both say 10001.
    Change the Dockerfile uid - to dodge a clash on a host that already owns 10001, which
    is the normal reason - and the container still builds and still runs unprivileged, while
    the one sentence a stuck person reads points at a uid that no longer exists in the
    image: they chown the volume for a user that is not there and the write keeps failing.

    So the number the image sets and every number the script tells a person have to be the
    same number. Moving both together stays green; one half moving is what this catches."""

    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    script = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")

    set_in_image = re.findall(r"--uid (\d+)", docker)
    assert len(set_in_image) == 1, (
        f"the Dockerfile names {set_in_image} as the uid it creates; this pairing needs "
        "exactly one account to compare against")
    assert re.findall(r"(?m)^USER (\S+)", docker) == ["azan"], (
        "the Dockerfile no longer drops to the account useradd creates, so the uid in the "
        "entrypoint's sentence describes nobody who runs the daemon")

    told = re.findall(r"uid (\d+)", script)
    assert told, (
        "docker-entrypoint.sh no longer tells a person which uid runs the daemon, which is "
        "the only thing the failed-write message can point at"
    )
    assert set(told) == set(set_in_image), (
        f"docker-entrypoint.sh tells the reader the container runs as uid "
        f"{' '.join(sorted(set(told)))} while the Dockerfile creates uid "
        f"{set_in_image[0]}: the person chowns the volume for a user the image does not have")


def test_the_uid_guard_follows_a_recreated_account():
    """Pairing, not a pinned number: an image rebuilt around a different uid, with the
    sentence in the entrypoint rewritten to match, reads as fine. Built from pieces so this
    file cannot match the patterns it reads."""

    def verdict(set_in_image, told):
        return sorted(set(told) ^ set(set_in_image))

    assert verdict(["100" + "01"], ["100" + "01"]) == [], "the image as shipped was refused"
    assert verdict(["100" + "02"], ["100" + "01"]) == ["10001", "10002"], (
        "a uid changed in the Dockerfile alone still read as told correctly")
    assert verdict(["100" + "02"], ["100" + "02"]) == [], (
        "the same uid changed in the Dockerfile and in the message together is a change, "
        "and it has to read as fine")


def _the_settings_written_in(text: str):
    """A compose document with its comments removed, so only the settings are compared."""
    kept = []
    for line in text.splitlines():
        if re.match(r"^\s*#", line):
            continue
        line = re.sub(r"\s+#.*$", "", line)
        if line.strip():
            kept.append(line.rstrip())
    return yaml.safe_load("\n".join(kept))


def _the_compose_file_and_the_copy_the_document_prints():
    """(what `docker-compose.yml` sets, and what the block under "so you can copy it" sets)."""
    real = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    doc = (ROOT / "docs" / "HOW-IT-WORKS.md").read_text(encoding="utf-8")
    heading = "### The whole compose file, so you can " + "copy it"
    assert heading in doc, "the document no longer prints the compose file it tells people to copy"
    fence = "```" + "yaml"
    block = re.search(r"(?s)\n" + fence + r"\n(.*?)\n```", doc[doc.index(heading):])
    assert block, f"nothing fenced as yaml follows {heading!r}"
    return _the_settings_written_in(real), _the_settings_written_in(block.group(1))


def test_the_compose_file_the_document_prints_is_the_compose_file_that_is_checked_in():
    """`docs/HOW-IT-WORKS.md:1144` is headed "The whole compose file, so you can copy it", and
    the block under it is the file with its prose trimmed off and short notes hung on the ends
    of the lines: `network_mode: host   # required for speaker discovery`.

    Measured on 2026-12-13 the two agree setting for setting - one service, three mounts, host
    networking, the hardened options, the named volume. Nothing pins that. A mount added to
    `docker-compose.yml` for a new folder, or a port mapping swapped for host mode, leaves this
    block teaching the old shape to anyone who copies it out of the document, and the sentence
    around it still claims the block is the whole file. So compare the settings with the
    comments taken out, which is the only difference the document says it has."""

    shipped, printed = _the_compose_file_and_the_copy_the_document_prints()
    assert shipped and printed, f"one side did not parse as YAML: {shipped!r} / {printed!r}"
    assert shipped.get("services"), "docker-compose.yml has no services to compare against"
    wrong = []
    if shipped.get("services") != printed.get("services"):
        wrong.append(f"services: file {shipped.get('services')} vs document {printed.get('services')}")
    if shipped.get("volumes") != printed.get("volumes"):
        wrong.append(f"volumes: file {shipped.get('volumes')} vs document {printed.get('volumes')}")
    assert not wrong, ("the compose block the document tells you to copy is not the file that is "
                       "checked in; " + "; ".join(wrong))


def test_the_copied_compose_guard_follows_a_mount_the_file_added():
    """Pairing, not a frozen compose file: a mount added to the file and not to the printed copy
    reads as out of step, and the same mount copied into the block reads as a change. Built from
    literal pieces so this file never matches its own patterns."""

    def verdict(shipped, printed):
        return [] if shipped == printed else ["out of step"]

    one = {"muezzin": {"volumes": ["./conf" + "ig:/app/config"]}}
    assert verdict(one, one) == [], "the file and its copy as shipped were refused"
    two = {"muezzin": {"volumes": ["./conf" + "ig:/app/config", "./cli" + "ps:/app/clips"]}}
    assert verdict(two, one) == ["out of step"], (
        "a mount added to the file while the printed block kept the old shape read as fine")
    assert verdict(two, two) == [], (
        "the same mount carried into the printed block is a change, and it has to read as fine")

def _the_paths_the_build_copies():
    """Every source the Dockerfile copies, as {path: [lines]}.

    Reuses `_copy_lines`; the last argument of a COPY is the destination inside the
    image, and a leading `--` is a flag such as `--from=stage`."""

    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copied = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip().upper().startswith("COPY "):
            continue
        parts = _copy_lines(line)[0]
        for src in parts[:-1] if len(parts) > 1 else parts:
            if src.startswith("--"):
                continue
            copied.setdefault(src, []).append(number)
    return copied


def _the_entries_the_docker_ignore_carries():
    """The .dockerignore lines that say something, as {entry: [lines]} - comments and
    blanks dropped, patterns kept."""

    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    return {line.strip(): [number] for number, line in enumerate(ignore.splitlines(), 1)
            if line.strip() and not line.strip().startswith("#")}


def _a_docker_ignore_entry_reaches(entry, path):
    """Whether one .dockerignore entry would keep `path` out of the build context.

    A trailing slash makes it a folder, matched at the top of the context and at any
    depth; a pattern with a wildcard is matched against the path and against its last
    segment, which is how `*.yaml` covers `config/example.yaml`'s kind; anything else
    names one path, or the folder under it."""


    if "*" in entry:
        return fnmatch(path, entry) or fnmatch(path.split("/")[-1], entry)
    name = entry.rstrip("/")
    if entry.endswith("/"):
        return path == name or path.startswith(name + "/") or f"/{name}/" in f"/{path}"
    return path == name or path.startswith(name + "/")


def test_the_paths_the_build_copies_survive_the_docker_ignore():
    """The Dockerfile says what the image needs; .dockerignore says what the build may
    not see. They are read by one program in the order it drops things first, and
    nothing in this repository reads them together.

    Add `src/` to .dockerignore - a perfectly reasonable looking line beside `tests/` -
    and `COPY src ./src` finds an empty context: the build either fails on a missing
    path or, for a folder COPY, succeeds while shipping an image with no muezzin code
    in it. The image workflow builds that image, so the mistake surfaces as a container
    that will not start, several steps and one push after the line was added."""

    copied = _the_paths_the_build_copies()
    entries = _the_entries_the_docker_ignore_carries()
    assert len(copied) >= 3, (
        f"the Dockerfile came out copying {sorted(copied)}: this test stopped reading it")
    assert len(entries) >= 10, (
        f"the ignore file came out carrying {len(entries)} entries: this test stopped reading it")

    dropped = sorted(f"{path} (by {entry})" for path in copied
                     for entry in entries if _a_docker_ignore_entry_reaches(entry, path))
    assert not dropped, (
        f"the build copies {dropped}: .dockerignore keeps that path out of the build context, "
        "so the COPY lands on nothing")


def test_the_copied_path_guard_follows_an_ignore_entry_being_added(tmp_path):
    """An ignore line naming a folder the build copies reads wrong; the same line beside a
    folder nobody copies reads fine. Built in a temporary tree so this file cannot match the
    real files' own lines."""

    def dropped(sources, carried):
        return sorted(f"{path} (by {entry})" for path in sources
                      for entry in carried if _a_docker_ignore_entry_reaches(entry, path))

    shipped = (set(_the_paths_the_build_copies()), set(_the_entries_the_docker_ignore_carries()))
    assert not dropped(*shipped), f"today's files already disagree: {dropped(*shipped)}"

    src = "sr" + "c"
    assert dropped({src}, {"tests/", src + "/"}), (
        "an ignore entry was added for a folder the build copies and this has to read as wrong")
    assert not dropped({src}, {"tests/", "docs" + "/"}), (
        "an ignore entry beside a folder nobody copies has to stay fine")
    assert dropped({src + "/muezzin/web" + ".py"}, {"*" + ".py"}), (
        "a wildcard reaching a copied source has to read as wrong")
    assert not dropped({"Dockerfile"}, {"*" + ".yaml"}), (
        "a wildcard that does not reach the source has to stay fine")


def _the_setup_a_container_tester_types() -> list:
    """The commands docs/UAT-CHECKLIST.md tells a Part A tester to type, one entry per
    command, with the backtick continuations PowerShell needs joined back into one line.

    A block fenced powershell is read by none of the bash-fence guards in test_docs, so
    this is the only place these lines get looked at at all."""
    text = (ROOT / "docs" / "UAT-CHECKLIST.md").read_text(encoding="utf-8")
    fence = re.search(r"(?ms)^```powershell[^\n]*\n(.*?)^```", text)
    assert fence, "the UAT checklist no longer shows its setup inside a powershell fence"
    joined = re.sub(r"`\s*\n\s*", " ", fence.group(1))
    return [line.strip() for line in joined.splitlines()
            if line.strip() and not line.startswith("#")]


def test_the_container_the_uat_checklist_starts_is_the_container_this_image_is():
    """Part A of the UAT checklist is a page a person follows with a terminal open on a
    machine that is not this one, and the block that starts the container is the only
    thing in the published documentation that repeats, by hand, what the image publishes
    and mounts. The compose file's mounts and the Dockerfile's EXPOSE are checked against
    the program; this block was checked against nothing. A mount renamed on the container
    side, or a port the image stopped answering on, leaves the tester's Part A run reading
    as a failed speaker row or an unreachable page - a finding written down against a
    release that is actually a typo in a checklist."""
    typed = _the_setup_a_container_tester_types()
    run = [line for line in typed if line.startswith("docker run")]
    assert len(run) == 1, f"the checklist types {len(run)} container starts, expected one"

    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    declared = re.findall(r"(?m)^EXPOSE ((?:\d+ )*\d+)\s*$", docker)
    assert declared, "the image stopped declaring which ports it answers on"
    published = [int(part.split(":")[-1]) for part in re.findall(r"-p\s+(\S+)", run[0])]
    assert published, "the checklist publishes no port, so nothing here was checked"
    inside = sorted(set(published) - {int(p) for p in declared[0].split()})
    assert not inside, (
        f"the checklist publishes {' '.join(map(str, inside))} on the container side, and "
        f"the image answers on {declared[0]}: the page would be dialled at a door the "
        "container does not use")

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    held = set(re.findall(r"(?m)^\s*-\s*\S*?:(/app/\S+)", compose))
    assert held, "the compose file no longer names the paths it mounts inside the image"
    started = set(re.findall(r"-v\s+\"?\S*?:(/app/[^\s\"]+)", run[0]))
    missing = sorted(started - held)
    assert not missing, (
        f"the checklist mounts {' '.join(missing)} inside the container, which is not one "
        f"of {sorted(held)}: the tester's profile or recordings land somewhere the daemon "
        "never reads")

    words = run[0].split()
    at = max(i for i, word in enumerate(words) if "muezzin:" in word)
    sub, rest = words[at + 1], " ".join(words[at + 2:])
    from test_docs import _flags_the_parser_declares
    declared_flags = _flags_the_parser_declares()
    assert sub in declared_flags, (
        f"the checklist starts the image with `{sub}`, which the parser has no block for")
    flags = set(re.findall(r"(?<![\w-])(-{1,2}[a-z][a-z-]*)", rest))
    assert flags, "the start types no flags, so this stopped reading the command"
    stray = sorted(flags - declared_flags[sub])
    assert not stray, (
        f"the checklist types {' and '.join(stray)} with `muezzin {sub}`, which answers to "
        f"{', '.join(sorted(declared_flags[sub]))}: the container the whole of Part A rests "
        "on would exit with a usage error")
    dialled = re.findall(r"--\w+ (\d+)", rest)
    assert dialled, "the checklist no longer names the port it starts the panel on"
    assert all(int(p) in published or int(p) in [int(x) for x in declared[0].split()]
               for p in dialled), (
        f"the checklist starts the panel on {dialled}, inside a container that answers on "
        f"{declared[0]} and publishes {published}")


def test_the_checklist_reader_follows_a_line_that_moved():
    """Nothing about this guard is a fixed list of numbers: the port, the mount and the
    flag it checks today are what the checklist happens to type today. Built from pieces
    so this file cannot match its own patterns."""
    one = ("docker run -d --name muezzin-uat -p 127.0.0.1:8080:80" + "20 `\n"
           "  -v \"${PWD}\\config:/app" + "/config\" `\n"
           "  ghcr.io/124c41pl/muezzin:0.2.0 `\n"
           "  daemon -c /app/config/muezzin.yaml --web 80" + "20\n")
    joined = re.sub(r"`\s*\n\s*", " ", one).strip()
    assert joined.count("\n") == 0, "a PowerShell continuation survived the join"
    assert [int(p.split(":")[-1]) for p in re.findall(r"-p\s+(\S+)", joined)] == [8020]
    assert re.findall(r"-v\s+\"?\S*?:(/app/[^\s\"]+)", joined) == ["/app/config"]
    words = joined.split()
    sub = words[max(i for i, word in enumerate(words) if "muezzin:" in word) + 1]
    assert sub == "daemon"

    moved = joined.replace("-p 127.0.0.1:8080:80" + "20", "-p 127.0.0.1:8080:80" + "21")
    assert [int(p.split(":")[-1]) for p in re.findall(r"-p\s+(\S+)", moved)] == [8021], \
        "a port moved on the container side and the reader still saw the old one"
    renamed = joined.replace("/app" + "/config", "/app" + "/profiles")
    assert re.findall(r"-v\s+\"?\S*?:(/app/[^\s\"]+)", renamed) == ["/app/profiles"], \
        "a mount path renamed inside the image and the reader still saw the old one"
    gone = joined.replace("--web 80" + "20", "")
    assert not re.findall(r"--\w+ (\d+)", gone.split("muezzin:0.2.0")[1]), \
        "the port the panel starts on vanished from the line unnoticed"

