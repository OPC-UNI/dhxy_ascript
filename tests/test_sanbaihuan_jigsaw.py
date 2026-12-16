# -*- coding: utf-8 -*-
"""300环拼图核心路径单测：目标格排列 → 交换序列。

labels 取自 2026-11-26 长安东实机帧（参考图匹配 + 按钮遮挡补全后的
真实结果），该序列的 12 次交换已在实机把拼图复原并通过「完成」。
"""
from src.minigames import sanbaihuan_jigsaw as jigsaw


def test_apply_swaps_no_per_click_park_then_single_park(monkeypatch):
    """交换连点不逐击把光标移回左下角（用户 2026-11-28 反馈），整批
    结束后统一移开一次——复核截帧前棋盘必须干净（光标压块拉低匹配分）。"""
    clicks, parks = [], []
    monkeypatch.setattr(jigsaw, "human_click",
                        lambda w, x, y, **kw: clicks.append((x, y, kw)))
    monkeypatch.setattr(jigsaw, "_park_cursor", lambda w: parks.append(w))
    monkeypatch.setattr(jigsaw.time, "sleep", lambda s: None)
    xs = [0, 100, 200, 300, 400]
    ys = [0, 100, 200, 300, 400]
    win = object()
    jigsaw._apply_swaps(win, xs, ys, [(0, 5), (2, 7)])
    assert clicks == [(50, 50, {"park": False}),
                      (150, 150, {"park": False}),
                      (250, 50, {"park": False}),
                      (350, 150, {"park": False})]
    assert parks == [win]  # 每批交换只收尾移开一次


