# -*- coding: utf-8 -*-
"""follow_task 剧情过渡容忍（panel_absent_gone=False）核心路径单测。

2026-11-28 300环 200环剧情环实机：剧情演出时任务追踪面板消失，但任务
仍在进行（任务栏目前环数 200/300）。旧逻辑把面板缺席判成任务完成，主
循环复核 running 后误走萧举人领取、空等 150s。本参数让面板缺席不作为
完成证据；面板在场而任务不在时仍按常规完成判定。
"""
import numpy as np

from src.workflows import follow as fw


class _Clock:
    """可控时钟：time/perf_counter 返回虚拟时间，sleep 推进虚拟时间。"""

    def __init__(self, t0=1000.0):
        self.t = t0

    def time(self):
        return self.t

    def perf_counter(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _Win:
    def capture(self, force_activate=False):
        return np.zeros((831, 1378, 3), np.uint8)


def _prep(monkeypatch, panel_present):
    """最小化 follow 轮询环境：面板无任务、无对话项、无战斗。"""
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(fw.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(fw.tab_group, "pass_active", False)
    monkeypatch.setattr(fw.tab_group, "active", lambda: False)
    monkeypatch.setattr(fw, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(fw, "is_in_battle", lambda w: False)
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: None)
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax", lambda img: 400)
    monkeypatch.setattr(fw.task_tracker, "panel_visible",
                        lambda img=None, win=None: panel_present)
    return clock


def _run(monkeypatch, timeout=3.0, **kwargs):
    spy = {"confirm": 0}

    def _confirm(*_a, **_k):
        spy["confirm"] += 1
        return True

    monkeypatch.setattr(fw, "_confirm_task_gone", _confirm)
    ok, info = fw.follow_task(
        _Win(), "江湖历练任务", timeout=timeout, prefix="测试",
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={}, story_dialog_dismiss=False,
        **kwargs)
    return ok, info, spy


def test_panel_absent_not_completion_when_tolerated(monkeypatch):
    clock = _prep(monkeypatch, panel_present=False)
    ok, info, spy = _run(monkeypatch, panel_absent_gone=False)
    # 面板缺席不作为完成证据：一直处理/等待到本次跟踪超时
    assert not ok and "跟踪任务超时" in info
    assert spy["confirm"] == 0
    assert clock.t >= 1000.0 + 3.0


def test_panel_absent_completes_by_default(monkeypatch):
    _prep(monkeypatch, panel_present=False)
    ok, info, spy = _run(monkeypatch, timeout=30.0)
    # 默认行为保持：面板缺席 → 任务消失确认 → 从未出现即失败返回
    assert spy["confirm"] == 1
    assert not ok and "从未出现在追踪面板" in info


def test_panel_present_missing_task_completes_when_tolerated(monkeypatch):
    _prep(monkeypatch, panel_present=True)
    ok, info, spy = _run(monkeypatch, timeout=30.0, panel_absent_gone=False)
    # 面板在场但任务不在（任务真的结束/面板显示其它任务）：按常规判定
    assert spy["confirm"] == 1
    assert not ok and "从未出现在追踪面板" in info


def test_empty_signature_still_processes_dialogs(monkeypatch):
    """签名恒空时内置对话链照常处理（2026-12-04 300环千古一题实机）。

    追踪面板两行绿字被 OCR 检测框合并误读（「天灯老人正到处找饱学
    之士」+「回答他的千古谜题，前往一试」读成乱码），_track_sig_key
    返回空串。旧实现内层轮询 `if not sig2: continue` 连内置对话链
    一起跳过：天灯老人开场白无人点屏推进，人物站定 15s+ 不动直到
    跟踪超时。extras 未处理的帧须补跑 _handle_dialogs。
    """
    _prep(monkeypatch, panel_present=True)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    task = {"title": "千古一题[江湖历练任务]",
            "lines": [("回他的干古，的学之", [9, 238, 235, 301], 0.69)],
            "text": "回他的干古，的学之"}
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax: items)
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: task)

    class _Gate:
        def __init__(self, *a, **k):
            pass

        def ocr(self, img, **kwargs):
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(fw.task_tracker, "TrackGate", _Gate)
    monkeypatch.setattr(fw.task_tracker, "track_task",
                        lambda *a, **k: (True, "已点击"))
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)

    calls = {"n": 0}

    def _sig_key(items, img_np):
        # 首轮（点击前）可读，点击后恒空：模拟走近 NPC 后追踪行 OCR 恶化
        calls["n"] += 1
        return "千古一题|天灯老人" if calls["n"] == 1 else ""

    dialogs = {"n": 0}

    def _dialogs_spy(*_a, **_k):
        dialogs["n"] += 1
        return False

    monkeypatch.setattr(fw, "_handle_dialogs", _dialogs_spy)
    ok, info = fw.follow_task(
        _Win(), "江湖历练任务", timeout=1.0, prefix="测试",
        signature_key=_sig_key, dialog_option_map={},
        dialog_option_index_map={}, known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False)
    # 内层轮询持续空签名：内置对话链每轮照常被调用
    assert not ok and "第 1 轮跟踪后任务信息无变化" in info
    assert dialogs["n"] >= 1


