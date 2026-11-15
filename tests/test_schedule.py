import logging
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from maa_campus import cli, schedule
from maa_campus.config import validate_config


def _logger():
    return logging.getLogger("test-schedule")


def _base_cfg(**extra):
    cfg = {
        "adb_path": "adb.exe",
        "adb_serial": "127.0.0.1:1",
        "campus": {"package": "a.b", "activity": "a.b/.Main"},
        "run": {"package": "c.d", "activity": "c.d/.Main"},
    }
    cfg.update(extra)
    return cfg


def test_parse_hhmm():
    assert schedule.parse_hhmm("07:05") == (7, 5)
    for bad in ("7:05", "24:00", "07:60", "abc", ""):
        with pytest.raises(ValueError):
            schedule.parse_hhmm(bad)


def test_window_bounds():
    cfg = {"run_window": {"start": "07:00", "end": "08:30"}}
    assert schedule.window_bounds(cfg) == ((7, 0), (8, 30))
    with pytest.raises(ValueError):
        schedule.window_bounds({"run_window": {"start": "08:00", "end": "07:00"}})


def test_resolve_fixed_time():
    cfg = {"start_time": "07:00"}
    assert schedule.resolve_target(cfg, datetime(2026, 1, 1, 6, 0), Path("logs"),
                                   _logger()) == datetime(2026, 1, 1, 7, 0)
    assert schedule.resolve_target(cfg, datetime(2026, 1, 1, 8, 0), Path("logs"),
                                   _logger()) == datetime(2026, 1, 2, 7, 0)


def test_resolve_window_persists_daily_choice(tmp_path):
    cfg = {"run_window": {"start": "07:00", "end": "08:30"}}
    now = datetime(2026, 1, 1, 6, 0)
    first = schedule.resolve_target(cfg, now, tmp_path, _logger())
    assert datetime(2026, 1, 1, 7, 0) <= first <= datetime(2026, 1, 1, 8, 30)
    second = schedule.resolve_target(cfg, now, tmp_path, _logger())
    assert first == second
    assert schedule.load_state(tmp_path) == first


def test_resolve_window_inside_window_immediate(tmp_path):
    cfg = {"run_window": {"start": "07:00", "end": "08:30"}}
    schedule.save_state(tmp_path, datetime(2026, 1, 1, 7, 10))
    now = datetime(2026, 1, 1, 7, 40)
    assert schedule.resolve_target(cfg, now, tmp_path, _logger()) == now


def test_resolve_window_after_end_rolls_to_next_day(tmp_path):
    cfg = {"run_window": {"start": "07:00", "end": "08:30"}}
    schedule.save_state(tmp_path, datetime(2026, 1, 1, 7, 10))
    now = datetime(2026, 1, 1, 9, 0)
    target = schedule.resolve_target(cfg, now, tmp_path, _logger())
    assert target.date() == datetime(2026, 1, 2).date()
    assert datetime(2026, 1, 2, 7, 0) <= target <= datetime(2026, 1, 2, 8, 30)


def test_validate_rejects_bad_window():
    cfg = _base_cfg(run_window={"start": "09:00", "end": "08:00"})
    with pytest.raises(ValueError, match="run_window"):
        validate_config(cfg)


def test_validate_accepts_window():
    validate_config(_base_cfg(run_window={"start": "07:00", "end": "08:30"}))


def test_all_windows_sorted_and_validated():
    cfg = {"run_windows": [{"start": "12:00", "end": "13:00"},
                           {"start": "07:00", "end": "08:00"}]}
    assert schedule.all_windows(cfg) == [((7, 0), (8, 0)), ((12, 0), (13, 0))]
    with pytest.raises(ValueError, match="重叠"):
        schedule.all_windows({"run_windows": [{"start": "07:00", "end": "09:00"},
                                              {"start": "08:00", "end": "10:00"}]})


def test_window_specs_with_instances():
    cfg = {"run_windows": [
        {"start": "12:00", "end": "13:00", "instances": ["mumu-2", "mumu-1"]},
        {"start": "07:00", "end": "08:00", "instances": ["mumu-1"]},
    ]}
    specs = schedule.window_specs(cfg)
    assert [s["bounds"] for s in specs] == [((7, 0), (8, 0)), ((12, 0), (13, 0))]
    assert specs[0]["instances"] == ["mumu-1"]
    assert schedule.window_instances(cfg, ((7, 0), (8, 0))) == ["mumu-1"]
    assert schedule.window_instances(cfg, ((9, 0), (10, 0))) is None


