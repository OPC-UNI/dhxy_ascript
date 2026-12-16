# -*- coding: utf-8 -*-
"""300环（江湖历练）任务核心路径单测。

只覆盖三件事：
1. 任务栏状态判定（有环数标记=续跑，无标记=领取）；
2. 按状态选择萧举人对话框选项；
3. 萧举人对话框无标准边框，立绘模板门控（低分帧不 OCR）。
"""
import numpy as np
import pytest
import time

from src.tasks import sanbaihuan as sb


class _Clock:
    def __init__(self, t0=1000.0):
        self.t = t0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _Win:
    def capture(self, force_activate=False):
        return object()


# ---- 日常活动页状态判定 ----

def test_chain_state_classification():
    # 用户 2026-11-26 实机「运行中」帧：分组计数 [2]，子行多出当前环
    # 任务「见多识广」，追踪面板有「见多识广[江湖历练任务]」
    assert sb.chain_state_in_rows(
        "江湖历练任务[2]", ["历练征程", "见多识广[/]"]) == "running"
    # 子行 OCR 漏掉当前环任务名时，分组计数 ≥2 同样判运行中
    assert sb.chain_state_in_rows(
        "江湖历练任务[2]", ["历练征程"]) == "running"
    # 实机「暂停」帧：列表同无任务（[1] + 历练征程），但详情有目前环数
    assert sb.chain_state_in_rows(
        "江湖历练任务[1]", ["历练征程"],
        "任务状态：目前环数：1/300本周免费暂停次数：1/15") == "paused"
    # 实机「无任务」帧：列表同暂停，但详情没有环数/暂停
    assert sb.chain_state_in_rows(
        "江湖历练任务[1]", ["历练征程"],
        "任务目的：为安抚因灵兽遭难而躁动难安的召唤兽们") == "none"
    assert sb.chain_state_in_rows("江湖历练任务[1]", []) == "none"


# ---- 领取/续跑选项选择 ----

def test_claim_or_continue_option_selection(monkeypatch):
    calls = {}

    def _click(win, needles, cache_key, prefix):
        calls["needles"] = needles
        return True, "已点选项"

    monkeypatch.setattr(sb, "_walk_to_xiao", lambda w, p: (True, "到达"))
    monkeypatch.setattr(sb, "_click_dialog_option", _click)
    monkeypatch.setattr(sb, "_wait_tracked", lambda w, p: (True, "已追踪"))

    ok, _info = sb._claim_or_continue(object(), "running")
    assert ok and calls["needles"] == sb.CONTINUE_OPTION_NEEDLES

    ok, _info = sb._claim_or_continue(object(), "paused")
    assert ok and calls["needles"] == sb.CONTINUE_OPTION_NEEDLES

    ok, _info = sb._claim_or_continue(object(), "none")
    assert ok and calls["needles"] == sb.CLAIM_OPTION_NEEDLES

    # 任务栏读取失败：按领取处理（领取选项两种状态都渲染）
    ok, _info = sb._claim_or_continue(object(), None)
    assert ok and calls["needles"] == sb.CLAIM_OPTION_NEEDLES


# ---- 萧举人对话框：立绘模板门控 ----

def test_wait_npc_dialog_ignores_frames_below_threshold(monkeypatch):
    monkeypatch.setattr(sb, "time", _Clock())
    items = [("踏上周游之路，寻找百兽契约录失佚篇章",
              (500, 430, 900, 450), 0.99)]
    scores = [0.3, 0.4, 0.95]
    state = {"n": 0}

    def _best(_bgr, _icon, region=None):
        i = min(state["n"], len(scores) - 1)
        state["n"] += 1
        return scores[i], (500, 200)

    monkeypatch.setattr(sb.game_map, "bgr_frame", lambda _img: object())
    monkeypatch.setattr(sb.game_map, "best_match_np", _best)
    # 立绘未命中时的标准对话框补查（本周已完成提示）不在本用例范围
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _f: 0.0)
    monkeypatch.setattr(sb.game_map, "ocr_region",
                        lambda _img, _region: (list(items), None))
    from src.core import app_utils
    monkeypatch.setattr(app_utils, "raise_if_aborted", lambda: None)

    frame = sb._wait_npc_dialog(_Win(), timeout=10)
    assert frame is not None and frame[0] == items
    # 前三帧：0.3/0.4 不触发 OCR，第三帧 0.95 命中
    assert state["n"] == 3


# ---- 给与类（天书残卷按卷号选物） ----

def test_required_volumes_from_task_text():
    """任务文案「天书残卷三或十」→ {3,10}；物品名「第三卷」→ 3。"""
    assert sb.parse_required_volumes(
        "快去找到一个天书残卷三或十（3点雅誉），并将其交给高小姐") == {3, 10}
    assert sb.parse_required_volumes("天书残卷（三）或（十）") == {3, 10}
    # 2026-11-27 实机：四卷任选（「、」分隔），任意一卷可交
    assert sb.parse_required_volumes(
        "快去找到一个天书残卷五、七、八或九（3点雅誉），并将其交给彩翼仙子"
    ) == {5, 7, 8, 9}
    assert sb.parse_required_volumes("无关文案") == set()
    assert sb.volume_of("天书残卷第三卷") == 3
    assert sb.volume_of("天书残卷第七卷") == 7
    assert sb.volume_of("天书残卷") is None


def test_parse_required_item_kiwi_and_tianshu():
    """给与文案解析：猕猴桃（普通物品）/ 天书残卷（多卷号）。"""
    assert sb.parse_required_item(
        "·急人所急[江湖历练任务]快去找到一个猕猴桃(4点雅)，并将其交给黑熊精"
    ) == "猕猴桃"
    assert sb.parse_required_item(
        "快去找到一个天书残卷三或十（3点雅誉），并将其交给高小姐"
    ) == "天书残卷三或十"
    assert sb.parse_required_item("无关文案") == ""
    from src.device import items as item_catalog
    assert item_catalog.find_by_name("猕猴桃").key == "mihoutao"
    assert item_catalog.find_by_name("天书残卷三或十").key == "tianshu"


def test_parse_give_target_npc():
    """给与目标 NPC：「…并将其交给黑熊精」→ 黑熊精。"""
    assert sb.parse_give_target(
        "·急人所急[江湖历练任务]快去找到一个猕猴桃(4点雅)，并将其交给黑熊精"
    ) == "黑熊精"
    assert sb.parse_give_target("……并将其交给高小姐。") == "高小姐"
    # 换行断行：「…并将其」/「交给 彩翼仙子」——行首「交给」也要解析出名字，
    # 否则 NPC 交叉核对被跳过（2026-11-27 急人所急实机）
    assert sb.parse_give_target("交给 彩翼仙子") == "彩翼仙子"
    assert sb.parse_give_target("无关文案") == ""


# ---- 给与类（类别型：属性13的炼妖石，2026-11-27 实机）----

def test_parse_attr_category_give_text():
    """实机任务目的「属性13的炼妖石…并给予梅花仙」→ 类别候选可交。"""
    text = ("急人所急江湖历练任务找到属性13的炼妖石(获得5点雅誉)，"
            "并给予梅花仙")
    assert sb.parse_required_item(text) == "属性13的炼妖石"
    assert sb.parse_required_attr_item(text) == (13, "炼妖石")
    assert sb.parse_give_target(text) == "梅花仙"
    # 非属性类文案不触发类别路径
    assert sb.parse_required_attr_item(
        "快去找到一个猕猴桃(4点雅)，并将其交给黑熊精") == (None, "")
    from src.device import items as item_catalog
    assert item_catalog.find_by_name("属性13的炼妖石") is None
    assert {e.key for e in item_catalog.find_by_category("炼妖石", 13)} == {
        "pixiezhu", "lieyansha"}


def test_give_panel_category_candidates_any(monkeypatch):
    """给与面板：定值类别型把候选模板批量交给 pick_and_give_attr（13）。"""
    text = ("急人所急江湖历练任务找到属性13的炼妖石(获得5点雅誉)，"
            "并给予梅花仙")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "梅花仙")
    calls = {}

    def _pick(win, pairs, low, high, prefix, named_attr_item=False,
              family=""):
        calls["pairs"] = pairs
        calls["range"] = (low, high)
        calls["named"] = named_attr_item
        calls["family"] = family
        return True, "已给与「辟邪珠」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["range"] == (13, 13)
    assert calls["named"] is False           # 类别型按属性行复核
    assert calls["family"] == "炼妖石"        # 类别传给候选悬停排除
    # 用户 2026-11-30：所有类别为炼妖石的都是候选（含聚灵台打造的
    # 「属性13的xxx」），不按登记样本 attr_value 过滤。自动录入的药草类
    # 炼妖石（五溪散 2026-12-05）同样在候选池，整格模板由给与面板按
    # 中心图标区裁剪匹配。
    assert calls["pairs"] == [
        ("item_yimengfu.png", "忆梦符"),
        ("item_pixiezhu.png", "辟邪珠"),
        ("item_lieyansha.png", "烈焰砂"),
        ("item_canghaizhu.png", "沧海珠"),
        ("item_lantianyu.png", "蓝田玉"),
        ("item_lingxijiao.png", "灵犀角"),
        ("item_xiaohanding.png", "霄汉鼎"),
        ("item_yunluozhang.png", "云罗帐"),
        ("item_wudipao.png", "武帝袍"),
        ("item_bag_11a3039f.png", "五溪散")]


# ---- 给与类（区间型：9-12属性的炼妖石，2026-11-27 可乐可口实机）----

def test_parse_attr_range_give_text():
    """实机「9-12属性的炼妖石…并将其交给」→ 区间解析与类别归一。"""
    text = ("急人所急江湖历练任务快去找到一个9-12属性的炼妖石(2点雅誉），"
            "并将其交给")
    assert sb.parse_required_item(text) == "9-12属性的炼妖石"
    assert sb.parse_required_attr_range(text) == (9, 12, "炼妖石")
    assert sb.parse_required_attr_item(text) == (None, "")
    # 位序变体 + OCR 变体（「炼女」→ 炼妖石）
    assert sb.parse_required_attr_range("找到属性9-12的炼女") == (9, 12, "炼妖石")
    assert sb.parse_required_attr_range("找到属性9-12的炼妖石") == (
        9, 12, "炼妖石")
    assert sb.parse_required_attr_range("找到属性13的炼妖石") is None
    assert sb.parse_required_attr_range("无关文案") is None


def test_give_target_from_items_ignores_world_labels():
    """追踪行尾截断时不得拼接世界浮名成假目标；完整行正常解析。"""
    truncated = [
        ("·急人所急[江湖历练任务]", (15, 231, 190, 252), 0.999),
        ("快去找到一个9-12属性的炼", (21, 249, 222, 272), 0.999),
        ("妖石(2点雅誉），并将其交给", (21, 266, 223, 290), 0.938),
        ("魔吒", (7, 412, 31, 455), 0.719),      # 追踪区下方世界浮名
        ("得过日过", (227, 542, 295, 556), 0.963),
    ]
    assert sb.parse_give_target_from_items(truncated) == ""
    full = [("妖石(2点雅誉），并将其交给乌鸡国御林军",
             (21, 266, 300, 290), 0.99)]
    assert sb.parse_give_target_from_items(full) == "乌鸡国御林军"


def test_give_panel_range_candidates_any(monkeypatch):
    """区间型给与：按 9-12 收集候选并交给 pick_and_give_attr 复核属性。"""
    text = ("急人所急江湖历练任务快去找到一个9-12属性的炼妖石(2点雅誉），"
            "并将其交给乌鸡国御林军")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win: "乌鸡国御林军")
    calls = {}

    def _pick(win, pairs, low, high, prefix, named_attr_item=False,
              family=""):
        calls["pairs"] = pairs
        calls["range"] = (low, high)
        calls["named"] = named_attr_item
        calls["family"] = family
        return True, "已给与「蓝田玉」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["range"] == (9, 12)
    assert calls["named"] is False           # 区间型按属性行复核
    assert calls["family"] == "炼妖石"        # 类别传给候选悬停排除
    # 区间型同样取类别全部成员（+13 款实例也可能是 +9~+12，属性由悬停
    # 复核；用户 2026-11-30）；自动录入的药草类炼妖石同样参与
    assert [p[1] for p in calls["pairs"]] == [
        "忆梦符", "辟邪珠", "烈焰砂", "沧海珠", "蓝田玉", "灵犀角",
        "霄汉鼎", "云罗帐", "武帝袍", "五溪散"]


def test_give_panel_named_attr_item_requires_task_item(monkeypatch):
    """「属性13的云罗帐」：按同名条目给候选并启用两种形态复核（named）。

    用户 2026-11-28 实机：庭院打造款「属性13的云罗帐」（名称前缀）与
    普通同名炼妖石（抗性行 +13）都可交，走 named_attr_item 模式。
    """
    text = ("急人所急江湖历练任务快去找到一个属性13的云罗帐(9点雅誉)，"
            "并将其交给太白金星")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win: "太白金星")
    calls = {}

    def _pick(win, pairs, low, high, prefix, named_attr_item=False,
              family=""):
        calls.update(pairs=pairs, rng=(low, high), req=named_attr_item,
                     family=family)
        return True, "已给与「属性13的云罗帐」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["rng"] == (13, 13)
    assert calls["req"] is True
    assert calls["family"] == ""   # 具名候选不做目录排除（同族模板互命中）
    assert calls["pairs"] == [("item_yunluozhang.png", "云罗帐")]


def test_give_panel_named_attr_recovers_dropped_name(monkeypatch):
    """追踪 OCR 掉「帝」：仍按具名属性给与找武帝袍，不落全格悬停。

    2026-11-30 实机：文案「属性13的武袍」→ 类别/精确名都落空 → 掉进
    未登记全格悬停，真道具「属性13的武帝袍」悬停到了也匹配不上关键词
    「属性13的武袍」，给不出去。按目录近似恢复后回到具名属性给与链路。
    """
    text = ("急人所急江湖历练任务快去找到一个属性13的武袍(9点雅誉)，"
            "并将其交给山鬼")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: text)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "山鬼")
    calls = {}

    def _pick(win, pairs, low, high, prefix, named_attr_item=False,
              family=""):
        calls.update(pairs=pairs, rng=(low, high), named=named_attr_item,
                     family=family)
        return True, "已给与「属性13的武帝袍」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["rng"] == (13, 13)
    assert calls["named"] is True     # 具名属性给与：图标定位 + 名称前缀复核
    assert calls["family"] == ""      # 具名候选不做目录排除
    assert calls["pairs"] == [("item_wudipao.png", "武帝袍")]


# ---- 给与类（等级类别型：1级或2级宝宝装备，2026-11-27 实机）----

def test_parse_level_item_give_text():
    """实机追踪「找到1级或2级宝宝装备…交给村长」→ 等级区间 + 类别。"""
    text = ("急人所急江湖历练任务快去找到一个1级或2级宝宝装备(4点雅誉)，"
            "并将其交给村长")
    assert sb.parse_required_item(text) == "1级或2级宝宝装备"
    assert sb.parse_required_level_item(text) == (1, 2, "宝宝装备")
    assert sb.parse_give_target(text) == "村长"
    # 单级 / 连字符 / 顿号写法；类别 OCR 变体归一
    assert sb.parse_required_level_item("找到1级宝宝装备") == (1, 1, "宝宝装备")
    assert sb.parse_required_level_item("找到1-2级宝宝装备") == (
        1, 2, "宝宝装备")
    assert sb.parse_required_level_item("找到2级、1级宝宝装各") == (
        1, 2, "宝宝装备")
    # 2026-12-09 实机：OCR 丢「装」读成「宝宝备」——必须同样归一，否则
    # 类别查询空候选掉进未登记物品全格悬停，面板里有 1 级装备也交不了
    assert sb.parse_required_level_item("找到1级或2级宝宝备") == (
        1, 2, "宝宝装备")
    # 收尾括号不进物品名（OCR 把「（」读成「）」；一级/二级佩饰盒子
    # 未登记，关键词带「）」悬停永远匹配不上，2026-12-04 实机）
    assert sb.parse_required_item(
        "找到一个二级佩饰盒子）(2点雅誉)，并将其交给红娘") == "二级佩饰盒子"
    # 属性类文案不带「级」，不得误触发等级路径
    assert sb.parse_required_level_item("找到属性13的炼妖石") is None
    assert sb.parse_required_level_item("找到一个猕猴桃(4点雅)") is None


def test_task_text_merges_overlapping_ocr_rows():
    """同一行被 OCR 拆成重叠两框：拼接去重，等级区间不被打成 2-11。

    2026-11-30 用户实机：追踪「找到一个1级或2级宝宝装备」被读成
    「快去找到一个1」+「1级或2级宝宝」两框（重叠 9px），直接拼接成
    「11级或2级」→ 区间 2-11、候选清空、掉进全格悬停。
    """
    items = [
        ("任务追踪", (84, 204, 167, 226), 1.0),
        ("急人所急[江湖历练任务]", (22, 231, 189, 252), 1.0),
        ("快去找到一个1", (22, 250, 129, 271), 1.0),
        ("1级或2级宝宝", (120, 251, 219, 269), 1.0),
        ("装备（4点雅誉），并将其交给", (21, 266, 223, 288), 0.97),
        ("采星仙女", (21, 286, 86, 307), 1.0),
    ]
    text = sb._task_text_from_items(items)
    assert "找到一个1级或2级宝宝装备" in text
    assert sb.parse_required_level_item(text) == (1, 2, "宝宝装备")
    # 不同行/不重叠的框不受影响
    assert sb._task_text_from_items([
        ("宝", (10, 10, 30, 30), 1.0),
        ("宝", (40, 10, 60, 30), 1.0),
    ]) == "宝宝"


