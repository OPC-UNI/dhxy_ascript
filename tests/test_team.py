"""team.py：队伍身份帧分类与复核（2026-11-05 队长面板单帧误判非队长修复）。

验证点：
- 帧内贴解散队伍模板 → leader（分数达标且高于离开分）
- 帧内贴离开队伍模板 → member（真实按钮高分，不受解散模板弱误匹配影响）
- 无按钮帧 → unclear（不算确定性非队长，须走「队长无法判定」瞬态路径）
- unclear 复核：复核帧命中即改判；复核帧无面板信号即停（不空转）
- member 离开分 ≥0.9 直接采信不复核；弱 member 触发复核
"""
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from ascript.windows.system import R

from src.device import team

FRAME_W, FRAME_H = 1378, 831


def _frame(rgb=False):
    """合成噪声帧（尺寸同游戏窗口；RGB 转 PIL）。"""
    r = np.random.default_rng(20261105)
    arr = r.integers(0, 256, (FRAME_H, FRAME_W, 3), dtype=np.uint8)
    return Image.fromarray(arr)


def _paste_tpl(frame, icon, x, y, alpha=1.0):
    """把 res/img 模板（RGBA）以给定不透明度贴入 PIL 帧，返回新帧。"""
    tpl = Image.open(R.img(icon)).convert("RGBA")
    if alpha < 1.0:
        a = tpl.split()[3].point(lambda v: int(v * alpha))
        tpl.putalpha(a)
    out = frame.copy()
    out.paste(tpl, (x, y), tpl)
    return out


def _classify_with(icon, x=600, y=520):
    frame = _paste_tpl(_frame(), icon, x, y)
    return team._classify_leader_frame(frame)


# ---- 帧分类 ----


# ---- 复核 ----

class _SeqWin:
    """按序返回预置帧的假窗口。"""

    def __init__(self, frames):
        self.frames = list(frames)
        self.i = 0

    def capture(self, force_activate=False):
        if self.i >= len(self.frames):
            return self.frames[-1]
        img = self.frames[self.i]
        self.i += 1
        return img


def _panel_flag_frame(button_icon=None):
    """含队伍面板标志（duiwumianban）的帧；button_icon 非空时贴按钮。"""
    frame = _paste_tpl(_frame(), "duiwumianban.png", 500, 260)
    if button_icon:
        frame = _paste_tpl(frame, button_icon, 600, 520)
    return frame


# ---- _confirm_leader_kind 触发规则 ----

def test_confirm_unclear_triggers_recheck(monkeypatch):
    monkeypatch.setattr(team.time, "sleep", lambda _s: None)
    win = _SeqWin([_panel_flag_frame("jiesanduiwu.png")])
    kind, _scores = team._confirm_leader_kind(win, "unclear", (0.5, 0.4))
    assert kind == "leader"


# ---- 确定性非队长判定口径 ----


# ---- 自动归队（todo1：轮回司判定与 maybe_rejoin） ----


# ---- 组号归队（rejoin_from_away：暂离不限于轮回司，2026-11-07 用户要求） ----


# ---- 自动创建队伍（修罗/五倍开关默认关：未组队点组队菜单「创建队伍」） ----

def _mock_create_env(monkeypatch, menu_in_team=False, tpl_exists=True,
                     find_pt=(120, 300), panel_results=None):
    """搭 ensure_team_created 的桩环境，返回记录器 dict。"""
    env = {"clicked": [], "menu_closed": 0, "panel_closed": 0}
    monkeypatch.setattr(team, "_ensure_menu_open",
                        lambda win: (True, _frame()))
    monkeypatch.setattr(team, "_has_duiwuxinxi",
                        lambda img: menu_in_team)
    monkeypatch.setattr(team, "_close_menu",
                        lambda win: env.__setitem__("menu_closed", env["menu_closed"] + 1)
                        or (True, "组队菜单已关闭"))
    monkeypatch.setattr(team, "_tpl_path",
                        lambda icon: Path(__file__) if tpl_exists
                        else Path("不存在_chuangjianduiwu.png"))
    monkeypatch.setattr(team.game_map, "find_template_in",
                        lambda img, icon, threshold=0.8: find_pt)
    monkeypatch.setattr(team, "human_click",
                        lambda win, x, y: env["clicked"].append((x, y)))
    monkeypatch.setattr(team, "_is_panel_open",
                        (lambda win: panel_results.pop(0))
                        if panel_results else (lambda win: False))
    monkeypatch.setattr(team, "close_team_panel",
                        lambda win: env.__setitem__("panel_closed", env["panel_closed"] + 1)
                        or (True, "队伍面板已关闭"))
    monkeypatch.setattr(team.time, "sleep", lambda s: None)
    return env


