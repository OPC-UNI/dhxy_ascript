"""xuanshu.py：任务签名相似判定（follow 轮询防抖核心）、
任务消失弹窗守卫（2026-10-31 客栈奇遇弹窗遗留教训）与
钓鱼小游戏接入（2026-11-10，复用客栈破除封印闭环）。"""
import time
from pathlib import Path

from PIL import Image

from src.device import dialog_common
from src.tasks import xuanshu
from src.minigames import chuyijuebao
from src.workflows import follow as engine

from .conftest import make_minimap_window_pil


class _GuardWin:
    def __init__(self, img=Image.new("RGB", (60, 60))):
        self.img = img

    def capture(self, force_activate=False):
        return self.img


# ---- 红色杂气团块检测（打包版用户反馈「杂气多时点不完」的修复：超面积团块拆分） ----
def _qi_region(w=900, h=585):
    """QI_REGION 尺寸的黑色 RGB 帧（BGR 全 0）。"""
    import numpy as np
    return np.zeros((h, w, 3), np.uint8)


def _red_dot(f, cx, cy, r):
    """在区域帧上画红色实心圆（RGB 帧 → R=220,G=30,B=30）。"""
    import cv2
    cv2.circle(f, (int(cx), int(cy)), int(r), (220, 30, 30), -1)


# ---- 锄遗聚宝批量极速连点（杂气走到石头即消失：吞吐优先） ----
def _fake_find_template_always_present():
    """start 检查（第 1 次调用）返回 None（无开始按钮），主图检查恒在。"""
    n = {"n": 0}
    def _find(*a, **k):
        n["n"] += 1
        return None if n["n"] == 1 else (1, 1)
    return _find


# ---- 面板标题条带检测（客栈玄石探秘入口，2026-11-16 实机标定） ----
def _frame_with_title(x, y, w=1378, h=831, seed=7):
    """噪声背景帧上贴入真实标题模板（返回 (帧, 模板左上角坐标)）。"""
    import cv2
    import numpy as np
    from ascript.windows.system import R
    frame = np.random.default_rng(seed).integers(0, 256, (h, w, 3),
                                                 dtype=np.uint8)
    tpl = cv2.imdecode(np.fromfile(R.img(chuyijuebao.CHUYIJUEBAO_ICON),
                                   dtype=np.uint8), cv2.IMREAD_COLOR)
    frame[y:y + tpl.shape[0], x:x + tpl.shape[1]] = tpl
    return frame


# ---- 钓鱼小游戏（2026-11-10：与客栈破除封印同款窗口，仅标题模板不同）----


# ---- 领取链路危险选项过滤（2026-11-10 玄枢轶闻实测） ----

def test_click_green_option_filters_abandon(monkeypatch):
    """放弃类选项永不参与候选。

    「放弃本次玄枢轶闻任务」与「领取玄枢轶闻」「玄枢轶闻」互为子串：
    搜「领取玄枢轶闻」时 0.8 模糊匹配命中「玄枢轶闻」与放弃行，搜
    「玄枢轶闻」时子串直配命中放弃行（2026-11-10 日志实测 3 次误点，
    放弃会丢掉已领取任务）。包装层先剔除放弃行再交给共享实现。
    """
    seen = {}
    monkeypatch.setattr(
        dialog_common, "_click_green_option_once",
        lambda win, items, img_np, text, prefix="": seen.update(
            items=items, text=text, prefix=prefix) or True)
    items = [("放弃本次玄枢轶闻任务", [500, 450, 640, 470], 0.99),
             ("玄枢轶闻", [450, 420, 530, 440], 0.99)]
    assert dialog_common.click_green_option_safe(
        None, items, None, "领取玄枢轶闻", "玄枢轶闻")
    assert [t for t, _, _ in seen["items"]] == ["玄枢轶闻"]
    assert seen["text"] == "领取玄枢轶闻"
    assert seen["prefix"] == "玄枢轶闻"


