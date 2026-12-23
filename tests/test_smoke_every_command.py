"""Every helper command the parser knows, run as a separate process the way the wallpaper runs it, offline, against
an empty data folder: each must print one JSON object and exit 0, or exit with a one-line message, and never a
traceback. This is the sweep for "did the big rewrite break something nobody looked at": a wrong argument count,
a bad import, a name that moved, anywhere in any command.

Network is refused at the socket, so every fetch fails the way it does on a train - that path must be clean too."""
import json
import os
import subprocess
import sys

import pytest

from conftest import HELPER_DIR

from livemap_helper import cli

EXTRA = {                                                   # the arguments a command needs to run at all
    "where": ["example.org"], "live-url": ["https://www.youtube.com/watch?v=abcdefghijk"], "where-city": ["Seattle"],
    "styles": ["list"], "fetch-frame": ["--north", "60", "--south", "10", "--west", "-25", "--east", "65", "--width", "280"],
    "frame": ["--north", "60", "--south", "10", "--west", "-25", "--east", "65", "--width", "280"],
    "zone-tint": ["--zone", "America/Los_Angeles"],
}
SKIP = {"forget"}                                           # deletes files on purpose; exercised by its own test
COMMANDS = sorted(c for c in cli.build_parser()._subparsers._group_actions[0].choices if c not in SKIP)

SITECUSTOMIZE = """
import socket
def _refused(*a, **k): raise OSError("no network in tests")
socket.socket.connect = _refused
socket.create_connection = _refused
socket.getaddrinfo = _refused
"""


@pytest.fixture(scope="module")
def offline_env(tmp_path_factory):
    d = tmp_path_factory.mktemp("smoke")
    (d / "sitecustomize.py").write_text(SITECUSTOMIZE)
    env = dict(os.environ, XDG_DATA_HOME=str(d / "data"), PYTHONPATH=str(d), LIVEMAP_DEBUG="")
    env.pop("LIVEMAP_ALERTS_TOKEN", None)
    return env


@pytest.mark.parametrize("command", COMMANDS)
def test_command_runs_offline_and_answers_json(command, offline_env):
    argv = [sys.executable, str(HELPER_DIR / "livemap-helper.py"), command] + EXTRA.get(command, [])
    r = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=offline_env)
    assert "Traceback" not in r.stderr, "%s: traceback\n%s" % (command, r.stderr[-1500:])
    assert "TypeError" not in r.stdout and "NameError" not in r.stdout and "AttributeError" not in r.stdout, (command, r.stdout[:300])
    if r.returncode == 0:
        out = r.stdout.strip()
        assert out, "%s printed nothing" % command
        parsed = json.loads(out.splitlines()[-1]) if "\n" in out and not out.startswith("{") else json.loads(out)
        assert isinstance(parsed, (dict, list)), command
    else:
        # a deliberate exit: one short message, no traceback (sys.exit("...") prints to stderr)
        assert r.returncode in (1, 2), (command, r.returncode, r.stderr[-300:])
        assert r.stderr.strip(), (command, "exit %d with no message" % r.returncode)
