"""无边框窗口原生行为：圆角窗口区域参数（Win10 回退路径的几何约束）。"""
from src.app import window_chrome


def test_rounded_region_box_clamps_radius_and_rejects_bad_size():
    """CreateRoundRectRgn 参数：半径不得超过短边一半，非法尺寸返回 None
    （避免下发零尺寸/负尺寸区域把整个窗口裁没）。"""
    assert window_chrome.rounded_region_box(720, 560, 16) == (720, 560, 32)
    assert window_chrome.rounded_region_box(20, 30, 64) == (20, 30, 20)
    assert window_chrome.rounded_region_box(30, 20, 64) == (30, 20, 20)
    for bad in ((0, 560, 16), (720, 0, 16), (720, 560, 0),
                (-5, 10, 8), (None, 10, 8), ("x", 10, 8)):
        assert window_chrome.rounded_region_box(*bad) is None