def test_window_specs_rejects_bad_instances():
    with pytest.raises(ValueError, match="非空数组"):
        schedule.window_specs({"run_windows": [{"start": "07:00", "end": "08:00",
                                                "instances": []}]})
    with pytest.raises(ValueError, match="重复"):
        schedule.window_specs({"run_windows": [{"start": "07:00", "end": "08:00",
                                                "instances": ["a", "a"]}]})


def test_validate_window_instances_unknown():
    cfg = _base_cfg(instances=[
        {"name": "mumu-1", "adb_serial": "127.0.0.1:1", "mumu_index": 1},
        {"name": "mumu-2", "adb_serial": "127.0.0.1:2", "mumu_index": 2},
    ], run_windows=[{"start": "07:00", "end": "08:00", "instances": ["mumu-3"]}])
    with pytest.raises(ValueError, match="未知实例"):
        validate_config(cfg)


def test_validate_window_instances_requires_multi_instance():
    cfg = _base_cfg(run_windows=[{"start": "07:00", "end": "08:00",
                                  "instances": ["mumu-1"]}])
    with pytest.raises(ValueError, match="至少 2 个"):
        validate_config(cfg)


def test_run_multi_window_day_passes_window_instances(tmp_path):
    cfg = {"run_windows": [{"start": "07:00", "end": "08:00", "instances": ["mumu-1"]},
                           {"start": "12:00", "end": "13:00"}]}
    clock = {"now": datetime(2026, 1, 1, 6, 0)}
    seen = []

    def run_once(names=None):
        seen.append(names)
        return 0

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    code = cli.run_multi_window_day(cfg, logging.getLogger("t"), tmp_path, run_once,
                                    now_fn=lambda: clock["now"], sleep_fn=sleep_fn)
    assert code == 0
    assert seen == [["mumu-1"], None]


def test_run_window_once_passes_window_instances(tmp_path):
    cfg = {"run_windows": [{"start": "07:00", "end": "08:00", "instances": ["mumu-1"]}]}
    clock = {"now": datetime(2026, 1, 1, 7, 10)}
    seen = []

    def run_once(names=None):
        seen.append(names)
        return 0

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    code = cli.run_window_once(cfg, logging.getLogger("t"), tmp_path, run_once,
                               now_fn=lambda: clock["now"], sleep_fn=sleep_fn)
    assert code == 0
    assert seen == [["mumu-1"]]


def test_validate_rejects_run_window_and_run_windows_together():
    cfg = _base_cfg(run_window={"start": "07:00", "end": "08:00"},
                    run_windows=[{"start": "12:00", "end": "13:00"}])
    with pytest.raises(ValueError, match="只能设置一个"):
        validate_config(cfg)


def test_ensure_windows_state_persists(tmp_path):
    cfg = {"run_windows": [{"start": "07:00", "end": "08:00"}]}
    day = datetime(2026, 1, 1).date()
    first = schedule.ensure_windows_state(cfg, day, tmp_path)["07:00-08:00"]["target"]
    second = schedule.ensure_windows_state(cfg, day, tmp_path)["07:00-08:00"]["target"]
    assert first == second


def _multi_cfg():
    return {"run_windows": [{"start": "07:00", "end": "08:00"},
                            {"start": "12:00", "end": "13:00"}]}


def test_run_multi_window_day_executes_each_window(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 6, 0)}

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    calls = []

    def run_once(names=None):
        calls.append(clock["now"])
        return 0

    code = cli.run_multi_window_day(_multi_cfg(), logging.getLogger("t"), tmp_path, run_once,
                                    now_fn=now_fn, sleep_fn=sleep_fn)
    assert code == 0
    assert len(calls) == 2
    assert all(call.date() == datetime(2026, 1, 1).date() for call in calls)


def test_run_multi_window_day_skips_done_on_restart(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 6, 0)}

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    calls = []

    def run_once(names=None):
        calls.append(clock["now"])
        return 0

    assert cli.run_multi_window_day(_multi_cfg(), logging.getLogger("t"), tmp_path, run_once,
                                    now_fn=now_fn, sleep_fn=sleep_fn) == 0
    assert len(calls) == 2
    assert cli.run_multi_window_day(_multi_cfg(), logging.getLogger("t"), tmp_path, run_once,
                                    now_fn=now_fn, sleep_fn=sleep_fn) == 0
    assert len(calls) == 2


