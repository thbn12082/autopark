"""Bench scripts must not auto-clear faults or issue unbounded commands."""
from pathlib import Path
import math
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def bench(monkeypatch):
    pytest.importorskip("serial")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"firmware/esp32_vehicle/tools"))
    import thu_ban_pwm
    return thu_ban_pwm


def test_fault_refused_without_clear_or_second_arm(bench):
    link = SimpleNamespace(request=Mock(return_value=SimpleNamespace(result=bench.P.Result.FAULT_ACTIVE)))
    with pytest.raises(SystemExit, match="FAULT_ACTIVE"):
        bench.arm(link)
    link.request.assert_called_once_with(bench.P.Action.ARM)


@pytest.mark.parametrize("seconds", [0, -1, math.nan, math.inf, 5.01])
def test_hold_rejects_bad_duration_before_sending(bench, seconds):
    link = Mock()
    with pytest.raises(ValueError):bench.hold(link, "test", .1, 0, seconds)
    assert not link.mock_calls


@pytest.mark.parametrize("module", ["thu_ban_pwm", "thu_mt6701"])
@pytest.mark.parametrize("seconds", ["inf", "nan", "6"])
def test_cli_validates_motor_duration_before_opening_port(bench, monkeypatch, module, seconds):
    import importlib
    script = importlib.import_module(module)
    port = Mock(side_effect=AssertionError("Must reject before opening hardware"))
    monkeypatch.setattr(script, "Link", port)
    monkeypatch.setattr(sys, "argv", [module, "tien", "--giay", seconds])
    with pytest.raises(SystemExit) as exc:script.main()
    assert exc.value.code == 2
    port.assert_not_called()
