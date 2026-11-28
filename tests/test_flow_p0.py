"""P0 稳定性加固：冷启动就绪校验、开跑后计步巡检、遮罩弹窗、结束按钮精确点击。"""

import logging

from maa_campus import flow


class FakeJob:
    def __init__(self, ok=True):
        self.succeeded = ok


class FakeClock:
    """可推进的假时钟：time() 每次 +step，sleep(s) 推进 s，避免真实等待。"""

    def __init__(self, step: float = 1.0):
        self.now = 0.0
        self.step = step
        self.sleeps = []

    def time(self) -> float:
        self.now += self.step
        return self.now

    def sleep(self, seconds) -> None:
        self.sleeps.append(float(seconds or 0))
        self.now += float(seconds or 0)


class FakeAdb:
    def __init__(self, dumps):
        self.dumps = list(dumps)
        self.last = self.dumps[-1] if self.dumps else ""

    def uiautomator_dump(self, timeout: int = 30) -> str:
        if self.dumps:
            self.last = self.dumps.pop(0)
        return self.last


class FakeController:
    def __init__(self, dumps=None):
        self.focus_package = ""
        self.started = []
        self.stopped = []
        self.clicks = []
        self.keys = []
        self.adb = FakeAdb(dumps or [])

    def start_app(self, activity):
        self.started.append(activity)

    def stop_app(self, package):
        self.stopped.append(package)

    def click(self, x, y):
        self.clicks.append((x, y))
        return True

    def click_key(self, key):
        self.keys.append(key)
        return True


def _dump(text: str, package: str = "yx.c520.xyz", bounds: str = "[400,1620][680,1680]") -> str:
    return (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>"
        f'<hierarchy rotation="0"><node index="0" text="{text}" '
        f'class="android.widget.TextView" package="{package}" clickable="false" '
        f'enabled="true" bounds="{bounds}" /></hierarchy>'
    )


P0_CFG = {
    "campus": {"package": "yx.c520.xyz", "activity": "c/.Main"},
    "run": {"package": "r", "activity": "r/.Main"},
    "finish_ui_retries": 2,
    "finish_ui_wait_seconds": 5,
    "finish_ui_verify_seconds": 3,
    "finish_settle_timeout_seconds": 5,
}


def _patch_io(monkeypatch, probes=None, texts=None):
    calls = {"probe": [], "text": []}

    def probe(tasker, patterns):
        calls["probe"].append(list(patterns))
        return probes(tasker, patterns) if callable(probes) else bool(probes)

    def read_texts(tasker):
        calls["text"].append(True)
        return texts(tasker) if callable(texts) else list(texts or [])

    monkeypatch.setattr(flow, "ocr_probe", probe)
    monkeypatch.setattr(flow, "ocr_texts", read_texts)
    monkeypatch.setattr(flow, "save_shot", lambda *a, **k: None)
    return calls


# ------------------------------------------------------------------ 就绪校验
def test_run_simulation_ready_markers(monkeypatch):
    _patch_io(monkeypatch, texts=lambda t: ["设备已连接", "标准"])
    ok, reason = flow.run_simulation_ready(object(), logging.getLogger("t"))
    assert ok is True and "设备已连接" in reason


def test_run_simulation_blocks_when_device_missing(monkeypatch):
    _patch_io(monkeypatch, texts=lambda t: ["设备未连接"])
    ok, reason = flow.run_simulation_ready(object(), logging.getLogger("t"))
    assert ok is False and "设备未连接" in reason


def test_run_simulation_ready_fallback_to_run_button(monkeypatch):
    """版本界面没有状态文案时，有「开始跑步」且无异常也认为可开跑。"""
    _patch_io(monkeypatch, texts=lambda t: ["开始跑步", "标准"])
    ok, reason = flow.run_simulation_ready(object(), logging.getLogger("t"))
    assert ok is True and "开始跑步" in reason


def test_run_simulation_not_ready_without_any_marker(monkeypatch):
    _patch_io(monkeypatch, texts=lambda t: ["路线模式"])
    ok, _ = flow.run_simulation_ready(object(), logging.getLogger("t"))
    assert ok is False