def test_give_panel_level_candidates_any(monkeypatch):
    """给与面板：宝宝装备按 1-2 级收集候选并交给 pick_and_give_level。"""
    text = ("急人所急江湖历练任务快去找到一个1级或2级宝宝装备(4点雅誉)，"
            "并将其交给村长")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "村长")
    calls = {}

    def _pick(win, pairs, low, high, prefix, family=""):
        calls["pairs"] = pairs
        calls["range"] = (low, high)
        calls["family"] = family
        return True, "已给与「庄子」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_level", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["range"] == (1, 2)
    assert calls["family"] == "宝宝装备"   # 类别传给候选悬停排除
    # 2026-11-29 追加可乐可口背包采集的 7 件 1 级宝宝装备（用户口径：
    # 孩子的装备，等级给与环需要），候选按登记顺序逐个尝试。
    assert calls["pairs"] == [
        ("item_zhuangzi.png", "庄子"),
        ("item_cubuyi.png", "粗布衣"),
        ("item_muzheng.png", "木筝"),
        ("item_bumao.png", "布帽"),
        ("item_fangjin.png", "方巾"),
        ("item_yinzan.png", "银簪"),
        ("item_caoxie.png", "草鞋"),
        ("item_lingmaoshan.png", "翎毛扇"),
        ("item_baiyushan.png", "白羽扇"),
        ("item_baoluozheng.png", "宝螺筝"),
        ("item_cubuqun.png", "粗布裙"),
        ("item_mayi.png", "麻衣")]


# ---- 给与类（多选一：千年魂石或天书残卷一或二，2026-11-27 实机）----

_GIVE_TEXT = ("急人所急江湖历练任务快去找到一个千年魂石(40点雅誉)"
              "或天书残卷一或二(3点雅誉)，并将其交给梅花仙")


def test_multi_choice_give_prefers_high_honor(monkeypatch):
    """高雅誉值优先：先试千年魂石（40 雅誉），成功即停。

    旧实现只解析第一件且千年魂石未登记图标，背包里没有魂石时永远给不
    出去；现在魂石有 47x47 模板，按图标精确定位。
    """
    assert sb.parse_required_item(_GIVE_TEXT) == "千年魂石"
    assert sb.parse_required_volumes(_GIVE_TEXT) == {1, 2}
    assert sb.parse_give_target(_GIVE_TEXT) == "梅花仙"
    items = [(_GIVE_TEXT, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "梅花仙")
    calls = []

    def _pick(win, icon, accept, keyword, prefix):
        calls.append((icon, keyword, accept("千年魂石")))
        return True, "已给与「千年魂石」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls == [("item_qiannianhuns.png", "千年魂石", True)]


def test_multi_choice_give_falls_back_to_tianshu_volumes(monkeypatch):
    """魂石没找到 → 依次试天书残卷，按卷号 1/2 accept；成功即停。"""
    items = [(_GIVE_TEXT, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "梅花仙")
    calls = []

    def _pick(win, icon, accept, keyword, prefix):
        if icon == "item_qiannianhuns.png":
            calls.append(("stone", accept("千年魂石")))
            return False, "未找到候选物品图标"
        calls.append(("tianshu", accept("天书残卷第二卷"),
                      accept("天书残卷第三卷")))
        return True, "已给与「天书残卷 第二卷」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls == [("stone", True), ("tianshu", True, False)]


def test_multi_choice_give_low_honor_tries_tianshu_first(monkeypatch):
    """低雅誉值优先：天书残卷(3) 先于千年魂石(40)。"""
    items = [(_GIVE_TEXT, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: False)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "梅花仙")
    calls = []

    def _pick(win, icon, accept, keyword, prefix):
        calls.append(icon)
        return True, "已给与"

    monkeypatch.setattr(sb.give_flow, "pick_and_give", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls == ["sanbaihuan_give_tianshu.png"]


def test_choice_give_panel_candidates_follow_honor_setting(monkeypatch):
    """双选一面板候选顺序随设置：高→魂石先；低→天书先。"""
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    assert sb._choice_give_candidates(_GIVE_TEXT) == [
        ("item_qiannianhuns.png", "千年魂石"),
        ("sanbaihuan_give_tianshu.png", "天书残卷")]
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: False)
    assert sb._choice_give_candidates(_GIVE_TEXT) == [
        ("sanbaihuan_give_tianshu.png", "天书残卷"),
        ("item_qiannianhuns.png", "千年魂石")]


def test_choice_give_panel_hands_candidates_to_picker(monkeypatch):
    """双选一面板处理链：候选交给 pick_choice_and_give。"""
    items = [(_GIVE_TEXT, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win, **k: "梅花仙")
    calls = {}

    def _pick(win, candidates, prefix):
        calls["candidates"] = candidates
        return True, "已给与「千年魂石」"

    monkeypatch.setattr(sb.give_flow, "pick_choice_and_give", _pick)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["candidates"] == [
        ("item_qiannianhuns.png", "千年魂石"),
        ("sanbaihuan_give_tianshu.png", "天书残卷")]


def test_super_transform_card_alias_full_grid_hover(monkeypatch):
    """「超级变身卡」按类名正则做全格悬停，不能按原文关键词读空。

    2026-11-29 实机：追踪「找到一个超级变身卡(5点雅誉)，并将其交给殷夫人」
    → 给与面板全格悬停 53s 报「读到 无」。旧逻辑用「超级变身卡」原文做
    提示行子串，而提示框实际是「五叶属性卡」+「稀有五行属性卡！」，永远
    读不到名称；类名别名改用正则做悬停关键词与 accept。
    """
    text = ("急人所急江湖历练任务快去找到一个超级变身卡(5点雅誉)，"
            "并将其交给殷夫人")
    ocr_items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "殷夫人")
    calls = {}

    def _any(win, accept, keyword, prefix, catalog_possible=None):
        calls["keyword"] = keyword
        calls["rare"] = accept("稀有五行属性卡！")
        calls["title"] = accept("五叶属性卡")
        calls["possible_stone"] = catalog_possible("海蓝石")
        calls["possible_card"] = catalog_possible("五叶属性卡")
        return True, "已给与「稀有五行属性卡！」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_any", _any)
    assert sb._extra_dialog_handler(object(), ocr_items, object()) is True
    assert hasattr(calls["keyword"], "search")   # 正则关键词，不是原文
    assert calls["rare"] is True and calls["title"] is False
    # 名称级排除：海蓝石明确不是稀有卡（不悬停），五叶属性卡仍可能
    assert calls["possible_stone"] is False and calls["possible_card"] is True
    attempts, _vols = sb._give_plan(text, "超级变身卡", None)
    assert attempts[0][0] == "alias" and attempts[0][1] == "超级变身卡"


def test_choice_alias_matcher_uses_all_tooltip_lines():
    """双选一面板类名匹配看提示框全部行：标题行「五叶属性卡」不含「稀有」。"""
    pattern = sb.item_catalog.alias_hover_pattern("超级变身卡")
    matcher = sb._alias_matcher(pattern)
    lines = ["五叶属性卡", "稀有五行属性卡！", "气血：+10%"]
    assert matcher("五叶属性卡", None, lines) is True
    assert matcher("五叶属性卡", None, ["五叶属性卡"]) is False
    assert matcher("稀有五行属性卡！", None) is True  # 无行时退回名称行


def test_choice_name_and_volume_matchers_scan_all_lines():
    """名称行读成碎片时按提示框整行匹配（2026-12-09 实机）。

    双选一面板提示框标题被 OCR 拆框：名称行只剩「天」「卷一」「道具」，
    卷号/物品名匹配必须看整行文本，否则灵心要诀（高雅誉）选不中、
    天书残卷卷号也解析不出，只能靠兜底提交低雅誉物品。
    """
    vol = sb._volume_matcher({1, 2})
    assert vol("天", None, ["天书残卷 第一卷", "描述"]) is True
    assert vol("卷一", None, ["天书残卷 第二卷"]) is True
    assert vol("卷一", None, ["卷一"]) is False
    name = sb._name_matcher("灵心要诀")
    assert name("道具", None, ["道具", "灵心要诀", "描述"]) is True
    assert name("灵心要诀", None, []) is True
    assert name("道具", None, ["道具", "描述"]) is False


def test_choice_catalog_possible_excludes_only_impossible_names():
    """双选一逐格悬停前的名称级排除（用户 2026-11-30）。

    已登记物品名明确不是目标（海蓝石≠稀有变身卡）→ 跳过悬停；
    同类卡（五叶属性卡）仍可能 → 必须悬停读提示框确认。
    """
    possible = sb._choice_catalog_possible(
        [sb.task_info.GiveOffer("超级变身卡", 5)])
    assert possible("海蓝石") is False
    assert possible("五叶属性卡") is True
    assert possible("玄铁晶石") is False
    # 具体物品名候选：名称不相关的不悬停，同族/同名保留
    possible = sb._choice_catalog_possible(
        [sb.task_info.GiveOffer("猕猴桃", 4)])
    assert possible("海蓝石") is False
    assert possible("猕猴桃") is True
    # 等级类别候选：任何装备都可能达标，不做名称排除
    assert sb._choice_catalog_possible(
        [sb.task_info.GiveOffer("11~14级装备", 30)]) is None


# 2026-12-09 实机双选一面板两列 OCR（坐标取自 18:57 截图）：追踪文案
# 折行续行被漏读只剩金丹时，面板仍列着天书残卷四或六(3雅誉)/金丹(40雅誉)
_CHOICE_PANEL_ITEMS = [
    ("请从两种物品任选一种给予（雅誉不同）", (529, 264, 829, 285), 0.98),
    ("待给予", (672, 318, 716, 341), 1.00),
    ("物品", (676, 335, 709, 356), 1.00),
    ("物品", (527, 381, 570, 404), 1.00),
    ("天书残卷四或六", (568, 382, 665, 403), 1.00),
    ("物品", (698, 382, 741, 404), 1.00),
    ("金丹", (736, 384, 769, 404), 1.00),
    ("雅誉", (527, 406, 573, 432), 1.00),
    ("3", (568, 411, 587, 428), 1.00),
    ("雅誉", (699, 408, 742, 431), 1.00),
    ("40", (738, 411, 757, 428), 1.00),
    ("确定", (672, 459, 718, 482), 1.00),
    ("NPC：嬤嬤", (518, 615, 608, 637), 0.76),
]


def test_choice_panel_offers_fill_tracking_lost_line():
    """追踪文案丢一种候选时按面板两列补齐（2026-12-09 实机）。

    追踪只读到「金丹(40点雅誉)」（折行续行行首「)」被 OCR 漏读），面板
    明明列着「天书残卷四或六(3点雅誉)」；不补齐时名称级排除把两个天书格
    当「已登记非目标物品」跳过，双选一给与空转到超时。
    """
    track = sb.task_info.parse_give_offers(
        "急人所急江湖历练任务快去找到一个金丹(40点雅誉)，并将其交给嬷嬷")
    assert [(o.name, o.honor) for o in track] == [("金丹", 40)]
    panel = sb._choice_panel_offers(_CHOICE_PANEL_ITEMS)
    assert [(o.name, o.honor) for o in panel] == [
        ("天书残卷四", 3), ("天书残卷六", 3), ("金丹", 40)]
    offers = sb._merge_choice_offers(track, panel)
    assert {"天书残卷四", "天书残卷六", "金丹"} <= {o.name for o in offers}
    # 名称级排除不再把天书残卷格当非目标（旧行为：两格直接跳过）
    assert sb._choice_catalog_possible(offers)("天书残卷") is True
    # 逐格悬停的卷号 matcher 能接受真实提示框名
    matchers, _all_reg = sb._choice_matchers(offers)
    assert any(accept("天书残卷 第四卷", None, ["天书残卷 第四卷", "道具"])
               for _label, accept in matchers)


def test_unregistered_phrase_still_uses_full_grid_hover(monkeypatch):
    """未登记物品（目录无图标）仍走全格悬停兜底。"""
    text = ("急人所急江湖历练任务快去找到一个玄铁令(5点雅誉)，"
            "并将其交给梅花仙")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win: "梅花仙")
    calls = {}

    def _any(win, accept, keyword, prefix, **kw):
        calls["keyword"] = keyword
        calls["accept"] = accept("玄铁令")
        return True, "已给与「玄铁令」"

    monkeypatch.setattr(sb.give_flow, "pick_and_give_any", _any)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls == {"keyword": "玄铁令", "accept": True}


# ---- 捕捉类环（贵人相助，2026-11-27 实机）----

def test_give_text_best_uses_zoom_when_truncated(monkeypatch):
    """追踪文本丢字时用追踪区 2x 重识别补全（2026-11-27 实机截图）。

    实机截图区域 OCR 只读出「快去找到一个天」；2x 重识别读出「天书残卷
    五、七 / 八或九(3点雅誉) / 交给彩翼仙子」，卷号 {5,7,8,9} 全部补回。
    """
    base = "任务追踪急人所急[江湖历练任务]快去找到一个天"
    zoom = ("任务追踪·急人所急[江湖历练任务]快去找到一个天书残卷五、七"
            "八或九(3点雅誉)，并将其交给彩翼仙子")
    calls = []
    monkeypatch.setattr(sb, "_give_text_zoom",
                        lambda win: (calls.append(1), zoom)[1])
    assert sb._give_text_best(object(), base) == zoom
    assert len(calls) == 1

    # 完整且非天书文案：不重识别（零额外 OCR）
    kiwi = ("任务追踪急人所急[江湖历练任务]快去找到一个猕猴桃(4点雅誉)，"
            "并将其交给黑熊精")
    assert sb._give_text_best(object(), kiwi) == kiwi
    assert len(calls) == 1

    # 天书文案即使看着完整也复核一次：区域 OCR 会整段丢行首绿字
    tianshu = ("任务追踪急人所急[江湖历练任务]快去找到一个天书残卷五"
               "(3点雅誉)，并将其交给彩翼仙子")
    assert sb._give_text_best(object(), tianshu) == zoom
    assert len(calls) == 2


def test_give_text_best_tianshu_volume_set_correction(monkeypatch):
    """1x「十」误读成「一」时按 2x 卷号集合更正（2026-12-03 实机截图）。

    跟随链路动态区域 OCR 读「天书残卷三或一」（{1,3}），追踪区 2x 重识别
    读回「三或十」（{3,10}）：两份都完整、卷号个数相同（2==2），旧逻辑
    「2x 卷号个数更多才采用」不改用 2x，给与面板按 {1,3} 递出第一卷，
    被 NPC 退回（用户报告「识别出错，需要给与的是3或10」）。
    """
    bad = ("任务追踪·急人所急[江湖历练任务]快去找到一个天书残卷三或一"
           "(3点雅誉)，并将其交给大小姐")
    good = ("任务追踪·急人所急[江湖历练任务]快去找到一个天书残卷三或十"
            "(3点雅誉)，并将其交给大小姐")
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: good)
    best = sb._give_text_best(object(), bad)
    assert best == good
    assert sb.parse_required_volumes(best) == {3, 10}


def test_give_text_best_zooms_when_attr_name_dropped(monkeypatch):
    """属性物品名掉字（武袍/武帝袍）触发 2x 重识别；精确登记名不重读。

    2026-11-30 实机：文案看着完整（有点雅誉、有给与目标）但物品名
    掉了「帝」，旧逻辑不重读，给与关键词永远匹配不上提示框
    「属性13的武帝袍」。名称查不到精确登记 → 先 2x 校正文案。
    """
    dropped = ("急人所急[江湖历练任务]快去找到一个属性13的武袍(9点雅誉)，"
               "并将其交给山鬼")
    fixed = ("急人所急[江湖历练任务]快去找到一个属性13的武帝袍(9点雅誉)，"
             "并将其交给山鬼")
    calls = []
    monkeypatch.setattr(sb, "_give_text_zoom",
                        lambda win: (calls.append(1), fixed)[1])
    assert sb._give_text_best(object(), dropped) == fixed
    assert len(calls) == 1
    # 精确登记名：文案完整，零额外 OCR
    assert sb._give_text_best(object(), fixed) == fixed
    assert len(calls) == 1


def test_give_text_best_zooms_when_level_category_unregistered(monkeypatch):
    """等级类别查不到登记（宝宝装备掉字）触发 2x 重识别。

    2026-12-09 实机「宝宝备」的推广：类别解析坏后 find_by_category_range
    空候选，掉进未登记物品全格悬停永远给不出去。裸「装备」（11~14级
    装备）是合法未登记类别（按提示框等级行判定），不重读。
    """
    bad = ("急人所急[江湖历练任务]快去找到一个1级或2级宝装备(4点雅誉)，"
           "并将其交给村长")
    good = ("急人所急[江湖历练任务]快去找到一个1级或2级宝宝装备(4点雅誉)，"
            "并将其交给村长")
    calls = []
    monkeypatch.setattr(sb, "_give_text_zoom",
                        lambda win: (calls.append(1), good)[1])
    assert sb._give_text_best(object(), bad) == good
    assert len(calls) == 1
    # 类别已登记：文案完整，零额外 OCR
    assert sb._give_text_best(object(), good) == good
    assert len(calls) == 1
    # 「11~14级装备」不依赖目录（双选一面板按等级行判定）：不触发重读
    gear = ("急人所急[江湖历练任务]快去找到一个11~14级装备(30点雅誉)，"
            "并将其交给空慈方丈")
    assert sb._give_text_best(object(), gear) == gear
    assert len(calls) == 1


