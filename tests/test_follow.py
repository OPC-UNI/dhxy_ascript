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


# ---- 静止判定的坐标复核（2026-12-15 实机：背景动画致看门狗失效） ----

def _animated_frame(n):
    """位置文字区像素逐帧变化的帧（模拟半透明标签背后的世界动画）。"""
    img = np.zeros((831, 1378, 3), np.uint8)
    x = 45 + (n * 7) % 150
    img[62:88, x:x + 12] = 255
    return img


def test_stall_watchdog_recovers_with_animated_position_hud(monkeypatch):
    """位置区背景动画（含闪烁帧）让像素恒判移动时，看门狗仍确认站定并补点。

    两部分契约：① 坐标读数持续变化（真在走路）→ 永不确认站定；
    ② 背景动画（含闪烁帧）让像素恒判移动时仍确认站定并补点。
    2026-12-15 实机：玄枢轶闻无对话框原地站定 2~2.5 分钟、五环龙宫
    站定 10 分钟无动作——旧 PositionStillness 对半透明位置标签背后的
    动画恒返回 0，看门狗永不触发。2026-12-18 客栈 蓬莱·瀛洲再实测：
    背景动画偶发一两帧像素相同，PositionStillness 返回 0.5s 仍>0 的
    「静止」，旧 _StillProbe 任一帧仍>0 就清移动计时 → 坐标复核永远
    等不到连续 15s，13:07:57 站定到 13:09:51 才报停滞（延迟 114s，
    3 次补点额度只用了 1 次就耗到 300s 超时）。每 4 帧插入一帧静止。
    """
    from src.device import dialog_common
    # ① 真在走路（坐标读数持续变化）→ 永不确认站定
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    walk = {"x": 100}

    def _walking_pos(*a, **k):
        walk["x"] += 3
        return ("洛阳城", walk["x"], 100)

    monkeypatch.setattr(fw.game_map, "read_map_position", _walking_pos)
    probe = fw._StillProbe(verify_after=15.0)
    worst = 0.0
    n = 0
    while clock.t < 1000.0 + 30.0:
        clock.t += 0.5
        n += 1
        worst = max(worst, probe.seconds(_animated_frame(n), win=object()))
    assert worst == 0.0
    # ② 背景动画站定：看门狗仍确认站定并补点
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
            # 背景动画闪烁：每 4 帧重复上一帧（单次 0.5s 像素静止帧，
            # 模拟蓬莱·瀛洲半透明位置标签背后云/雾动画的偶发静帧）
            idx = state["n"] - state["n"] // 4
            return _animated_frame(idx)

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


def test_inner_poll_items_identity_fresh_for_extras(monkeypatch):
    """行走中面板 OCR 结论复用窗口内，extras 收到的 items 每轮询仍须是
    新对象（性能规则 1：extras 链共享帧缓存以 id(items) 作「本轮询」键）。

    2026-12-18 实机：行走中 TrackGate 复用同一面板 OCR 结论对象
    （track_items 跨轮询同一对象），follow 旧改写直接把它透传给 extras，
    wubei 显形镜 _xj_frame/_xj_pos 缓存把跨轮询误判为同轮询——全屏帧与
    位置读数冻结数秒，被当作站定（地图门否决反复点寻路链接/半路用镜）。
    """
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(fw.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(fw.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(fw.app_utils, "track_walk_idle_seconds",
                        lambda: 999.0)
    monkeypatch.setattr(fw.debug_overlay, "set_phase", lambda *a: None)
    monkeypatch.setattr(fw.tab_group, "pass_active", False)
    monkeypatch.setattr(fw.tab_group, "active", lambda: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(fw, "is_in_battle", lambda w: False)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw, "log", lambda *a, **k: None)
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "abort_if_kicked", lambda *a, **k: False)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    title = ("测试[测试任务]", [20, 230, 190, 254], 0.99)
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([title],
                                     np.zeros((831, 1378, 3), np.uint8)))
    task = {"title": "测试[测试任务]",
            "lines": [("前往某处找甲", [23, 252, 219, 269], 0.99)],
            "text": "测试前往某处找甲"}
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax: list(items))
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title_: task if tasks else None)
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax", lambda img: 400)
    monkeypatch.setattr(fw.task_tracker, "task_signature",
                        lambda t: "测试|前往某处找甲")
    # TrackGate 在行走中复用面板 OCR 结论：恒返回同一 items 对象
    panel_items = [title, task["lines"][0]]

    class _Gate:
        def __init__(self, *a, **k):
            pass

        def ocr(self, img, **kwargs):
            return panel_items

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(fw.task_tracker, "TrackGate", _Gate)
    clicks = []
    monkeypatch.setattr(fw.task_tracker, "track_task",
                        lambda *a, **k: clicks.append(1) or (True, "已点击"))
    seen_items = []

    def _extras(win, items, img_np):
        seen_items.append(items)  # 持有引用：只存 id 会被内存复用误导
        return True  # 本帧已处理：短路线内层轮询

    state = {"n": 0}

    class _WalkingWin:
        def capture(self, force_activate=False):
            state["n"] += 1
            return _animated_frame(state["n"])

    ok, info = fw.follow_task(
        _WalkingWin(), "测试任务", timeout=2.0, prefix="测试",
        extra_dialog_handler=_extras, dialog_option_map={},
        dialog_option_index_map={}, known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        walk_track_skip=True, stall_recheck=False)
    assert not ok and "超时" in info and len(clicks) == 1
    assert len(seen_items) >= 3
    assert len(set(map(id, seen_items))) == len(seen_items)


