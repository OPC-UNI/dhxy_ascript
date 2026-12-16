"""minigames/jiguan.py：封印机关破解的标签定位与解除结果判定。

2026-11-18 实机重标定：旧模板跨封印点背景误匹配（真实剑位 0.28-0.53、
背景杂岩 0.6-0.76），点击落空后「超时=成功」把未破除的封印当成功、
人物原地卡死。改为 OCR 标签「封印机关·黄/蓝/红」定位（剑身 = 标签上方
JIGUAN_SWORD_DY），结果只认三种直接信号：换一处 / 已被破解 / 已完成
玄枢轶闻任务；超时按落空换下一个机关，绝不按成功处理。

2026-11-20 流洲实机补两处：①人物身体可能挡住某个机关标签（OCR 与
2x 放大都读不出），已有标签全部点过而仍缺机关时走开一小步再重扫；
②点对机关的结局可能是剧情式（玩家「怎么没有反应？」→ 神秘人「玄宝
已被人抢先一步取走」），非「换一处」的结果对话框按成功处理。
"""
import numpy as np

from src.minigames import jiguan


class _Win:
    def capture(self, force_activate=False):
        return np.zeros((831, 1378, 3), dtype=np.uint8)


# ---- 标签解析（2026-11-18 实机帧实测值）----


# ---- 解除结果信号 ----

def _patch_result(monkeypatch, items):
    monkeypatch.setattr(jiguan, "dialog_frame_score", lambda img: 1.0)
    monkeypatch.setattr(jiguan.game_map, "ocr_region",
                        lambda img, region: (items, None))


def test_result_dialog_timeout_returns_none(monkeypatch):
    """无结果对话框 → None（调用方按落空处理，绝不按成功）。"""
    monkeypatch.setattr(jiguan, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(jiguan.time, "sleep", lambda s: None)
    assert jiguan._jiguan_result_dialog(_Win(), timeout=0.01) is None


# ---- play 主流程 ----

_IMG = object()  # 场景帧替身（颜色校验已打桩）


def _install(monkeypatch, labels, results):
    """安装替身：labels 供 _wait_scene，results 按点击次数消费。"""
    clicks = []
    dismissed = []
    landed = []
    outcomes = iter(results)
    timeouts = []

    monkeypatch.setattr(jiguan, "log", lambda *a, **k: None)
    monkeypatch.setattr(jiguan.time, "sleep", lambda s: None)
    monkeypatch.setattr(jiguan, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(jiguan, "_wait_scene",
                        lambda win: (labels, {}, _IMG))
    monkeypatch.setattr(jiguan, "_point_has_color",
                        lambda img, pos, color: True)
    monkeypatch.setattr(jiguan, "_jiguan_result_dialog",
                        lambda win, timeout=None: next(outcomes))
    monkeypatch.setattr(jiguan, "clear_blocking_dialog",
                        lambda win, prefix="", max_clicks=3:
                        dismissed.append(prefix) or (True, True))
    monkeypatch.setattr(jiguan, "_leave_seal_area",
                        lambda win, prefix="": False)
    monkeypatch.setattr(jiguan.zuoqi, "ensure_landed",
                        lambda win: landed.append("land") or (True, "已降落"))
    monkeypatch.setattr(jiguan.zuoqi, "close_feixingyuqi_panel",
                        lambda win: (True, "面板已关闭"))
    return clicks, dismissed, landed, timeouts


LABELS = [("黄", (760, 400)), ("蓝", (620, 470)), ("红", (800, 560))]


def _play_with_scans(monkeypatch, scans, results, step_ok=True):
    """play 替身：scans/results 按次数消费，_step_aside 按 step_ok 返回。

    返回 (是否成功, 点击坐标列表, 走开次数)。results 耗尽即断言失败。
    """
    clicks = []
    steps = []
    outcomes = iter(results)
    monkeypatch.setattr(jiguan, "log", lambda *a, **k: None)
    monkeypatch.setattr(jiguan.time, "sleep", lambda s: None)
    monkeypatch.setattr(jiguan, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(jiguan, "_wait_scene",
                        lambda win: (next(scans, []), {}, _IMG))
    monkeypatch.setattr(jiguan, "_point_has_color",
                        lambda img, pos, color: True)
    monkeypatch.setattr(jiguan, "_jiguan_result_dialog",
                        lambda win, timeout=None: next(outcomes))
    monkeypatch.setattr(jiguan, "clear_blocking_dialog",
                        lambda win, prefix="", max_clicks=3: (True, True))
    monkeypatch.setattr(jiguan, "_leave_seal_area",
                        lambda win, prefix="": False)
    monkeypatch.setattr(jiguan.zuoqi, "ensure_landed",
                        lambda win: (True, "已降落"))
    monkeypatch.setattr(jiguan.zuoqi, "close_feixingyuqi_panel",
                        lambda win: (True, "面板已关闭"))

    def fake_step(win, labels, prefix=""):
        steps.append(list(labels))
        return step_ok

    monkeypatch.setattr(jiguan, "_step_aside", fake_step)
    ok, _info = jiguan.play(_Win())
    return ok, clicks, steps


# ---- 任务文案颜色提示 + 剑身色块定位（2026-11-24 实机标定）----

def test_hint_color_from_task_description():
    """描述首句颜色提示：玄黄→黄、赤锋→红；无提示返回 None。"""
    assert jiguan._hint_color(
        "玄闻辨真玄枢轶闻玄黄贯气破封断障依据神秘人所言") == "黄"
    assert jiguan._hint_color(
        "玄闻辨真玄枢轶闻赤锋凝华封禁皆破依据神秘人所言") == "红"
    assert jiguan._hint_color("依据神秘人所言，前往封印所在地破解玄石封印") is None
    assert jiguan._hint_color("") is None


BLOB_LABELS = [("黄", (760, 400)), ("蓝", (620, 470)), ("红", (800, 560))]
BLOB_POS = {"黄": (760, 390), "蓝": (620, 450), "红": (800, 540)}


def test_play_hint_color_clicked_first(monkeypatch):
    """「赤锋凝华」→ 首击红机关（剑身色块），不再黄→蓝→红盲试。"""
    clicks, _d, _l, _t = _install(monkeypatch, BLOB_LABELS, [])
    monkeypatch.setattr(jiguan, "_wait_scene",
                        lambda win: (BLOB_LABELS, dict(BLOB_POS), _IMG))
    monkeypatch.setattr(jiguan, "_jiguan_result_dialog",
                        lambda win, timeout=None: "success")
    ok, _info = jiguan.play(
        _Win(), hint_text="玄闻辨真玄枢轶闻赤锋凝华封禁皆破依据神")
    assert ok
    assert clicks[1] == (800, 540)  # 红剑身色块，不是黄


def test_play_failure_walks_away_from_seal(monkeypatch):
    """三个颜色都「换一处」→ 失败后走开封印范围（否则任务原地空转卡死）。"""
    _clicks, _d, _l, _t = _install(monkeypatch, LABELS,
                                   ["fail", "fail", "fail"])
    monkeypatch.setattr(jiguan, "_point_has_color",
                        lambda img, pos, color: True)
    left = []
    monkeypatch.setattr(jiguan, "_leave_seal_area",
                        lambda win, prefix="": left.append(1) or True)
    ok, _info = jiguan.play(_Win())
    assert not ok
    assert left == [1]