def test_stall_target_hit_multiple_legs():
    """停滞看门狗目标匹配：None 全轮次、str 子串、集合任一子串（2026-12-07）。

    玄枢加「强盗」腿时必须同时保留「徐卿卿」腿——集合里任一子串命中
    即启用；传成裸字符串会把 ('徐卿卿', '强盗') 的 repr 当子串，永远
    不命中（看门狗静默失效）。
    """
    sig_robber = "玄闻辨真玄枢轶闻不知从哪里冒出来一伙强盗"
    sig_xuqingqing = "玄闻辨真重新再去找徐卿卿接受他的考验"
    assert fw._stall_target_hit(None, "任意签名")
    assert fw._stall_target_hit("徐卿卿", sig_xuqingqing)
    assert not fw._stall_target_hit("徐卿卿", sig_robber)
    assert fw._stall_target_hit(("徐卿卿", "强盗"), sig_robber)
    assert fw._stall_target_hit(("徐卿卿", "强盗"), sig_xuqingqing)
    assert not fw._stall_target_hit(("徐卿卿", "强盗"), "别的任务签名")


def test_empty_signature_stall_watchdog_reclicks(monkeypatch):
    """签名恒空且人物站定时，看门狗仍补点任务链接（2026-12-04 用户问题）。

    空签名分支旧实现只跑内置对话链后 continue，寻路停滞看门狗永不
    运行——面板文字恒读不出（两行绿字被检测框合并误读）且人物站定
    时，即使追踪链接可点也只能空等到跟踪超时。站定 ≥15s、无对话框
    时必须按同一规则补点一次（STALL_RECHECK_MAX 内）。
    """
    _prep(monkeypatch, panel_present=True)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    task = {"title": "千古一题[江湖历练任务]",
            "lines": [("回他的干古，的学之", [9, 238, 235, 301], 0.69)],
            "text": "回他的干古，的学之"}
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax: items)
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: task)

    class _Gate:
        def __init__(self, *a, **k):
            pass

        def ocr(self, img, **kwargs):
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(fw.task_tracker, "TrackGate", _Gate)
    clicks = []

    def _track_task(*_a, **_k):
        clicks.append(1)
        return True, "已点击"

    monkeypatch.setattr(fw.task_tracker, "track_task", _track_task)
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "dialog_frame_score", lambda img: 0.0)

    still = {"reset": False}

    class _Still:
        def reset(self):
            still["reset"] = True

        def seconds(self, img):
            return 0.0 if still["reset"] else 16.0

    monkeypatch.setattr(fw, "PositionStillness", _Still)

    calls = {"n": 0}

    def _sig_key(items, img_np):
        # 首轮（点击前）可读，点击后恒空：模拟追踪行 OCR 恶化
        calls["n"] += 1
        return "千古一题|天灯老人" if calls["n"] == 1 else ""

    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    ok, info = fw.follow_task(
        _Win(), "江湖历练任务", timeout=1.0, prefix="测试",
        signature_key=_sig_key, dialog_option_map={},
        dialog_option_index_map={}, known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        stall_recheck=True, stall_recheck_target=None)
    assert not ok and "第 1 轮跟踪后任务信息无变化" in info
    # 首次点链接 + 空签名站定看门狗补点一次（reset 后不再累计）
    assert len(clicks) == 2


