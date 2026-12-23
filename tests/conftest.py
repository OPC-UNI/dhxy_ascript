"""pytest 共享夹具。

关键前置：ascript 的 R 类按 sys.argv[0] 锚定工程根目录——测试进程的
argv[0] 是 pytest，必须显式指定根目录（须在任何 src.* 导入之前）。
"""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ascript.windows.system import R as _R  # noqa: E402

_R._BASE_DIR = ROOT


@pytest.fixture(autouse=True)
def _isolate_role_settings(tmp_path, monkeypatch):
    """隔离角色数据/设置：任何测试都不得读写工程目录的 data/。

    角色设置按角色缓存（role_settings._CACHE），测试间需清空；具体测试
    需要自定义 config_dir/角色时在自己的 fixture 里覆盖。
    """
    from src.core import role_settings, user_data
    monkeypatch.setattr(user_data, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(user_data, "_probe_role_id", lambda: "999999")
    monkeypatch.setattr(user_data, "_ROLE_CACHE", {"id": None, "ts": 0.0})
    role_settings._CACHE.clear()
    yield
    role_settings._CACHE.clear()


@pytest.fixture(autouse=True)
def _stub_alt4_clear(monkeypatch):
    """单测禁止真实按键：Alt+4 清屏默认打桩并复位「已按」状态。

    具体用例需要断言按键次数时自行 monkeypatch press_alt4_clear 覆盖本桩。
    """
    from src.core import app_utils
    app_utils.reset_alt4_clear()
    monkeypatch.setattr(app_utils, "press_alt4_clear",
                        lambda win, prefix="": "已按 Alt+4 完全清屏")
    yield
    app_utils.reset_alt4_clear()


@pytest.fixture
def rng():
    return np.random.default_rng(20261027)


def make_bgr_frame(w=1378, h=831, seed=None):
    """合成 BGR 帧（尺寸同游戏窗口；噪声背景供模板匹配）。"""
    r = np.random.default_rng(seed if seed is not None else 12345)
    return r.integers(0, 256, (h, w, 3), dtype=np.uint8)


def paste_template(frame, template_bgr, x, y):
    """把 BGR 模板贴入帧的 (x, y) 左上角，返回新帧。"""
    out = frame.copy()
    th, tw = template_bgr.shape[:2]
    out[y:y + th, x:x + tw] = template_bgr
    return out


def make_minimap_window_pil(checked=False, putong_checked=False,
                            anchor_xy=(1090, 219), row_y=667,
                            row_xs=(295, 363, 431, 499, 567)):
    """合成小地图窗口结构帧（PIL）：锚点 + 底部筛选行五个勾选框。

    模板全取仓库真实资源（与生产 minimap_filter_boxes 同一匹配链路）；
    默认布局按 2026-11-16 大唐边境实测：锚点中心 (1090,219)，
    五个勾选框中心 x=295/363/431/499/567、y=667。高级庭院场景地图窗口
    较矮（2026-12-23 实机）：anchor_xy=(903,283)、row_y=601、
    row_xs=(483,551,619,687,755)，可传参合成。
    """
    import cv2
    from PIL import Image
    from ascript.windows.system import R
    from src.device import map as game_map

    def _tpl(icon):
        return cv2.imread(R.img(icon), cv2.IMREAD_COLOR)

    frame = make_bgr_frame(seed=20261116)
    anchor = _tpl(game_map.MINI_MAP_OPEN_ICON)
    ah, aw = anchor.shape[:2]
    frame = paste_template(frame, anchor,
                           anchor_xy[0] - aw // 2, anchor_xy[1] - ah // 2)
    on = _tpl(game_map.MINI_MAP_TASK_ON_ICON)
    off = _tpl(game_map.MINI_MAP_TASK_OFF_ICON)
    for i, cx in enumerate(row_xs):
        on_box = (checked and i == game_map.MINI_MAP_FILTER_TASK_INDEX) or (
            putong_checked and i == game_map.MINI_MAP_FILTER_PUTONG_INDEX)
        tpl = on if on_box else off
        th, tw = tpl.shape[:2]
        frame = paste_template(frame, tpl, cx - tw // 2, row_y - th // 2)
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
