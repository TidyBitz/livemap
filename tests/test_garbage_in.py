"""Every layer command on what a source can actually send on a bad day: an empty body, a page of HTML, truncated
JSON, a null. The contract is at the command: it must still print one JSON object for the layer - with the problem
in it - never die with a traceback, which would leave the layer with "the helper did not answer properly"."""
import types

import pytest

from livemap_helper import alerts, fires, floods, maritime, quakes, space, storms, tsunami, volcanoes

BAD = ["", "<html><body><h1>503 Service Unavailable</h1></body></html>", '{"features": [{"properties": ', "null", "[]", "\x00\x01garbage"]


def _args(**kw):
    base = dict(table=False, all=False, stale=24, each=False, max_age=0, sources=31, keep=0, days=30, feed="4.5_day", token="", regions=False, ahead=100)
    base.update(kw)
    return types.SimpleNamespace(**base)


COMMANDS = [
    ("storms", storms.cmd_storms), ("floods", floods.cmd_floods), ("nws floods", floods.cmd_nws_floods), ("fires", fires.cmd_fires),
    ("incidents", lambda a: fires.cmd_incidents(_args(sources="nifc,cwfis,effis", min_ha=0, table=False))), ("tsunami", tsunami.cmd_tsunami), ("maritime", maritime.cmd_maritime),
    ("volcanoes", volcanoes.cmd_volcanoes), ("quakes", quakes.cmd_quakes), ("sats", space.cmd_sats), ("launches", space.cmd_launches),
    ("air alerts", alerts.cmd_air_alerts),
]


@pytest.mark.parametrize("body", BAD)
@pytest.mark.parametrize("name,cmd", COMMANDS, ids=[c[0] for c in COMMANDS])
def test_a_layer_command_survives_garbage(no_network, monkeypatch, capsys, name, cmd, body):
    no_network("http", body)                                   # every host answers 200 with the garbage
    import sys
    from livemap_helper import common
    outputs = []
    monkeypatch.setattr(common, "emit", lambda obj, _o=outputs: _o.append(obj))      # the ones that import it at call time
    for mod in (storms, floods, fires, tsunami, maritime, volcanoes, quakes, space, alerts):
        monkeypatch.setattr(mod, "emit", lambda obj, _o=outputs: _o.append(obj), raising=False)
    try:
        cmd(_args())
    except SystemExit as e:                                    # a command may exit with a message; a traceback it may not
        assert e.code is None or isinstance(e.code, (int, str)), e
        return
    assert outputs, "%s printed nothing" % name
    out = outputs[-1]
    assert isinstance(out, dict), (name, type(out))
    sys.stdout.flush()