# ---- 外循环单轮耗时看门狗（2026-12-05 五环 87s 日志空洞诊断） ----

def test_round_timer_warns_with_slowest_stage(monkeypatch):
    """单轮 ≥5s：WARN 输出总耗时与最耗时阶段（定位卡在截屏/OCR/点击）。"""
    logs = []
    monkeypatch.setattr(fw, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    timer = fw._RoundTimer("五环")
    timer.start()
    clock.t += 87.0      # 模拟同步窗口调用卡 87s
    timer.lap("截屏")
    clock.t += 0.5
    timer.finish()
    assert logs and logs[0][1] == "WARN"
    assert "单轮耗时 87.5s" in logs[0][0]
    assert "截屏 87.0s" in logs[0][0]


def test_round_timer_fast_round_quiet_and_idempotent(monkeypatch):
    """未超阈值不告警；finish 幂等（重复调用不重复计时/告警）。"""
    logs = []
    monkeypatch.setattr(fw, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    timer = fw._RoundTimer("五环")
    timer.start()
    clock.t += 0.4
    timer.lap("截屏")
    timer.finish()
    timer.finish()
    assert logs == []


def test_round_timer_pause_excludes_long_flow(monkeypatch):
    """pause/resume 之间的已知长流程（庭院打造）不计入单轮耗时。

    2026-12-06 300环实机：pre_click_handler 内同步打造 92s，被旧看门狗
    误报成「同步窗口调用阻塞，疑似游戏窗口无响应」。暂停可嵌套
    （guard 层包住 craft_item 层），配平后恢复计时。
    """
    logs = []
    monkeypatch.setattr(fw, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    timer = fw._RoundTimer("300环")
    timer.start()
    clock.t += 1.0
    timer.pause()
    timer.pause()       # 嵌套：guard 层 + craft_item 层
    clock.t += 90.0     # 打造等待
    timer.resume()
    clock.t += 1.0      # 外层仍暂停：仍不计入
    timer.resume()
    clock.t += 0.5
    timer.finish()
    assert logs == []   # 计得 1.5s（暂停段 91s 不计）


# ---- 静止判定的坐标复核（2026-12-15 实机：背景动画致看门狗失效） ----

def _animated_frame(n):
    """位置文字区像素逐帧变化的帧（模拟半透明标签背后的世界动画）。"""
    img = np.zeros((831, 1378, 3), np.uint8)
    x = 45 + (n * 7) % 150
    img[62:88, x:x + 12] = 255
    return img


def test_still_probe_confirm_standing_when_animation_hides_stillness(monkeypatch):
    """像素差分被背景动画击穿时，坐标两次读数一致确认站定并按站定计时。"""
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    pos_calls = []

    def _pos(*a, **k):
        pos_calls.append(clock.t)
        return ("洛阳城", 100, 100)

    monkeypatch.setattr(fw.game_map, "read_map_position", _pos)
    probe = fw._StillProbe(verify_after=15.0)
    still = 0.0
    n = 0
    while clock.t < 1000.0 + 25.0:
        clock.t += 0.5
        n += 1
        still = probe.seconds(_animated_frame(n), win=object())
    assert still >= 15.0
    assert len(pos_calls) >= 2


def test_still_probe_real_walking_never_confirms_standing(monkeypatch):
    """坐标读数持续变化（真在走路）→ 永不确认站定，返回 0。"""
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    state = {"x": 100}

    def _pos(*a, **k):
        state["x"] += 3
        return ("洛阳城", state["x"], 100)

    monkeypatch.setattr(fw.game_map, "read_map_position", _pos)
    probe = fw._StillProbe(verify_after=15.0)
    worst = 0.0
    n = 0
    while clock.t < 1000.0 + 30.0:
        clock.t += 0.5
        n += 1
        worst = max(worst, probe.seconds(_animated_frame(n), win=object()))
    assert worst == 0.0


def test_stall_watchdog_recovers_with_animated_position_hud(monkeypatch):
    """位置区背景动画让像素恒判移动时，看门狗仍确认站定并补点任务链接。

    2026-12-15 实机：玄枢轶闻无对话框原地站定 2~2.5 分钟、五环龙宫
    站定 10 分钟无动作——旧 PositionStillness 对半透明位置标签背后的
    动画恒返回 0，看门狗永不触发。
    """
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(fw.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(fw.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(fw.debug_overlay, "set_phase", lambda *a: None)
    monkeypatch.setattr(fw.tab_group, "pass_active", False)
    monkeypatch.setattr(fw.tab_group, "active", lambda: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(fw, "is_in_battle", lambda w: False)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(fw.game_map, "read_map_position",
                        lambda w, img=None: ("洛阳城", 100, 100))
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    task = {"title": "玄枢轶闻[玄枢轶闻]",
            "lines": [("去找旺有财", [9, 238, 235, 301], 0.69)],
            "text": "去找旺有财"}
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax: items)
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: task)
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax", lambda img: 400)
    monkeypatch.setattr(fw.task_tracker, "task_signature",
                        lambda t: "玄枢轶闻|去找旺有财")

    class _Gate:
        def __init__(self, *a, **k):
            pass

        def ocr(self, img, **kwargs):
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(fw.task_tracker, "TrackGate", _Gate)
    clicks = []
    monkeypatch.setattr(fw.task_tracker, "track_task",
                        lambda *a, **k: clicks.append(clock.t) or (True, "已点击"))
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(fw, "log", lambda *a, **k: None)
    state = {"n": 0}

    class _AnimatedWin:
        def capture(self, force_activate=False):
            state["n"] += 1
            return _animated_frame(state["n"])

    ok, info = fw.follow_task(
        _AnimatedWin(), "玄枢轶闻", timeout=25, prefix="玄枢轶闻",
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        stall_recheck=True, stall_recheck_target=None)
    assert ok is False and "无变化（超时）" in info
    # 首轮点链接 + 停滞看门狗补点一次（约 15s 坐标复核确认站定后）
    assert len(clicks) == 2
    assert clicks[1] >= 1000.0 + fw.STALL_RECHECK_SECONDS


# ---- 连续战斗失败计数 → battle_fail_handler（五环巫医） ----

def test_battle_fail_handler_after_two_consecutive_fails(monkeypatch):
    """战斗结束任务未推进计一次战斗失败；连续两次触发战败处理。

    2026-12-15 五环实机：战败后任务追踪与战斗前一致（不依赖战败台词），
    需重新点任务链接进入战斗；连续两次战败（召唤兽忠诚度不够）应执行
    洛阳城巫医处理，然后继续补点任务链接恢复战斗。
    """
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(fw, "log", lambda *a, **k: None)
    monkeypatch.setattr(fw, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(fw, "is_in_battle", lambda w: False)
    monkeypatch.setattr(fw.tab_group, "pass_active", False)
    monkeypatch.setattr(fw.tab_group, "active", lambda: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(fw, "_confirm_task_gone",
                        lambda *a, **k: state["done"])
    monkeypatch.setattr(fw, "_task_gone_dialog_guard", lambda *a, **k: False)
    monkeypatch.setattr(fw, "dialog_ocr_skip", lambda img, win=None: True)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    task = {"title": "五环[五环]",
            "lines": [("去找大唐境内(223,21)武痴", None)], "text": "五环"}
    state = {"done": False}
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax=0: items)
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax", lambda img_np: 400)
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: None if state["done"] else task)
    monkeypatch.setattr(fw.task_tracker, "task_signature",
                        lambda t: "五环五环|去找大唐境内武痴")
    phase = {"battle_left": 0}
    clicks = []
    handler_calls = []

    def _track(win, title, **k):
        clicks.append(clock.t)
        if len(clicks) <= 2:
            phase["battle_left"] = 4  # 点击后立刻开打（一场失败的战斗）
        else:
            state["done"] = True
        return True, "已点击"

    monkeypatch.setattr(fw.task_tracker, "track_task", _track)

    def _is_battle_frame(img):
        if phase["battle_left"] > 0:
            phase["battle_left"] -= 1
            return True
        return False

    monkeypatch.setattr(fw, "is_in_battle_frame", _is_battle_frame)

    def _handler(win):
        handler_calls.append((len(clicks), clock.t))
        return True

    ok, info = fw.follow_task(
        _Win(), "五环", timeout=120, prefix="五环",
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        battle_resume_reclick=True, battle_fail_handler=_handler)
    assert ok is True, info
    # 首轮点击 + 第一次战败后补点 + 第二次战败触发巫医后补点
    assert len(clicks) == 3
    assert len(handler_calls) == 1
    # 巫医处理在第三次补点点击之前执行（handler 内未点击任务链接）
    assert handler_calls[0][0] == 2
    assert handler_calls[0][1] <= clicks[2]
    assert clicks[2] - clicks[1] >= fw.BATTLE_RECLICK_GRACE


# ---- 统一任务块 2x 重识别兜底 + 函数级站定看门狗（2026-12-15 统一） ----

def test_merge_task_block_items_replaces_only_block_rows():
    """zoom 合并只替换任务块区域内的行，对话区等其余行保留。"""
    items = [("千古一题[江湖历练任务]", (20, 230, 191, 254), 0.99),
             ("回答他的千古谜题", (21, 265, 220, 290), 0.98),
             ("俏千金", (509, 313, 562, 340), 0.99)]
    zitems = [("·千古一题[江湖历练任务]", (12, 232, 190, 251), 0.98),
              ("五指山土地正到处找饱学之士", (23, 252, 219, 269), 1.0)]
    merged = fw._merge_task_block_items(items, zitems, (7, 225, 239, 310))
    texts = [t for t, _r, _s in merged]
    assert "俏千金" in texts
    assert "回答他的千古谜题" not in texts
    assert "五指山土地正到处找饱学之士" in texts


def test_follow_read_fallback_zoom_recovers_signature(monkeypatch):
    """正文整段漏检（只剩标题）：follow 统一 2x 重识别兜底恢复签名并点击。

    2026-12-15 300环千古一题实机：区域 OCR 只读出标题行，千古一题签名
    恒空 → 外层空签名分支不点链接、静默站定 >3 分钟。follow 引擎统一
    用 ocr_task_block_zoom 重读同帧，签名恢复且点击用完整任务块。
    """
    _prep(monkeypatch, panel_present=True)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    title = ("千古一题[江湖历练任务]", [20, 230, 191, 254], 0.99)
    body = ("五指山土地正到处找饱学之士", [23, 252, 219, 269], 1.0)
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([title],
                                     np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "ocr_task_block_zoom",
                        lambda img_np: [title, body])
    monkeypatch.setattr(fw.task_tracker, "task_block_region",
                        lambda img_np: (7, 225, 239, 310))
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax=0: list(items))
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)

    def _find_task(tasks, title_):
        if not tasks:
            return None
        if len(tasks) < 2:
            return {"title": tasks[0][0], "lines": [], "text": tasks[0][0]}
        return {"title": tasks[0][0], "lines": tasks[1:],
                "text": "".join(t[0] for t in tasks)}

    monkeypatch.setattr(fw.task_tracker, "find_task", _find_task)
    monkeypatch.setattr(fw, "_confirm_task_gone", lambda *a, **k: False)

    class _Gate:
        def __init__(self, *a, **k):
            pass

        def ocr(self, img, **kwargs):
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(fw.task_tracker, "TrackGate", _Gate)
    seen = {}

    def _track(win, title_, **kw):
        seen["items"] = kw.get("pre_items", (None,))[0]
        return True, "已点击"

    monkeypatch.setattr(fw.task_tracker, "track_task", _track)
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)

    def _sig_key(items, img_np):
        return "千古一题五指山土地" \
            if any("正到处找" in t for t, _r, _s in items) else ""

    ok, info = fw.follow_task(
        _Win(), "江湖历练任务", timeout=1.0, prefix="测试",
        signature_key=_sig_key, dialog_option_map={},
        dialog_option_index_map={}, known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        stall_recheck=False)
    assert not ok and "第 1 轮" in info
    assert any("正到处找" in t for t, _r, _s in seen["items"])


def test_outer_empty_signature_stall_watchdog_and_give_up(monkeypatch):
    """外层空签名分支由函数级看门狗兜底：站定补点链接，额度耗尽提前返回。

    2026-12-15 实机：外层空签名分支旧实现没有看门狗，人物站定静默空等
    到 1800s 超时。统一后默认（不传 stall_recheck）也生效：每次站定
    补点一次，STALL_RECHECK_MAX 次仍站定则结束本轮跟踪交回主循环。
    """
    clock = _prep(monkeypatch, panel_present=True)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([("千古一题[江湖历练任务]",
                                       [20, 230, 191, 254], 0.99)],
                                     np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "ocr_task_block_zoom",
                        lambda _img: [])
    monkeypatch.setattr(fw.task_tracker, "task_block_region",
                        lambda img_np: None)
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax=0: list(items))
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    task = {"title": "千古一题[江湖历练任务]", "lines": [], "text": ""}
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: task)
    clicks = []
    monkeypatch.setattr(fw.task_tracker, "track_task",
                        lambda *a, **k: clicks.append(clock.t) or (True, "已点击"))
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(fw, "_confirm_task_gone", lambda *a, **k: False)
    monkeypatch.setattr(fw, "dialog_frame_score", lambda img: 0.0)
    logs = []
    monkeypatch.setattr(fw, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))

    class _Still:
        def reset(self):
            pass

        def seconds(self, img):
            return 16.0

    monkeypatch.setattr(fw, "PositionStillness", _Still)
    ok, info = fw.follow_task(
        _Win(), "江湖历练任务", timeout=30.0, prefix="测试",
        signature_key=lambda items, img: "",
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False)
    assert ok is False
    assert len(clicks) == fw.STALL_RECHECK_MAX
    assert "寻路停滞" in info
    assert any("已补点任务链接" in m for _lv, m in logs)