def test_battle_across_deadline_waits_and_completes(monkeypatch):
    """战斗跨过跟踪超时点仍等待（战斗时间不计入超时），战后任务消失算完成。

    2026-12-22 名望沙都修罗教训：旧循环条件只看 deadline，战斗进行中
    deadline 到期即退出返回超时，任务完成信号丢失（第 5 次完成未计数）。
    现 battle_since 置位期间不退出，战后顺延 deadline 再判任务。
    """
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(fw, "log", lambda *a, **k: None)
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(fw, "dialog_ocr_skip", lambda img, win=None: True)
    monkeypatch.setattr(fw.tab_group, "pass_active", False)
    monkeypatch.setattr(fw.tab_group, "active", lambda: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(fw, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(fw, "is_in_battle", lambda w: False)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    task = {"title": "五环[五环]",
            "lines": [("去找大唐境内(223,21)武痴", None)], "text": "五环"}
    state = {"gone": False, "battle_until": 0.0}
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax=0: list(items))
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: None if state["gone"] else task)
    monkeypatch.setattr(fw.task_tracker, "task_signature",
                        lambda t: "五环五环|去找大唐境内武痴")
    monkeypatch.setattr(fw, "_confirm_task_gone",
                        lambda *a, **k: state["gone"])
    monkeypatch.setattr(fw, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    clicks = []

    def _track(win, title, **k):
        clicks.append(clock.t)
        state["battle_until"] = clock.t + 20.0  # 点击后开战 20s（超时 10s）
        return True, "已点击"

    monkeypatch.setattr(fw.task_tracker, "track_task", _track)

    def _is_battle_frame(img):
        if clock.t < state["battle_until"]:
            return True
        if state["battle_until"] > 0:
            state["gone"] = True  # 战斗结束：任务已完成，追踪面板消失
        return False

    monkeypatch.setattr(fw, "is_in_battle_frame", _is_battle_frame)
    ok, info = fw.follow_task(
        _Win(), "五环", timeout=10.0, prefix="五环",
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        stall_recheck=False)
    assert ok is True and "任务已从任务追踪中消失" in info
    assert len(clicks) == 1
    assert clock.t >= state["battle_until"]  # 等待到了战斗结束




def test_battle_end_transition_detects_next_target_without_gone_round(monkeypatch):
    """战斗结束当帧直接走正常轮询：多杀任务（抓鬼 7 杀）战后任务仍在
    追踪，同一帧检出签名变化（不再先做消失确认 OCR + 空转一轮）；
    战斗结束后短窗口强制面板 OCR，绕过 2s 节奏上限（2026-12-26 实测
    战斗结束→点击追踪 5s）。"""
    from src.device import dialog_common
    clock = _Clock()
    monkeypatch.setattr(fw, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(fw, "log", lambda *a, **k: None)
    monkeypatch.setattr(fw, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(fw, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(fw, "dialog_ocr_skip", lambda img, win=None: True)
    monkeypatch.setattr(fw.tab_group, "pass_active", False)
    monkeypatch.setattr(fw.tab_group, "active", lambda: False)
    monkeypatch.setattr(fw.tab_group, "on_leader_screen", lambda win: True)
    state = {"battle_until": None, "update_at": None, "gone": False,
             "clicks": [], "confirms": [], "force": [], "gate_calls": []}
    monkeypatch.setattr(fw, "battle_watch_in_battle",
                        lambda: state["battle_until"] is not None
                        and clock.t < state["battle_until"])
    monkeypatch.setattr(fw, "is_in_battle", lambda w: False)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(fw.game_map, "ocr_region",
                        lambda img, region:
                        ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "ocr_follow",
                        lambda img: ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(fw.task_tracker, "group_tasks",
                        lambda items, xmax=0: list(items))
    monkeypatch.setattr(fw.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    task = {"title": "抓鬼任务[常规玩法]",
            "lines": [("x", [10, 240, 120, 260], 0.9)], "text": "抓鬼"}
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: None if state["gone"] else task)

    class _Gate:
        region = (0, 227, 240, 557)

        def __init__(self, *a, **k):
            pass

        def ocr(self, img, force=False, **kwargs):
            state["gate_calls"].append(clock.t)
            state["force"].append(force)
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(fw.task_tracker, "TrackGate", _Gate)

    def _sig(items, img_np):
        if state["update_at"] is not None \
                and clock.t >= state["update_at"]:
            return "新目标亥时三刻山鬼"
        return "已点击目标辰时三刻野鬼"

    real_confirm = fw._confirm_task_gone

    def _confirm(*_a, **k):
        state["confirms"].append(clock.t)
        return state["gone"]

    monkeypatch.setattr(fw, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(fw, "_task_gone_dialog_guard",
                        lambda *a, **k: False)

    def _track(win, title, **k):
        state["clicks"].append(clock.t)
        if len(state["clicks"]) == 1:
            state["battle_until"] = clock.t + 20.0
            state["update_at"] = state["battle_until"] + 0.6
        else:
            state["gone"] = True
        return True, "已点击"

    monkeypatch.setattr(fw.task_tracker, "track_task", _track)
    seq = {"n": 0}

    class _AnimWin:
        def capture(self, force_activate=False):
            seq["n"] += 1
            arr = np.zeros((831, 1378, 3), np.uint8)
            arr[0, 0] = seq["n"] % 250  # 世界动画：帧不全等
            return arr

    ok, info = fw.follow_task(
        _AnimWin(), "抓鬼任务", timeout=60.0, prefix="抓鬼",
        dialog_option_map={}, dialog_option_index_map={},
        known_green_options=(), skip_texts={},
        story_dialog_dismiss=False, dialog_tpl_gate=False,
        stall_recheck=False, signature_key=_sig, signature_ratio=0.9,
        task_gone_polls=2)
    assert ok is True and "任务已从任务追踪中消失" in info
    assert len(state["clicks"]) == 2
    battle_end = state["battle_until"]
    # 战后首帧直接正常轮询（多杀下一目标），不先做消失确认
    assert all(t >= state["clicks"][1] for t in state["confirms"])
    # 战斗结束 → 点击新目标：旧逻辑 ≥4s（消失确认 OCR + 0.5s 空转 +
    # 2s 节奏上限）；现在 ≤2s（首帧旧签名 + 强制刷新一帧 + 确认）
    assert state["clicks"][1] - battle_end <= 2.0
    assert any(state["force"])  # 战后窗口内面板 OCR 走强制刷新

    # 消失确认首轮复用同帧面板 OCR 证据（first_items=...）：不再重复区域
    # OCR；任务行仍在则立刻判仍在，无任务行则计入首轮消失证据
    monkeypatch.setattr(fw, "_task_gone_region",
                        lambda img_np: (0, 0, 100, 100))
    monkeypatch.setattr(fw, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(fw, "is_in_battle_frame", lambda img: False)
    calls = []
    monkeypatch.setattr(fw.game_map, "ocr_regions",
                        lambda img, regions: calls.append(regions) or ([], None))
    find_task = {"fn": lambda tasks, title: None}
    monkeypatch.setattr(fw.task_tracker, "find_task",
                        lambda tasks, title: find_task["fn"](tasks, title))
    find_task["fn"] = lambda tasks, title: task if any(
        "抓鬼任务" in t for t, _r, _s in tasks) else None
    win = _Win()
    seen = [("抓鬼任务[常规玩法]", [10, 240, 120, 260], 0.9)]
    assert real_confirm(
        win, "抓鬼任务", first_img=win.capture(), polls=1,
        check_occluders=False, first_items=seen) is False
    assert calls == []
    find_task["fn"] = lambda tasks, title: None
    assert real_confirm(
        win, "抓鬼任务", first_img=win.capture(), polls=1,
        check_occluders=False,
        first_items=[("无关行", [10, 240, 120, 260], 0.9)]) is True
    assert calls == []