# ------------------------------------------------------------------ 冷启动
def test_cold_start_force_stops_then_starts_and_waits_ready(monkeypatch):
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    _patch_io(monkeypatch, texts=lambda t: ["设备已连接"])
    monkeypatch.setattr(flow, "ocr_probe", lambda tasker, patterns: False)
    ctl = FakeController()
    cfg = dict(P0_CFG, run_cold_start=True, run_ready_timeout_seconds=10)
    assert flow.cold_start_run_simulation(object(), ctl, cfg, logging.getLogger("t"), "r") is True
    assert ctl.stopped == ["r"]          # 先 force-stop
    assert ctl.started == ["r/.Main"]    # 再冷启动


def test_cold_start_retries_once_then_fails(monkeypatch):
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    _patch_io(monkeypatch, texts=lambda t: ["设备未连接"])
    ctl = FakeController()
    cfg = dict(P0_CFG, run_cold_start=True, run_ready_timeout_seconds=3, run_ready_retries=1)
    assert flow.cold_start_run_simulation(object(), ctl, cfg, logging.getLogger("t"), "r") is False
    assert ctl.stopped == ["r", "r"]          # 失败后再冷启动一次
    assert ctl.started == ["r/.Main"] * 2


def test_cold_start_can_be_disabled(monkeypatch):
    ctl = FakeController()
    cfg = dict(P0_CFG, run_cold_start=False)
    assert flow.cold_start_run_simulation(object(), ctl, cfg, logging.getLogger("t"), "r") is True
    assert ctl.stopped == [] and ctl.started == []


# ------------------------------------------------------------------ 巡检
def test_patrol_detects_persistent_anomaly(monkeypatch):
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    _patch_io(monkeypatch, texts=lambda t: ["运行异常", "计步后端已停止"])
    ctl = FakeController()
    ctl.focus_package = "yx.c520.xyz"
    hit = flow.patrol_run_simulation(object(), ctl, P0_CFG, logging.getLogger("t"))
    assert hit == "运行异常"
    assert ctl.focus_package == "yx.c520.xyz"  # 巡检后焦点回到校园跑


def test_patrol_ignores_transient_toast(monkeypatch):
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    seq = iter([["运行异常"], ["正在跑步", "00:12:33"]])
    _patch_io(monkeypatch, texts=lambda t: next(seq))
    ctl = FakeController()
    ctl.focus_package = "yx.c520.xyz"
    assert flow.patrol_run_simulation(object(), ctl, P0_CFG, logging.getLogger("t")) is None


def test_patrol_returns_none_when_healthy(monkeypatch):
    _patch_io(monkeypatch, texts=lambda t: ["正在跑步", "1.20"])
    ctl = FakeController()
    assert flow.patrol_run_simulation(object(), ctl, P0_CFG, logging.getLogger("t")) is None


def test_patrol_switches_focus_to_run_package(monkeypatch):
    seen = []

    def texts(tasker):
        seen.append(ctl.focus_package)
        return []

    monkeypatch.setattr(flow, "ocr_texts", texts)
    ctl = FakeController()
    ctl.focus_package = "yx.c520.xyz"
    flow.patrol_run_simulation(object(), ctl, P0_CFG, logging.getLogger("t"))
    assert seen == ["r"]


def test_abort_run_abnormal_marks_invalid(monkeypatch):
    events = []
    monkeypatch.setattr(flow, "save_shot", lambda *a, **k: "shot.png")
    monkeypatch.setattr(flow, "send_alert",
                        lambda cfg, logger, event, title, content, shot=None, force=False:
                        events.append((event, content)) or True)
    cleaned = []
    monkeypatch.setattr(flow, "cleanup_apps", lambda *a, **k: cleaned.append(a[4]))

    code = flow.abort_run_abnormal({}, FakeController(), object(), logging.getLogger("t"),
                                   "计步后端已停止", 1.2)
    assert code == 2
    assert cleaned == ["RunSimulation 运行异常"]
    assert events and events[0][0] == "progress_anomaly"
    assert "标记无效" in events[0][1]