def test_stall_veto_handler_suppresses_reclick(monkeypatch):
    """stall_veto_handler 返回 True：站定属任务状态机正常等待，不补点。

    名望子任务状态机（五庄封印/灵力镐/天宫奇遇/沙都修罗/传音石）在
    等到达/结果期间 extras 返回 False，通用补点会与其打架；通过 veto
    回调豁免后看门狗不补点、不提前结束跟踪。
    """
    clock = _prep(monkeypatch, panel_present=True)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([("五庄封印[山河名望]",
                                       [20, 230, 200, 254], 0.99)],
                                     np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "ocr_task_block_zoom",
                        lambda _img: [])
    monkeypatch.setattr(fw.task_tracker, "task_block_region",
                        lambda img_np: None)
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax=0: list(items))
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    task = {"title": "山河名望[山河名望]", "lines": [], "text": ""}
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: task)
    clicks = []
    monkeypatch.setattr(fw.task_tracker, "track_task",
                        lambda *a, **k: clicks.append(clock.t) or (True, "已点击"))
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(fw, "_confirm_task_gone", lambda *a, **k: False)
    monkeypatch.setattr(fw, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(fw, "log", lambda *a, **k: None)

    class _Still:
        def reset(self):
            pass

        def seconds(self, img):
            return 16.0

    monkeypatch.setattr(fw, "PositionStillness", _Still)
    veto_calls = []

    def _veto(win, items, img_np, img=None):
        veto_calls.append([t for t, _r, _s in items])
        return True

    ok, info = fw.follow_task(
        _Win(), "山河名望", timeout=1.0, prefix="名望",
        signature_key=lambda items, img: "",
        stall_veto_handler=_veto,
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False)
    assert ok is False and "超时" in info
    assert clicks == []
    assert veto_calls and veto_calls[0] == ["五庄封印[山河名望]"]