# ---- 任务消失确认：面板缺席即任务结束（用户 2026-11-12 规则） ----
class _GoneClock:
    """可控时钟：sleep 推进虚拟时间，time/perf_counter 返回虚拟时间。"""

    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def perf_counter(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


def _patch_gone_env(monkeypatch, region, occluded=False):
    """装配 _confirm_task_gone 依赖。

    region=None 模拟标题条未命中；occluded 为遮挡负条件桩结果。
    """
    clock = _GoneClock()
    ocr_calls = []
    logs = []
    close_calls = []

    monkeypatch.setattr(engine, "time", clock)
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "_task_gone_region", lambda img_np: region)
    monkeypatch.setattr(engine, "_task_gone_occluded",
                        lambda img, bgr=None: occluded)
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.game_map, "ocr_regions",
                        lambda img, regions: ocr_calls.append(1) or ([], None))
    monkeypatch.setattr(engine, "close_scene_panels",
                        lambda win, prefix="", quiet=False:
                        close_calls.append(prefix))
    monkeypatch.setattr(engine, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    return ocr_calls, logs, close_calls


def test_confirm_task_gone_panel_missing_rules(monkeypatch):
    """面板缺席即判任务结束（用户 2026-11-12 规则）；但其它大面板在场
    （背包/地图/队伍/对话框）盖住追踪面板时不判完成（防「被盖住」误判，
    证据帧照常 OCR，遮挡只在判定帧检查）。遮挡帧有限次主动关闭遮挡面板，
    关掉后下一轮确认通过（2026-12-21 锄遗聚宝误开小地图卡死 70s 教训）。"""
    ocr_calls, logs, close_calls = _patch_gone_env(monkeypatch, region=None)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is True
    assert ocr_calls  # 回退静态条带采集证据
    assert any("追踪面板不在场，按任务消失判定" in m for m, _ in logs)
    assert close_calls == []

    ocr_calls, logs, close_calls = _patch_gone_env(
        monkeypatch, region=None, occluded=True)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is False
    assert ocr_calls  # 证据帧照常 OCR
    assert any("被遮挡" in m for m, _ in logs)
    assert len(close_calls) == engine.TASK_GONE_OCCLUDER_CLOSE_MAX

    # 遮挡面板被主动关闭后消失 → 本轮确认通过（不再空转）
    state = {"occluded": True}
    ocr_calls, logs, close_calls = _patch_gone_env(
        monkeypatch, region=None, occluded=True)
    monkeypatch.setattr(engine, "_task_gone_occluded",
                        lambda img, bgr=None: state["occluded"])

    def _close(win, prefix="", quiet=False):
        close_calls.append(prefix)
        state["occluded"] = False

    monkeypatch.setattr(engine, "close_scene_panels", _close)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is True
    assert len(close_calls) == 1


# ---- 寻路期低对比复核（2026-11-19 修罗走路误判完成教训） ----


# ---- follow 战斗结束转换：动画间隙不得消费 was_battle（2026-11-11） ----


# ---- follow 战斗结束回调：须先于任务消失确认（修罗战斗失败，2026-11-14） ----


# ---- 任务消失确认：面板缺席即任务结束（用户 2026-11-12 规则） ----
def _patch_follow_minimal(monkeypatch, confirms):
    """装配 follow_task 最小环境：任务从未出现在面板，首个确认即返回。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    def _confirm(win, title, fb=(), first_img=None, polls=2, **kwargs):
        confirms.append(kwargs)
        return True

    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(engine, "tab_group", type(
        "T", (), {"pass_active": False, "active": staticmethod(lambda: False)}))
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([], None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: [])
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: None)
    monkeypatch.setattr(engine, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    return _Win()


# ---- follow 点击尝试失败但任务已完成：按完成返回（2026-11-13） ----
def _patch_follow_track_fail(monkeypatch, gone_ok):
    """装配 follow_task：任务在面板 → track_task 失败（完成过渡帧标题/
    内容仍在、绿字链接已消失，点不到绿字）→ _confirm_task_gone 结论由
    gone_ok 决定。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    task = {"title": "常规玩法", "lines": [("前往大理寺墙外附近寻", None)],
            "text": "常规玩法"}
    calls = {"confirm": 0}
    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(engine, "tab_group", type(
        "T", (), {"pass_active": False, "active": staticmethod(lambda: False)}))
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([("常规玩法[每日]", [10, 240, 180, 258],
                                       0.99)], None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: items)
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: task)
    monkeypatch.setattr(engine.task_tracker, "task_signature",
                        lambda t: "常规玩法|前往大理寺墙外附近寻")
    monkeypatch.setattr(engine.task_tracker, "track_task",
                        lambda win, title, **k:
                        (False, "任务追踪中未找到「常规玩法」"))

    def _confirm(*a, **k):
        calls["confirm"] += 1
        return gone_ok

    monkeypatch.setattr(engine, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    return _Win(), calls


# ---- 面板缺席时的遮挡负条件（用户 2026-11-12 规则配套） ----
def test_task_gone_occluded_dialog_not_occluder(monkeypatch):
    """标准对话框不算遮挡（用户 2026-11-12 确认：对话框不挡追踪面板）。

    对话框在场时面板照样可读，面板缺席即任务结束——把对话框当遮挡会
    让已完成任务卡在消失确认循环里空转（15:03 实测空转到 300s 超时）。
    遮挡名单只剩背包/世界地图/小地图/组号队伍面板。
    """
    calls = []
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda img, icon, **k: calls.append(icon) or None)
    monkeypatch.setattr(engine.tab_group, "active", lambda: False)
    assert engine._task_gone_occluded(Image.new("RGB", (1378, 831))) is False
    assert len(calls) == 3  # 仅查背包/世界地图/小地图三个模板

    # 小地图遮挡要求窗口结构校验（底部筛选行 5 勾选框齐全）：
    # 关闭按钮模板在世界画面误检不算遮挡，真实小地图窗口才算
    mini_icon = xuanshu.game_map.MINI_MAP_OPEN_ICON
    monkeypatch.setattr(
        xuanshu.game_map, "match_frame_np",
        lambda img, icon, **k: (900, 200) if icon == mini_icon else None)
    assert engine._task_gone_occluded(Image.new("RGB", (1378, 831))) is False
    assert engine._task_gone_occluded(make_minimap_window_pil()) is True