def test_give_text_best_zooms_when_item_name_unregistered_ocr(monkeypatch):
    """物品名查不到登记（三级→二级 OCR 错字）触发 2x 重识别。

    2026-12-16 实机：急人所急「三级不可培养配饰（或三级佩饰盒子）」被
    1x 区域 OCR 读成「二级佩饰盒子」；文案要素齐全不触发旧重读条件，
    按未登记物品全格悬停白跑 90s 才等到下一轮重读出三级。名字查不到
    登记先 2x 复核，2x 读出已登记名称即采用；已登记物品与属性区间
    不重读。
    """
    bad = ("任务追踪·急人所急[江湖历练任务]快去找到一个二级不可培养配饰"
           "（或二级佩饰盒子）（2点雅誉），并将其交给云紫仙")
    good = ("任务追踪·急人所急[江湖历练任务]快去找到一个三级不可培养配饰"
            "（或三级佩饰盒子）（2点雅誉），并将其交给云紫仙")
    calls = []
    monkeypatch.setattr(sb, "_give_text_zoom",
                        lambda win: (calls.append(1), good)[1])
    best = sb._give_text_best(object(), bad)
    assert best == good
    assert sb.task_info.parse_give_offers(best)[0].name == "三级佩饰盒子"
    assert len(calls) == 1
    # 已登记物品：零额外 OCR
    assert sb._give_text_best(object(), good) == good
    assert len(calls) == 1
    # 属性区间有专门解析：不因查不到登记而重读
    rng = ("任务追踪·急人所急[江湖历练任务]快去找到一个9-12属性的炼妖石"
           "(2点雅誉)，并将其交给云紫仙")
    assert sb._give_text_best(object(), rng) == rng
    assert len(calls) == 1


def test_give_panel_log_escalates_after_three_failures(monkeypatch):
    """旧给与面板连续失败 3 次升级一条 ERROR，恢复后重新武装（用户规则）。

    缺物环每 ~5s 重试一次，逐轮 WARN 会刷屏（2026-12-09 实机「千年寒铁」
    缺物重试 227 条）；3 次后只留一条 ERROR，后续失败静默，换环重武装。
    """
    lines = []
    monkeypatch.setattr(sb, "log",
                        lambda msg, level="INFO": lines.append((level, msg)))
    sb._GIVE_PANEL_STATE.update(key=None, fails=0, alerted=False)
    for _ in range(5):
        sb._give_panel_log("山神", False, "给与面板：缺物")
    assert [lv for lv, _ in lines] == ["WARN", "WARN", "ERROR"]
    lines.clear()
    sb._give_panel_log("山神", True, "给与面板：已给与「千年寒铁」")
    assert [lv for lv, _ in lines] == ["SYS", "SYS"]
    assert "恢复正常" in lines[0][1]
    # 换环（key 变化）重新武装
    lines.clear()
    sb._give_panel_log("村长", False, "给与面板：缺物")
    assert [lv for lv, _ in lines] == ["WARN"]


def test_give_npc_guard_zoom_retry_on_truncated_target(monkeypatch):
    """目标名与面板不匹配时先用追踪区 2x 重识别复核（2026-11-30 实机）。

    追踪行尾「山妖头领」只读到误读的「山妖之」：2x 读回全名且与面板
    一致 → 放行；2x 读不到再退 1 字容错兜底；真正不同的 NPC 仍拦截；
    1x 已互含时不付 2x OCR。
    """
    calls = []

    def _zoom(win):
        calls.append(1)
        return "山妖头领"

    monkeypatch.setattr(sb, "_give_target_zoom", _zoom)
    # 1x 截断+末字误读：2x 复核读回全名，采用复核结果
    assert sb._give_npc_guard(
        object(), "山妖之", "山妖头领") == (True, "山妖头领")
    assert len(calls) == 1
    # 1x 已互含（截断）：不付 2x OCR
    assert sb._give_npc_guard(
        object(), "山妖头", "山妖头领") == (True, "山妖头")
    assert len(calls) == 1
    # 2x 也读不到：1 字容错兜底仍放行
    monkeypatch.setattr(sb, "_give_target_zoom", lambda win: "")
    assert sb._give_npc_guard(
        object(), "山妖之", "山妖头领") == (True, "山妖之")
    # 真正不同的 NPC：2x 读不到/仍不同 → 拦截
    monkeypatch.setattr(sb, "_give_target_zoom", lambda win: "黑熊精")
    assert sb._give_npc_guard(
        object(), "黑熊精", "梅花仙") == (False, "黑熊精")


def test_give_plan_uses_canonical_name_for_ocr_alias():
    """已登记物品的 OCR 别名（天外石）→ 给与面板关键词用规范名天外飞石。"""
    from src.device import items
    ent = items.find_by_name("天外石")
    assert ent is not None and ent.key == "tianwaifeishi"
    attempts, _vols = sb._give_plan(
        "快去找到一个天外石（7点雅誉），并将其交给老贾", "天外石", ent)
    assert attempts and attempts[0][0] == "registered"
    assert attempts[0][1] == "天外飞石"
    regs = sb._registered_entries_in_text("快去找到一个天外石（7点雅誉）")
    assert any(e.key == "tianwaifeishi" for e in regs)


def test_give_plan_level3_accessory_box_alternative_wording():
    """「三级不可培养配饰（或三级佩饰盒子）」两种叫法同一件物品。

    2026-11-28 实机：文案写「配饰/佩饰盒子」，给与面板悬停提示名是
    「三级佩饰盒子」（实机提示框 OCR 1.00）。两种写法都必须命中目录并按
    悬停提示名给与，不得落进未登记物品的全格悬停兜底——规范名错一个字
    （配/佩）悬停读名即为空，实机报「未找到候选物品图标」。
    """
    from src.device import items
    text = ("任务追踪急人所急[江湖历练任务]快去找到一个三级不可培养配"
            "饰（或三级佩饰盒子）（2点雅誉)，并将其交给刘家婿")
    phrase = sb.parse_required_item(text)
    entry = items.find_by_name(phrase or text)
    assert entry is not None and entry.key == "sanjipeishihezi"
    attempts, _vols = sb._give_plan(text, phrase, entry)
    assert attempts and attempts[0][0] == "registered"
    assert attempts[0][1] == "三级佩饰盒子"
    # 无「（或…）」写法、直写两种名字的文案同样命中
    for body in ("找到一个三级不可培养配饰(2点雅誉)，并将其交给刘家婶",
                 "找到一个三级不可培养盒子(2点雅誉)，并将其交给刘家婶"):
        ent = items.find_by_name(sb.parse_required_item(body) or body)
        assert ent is not None and ent.key == "sanjipeishihezi"


def test_give_plan_tries_same_name_icon_variants():
    """同名两款图标（灵宝天威印橙金/暗红印鉴）给与计划两款都尝试。

    2026-12-09 实机：玩家背包里是第二款渲染，旧面板按图标定位候选格，
    第一款模板找不到时必须继续用第二款图标再扫一轮，否则给与永远空转。
    """
    text = ("急人所急江湖历练任务快去找到一个灵宝天威印(7点雅誉)，"
            "并将其交给余老")
    attempts, _vols = sb._give_plan(text, sb.parse_required_item(text), None)
    assert [(kind, name, ent.icon if ent is not None else None)
            for kind, name, ent in attempts] == [
        ("registered", "灵宝天威印", "item_lingbaotianweiyin.png"),
        ("registered", "灵宝天威印", "item_lingbaotianweiyin_b.png")]
    # 双选一图标快路径同样两款都参与面板定位
    assert sb._choice_give_candidates(text) == [
        ("item_lingbaotianweiyin.png", "灵宝天威印"),
        ("item_lingbaotianweiyin_b.png", "灵宝天威印")]


def test_parse_capture_map_and_match():
    """「到五指山抓回出逃的召唤兽宝宝」→ 目标地图解析/位置匹配。"""
    text = ("贵人相助江湖历练任务到五指山抓回出逃的召唤兽宝宝"
            "（猴宝宝、蟾宫兔宝宝或者赭炎宝宝）并将其带回给主人")
    assert sb.parse_capture_map(text) == "五指山"
    assert sb.parse_capture_map("找到乌鸡国国王交还召唤兽宝宝。") == ""
    assert sb.capture_map_match("五指山", "五指山")
    assert sb.capture_map_match("五指由", "五指山")    # 3 字名容 1 字 OCR 误读
    assert not sb.capture_map_match("五指山", "大唐边境")
    assert not sb.capture_map_match("", "五指山")


def test_capture_tick_arms_and_clears_battle_plan(monkeypatch):
    """捕捉环：追踪出现即注入战斗计划；转为交还阶段 N 轮后清除并复位。"""
    plans = {"plan": None, "cleared": 0}

    def _set(p):
        plans["plan"] = dict(p)

    def _clear():
        plans["plan"] = None
        plans["cleared"] += 1

    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: False)
    monkeypatch.setattr(sb.battle_lib, "set_battle_plan", _set)
    monkeypatch.setattr(sb.battle_lib, "clear_battle_plan", _clear)

    class _Win:
        def capture(self, force_activate=False):
            return None  # 无帧：状态机等待帧不占用 follow

    sb._capture_reset()
    # 2026-11-27 实机 19:12:03 补点链接帧：追踪行尾「兽宝」被半透明面板
    # 背景吃掉（整行读成「…召唤」）——触发词取行首稳定段，仍须命中
    ring = [("到五指山抓回出逃的召唤", (10, 260, 300, 300), 0.99)]
    assert sb._capture_tick(_Win(), ring) is False
    assert plans["plan"]["kind"] == "capture"
    assert plans["plan"]["target_names"] == sb.CAPTURE_BABY_NAMES
    assert sb._CAP_STATE["armed"] and sb._CAP_STATE["target"] == "五指山"

    turn_in = [("找到乌鸡国国王交还召唤兽宝宝。", (10, 260, 300, 300), 0.99)]
    for _ in range(sb.CAPTURE_ABSENT_RESET - 1):
        sb._capture_tick(_Win(), turn_in)
    assert plans["plan"] is not None        # 未达缺失轮数：计划保持（防战斗帧误清）
    sb._capture_tick(_Win(), turn_in)
    assert plans["plan"] is None and not sb._CAP_STATE["armed"]


def test_capture_stand_uses_coordinate_signal(monkeypatch):
    """走位站定走地图坐标直接信号（2026-11-27 用户实机节奏反馈）。

    五指山位置标签背后是动态场景，WalkGuard 像素差分会持续判「移动」并
    落到 3s+1.2s 坐标复核长路径——人物每次走位后白站 ~3s（实测 6s/次）。
    改用坐标：走动时数字变化、站定时连续相同读数即点下一点。
    """
    sb._capture_reset()
    sb._CAP_STATE.update(phase=1)
    monkeypatch.setattr(sb, "_cap_shared_img", lambda w, i: object())
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: 0.0)
    clicks = []
    monkeypatch.setattr(sb.app_utils, "human_click",
                        lambda w, x, y, button="left": clicks.append((x, y)))
    pos = {"v": ("五指山", 100, 100)}
    monkeypatch.setattr(sb, "_cap_pos", lambda w, i: pos["v"])
    guard_calls = []
    monkeypatch.setattr(sb._CAP_WALK_GUARD, "walking",
                        lambda *a, **k: guard_calls.append(1) or False)

    items = [("到五指山抓回出逃的召唤", (10, 260, 300, 300), 0.99)]
    now = 1000.0
    assert sb._capture_step_walk(object(), items, now) is False  # 建基线
    pos["v"] = ("五指山", 104, 100)  # 走动中：坐标变化
    assert sb._capture_step_walk(object(), items, now) is False
    assert sb._capture_step_walk(object(), items, now) is False  # 相同 1/2
    assert sb._capture_step_walk(object(), items, now) is True   # 站定即走位
    assert clicks == [sb.CAPTURE_WALK_POINTS[0]]
    assert guard_calls == []  # 坐标可读：不付像素判定/复核长路径
    # 点击后站定计数清零，重新按坐标累计
    assert sb._CAP_STATE["stand_pos"] is None
    assert sb._CAP_STATE["stand_hits"] == 0


def test_capture_stand_falls_back_to_pixel_when_pos_unreadable(monkeypatch):
    """坐标不可读（加载/遮挡）：回退 WalkGuard 像素判定，未知不点世界。"""
    sb._capture_reset()
    sb._CAP_STATE.update(phase=1)
    monkeypatch.setattr(sb, "_cap_shared_img", lambda w, i: object())
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(sb, "_cap_pos", lambda w, i: None)
    clicks = []
    monkeypatch.setattr(sb.app_utils, "human_click",
                        lambda w, x, y, button="left": clicks.append((x, y)))
    walking = {"v": True}
    monkeypatch.setattr(sb._CAP_WALK_GUARD, "walking",
                        lambda *a, **k: walking["v"])
    items = [("到五指山抓回出逃的召唤", (10, 260, 300, 300), 0.99)]
    assert sb._capture_step_walk(object(), items, 1000.0) is False  # 仍判移动
    walking["v"] = None
    assert sb._capture_step_walk(object(), items, 1000.0) is False  # 无法判断
    walking["v"] = False
    assert sb._capture_step_walk(object(), items, 1000.0) is True   # 像素站定
    assert clicks == [sb.CAPTURE_WALK_POINTS[0]]


def test_parse_dig_target_map_and_coords():
    """挖宝：「到白骨山（237，26）藏宝处」→ (地图,x,y)，地图可变。"""
    assert sb.parse_dig_target("到白骨山（237，26）藏宝处") == ("白骨山", 237, 26)
    assert sb.parse_dig_target("到白骨山 (237, 26) 藏宝处") == ("白骨山", 237, 26)
    assert sb.parse_dig_target("到龙窟四层（12，34）藏宝处") == ("龙窟四层", 12, 34)
    assert sb.parse_dig_target("无关文案") is None
    from src.device import items as item_catalog
    assert item_catalog.item("wabaochutou").storage == item_catalog.TASK_BOX


def test_dig_text_ocr_line_wrap():
    """「藏宝」绿字片段行尾丢字仍要认出挖宝环（2026-11-27 实机）。

    实机帧 OCR：「到北俱芦洲（112,35）」+「处使用挖宝锄头挖出宝藏（」，
    「藏宝」被丢掉；给与阶段「将挖出来的宝藏送给X」不得误判。
    """
    wrapped = ("任务追踪意外之喜[江湖历练任务]到北俱芦洲（112,35）"
               "处使用挖宝锄头挖出宝藏（挖宝锄头在任务道具栏内！")
    assert sb._is_dig_text(wrapped) is True
    assert sb.parse_dig_target(wrapped) == ("北俱芦洲", 112, 35)
    turnin = "任务追踪意外之喜[江湖历练任务]将挖出来的宝藏送给小龙王。"
    assert sb._is_dig_text(turnin) is False
    assert sb._is_dig_text("见多识广[江湖历练任务]去长安城找到程咬金") is False


def test_dig_tick_does_not_block_tracking_click(monkeypatch):
    """挖宝未到达时不得占用轮询：交回 follow 点追踪链接寻路。

    2026-11-27 实机：挖宝环出现后人物原地不动——旧实现非到达帧恒返回
    True，wait_handler 占住内层轮询，follow 看不到签名变化、不点追踪。
    到达后还须连续 DIG_STABLE_POLLS 次位置一致（站定）才右键：寻路穿过
    藏宝点瞬间右键会被服务器判「坐标点不对」（同日 22:09 实机；到达后
    降落不是必须的，用户 2026-11-27）。
    """
    clock = _Clock()
    monkeypatch.setattr(sb, "time", clock)
    sb._DIG_STATE.update(key=None, used=False, used_at=0.0,
                         last_pos_at=0.0, last_try=0.0, last_pos=None,
                         stable=0, tries=0, escalated=False)
    items = [("到方寸后山（39，50）藏宝处", (60, 300, 330, 330), 0.95)]
    used = []

    def _use(*_a, **_k):
        used.append(1)
        return True, "已使用挖宝锄头"

    monkeypatch.setattr(sb.item_use, "use_task_box_item", _use)
    pos = {"v": ("长安城", 100, 100)}
    monkeypatch.setattr(sb.game_map, "read_map_position",
                        lambda w, img=None: pos["v"])

    # 未到达：False（follow 继续正常跟踪、点追踪链接），不碰任务储物格
    assert sb._dig_tick(object(), items, object()) is False
    assert used == []

    # 首次读到到达：站定计数 1 < DIG_STABLE_POLLS，不右键
    pos["v"] = ("方寸后山", 39, 50)
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), items, object()) is False
    assert used == []

    # 位置连续一致（站定）：右键锄头一次，本帧返回 True（帧已过期）
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), items, object()) is True
    assert len(used) == 1

    # 用过之后不重复右键，交回 follow 等待任务推进/消失
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), items, object()) is False
    assert len(used) == 1


def test_dig_tick_rejected_dig_retries(monkeypatch):
    """服务器回「坐标点不对」：解除已用抑制，站定后重新右键。"""
    clock = _Clock()
    monkeypatch.setattr(sb, "time", clock)
    sb._DIG_STATE.update(key=None, used=False, used_at=0.0,
                         last_pos_at=0.0, last_try=0.0, last_pos=None,
                         stable=0, tries=0, escalated=False)
    items = [("到北俱芦洲（112,35）处使用挖宝锄头挖出宝藏（",
              (20, 247, 222, 290), 0.95)]
    used = []
    monkeypatch.setattr(
        sb.item_use, "use_task_box_item",
        lambda *_a, **_k: (used.append(1), (True, "已使用"))[1])
    monkeypatch.setattr(sb.game_map, "read_map_position",
                        lambda w, img=None: ("北俱芦洲", 112, 35))

    # 站定 2 次 → 右键一次（未站定时不右键）
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), items, object()) is False  # 站定 1
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), items, object()) is True   # 右键
    assert len(used) == 1

    # 拒绝对话框入场：used 解除；对话框在帧上时不右键
    fail_items = items + [("坐标点不对", (500, 380, 560, 400), 0.99)]
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), fail_items, object()) is False
    assert sb._DIG_STATE["used"] is False

    # 对话框消失、站定恢复后重试（DIG_RETRY_INTERVAL 后）
    clock.sleep(sb.DIG_RETRY_INTERVAL)
    assert sb._dig_tick(object(), items, object()) is False  # 站定计数 1
    clock.sleep(sb.DIG_POS_POLL)
    assert sb._dig_tick(object(), items, object()) is True
    assert len(used) == 2


