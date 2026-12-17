"""退出游戏：先解散/离开队伍，再关闭游戏客户端（所有登录 Tab）。

实机标定（2026-11-17，1378×831，单 Tab 验证）：
- 右下角显示器图标（msg_exit_system_icon.png，ROI 1290,770-1378,831）
  → 右侧系统菜单 → OCR「退出游戏」
  → 「玩法进度提醒」面板底部「退出游戏」按钮（msg_exit_game_btn.png，
     ROI 600,560-1050,780）→ 客户端进程直接关闭，无二次确认框。
- 队伍处理复用 team.leave_or_disband_team（队长解散/队员离开，双模板
  比分数）；多 Tab 逐个切换，找到队长 Tab 解散后即停止队伍处理。
- 退出客户端按「窗口消失 / 无已登录 Tab」判定成功；多 Tab 客户端若只
  关闭当前 Tab，则循环处理剩余 Tab（最多 6 轮），不写 while True。
"""
import time

from ..core import app_utils
from . import game, map as game_map, silent_click, tab_group, team

SYSTEM_ICON = "msg_exit_system_icon.png"
EXIT_BUTTON = "msg_exit_game_btn.png"
SYSTEM_ICON_REGION = (1290, 770, 1378, 831)
EXIT_BUTTON_REGION = (600, 560, 1050, 780)
MENU_OCR_REGION = (1180, 430, 1378, 810)
PANEL_OCR_REGION = (400, 230, 1000, 730)
SYSTEM_ICON_FALLBACK = (1357, 808)
MENU_ITEM_FALLBACK = (1313, 773)
EXIT_BUTTON_FALLBACK = (860, 683)
MENU_WAIT = 4.0
PANEL_WAIT = 4.0
CLIENT_CLOSE_WAIT = 8.0
MAX_CLIENT_ATTEMPTS = 6


def _emit(progress, text):
    if progress is not None:
        try:
            progress(text)
        except Exception:
            pass


def _log(text, level="SYS"):
    try:
        app_utils.log(f"[退出] {text}", level)
    except Exception:
        pass


def _logged_tab_ids(win):
    try:
        return [str(c["id"]) for c in game.list_tab_windows(win)
                if c.get("id")]
    except Exception:
        return []


def _switch_to_tab(win, target_id, attempts=8):
    for _ in range(max(1, int(attempts))):
        if tab_group.current_tab_id(win) == target_id:
            return True
        if tab_group.switch_next_logged(win) is None:
            return False
    return tab_group.current_tab_id(win) == target_id


def leave_teams_for_exit(win, progress=None):
    """退出前处理队伍：逐 Tab 尝试，队长解散即成功；队员离开后继续找队长。

    返回 (ok, 描述)。未组队返回成功（无需操作）；多 Tab 中找不到队长
    Tab 时返回成功但附警告（已离开可离开的队伍，原队伍可能仍存在）。
    """
    tabs = _logged_tab_ids(win)
    if not tabs:
        return True, "没有已登录 Tab"
    current = tab_group.current_tab_id(win)
    visited = {str(current)} if current else set()
    left_info = ""
    max_attempts = max(1, len(tabs)) * 2 + 2
    for _ in range(max_attempts):
        _emit(progress, "正在检查队伍（解散/离开）…")
        ok, info = team.leave_or_disband_team(win)
        if not ok:
            _log(f"队伍处理失败：{info}", "WARN")
            return False, f"队伍处理失败：{info}"
        _log(f"队伍处理：{info}")
        if "已解散队伍" in info:
            return True, info
        if "已离开队伍" in info:
            left_info = info
        target = next((str(tid) for tid in tabs
                       if str(tid) not in visited), None)
        if target is None:
            if left_info:
                return True, left_info + "（未找到队长 Tab，原队伍可能仍存在）"
            return True, "未组队，无需解散"
        visited.add(target)
        if not _switch_to_tab(win, target):
            return False, f"切换 Tab {target} 失败，已停止退出"
    return False, "队伍处理尝试次数超限"


