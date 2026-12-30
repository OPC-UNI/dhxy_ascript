# -*- coding: utf-8 -*-
"""血蓝条检测（status_bars）：截帧尺寸不符时的越界保护。"""
import numpy as np

from src.device import status_bars


class _Win:
    def __init__(self, frame):
        self.frame = frame

    def capture(self, force_activate=False):
        return self.frame


def test_frame_size_mismatch_skips_without_crash_or_click(monkeypatch):
    """截帧尺寸与标定 1378x831 不符（2026-12-30 实机 462339810 窗口重开
    瞬间截帧 1036 宽，_scan_fill_edge 越界 IndexError 打死任务线程）：
    跳过检测、不抛异常、不右键点击；标定尺寸帧正常扫描。"""
    clicks, logs = [], []
    monkeypatch.setattr(status_bars, "_last_size_warn", None)
    monkeypatch.setattr(status_bars, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(status_bars, "load_thresholds", lambda: {})
    monkeypatch.setattr(status_bars, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    small = np.zeros((623, 1036, 3), dtype=np.uint8)
    status_bars.check_all_bars(_Win(small))
    assert clicks == []
    assert any(lv == "WARN" and "1036x623" in m for lv, m in logs)
    # 绕过外层门直接扫单条也不越界（按无填充处理）
    assert status_bars._scan_bar(
        small, status_bars.CHAR_HP_RECT, "red", 50) == (None, True)
    # 兽条判定同门控：尺寸不符不误判低血
    assert status_bars.beast_below_threshold(_Win(small)) is False
    # 标定尺寸帧：整条红填充 → 扫到右边缘（≈100%），不触发回满
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    l, t, r, b = status_bars.CHAR_HP_RECT
    frame[t:b, l:r] = (220, 40, 40)
    pct, low = status_bars._scan_bar(
        frame, status_bars.CHAR_HP_RECT, "red", 50)
    assert pct is not None and pct > 0.98 and low is False