# ---- 领取链路的「世界点击」防护（2026-11-13 用户实机） ----
# 现象：玄枢轶闻回到领取点附近后又走到 [117,136]、本轮领取失败，下一轮
# 走回领取点才领到。原因是寻路未停稳时点领取按钮/缓存选项，点击落到游戏
# 世界（既重新指定目的地又把对话框关掉）。两道门：站定确认 + 缓存选项
# 点击前同帧对话框模板复检。

def _pos_frame(offset):
    """位置文字区带白色方块的地图帧（offset 变化=人物在走）。"""
    import numpy as np
    arr = np.zeros((831, 1378, 3), dtype="uint8")
    l, t = 45, 60
    arr[t:t + 20, l + (offset % 150):l + (offset % 150) + 10] = 255
    return Image.fromarray(arr)


class _MoveWin:
    """按序返回帧的假窗口（帧序列代表位置区像素变化）。"""

    def __init__(self, frames):
        self.frames = frames
        self.i = 0

    def capture(self, force_activate=False):
        img = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return img


def test_cached_option_click_blocked_when_dialog_closed(monkeypatch):
    """渲染等待（0.3s）内对话框关闭：点击前复检不通过 → 不点缓存坐标
    （同一点击会落在游戏世界把人物带走），清缓存回退识别路径。"""
    clock = _GoneClock()
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(dialog_common.app_utils, "high_perf_on", lambda: True)
    monkeypatch.setattr(dialog_common.app_utils, "fixed_pos_get",
                        lambda key, win: (490, 427))
    cleared = []
    monkeypatch.setattr(dialog_common.app_utils, "fixed_pos_clear",
                        lambda key: cleared.append(key))
    monkeypatch.setattr(dialog_common, "_wait_option_visible", lambda *a, **k: True)
    monkeypatch.setattr(dialog_common, "_dialog_option_visible_now",
                        lambda win, text: False)
    clicks = []
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda *a, **k: clicks.append(a))
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: ([], None))
    logs = []
    monkeypatch.setattr(dialog_common, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))

    ok, _info = dialog_common.click_dialog_green_option(_GuardWin(), "玄枢轶闻")
    assert ok is False
    assert clicks == []                      # 没有点到世界
    assert cleared == ["option_玄枢轶闻"]     # 缓存作废，下轮回退识别
    assert any("复检" in m for m, _ in logs)


# ---- 跨地图传送后的地图清理（2026-11-15 用户实机） ----
# 现象：不在洛阳城时经世界地图 → 洛阳 → 小地图点任务点，游戏用飞行旗
# 传送、小地图随传送自关；关闭动画期间仍能双帧匹配到渐隐帧，此时主动
# 点关闭按钮落到游戏世界——取消寻路、把人物从领取点带走 → 站定门超时
# 或错误位置点到「任务」浮标，领取失败。当日实测：点了关闭的 5 个跨地图
# 轮全失败、没点（小地图已自关）的 2 轮全成功。修复：跨地图轮只等自关，
# 城内轮才主动关。


