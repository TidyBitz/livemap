"""Every helper command has a deadline: a daemon thread ends the process with a JSON error on stdout when it is
up, so a stuck run never outlives its poll. Long commands get long deadlines."""
import subprocess
import sys

from conftest import HELPER_DIR

from livemap_helper import cli


def test_every_command_has_a_limit_and_the_slow_ones_a_long_one():
    assert cli.WATCHDOG_DEFAULT == 120
    for cmd in ("setup", "fetch-maps", "fetch-borders", "fetch-infrastructure"):
        assert cli.WATCHDOG[cmd] >= 1800, cmd
    assert cli.WATCHDOG["status"] == 120                      # status has its own 15 s per-check deadline on top


def test_the_watchdog_ends_a_stuck_process():
    code = ("import sys, time; sys.path.insert(0, %r); from livemap_helper import cli; "
            "cli.arm_watchdog('x', {'x': 1}); time.sleep(5); print('still here')" % str(HELPER_DIR))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
    assert r.returncode == 3 and '"error"' in r.stdout and "still here" not in r.stdout
    assert "watchdog" in r.stderr
