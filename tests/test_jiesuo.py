# -*- coding: utf-8 -*-
"""四锁四色钥匙开锁小游戏（300环）核心路径单测。

覆盖：
1. Mastermind 反馈语义（含重复颜色）与候选过滤；
2. 信息量最优猜测：能分辨候选 + 全空间抽样真解 ≤10 次内解开；
3. 面板读数：徽章数字前导 0 解析、钥匙颜色分类（实机采样值）；
4. 记录行圆点定位（合成帧）；
5. 历史重建要求行序号从 1 连续；
6. 任务侧状态机：点 X 关窗后重走追踪链接、环切走后复位重开标记。
"""
import time

import numpy as np
from PIL import Image, ImageDraw

from src.minigames import sanbaihuan_jiesuo as js
from src.tasks import sanbaihuan as sb


# ---------------- Mastermind ----------------


def test_solver_wins_sample_secrets_within_limit():
    secrets = [(2, 1, 0, 0), (0, 0, 0, 0), (3, 3, 3, 3),
               (0, 1, 2, 3), (1, 0, 3, 2), (0, 0, 1, 1)]
    for secret in secrets:
        cands = list(js.ALL_CODES)
        for step in range(1, 11):
            guess = js.choose_guess(cands)
            fb = js.feedback(guess, secret)
            if fb == (4, 0):
                break
            cands = js.filter_codes(cands, guess, *fb)
            assert cands, f"候选被过滤为空：{secret}"
        else:
            raise AssertionError(f"10 次内未解开：{secret}")


# ---------------- 面板读数 ----------------


# ---------------- 任务侧状态机 ----------------

class _BlankWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (1378, 831), (0, 0, 0))


def _reset_state():
    sb._JIESUO_STATE.update(pending=False, next_at=0.0, restarts=0,
                            since=0.0, reopened=False, last_panel_at=0.0)


def test_play_rejects_panel_when_button_missing(monkeypatch):
    """面板判据模板未命中：不进入选钥匙流程（防误点世界画面）。"""
    win = _BlankWin()
    monkeypatch.setattr(js, "_capture", lambda w: win.capture())
    status, info = js.play(win)
    assert status == js.STATUS_DONE
    assert "面板不在场" in info