# ------------------------------------------------------------------ 遮罩弹窗
def test_dismiss_campus_masks_clicks_safe_update_button(monkeypatch):
    taps = []
    seq = iter([["发现新版本", "立即更新", "稍后更新"], ["首页"]])
    monkeypatch.setattr(flow, "ocr_texts", lambda t: next(seq))
    monkeypatch.setattr(flow, "ocr_tap", lambda t, p: taps.append(list(p)) or True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    ctl = FakeController()
    assert flow.dismiss_campus_masks(object(), ctl, P0_CFG, logging.getLogger("t")) is True
    assert any("^稍后更新$" in p for p in taps)
    assert not any("^立即更新$" in p for p in taps)


def test_dismiss_campus_masks_handles_pending_upload(monkeypatch):
    taps = []
    seq = iter([["待上传记录", "稍后上传"], ["首页"]])
    monkeypatch.setattr(flow, "ocr_texts", lambda t: next(seq))
    monkeypatch.setattr(flow, "ocr_tap", lambda t, p: taps.append(list(p)) or True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    assert flow.dismiss_campus_masks(object(), FakeController(), P0_CFG,
                                     logging.getLogger("t")) is True
    assert any("^稍后上传$" in p for p in taps)


def test_dismiss_campus_masks_clicks_continue_button(monkeypatch):
    taps = []
    seq = iter([["继续征程"], ["总距离", "开始"]])
    monkeypatch.setattr(flow, "ocr_texts", lambda t: next(seq))
    monkeypatch.setattr(flow, "ocr_tap", lambda t, p: taps.append(list(p)) or True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    assert flow.dismiss_campus_masks(object(), FakeController(), P0_CFG,
                                     logging.getLogger("t")) is True
    assert taps == [["^继续征程$"]]


def test_dismiss_campus_masks_noop_on_clean_page(monkeypatch):
    monkeypatch.setattr(flow, "ocr_texts", lambda t: ["总距离", "开始"])
    monkeypatch.setattr(flow, "ocr_tap",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应点击")))
    assert flow.dismiss_campus_masks(object(), FakeController(), P0_CFG,
                                     logging.getLogger("t")) is False


# ------------------------------------------------------------------ 精确点击
def test_tap_ui_text_clicks_bounds_center(monkeypatch):
    _patch_io(monkeypatch, probes=True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    ctl = FakeController([_dump("结束")])
    ok = flow.tap_ui_text(object(), ctl, P0_CFG, logging.getLogger("t"), ["^结束$"],
                          label="结束", verify=["确定结束本次跑步吗"], package="yx.c520.xyz")
    assert ok is True
    assert ctl.clicks == [(540, 1650)]


def test_tap_ui_text_retries_twice_with_wait(monkeypatch):
    _patch_io(monkeypatch, probes=False)
    clock = FakeClock()
    monkeypatch.setattr(flow, "time", clock)
    ctl = FakeController([_dump("结束"), _dump("结束"), _dump("结束")])
    ok = flow.tap_ui_text(object(), ctl, P0_CFG, logging.getLogger("t"), ["^结束$"],
                          label="结束", verify=["确定结束本次跑步吗"], package="yx.c520.xyz")
    assert ok is False
    assert len(ctl.clicks) == 3                       # 首次 + 重试 2 次
    retry_waits = [s for s in clock.sleeps if s == 5.0]
    assert retry_waits == [5.0, 5.0]                  # 两次重试各等待 5 秒


def test_tap_ui_text_skips_when_dump_is_other_app(monkeypatch):
    _patch_io(monkeypatch, probes=True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    ctl = FakeController([_dump("结束", package="com.other.app")])
    ok = flow.tap_ui_text(object(), ctl, P0_CFG, logging.getLogger("t"), ["^结束$"],
                          label="结束", package="yx.c520.xyz")
    assert ok is False
    assert ctl.clicks == []              # 不是目标 App 的界面，绝不乱点


def test_tap_ui_text_skips_when_controller_unsupported(monkeypatch):
    _patch_io(monkeypatch, probes=True)
    ctl = FakeController()
    del ctl.adb
    cfg = dict(P0_CFG)
    assert flow.tap_ui_text(object(), ctl, cfg, logging.getLogger("t"), ["^结束$"],
                            label="结束", package="yx.c520.xyz") is False
    assert cfg["_ui_tap_unavailable"] is True
    # 第二次直接走 OCR，不再尝试 dump
    assert flow.tap_ui_text(object(), ctl, cfg, logging.getLogger("t"), ["^结束$"],
                            label="结束", package="yx.c520.xyz") is False


def _zero_bounds_dump(text: str, package: str = "yx.c520.xyz") -> str:
    """模拟真机情况：Compose 底部按钮的控件 bounds 是 [0,0][0,0]。"""
    return (
        "<hierarchy>"
        f"<node text='{text}' package='{package}' enabled='true' clickable='false' "
        "bounds='[0,0][0,0]'/>"
        "</hierarchy>"
    )


def _patch_screencap(ctl, width: int = 1080, height: int = 1920):
    import numpy as np

    ctl.screencap = lambda: np.zeros((height, width, 3), dtype=np.uint8)
    return ctl


def _patch_scan_ocr(monkeypatch, texts):
    from maa_campus import page_observer

    monkeypatch.setattr(page_observer, "scan_ocr", lambda tasker: list(texts))
    return page_observer


def test_tap_ui_text_uses_ocr_box_when_bounds_zero(monkeypatch):
    """控件 bounds 无效时，用 OCR 文字框中心（720x1280 → 设备像素）精确点击。"""
    _patch_io(monkeypatch, probes=True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    ctl = _patch_screencap(FakeController([_zero_bounds_dump("结束")]))
    monkeypatch.setattr(flow, "_ocr_device_point",
                        lambda tasker, controller, patterns, logger: (
                            645, 1672, (600, 1650, 90, 45)))

    ok = flow.tap_ui_text(object(), ctl, P0_CFG, logging.getLogger("t"), ["^结束$"],
                          label="结束", verify=["确定结束本次跑步吗"], package="yx.c520.xyz")
    assert ok is True
    assert ctl.clicks == [(645, 1672)]


def test_tap_ui_text_aligns_ocr_point_to_clickable_container(monkeypatch):
    """OCR 点落在某个可点击容器内时，点容器中心而不是 OCR 框中心。"""
    _patch_io(monkeypatch, probes=True)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    dump = (
        "<hierarchy>"
        "<node text='' package='yx.c520.xyz' enabled='true' clickable='true' "
        "bounds='[100,1500][900,1800]'/>"
        "</hierarchy>"
    )
    ctl = _patch_screencap(FakeController([dump]))
    monkeypatch.setattr(flow, "_ocr_device_point",
                        lambda tasker, controller, patterns, logger: (
                            500, 1650, (460, 1620, 80, 60)))

    ok = flow.tap_ui_text(object(), ctl, P0_CFG, logging.getLogger("t"), ["^结束$"],
                          label="结束", verify=["确定结束本次跑步吗"], package="yx.c520.xyz")
    assert ok is True
    assert ctl.clicks == [(500, 1650)]  # 容器 (100,1500)-(900,1800) 的中心


def test_ocr_device_point_scales_model_box(monkeypatch):
    """Maa OCR 的 720x1280 模型坐标要按截图宽高换算回设备像素。"""
    _patch_io(monkeypatch)
    from maa_campus import page_observer

    monkeypatch.setattr(page_observer, "scan_ocr",
                        lambda tasker: [page_observer.OCText("结束", 0.9, (400, 1100, 60, 30))])
    ctl = _patch_screencap(FakeController())
    point = flow._ocr_device_point(object(), ctl, ["^结束$"], logging.getLogger("t"))
    assert point is not None
    x, y, box = point
    assert (x, y) == (645, 1672)
    assert box == (600, 1650, 90, 45)



# ------------------------------------------------------------------ 结束流程
def test_finish_campus_run_uses_uiautomator_bounds(monkeypatch):
    state = {"dialog": False, "settled": False}
    outs = [
        "<hierarchy><node text='结束' package='yx.c520.xyz' enabled='true' "
        "clickable='false' bounds='[400,1620][680,1680]'/></hierarchy>",
        "<hierarchy><node text='确定结束' package='yx.c520.xyz' enabled='true' "
        "clickable='false' bounds='[540,1100][800,1180]'/></hierarchy>",
    ]

    ctl = FakeController(outs)

    def probe(tasker, patterns):
        ps = list(patterns)
        if ps == flow.FINISH_DIALOG_MARKERS:
            return state["dialog"]
        if ps == flow.SETTLE_MARKERS:
            return state["settled"]
        return False

    def click(x, y):
        ctl.clicks.append((x, y))
        if len(ctl.clicks) == 1:
            state["dialog"] = True      # 点「结束」→ 弹出确认框
        else:
            state["dialog"] = False     # 点「确定结束」→ 弹窗消失
            state["settled"] = True     # 并进入结算
        return True

    monkeypatch.setattr(flow, "ocr_probe", probe)
    monkeypatch.setattr(flow, "save_shot", lambda *a, **k: None)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(ctl, "click", click)

    assert flow.finish_campus_run(object(), ctl, P0_CFG, logging.getLogger("t")) is True
    assert ctl.clicks == [(540, 1650), (670, 1140)]


def test_finish_campus_run_falls_back_to_pipeline(monkeypatch):
    _patch_io(monkeypatch, probes=False)
    monkeypatch.setattr(flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(flow, "post_and_wait", lambda *a, **k: FakeJob(True))
    ctl = FakeController()          # 没有 adb → 不支持 uiautomator
    assert flow.finish_campus_run(object(), ctl, dict(P0_CFG), logging.getLogger("t")) is True


def test_finish_campus_run_short_circuits_when_already_settled(monkeypatch):
    monkeypatch.setattr(flow, "ocr_probe", lambda tasker, patterns: True)
    monkeypatch.setattr(flow, "post_and_wait",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应再点结束")))
    ctl = FakeController()
    assert flow.finish_campus_run(object(), ctl, P0_CFG, logging.getLogger("t")) is True
    assert ctl.clicks == []


# ------------------------------------------------------- 主流程：巡检即中止
FLOW_CFG = {
    "campus": {"package": "c", "activity": "c/.Main"},
    "run": {"package": "r", "activity": "r/.Main"},
    "target_distance_km": 2.0,
    "poll_seconds": 8,
    "max_wait_minutes": 20,
    "check_after_minutes": 12,
    "max_run_minutes": 20,
    "max_pace_minutes": 10.0,
    "min_pace_minutes": 3.0,
    "close_apps": True,
    "shutdown_emulator": False,
}


def test_flow_aborts_when_step_backend_stops(monkeypatch):
    state = {"marked": False, "cleaned": [], "alerts": []}
    clock = FakeClock(step=5.0)
    monkeypatch.setattr(flow, "time", clock)
    monkeypatch.setattr(flow, "make_adb", lambda cfg: object())
    monkeypatch.setattr(flow, "ensure_emulator", lambda cfg, adb, logger: True)
    monkeypatch.setattr(flow, "build_tasker", lambda cfg, adb, logger: (object(), FakeController()))
    monkeypatch.setattr(flow, "ensure_campus_login", lambda *a, **k: True)
    monkeypatch.setattr(flow, "prepare_run_simulation", lambda *a, **k: True)
    monkeypatch.setattr(flow, "prepare_campus", lambda *a, **k: True)
    monkeypatch.setattr(flow, "start_run_simulation", lambda *a, **k: True)
    monkeypatch.setattr(flow, "start_campus_run", lambda *a, **k: True)
    monkeypatch.setattr(flow, "verify_running", lambda *a, **k: True)
    monkeypatch.setattr(flow, "read_stats", lambda tasker, cfg: (1.2, 7.2, 300))
    monkeypatch.setattr(flow, "patrol_run_simulation", lambda *a, **k: "计步后端已停止")
    monkeypatch.setattr(flow, "cleanup_apps",
                        lambda tasker, controller, cfg, logger, reason="失败":
                        state["cleaned"].append(reason))
    monkeypatch.setattr(flow, "save_shot", lambda *a, **k: None)
    monkeypatch.setattr(flow, "send_alert",
                        lambda cfg, logger, event, title, content, shot=None, force=False:
                        state["alerts"].append(event) or True)
    monkeypatch.setattr(flow, "shutdown_emulator", lambda cfg, logger: None)
    monkeypatch.setattr(flow, "_already_succeeded_today", lambda cfg, logger: False)
    monkeypatch.setattr(flow, "_max_runs_reached", lambda cfg, logger: False)
    monkeypatch.setattr(flow, "_mark_success_today",
                        lambda cfg, logger: state.__setitem__("marked", True))
    monkeypatch.setattr(flow, "_load_used_finish_targets", lambda cfg: [])
    monkeypatch.setattr(flow, "_save_used_finish_targets", lambda cfg, used: None)
    monkeypatch.setattr(flow, "_acquire_run_lock", lambda cfg, logger: object())
    monkeypatch.setattr(flow, "_release_run_lock", lambda lock, logger: None)

    code = flow.run_flow(dict(FLOW_CFG), logging.getLogger("t"), dry=False)

    assert code == 2                                   # 记无效，不当成功
    assert state["cleaned"] == ["RunSimulation 运行异常"]
    assert state["alerts"] == ["progress_anomaly"]
    assert state["marked"] is False                    # 不写当日成功标记
    # 只在第 2 分钟巡检就中止：12 个 60 秒等待远未走完
    assert 60 in clock.sleeps and clock.sleeps.count(60.0) == 2