# ---- 答题类（千古一题） ----

def _quiz_qitems(question):
    """合成答题帧 OCR：问题行 + 4 个选项 + 世界浮名（不参与）。"""
    return [
        (question, [436, 382, 546, 403], 0.99),
        ("都尉朝天跃马归", [434, 400, 544, 421], 1.0),
        ("青云之交不可攀", [434, 417, 544, 438], 1.0),
        ("银鞍紫轻照云日", [435, 433, 544, 454], 0.9),
        ("扶摇直上九万里", [434, 450, 544, 472], 0.997),
        ("幽冥地鬼", [620, 500, 700, 520], 1.0),
    ]


def _patch_quiz(monkeypatch, qitems, green=None):
    calls = {"safe": [], "once": []}
    if green is None:
        green = {t for t, _r, _s in qitems
                 if t.startswith(("都尉", "青云", "银鞍", "扶摇"))}
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: 0.99)
    monkeypatch.setattr(sb.game_map, "ocr_region",
                        lambda _img, _region: (qitems, None))
    monkeypatch.setattr(sb.task_tracker, "is_green_text",
                        lambda _img, _rect: any(
                            t in green and _rect == r
                            for t, r, _s in qitems))
    monkeypatch.setattr(sb, "click_green_option_safe",
                        lambda _w, _its, _img, text, prefix="":
                        calls["safe"].append(text) or True)
    monkeypatch.setattr(sb, "_click_green_option_once",
                        lambda _w, _its, _img, text, prefix="":
                        calls["once"].append(text) or True)
    return calls


