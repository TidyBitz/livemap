"""The watchdog and the network budget: the two guards every command runs under."""
import urllib.error
import urllib.request

import pytest

from livemap_helper import cli


def test_net_budget_refuses_past_the_deadline(monkeypatch):
    calls = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: calls.append(a) or "ok")
    clock = [1000.0]
    monkeypatch.setattr(cli.time if hasattr(cli, "time") else __import__("time"), "monotonic", lambda: clock[0])
    assert cli.arm_net_budget("feed", {"feed": 45}) == 1045.0
    assert urllib.request.urlopen("https://x") == "ok"             # inside the budget: the real call
    clock[0] = 1046.0
    with pytest.raises(urllib.error.URLError, match="budget is spent"):
        urllib.request.urlopen("https://x")
    assert len(calls) == 1


def test_commands_without_a_budget_are_untouched(monkeypatch):
    real = urllib.request.urlopen
    assert cli.arm_net_budget("setup", {"feed": 45}) is None
    assert urllib.request.urlopen is real


def test_net_budget_can_be_extended_for_the_pictures(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: "ok")
    clock = [1000.0]
    monkeypatch.setattr(cli.time if hasattr(cli, "time") else __import__("time"), "monotonic", lambda: clock[0])
    cli.arm_net_budget("feed", {"feed": 45})
    clock[0] = 1050.0                                                # the sources took everything
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen("https://x")
    assert cli.extend_net_budget(10) == 1060.0                       # ten seconds from now, not from the spent deadline
    assert urllib.request.urlopen("https://x") == "ok"
    clock[0] = 1061.0
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen("https://x")
    cli._BUDGET.clear()
    assert cli.extend_net_budget(10) is None                         # nothing armed: nothing to extend