def test_run_multi_window_day_continues_after_failure(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 6, 0)}
    codes = [3, 0]

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    def run_once(names=None):
        return codes.pop(0)

    assert cli.run_multi_window_day(_multi_cfg(), logging.getLogger("t"), tmp_path, run_once,
                                    now_fn=now_fn, sleep_fn=sleep_fn) == 3


def test_run_multi_window_day_missed_windows_are_skipped(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 14, 0)}
    calls = []

    def run_once(names=None):
        calls.append("run")
        return 0

    code = cli.run_multi_window_day(_multi_cfg(), logging.getLogger("t"), tmp_path, run_once,
                                    now_fn=lambda: clock["now"], sleep_fn=lambda s: None)
    assert code == 0
    assert calls == []


def _window_once_cfg():
    return {"run_windows": [{"start": "07:00", "end": "08:00"}]}


def test_run_window_once_active_window_runs_once(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 7, 10)}

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    calls = []

    def run_once(names=None):
        calls.append(clock["now"])
        return 0

    assert cli.run_window_once(_window_once_cfg(), logging.getLogger("t"), tmp_path, run_once,
                               now_fn=now_fn, sleep_fn=sleep_fn) == 0
    assert len(calls) == 1
    assert cli.run_window_once(_window_once_cfg(), logging.getLogger("t"), tmp_path, run_once,
                               now_fn=now_fn, sleep_fn=sleep_fn) == 0
    assert len(calls) == 1


def test_run_window_once_waits_for_upcoming_window(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 5, 0)}

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    calls = []

    def run_once(names=None):
        calls.append(clock["now"])
        return 0

    assert cli.run_window_once(_window_once_cfg(), logging.getLogger("t"), tmp_path, run_once,
                               now_fn=now_fn, sleep_fn=sleep_fn) == 0
    assert len(calls) == 1
    assert datetime(2026, 1, 1, 7, 0) <= calls[0] <= datetime(2026, 1, 1, 8, 0)


def test_run_window_once_after_all_windows_returns_0(tmp_path):
    calls = []
    code = cli.run_window_once(_window_once_cfg(), logging.getLogger("t"), tmp_path,
                               lambda names=None: calls.append("run") or 0,
                               now_fn=lambda: datetime(2026, 1, 1, 14, 0),
                               sleep_fn=lambda s: None)
    assert code == 0
    assert calls == []


def test_run_window_once_without_windows_returns_1(tmp_path):
    code = cli.run_window_once({}, logging.getLogger("t"), tmp_path,
                               lambda names=None: 0, now_fn=lambda: datetime(2026, 1, 1, 7, 0),
                               sleep_fn=lambda s: None)
    assert code == 1


def test_run_window_once_no_record_runs_again(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 7, 10)}

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    calls = []

    def run_once(names=None):
        calls.append(clock["now"])
        return 0

    for _ in range(2):
        assert cli.run_window_once(_window_once_cfg(), logging.getLogger("t"), tmp_path,
                                   run_once, now_fn=now_fn, sleep_fn=sleep_fn,
                                   record=False) == 0
    assert len(calls) == 2
    state = schedule.load_windows_state(tmp_path, datetime(2026, 1, 1).date())
    assert state["07:00-08:00"]["done"] is False


def test_run_multi_window_day_no_record_reruns(tmp_path):
    clock = {"now": datetime(2026, 1, 1, 6, 0)}

    def now_fn():
        return clock["now"]

    def sleep_fn(seconds):
        clock["now"] += timedelta(seconds=seconds)

    calls = []

    def run_once(names=None):
        calls.append(clock["now"])
        return 0

    for _ in range(2):
        assert cli.run_multi_window_day(_multi_cfg(), logging.getLogger("t"), tmp_path,
                                        run_once, now_fn=now_fn, sleep_fn=sleep_fn,
                                        record=False) == 0
        clock["now"] = datetime(2026, 1, 1, 6, 0)  # 模拟第二天重新开始
    assert len(calls) == 4  # 两轮 × 两个时间段
    state = schedule.load_windows_state(tmp_path, datetime(2026, 1, 1).date())
    assert state["07:00-08:00"]["done"] is False
