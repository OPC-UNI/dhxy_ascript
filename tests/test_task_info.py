# -*- coding: utf-8 -*-
"""任务追踪结构化解析 + 雅誉优先排序（2026-11-27 用户要求）。

覆盖：追踪面板 → 任务名称/所需物品结构化；天书卷号展开；雅誉高/低优先。
"""
from src.device import task_info


def test_order_give_offers_high_low():
    """高雅誉值优先 → 40 在前；低雅誉值优先 → 3 在前。"""
    offers = task_info.parse_give_offers(
        "找到一个千年魂石(40点雅誉)或天书残卷一或二(3点雅誉)")
    assert [o.name for o in task_info.order_give_offers(offers, True)] == [
        "千年魂石", "天书残卷一", "天书残卷二"]
    assert [o.name for o in task_info.order_give_offers(offers, False)] == [
        "天书残卷一", "天书残卷二", "千年魂石"]