def test_quiz_tick_answers_known_poem(monkeypatch):
    """白字问上一句 + 绿字选项 → 点内置的下一句；世界浮名不参与。"""
    calls = _patch_quiz(monkeypatch, _quiz_qitems("大鹏一日同风起"))
    items = [("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997)] \
        + _quiz_qitems("大鹏一日同风起")
    assert sb._quiz_tick(None, items, object()) is True
    assert calls == {"safe": ["扶摇直上九万里"], "once": []}


def test_quiz_tick_starts_intro_and_first_option_fallback(monkeypatch):
    """开场白点开始选项；题库未收录时兜底点第一个（最上方）绿色选项。"""
    calls = _patch_quiz(monkeypatch, _quiz_qitems("甲乙丙丁戊己庚"))
    intro = [
        ("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997),
        ("呵，原来是来寻求答案的，那也是知道的规矩了！来吧，回答我的千古三题",
         [435, 381, 940, 401], 0.999),
        ("这人到底靠谱不……也罢横竖一试", [435, 417, 664, 437], 0.973),
        ("找你有其他事情", [435, 435, 544, 456], 0.999),
    ]
    assert sb._quiz_tick(None, intro, object()) is True
    assert calls["safe"] == ["这人到底靠谱不"]

    sb._QUIZ_FALLBACK.update(text="", at=0.0)
    items = [("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997)] \
        + _quiz_qitems("甲乙丙丁戊己庚")
    assert sb._quiz_tick(None, items, object()) is True
    assert calls["once"] == ["都尉朝天跃马归"]  # 第一个选项，不再随机


def test_quiz_tick_long_question_options_fallback(monkeypatch):
    """非诗句题（好友好感度问答）问题行识别不出时仍兜底点第一个选项。

    2026-11-30 用户实机：问题「你对以下哪位好友的友好度已达到5000」不在
    题库、长度也超出诗句问题行判定，旧实现一次都不点、答题永久卡住。
    """
    friend = [
        ("你对以下哪位好友的友好度已达到5000", [433, 350, 695, 366], 0.99),
        ("清梦曜星河", [435, 371, 527, 388], 1.0),
        ("星爵风神", [435, 388, 500, 405], 1.0),
        ("【乾坤借速】", [433, 495, 540, 512], 0.9),
    ]
    green = {"清梦曜星河", "星爵风神", "【乾坤借速】"}
    calls = _patch_quiz(monkeypatch, friend, green=green)
    sb._QUIZ_FALLBACK.update(text="", at=0.0)
    items = [("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997)] + friend
    assert sb._quiz_tick(None, items, object()) is True
    assert calls["once"] == ["清梦曜星河"] and calls["safe"] == []
    # 同文案 3s 内不连点（防点错后每轮询连点）
    assert sb._quiz_tick(None, items, object()) is True
    assert calls["once"] == ["清梦曜星河"]


def test_quiz_ring_tolerates_misread_and_rejects_others():
    """环判定容错：「千」被误读成「干/F」仍认千古一题；其他环不命中。"""
    assert sb._quiz_ring(
        [("·千古一题[江湖历练任务]", (9, 230, 191, 252), 0.99)])
    assert sb._quiz_ring([
        ("题[江湖历练任务]", (66, 231, 190, 252), 1.0),
        ("F古", (31, 234, 57, 250), 0.94),
        ("正到处找饱学之士回答他的干古谜题，前往一试吧",
         (21, 266, 222, 289), 0.98),
    ])
    assert not sb._quiz_ring([
        ("见多识广[江湖历练任务]", (9, 230, 191, 252), 0.99),
        ("找到狮驼岭的嬷嬷并与其对话。", (9, 250, 190, 271), 0.99),
    ])


def test_quiz_tick_frameless_dialog_misread_ring_fallback(monkeypatch):
    """「千」误读 + 无边框暗色对话框（模板分 0.70）：仍兜底点第一个选项。

    2026-11-30 用户实机：追踪标题读成「题[江湖历练任务]」「F古」、描述
    读成「他的干古谜题」，好友好感度题的暗色无边框框标准对话框模板分
    仅 0.704——旧判定（「千古」+ 模板门 0.79）双重失配，答题无人点击。
    """
    friend = [
        ("你对以下哪位好友的友好度已达到5000", [438, 348, 707, 366], 1.0),
        ("清梦曜星河", [436, 367, 515, 389], 1.0),
        ("星爵风神", [435, 381, 502, 406], 1.0),
        ("【乾坤借速】", [440, 503, 526, 524], 1.0),
    ]
    green = {"清梦曜星河", "星爵风神", "【乾坤借速】"}
    calls = _patch_quiz(monkeypatch, friend, green=green)
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: 0.70)
    sb._QUIZ_FALLBACK.update(text="", at=0.0)
    items = [
        ("题[江湖历练任务]", [66, 231, 190, 252], 1.0),
        ("F古", [31, 234, 57, 250], 0.94),
        ("正到处找饱学之士回答他的干古谜题，前往一试吧",
         [21, 266, 222, 289], 0.98),
    ] + friend
    assert sb._quiz_tick(None, items, object()) is True
    assert calls["once"] == ["清梦曜星河"]


def test_quiz_tick_long_dialog_without_options_does_not_click(monkeypatch):
    """三题后的收尾长对话（无绿字选项）不兜底点屏/点选项。"""
    dialog = [
        ("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997),
        ("好！果然英雄出少年，这千古谜题也算是难不倒你",
         [435, 381, 940, 401], 0.999),
    ]
    calls = _patch_quiz(monkeypatch, dialog, green=set())
    sb._QUIZ_FALLBACK.update(text="", at=0.0)
    assert sb._quiz_tick(None, dialog, object()) is False
    assert calls == {"safe": [], "once": []}


# ---- 千古一题问答会话结束补点（2026-11-28 用户反馈） ----

def _patch_quiz_session(monkeypatch):
    """会话补点测试环境：可控时钟/对话模板分/追踪签名/点链接记录。"""
    clock = _Clock()
    monkeypatch.setattr(sb.time, "time", clock.time)
    state = {"score": 0.99, "sig": "千古一题灵儿"}
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: state["score"])
    monkeypatch.setattr(sb, "_track_sig_key", lambda _its, _img: state["sig"])
    clicks = []
    monkeypatch.setattr(sb.task_tracker, "track_task",
                        lambda _w, _t, **k: clicks.append(k) or (True, "ok"))
    monkeypatch.setattr(sb.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    sb._QUIZ_SESSION.update(seen=False, sig="", reclicked=False, gone_at=0.0)
    items = [("千古一题[江湖历练任务]", (9, 230, 191, 252), 0.997)]
    frame = np.zeros((831, 1378, 3), np.uint8)
    return clock, state, clicks, items, frame


def test_quiz_session_reclick_when_track_unchanged(monkeypatch):
    """对话关闭、追踪文案未变（同型连环环）→ 立即补点追踪链接一次，
    不再等 15s 寻路看门狗；已补点后不重复点击。"""
    clock, state, clicks, items, frame = _patch_quiz_session(monkeypatch)
    # 对话在场：建立会话，不动作
    assert sb._quiz_session_tick(None, items, frame) is False
    # 对话关闭：宽限期内不补点（等追踪面板更新）
    state["score"] = 0.0
    assert sb._quiz_session_tick(None, items, frame) is False
    clock.sleep(sb.QUIZ_RECLICK_GRACE + 0.1)
    assert sb._quiz_session_tick(None, items, frame) is True
    assert len(clicks) == 1 and clicks[0]["pre_items"] is not None
    # 已补点：不重复点击
    assert sb._quiz_session_tick(None, items, frame) is False
    assert len(clicks) == 1
    # 新问答对话出现：会话重新武装，下次关闭可再补点
    state["score"] = 0.99
    assert sb._quiz_session_tick(None, items, frame) is False
    state["score"] = 0.0
    assert sb._quiz_session_tick(None, items, frame) is False  # 宽限期起点
    clock.sleep(sb.QUIZ_RECLICK_GRACE + 0.1)
    assert sb._quiz_session_tick(None, items, frame) is True
    assert len(clicks) == 2


def test_quiz_session_no_reclick_when_track_changed(monkeypatch):
    """对话关闭后追踪文案已变（下一环换类型/目标）→ 不补点，交 follow
    正常链点新链接；非千古一题环整段零动作。"""
    clock, state, clicks, items, frame = _patch_quiz_session(monkeypatch)
    assert sb._quiz_session_tick(None, items, frame) is False  # 会话建立
    state["score"] = 0.0
    state["sig"] = "千古一题马面"
    clock.sleep(sb.QUIZ_RECLICK_GRACE + 0.1)
    assert sb._quiz_session_tick(None, items, frame) is False
    assert clicks == []
    assert sb._QUIZ_SESSION["seen"] is False  # 状态复位：换了环不再补点
    # 非千古一题环：无对话也不动作
    other = [("挖宝[江湖历练任务]", (9, 230, 191, 252), 0.997)]
    assert sb._quiz_session_tick(None, other, frame) is False
    assert clicks == []


# ---- 追踪签名（见多识广环目标切换，2026-11-27 实机） ----

def _track_items(title, first_line):
    return [(title, (30, 250, 210, 274), 0.99),
            (first_line, (39, 268, 330, 290), 0.99)]


def test_visit_ring_signature_detects_target_change():
    """见多识广环推进只改行首 NPC 名：签名须检出（默认标题+首行签名
    相似度 0.818/0.909 被当 OCR 抖动过滤，实机每次多等 15s 看门狗）；
    单字误读仍按未变化过滤（不重复点链接）；非拜访环沿用默认签名。"""
    from src.workflows.follow import _signatures_similar

    def sig(line):
        return sb._track_sig_key(
            _track_items("见多识广[江湖历练任务]", line), None)

    a = sig("女儿国国王见多识广，前往拜")
    b = sig("灵儿见多识广，前往拜访一下")
    c = sig("仙女见多识广，前往拜访一下")
    assert a and b and c
    assert not _signatures_similar(a, b)     # 女儿国国王 → 灵儿
    assert not _signatures_similar(b, c)     # 灵儿 → 仙女
    assert _signatures_similar(b, sig("灵几见多识广，前往拜访一下"))

    # 环名不在首行的环：默认「标题+首行」签名（保留行尾目标 NPC）
    give = sb._track_sig_key(_track_items(
        "急人所急[江湖历练任务]",
        "快去找到一个9-12属性的炼妖石(2点雅誉），并将其交给蟹将"), None)
    assert "蟹将" in give


def _give_sig_items(target_line, first="快去找到一个天书残卷一或二"):
    return [
        ("·急人所急[江湖历练任务]", (13, 231, 189, 252), 0.99),
        (first, (23, 251, 209, 271), 0.99),
        (target_line, (22, 265, 222, 290), 0.99),
    ]


def test_give_ring_signature_detects_target_change():
    """给与环同物品换 NPC：签名须检出（2026-12-05 实机「没有寻路」）。

    给完「天书残卷一或二 → 阎罗王」，下一环同样要天书残卷一或二、只换
    目标（张小虎）。默认签名（标题+首行）只到物品名，两环完全相同 →
    follow 不点新链接，人物站定约 2.5 分钟（直到 OCR 抖动碰巧改签名）。
    签名按「环名|给与目标」后，2 字目标切换立即检出；同一目标的 1↔2 字
    读法抖动仍按未变化过滤。
    """
    from src.workflows.follow import _signatures_similar

    sb._reset_give_target_mem()
    a = sb._track_sig_key(_give_sig_items("(3点雅誉)，并将其交给阎罗"), None)
    b = sb._track_sig_key(_give_sig_items("(3点雅誉)，并将其交给张小"), None)
    assert a and b and a != b
    assert not _signatures_similar(a, b)      # 阎罗 → 张小：立即检出
    assert _signatures_similar(
        b, sb._track_sig_key(
            _give_sig_items("(3点雅誉)，并将其交给张小虎"), None))
    # 目标名未读出（行尾截断）：沿用同环记忆目标（张小），不退回默认
    # 签名——「环名|目标」↔默认签名相似度仅 ~0.29，同一任务会被当成
    # 变化反复点链接/重查背包（2026-12-06 实机 18:34）。
    c = sb._track_sig_key(_give_sig_items("(3点雅誉)，并将其交给"), None)
    assert c == b
    assert _signatures_similar(c, b)


def test_give_ring_signature_memory_stops_read_flip():
    """同一环目标名读/未读翻转不再触发签名变化（2026-12-06 实机 18:34）。

    实机追踪文案「…并将其交给长」+ 下一行「寿老人」：OCR 有时把首字
    并进子句行（目标「长」），有时子句在「交给」处截断（逐行解析为空）
    → 旧逻辑退回默认签名（标题+首行），两形态相似度 ~0.29，follow 判
    任务变化重按链接并重查背包（18:34:13/16/23/25 连查四次，第四次撞上
    对话框悬停失效，误去庭院打造）。同环记忆：未读出沿用「长」，读法
    升级（长→长寿老人）也保留首次读法；换物品（新环）才退回默认签名。
    """
    from src.workflows.follow import _signatures_similar

    sb._reset_give_target_mem()

    def sig(target_line, first="快去找到一个属性13的炼妖石(5"):
        return sb._track_sig_key(_give_sig_items(target_line, first), None)

    a = sig("点雅誉)，并将其交给长")
    assert a == "急人所急长"
    b = sig("点雅誉)，并将其交给")            # 目标行截断：沿用记忆
    assert b == a
    c = sig("点雅誉)，并将其交给长寿老人")     # 整名读出（前缀扩展）：保留首次读法
    assert c == a
    assert "江湖历练任务快去找到" not in b      # 不再退回默认签名
    # 换物品（新环）且目标未读出：不沿用旧目标，默认签名含新物品名
    d = sig("点雅誉)，并将其交给", first="快去找到一个千年寒铁")
    assert "千年寒铁" in d
    assert not _signatures_similar(a, d)


def test_quiz_ring_signature_target_only():
    """千古一题签名只取行首目标 NPC 名（2026-11-28 用户反馈）。

    连环两个千古一题环追踪文案基本相同，只差行首 NPC 名（灵儿→马面）：
    默认「标题+首行」签名相似度 ≈0.89 ≥ 0.8 被当 OCR 抖动过滤、不点新
    链接，只能等 15s 寻路看门狗补点。签名只取目标名后切换立即检出、
    单字误读仍过滤；半行过渡帧（如实机「…江湖历练任务孤」）返回空串，
    不作变化信号（防半行/全行翻转把同一条链接连点两次）。
    """
    from src.workflows.follow import _signatures_similar

    def sig(line):
        return sb._track_sig_key(
            _track_items("千古一题[江湖历练任务]", line), None)

    a = sig("灵儿正到处找饱学之士回答他的千古谜题，前往一试吧！")
    b = sig("马面正到处找饱学之士回答他的千古谜题，前往一试吧！")
    assert a and b and a != b
    assert not _signatures_similar(a, b)      # 灵儿 → 马面：立即检出
    assert _signatures_similar(
        a, sig("灵几正到处找饱学之士回答他的千古谜题，前往一试吧！"))
    assert sig("孤") == ""                     # 半行过渡帧：不作信号
    assert sig("的千古谜题，前往一试吧！") == ""  # 行首名未读出：不作信号


def test_quiz_signature_zoom_fallback_recovers_title_only(monkeypatch):
    """正文整段漏检（只剩标题）时，任务块 2x 重识别兜底出签名。

    2026-12-15 实机：追踪正文压在明亮柳树上，区域快引擎只读出标题行，
    签名恒空 → follow 外层「内容不可读」静默等待不点链接，人物站定
    >3 分钟。2x 重识别读全后签名恢复为「千古一题|五指山土地」。
    """
    recovered = [
        ("·千古一题[江湖历练任务]", [12, 232, 190, 251], 0.98),
        ("五指山土地正到处找饱学之士", [23, 252, 219, 269], 1.0),
        ("回答他的千古谜题，前往一试", [22, 268, 221, 287], 0.98),
        ("吧！。", [20, 285, 65, 304], 0.99),
    ]
    monkeypatch.setattr(sb, "_task_block_zoom_items",
                        lambda _img: recovered)
    title_only = [("千古一题[江湖历练任务]", (20, 230, 191, 254), 1.0)]
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert sb._track_sig_key(title_only, img) == "千古一题五指山土地"


def test_signature_zoom_fallback_empty_keeps_empty(monkeypatch):
    """2x 重识别也无结果：签名仍为空（过渡帧语义不变）。"""
    monkeypatch.setattr(sb, "_task_block_zoom_items", lambda _img: [])
    title_only = [("千古一题[江湖历练任务]", (20, 230, 191, 254), 1.0)]
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert sb._track_sig_key(title_only, img) == ""


def test_sig_zoom_items_cached_per_frame(monkeypatch):
    """同一帧对象的 2x 重识别只执行一次（签名/进度共用，省 OCR）。"""
    calls = []

    def fake_zoom(_img):
        calls.append(1)
        return []

    monkeypatch.setattr(sb.task_tracker, "ocr_task_block_zoom", fake_zoom)
    sb._SIG_ZOOM_REF = None
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    sb._task_block_zoom_items(img)
    sb._task_block_zoom_items(img)
    assert len(calls) == 1


def test_lingxin_ring_signature_target_only():
    """灵心巧手签名只取行首目标 NPC 名（2026-12-04 用户实机）。

    追踪行「X收藏了神秘宝贝，过去打听一下吧！。」环名不在正文，任务
    推进只改行首 NPC 名（飞龙神兵→灵兽大仙：默认标题+首行签名相似度
    0.818 ≥ 0.8 被当 OCR 抖动过滤，任务已变、链接可点却不点，人物
    站定约 2 分钟）。签名只取目标名后切换立即检出、标点抖动仍过滤；
    行首名未读出（过渡帧）返回空串，不作变化信号。
    """
    from src.workflows.follow import _signatures_similar

    def sig(line):
        return sb._track_sig_key(
            _track_items("灵心巧手[江湖历练任务]", line), None)

    a = sig("飞龙神兵收藏了神秘宝贝，过去打听一下吧！。")
    b = sig("灵兽大仙收藏了神秘宝贝，过去打听一下吧！。")
    assert a and b and a != b
    assert not _signatures_similar(a, b)      # 飞龙神兵 → 灵兽大仙：立即检出
    assert _signatures_similar(
        b, sig("灵兽大仙收藏了神秘宝贝，过去打听一下吧"))  # 标点抖动过滤
    assert sig("收藏了神秘宝贝，过去打听一下吧！。") == ""  # 行首名未读出


def test_txwz_ring_signature_target_only():
    """天下无贼签名只取行首受害者 NPC 名（2026-12-10 用户实机）。

    追踪行「X频频遭贼骚扰，过去查探一下。」连环两个天下无贼环只换
    行首受害者名（云紫仙→凤姑娘）：默认标题+首行签名相似度 0.88 ≥ 0.8
    被当 OCR 抖动过滤，战斗打完后任务已变、链接可点却不点，人物站定
    约 2 分钟（17:02:56 战斗结束 → 17:05:01 对话框出现才恢复）。签名
    只取受害者名后切换立即检出；「频」字数/行尾截断抖动按未变化过滤；
    行首名未读出（过渡帧）返回空串，不作变化信号。
    """
    from src.workflows.follow import _signatures_similar

    def sig(line):
        return sb._track_sig_key(
            _track_items("天下无贼[江湖历练任务]", line), None)

    a = sig("云紫仙频频遭贼骚扰，过去查探一下。")
    b = sig("凤姑娘频频遭贼骚扰，过去查探一下。")
    assert a and b and a != b
    assert not _signatures_similar(a, b)      # 云紫仙 → 凤姑娘：立即检出
    assert _signatures_similar(
        b, sig("凤姑娘频遭贼骚扰，过去查探一下。"))   # 「频」字数抖动过滤
    assert _signatures_similar(
        b, sig("凤姑娘频频遭贼骚扰，过去查"))         # 行尾截断过滤
    assert sig("频频遭贼骚扰，过去查探一下。") == ""   # 行首名未读出：不作信号


# ---- 庭院打造类给与（灵宝物品，用户 2026-11-27） ----

def _give_track_items(first, second):
    return [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.994),
            (first, (30, 252, 220, 270), 0.918),
            (second, (30, 268, 199, 289), 0.966)]


def test_courtyard_craft_key_recovers_dropped_item_name():
    """追踪 OCR 掉字（属性13的武袍）仍识别为可打造武帝袍，先查背包。

    2026-11-30 实机：17:30 背包预检读到「属性13的武帝袍」跳过打造；
    17:31 给与读成「属性13的武袍」掉进全格悬停。掉字文本也必须走
    同一背包预检/打造触发。
    """
    key, item, target = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个属性13的武袍(9", "点雅誉），并将其交给山鬼"))
    assert item == "属性13的武袍" and target == "山鬼"
    assert key == (sb.norm_text("武帝袍"), sb.norm_text("山鬼"))
    assert sb._courtyard_craft_item_name(
        "属性13的武袍", "属性13的武袍(9点雅誉)") == "武帝袍"


def test_resolve_attr_item_name_recovers_ocr_dropout():
    """「武袍」→「武帝袍」唯一恢复；类别/精确名/歧义名保持原样。

    世界浮名混入的物品名（「灵犀楚曲角」→灵犀角）同样恢复——用户
    2026-12-05 口径「这种一定是炼妖石」，由炼妖石子序列匹配兜底。
    """
    assert sb._resolve_attr_item_name("武袍") == "武帝袍"
    assert sb._resolve_attr_item_name("武帝袍") == "武帝袍"
    assert sb._resolve_attr_item_name("炼妖石") == "炼妖石"
    assert sb._resolve_attr_item_name("灵宝天印") == "灵宝天印"
    assert sb._resolve_attr_item_name("灵犀楚曲角") == "灵犀角"
    assert sb._resolve_attr_item_name("") == ""


def test_courtyard_craft_key_craftable_give():
    """可打造给与环解析出（物品, 目标）；非可打造/非给与不触发。"""
    # 灵宝前缀：未登记灵宝物品也去打造
    key, item, target = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个灵宝天威印(7", "点雅誉），并将其交给莽汉"))
    assert item == "灵宝天威印" and target == "莽汉"
    assert key == (sb.norm_text("灵宝天威印"), sb.norm_text("莽汉"))
    # 属性前缀的可打造物品（2026-11-27 实机忆梦符）：键剥离「属性13的」
    key2, item2, target2 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个属性13的忆梦符(9", "点雅誉），并将其交给饲马小仙"))
    assert item2 == "属性13的忆梦符" and target2 == "饲马小仙"
    assert key2 == (sb.norm_text("忆梦符"), sb.norm_text("饲马小仙"))
    # 属性13的云罗帐默认也配置庭院打造（用户 2026-11-28 实机太白金星）
    key3, item3, target3 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个属性13的云罗帐(9", "点雅誉），并将其交给太白金星"))
    assert item3 == "属性13的云罗帐" and target3 == "太白金星"
    assert key3 == (sb.norm_text("云罗帐"), sb.norm_text("太白金星"))
    # 其余炼妖石同理（用户 2026-11-28：属性13的武帝袍等也默认庭院打造）
    key4, item4, target4 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个属性13的武帝袍(7", "点雅誉），并将其交给莽汉"))
    assert item4 == "属性13的武帝袍" and target4 == "莽汉"
    assert key4 == (sb.norm_text("武帝袍"), sb.norm_text("莽汉"))
    # 非可打造物品（天书残卷）不触发
    assert sb._courtyard_craft_key(_give_track_items(
        "快去找到一个天书残卷三(3", "点雅誉），并将其交给高小姐"))[0] is None
    # 2026-12-15 用户：猕猴桃、琼浆玉液也可庭院打造（给与目标照常解析）
    key7, item7, target7 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个猕猴桃(4", "点雅誉），并将其交给黑熊精"))
    assert item7 == "猕猴桃" and target7 == "黑熊精"
    assert key7 == (sb.norm_text("猕猴桃"), sb.norm_text("黑熊精"))
    key8, item8, target8 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个琼浆玉液(6", "点雅誉），并将其交给彩翼仙子"))
    assert item8 == "琼浆玉液" and target8 == "彩翼仙子"
    assert key8 == (sb.norm_text("琼浆玉液"), sb.norm_text("彩翼仙子"))
    # 类别型属性给与（炼妖石）：类别内条目可打造，同样触发（用户
    # 2026-11-30：先查背包，没有就去打造）；键带类别与属性区间
    key5, item5, target5 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个属性13的炼妖石(2", "点雅誉），并将其交给梅花仙"))
    assert item5 == "属性13的炼妖石" and target5 == "梅花仙"
    assert key5 == (sb.norm_text("炼妖石"), 13, 13, sb.norm_text("梅花仙"))
    key6, item6, _target6 = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个9-12属性的炼妖石(2", "点雅誉），并将其交给乌鸡国御林军"))
    assert item6 == "9-12属性的炼妖石"
    assert key6 == (sb.norm_text("炼妖石"), 9, 12,
                    sb.norm_text("乌鸡国御林军"))
    # 灵宝物品但没有给与目标（非给与环）不触发
    assert sb._courtyard_craft_key(_give_track_items(
        "去长安看看灵宝天威印", "这宝贝真不错"))[0] is None


def test_give_item_similar_handles_tail_contamination():
    """目标记忆的物品门控：截断/尾部拼接判同一件，不同物品判换环。"""
    # 截断（少尾巴）
    assert sb._give_item_similar("属性13的炼妖", "属性13的炼妖石")
    # 尾部被子句/世界浮名拼接（两串不是完整前缀，共同前缀 ≥6 字）
    assert sb._give_item_similar("属性13的炼妖石",
                                 "属性13的炼妖并将其交给寿老人")
    # 不同物品（差异落在「属性13的」之后）
    assert not sb._give_item_similar("属性13的忆梦符", "属性13的炼妖石")
    # 物品行未读出：无法判定，沿用记忆
    assert sb._give_item_similar("", "属性13的炼妖石")


def test_courtyard_craft_key_stable_target_with_memory():
    """背包预检目标用同环记忆：世界浮名不再拼成目标、缓存键不抖动。

    2026-12-06 实机 18:34：子句行截断时整段拼接兜底把世界浮名当目标
    （「寿老人★闻炼妖」「梦境主宰有灰飞烟灭」），`_CRAFT_TASK_STATE`
    单条缓存被逐帧变化的键冲掉 → 每次签名翻转都重扫背包。改为逐行
    解析 + 同环记忆后：同环下一帧沿用「长」，键与上一帧一致（缓存
    命中）；没有记忆的截断帧不把世界浮名当给与目标。
    """
    sb._reset_give_target_mem()
    key, _item, target = sb._courtyard_craft_key(_give_track_items(
        "快去找到一个属性13的炼妖石(5", "点雅誉），并将其交给长"))
    assert target == "长"
    assert key == (sb.norm_text("炼妖石"), 13, 13, sb.norm_text("长"))
    # 同一环下一帧：子句截断 + 世界浮名行（x<PANEL_MAX_X 会被整段拼接吞掉）
    items = _give_track_items(
        "快去找到一个属性13的炼妖石(5", "点雅誉)，并将其交给")
    items.append(("寿老人★闻炼妖", (180, 300, 320, 320), 0.9))
    key2, _item2, target2 = sb._courtyard_craft_key(items)
    assert target2 == "长"
    assert key2 == key
    # 无记忆时：世界浮名不得成为给与目标（旧整段拼接会拼成
    # 「寿老人★闻炼妖」→ 误触发背包预检）
    sb._reset_give_target_mem()
    assert sb._courtyard_craft_key(items)[0] is None


def test_courtyard_craft_guard_once_per_key(monkeypatch):
    """同一物品+目标只打造一次；目标变化或文案切走再回来会重新打造。"""
    calls = []
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item",
                        lambda win, name, prefix="", attr_value=None:
                        (False, "背包未找到"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, item, prefix="":
                        calls.append(item) or (True, "已打造"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    items = _give_track_items("快去找到一个灵宝天威印(7",
                              "点雅誉），并将其交给莽汉")
    sb._courtyard_craft_guard(None, items, None)
    sb._courtyard_craft_guard(None, items, None)
    assert calls == ["灵宝天威印"]
    # 给与目标变化：上一件已交给前一个 NPC，需要再打造
    sb._courtyard_craft_guard(None, _give_track_items(
        "快去找到一个灵宝天威印(7", "点雅誉），并将其交给老猴精"), None)
    assert calls == ["灵宝天威印", "灵宝天威印"]
    # 文案切到非打造环：状态复位；再回到同一键重新打造
    sb._courtyard_craft_guard(None, _give_track_items(
        "去洛阳城找萧举人", "继续周游江湖"), None)
    assert sb._CRAFT_TASK_STATE["key"] is None
    sb._courtyard_craft_guard(None, items, None)
    assert calls == ["灵宝天威印"] * 3


def test_courtyard_craft_guard_recovers_glued_honor_name(monkeypatch):
    """雅誉括号开头被 OCR 丢掉（「灵宝天威印点雅誉」）→ 按规范名打造。

    2026-12-09 实机：追踪「灵宝天威印(21点雅誉)」读成「灵宝天威印点
    雅誉」，名称把「点雅誉」一起吞了（用户报告「物品错误，应该是
    灵宝天威印」）。名称须剥掉雅誉片段，目录可打造条目用规范名。
    """
    text = ("急人所急[江湖历练任务]快去找到一个灵宝天威印点雅誉)，"
            "并将其交给余老")
    assert sb.parse_required_item(text) == "灵宝天威印"
    # 「获得/获取N点雅誉」整段粘连同样剥掉
    assert sb.parse_required_item(
        "找到一个灵宝天威印获取21点雅誉)，并将其交给余老") == "灵宝天威印"
    assert sb._courtyard_craft_item_name(
        "灵宝天威印点雅誉", text) == "灵宝天威印"
    calls = []
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item",
                        lambda win, name, prefix="", attr_value=None:
                        (False, "背包未找到"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, item, prefix="":
                        calls.append(item) or (True, "已打造"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard(
        None, _give_track_items("快去找到一个灵宝天威印",
                                "点雅誉)，并将其交给余老"), None)
    assert calls == ["灵宝天威印"]


def test_courtyard_craft_guard_bag_hit_skips_craft(monkeypatch):
    """背包已有任务物品 → 跳过庭院打造（用户 2026-11-28 规则）。"""
    calls = []
    checks = []

    def _bag_has(win, name, prefix="", attr_value=None):
        checks.append(name)
        return True, "背包已有「灵宝天威印」（直接检测到）"

    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item", _bag_has)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: calls.append(1) or (True, "已打造"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    items = _give_track_items("快去找到一个灵宝天威印(7",
                              "点雅誉），并将其交给莽汉")
    sb._courtyard_craft_guard(None, items, None)
    assert calls == []
    assert checks == ["灵宝天威印"]
    assert sb._CRAFT_TASK_STATE["done"] is True
    # 同一键再次进入：不再查背包（背检也只做一次）
    sb._courtyard_craft_guard(None, items, None)
    assert checks == ["灵宝天威印"]


def test_courtyard_craft_guard_category_checks_bag_then_crafts(monkeypatch):
    """类别型属性给与（属性13的炼妖石）：先查背包类别全部候选，缺物打造。

    用户 2026-11-30：遇到这个任务先检查背包里有没有，没有就去打造。
    背包已有达标物品（普通款属性行/打造款名称前缀）则跳过打造。
    """
    checks, crafts = [], []
    state = {"found": False}

    def _bag_cat(win, cat, low, high, prefix=""):
        checks.append((cat, low, high))
        return state["found"], "背包类别检索"

    monkeypatch.setattr(sb.courtyard_craft, "bag_has_category_item", _bag_cat)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, item, prefix="":
                        crafts.append(item) or (True, "已打造"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    items = _give_track_items("快去找到一个属性13的炼妖石(2",
                              "点雅誉），并将其交给梅花仙")
    sb._courtyard_craft_guard(None, items, None)
    assert checks == [("炼妖石", 13, 13)]
    assert crafts == ["属性13的炼妖石"]
    # 同一环已打造：不再查背包、不再打造
    sb._courtyard_craft_guard(None, items, None)
    assert len(checks) == 1 and len(crafts) == 1
    # 下一环（目标变化）：背包已有达标物品 → 跳过打造
    state["found"] = True
    sb._courtyard_craft_guard(None, _give_track_items(
        "快去找到一个属性13的炼妖石(2", "点雅誉），并将其交给灵儿"), None)
    assert checks[-1] == ("炼妖石", 13, 13)
    assert len(crafts) == 1


def test_courtyard_craft_guard_passes_attr_for_named_attr_item(monkeypatch):
    """「属性13的云罗帐」背包预检带属性值：同名不同属性须悬停复核。"""
    seen = {}

    def _bag_has(win, name, prefix="", attr_value=None):
        seen.update(name=name, attr=attr_value)
        return None, "背包预检未完成"

    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item", _bag_has)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, item, prefix="": (True, "已打造"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard(None, _give_track_items(
        "快去找到一个属性13的云罗帐(9", "点雅誉），并将其交给太白金星"), None)
    assert seen == {"name": "云罗帐", "attr": 13}
    # 普通可打造物品（无属性前缀）不带属性值
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard(None, _give_track_items(
        "快去找到一个灵宝天威印(7", "点雅誉），并将其交给莽汉"), None)
    assert seen == {"name": "灵宝天威印", "attr": None}


def test_courtyard_craft_guard_retries_then_escalates(monkeypatch):
    """打造失败按次数重试；连续失败累计 fails（3 次升级 ERROR 由日志层）。"""
    calls = []
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item",
                        lambda win, name, prefix="", attr_value=None:
                        (False, "背包未找到"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, item, prefix="":
                        calls.append(item) or (False, "面板未出现"))
    monkeypatch.setattr(sb.time, "sleep", lambda _s: None)
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    items = _give_track_items("快去找到一个灵宝天威印(7",
                              "点雅誉），并将其交给莽汉")
    sb._courtyard_craft_guard(None, items, None)
    assert len(calls) == sb.COURTYARD_CRAFT_ATTEMPTS
    assert sb._CRAFT_TASK_STATE["fails"] == 1
    sb._courtyard_craft_guard(None, items, None)
    assert sb._CRAFT_TASK_STATE["fails"] == 2


def test_capture_first_walk_after_landing_is_immediate(monkeypatch):
    """降落完成即站定：首次走位不等坐标复核，直接右键走位。

    用户 2026-11-27 实机：降落成功 21:40:01 → 首次右键 21:40:05，白等
    4s；降落本身不会遇敌，人物落地即站立，直接点走位点即可。后续走位
    仍按坐标站定判定（走动中不点世界）。
    """
    sb._capture_reset()
    sb._CAP_STATE.update(phase=1, first_walk=True)
    monkeypatch.setattr(sb, "_cap_shared_img", lambda w, i: object())
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: 0.0)
    clicks = []
    monkeypatch.setattr(sb.app_utils, "human_click",
                        lambda w, x, y, button="left": clicks.append((x, y)))
    stand_calls = []
    monkeypatch.setattr(sb, "_capture_stand_update",
                        lambda pos: stand_calls.append(pos) or False)
    items = [("到五指山抓回出逃的召唤", (10, 260, 300, 300), 0.99)]
    assert sb._capture_step_walk(object(), items, 1000.0) is True
    assert clicks == [sb.CAPTURE_WALK_POINTS[0]]
    assert stand_calls == []          # 首次走位不付坐标站定等待
    assert not sb._CAP_STATE["first_walk"]
    # 第二次走位回到常规站定判定（移动中 → 不点）
    monkeypatch.setattr(sb, "_cap_pos", lambda w, i: ("五指山", 104, 100))
    assert sb._capture_step_walk(object(), items, 1002.5) is False
    assert len(clicks) == 1


# ---- 给与环追踪链接定位（_give_link_picker，2026-11-28 实机）----
# 实机帧型：物品名与目标名都是亮绿文字，物品名无下划线（点了不寻路）；
# 「灵儿」换行拆成行尾「灵」+ 下一行「儿」，单字下划线 15px 低于
# has_underline 的 20px 阈值，行级选择按亮绿占比点中物品链接，人物
# 原地站了 2 分钟（2026-11-28 00:27:54~00:28:45 日志）。

def _give_picker_frame():
    """物品行亮绿无下划线 + 给与行行首「石」/行尾「灵」（15px 下划线）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[254:268, 122:218:4] = (0, 255, 0)   # 物品行「属性13的炼妖」笔画
    img[272:285, 25:38:4] = (0, 255, 0)     # 给与行行首「石」（物品名续行）
    img[271:285, 205:218:4] = (0, 255, 0)   # 给与行行尾「灵」
    img[287, 204:219] = (0, 255, 0)         # 「灵」下划线（15px，短于 20px）
    return img


def _give_picker_items():
    return [
        ("急人所急[江湖历练任务]", [13, 231, 190, 252], 0.99),
        ("快去找到一个属性13的炼妖", [22, 251, 219, 271], 1.0),
        ("石(5点雅誉)，并将其交给灵", [36, 266, 222, 290], 0.98),
    ]


def test_give_link_picker_clicks_target_not_item_link():
    """给与环点「交给」后的目标名（灵儿），不点物品名链接。

    修复前行级选择点物品行中点 (210,265)（亮绿占比 9.97% > 给与行
    8.67%），点击不触发寻路；修复后落点在目标名「灵」上 (211,285)。
    """
    assert sb._give_link_picker(_give_picker_items(), _give_picker_frame()) \
        == (211, 285)


def test_give_link_picker_target_wrapped_to_next_row():
    """子句行以「交给」结尾（目标名整段换到下一行）：点下一行目标名，
    不点子句行行首的物品名碎片「石」。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[254:268, 122:200:4] = (0, 255, 0)   # 物品行笔画
    img[272:285, 25:38:4] = (0, 255, 0)     # 子句行行首「石」
    img[293:306, 28:116:4] = (0, 255, 0)    # 下一行「彩翼仙子」
    img[308, 28:117] = (0, 255, 0)          # 目标名整行下划线
    items = [
        ("急人所急[江湖历练任务]", [13, 231, 190, 252], 0.99),
        ("快去找到一个猕猴桃(4点雅", [22, 251, 219, 271], 1.0),
        ("誉)，并将其交给", [36, 266, 222, 290], 0.98),
        ("彩翼仙子", [24, 291, 120, 310], 0.99),
    ]
    assert sb._give_link_picker(items, img) == (72, 306)


def test_give_link_picker_target_first_char_merged_into_clause_row():
    """目标名跨行且首字被区域 OCR 并进子句行：点下一行链接下划线。

    2026-12-04 实机「…并将其交给村」+「长夫人」（目标「村长夫人」）：
    after 只剩「村」，旧逻辑点子句行最右侧绿块 (218,278)，落在字底
    277 与短下划线 280 之间的空档，人物不寻路。修复后向下紧邻行扫到
    「长夫人」的整行下划线，点 (53,295)。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[261:281, 30:228:4] = (0, 255, 0)    # 子句行笔画（行尾「村」）
    img[280, 211:226] = (0, 255, 0)         # 行尾「村」短下划线（15px）
    img[283:297, 30:77:4] = (0, 255, 0)     # 下一行「长夫人」笔画
    img[297, 30:77] = (0, 255, 0)           # 目标名整行下划线（47px）
    items = [
        ("急人所急[江湖历练任务]", [24, 224, 197, 246], 0.99),
        ("快去找到一个属性13的云罗", [29, 244, 227, 262], 0.99),
        ("帐（9点雅誉），并将其交给村", [28, 261, 227, 281], 0.98),
    ]
    assert sb._give_link_picker(items, img) == (53, 295)


def test_give_link_picker_recovers_target_missed_by_region_ocr(monkeypatch):
    """目标名行被区域 OCR 漏检：下划线优先，找不到才条带补读。

    实机「…9-12属性的炼 / 妖石(2点雅誉)，并将其交给 / 山贼之灵」：整块
    追踪区 OCR 漏读「山贼之灵」整行。下划线是链接专属标记——子句行
    下方扫到目标名下划线即点击 (61,311)，不再依赖条带补读；下划线不存在
    时才退回补读（补读成功按 green_text_center 绿块回退点击目标行），
    补读也失败返回 None 交回行级选择。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[280:292, 30:229:4] = (0, 255, 0)    # 子句行笔画
    img[296:310, 30:92:4] = (0, 255, 0)     # 目标名「山贼之灵」笔画
    img[313, 30:93] = (0, 255, 0)           # 目标名下划线
    items = [
        ("急人所急[江湖历练任务]", [22, 241, 197, 262], 0.99),
        ("快去找到一个9-12属性的炼", [29, 260, 228, 280], 0.99),
        ("妖石(2点雅誉)，并将其交给", [30, 276, 229, 297], 0.96),
    ]
    calls = []

    def _strip_ocr(img_, region=None):
        # 条带 OCR（坐标相对裁剪；裁剪 l=12、t=274）补读出目标行
        calls.append(1)
        return [("山贼之灵", [18, 20, 80, 42], 0.99)], None

    monkeypatch.setattr(sb.game_map, "ocr_region", _strip_ocr)
    assert sb._give_link_picker(items, img) == (61, 311)
    assert calls == []  # 下划线已定位：不需要条带补读
    # 下划线缺失：退回条带补读，补读成功仍点击目标行
    img[313, 30:93] = 0
    pt = sb._give_link_picker(items, img)
    assert calls == [1]
    assert pt is not None and 30 <= pt[0] <= 92 and 294 <= pt[1] <= 316
    # 下划线与补读都失败：返回 None（交回行级选择）
    monkeypatch.setattr(sb.game_map, "ocr_region",
                        lambda img_, region=None: ([], None))
    assert sb._give_link_picker(items, img) is None


def test_give_target_line_below_filters_fragments_titles_and_far_rows(monkeypatch):
    """补读条带只认纵向紧邻的亮绿目标行：子句碎片/下一任务块标题/
    远处行都不点击（防点错链接漫游）。"""
    img = np.zeros((500, 400, 3), dtype=np.uint8)
    img[296:310, 30:92:4] = (0, 255, 0)     # 目标名笔画
    img[313, 30:93] = (0, 255, 0)           # 目标名下划线
    clause = [30, 276, 229, 297]

    def _ocr(crop, region=None):
        return [
            ("并将其交给", [10, 2, 120, 22], 0.99),          # 子句碎片
            ("挖宝[江湖历练任务]", [15, 46, 180, 66], 0.99),  # 下一任务块标题
            ("将挖出来的宝藏送给青龙长老", [12, 50, 220, 70], 0.99),  # 过远
            ("山贼之灵", [18, 20, 80, 42], 0.99),            # 目标名
        ], None

    monkeypatch.setattr(sb.game_map, "ocr_region", _ocr)
    assert sb._give_target_line_below(
        img, clause, 12, 202, "妖石(2点雅誉)，并将其交给") \
        == [30, 294, 92, 316]


def test_give_link_picker_none_for_non_give_ring():
    """非给与环（挖宝送达）无给与子句：返回 None，走原行级选择。"""
    items = [
        ("意外之喜[江湖历练任务]", [13, 231, 190, 252], 0.99),
        ("将挖出来的宝藏送给青龙长老", [20, 251, 219, 271], 0.99),
    ]
    assert sb._give_link_picker(items, _give_picker_frame()) is None


def test_give_link_picker_ignores_float_row_outside_column():
    """面板左列外的浮字行（同文案、亮绿连续块）不参与子句定位与点击
    （2026-11-08 玄枢轶闻 / 2026-11-19 五环浮字劫持同款教训）。"""
    img = _give_picker_frame()
    img[252:269, 202:330] = (0, 255, 0)     # 浮字绿色块
    items = _give_picker_items() + [
        ("快去找到一个神秘人并将其交给浮名", [202, 250, 330, 274], 0.98),
    ]
    assert sb._give_link_picker(items, img) == (211, 285)


# ---- 画符/开锁关窗重走：对话或寻路中途不得点追踪链接 ----
# 2026-11-28 实机死循环：关窗后的 NPC 台词链由 follow 推进，10s 间隔的
# 重走点击落在对话中途 → 整段任务对话从头重放（重走第 1~19 次、对话框
# 反复回到「雷鸟」第一页）。重走必须先过 _track_restart_idle 静默门。

def _restart_env(monkeypatch, score, walking):
    calls = []
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: score)
    monkeypatch.setattr(sb._RESTART_WALK, "walking",
                        lambda win=None, img=None: walking)
    monkeypatch.setattr(sb.task_tracker, "track_task",
                        lambda *a, **k: (calls.append(1), (True, ""))[1])
    monkeypatch.setattr(sb.app_utils, "mark_track_walk", lambda: None)
    return calls


def test_huafu_restart_skips_while_dialog_open(monkeypatch):
    """对话框在场：台词/选项正由 follow 推进，点链接会重放整段对话。"""
    calls = _restart_env(monkeypatch, sb.DIALOG_FRAME_THRESHOLD + 0.1, False)
    sb._huafu_restart(object(), object())
    assert calls == []


def test_huafu_restart_skips_while_walking(monkeypatch):
    """人物移动中（上一次重走寻路未到站）：再点只会重复起步。"""
    calls = _restart_env(monkeypatch, 0.1, True)
    sb._huafu_restart(object(), object())
    assert calls == []


def test_huafu_restart_clicks_when_idle(monkeypatch):
    """无对话框且人物站定：允许重走并进入 10s 退避。"""
    clock = _Clock()
    monkeypatch.setattr(sb, "time", clock)
    calls = _restart_env(monkeypatch, 0.1, False)
    sb._huafu_restart(object(), object())
    assert calls == [1]
    assert sb._HUAFU_STATE["next_at"] == clock.t + sb.HUAFU_RESTART_INTERVAL


def test_jiesuo_restart_uses_idle_gate(monkeypatch):
    """开锁关窗重开同款静默门：对话/寻路中途不点追踪链接。"""
    calls = _restart_env(monkeypatch, sb.DIALOG_FRAME_THRESHOLD + 0.1, False)
    monkeypatch.setattr(sb.jiesuo_mini, "is_ready", lambda bgr: False)
    sb._JIESUO_STATE.update(pending=True, next_at=0.0, since=1000.0,
                            restarts=0, reopened=True, last_panel_at=0.0)
    clock = _Clock()
    monkeypatch.setattr(sb, "time", clock)
    assert sb._jiesuo_tick(object(), object(), [], object()) is False
    assert calls == []
    # 对话结束回到空闲帧：放行重走
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: 0.1)
    clock.sleep(sb.JIESUO_RESTART_INTERVAL)
    assert sb._jiesuo_tick(object(), object(), [], object()) is False
    assert calls == [1]


# ---- 当前环数（用户 2026-11-28：任务栏→日常活动→江湖历练→历练征程） ----

def test_parse_ring_progress_variants():
    assert sb.parse_ring_progress("任务状态：目前环数：168/300") == (168, 300)
    assert sb.parse_ring_progress("目前环数:1/300") == (1, 300)
    assert sb.parse_ring_progress(
        "江湖历练时间：13小时43分本周免费暂停次数：5/15") is None
    assert sb.parse_ring_progress("") is None


def _fake_row(text, rect, cy):
    return {"cy": cy, "text": text, "rect": rect,
            "items": [(text, rect, 0.99)]}


def test_read_ring_from_child_selects_lianli(monkeypatch):
    """运行中必须选中「历练征程」子行，分组行详情只有当前环目标。"""
    rows = [
        _fake_row("江湖历练任务[2]", [436, 534, 571, 559], 546),
        _fake_row("历练征程", [452, 557, 518, 578], 567),
        _fake_row("安抚灵兽[~]", [454, 577, 519, 599], 587),
    ]
    selected = []
    detail = [("目前环数：168/300", [660, 533, 798, 557], 0.99)]
    monkeypatch.setattr(sb.task_panel, "ensure_group_expanded",
                        lambda w, k, prefix="", abort_check=None:
                        (True, "已展开", rows[0]))
    monkeypatch.setattr(sb.task_panel, "read_list_rows",
                        lambda w: (rows, "ok"))
    monkeypatch.setattr(sb.task_panel, "select_row",
                        lambda w, row, prefix="":
                        selected.append(row["text"]) or (True, "ok"))
    monkeypatch.setattr(sb.task_panel, "read_detail_lines",
                        lambda w: (detail, "ok"))
    ring, info = sb._read_ring_from_child(object())
    assert ring == (168, 300)
    assert selected == ["历练征程"]


def _probe_env(monkeypatch, group, children, detail):
    """probe_chain 环境：记录选中行/详情读取/环数读取。"""
    calls = {"select": [], "detail": 0, "ring": 0}
    monkeypatch.setattr(sb.task_panel, "open_task_panel",
                        lambda w, p: (True, "已打开"))
    monkeypatch.setattr(sb, "_panel_rows",
                        lambda w, p: (group, children, "已读取"))
    monkeypatch.setattr(sb.task_panel, "select_row",
                        lambda w, row, prefix="":
                        calls["select"].append(row["text"]) or (True, "ok"))

    def _detail(_w):
        calls["detail"] += 1
        return detail, "ok"

    monkeypatch.setattr(sb.task_panel, "read_detail_lines", _detail)

    def _ring(w, p=sb.TAG):
        calls["ring"] += 1
        return (1, 300), "ok"

    monkeypatch.setattr(sb, "_read_ring_from_child", _ring)
    monkeypatch.setattr(sb.task_panel, "close_task_panel",
                        lambda w, p: (True, "已关闭"))
    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    return calls


def test_probe_chain_running_skips_group_click(monkeypatch):
    """running 由子行/计数直接判定：不点分组行、不读详情。

    分组行点击同时是展开/折叠开关，已展开时这次「选中」会把分组折叠，
    ensure_group_expanded 随后只能看到 collapsed 再点图标重开
    （2026-11-28 实机 22:05:52→22:05:54 自点击折叠）。
    """
    group = _fake_row("江湖历练任务[2]", [436, 534, 571, 559], 546)
    children = [_fake_row("历练征程", [452, 557, 518, 578], 567),
                _fake_row("急人所急[√]", [454, 577, 519, 599], 587)]
    calls = _probe_env(monkeypatch, group, children, [])
    state, _ring, _total, _info = sb.probe_chain(object())
    assert state == "running"
    assert calls["select"] == []
    assert calls["detail"] == 0
    assert calls["ring"] == 1


def test_probe_chain_paused_selects_group_for_detail(monkeypatch):
    """paused/none 只能靠分组详情区分：此时才选中分组行读详情。"""
    group = _fake_row("江湖历练任务[1]", [436, 534, 571, 559], 546)
    children = [_fake_row("历练征程", [452, 557, 518, 578], 567)]
    detail = [("任务状态：目前环数：1/300本周免费暂停次数：1/15",
               [660, 533, 998, 557], 0.99)]
    calls = _probe_env(monkeypatch, group, children, detail)
    state, _ring, _total, _info = sb.probe_chain(object())
    assert state == "paused"
    assert calls["select"] == ["江湖历练任务[1]"]
    assert calls["detail"] == 1
    assert calls["ring"] == 1


def test_probe_chain_none_skips_ring_read(monkeypatch):
    """none → 领取分支：ring=0、不去读子行环数（避免多一轮面板往返）。"""
    group = _fake_row("江湖历练任务[1]", [436, 534, 571, 559], 546)
    children = [_fake_row("历练征程", [452, 557, 518, 578], 567)]
    detail = [("任务目的：为安抚因灵兽遭难而躁动难安的召唤兽们",
               [660, 533, 998, 557], 0.99)]
    calls = _probe_env(monkeypatch, group, children, detail)
    state, ring, total, _info = sb.probe_chain(object())
    assert (state, ring, total) == ("none", 0, sb.TOTAL_RINGS)
    assert calls["ring"] == 0


def test_chain_end_outcome():
    assert sb.chain_end_outcome("paused") == "paused"
    assert sb.chain_end_outcome("running") == "running"
    assert sb.chain_end_outcome("none") == "complete"
    # 任务栏读取失败：按用户暂定规则「追踪消失=完成」兜底，不卡死流程
    assert sb.chain_end_outcome(None) == "complete"


# ---- 每周限制（用户 2026-11-29：每周领取一次 / 暂停续跑≤15次）----

def test_week_key_and_pause_count_parse():
    """自然周按周一~周日切分；任务详情「本周免费暂停次数 X/15」解析。"""
    import datetime as dt
    sunday = dt.datetime(2026, 11, 29, 23, 59).timestamp()
    monday = dt.datetime(2026, 11, 30, 0, 1).timestamp()
    assert sb.week_key(sunday) != sb.week_key(monday)
    assert sb.week_key(sunday) == sb.week_key(
        dt.datetime(2026, 11, 23, 0, 1).timestamp())
    assert sb.parse_pause_count(
        "任务状态：目前环数：1/300本周免费暂停次数：1/15") == (1, 15)
    assert sb.parse_pause_count("本周免费暂停次数: 15/15") == (15, 15)
    assert sb.parse_pause_count("任务状态：目前环数：1/300") is None


def test_weekly_limit_reason_gates(monkeypatch):
    """领取限一周一次；暂停续跑达上限即停，跨周旧读数失效。"""
    monkeypatch.setattr(sb, "claimed_this_week", lambda w, week=None: True)
    assert sb.weekly_limit_reason(object(), "none")
    monkeypatch.setattr(sb, "claimed_this_week", lambda w, week=None: False)
    assert sb.weekly_limit_reason(object(), "none") is None
    # 无暂停读数（详情未读到该行）不误拦
    assert sb.weekly_limit_reason(object(), "paused") is None
    monkeypatch.setitem(sb._RING_STATE, "pause_used", 15)
    monkeypatch.setitem(sb._RING_STATE, "pause_limit", 15)
    monkeypatch.setitem(sb._RING_STATE, "pause_week", sb.week_key())
    assert sb.weekly_limit_reason(object(), "paused")
    monkeypatch.setitem(sb._RING_STATE, "pause_used", 14)
    assert sb.weekly_limit_reason(object(), "paused") is None
    # 跨周：旧周号的 15/15 不再生效，等任务栏重新读取
    monkeypatch.setitem(sb._RING_STATE, "pause_used", 15)
    monkeypatch.setitem(sb._RING_STATE, "pause_week", "2000-W01")
    assert sb.weekly_limit_reason(object(), "paused") is None


def test_claim_week_persisted_per_role_week():
    """领取周记录按角色持久化：同一周命中，换周自动失效（跨重启）。"""
    win = object()
    assert sb.claimed_this_week(win, week="2026-W48") is False
    sb.mark_claimed_this_week(win, week="2026-W48")
    assert sb.claimed_this_week(win, week="2026-W48") is True
    assert sb.claimed_this_week(win, week="2026-W49") is False


# ---- 本周已完成提示（用户 2026-12-06 实机：萧举人领取回复标准对话框）----

def test_week_done_dialog_text_matching():
    """「大侠本周已经完成江湖历练了，下周再来吧」norm 模糊匹配：
    标点差异/漏字仍命中，正常领取选项不误命中。"""
    assert sb.week_done_in_items(
        [("大侠本周已经完成江湖历练了，下周再来吧",
          (437, 382, 724, 400), 1.0)])
    assert sb.week_done_in_items(
        [("大侠本周已经完成江湖历练了下周再来", (0, 0, 10, 10), 0.9)])
    assert not sb.week_done_in_items(
        [("踏上周游之路，寻找百兽契约录失佚篇章",
          (500, 430, 900, 450), 0.99)])


def test_wait_npc_dialog_week_done_standard_dialog(monkeypatch):
    """立绘未命中但标准对话框在场：提示文案命中即返回哨兵
    （实机截图 dialog_frame 分 0.989）。"""
    monkeypatch.setattr(sb, "time", _Clock())
    monkeypatch.setattr(sb.game_map, "bgr_frame", lambda _img: object())
    monkeypatch.setattr(sb.game_map, "best_match_np",
                        lambda *a, **k: (0.2, (0, 0)))
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _f: 0.99)
    monkeypatch.setattr(sb.game_map, "ocr_region",
                        lambda _img, _region: (
                            [("大侠本周已经完成江湖历练了，下周再来吧",
                              (437, 382, 724, 400), 1.0)], None))
    from src.core import app_utils
    monkeypatch.setattr(app_utils, "raise_if_aborted", lambda: None)
    assert sb._wait_npc_dialog(_Win(), timeout=10) == sb.WEEK_DONE_INFO


def test_wait_tracked_detects_week_done_dialog(monkeypatch):
    """领取选项已点、任务未出现：标准对话框提示本周已完成时立即返回，
    不空等 20s 领取校验超时。"""
    monkeypatch.setattr(sb, "time", _Clock())
    monkeypatch.setattr(sb.task_tracker, "ocr_track",
                        lambda _img: ([], None))
    monkeypatch.setattr(sb.task_tracker, "has_task_in", lambda *a: False)
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _f: 0.99)
    monkeypatch.setattr(sb.game_map, "ocr_region",
                        lambda _img, _region: (
                            [("大侠本周已经完成江湖历练了，下周再来吧",
                              (437, 382, 724, 400), 1.0)], None))
    from src.core import app_utils
    monkeypatch.setattr(app_utils, "raise_if_aborted", lambda: None)
    ok, info = sb._wait_tracked(_Win(), timeout=20)
    assert ok is False and info == sb.WEEK_DONE_INFO


def test_run_loop_week_done_dialog_marks_week_and_ends(monkeypatch):
    """领取时游戏提示本周已完成：补记周记录、结束本次 300环
    （不进 fail_streak 重试空领，不进入跟踪）。"""
    follow_calls, claim_calls = [], []
    _prep_run_loop(monkeypatch,
                   ("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    monkeypatch.setattr(sb, "_claim_or_continue",
                        lambda w, st, p=sb.TAG: (False, sb.WEEK_DONE_INFO))
    marked = []
    monkeypatch.setattr(sb, "mark_claimed_this_week",
                        lambda w, week=None: marked.append(week))
    ret = sb.run_loop(object())
    assert ret == sb.WEEK_DONE_INFO
    assert marked == [None]
    assert follow_calls == [] and claim_calls == []


# ---- 环数刷新止损（用户 2026-11-28：寻路不刷新 + 战斗中立即放弃） ----

def _ring_state(monkeypatch):
    monkeypatch.setitem(sb._RING_STATE, "no", 10)
    monkeypatch.setitem(sb._RING_STATE, "total", sb.TOTAL_RINGS)
    monkeypatch.setitem(sb._RING_STATE, "read_at",
                        time.time() - sb.RING_REFRESH_INTERVAL - 1)
    monkeypatch.setitem(sb._RING_STATE, "active", True)
    monkeypatch.setitem(sb._RING_STATE, "panel_left", False)
    monkeypatch.setitem(sb._RING_STATE, "panel_retry_at", 0.0)


def test_ring_refresh_skips_while_walking(monkeypatch):
    """寻路中一律不刷新（旧「行走期兜底」已移除，2026-11-28 事故路径）。"""
    _ring_state(monkeypatch)
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: False)
    monkeypatch.setattr(sb, "is_in_battle_frame", lambda _img: False)
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: 0.0)
    monkeypatch.setattr(sb._RING_STILL, "seconds", lambda _img: 999.0)
    monkeypatch.setattr(sb._RING_WALK, "walking",
                        lambda win, img=None: True)
    reads = []
    monkeypatch.setattr(sb, "read_chain_progress",
                        lambda w, prefix="": reads.append(1))
    assert sb._ring_refresh_tick(object(), [], object()) is False
    assert reads == []


def test_ring_refresh_runs_when_still(monkeypatch):
    _ring_state(monkeypatch)
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: False)
    monkeypatch.setattr(sb, "is_in_battle_frame", lambda _img: False)
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: 0.0)
    monkeypatch.setattr(sb._RING_STILL, "seconds", lambda _img: 999.0)
    monkeypatch.setattr(sb._RING_WALK, "walking",
                        lambda win, img=None: False)
    published, noted = [], []
    monkeypatch.setattr(sb, "read_chain_progress",
                        lambda w, prefix="": ((5, 300), "ok"))
    monkeypatch.setattr(sb, "_publish_ring",
                        lambda w, ring, total=None, chains_done=None:
                        published.append(ring))
    monkeypatch.setattr(sb, "_ring_stats_note", lambda ring: noted.append(ring))
    assert sb._ring_refresh_tick(object(), [], object()) is True
    assert published == [5]
    assert noted == [5]  # 环数刷新同时计入成就轮次（用户 2026-12-04）


def test_read_ring_from_child_aborts_on_battle(monkeypatch):
    """战斗中放弃：不再读列表/详情（止损在战斗刚起、UI 未锁时关面板）。"""
    monkeypatch.setattr(sb.task_panel, "ensure_group_expanded",
                        lambda w, k, prefix="", abort_check=None:
                        (True, "已展开", {"text": "江湖历练任务[2]"}))
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: True)
    rows_read = []
    monkeypatch.setattr(sb.task_panel, "read_list_rows",
                        lambda w: rows_read.append(1) or (None, "x"))
    ring, info = sb._read_ring_from_child(
        object(), abort_check=sb.battle_lib.watch_in_battle)
    assert ring is None and info == sb.RING_ABORT_BATTLE
    assert rows_read == []


def test_read_chain_progress_closes_panel_when_battle_starts(monkeypatch):
    """打开面板后进战斗：立即放弃，但仍必须尝试关闭面板（防残留）。"""
    state = {"battle": False, "closed": 0, "scanned": 0}
    monkeypatch.setitem(sb._RING_STATE, "panel_left", False)
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle",
                        lambda: state["battle"])

    def _open(_w, prefix="", abort_check=None):
        state["battle"] = True  # Alt+Q 投递后战斗开始
        return True, "已打开"

    monkeypatch.setattr(sb.task_panel, "open_task_panel", _open)
    monkeypatch.setattr(sb.task_panel, "scan_list_for",
                        lambda *a, **k: state.__setitem__("scanned", 1))
    monkeypatch.setattr(sb.task_panel, "close_task_panel",
                        lambda _w, prefix="": state.__setitem__(
                            "closed", state["closed"] + 1) or (True, "ok"))
    ring, info = sb.read_chain_progress(object())
    assert ring is None and info == sb.RING_ABORT_BATTLE
    assert state["closed"] == 1 and state["scanned"] == 0


# ---- 成就统计：300环轮次按环数计（用户 2026-12-04） ----

def _ring_stats_env(monkeypatch, stat_ring=None):
    counted = []
    monkeypatch.setattr(sb.debug_overlay, "record_rounds",
                        lambda n: counted.append(n))
    monkeypatch.setitem(sb._RING_STATE, "stat_ring", stat_ring)
    return counted


def test_ring_stats_note_counts_advance_only(monkeypatch):
    counted = _ring_stats_env(monkeypatch)
    sb._ring_stats_note(168)  # 首次读数：只建基线
    sb._ring_stats_note(170)  # 前进 2 环 → 计 2 次轮次
    sb._ring_stats_note(170)  # 同环重复读不计
    sb._ring_stats_note(0)    # 无任务/读取失败读数不参与
    assert counted == [2]
    assert sb._RING_STATE["stat_ring"] == 170


def test_ring_stats_note_ignores_rollback_until_reset(monkeypatch):
    """环数回退视为 OCR 掉位/抖动：不计也不改基线（防误读放大成
    成百上千环）；新链领取走 _ring_stats_reset 显式重建基线。"""
    counted = _ring_stats_env(monkeypatch, stat_ring=sb.TOTAL_RINGS)
    sb._ring_stats_note(1)  # 回退=读数抖动：忽略
    sb._ring_stats_note(2)
    assert counted == []
    assert sb._RING_STATE["stat_ring"] == sb.TOTAL_RINGS
    sb._ring_stats_reset()  # 新链领取 1/300：重建基线
    sb._ring_stats_note(1)
    sb._ring_stats_note(4)
    assert counted == [3]


def test_ring_stats_complete_pads_remaining_rings(monkeypatch):
    counted = _ring_stats_env(monkeypatch, stat_ring=168)
    sb._ring_stats_complete()
    assert counted == [sb.TOTAL_RINGS - 168 + 1]
    assert sb._RING_STATE["stat_ring"] == sb.TOTAL_RINGS
    # 本次会话从未读到环数：无从计算，不补计
    monkeypatch.setitem(sb._RING_STATE, "stat_ring", None)
    sb._ring_stats_complete()
    assert counted == [sb.TOTAL_RINGS - 168 + 1]


def _ring_stats_persist_env(monkeypatch):
    """持久化基线环境：state.json 用内存 dict 模拟（跨进程重启）。"""
    saved = {}
    counted = []
    monkeypatch.setitem(sb._RING_STATE, "stat_ring", None)
    monkeypatch.setitem(sb._RING_STATE, "role", "role-x")
    monkeypatch.setattr(sb.user_data, "get_state",
                        lambda key, role=None, default=None:
                        saved.get(key, default))
    monkeypatch.setattr(sb.user_data, "set_state",
                        lambda key, value, role=None:
                        saved.__setitem__(key, value))
    monkeypatch.setattr(sb.debug_overlay, "record_rounds",
                        lambda n: counted.append(n))
    return saved, counted


def test_ring_stats_note_resumes_across_restart(monkeypatch):
    """任务进程重启后从持久化基线续计，不把重启前环数丢掉。"""
    saved, counted = _ring_stats_persist_env(monkeypatch)
    sb._ring_stats_note(60)   # 首次读数：只建基线并持久化
    assert counted == []
    assert saved[sb._RING_STATS_KEY] == {"ring": 60, "done": False}
    monkeypatch.setitem(sb._RING_STATE, "stat_ring", None)  # 进程重启
    sb._ring_stats_note(64)
    assert counted == [4]
    assert saved[sb._RING_STATS_KEY]["ring"] == 64


def test_ring_stats_note_rebuilds_for_new_chain_after_done(monkeypatch):
    """已结算链（done）遇到更小读数：外部领取的新链，重建基线后可计。"""
    saved, counted = _ring_stats_persist_env(monkeypatch)
    saved[sb._RING_STATS_KEY] = {"ring": sb.TOTAL_RINGS, "done": True}
    sb._ring_stats_note(1)
    sb._ring_stats_note(4)
    assert counted == [3]


def test_ring_stats_reset_clears_persisted_baseline(monkeypatch):
    saved, _ = _ring_stats_persist_env(monkeypatch)
    saved[sb._RING_STATS_KEY] = {"ring": 287, "done": False}
    sb._ring_stats_reset()
    assert saved[sb._RING_STATS_KEY] is None


def test_ring_stats_complete_uses_persisted_baseline(monkeypatch):
    """本进程未读到环数但持久化基线在：完成时用它补计，且标记 done。"""
    saved, counted = _ring_stats_persist_env(monkeypatch)
    saved[sb._RING_STATS_KEY] = {"ring": 168, "done": False}
    sb._ring_stats_complete()
    assert counted == [sb.TOTAL_RINGS - 168 + 1]
    assert saved[sb._RING_STATS_KEY] == {"ring": sb.TOTAL_RINGS, "done": True}
    sb._ring_stats_complete()  # 已 done：重复完成路径不再补计
    assert counted == [sb.TOTAL_RINGS - 168 + 1]


# ---- run_loop 路由：剧情环（追踪消失但任务栏 running）不去萧举人 ----

class _StopLoop(Exception):
    pass


def _prep_run_loop(monkeypatch, state, follow_calls, claim_calls):
    """run_loop 依赖最小化：任务栏恒返回 state，follow 捕获参数后中止。"""
    monkeypatch.setattr(sb.settings, "load_task_counts", lambda: {})
    monkeypatch.setattr(sb.app_utils, "ring_progress_done", lambda w, m: 0)
    monkeypatch.setattr(sb, "is_in_battle", lambda w: False)
    monkeypatch.setattr(sb, "probe_chain", lambda w, p=sb.TAG: state)
    monkeypatch.setattr(sb, "track_state", lambda w, p=sb.TAG: (False, False))
    monkeypatch.setattr(sb, "_publish_ring", lambda *a, **k: None)
    # 环数成就打点不落真实统计（run_loop 会经 _ring_stats_note 调它）
    monkeypatch.setattr(sb.debug_overlay, "record_rounds", lambda n=1: None)
    monkeypatch.setattr(sb, "read_chain_progress",
                        lambda w, p=sb.TAG: ((168, 300), "已读到目前环数"))
    monkeypatch.setattr(sb, "_claim_or_continue",
                        lambda w, st, p=sb.TAG: claim_calls.append(st)
                        or (True, "已点击洛阳萧举人"))
    # 跟踪前任务栏关闭兜底（伪窗口无 capture，视为未打开）
    monkeypatch.setattr(sb.task_panel, "ensure_task_panel_closed",
                        lambda w, prefix=sb.TAG: (True, "任务栏未打开"))

    def _follow(win, title, **kwargs):
        follow_calls.append(kwargs)
        raise _StopLoop()

    monkeypatch.setattr(sb, "follow_task", _follow)


def test_run_loop_running_with_absent_tracker_waits_not_claim(monkeypatch):
    """2026-11-28 200环剧情：追踪消失但任务栏 running → 不去萧举人，
    以 panel_absent_gone=False 重入 follow 等面板回归。"""
    follow_calls, claim_calls = [], []
    _prep_run_loop(monkeypatch,
                   ("running", 200, 300, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    with pytest.raises(_StopLoop):
        sb.run_loop(object())
    assert claim_calls == []
    assert follow_calls[0]["panel_absent_gone"] is False
    assert follow_calls[0]["timeout"] == sb.TRACK_WAIT_TIMEOUT


def test_run_loop_paused_claims_then_tracks_strict(monkeypatch):
    """暂停态（面板无任务 + 任务栏 paused）：仍走萧举人续跑，随后常规跟踪。"""
    follow_calls, claim_calls = [], []
    _prep_run_loop(monkeypatch,
                   ("paused", 168, 300, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    with pytest.raises(_StopLoop):
        sb.run_loop(object())
    assert claim_calls == ["paused"]
    assert follow_calls[0]["panel_absent_gone"] is True
    assert follow_calls[0]["timeout"] == sb.FOLLOW_TIMEOUT


def test_run_loop_claim_marks_week_once(monkeypatch):
    """领取成功即记录自然周；之后（同周）不再走去萧举人领取。"""
    follow_calls, claim_calls = [], []
    _prep_run_loop(monkeypatch,
                   ("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    marked = []
    monkeypatch.setattr(sb, "mark_claimed_this_week",
                        lambda w, week=None: marked.append(week))
    with pytest.raises(_StopLoop):
        sb.run_loop(object())
    assert claim_calls == ["none"]
    assert marked == [None]

    # 同周再次启动：任务栏 none + 本周已领取 → 直接结束，不领取不跟踪
    follow_calls2, claim_calls2 = [], []
    _prep_run_loop(monkeypatch,
                   ("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成"),
                   follow_calls2, claim_calls2)
    monkeypatch.setattr(sb, "claimed_this_week", lambda w, week=None: True)
    ret = sb.run_loop(object())
    assert "本周已领取过300环" in ret
    assert claim_calls2 == [] and follow_calls2 == []


def test_run_loop_skips_continue_when_pause_quota_exhausted(monkeypatch):
    """任务栏「免费暂停次数 15/15」：不走去萧举人续跑，本周结束。"""
    follow_calls, claim_calls = [], []

    def _probe(w, p=sb.TAG):
        sb._RING_STATE.update(pause_used=15, pause_limit=15,
                              pause_week=sb.week_key())
        return ("paused", 256, 300, "任务栏状态读取完成")

    _prep_run_loop(monkeypatch,
                   ("paused", 256, 300, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    monkeypatch.setattr(sb, "probe_chain", _probe)
    ret = sb.run_loop(object())
    assert "本周免费暂停次数已用完" in ret
    assert claim_calls == [] and follow_calls == []


# ---- 对话区 OCR 补充门控（2026-12-04 性能方案 1+2）----

def test_run_loop_follow_uses_dialog_gate_and_walk_skip(monkeypatch):
    """300环 follow 必须开对话模板门控（配补充门控）与行走期面板 OCR
    跳过，否则无对话框寻路帧每轮全量 OCR 对话区。"""
    follow_calls, claim_calls = [], []
    _prep_run_loop(monkeypatch,
                   ("paused", 168, 300, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    with pytest.raises(_StopLoop):
        sb.run_loop(object())
    kw = follow_calls[0]
    assert kw["dialog_tpl_gate"] is True
    assert callable(kw["dialog_extra_gate"])
    assert kw["walk_track_skip"] is True


def test_dialog_gate_ring_predicates():
    """给与/答题/画符/无贼环必须放行对话区 OCR；其它环不猜。"""
    assert sb._dialog_ring_needs_ocr(
        "急人所急江湖历练任务快去找到一个天书残卷三或十(3点雅誉)，并将其交给胜天霸")
    assert sb._dialog_ring_needs_ocr("千古一题江湖历练任务老头正到处找饱学之士")
    assert sb._dialog_ring_needs_ocr("灵心巧手江湖历练任务陈小胖收藏了神秘宝贝")
    assert sb._dialog_ring_needs_ocr("天下无贼江湖历练任务雷鸟频频遭贼骚扰")
    assert not sb._dialog_ring_needs_ocr("见多识广江湖历练任务阿三见多识广")
    assert not sb._dialog_ring_needs_ocr("")


def test_green_option_row_present_synthetic():
    """暗底亮绿文字行才放行；亮绿大块背景/暗底无绿不触发。"""
    from PIL import Image, ImageDraw
    w, h = 1378, 831
    pos = Image.new("RGB", (w, h), (15, 15, 15))
    d = ImageDraw.Draw(pos)
    for y in (380, 410, 440):
        x = 470
        for _ in range(28):
            d.rectangle([x, y, x + 6, y + 12], fill=(0, 208, 17))
            x += 14
    assert sb._green_option_row_present(pos)
    assert not sb._green_option_row_present(
        Image.new("RGB", (w, h), (0, 208, 17)))  # 亮绿大块（植被）
    assert not sb._green_option_row_present(
        Image.new("RGB", (w, h), (15, 15, 15)))  # 无绿字
    bright = Image.new("RGB", (w, h), (180, 180, 180))
    d = ImageDraw.Draw(bright)
    for y in (380, 410, 440):
        x = 470
        for _ in range(28):
            d.rectangle([x, y, x + 6, y + 12], fill=(0, 208, 17))
            x += 14
    assert not sb._green_option_row_present(bright)  # 亮底不是对话框


def test_dialog_extra_gate_force_and_fallback(monkeypatch):
    """强制环：站定时逐轮放行、行走中退回 5s 兜底；非强制环只在站定
    信号命中/兜底周期时放行。"""
    clock = _Clock(1000.0)
    monkeypatch.setattr(sb.time, "time", clock.time)
    monkeypatch.setattr(sb, "_green_option_row_present", lambda img: False)
    band = {"v": False}
    monkeypatch.setattr(sb, "_give_panel_band_present", lambda img: band["v"])
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_open",
                        lambda img: False)
    still = {"v": 0.0}
    monkeypatch.setattr(sb._DIALOG_GATE_STILL, "seconds", lambda img: still["v"])
    sb._reset_dialog_gate()
    # 给与环 + 站定：每轮放行
    sb._DIALOG_GATE_TEXT = ("急人所急江湖历练任务快去找到一个天书残卷三或十"
                            "(3点雅誉)，并将其交给胜天霸")
    still["v"] = 2.0
    assert sb._dialog_extra_gate(None) is True
    assert sb._dialog_extra_gate(None) is True
    # 给与环 + 行走：不逐轮放行；满 5s 兜底一次
    still["v"] = 0.0
    assert sb._dialog_extra_gate(None) is False
    clock.t += sb.DIALOG_GATE_FALLBACK + 0.1
    assert sb._dialog_extra_gate(None) is True
    assert sb._dialog_extra_gate(None) is False
    # 给与环 + 行走 + 给与面板条带命中：立即放行（站定判定被动画干扰）
    band["v"] = True
    clock.t += 1.0
    assert sb._dialog_extra_gate(None) is True
    band["v"] = False
    # 非放行环：即使站定也不逐轮放行
    sb._DIALOG_GATE_TEXT = "见多识广江湖历练任务阿三见多识广"
    still["v"] = 5.0
    assert sb._dialog_extra_gate(None) is False


# ---- 双选一面板：等级类别给与 + 缺物庭院打造（用户 2026-11-28）----

_LV_GIVE_TEXT = ("急人所急[江湖历练任务]快去找到一个11~14级装备(30点雅誉)"
                 "或猕猴桃(4点雅誉)，并将其交给空慈方丈")


def test_choice_give_level_offer_uses_grid_hover(monkeypatch):
    """「11~14级装备」无法登记图标：走逐格悬停，matcher 按等级区间/名称判定。"""
    items = [(_LV_GIVE_TEXT, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win, **k: "空慈方丈")
    monkeypatch.setattr(sb, "_CHOICE_GIVE_STATE",
                        {"key": None, "fails": 0, "alerted": False})
    calls = {}

    def _grid(win, matchers, prefix, **kw):
        calls["matchers"] = matchers
        calls["possible"] = kw.get("catalog_possible")
        return "given", "已给与「天魔爪」"

    monkeypatch.setattr(sb.give_flow, "pick_choice_by_grid", _grid)
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert calls["possible"] is None   # 等级类别：任何装备都可能，不排除
    matchers = calls["matchers"]
    assert [label for label, _accept in matchers] == [
        "11~14级装备(30雅誉)", "猕猴桃(4雅誉)"]
    assert matchers[0][1]("天魔爪", 11) is True      # 十一级在 11~14
    assert matchers[0][1]("天魔爪", 14) is True
    assert matchers[0][1]("天魔爪", 16) is False     # 十六级不达标
    assert matchers[0][1]("猕猴桃", None) is False
    assert matchers[1][1]("猕猴桃", None) is True
    assert matchers[1][1]("天魔爪", 11) is False


def test_choice_give_empty_panel_crafts_once(monkeypatch):
    """物品格全空 → 先关面板再庭院打造；同一环只打造一次。"""
    items = [(_LV_GIVE_TEXT, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win, **k: "空慈方丈")
    monkeypatch.setattr(sb, "_CHOICE_GIVE_STATE",
                        {"key": None, "fails": 0, "alerted": False})
    monkeypatch.setattr(sb, "_CHOICE_CRAFT_STATE",
                        {"key": None, "done": False, "fails": 0,
                         "last_try": 0.0})
    monkeypatch.setattr(sb.give_flow, "pick_choice_by_grid",
                        lambda *a, **k: ("empty", "物品格全部为空"))
    closed, crafted = [], []
    monkeypatch.setattr(sb.give_flow, "close_choice_panel",
                        lambda win, prefix="": closed.append(1) or True)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, name, prefix="": crafted.append(name)
                        or (True, "打造完成"))
    for _ in range(2):
        monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
        assert sb._extra_dialog_handler(object(), items, object()) is True
    assert closed == [1]                    # 第二次已打造过：不再关面板跑庭院
    assert crafted == ["11~14级装备"]


def test_choice_craft_key_only_for_craftable_offers():
    """庭院打造仅限等级类别装备 / 目录 craftable / 类别型属性候选。"""
    key, name = sb._choice_craft_key(
        [sb.task_info.GiveOffer("11~14级装备", 30)], "空慈方丈")
    assert key == ("level", 11, 14, "空慈方丈") and name == "11~14级装备"
    assert sb._choice_craft_key(
        [sb.task_info.GiveOffer("天书残卷三", 3, (3,))],
        "高小姐") == (None, "")
    key, name = sb._choice_craft_key(
        [sb.task_info.GiveOffer("灵宝天威印", 7)], "莽汉")
    assert name == "灵宝天威印"
    # 类别型属性候选（属性13的炼妖石）：缺物同样去庭院打造（2026-11-30）
    key, name = sb._choice_craft_key(
        [sb.task_info.GiveOffer("属性13的炼妖石", 5)], "梅花仙")
    assert key == ("attr", "炼妖石", 13, 13, "梅花仙")
    assert name == "属性13的炼妖石"
    # 2026-12-15 用户：猕猴桃、琼浆玉液也可庭院打造（双选一候选同样适用）
    key, name = sb._choice_craft_key(
        [sb.task_info.GiveOffer("猕猴桃", 4)], "黑熊精")
    assert key == ("item", "mihoutao", "黑熊精") and name == "猕猴桃"
    key, name = sb._choice_craft_key(
        [sb.task_info.GiveOffer("琼浆玉液", 6)], "彩翼仙子")
    assert key == ("item", "qiongjiangyuye", "彩翼仙子")
    assert name == "琼浆玉液"


def test_choice_attr_matcher_and_no_catalog_exclusion():
    """双选一面板类别型属性候选：抗性行/打造款名称前缀判区间，不做名称排除。"""
    matcher = sb._attr_matcher(13, 13)
    assert matcher("辟邪珠", None, ["辟邪珠", "抗鬼火 +13.0%"]) is True
    assert matcher("辟邪珠", None, ["辟邪珠", "抗鬼火 +9.0%"]) is False
    assert matcher("属性13的沧海珠", None,
                   ["属性13的沧海珠", "任务道具"]) is True
    assert matcher("属性9的沧海珠", None, ["属性9的沧海珠"]) is False
    # 区间型：打造款名称前缀数值落在 9-12（属性10）同样可交
    assert sb._attr_matcher(9, 12)("属性10的忆梦符", None, []) is True
    # 类别候选任何同类物品都可能达标：不做名称级排除
    assert sb._choice_catalog_possible(
        [sb.task_info.GiveOffer("属性13的炼妖石", 5)]) is None


def test_give_spec_suspect_and_zoom_fix(monkeypatch):
    """「11~14」「9-12」被 OCR 读成「1114」「912」：判可疑并 2x 重识别修正。"""
    bad = ("急人所急[江湖历练任务]快去找到一个1114级装备(30点雅誉)"
           "或猕猴桃(4点雅誉)，并将其交给空慈方丈")
    good = ("急人所急[江湖历练任务]快去找到一个11~14级装备(30点雅誉)"
            "或猕猴桃(4点雅誉)，并将其交给空慈方丈")
    assert sb._give_spec_suspect(bad) is True
    assert sb._give_spec_suspect(good) is False
    assert sb._give_spec_suspect(
        "找到一个千年魂石(40点雅誉)，并将其交给梅花仙") is False
    # 属性区间丢「-」：「9-12属性」→「912属性」（2026-11-28 23:05 实机）
    attr_bad = ("急人所急[江湖历练任务]快去找到一个912属性的炼妖石(2点雅誉)，"
                "并将其交给宝石小贩")
    attr_good = ("急人所急[江湖历练任务]快去找到一个9-12属性的炼妖石(2点雅誉)，"
                 "并将其交给宝石小贩")
    assert sb._give_spec_suspect(attr_bad) is True
    assert sb._give_spec_suspect(attr_good) is False
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: good)
    assert sb._give_text_best(object(), bad) == good
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: attr_good)
    assert sb._give_text_best(object(), attr_bad) == attr_good
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: "")
    assert sb._give_text_best(object(), bad) == bad


def test_attr_category_normalized_when_world_float_pollutes():
    """世界浮字混进类别（「炼公主的货郎妖石」）仍归一为炼妖石并能选候选。"""
    text = ("急人所急[江湖历练任务]快去找到一个9-12属性的炼公主的货郎妖石"
            "(2点雅誉)，并将其交给宝石小贩")
    lo, hi, cat = sb.parse_required_attr_range(text)
    assert (lo, hi, cat) == (9, 12, "炼妖石")
    from src.device import items as item_catalog
    assert item_catalog.find_by_category_range(cat, lo, hi)
    # 具体物品名（不含「妖石」）不被误并
    assert sb._normalize_attr_category("炼狱战斧") == "炼狱战斧"
    assert sb._normalize_attr_category("炼妖右") == "炼妖石"


def test_choice_give_suspect_level_never_gives_or_crafts(monkeypatch):
    """等级区间读错（2x 也没救回）：本轮不给与、不去庭院打造。"""
    text = ("急人所急[江湖历练任务]快去找到一个1114级装备(30点雅誉)"
            "或猕猴桃(4点雅誉)，并将其交给空慈方丈")
    items = [(text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: "")
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win, **k: "空慈方丈")
    monkeypatch.setattr(sb, "_CHOICE_GIVE_STATE",
                        {"key": None, "fails": 0, "alerted": False})
    monkeypatch.setattr(sb, "_CHOICE_CRAFT_STATE",
                        {"key": None, "done": False, "fails": 0,
                         "last_try": 0.0})
    called = []
    monkeypatch.setattr(sb.give_flow, "pick_choice_by_grid",
                        lambda *a, **k: called.append("grid")
                        or ("given", ""))
    monkeypatch.setattr(sb.give_flow, "close_choice_panel",
                        lambda *a, **k: called.append("close") or True)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: called.append("craft")
                        or (True, ""))
    assert sb._extra_dialog_handler(object(), items, object()) is True
    assert called == []


# ---- 整理货物（妙趣横生变体，2026-12-03 实机全流程验证） ----

def test_wait_handler_dispatches_huowu(monkeypatch):
    """面板锚点在场：wait_handler 交给整理货物模块并占住本帧。"""
    from PIL import Image
    monkeypatch.setattr(sb, "_ring_panel_cleanup_tick", lambda win: False)
    monkeypatch.setattr(sb, "_txwz_tick", lambda *a: False)
    monkeypatch.setattr(sb, "_jiesuo_tick", lambda *a: False)
    monkeypatch.setattr(sb.bugua_mini, "is_ready", lambda bgr: False)
    monkeypatch.setattr(sb.huowu_mini, "is_ready", lambda bgr: True)
    played = []

    def _play(win, first_img=None, prefix="300环"):
        played.append(prefix)
        return True, "ok"

    monkeypatch.setattr(sb.huowu_mini, "play", _play)
    img = Image.new("RGB", (300, 300))
    assert sb._wait_handler(object(), [], None, img) is True
    # 小游戏模块内部统一包「[prefix]」，传裸任务名，避免「[[300环] ]」
    assert played == [sb.MODE_NAME]
