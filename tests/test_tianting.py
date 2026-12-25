"""tianting.py：天庭降妖任务核心判定测试（第一阶段：领取 + 巫医）。

覆盖：
- 领取选项「为民除害，义不容辞」、队伍不足 3 人提示、追踪标题「天庭任务」
- 天宫 (151,114) 领取点导航、无任务追踪时按领取对话框已受理确认领取、
  队伍不足提示后进入监控补人循环
- 天宫小地图巫医：2x OCR 找「超级巫医」与点击点、模态对话框抢先弹出时
  跳过所有小地图鼠标操作并在对话框处理后清理、等待循环（战斗线程
  点击信号 / 超时自行兜底点击）、_auto_wuyi 参数与组号队员 pass
"""
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from src.device import bag
from src.device.dialog_common import SCREEN_CENTER_POS
from src.workflows import anlei_flow as anlei
from src.tasks import tianting
from src.workflows import return_flow, wuyi_flow


class _Win:
    def capture(self, force_activate=False):
        return None


class _ImgWin:
    def __init__(self, img=None):
        self._img = img or Image.new("RGB", (1378, 831))

    def capture(self, force_activate=False):
        return self._img


class _Gate:
    """TrackGate 桩：控件 OCR 返回空、贴帧无操作。"""

    def __init__(self, min_interval=0.0):
        pass

    def ocr(self, img, skip_when_absent=True):
        return []

    def paste_track(self, img, img_np):
        return None


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    for name, value in (
            ("_claim_arrived_by_walk", False), ("_claim_task_filter_on", None),
            ("_claim_map_kept_open", False), ("_team_checked", False),
            ("_task_gone_last_round", False), ("_returned_last_round", False),
            ("_accepted_in_cycle", 0), ("_fight_via_kanda", False),
            ("_fight_cached_used", False), ("_battle_failed_reason", None)):
        monkeypatch.setattr(tianting, name, value)
    monkeypatch.setattr(tianting, "log", lambda *a, **k: None)
    monkeypatch.setattr(tianting, "move_away", lambda w: None)
    monkeypatch.setattr(wuyi_flow, "log", lambda *a, **k: None)
    monkeypatch.setattr(wuyi_flow, "move_away", lambda w: None)


