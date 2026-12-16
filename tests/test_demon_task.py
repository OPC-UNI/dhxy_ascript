# -*- coding: utf-8 -*-
"""降魔任务识别单测（纯文本解析，不触真实游戏）。

样例取自用户 2026-11-23 实机截图的任务栏 OCR（任务详情原文）：
- 三藏逢魔（四圣庄 / 万寿山两种变体）：击杀类
- 殿前献艺（暗雷/锁妖网）：需重新领取
- 宝象迷情（显形镜 A/B）：显形镜类
- 智斗黄袍（黄袍怪多轮）：黄袍怪类
"""
from src.device import demon_task as dt


# 实机 OCR 文本（按行拼接；task_panel.objective_lines 的输出）
KILL_SISHENG = (
    "三藏黑松林迷路，误入黄袍怪老巢，性"
    "命危急。义士速赶至四圣庄，消灭神通"
    "魔尊(四圣庄，163，105)，为营救三藏而"
    "战！"
)
KILL_WANSHOU = (
    "三藏黑松林迷路，误入黄袍怪老巢，性"
    "命危急。义士速赶至万寿山，消灭天眼"
    "魔尊(万寿山，37，11)，为营救三藏而战"
)
XIANXING = (
    "前往平顶山的(187，27)，(269，28)几处"
    "使用显形镜查探。"
)
ANLEI = (
    "义士且去平顶山或火云戈壁，使用道具"
    "栏的锁妖网，与队友合力捕捉3只暗雷怪"
    "(呆头小虫、粗放大鬼、西域哑马)。【"
    "吃/不吃摄妖香均可触发任务暗雷，战斗"
    "胜利才算捕捉成功哦】。"
)
HUANGPAO = (
    "前往平顶山（302，22）消灭愤怒的黄袍"
    "怪。"
    "智斗黄袍为限时通关任务，一旦切入战"
    "斗，请在7分钟内完成尽可能多轮次的挑"
    "战（最多5轮）。"
)
# 奎星归位（奎木狼）：目标名紧邻括号地图坐标、无击杀动词（用户
# 2026-11-25 实机截图，任务栏 OCR 原文）
KUIXING_GUIWEI = (
    "奎木狼(火云戈壁，134，12)终于要出动了，"
    "与他一决雌雄吧！"
)
# 修罗任务（用户 2026-11-26 实机截图）：任务栏「常规玩法」分组下的
# 单杀任务；任务目的为层级图坐标文案
XIULUO_FENGCHAO = "前往凤巢六层(84,55)处消灭修罗。"
XIULUO_DAYANTA = "请速去大雁塔四层(108, 37)处消灭修罗，阻止它为非作歹。"


def test_xianxing_task_two_coords():
    rec = dt.recognize("宝象迷情", XIANXING)
    assert rec["kind"] == dt.KIND_XIANXING
    assert rec["reclaim"] is False
    assert rec["map"] == "平顶山"
    assert rec["coords"] == [(187, 27), (269, 28)]
    assert rec["coord_a"] == (187, 27)
    assert rec["coord_b"] == (269, 28)
    assert rec["item"] == "显形镜"
    assert rec["item_icon"] == "wubei_xianxingjing.png"
    assert rec["item_location"] == "task_box"


def test_kill_task_kuixing_guiwei_kuimulang():
    """奎星归位：目标名紧邻括号地图坐标、无击杀动词，杀一次（2026-11-25）。"""
    rec = dt.recognize("奎星归位", KUIXING_GUIWEI)
    assert rec["kind"] == dt.KIND_KILL
    assert rec["reclaim"] is False
    assert rec["map"] == "火云戈壁"
    assert rec["coords"] == [(134, 12)]
    assert rec["coord_a"] == (134, 12) and rec["coord_b"] is None
    assert rec["target"] == "奎木狼"
    assert rec["max_rounds"] == 1  # 用户确认：同样是杀一次
    assert "击杀任务" in dt.describe(rec)


def test_xiuluo_task_kill_once_layer_map():
    """修罗任务：单杀（轮次 1），层级图地名整名保留（不归一成「凤巢」）。"""
    rec = dt.recognize("修罗任务", XIULUO_FENGCHAO)
    assert rec["kind"] == dt.KIND_KILL
    assert rec["reclaim"] is False
    assert rec["map"] == "凤巢六层"
    assert rec["coords"] == [(84, 55)]
    assert rec["coord_a"] == (84, 55) and rec["coord_b"] is None
    assert rec["target"] == "修罗"
    assert rec["max_rounds"] == 1  # 用户确认：修罗都是只杀一次
    assert "击杀任务" in dt.describe(rec)
    assert "轮次=1" in dt.describe(rec)


def test_sancang_not_misjudged_as_huangpao():
    """三藏逢魔文案含「黄袍怪老巢」是叙述，不得误判为黄袍怪多轮任务。"""
    for text in (KILL_SISHENG, KILL_WANSHOU):
        rec = dt.recognize("三藏逢魔", text)
        assert rec["kind"] == dt.KIND_KILL
        assert rec["target"] in ("神通魔尊", "天眼魔尊")


def test_reclaim_anlei():
    rec = dt.recognize("殿前献艺", ANLEI)
    assert rec["kind"] == dt.KIND_RECLAIM
    assert rec["reclaim"] is True
    assert "暗雷" in rec["reclaim_reason"]
    assert rec["coords"] == []