def _patch_navigate_env(monkeypatch, pos, calls):
    """装配 navigate_to_task 寻路段依赖（到达桩失败返回，不触达领取段）。"""
    monkeypatch.setattr(xuanshu, "time", _GoneClock())
    monkeypatch.setattr(xuanshu, "is_in_battle", lambda win: False)
    monkeypatch.setattr(xuanshu, "close_scene_panels",
                        lambda win, *a, **k: calls.append("close_panels"))
    monkeypatch.setattr(xuanshu, "human_click",
                        lambda win, x, y: calls.append("click_map_point"))
    monkeypatch.setattr(xuanshu.game_map, "read_map_position", lambda win: pos)
    monkeypatch.setattr(xuanshu.game_map, "open_mini_map", lambda win: (True, "ok"))
    monkeypatch.setattr(xuanshu.game_map, "open_mini_map_by_name",
                        lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(xuanshu.game_map, "is_mini_map_open", lambda win: False)
    monkeypatch.setattr(xuanshu.game_map, "close_mini_map",
                        lambda *a, **k: calls.append("close_mini_map"))
    monkeypatch.setattr(xuanshu, "wait_arrive", lambda win: (False, "到达桩未完成"))


# ---- 战斗结束补点恢复（battle_resume_reclick，五环 2026-11-14 用户规则） ----
# 五环点任务链接发起的自动寻路会被战斗打断：正常情况胜利推进使子目标
# 链接变化、follow 点新链接；异常情况（战败「你输了」/遭遇战打断后未
# 恢复）战斗结束但签名不变，旧实现会空等到跟踪超时。开启后战斗线程
# 确认结束起宽限 BATTLE_RECLICK_GRACE 秒等面板更新，仍未变化且人物
# 连续站定 BATTLE_RECLICK_STILL 秒时补点任务链接重新寻路（重新进入
# 战斗），每次战斗结束至多 BATTLE_RECLICK_MAX 次。

class _StaticWin:
    """固定像素帧的窗口桩（位置区不变 = 人物站定）。"""

    def __init__(self):
        self.img = _pos_frame(0)

    def capture(self, force_activate=False):
        return self.img


class _MovingWin:
    """逐次生成位置区移动方块的窗口桩（人物在走，站定计时不累积）。"""

    def __init__(self):
        self.n = 0

    def capture(self, force_activate=False):
        self.n += 1
        return _pos_frame(self.n * 20)


def _patch_follow_reclick_env(monkeypatch, battle_seq):
    """装配 follow_task 战后补点场景：固定任务签名 + 战斗帧序列。

    battle_seq：内层轮询按序消费的战斗帧布尔序列（耗尽后恒 False）。
    返回 (clock, clicks, state)：clicks 记录 track_task 调用时刻，
    state["done"] 在第二次点击（补点）后置位，随后 find_task 判任务
    消失让 follow 走完成路径返回。
    """
    import numpy as np
    clock = _GoneClock()
    state = {"done": False}
    clicks = []
    battle = {"n": 0}
    task = {"title": "五环[五环]",
            "lines": [("去找大唐境内(223,21)武痴", None)], "text": "五环"}

    def _is_battle_frame(img):
        n = battle["n"]
        battle["n"] += 1
        return battle_seq[n] if n < len(battle_seq) else False

    def _track(win, title, **k):
        clicks.append(clock.t)
        if len(clicks) >= 2:
            state["done"] = True
        return True, "已点击"

    monkeypatch.setattr(engine, "time", clock)
    # PositionStillness 的时间取 dialog_common 模块命名空间（站定计时与
    # 假时钟同源，否则真实时间差恒 ~0 永不满足站定时长）
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame", _is_battle_frame)
    # 组号模块整体打桩（不触发真实的 Tab 枚举/切 Tab 链路）
    monkeypatch.setattr(engine, "tab_group", type(
        "T", (), {"pass_active": False,
                  "active": staticmethod(lambda: False),
                  "on_leader_screen": staticmethod(lambda win: True),
                  "note_off_leader": staticmethod(lambda *a: None)}))
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([], None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: items)
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: None if state["done"] else task)
    monkeypatch.setattr(engine.task_tracker, "task_signature",
                        lambda t: "五环五环|去找大唐境内武痴")
    monkeypatch.setattr(engine.task_tracker, "track_task", _track)
    monkeypatch.setattr(engine.task_tracker, "track_content_region",
                        lambda img_np: None)
    monkeypatch.setattr(engine.game_map, "ocr_region",
                        lambda img, region: ([], np.zeros_like(np.asarray(img))))
    monkeypatch.setattr(engine, "dialog_ocr_skip", lambda img, win=None: True)
    monkeypatch.setattr(engine, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(engine, "_confirm_task_gone",
                        lambda *a, **k: state["done"])
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    monkeypatch.setattr(engine, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(engine.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(engine.debug_overlay, "set_phase", lambda *a: None)
    return clock, clicks, state


def test_follow_battle_end_reclick_when_task_unchanged(monkeypatch):
    """战斗结束、任务签名不变且人物站定 → 宽限期后补点任务链接恢复寻路。

    用户 2026-11-14 规则：异常情况（战败/遭遇战打断寻路）战斗结束后
    寻路没有变，也需要点击重新寻路重新进入战斗。
    """
    win = _StaticWin()
    clock, clicks, _state = _patch_follow_reclick_env(
        monkeypatch, [True] * 4)
    ok, info = engine.follow_task(win, "五环", timeout=60,
                                  prefix="五环", battle_resume_reclick=True)
    assert ok is True, info
    assert len(clicks) == 2, f"应补点一次：{clicks}"
    # 内层首轮 t=0.5 起为战斗帧，4 轮后 t=2.5 战斗线程确认结束；
    # 补点须在宽限期之后（等胜利推进的面板更新）
    assert clicks[1] >= 2.5 + engine.BATTLE_RECLICK_GRACE - 1e-9


# ---- 领取前站定门（2026-12-20 洛阳城位置标签背景纹理动画卡死教训） ----
# 位置区像素恒变化（屋顶纹理微动）但人物坐标不变：旧纯像素判定每轮
# 超时卡死。WalkGuard 像素判移动 ≥3s 后用地图坐标 OCR 复核，两次读数
# 一致即放行站定；坐标在变（真移动）仍必须超时拒绝，不得点领取。

class _NoisePosWin:
    """位置区逐帧变化的窗口桩（背景纹理微动）。"""

    def __init__(self):
        self.n = 0

    def capture(self, force_activate=False):
        import numpy as np
        self.n += 1
        rng = np.random.default_rng(self.n)
        return Image.fromarray(rng.integers(0, 256, (120, 300, 3), np.uint8))


def test_wait_claim_still_coordinate_review(monkeypatch):
    """背景动画像素误判 → 坐标两次一致放行站定；坐标在变 → 超时拒绝。"""
    clock = _GoneClock()
    monkeypatch.setattr(xuanshu, "time", clock)
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(dialog_common.app_utils, "track_walk_idle_seconds",
                        lambda: 1e9)
    monkeypatch.setattr(xuanshu.game_map, "read_map_position",
                        lambda win, img=None: ("洛阳城", 91, 123))
    ok, info = xuanshu._wait_claim_still(_NoisePosWin())
    assert ok is True and info == "人物已站定"
    assert clock.t <= xuanshu.CLAIM_STILL_TIMEOUT

    clock2 = _GoneClock()
    monkeypatch.setattr(xuanshu, "time", clock2)
    monkeypatch.setattr(dialog_common, "time", clock2)
    n = {"x": 90}

    def moving_pos(win, img=None):
        n["x"] += 1
        return ("洛阳城", n["x"], 123)

    monkeypatch.setattr(xuanshu.game_map, "read_map_position", moving_pos)
    ok, info = xuanshu._wait_claim_still(_NoisePosWin())
    assert ok is False and "未站定" in info
    # 已确认站定坐标后背景动画仍让像素逐帧变化：保持站定不振荡（2026-12-23
    # 双窗口单行残留对话卡死——旧实现确认后 reset 像素基线，下一拍又判移动，
    # 盲帧宽限计时被反复清零）；坐标变化才作废站定基准回到移动判定。
    from src.device.dialog_common import WalkGuard
    clock3 = _GoneClock()
    monkeypatch.setattr(dialog_common, "time", clock3)
    monkeypatch.setattr(dialog_common.app_utils, "track_walk_idle_seconds",
                        lambda: 1e9)
    monkeypatch.setattr(dialog_common.game_map, "read_map_position",
                        lambda win, img=None: ("女儿国", 118, 110))
    wg = WalkGuard()
    anim = _NoisePosWin()
    seq = []
    for _ in range(24):  # 每拍 0.3s → 7.2s
        seq.append(wg.walking(anim))
        clock3.sleep(0.3)
    assert seq[-1] is False and wg._standing_pos == ("女儿国", 118, 110)
    assert seq[-4:] == [False, False, False, False]  # 连续站定不振荡
    monkeypatch.setattr(dialog_common.game_map, "read_map_position",
                        lambda win, img=None: ("女儿国", 119, 110))
    clock3.sleep(0.6)
    assert wg.walking(anim) is True
    assert wg._standing_pos is None


