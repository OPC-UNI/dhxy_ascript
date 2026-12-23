# -*- coding: utf-8 -*-
"""任务追踪结构化解析 + 雅誉优先排序（2026-11-27 用户要求）。

覆盖：追踪面板 → 任务名称/所需物品结构化；天书卷号展开；雅誉高/低优先。
"""
from src.device import task_info


def test_order_give_offers_high_low():
    """高雅誉值优先 → 40 在前；低雅誉值优先 → 3 在前；提示框描述行卷号
    （无「天书」前缀）也能解析（标题行 OCR 丢卷号兜底）。"""
    offers = task_info.parse_give_offers(
        "找到一个千年魂石(40点雅誉)或天书残卷一或二(3点雅誉)")
    assert [o.name for o in task_info.order_give_offers(offers, True)] == [
        "千年魂石", "天书残卷一", "天书残卷二"]
    assert [o.name for o in task_info.order_give_offers(offers, False)] == [
        "天书残卷一", "天书残卷二", "千年魂石"]
    assert task_info.volume_any("天书残卷 第七卷") == 7
    # 灵力打造出的任务道具悬停名是「天书残卷三」（无「第/卷」），
    # 与普通物品「天书残卷 第三卷」两种写法都要认
    assert task_info.volume_of("天书残卷三") == 3
    assert task_info.volume_of("天书残卷 第三卷") == 3
    assert task_info.volume_any(
        "残卷第一卷，可以在江湖历练任务中交给需要的NPC") == 1
    assert task_info.volume_any("灵力") is None