# ---- 自动创建并入队伍面板打开（2026-11-11 组号逻辑优化） ----


# ---- 归队按钮模板校准回归（2026-11-06 实测：目标帧 1.000 /
#      非目标帧 离开/解散按钮 0.825 / 纯噪声 0.134） ----

def _bgr_frame(seed=20261106):
    import cv2
    r = np.random.default_rng(seed)
    return r.integers(0, 256, (831, 1378, 3), dtype=np.uint8)


def _paste_bgr(bgr, icon, x, y):
    """把 res/img 模板（转 BGR）贴入 BGR 帧。"""
    import cv2
    img = Image.open(R.img(icon)).convert("RGB")
    tpl = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    out = bgr.copy()
    th, tw = tpl.shape[:2]
    out[y:y + th, x:x + tw] = tpl
    return out


def test_strip_templates_and_rejoin_from_strip(monkeypatch):
    """归队/条状区模板校准与点击归队（2026-12-22 实机帧贴图验证）。

    - 面板归队按钮不误匹配离开/解散按钮（既有 0.9 校准）
    - 条状区暂离/归队模板互不误命中；多个暂离模板全部检出
    - rejoin_from_strip 命中即点模板中心并轮询到按钮消失=已归队；
      无归队按钮不点击。
    """
    frame = _paste_bgr(_bgr_frame(), "likaiduiwu.png", 600, 500)
    frame = _paste_bgr(frame, "jiesanduiwu.png", 900, 500)
    score, _ = team.game_map.best_match_np(frame, team.ZUDUI_GUIDUI_ICON)
    assert score < team.GUIDUI_THRESHOLD
    base = _frame()
    zanli = _paste_tpl(base, team.ZUDUI_STRIP_ZANLI_ICON, 654, 116)
    zanli = _paste_tpl(zanli, team.ZUDUI_STRIP_ZANLI_ICON, 726, 116)
    hits = team.scan_strip_zanli(zanli)
    assert sorted((int(x), int(y)) for _s, x, y in hits) == [
        (660, 123), (732, 123)]
    assert team._strip_hits(zanli, team.ZUDUI_STRIP_GUIDUI_ICON) == []
    member = _paste_tpl(base, team.ZUDUI_STRIP_GUIDUI_ICON, 653, 116)
    assert team.scan_strip_zanli(member) == []
    clicks = []
    monkeypatch.setattr(team, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(team, "log", lambda *a, **k: None)
    monkeypatch.setattr(team.time, "sleep", lambda _s: None)
    seq = [member, base]

    class _Win:
        def capture(self, force_activate=False):
            return seq.pop(0) if seq else base

    handled, info = team.rejoin_from_strip(_Win())
    assert handled is True and info.startswith("已归队")
    assert clicks == [(659, 123)]
    clicks.clear()
    handled2, _info2 = team.rejoin_from_strip(_Win(), img=base)
    assert handled2 is False and clicks == []
    # maybe_rejoin（非队长自动归队）：条带 guidui 命中即点击、不开队伍面板；
    # 位置读取仍写 battle 位置缓存（洛阳城修理兜底数据源）；无命中不点击
    noted = []
    monkeypatch.setattr(team.game_map, "read_map_position",
                        lambda w, img=None: ("长安城", 10, 20))
    from src.device import battle as battle_mod
    monkeypatch.setattr(battle_mod, "note_map_position",
                        lambda pos: noted.append(pos))
    clicks.clear()
    seq2 = [member, base]

    class _Win2:
        def capture(self, force_activate=False):
            return seq2.pop(0) if seq2 else base

    handled, info = team.maybe_rejoin(_Win2(), prefix="[测试]")
    assert handled is True and info.startswith("已归队")
    assert clicks == [(659, 123)]
    assert noted == [("长安城", 10, 20)]
    clicks.clear()
    noted.clear()
    handled2, _info2 = team.maybe_rejoin(_Win2(), prefix="[测试]")
    assert handled2 is False and clicks == []
    assert noted == [("长安城", 10, 20)]  # 无归队按钮时位置缓存照常刷新
    # 模块常量开关关闭：回退旧轮回司面板链路（不读条带）
    monkeypatch.setattr(team, "STRIP_REJOIN_ENABLED", False)
    old_calls = []
    monkeypatch.setattr(
        team, "_maybe_rejoin_lunhuisi",
        lambda w, prefix="[组队]": old_calls.append(prefix)
        or (False, "不在轮回司"))
    assert team.maybe_rejoin(_Win2(), prefix="[测试]") == (False, "不在轮回司")
    assert old_calls == ["[测试]"]


# ---- todo2：暂离成员检测与请离（召回标记/请离队伍按钮） ----


# ---- todo2 任务流程：暂离计时账本与超时连踢 ----


def test_kick_one_name_verify_requires_name_gone_and_count_down(monkeypatch):
    """名字校验保守原则：名字消失且总数减少才成功（OCR 漏检/他人新暂离
    不误报假成功——假成功会移出账本重计 5 分钟）。"""
    monkeypatch.setattr(team, "_find_banner_rect",
                        lambda img: (1.0, (100, 100, 400, 200)))
    monkeypatch.setattr(team, "human_click", lambda win, x, y: None)
    monkeypatch.setattr(team.game_map, "find_template_in",
                        lambda img, icon, threshold=0.8:
                        (200, 300) if icon == team.ZUDUI_QINGLI_ICON else None)
    monkeypatch.setattr(team.time, "sleep", lambda _s: None)
    win = _SeqWin([_frame()])

    def _run(after_away, before):
        monkeypatch.setattr(team, "_away_member_indices",
                            lambda img: (after_away, None))
        return team._kick_one(win, 1, "甲", "女人", before)

    # 名字消失 + 总数减少 → 成功
    assert _run([], [(1, "甲", "女人")])[0]
    # 名字 OCR 漏检但总数未减 → 失败（保守，不误报假成功）
    assert not _run([(1, None, None)], [(1, "甲", "女人")])[0]
    # 同身份仍在（区域平移）→ 失败
    assert not _run([(2, "甲", "女人")], [(1, "甲", "女人")])[0]
    # 同名不同种族补位、总数未减 → 失败（种族精确排除）
    assert not _run([(1, "甲", "男人")], [(1, "甲", "女人")])[0]
    # 名字消失 + 总数减少（他人平移补位，种族不同）→ 成功
    assert _run([(2, "乙", "男人")], [(1, "甲", "女人"), (3, "乙", "男人")])[0]


# ---- 申请加入面板申请人行识别（_apply_rows）区域锚定（2026-11-07 10:25 教训） ----
# 「任务」场景文案被当申请人点击、误开领取对话框卡死流程。修复后扫描区
# 严格锚定面板标志模板匹配框：x ∈ [l, r]、申请人行仅取 y ∈ [b, b+300]，
# 超出区域文字一律视为误识别；表头校验条带 b-25..b 覆盖新模板（356x59）
# 内嵌表头行（名字/等级/族群/性别，模板内 y41-58）。

class _FakeFrame:
    size = (1378, 831)


def _apply_rows_with(monkeypatch, box, items):
    """替换 team.game_map.ocr_region 返回指定 items，记录实际请求区域。"""
    calls = []

    def stub(img, region):
        calls.append(region)
        return items, None

    monkeypatch.setattr(team.game_map, "ocr_region", stub)
    rows = team._apply_rows(_FakeFrame(), box)
    return calls, rows


def _apply_items_from_incident_screenshot():
    """2026-11-07 申请加入面板实测 OCR 行（模板框 [116,86,472,145]，1378x831 帧）。

    表头行内嵌模板底边（y127-147），申请人行在模板正下方（y158-178）；
    场景干扰：NPC 对话 x17-112（区域外）、面板按钮行 y445-473
    （b+300=445 之外）。
    """
    return [
        ("族群性别", (354, 128, 436, 147), 0.89),          # 表头（条带内）
        ("夜咏青灯@老北归", (177, 159, 271, 176), 0.99),    # 申请人名字
        ("3转120级", (302, 161, 358, 175), 1.0),           # 申请人等级
        ("魔", (371, 161, 386, 175), 0.97),                # 族群
        ("女", (413, 161, 426, 175), 1.0),                 # 性别
    ]


# ---- 诊断-测试申请加入（verify_apply_panel，只读） ----

class _FrameWin:
    def capture(self, force_activate=False):
        return Image.fromarray(np.zeros((831, 1378, 3), dtype=np.uint8))


class _FakeMatch:
    def __init__(self, confidence, rect):
        self.confidence = confidence
        self.rect = rect


# ---- 补人清空与一次补满缺口（2026-11-07 用户结论：缺 N 补 N、补满/全失败清空） ----

class _FakeTime:
    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _appl(uid, yc=168):
    return {"yc": yc, "name": uid, "id": uid, "rect": [177, yc - 10, 227, yc + 10]}


def _run_fill_loop(monkeypatch, max_allow, rows_seq, clear_log, fail_stub):
    """跑 _fill_team_loop：面板恒开、允许按钮恒命中、失败提示走 fail_stub。"""
    monkeypatch.setattr(team, "time", _FakeTime())
    monkeypatch.setattr(team, "log", lambda *a, **k: None)
    monkeypatch.setattr(team, "_apply_panel_flag", lambda img: [116, 86, 472, 145])
    it = iter(rows_seq)
    monkeypatch.setattr(team, "_apply_rows", lambda img, box: next(it))
    monkeypatch.setattr(team.game_map, "find_template", lambda *a, **k: (330, 458))
    monkeypatch.setattr(team.game_map, "ocr_region", lambda *a, **k: ([], None))
    monkeypatch.setattr(team, "_dialog_text_present", fail_stub)
    monkeypatch.setattr(team, "human_click", lambda *a, **k: None)
    monkeypatch.setattr(team, "_clear_apply_list",
                        lambda win, rows: clear_log.append(list(rows)) or "清空OK")
    win = _SeqWin([_frame()])
    ok, info = team._fill_team_loop(win, 5, max_allow)
    return ok, info, clear_log


# ---- 启动清场（clear_pending_apply）与队长判定申请态兜底（2026-11-07 22:03 教训） ----

def _run_clear_pending(monkeypatch, frames, tpl_seq, qingkong_pt=(330, 458)):
    """跑 clear_pending_apply：模板匹配结果按 tpl_seq 逐次消费。"""
    calls = {"tpl": [], "click": [], "leader": [], "close": []}
    monkeypatch.setattr(team, "log", lambda *a, **k: None)
    monkeypatch.setattr(team.time, "sleep", lambda s: None)
    monkeypatch.setattr(team, "record_leader_status",
                        lambda is_leader: calls["leader"].append(is_leader))
    monkeypatch.setattr(team, "human_click",
                        lambda win, x, y: calls["click"].append((x, y)))
    monkeypatch.setattr(team, "_close_apply_panel",
                        lambda win: calls["close"].append(1) or (True, "已关闭"))
    monkeypatch.setattr(team.game_map, "find_template",
                        lambda *a, **k: qingkong_pt)
    seq = list(tpl_seq)

    def fake_find_in(img, icon, threshold=0.8, region=None):
        calls["tpl"].append(icon)
        return seq.pop(0)

    monkeypatch.setattr(team.game_map, "find_template_in", fake_find_in)
    win = _SeqWin(frames)
    hit, info = team.clear_pending_apply(win)
    return hit, info, calls


def test_classify_leader_pending_apply_is_leader(monkeypatch):
    """面板打不开但 item2 在场：确定性队长，不得按「队长无法判定」停任务。"""
    monkeypatch.setattr(team, "_is_panel_open", lambda win: False)
    monkeypatch.setattr(team, "open_team_panel",
                        lambda win, **kw: (False, "组队菜单未打开"))
    monkeypatch.setattr(team, "record_leader_status", lambda is_leader: None)
    monkeypatch.setattr(team.game_map, "find_template_in",
                        lambda img, icon, threshold=0.8, region=None: (100, 100)
                        if icon == team.ZUDUI_ITEM2_ICON else None)
    kind, info = team.classify_leader_with_panel(_SeqWin([_frame()]))
    assert kind == "leader" and "申请待处理态" in info


def test_check_team_min_pending_apply_fallback_after_menu_fail(monkeypatch):
    """open_team_panel 因申请态打不开时重查 2 帧命中证据 → wait 确定性
    队长，不得返回「队长无法判定」（2026-11-07 日志 22:17 教训：item2
    动效抖动首帧漏检、菜单路径帧命中）。"""
    monkeypatch.setattr(team, "_is_panel_open", lambda win: False)
    monkeypatch.setattr(team, "open_team_panel",
                        lambda win, **kw: (False, "组队菜单未打开"))
    monkeypatch.setattr(team, "record_leader_status", lambda is_leader: None)
    calls = {"n": 0}

    def pending(img):
        calls["n"] += 1
        return calls["n"] >= 2  # 首帧漏检，兜底第 1 帧命中

    monkeypatch.setattr(team, "has_pending_apply", pending)
    win = _SeqWin([_frame()])
    status, info, _members = team.check_team_min(win, min_members=None)
    assert status == "wait" and "确定性队长" in info
    assert calls["n"] == 2  # 首帧漏检 + 兜底第 1 帧命中即返回


def test_check_team_min_excludes_away_member_from_count(monkeypatch):
    """暂离（召回标记）成员不计入在场人数（2026-12-18 教训）。

    5 人面板第 5 区域为离线/暂离队员时，游戏按在场 4 人判「队伍不足
    5 人」；人数判定须扣除暂离成员返回 wait（此前计为 5/5 误判 ready，
    监控循环空转「队伍已补齐」并反复重试领取被拒）。暂离列表由
    _auto_kick_overdue 同次扫描带回（走真实函数，覆盖末次扫描契约）。
    """
    away = [(4, "★斗战胜佛★", "男仙")]
    members = [("男魔", "飞升179"), ("男鬼", "飞升174"), ("女魔", "飞升150"),
               ("男人", "飞升197"), ("男仙", "飞升193")]
    monkeypatch.setattr(team, "_is_panel_open", lambda win: True)
    from src.device import tab_group
    monkeypatch.setattr(tab_group, "active", lambda: False)
    monkeypatch.setattr(team, "record_leader_status", lambda is_leader: None)
    monkeypatch.setattr(team, "_classify_leader_frame",
                        lambda img: ("leader", (0.99, 0.1)))
    monkeypatch.setattr(team, "_analyze_panel_frame",
                        lambda win, img: (True, members, len(members)))
    monkeypatch.setattr(team, "_away_member_indices", lambda img: (away, None))
    monkeypatch.setattr(team, "_track_away", lambda *a, **k: None)
    monkeypatch.setattr(team, "_overdue_away", lambda *a, **k: [])
    monkeypatch.setattr(team, "close_team_panel", lambda win: (True, "已关闭"))
    monkeypatch.setattr(team, "log", lambda *a, **k: None)
    win = _SeqWin([_frame()])
    status, info, _m = team.check_team_min(win, min_members=5, allow_kick=True)
    assert status == "wait"
    assert "队伍人数不足（4/5" in info
    assert "暂离" in info and "斗战胜佛" in info
    # 第 1 区域（队长）误报召回标记不扣人数：满 5 人仍判 ready
    monkeypatch.setattr(team, "_away_member_indices",
                        lambda img: ([(0, "队长", "男魔")], None))
    status2, _info2, _m2 = team.check_team_min(
        win, min_members=5, allow_kick=True)
    assert status2 == "ready"


# ---- 组队按钮搜索条带（2026-11-07 用户标定 900,737-1378,831） ----


# ---- 暂离身份匹配易混字符归一化（2026-11-09） ----


def test_away_identity_match_confusable_names():
    """特殊字符名 OCR 抖动（〃→”、ㄨ→×、ˉ→一）不拆成两个身份。"""
    assert team._away_identity_match("”忆×嚣魂一", "男鬼",
                                     "〃忆ㄨ嚣魂ˉ", "男鬼")
    assert not team._away_identity_match("”忆×嚣魂一", "男鬼",
                                         "〃忆ㄨ嚣魂ˉ", "女人")