def _scan_text(img, region):
    try:
        items, _ = game_map.ocr_region(img, region)
    except Exception:
        return []
    return [(str(text or ""), rect) for text, rect, _score in (items or [])]


def _find_menu_exit(img):
    """在已打开的系统菜单里找「退出游戏」；返回 (point, menu_visible)。"""
    point = None
    visible = False
    for text, rect in _scan_text(img, MENU_OCR_REGION):
        if not text:
            continue
        visible = True
        if "退出游戏" in text:
            try:
                point = ((int(rect[0]) + int(rect[2])) // 2,
                         (int(rect[1]) + int(rect[3])) // 2)
            except Exception:
                point = MENU_ITEM_FALLBACK
    return point, visible


def _exit_panel_visible(img):
    for text, _rect in _scan_text(img, PANEL_OCR_REGION):
        if any(mark in text for mark in ("玩法进度提醒", "离线修元",
                                         "到主画面")):
            return True
    return False


def _click(win, point, label):
    info = silent_click.send_silent_click(win, point[0], point[1])
    if info is None:
        _log(f"{label}点击投递失败", "WARN")
        return False
    return True


def _open_and_click_exit(win):
    """打开系统菜单 →「退出游戏」→ 提醒面板底部「退出游戏」。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False, "窗口截图失败"
    point = game_map.find_template_in(
        img, SYSTEM_ICON, region=SYSTEM_ICON_REGION)
    if point is None:
        point = SYSTEM_ICON_FALLBACK
    if not _click(win, point, "系统菜单图标"):
        return False, "系统菜单图标点击失败"

    menu_point = None
    menu_visible = False
    deadline = time.time() + MENU_WAIT
    while time.time() < deadline:
        time.sleep(0.35)
        img = win.capture(force_activate=False)
        if img is None:
            return False, "窗口截图失败"
        menu_point, menu_visible = _find_menu_exit(img)
        if menu_point is not None:
            break
    if menu_point is None:
        if menu_visible:
            menu_point = MENU_ITEM_FALLBACK
        else:
            return False, "系统菜单未打开（未找到「退出游戏」）"
    _log(f"系统菜单退出游戏 @ {menu_point}")
    if not _click(win, menu_point, "退出游戏菜单"):
        return False, "退出游戏菜单点击失败"

    button_point = None
    deadline = time.time() + PANEL_WAIT
    while time.time() < deadline:
        time.sleep(0.3)
        img = win.capture(force_activate=False)
        if img is None:
            return False, "窗口截图失败"
        button_point = game_map.find_template_in(
            img, EXIT_BUTTON, region=EXIT_BUTTON_REGION)
        if button_point is not None:
            break
        if _exit_panel_visible(img):
            button_point = EXIT_BUTTON_FALLBACK
            break
    if button_point is None:
        return False, "退出游戏提醒面板未打开（未找到底部退出按钮）"
    _log(f"提醒面板退出游戏 @ {button_point}")
    if not _click(win, button_point, "提醒面板退出游戏"):
        return False, "提醒面板退出游戏点击失败"
    return True, "已点击退出游戏"


def _find_main_window_by_hwnd(hwnd):
    """按句柄在当前主窗口列表中查找窗口对象；不存在返回 None。"""
    hwnd = int(hwnd or 0)
    if not hwnd:
        return None
    try:
        for w in game.list_main_windows():
            if int(getattr(w, "hwnd", 0) or 0) == hwnd:
                return w
    except Exception:
        pass
    return None


def exit_client(win, progress=None, single_window=False):
    """关闭游戏客户端；多 Tab 客户端逐 Tab 退出，直到窗口消失/无登录 Tab。

    single_window=True（自动收尾「退出游戏」只作用于当前绑定窗口）：
    始终只操作传入窗口的句柄，不随 find_main_window 回退到其他游戏窗口。
    """
    hwnd = int(getattr(win, "hwnd", 0) or 0)

    def _current():
        if not single_window:
            return game.find_main_window()
        if not hwnd:
            return win
        return _find_main_window_by_hwnd(hwnd)

    for _ in range(MAX_CLIENT_ATTEMPTS):
        current = _current()
        if current is None:
            return True, "游戏客户端已关闭"
        win = current
        tabs = _logged_tab_ids(win)
        if not tabs:
            return True, "已退出到登录界面"
        _emit(progress, "正在打开系统菜单并退出游戏…")
        ok, info = _open_and_click_exit(win)
        _log(info, "SYS" if ok else "WARN")
        if not ok:
            return False, info
        before = tuple(tabs)
        deadline = time.time() + CLIENT_CLOSE_WAIT
        while time.time() < deadline:
            time.sleep(0.4)
            current = _current()
            if current is None:
                return True, "游戏客户端已关闭"
            if tuple(_logged_tab_ids(current)) != before:
                break
    if _current() is None:
        return True, "游戏客户端已关闭"
    return False, "已点击退出游戏，但客户端仍未关闭"


# ---- 自动收尾前置：残留对话框清理 + 进程兜底（2026-12-17） ----
# 关机前置遇到带绿字选项的模态对话框时允许自动选择（刻意偏离通用
# 自清理「选项对话框不自动选择」的边界，见 docs/adr/0001）：白名单
# 安全词优先（取消/否/不了/离开/关闭/确定/好的）→ 无命中点第一个选项，
# 并记录 OCR 选项文案。
SHUTDOWN_SAFE_OPTION_WORDS = ("取消", "否", "不了", "离开", "关闭",
                              "确定", "好的")
SHUTDOWN_DIALOG_TIMEOUT = 25.0      # 总时限（多屏对话/选项逐屏处理）
SHUTDOWN_DIALOG_POLL = 0.5          # 无残留时的复查间隔
SHUTDOWN_DIALOG_ACTION_WAIT = 0.3   # 处理动作后的复查间隔
SHUTDOWN_DIALOG_QUIET_STREAK = 2    # 连续干净帧确认数


def pick_shutdown_option(options):
    """关机前置选项选择：白名单安全词优先（按白名单顺序），否则取第一个。"""
    texts = [str(t or "") for t in (options or [])]
    if not texts:
        return -1
    for word in SHUTDOWN_SAFE_OPTION_WORDS:
        for idx, text in enumerate(texts):
            if word in text:
                return idx
    return 0


def _shutdown_option_rows(img_np, region_items):
    """从对话区 OCR 行筛出整行绿字选项行，按 (y, x) 从上到下排序。"""
    import numpy as np
    from . import dialog_common, task_tracker
    arr = np.asarray(img_np)
    l, t, r, b = dialog_common.DIALOG_BOX_REGION
    rows = []
    for txt, rect, score in region_items or []:
        if score < 0.55 or rect[0] < task_tracker.PANEL_MAX_X:
            continue
        if rect[0] < l or rect[1] < t or rect[2] > r or rect[3] > b:
            continue
        if not dialog_common.green_option_row_present(arr,
                                                     [(txt, rect, score)]):
            continue
        rows.append((str(txt), rect))
    rows.sort(key=lambda it: (it[1][1], it[1][0]))
    return rows


def _click_shutdown_option(win, rows, img_np):
    """点击按白名单选出的选项，返回选项文案。"""
    from . import dialog_common
    texts = [t for t, _ in rows]
    idx = pick_shutdown_option(texts)
    txt, rect = rows[idx]
    cx, cy = dialog_common.green_option_center(
        img_np, rect, len(txt), len(txt))
    app_utils.human_click(win, cx, cy)
    _log(f"选项对话框 {texts} → 点击「{txt}」@({cx},{cy})")
    app_utils.move_away(win)
    return txt


def clear_shutdown_dialogs(win, progress=None, max_seconds=SHUTDOWN_DIALOG_TIMEOUT):
    """关机前置：清理会挡住退出游戏的残留对话框与场景面板。

    - 无选项剧情对话：复用 StoryDialogDismisser 点文字行推进（守卫同
      通用自清理：人物站定/模板在场/无选项行）；
    - 带绿字选项的模态对话框（标准边框或无边框像素判定）：OCR 选项行
      → 白名单安全词优先 → 无命中点第一个选项（记录选项文案）；
    - 场景面板（小地图/世界地图/物品栏）：关闭。
    连续 SHUTDOWN_DIALOG_QUIET_STREAK 帧无残留才算干净；战斗中不点击。
    返回 (是否已清理干净, 描述)。
    """
    import cv2
    import numpy as np
    from . import battle, dialog_common, task_tracker
    dismisser = dialog_common.StoryDialogDismisser()
    deadline = time.time() + max(1.0, float(max_seconds))
    quiet = 0
    actions = []
    _emit(progress, "正在清理残留对话框…")
    dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]

    def _region_items(items):
        return [it for it in items or []
                if it[2] >= 0.55 and it[1][0] >= dl and it[1][1] >= dt]

    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(SHUTDOWN_DIALOG_POLL)
            continue
        if battle.is_in_battle_frame(img):
            _log("当前处于战斗中，跳过对话框清理", "WARN")
            return False, "战斗中，跳过对话框清理"
        busy = False
        if dialog_common.dialog_frame_score(img) >= dialog_common.DIALOG_FRAME_THRESHOLD:
            # 模板命中即视为对话框在场（未推进成功不算干净，交下一轮复查）
            busy = True
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            region_items = _region_items(items)
            if dialog_common.green_option_row_present(img_np, region_items):
                rows = _shutdown_option_rows(img_np, region_items)
                if rows:
                    txt = _click_shutdown_option(win, rows, img_np)
                    actions.append(f"选项「{txt}」")
            elif dismisser.try_dismiss(win, items, img_np,
                                       prefix="退出", img=img):
                actions.append("对话框")
        elif dialog_common.green_option_row_present_px(np.asarray(img)):
            # 无标准边框的绿字选项对话框（像素判定命中后再 OCR 定位选项）
            busy = True
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            rows = _shutdown_option_rows(img_np, _region_items(items))
            if rows:
                txt = _click_shutdown_option(win, rows, img_np)
                actions.append(f"选项「{txt}」")
        if not busy:
            frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
            panel = dialog_common._clean_panel_open(frame)
            if panel:
                busy = True
                dialog_common.close_scene_panels(win, "退出", quiet=True)
                actions.append(panel)
        if busy:
            quiet = 0
            time.sleep(SHUTDOWN_DIALOG_ACTION_WAIT)
            continue
        quiet += 1
        if quiet >= SHUTDOWN_DIALOG_QUIET_STREAK:
            if actions:
                return True, "已清理：" + "、".join(dict.fromkeys(actions))
            return True, "无残留界面"
        time.sleep(SHUTDOWN_DIALOG_POLL)
    return False, "对话框清理超时"


def kill_game_clients(windows=None):
    """强制结束游戏客户端进程（按主窗口 PID 去重），返回尝试结束的进程数。

    windows=None 结束全部主窗口客户端；传入窗口列表用于只结束指定窗口
    （自动收尾「退出游戏」只处理当前绑定窗口）。
    """
    pids = set()
    if windows is None:
        try:
            wins = list(game.list_main_windows())
        except Exception:
            wins = []
    else:
        wins = list(windows)
    for w in wins:
        try:
            pid = int(w.pid)
        except Exception:
            pid = 0
        if pid and pid not in pids:
            pids.add(pid)
            try:
                w.kill()
                _log(f"已强制结束游戏进程 PID={pid}", "WARN")
            except Exception as e:
                _log(f"强制结束游戏进程失败 PID={pid}: {e}", "WARN")
    return len(pids)