def test_claim_option_team_warning_and_task_title(monkeypatch):
    """绿色选项匹配；队伍不足提示点屏关闭（限对话区）；追踪标题
    「天庭任务[常规玩法]」命中且不误命中修罗/阿三历练的「常规玩法」。"""
    img = np.zeros((831, 1378, 3), np.uint8)
    monkeypatch.setattr(tianting.task_tracker, "is_green_text",
                        lambda f, r: True)
    monkeypatch.setattr(
        tianting.task_tracker, "green_text_center",
        lambda f, r, prefer_underline=False:
        ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2))
    items = [("为民除害，义不容辞", [433, 423, 600, 444], 1.0)]
    found = tianting._find_claim_option(items, img)
    assert found is not None and found[2] == "为民除害，义不容辞"
    assert found[3] is False and found[4] is True  # 非兜底、可缓存
    assert tianting._find_claim_option(
        [("暂且作罢", [434, 439, 520, 462], 1.0)], img) is None
    # 队伍不足 3 人提示：命中点屏关闭；追踪面板左区同词不算
    clicks = []
    monkeypatch.setattr(tianting, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    warn = [("前途凶险，还是请少侠组成3人以上的队伍再来吧！",
             [438, 360, 940, 380], 0.99)]
    assert tianting._handle_team_warning(_Win(), warn, img) is True
    assert clicks == [SCREEN_CENTER_POS]
    assert tianting._handle_team_warning(
        _Win(), [("前途凶险", [20, 260, 120, 280], 0.99)], img) is False
    assert clicks == [SCREEN_CENTER_POS]
    # 追踪标题：天庭任务命中；其它「常规玩法」任务不误命中
    monkeypatch.setattr(tianting.task_tracker, "is_green_text",
                        lambda f, r: False)
    monkeypatch.setattr(tianting.task_tracker, "panel_row_xmax",
                        lambda np_img: 400)
    trk = [("天庭任务[常规玩法]", [12, 222, 170, 244], 1.0)]
    assert tianting.task_tracker.has_task_in(
        trk, img, tianting.TASK_TITLE, tianting.TASK_FALLBACK_TEXTS)
    for other in ("修罗任务[常规玩法]", "历练任务[常规玩法]"):
        assert not tianting.task_tracker.has_task_in(
            [(other, [12, 222, 170, 244], 1.0)], img,
            tianting.TASK_TITLE, tianting.TASK_FALLBACK_TEXTS)
    # 结果对话框判据只认对话区
    assert tianting._claim_result_dialog_present(
        [("任务已受理", [438, 360, 560, 380], 0.9)]) is True
    assert tianting._claim_result_dialog_present(
        [("天庭任务[常规玩法]", [20, 240, 180, 260], 0.9)]) is False
    # 看打对话框：绿色选项「妖孽，看剑」完整/尾部命中；仅对话区绿字可点
    monkeypatch.setattr(tianting.task_tracker, "is_green_text",
                        lambda f, r: True)
    monkeypatch.setattr(
        tianting.task_tracker, "green_text_center",
        lambda f, r, prefer_underline=False:
        ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2))
    monkeypatch.setattr(tianting.app_utils, "high_perf_click",
                        lambda *a, **k: False)
    monkeypatch.setattr(tianting.app_utils, "fixed_pos_set",
                        lambda *a, **k: None)
    fight_clicks = []
    monkeypatch.setattr(
        tianting, "human_click",
        lambda w, x, y, **k: fight_clicks.append((x, y)))
    fight_items = [("妖孽，看剑！", [443, 431, 640, 450], 0.99),
                   ("我只是路过的", [444, 458, 560, 479], 0.99)]
    assert tianting._handle_fight_dialog(_Win(), fight_items, img) is True
    assert tianting._fight_via_kanda is True
    assert fight_clicks == [((443 + 640) // 2, (431 + 450) // 2)]
    # 追踪面板左区同文案不点击
    fight_clicks.clear()
    tianting._fight_via_kanda = False
    assert tianting._handle_fight_dialog(
        _Win(), [("妖孽，看剑！", [20, 260, 180, 280], 0.99)], img) is False
    assert fight_clicks == []


def test_claim_map_walk_and_no_tracking_accept(monkeypatch):
    """天宫 (151,114) 领取点导航；无任务追踪时按领取对话框已受理确认；
    队伍不足提示在 allow_fill 时进入监控补人循环。"""
    calls = []
    monkeypatch.setattr(
        tianting.claim_flow, "open_claim_map",
        lambda w, pos, **kw: calls.append((pos, kw)) or (True, "ok"))
    ok, _info = tianting._open_claim_map(_Win(), ("长安城", 1, 1))
    assert ok is True
    assert calls[0][0] == ("长安城", 1, 1)
    assert calls[0][1]["map_name"] == "天宫"
    assert calls[0][1]["map_coord"] == (151, 114)
    assert calls[0][1]["map_pos"] == tianting.TIANGONG_MAP_POS == (722, 388)
    # 已在领取点附近且领取按钮可见：不导航
    monkeypatch.setattr(tianting, "is_in_battle", lambda w: False)
    monkeypatch.setattr(tianting.game_map, "match_frame_np",
                        lambda frame, icon, **k: (600, 400))
    monkeypatch.setattr(tianting.game_map, "read_map_position",
                        lambda w, img=None: ("天宫", 151, 114))
    walk_calls = []
    monkeypatch.setattr(
        tianting, "_open_claim_map",
        lambda w, pos=None: walk_calls.append(pos) or (True, "ok"))
    ok, info = tianting._walk_to_claim_spot(_ImgWin())
    assert ok is True and "领取点附近" in info and walk_calls == []
    # 领取：选项已点击，但无任务追踪 → 选项消失 + 无警告 → 按已受理确认
    monkeypatch.setattr(tianting, "is_in_battle_frame", lambda f: False)
    monkeypatch.setattr(tianting, "human_click", lambda w, x, y, **k: None)
    monkeypatch.setattr(tianting.task_tracker, "ocr_track",
                        lambda img: ([], None))
    monkeypatch.setattr(tianting, "dialog_frame_score", lambda img: 0.95)
    monkeypatch.setattr(tianting.task_tracker, "TrackGate", _Gate)
    monkeypatch.setattr(tianting, "CLAIM_RESULT_SETTLE", 0.0)
    monkeypatch.setattr(tianting, "_claim_verify_wait",
                        lambda *a, **k: None)
    claimed_clicks = []
    monkeypatch.setattr(
        tianting, "_click_claim_option",
        lambda w, items, img_np, learn=True:
        claimed_clicks.append(learn) or True)
    seen_items = [("为民除害，义不容辞", [433, 423, 600, 444], 1.0)]
    monkeypatch.setattr(
        tianting, "_click_entry_ensuring_dialog",
        lambda w, allow_auto_dialog=False:
        (True, "已点击领取任务按钮", "领取任务按钮", (10, 10),
         (list(seen_items), np.zeros((831, 1378, 3), np.uint8))))
    dialog_after = [("路见不平，拔刀相助", [438, 360, 700, 380], 0.99)]
    monkeypatch.setattr(
        tianting.game_map, "ocr_region",
        lambda img, region: (list(dialog_after),
                             np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(
        tianting.task_tracker, "has_new_task_in",
        lambda items, img_np, title, fallbacks, pre_sig=None: False)
    dismissed = []
    monkeypatch.setattr(
        tianting, "_dismiss_claim_result_dialogs",
        lambda w, items=None, img_np=None, timeout=None:
        dismissed.append(1) or True)
    ok, info, frame = tianting._claim_task(_ImgWin())
    assert ok is True and "按领取对话框确认" in info and frame is None
    assert claimed_clicks == [True] and dismissed == [1]
    # 队伍不足提示（allow_fill）：打开监控补人循环并返回失败等下轮重领
    warn_items = [("前途凶险，还是请少侠组成3人以上的队伍再来吧！",
                   [438, 360, 940, 380], 0.99)]
    monkeypatch.setattr(
        tianting, "_click_entry_ensuring_dialog",
        lambda w, allow_auto_dialog=False:
        (True, "已点击领取任务按钮", "领取任务按钮", (10, 10),
         (list(warn_items), np.zeros((831, 1378, 3), np.uint8))))
    fills = []
    monkeypatch.setattr(
        tianting, "_monitor_team_and_fill",
        lambda w, create_if_missing=False:
        fills.append(create_if_missing))
    ok2, info2, _ = tianting._claim_task(
        _ImgWin(), allow_fill=True, create_team_if_missing=True)
    assert ok2 is False and "队伍已补齐" in info2
    assert fills == [True]
    # 诊断页领取验证：选项仅移动鼠标定位不点击，最后点屏幕中间关闭
    monkeypatch.setattr(tianting.task_tracker, "is_green_text",
                        lambda f, r: True)
    monkeypatch.setattr(
        tianting.task_tracker, "green_text_center",
        lambda f, r, prefer_underline=False:
        ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2))
    monkeypatch.setattr(tianting, "_walk_to_claim_spot",
                        lambda w, just_returned=False: (True, "已在领取点附近"))
    verify_items = list(seen_items) + [
        ("妖怪厉害，你另请高明（取消任务）", [437, 470, 671, 488], 0.98)]
    monkeypatch.setattr(
        tianting, "_click_entry_ensuring_dialog",
        lambda w, allow_auto_dialog=False:
        (True, "已点击领取任务按钮", "领取任务按钮", (10, 10),
         (list(verify_items), np.zeros((831, 1378, 3), np.uint8))))
    vwin = SimpleNamespace(rect=SimpleNamespace(left=100, top=200),
                           capture=lambda force_activate=False: None)
    moved = []
    monkeypatch.setattr(tianting, "human_move",
                        lambda x, y: moved.append((x, y)))
    vclicks = []
    monkeypatch.setattr(tianting, "human_click",
                        lambda w, x, y, **k: vclicks.append((x, y)))
    ok_v, info_v = tianting.verify_claim_flow(vwin)
    assert ok_v is True and "未领取任务" in info_v
    assert moved == [(100 + (433 + 600) // 2, 200 + (423 + 444) // 2)]
    # 取消选项行内按选项长度比例取中心（非屏幕中间）
    assert vclicks == [(437 + int((671 - 437) * (4.5 / 13)), 479)]
    assert vclicks[0] != SCREEN_CENTER_POS
    monkeypatch.setattr(tianting, "_walk_to_claim_spot",
                        lambda w, just_returned=False: (False, "寻路失败"))
    ok_v2, info_v2 = tianting.verify_claim_flow(vwin)
    assert ok_v2 is False and "走位失败" in info_v2
    # ---- 暗雷状态机：到达→降落→降落首走右键→站定续走→对话框不点→复位 ----
    anlei.reset_anlei_state()
    monkeypatch.setattr(anlei, "log", lambda *a, **k: None)
    monkeypatch.setattr(anlei.battle_lib, "watch_in_battle", lambda: False)
    monkeypatch.setattr(anlei, "dialog_frame_score", lambda img: 0.1)
    monkeypatch.setattr(anlei, "ANLEI_POS_CHECK_INTERVAL", 0.0)
    monkeypatch.setattr(anlei, "ANLEI_WALK_CHECK_INTERVAL", 0.0)
    monkeypatch.setattr(anlei, "ANLEI_LAND_RETRY_AFTER", 0.0)
    monkeypatch.setattr(anlei, "ANLEI_WALK_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(anlei, "ANLEI_STAND_POLLS", 1)
    assert anlei.parse_anlei_map(
        "请前往大唐边境仔细搜查（暗雷战斗）") == "大唐边境"
    assert anlei.parse_anlei_map("没有任何地名的暗雷任务") is None
    positions = [("长安城", 50, 50), ("大唐边境", 100, 100)]
    monkeypatch.setattr(
        anlei.game_map, "read_map_position",
        lambda w, img=None:
        positions.pop(0) if positions else ("大唐边境", 100, 100))
    landed = []
    monkeypatch.setattr(anlei.zuoqi, "ensure_landed",
                        lambda w: landed.append(1) or (True, "已降落"))
    monkeypatch.setattr(anlei.zuoqi, "close_feixingyuqi_panel",
                        lambda w: (True, "已关闭面板"))
    anlei_clicks = []
    monkeypatch.setattr(
        anlei.app_utils, "human_click",
        lambda w, x, y, button="primary":
        anlei_clicks.append((x, y, button)))
    anlei_items = [("请前往大唐边境仔细搜查（暗雷战斗）",
                    [10, 240, 320, 262], 0.99)]
    awin = _ImgWin()
    assert anlei.handle_anlei(awin, list(anlei_items)) is False
    assert anlei._STATE["armed"] is True and landed == []
    assert anlei._STATE["tag"] == anlei.TAG
    # 跨图位移启动 → 目标地图内位置连续稳定 3 轮 → 降落
    assert anlei.handle_anlei(awin, list(anlei_items)) is False
    assert anlei._STATE["move_seen"] is True
    for _ in range(2):
        assert anlei.handle_anlei(awin, list(anlei_items)) is False
    assert landed == []
    assert anlei.handle_anlei(awin, list(anlei_items)) is True
    assert landed == [1] and anlei._STATE["phase"] == 1
    # 降落后第一次走位：立即右键点地面
    assert anlei.handle_anlei(awin, list(anlei_items)) is True
    assert anlei_clicks == [(430, 660, "secondary")]
    # 标准对话框在场不点世界；站定（≥1 轮读数相同）后下一次右键走位
    monkeypatch.setattr(anlei, "dialog_frame_score", lambda img: 0.95)
    assert anlei.handle_anlei(awin, list(anlei_items)) is False
    monkeypatch.setattr(anlei, "dialog_frame_score", lambda img: 0.1)
    assert anlei.handle_anlei(awin, list(anlei_items)) is False  # 计数首轮
    assert anlei.handle_anlei(awin, list(anlei_items)) is True
    assert anlei_clicks[-1] == (950, 230, "secondary")
    assert len(anlei_clicks) == 2
    # 触发词连续缺失（非空帧累计）5 轮 → 复位
    other = [("任务追踪其他内容", [10, 240, 200, 262], 0.99)]
    for _ in range(anlei.ANLEI_ABSENT_RESET - 1):
        assert anlei.handle_anlei(awin, list(other)) is False
    assert anlei._STATE["armed"] is True
    assert anlei.handle_anlei(awin, list(other)) is False
    assert anlei._STATE["armed"] is False
    # 跨任务 tag 隔离：A 任务状态残留时 B 任务调用自动复位重武装
    assert anlei.handle_anlei(awin, list(anlei_items),
                              tag="[天庭降妖]") is False
    assert anlei._STATE["tag"] == "[天庭降妖]" and anlei._STATE["armed"]
    anlei._STATE["phase"] = 1
    assert anlei.handle_anlei(awin, list(anlei_items), tag="[抓鬼]") is False
    assert anlei._STATE["tag"] == "[抓鬼]"
    assert anlei._STATE["phase"] == 0 and anlei._STATE["armed"]
    anlei.reset_anlei_state()
    # ---- 返程道具名称扫描：任务储物格从下往上（最后一格最先命中） ----
    anchor = (600, 300)
    ordered = return_flow._grid_points_bottom_up(anchor)
    assert ordered[0] == (4, 6, (600 + 309, 300 + 327))
    assert ordered[-1] == (1, 1, (600 + 55, 300 + 174))
    monkeypatch.setattr(return_flow, "log", lambda *a, **k: None)
    monkeypatch.setattr(return_flow.give_flow, "park_cursor",
                        lambda w: None)
    monkeypatch.setattr(return_flow.bag, "find_bag_box",
                        lambda w: anchor)
    monkeypatch.setattr(return_flow.bag, "bag_empty_cells",
                        lambda img, anc: [])
    hovers = []
    monkeypatch.setattr(
        return_flow.give_flow, "read_tooltip_lines",
        lambda w, pt, **k:
        hovers.append((pt, k)) or
        (["道具描述", "天庭焰光旗"] if pt == (909, 627) else ["其他道具"]))
    hit_pt, hit_info = return_flow.find_return_item_by_name(
        _ImgWin(), ("天庭焰光旗", "天庭焰光"), "天庭焰光旗",
        prefix="[天庭降妖]")
    assert hit_pt == (909, 627) and "天庭焰光旗" in hit_info
    assert hovers == [((909, 627), {"min_right": 0, "max_dy": 260})]
    # ReturnFlow 配 item_keywords 时走名称路径（无需图标模板/预检）
    monkeypatch.setattr(tianting, "_return_flow", None)
    monkeypatch.setattr(tianting, "_open_task_box",
                        lambda w: (True, "任务储物格已打开"))
    monkeypatch.setattr(return_flow, "is_in_battle", lambda w: False)
    monkeypatch.setattr(return_flow, "close_return_panels",
                        lambda *a, **k: None)
    monkeypatch.setattr(return_flow.game_map, "read_map_position",
                        lambda w, img=None: ("天宫", 151, 114))
    used = []
    monkeypatch.setattr(
        return_flow, "use_return_item_by_name",
        lambda w, kws, label, target, prefix, bag_closed_label=None:
        used.append((kws, label, target, prefix)) or (True, "已右键使用"))
    rf = tianting._get_return_flow()
    assert rf.item_keywords == tianting.RETURN_KEYWORDS
    ok_ret, info_ret = rf.run(_ImgWin())
    assert ok_ret is True and "天庭焰光旗" in info_ret
    assert used == [(tianting.RETURN_KEYWORDS, "天庭焰光旗", "天宫",
                     "[天庭降妖]")]
    # ---- 战后检查：胜利路径走条状区暂离检测；落轮回司判失败不检查 ----
    away_calls = []
    monkeypatch.setattr(
        tianting, "_handle_strip_away",
        lambda w, img=None, stage="":
        away_calls.append(stage) or (False, "条状区无暂离标记"))
    monkeypatch.setattr(tianting.game_map, "read_map_position",
                        lambda w, img=None: ("大唐边境", 100, 100))
    assert tianting._on_battle_end(_ImgWin(), _ImgWin().capture()) is False
    assert away_calls == ["战后"]
    monkeypatch.setattr(tianting.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    assert tianting._on_battle_end(_ImgWin(), _ImgWin().capture()) is True
    assert tianting._battle_failed_reason == "dead"
    assert away_calls == ["战后"]


def test_wuyi_minimap_flow_modal_race_and_auto_wuyi(monkeypatch):
    """小地图 2x OCR 找「超级巫医」；模态对话框抢先弹出时不做任何小地图
    鼠标点击；等待循环走战斗线程信号/自行兜底；_auto_wuyi 传参与队员 pass。"""
    monkeypatch.setattr(wuyi_flow.map_nav, "locate_search_bar",
                        lambda w, img=None: {"x": 379, "y": 227})
    zoom_items = [("玄阴仙子", [330, 216, 440, 252], 1.0),
                  ("超级巫医", [500, 300, 620, 336], 0.95)]
    monkeypatch.setattr(wuyi_flow.game_map, "ocr_zoom",
                        lambda crop: (zoom_items, None))
    monkeypatch.setattr(wuyi_flow.game_map, "match_frame_np",
                        lambda frame, icon, **k: (991, 217))
    img = Image.new("RGB", (1378, 831))
    # 天宫窄窗：关闭按钮锚点收紧右缘 991-45=946，不越出窗口到世界画面
    assert wuyi_flow._minimap_canvas_region(None, img) == (
        239, 247, 946, 657)
    pt, hit, _texts = wuyi_flow._find_minimap_label(_Win(), img)
    assert hit == "超级巫医"
    # 画布区域 (239,247)-(946,657)，2x OCR 框映射回全帧
    assert pt == (239 + (500 + 620) // 4, 247 + (300 + 336) // 4)
    cx, cy = wuyi_flow._label_click_center(
        [100, 200, 300, 220], "超级巫医玄阴仙子", "超级巫医")
    assert cx < 200 and cy == 210
    # 重叠标签被 OCR 读成「超级平级巫医」：按完整标签长度取行首段中心，
    # 不按尾词「巫医」取到右侧重叠点（实机点偏会多走 ~18 格）
    cx2, cy2 = wuyi_flow._label_click_center(
        [734, 402, 824, 422], "超级平级巫医", "巫医", full_label="超级巫医")
    assert cx2 == 734 + int(90 * (2 / 6)) and cy2 == 412
    # OCR 误读成等长别名（「超红巫医」）：取整框中心
    cx3, cy3 = wuyi_flow._label_click_center(
        [733, 402, 787, 422], "超红巫医", "巫医", full_label="超级巫医")
    assert (cx3, cy3) == ((733 + 787) // 2, 412)
    # 安全取消「普通」：对话框在场直接返回 modal，不点击
    monkeypatch.setattr(wuyi_flow, "_standard_dialog_present",
                        lambda im: True)
    clicks = []
    monkeypatch.setattr(
        wuyi_flow, "human_click",
        lambda w, x, y, **k:
        clicks.append((x, y, k.get("button", "primary"))))
    ok_u, modal = wuyi_flow._safe_uncheck_putong(_ImgWin(), "[天庭降妖]")
    assert ok_u is False and modal is True and clicks == []
    # heal_by_minimap：点击超级巫医后模态对话框抢先弹出 → 只点了 NPC 名一次
    monkeypatch.setattr(wuyi_flow, "is_in_battle", lambda w: False)
    monkeypatch.setattr(wuyi_flow.game_map, "read_map_position",
                        lambda w, img=None: ("天宫", 151, 114))
    opened = []
    monkeypatch.setattr(
        wuyi_flow.game_map, "open_mini_map",
        lambda w: opened.append("mini") or (True, "ok"))
    monkeypatch.setattr(
        wuyi_flow.game_map, "open_mini_map_by_name",
        lambda w, name: opened.append(("by_name", name)) or (True, "ok"))
    filter_calls = []
    monkeypatch.setattr(
        wuyi_flow.map_nav, "set_minimap_putong_filter",
        lambda w, checked, log_fn=None:
        filter_calls.append(checked) or (True, "ok"))
    dialogs = iter([False, True])
    monkeypatch.setattr(wuyi_flow, "_standard_dialog_present",
                        lambda im: next(dialogs, True))
    waited = []
    real_wait = wuyi_flow._wait_minimap_wuyi_dialog
    monkeypatch.setattr(
        wuyi_flow, "_wait_minimap_wuyi_dialog",
        lambda *a, **k: waited.append(a) or (True, "巫医医治完成"))
    cleanup = []
    monkeypatch.setattr(
        wuyi_flow, "_cleanup_minimap_after_wuyi",
        lambda w, prefix, include_world=False:
        cleanup.append(include_world) or True)
    monkeypatch.setattr(wuyi_flow.battle, "wuyi_expected_at", 0.0)
    ok, info = wuyi_flow.heal_by_minimap(
        _ImgWin(), prefix="[天庭降妖]", map_name="天宫", npc_name="超级巫医")
    assert ok is True and "巫医医治完成" in info
    assert opened == ["mini"] and filter_calls == [True]
    assert len(clicks) == 1
    label_x, label_y, _btn = clicks[0]
    assert label_x == 519 and label_y == 406
    assert wuyi_flow.battle.wuyi_expected_at > 0
    assert len(waited) == 1 and cleanup == [False]
    # 等待循环：战斗线程已点击选项 → 立即成功
    monkeypatch.setattr(wuyi_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(wuyi_flow.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(wuyi_flow.battle, "last_wuyi_option_at",
                        time.time() + 10)
    ok2, info2 = real_wait(
        _ImgWin(), time.time(), "[天庭降妖]", "天宫", "超级巫医", timeout=5)
    assert ok2 is True and "巫医医治完成" in info2
    # 战斗线程未处理：对话框出现超过宽限 → 自行兜底点击选项
    monkeypatch.setattr(wuyi_flow.battle, "last_wuyi_option_at", 0.0)
    monkeypatch.setattr(wuyi_flow, "_standard_dialog_present",
                        lambda im: True)
    monkeypatch.setattr(wuyi_flow, "is_in_battle_frame", lambda f: False)
    monkeypatch.setattr(
        wuyi_flow.game_map, "ocr_regions",
        lambda img, regions: (
            [("我是超级巫医，可以帮你医治召唤兽",
              [500, 400, 900, 430], 0.99)],
            np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(wuyi_flow, "_find_wuyi_option_in_frame",
                        lambda *a, **k: (600, 420))
    recorded = []
    monkeypatch.setattr(
        wuyi_flow.battle, "record_wuyi_option_pos",
        lambda pt, text=None: recorded.append((pt, text)))
    monkeypatch.setattr(wuyi_flow, "MINIMAP_WUYI_SELF_HANDLE_GRACE", 0.0)
    clicks.clear()
    ok3, info3 = real_wait(
        _ImgWin(), time.time() - 1.0, "[天庭降妖]", "天宫", "超级巫医",
        timeout=5)
    assert ok3 is True and "自行点击" in info3
    assert clicks and clicks[0][:2] == (600, 420)
    assert recorded and recorded[0][0] == (600, 420)
    # _auto_wuyi：传天宫/超级巫医参数，组号模式成功后跑队员巫医 pass
    healed = []
    monkeypatch.setattr(
        tianting.wuyi_flow, "heal_by_minimap",
        lambda win, **kw: healed.append(kw) or (True, "ok"))
    monkeypatch.setattr(tianting.tab_group, "active", lambda: True)
    passes = []
    monkeypatch.setattr(tianting.tab_group, "member_wuyi_pass",
                        lambda win: passes.append(win))
    assert tianting._auto_wuyi("W")[0] is True
    assert healed == [{"prefix": "[天庭降妖]", "map_name": "天宫",
                       "npc_name": "超级巫医",
                       "label_needles": ("超级巫医", "巫医")}]
    assert passes == ["W"]
    # 诊断页巫医验证：同一小地图巫医链路（验证前缀）
    ok_v, _info_v = tianting.verify_wuyi_flow("W")
    assert ok_v is True
    assert healed[-1]["prefix"] == "[天庭降妖][验证]"
    assert healed[-1]["map_name"] == "天宫"
    assert healed[-1]["npc_name"] == "超级巫医"
    assert healed[-1]["self_handle_grace"] == 0.0
