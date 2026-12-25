"""领取/走位共享流程。

收敛逐行同构或仅配置不同的部分：任务状态判定、领取选项查找/点击、
领取点地图门控、校验等待与探针、地图感知导航/重走领取点、入口点击
重试骨架（2026-12-22 从修罗下沉）、follow 收尾参数封装。入口门控
（`_wait_claim_entry`）、走位到达模型（`_walk_to_claim_spot`）与
`_claim_task` 的任务专属分支仍留在 tasks/。
"""
import random
import time

import cv2
import numpy as np

from ..core import app_utils
from ..core.app_utils import (human_click, human_move, log, move_away,
                              norm_text, precise_click)
from ..device import map as game_map
from ..device import map_nav
from ..device import task_tracker
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD,
                                    abort_if_kicked,
                                    dialog_frame_score,
                                    green_option_center,
                                    _option_target_center)
from .follow import follow_task

_UNSET = object()

# 领取校验轮询间隔：五倍/修罗统一 0.8s（2026-11-13 用户指定；原五倍 1.0）。
# 0.8s 下 OCR 占空比 ~50%、CPU 占用低，检测粒度由任务块 2x 放大重识别补偿。
CLAIM_VERIFY_POLL_INTERVAL = 0.8


def task_state(win, title, fallbacks):
    """一次截帧判定续跑状态：追踪面板是否有目标任务。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if is_in_battle_frame(img):
        return False
    if not task_tracker.panel_visible(img=img):
        return False
    items, img_np = task_tracker.ocr_track(img)
    return task_tracker.has_task_in(items, img_np, title, fallbacks)


def probe_task_block(win, title, fallbacks, region_fn):
    """小区域探针：新截帧 + 任务块 OCR，返回 (是否渲染, 探针耗时)。

    追踪面板标题条模板缺席（无快捷寻路次数的账号/面板被关）时直接
    返回未命中：面板不存在，任务不可能渲染，免任务块 OCR（实测
    ~0.24s + 截帧，领取校验每轮白付；2026-11-25 手动寻路日志）。
    """
    t0 = time.time()
    img = win.capture(force_activate=False)
    if img is None:
        return False, time.time() - t0
    img_np = np.asarray(img)
    if task_tracker.track_content_region(img_np) is None:
        return False, time.time() - t0
    items, _ = game_map.ocr_region(img, region_fn(img_np))
    hit = task_tracker.has_task_in(items, img_np, title, fallbacks)
    return hit, time.time() - t0


def claim_verify_wait(win, pre_sig, t_opt, polls, *, prefix, interval,
                      probe_fn):
    """校验轮询等待：探针命中即跳过等待，未命中补足 interval。"""
    app_utils.raise_if_aborted()  # 顶号等会话中止：领取阶段也及时退出
    if pre_sig is not None:
        time.sleep(interval)
        return
    t0 = time.time()
    hit, probe_dt = probe_fn(win)
    log(f"{prefix}[领取计时] 任务块探针"
        f"{'命中（立即校验）' if hit else '未命中'}"
        f" @选项点击后 {time.time() - t_opt:.2f}s"
        f"（第 {polls} 轮校验后，探针耗时 {probe_dt:.2f}s）", "INFO")
    if hit:
        return
    time.sleep(max(0.0, interval - (time.time() - t0)))


# 领取确认后成功对话链关闭参数（2026-12-22 从修罗「阻止对话」模式下沉：
# 领取校验循环确认任务进追踪即返回，对话链交 dismiss_claim_dialogs）。
CLAIM_DIALOG_DISMISS_WAIT = 2.0      # 成功提示出现等待窗口（秒，同修罗）
CLAIM_DIALOG_DISMISS_COOLDOWN = 0.6  # 逐页点击最小间隔（秒；点击后先等翻页/关闭落定）
CLAIM_DIALOG_DISMISS_MAX_CLICKS = 4  # 单次确认最多点屏次数


def dismiss_claim_dialogs(win, dialog_present_fn, dismiss_fn,
                          items=None, img_np=None, *,
                          on_seen=None,
                          timeout=CLAIM_DIALOG_DISMISS_WAIT,
                          cooldown=CLAIM_DIALOG_DISMISS_COOLDOWN,
                          max_clicks=CLAIM_DIALOG_DISMISS_MAX_CLICKS):
    """确认领取后逐页点屏关闭领取成功对话链（对齐修罗确认帧复用）。

    2026-12-22：领取校验循环确认任务进追踪即返回；成功对话链在此关闭
    （旧实现留在校验循环内等对话逐页关完 + 每轮强制对话区 OCR，领取
    阶段 5~6s vs 修罗 1.5~3s）。
    - 确认帧 OCR 已命中 dialog_present_fn → 同帧回调 on_seen 并点屏一次
      （零额外截图/OCR，同修罗确认帧复用 ~0.2s）；
    - 未命中时用对话框模板门（~9ms）短轮询等待成功提示出现（选项点击
      后约 1~2s 渲染），模板命中才做对话区 OCR；
    - 点击后继续模板门轮询：模板消失即算关完返回；若对话仍在（多页链
      如鬼王「这就去」收尾页 / 点击被弹出动画吞掉），冷却 cooldown 后
      模板仍命中才再 OCR 判断并重点，最多 max_clicks 次（模板未命中
      不 OCR，冷却期内不 OCR 防关闭动画期间连点落到世界）。
    dialog_present_fn(items) -> bool；dismiss_fn(win, items, img_np) -> bool；
    on_seen(items) 首次命中成功提示时回调（解析/日志，可 None）。
    返回是否处理过成功对话链（至少命中一次）。
    """
    deadline = time.time() + timeout
    dismiss_at = 0.0
    clicks = 0
    seen = False
    first = True
    cur_items = list(items or [])
    cur_img_np = img_np
    while True:
        if first:
            first = False
            if cur_img_np is not None and dialog_present_fn(cur_items):
                seen = True
                if on_seen is not None:
                    on_seen(cur_items)
                if clicks < max_clicks and dismiss_fn(
                        win, cur_items, cur_img_np):
                    dismiss_at = time.time()
                    clicks += 1
                    deadline = max(deadline, dismiss_at + 1.5)
        else:
            if time.time() >= deadline:
                return seen
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.2)
                continue
            if is_in_battle_frame(img):
                return seen
            if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
                if seen:
                    return True  # 对话已消失（含多页链最后一页）
            elif not seen or time.time() - dismiss_at >= cooldown:
                cur_items, cur_img_np = game_map.ocr_region(
                    img, task_tracker.DIALOG_REGION)
                if dialog_present_fn(cur_items):
                    if not seen:
                        seen = True
                        if on_seen is not None:
                            on_seen(cur_items)
                    if clicks < max_clicks and dismiss_fn(
                            win, cur_items, cur_img_np):
                        dismiss_at = time.time()
                        clicks += 1
                        deadline = max(deadline, dismiss_at + 1.5)
                elif seen:
                    return True  # 对话仍在但已非成功提示页：交 follow 处理
        if time.time() >= deadline:
            return seen
        time.sleep(0.15)


# 领取选项单行 OCR 框的最大高度（可缓存性判定）：单行选项框实测
# 19~23px（2026-11-22 修罗领取对话框真帧：闲来无事，要我帮忙吗 /
# 我想取消任务 / 我想了解更多细节 / 离开 四行框高 19~21px）；OCR 把
# 上下两个选项框合并成一行时框高 ≥38px。合并框的选项中心只能按字符
# 比例估算，可能落到相邻选项行上——不能写进高性能坐标缓存（2026-11-22
# 实机：缓存被写成「我想取消任务」行上的点 (520,461)，领取点成取消）。
CLAIM_OPTION_MAX_ROW_H = 30


def find_claim_option(items, img_np, needles):
    """查找领取对话框绿色选项，返回 (cx, cy, txt, 是否兜底, 是否可缓存) 或 None。

    needles 已规范化（去标点），按顺序匹配；命中最后一个视为兜底。
    可缓存（第 5 项）要求匹配框为单行选项行且不是最后一个兜底词：
    合并框与裸兜底词的选项中心都不可靠，不能写进高性能坐标缓存；
    调用方按需丢弃该标记（识别补点路径本来就不学习坐标）。
    点击中心按 needle 在整行文本中的实际位置取（绿字选项行被 OCR
    与相邻文字/相邻选项合并成一行时，按首段取中心会点偏）。
    """
    for idx, needle in enumerate(needles):
        for txt, rect, score in items:
            ntxt = norm_text(txt)
            if score >= 0.55 and needle and needle in ntxt \
                    and rect[0] >= task_tracker.PANEL_MAX_X \
                    and task_tracker.is_green_text(img_np, rect):
                cx, cy = green_option_center(
                    img_np, rect, len(needle), len(ntxt),
                    _option_target_center(ntxt, needle))
                fallback = idx == len(needles) - 1
                single_row = rect[3] - rect[1] <= CLAIM_OPTION_MAX_ROW_H
                return cx, cy, txt, fallback, single_row and not fallback
    return None


# 到达领取点后等待「自动弹出任务对话框」的短窗口（用户 2026-11-16）：
# 小地图勾选「任务」筛选时，点任务目标点走位到附近可能自动触发领取
# 对话框，此时领取入口按钮/NPC 可能被对话框遮挡——先查对话框直接点选项。
AUTO_DIALOG_GRACE = 1.5
AUTO_DIALOG_POLL = 0.5


def wait_auto_claim_dialog(win, needles, timeout=AUTO_DIALOG_GRACE,
                           interval=AUTO_DIALOG_POLL):
    """短窗口检查任务对话框是否已自动弹出；命中返回 (items, img_np)。

    2026-11-16 用户提示：修罗/五倍走小地图点任务目标点时，若小地图底部
    「任务」筛选已勾选，到达目标点后游戏可能自动弹出领取对话框。命中
    绿色选项时直接复用该帧点选项，跳过领取入口（按钮/NPC）点击——入口
    可能已被对话框遮挡或已无必要。未命中返回 None，调用方按原入口流程
    继续；timeout=0 时只查一帧（点入口前/入口未出现时的即时判定）。
    """
    deadline = time.time() + timeout
    while True:
        app_utils.raise_if_aborted()  # 顶号等会话中止：等待弹窗阶段及时退出
        img = win.capture(force_activate=False)
        if img is not None:
            # 对话框模板门控（~9ms）：无标准对话框边框直接跳过对话区
            # OCR（空场景 OCR ~150-600ms，用户 2026-11-16 要求加门控）。
            # 标准对话框（领取等）模板分实测 ≥0.98；未命中不解锁 OCR。
            if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                items, img_np = game_map.ocr_region(
                    img, task_tracker.DIALOG_REGION)
                if abort_if_kicked(items):
                    app_utils.raise_if_aborted()  # 顶号：主任务线程直接中止
                if find_claim_option(items, img_np, needles) is not None:
                    return items, img_np
        if time.time() >= deadline:
            return None
        time.sleep(interval)


def click_claim_option(win, items, img_np, *, needles, prefix,
                       cache_key=None, learn=True):
    """点击领取选项；成功后刷新高性能模式缓存（cache_key 为 None 不缓存）。

    learn=False：调用点所在帧可能处于「选项已点过、对话框过渡渲染」
    状态（如缓存点击后的识别补点），此时选项的绿字/框位不可靠，只点
    不学——防止把相邻选项（修罗「我想取消任务」）的坐标写进领取缓存
    （2026-11-22 实机）。可缓存性另由 find_claim_option 的单行框/非
    兜底词标记把关。
    """
    found = find_claim_option(items, img_np, needles)
    if found is None:
        return False
    cx, cy, txt, fallback, cacheable = found
    human_click(win, cx, cy)
    if cache_key is not None and learn and cacheable:
        app_utils.fixed_pos_set(cache_key, win, cx, cy)
    suffix = "（兜底匹配）" if fallback else ""
    log(f"{prefix} 已点击绿色选项「{txt}」{suffix}", "SYS")
    move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
    return True


def in_claim_map(pos, map_name):
    """位置是否在领取地图（领取入口模板跨图误命中门控）。"""
    return pos is not None and pos[0].strip() == map_name


def close_claim_map_before_arrival(win, *, map_name, prefix, option_needles,
                                   filter_state_fn=None,
                                   on_map_kept_open=None):
    """点完小地图目标点后关地图（高性能 Alt+1；关不掉回退标准关图）。

    返回 True 表示任务对话框已自动弹出（模态）而保留地图——调用方按
    到达处理，选项点掉后需补关地图；False 表示地图已关闭/未点击（等
    传送自关）。filter_state_fn() 返回小地图「任务」筛选状态
    （True/False/None），仅非 False 时才检查自动弹出的领取对话框
    （未勾选任务筛选不会自动弹框）；on_map_kept_open() 在保留地图时回调。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    from_map = claim_open_from_map()
    hp = app_utils.high_perf_on()
    cross = bool(from_map and from_map != map_name)
    if not hp and cross:
        pos = game_map.read_map_position(win, img=img)
        if pos is None or pos[0].strip() != from_map:
            log(f"{prefix} 关图前位置已变/读取失败（传送开始？），"
                "不点击等地图自关", "INFO")
            return False
    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    pt = game_map.match_frame_np(
        bgr, game_map.MINI_MAP_OPEN_ICON,
        region=game_map.MINI_MAP_REGION, fallback=False)
    if pt is not None:
        if hp:
            sent, _ = app_utils.press_alt_hotkey(
                win, "1", "关闭小地图", prefix="[地图] ")
            if not sent:
                human_click(win, pt[0], pt[1])
        else:
            human_click(win, pt[0], pt[1])
        time.sleep(0.5)
        if game_map.is_mini_map_open(win):
            filter_on = filter_state_fn() if filter_state_fn else None
            if filter_on is not False:
                auto = wait_auto_claim_dialog(
                    win, option_needles, timeout=0.0)
                if auto is not None:
                    if on_map_kept_open is not None:
                        on_map_kept_open()
                    log(f"{prefix} 任务对话框已自动弹出（模态），保留地图",
                        "SYS")
                    return True
            game_map.close_maps(win)
            return False
    world_kwargs = {"quiet": True}
    if not hp and cross:
        world_kwargs["guard_map"] = from_map
    game_map.close_world_map(win, **world_kwargs)
    return False


def near_claim_spot(pos, map_name, spot, tolerance):
    """位置是否在领取点附近；spot 未标定时一律 False。"""
    if spot is None:
        return False
    return game_map.is_at_position(
        pos, map_name, spot[0], spot[1], tolerance)


def _read_minimap_task_filter(win, prefix, on_filter_state):
    """读取小地图「任务」筛选状态并回调/记录（开图后、点击前调用）。

    用户 2026-11-16：仅勾选时小地图走位到达可能自动弹领取对话框；
    未勾选则不做自动对话框检查。模板匹配勾选框（跨场景通用，~10ms），
    调用时地图窗口仍打开。
    """
    state = game_map.minimap_task_filter_state(win)
    if on_filter_state is not None:
        on_filter_state(state)
    if state is True:
        log(f"{prefix} 小地图「任务」筛选已勾选"
            f"（到达可能自动弹领取对话框）", "INFO")
    elif state is False:
        log(f"{prefix} 小地图「任务」筛选未勾选"
            f"（跳过自动对话框检查）", "INFO")
    else:
        log(f"{prefix} 小地图「任务」筛选状态未知（仍做门控检查）",
            "INFO")


# 最近一次 open_claim_map 的起始地图名（关图守卫用，未知 None）
_OPEN_CLAIM_FROM_MAP = None


def claim_open_from_map():
    """最近一次 open_claim_map 调用时的起始地图名（未知返回 None）。

    非高性能模式点击关闭地图前的同帧位置守卫用：HUD 位置必须仍在这个
    起始地图（跨地图传送开始/加载中位置读不出或已换图 → 不能点击，
    否则点击落到游戏世界：右键=走到该点并取消自动寻路）。
    """
    return _OPEN_CLAIM_FROM_MAP


def open_claim_map(win, pos=None, *, map_name, map_pos, prefix,
                   on_filter_state=None, click_fn=None, map_coord=None):
    """地图感知导航到领取地图的小地图领取点（世界地图/小地图自动选择）。

    位置读为 map_name → 直接打开小地图；其他地图或位置不可读 → 世界
    地图点击地图标签（map.WORLD_MAP_LABELS 按地图名解析，调用方不再
    传图标）。随后点击小地图领取点坐标寻路。

    pos：调用方刚读到的位置（同帧复用，省一次位置 OCR；战斗判定仍需
    本函数截一帧）；None 时自行截帧读取。

    on_filter_state：读取小地图「任务」筛选状态后回调 True/False/None
    （五倍/修罗据此决定到达时是否检查自动弹出的领取对话框）；不传则
    不读取（种族比武无自动对话框路径）。

    click_fn：小地图点击实现（如种族比武的坐标夹取）；None 时直接按
    map_pos 绝对坐标点击。

    map_coord：领取点地图坐标 (x, y)——给出时走 map_nav 坐标点击（开图
    标定后按坐标换算像素，与固定像素同点位）；未给定时走固定像素逻辑。
    坐标点击走 trusted 直点（2026-11-25）：有标定免采样瞄准直接点，
    但点击前做一次悬停校验防标定过期（2026-11-28 小地图面板可拖动/
    缩放；校验不通过回退完整采样），悬停不可用（窗口非前台）免校验
    直点；无标定/越界/采样失败时回退固定像素点击（map_pos/click_fn），
    不再卡住重走领取点。
    """
    global _OPEN_CLAIM_FROM_MAP
    _OPEN_CLAIM_FROM_MAP = None
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    if is_in_battle_frame(img):
        return False, "战斗中，跳过地图导航"
    if map_coord is not None:
        # 坐标化寻路（2026-11-21 起统一路径，2026-11-30 固化）：同点位
        # 坐标换算点击像素，点击行为与固定像素一致；「任务」筛选状态在
        # 地图打开后、点击前读取
        # （与原流程时机一致，供到达时判断是否检查自动对话框）。
        # trusted（2026-11-25）：领取点是固定坐标、到达判据容差大（±5/±15
        # 与领取按钮模板），有标定免采样瞄准直接点——悬停浮层在窗口非
        # 前台可能整体不渲染，旧路径每次白耗 36s 且整轮卡死（2026-11-25
        # 实机 32 次空转 20 分钟）。点击前单次悬停校验封顶 ~1.05s
        # （2026-11-28 加回，防面板几何漂移点偏；浮层不可用即放行）。
        _OPEN_CLAIM_FROM_MAP = (pos[0].strip() if pos is not None else None)
        ok, info, _pt = map_nav.start_navigation(
            win, map_name, map_coord[0], map_coord[1],
            log_fn=lambda m: log(f"{prefix}{m}", "INFO"),
            on_map_open=lambda: _read_minimap_task_filter(
                win, prefix, on_filter_state),
            trusted=True)
        if ok:
            log(f"{prefix} 已按坐标 {map_coord} 点击{map_name}地图点，"
                f"自动寻路中", "SYS")
            return True, f"已点击{map_name}地图点坐标 {map_coord}"
        # 直点失败（无标定/换算越界）：回退固定像素点击——固定像素是
        # 该地图窗口的生产标定值，差一点不影响领取点到达判据；也保证
        # 悬停不可用时仍能重走领取点（不跑悬停采样、不空转）
        log(f"{prefix} 坐标直点失败（{info}），回退固定像素点击领取点",
            "WARN")
        img = win.capture(force_activate=False)
        if img is None:
            return False, "截图失败"
        if is_in_battle_frame(img):
            return False, "战斗中，跳过地图导航"
        pos = None  # 失败路径期间地图开合过：位置重新读，不信旧帧
    if pos is None:
        pos = game_map.read_map_position(win, img=img)
    _OPEN_CLAIM_FROM_MAP = pos[0].strip() if pos is not None else None
    if pos is not None and pos[0].strip() == map_name:
        ok, info = game_map.open_mini_map(win)
        if not ok:
            return False, info
    else:
        if pos is not None:
            log(f"{prefix} 不在{map_name}"
                f"（{pos[0].strip()}[{pos[1]},{pos[2]}]），"
                f"经世界地图前往{map_name}", "SYS")
        ok, info = game_map.open_mini_map_by_name(win, map_name)
        if not ok:
            return False, info
    # 任务筛选取消勾选（用户 2026-11-21）：仅名望需要勾选任务筛选点黄色
    # 任务名；领取点点击是普通地形点，勾选时黄色任务名可能与点击点重叠
    # 触发自动寻路/误开对话框。失败不阻断（仅少数场景筛选行未渲染）。
    game_map.uncheck_minimap_task_filter(win)
    if on_filter_state is not None:
        _read_minimap_task_filter(win, prefix, on_filter_state)
    # 小地图窗口位置固定（用户 2026-11-16 规则：即使被拖走，下次打开也
    # 会恢复到默认位置）→ 直接点绝对坐标，不做锚点相对换算（关闭按钮
    # 所在面板宽度随状态变化，锚点不是稳定的内容参照，实机 19:04 实测
    # 锚点从 (1030,217) 漂到 (1011,229)，相对点击会整体偏移）。
    if click_fn is not None:
        # 自定义点击实现自行负责点击日志（如种族比武坐标夹取会打印实际
        # 点击点）；共享层不再重复打印未夹取的原始坐标，避免两份真相。
        click_fn(win)
    else:
        human_click(win, map_pos[0], map_pos[1])
        log(f"{prefix} 已点击{map_name}小地图领取点位置 {map_pos}", "SYS")
    return True, f"已点击{map_name}小地图领取点位置"


# 重走领取点：点击后等待自动寻路启动，再按 2s 轮询等待到达信号。
RELOCATE_START_WAIT = 1.0
RELOCATE_POLL_INTERVAL = 2.0


# ---- 到达等待「寻路被取消」恢复（2026-12-15 修罗战败轮回司→灵兽村教训）----
# 战斗失败后跨图自动寻路（轮回司→灵兽村）在传送/关图竞态下可能被取消，
# 人物停在途经地图不动；旧实现只轮询等到达直到 90s 超时（实测停在长寿村
# (16,38) 干等 70s，用户手动点寻路才脱困）。位置读数连续 STUCK 秒不变
# （调用方只在非战斗、无对话框、未到达时喂入）→ 判定寻路被取消，从当前
# 位置重新开图寻路（最多 STUCK_RETRIES 次）。
ARRIVE_STUCK_SECONDS = 8.0
ARRIVE_STUCK_RETRIES = 2


class ArrivalStuckWatch:
    """到达等待期的「寻路被取消」检测：位置连续不变达到阈值即触发重寻路。

    feed(pos, now) 返回 True 表示应重新寻路（已计一次重试）；pos 为 None
    （加载/不可读）、pos 变化或调用方 reset() 都重新计时。
    """

    def __init__(self, stationary_sec=ARRIVE_STUCK_SECONDS,
                 max_retries=ARRIVE_STUCK_RETRIES):
        self.stationary_sec = stationary_sec
        self.max_retries = max_retries
        self._pos = None
        self._since = 0.0
        self.retries = 0

    def reset(self):
        """重置计时（到达/战斗/对话框/重新寻路后调用）。"""
        self._pos = None
        self._since = 0.0

    def feed(self, pos, now):
        """喂入一次同帧位置读数；返回 True = 判定寻路被取消、应重新寻路。"""
        if pos is None:
            self.reset()
            return False
        if pos != self._pos:
            self._pos = pos
            self._since = now
            return False
        if self.retries >= self.max_retries:
            return False
        if now - self._since >= self.stationary_sec:
            self.retries += 1
            self.reset()
            return True
        return False


def relocate_to_claim_spot(win, *, prefix, map_name, open_map_fn, close_map_fn,
                           arrival_fn, timeout):
    """小地图点击领取点坐标重新寻路（领取校验兜底）。

    共享循环骨架：战斗中跳过 → 地图感知导航 → 关地图（close_map_fn
    返回 True 表示领取对话框已自动弹出、地图被模态保留，直接按到达
    处理）→ 轮询等待到达。到达判据由任务注入：
    arrival_fn(win, img, frame, pos) -> 描述或 None，命中即按到达返回。

    每轮询只截一帧：img 为 PIL 帧（对话框判定用）、frame 为 BGR 帧
    （模板匹配用）、pos 为同帧地图位置（OCR 同帧复用）。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过重走"
    ok, info = open_map_fn(win)
    if not ok:
        return False, info
    log(f"{prefix} 已点击{map_name}小地图领取点位置，"
        f"重新寻路（领取校验兜底）", "SYS")
    time.sleep(RELOCATE_START_WAIT)
    # 模态领取对话框会拦住关地图点击，命中则保留地图直接按到达处理
    # （选项点掉后由任务侧 _claim_task 补关）。
    if close_map_fn(win):
        return True, "已重走到领取点附近（领取对话框已自动弹出）"
    deadline = time.time() + timeout
    polls = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(RELOCATE_POLL_INTERVAL)
            continue
        if is_in_battle_frame(img):
            time.sleep(RELOCATE_POLL_INTERVAL)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pos = game_map.read_map_position(win, img=img)  # 同帧复用
        desc = arrival_fn(win, img, frame, pos)
        if desc:
            return True, desc
        polls += 1
        if polls % 5 == 0:
            log(f"{prefix} 重走领取点中... 当前位置: {pos or '识别失败'}",
                "INFO")
        time.sleep(RELOCATE_POLL_INTERVAL)
    return False, "重走领取点超时"


# ---- 领取入口点击重试骨架（2026-12-22 从修罗下沉，抓鬼接入前抽取）----
# 共享流程：查自动对话框 → 等入口 → 点击入口 → 等对话框 → 首次失败
# 小地图重定位后再试一次。轮询顺序/兜底次数/时序默认值原样搬运自修罗
# （实测校准资产，不得「顺手调」）；入口等待、重定位、到达判据、阻断
# 提示处理由任务注入。
ENTRY_FIRST_WAIT = 4.5
CLAIM_BUTTON_TIMEOUT = 20
CLAIM_DIALOG_APPEAR_TIMEOUT = 4
CLAIM_DIALOG_TIMEOUT = 15
CLAIM_DIALOG_FIXED_WAIT = (0.8, 1.2)
CLAIM_ARRIVE_TIMEOUT = 90
ENTRY_RELOCATE_SETTLE = 1.0   # 小地图重定位点击后启动等待（秒）
ENTRY_RELOCATE_POLL = 2.0     # 重定位到达轮询间隔（秒）


def click_entry_ensuring_dialog(
        win, *, log_tag, option_needles, option_cache_key="claim_option",
        action="领取", hover_before_click=False, allow_auto_dialog=False,
        wait_entry_fn, relocate_fn, open_map_fn, reloc_arrived_fn,
        dialog_guard_fn=None, map_name="",
        entry_missing_msg="到达后未出现任务入口",
        entry_missing_after_relocate_msg="到达后未出现任务入口（重走领取点后仍无）",
        dialog_missing_msg="点击领取入口后对话框始终未出现（小地图重定位后仍无）",
        entry_first_wait=ENTRY_FIRST_WAIT,
        button_timeout=CLAIM_BUTTON_TIMEOUT,
        dialog_appear_timeout=CLAIM_DIALOG_APPEAR_TIMEOUT,
        dialog_timeout=CLAIM_DIALOG_TIMEOUT,
        dialog_fixed_wait=CLAIM_DIALOG_FIXED_WAIT,
        relocate_arrive_timeout=CLAIM_ARRIVE_TIMEOUT):
    """点击领取入口（按钮或 NPC 模板）并确保对话框出现。

    未出现判定坐标不对：打开小地图点击领取点坐标重定位后重试一次
    （用户确认的兜底路径）。

    wait_entry_fn(win, timeout, allow_auto_dialog=, auto_dialog_needles=)
        -> (pt, 来源)：任务专属入口等待（如修罗 `_wait_claim_entry`）。
    relocate_fn(win) -> (ok, info)：入口始终未出现时重走领取点。
    open_map_fn(win) -> (ok, info)：点击后对话框未出现时打开领取地图
        小地图重定位。
    reloc_arrived_fn(img, pos) -> bool：重定位后到达判据（每轮询一帧：
        img 为 PIL 帧、pos 为同帧地图位置）。
    dialog_guard_fn(win, items, img_np) -> 失败描述或 None：等待对话框
        期间的阻断提示处理（如修罗队伍数量不足警告）；返回描述即终止
        并作为失败原因返回。
    hover_before_click：点击前先移动鼠标定位入口（无延时，验证时序与
        真实流程一致）。
    option_needles / option_cache_key / action：对话框选项匹配串、高性
        能缓存键与动作名（领取默认；取消任务传取消选项/键/动作名）。
    allow_auto_dialog：允许在入口等待期间/等待前后检测「小地图走位
        到达自动弹出」的任务对话框（仅小地图走位到达置 True；第 2 次
        尝试必经小地图重定位走位，无论本参数都允许检测）。
    返回 (是否成功, 描述, 来源, 坐标, 对话框帧)；成功时对话框已打开
    （选项可见），对话框帧 (items, img_np) 供调用方同帧点选项——
    免重截+重 OCR（每轮省 ~0.5s）。
    """
    dialog_seen = False
    appear_timeout = dialog_appear_timeout
    src2 = pt2 = None
    seen_frame = None
    for attempt in (1, 2):
        # 入口等待前先查自动弹出的任务对话框（允许时）：命中则直接返回
        # 该帧处理选项（第 2 次尝试必经小地图重走，自动对话框可能在
        # 重走到达时弹出，不能先空等 20s 入口——用户 2026-11-16）
        if allow_auto_dialog or attempt == 2:
            auto = wait_auto_claim_dialog(win, option_needles, timeout=0.0)
            if auto is not None:
                log(f"{log_tag} 任务对话框已自动弹出，跳过入口等待"
                    f"直接处理选项", "SYS")
                return True, "任务对话框已自动弹出", "自动对话框", None, auto
        # 入口坐标直接用等待循环最近一帧的匹配结果点击：等待刚命中后
        # 再补一次识别（旧双检）会因标记动画/镜头未稳出现「出现后又
        # 消失」假失败（实测到达秒级报错未点击）；点不中由对话框出现
        # 判定兜底（小地图重定位重试）
        wait_timeout = entry_first_wait if attempt == 1 else button_timeout
        # 等待期间同样检测自动弹出的任务对话框（模态会遮挡入口，
        # 2026-11-16 五倍实机 18:32 空等 8s 教训）：一出现即返回补查
        pt2, src2 = wait_entry_fn(
            win, wait_timeout,
            allow_auto_dialog=allow_auto_dialog or attempt == 2,
            auto_dialog_needles=option_needles)
        if pt2 is None:
            # 自动弹出的任务对话框会遮挡/替代领取入口：先查对话框，
            # 命中直接返回该帧（仅小地图走位到达启用；用户 2026-11-16：
            # 小地图任务点走位到达可能自动弹出领取对话框），不再重走
            # 领取点。站着/返程到达不查，原重走兜底流程不变。
            if allow_auto_dialog or attempt == 2:
                auto = wait_auto_claim_dialog(win, option_needles, timeout=0.0)
                if auto is not None:
                    log(f"{log_tag} 等待入口期间任务对话框已自动弹出，"
                        f"直接处理选项", "SYS")
                    return True, "任务对话框已自动弹出", "自动对话框", None, auto
            if attempt == 1:
                # 入口未出现：小地图重走领取点（原地或短途，几秒即回）
                # 后重试一次，不再空等整轮（2026-10-12 实测第 70 轮
                # 空等 20s 失败、需人工走位才恢复——五倍同款自愈）
                log(f"{log_tag} 等待入口 {wait_timeout}s 未出现，"
                    f"小地图重走领取点后重试", "WARN")
                ok, info = relocate_fn(win)
                if not ok:
                    log(f"{log_tag} {info}", "WARN")
                    return False, entry_missing_msg, None, None, None
                continue
            return False, entry_missing_after_relocate_msg, None, None, None
        # 点击入口前再查一次自动弹出的任务对话框（到达后延迟弹出；
        # 仅小地图走位到达/重定位后的第 2 次尝试启用）：命中则不点
        # 入口，直接返回该帧处理选项
        if allow_auto_dialog or attempt == 2:
            auto = wait_auto_claim_dialog(win, option_needles, timeout=0.0)
            if auto is not None:
                log(f"{log_tag} 任务对话框已自动弹出，跳过入口点击"
                    f"直接处理选项", "SYS")
                return True, "任务对话框已自动弹出", "自动对话框", None, auto
        if hover_before_click:
            human_move(win.rect.left + pt2[0], win.rect.top + pt2[1])
            log(f"{log_tag} 已移动鼠标到{src2} ({pt2[0]}, {pt2[1]})，"
                f"已定位到（验证时序与真实流程一致）", "SYS")
        # 瞬时点击（取消拟人化移动）：走动中镜头随人物移动，拟人化
        # 移动期间点击位置已过期（实测 2026-10-21 偶现点击无效）
        precise_click(win, pt2[0], pt2[1], move_duration=0)
        log(f"{log_tag} 已点击{src2}（{action}）", "SYS")
        # 高性能：选项坐标已缓存 → 固定等待渲染后由调用方
        # 直接按缓存坐标点选项（点不中由后续校验循环识别补点兜底，
        # 无 seen 帧返回）
        if app_utils.high_perf_on() \
                and app_utils.fixed_pos_get(option_cache_key, win) is not None:
            time.sleep(random.uniform(*dialog_fixed_wait))
            dialog_seen = True
            break
        # 等待对话框出现：轮询选项（正常 ~1.5s 即出）；首次尝试短窗口，
        # 重定位后的第二次尝试用完整窗口
        deadline = time.time() + appear_timeout
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.3)
                continue
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if dialog_guard_fn is not None:
                guard_msg = dialog_guard_fn(win, items, img_np)
                if guard_msg:
                    return False, guard_msg, None, None, None
            if find_claim_option(items, img_np, option_needles) is not None:
                dialog_seen = True
                seen_frame = (items, img_np)
                break
            time.sleep(0.3)
        if dialog_seen:
            break
        if attempt == 1:
            # 对话框未出现：坐标不对 → 地图感知重定位（在领取地图直接
            # 小地图；不在则先经世界地图——按钮模板跨图误命中时人可能
            # 在别的图）
            log(f"{log_tag} 点击后未出现对话框（坐标不对），"
                f"打开小地图重定位", "WARN")
            ok, info = open_map_fn(win)
            if not ok:
                return False, info, None, None, None
            log(f"{log_tag} 已点击{map_name}小地图领取点位置，重新寻路中",
                "SYS")
            time.sleep(ENTRY_RELOCATE_SETTLE)
            game_map.close_maps(win)
            # 等待重定位到达（只认入口模板——模板才代表进入可点击范围，
            # 远距离也会命中的 NPC 模板不能作到达判据）。判据须地图名
            # 门控（跨图误命中），由任务注入 reloc_arrived_fn
            deadline = time.time() + relocate_arrive_timeout
            while time.time() < deadline:
                img = win.capture(force_activate=False)
                if img is None:
                    time.sleep(ENTRY_RELOCATE_POLL)
                    continue
                if is_in_battle_frame(img):
                    time.sleep(ENTRY_RELOCATE_POLL)
                    continue
                pos = game_map.read_map_position(win, img=img)
                if reloc_arrived_fn(img, pos):
                    break
                time.sleep(ENTRY_RELOCATE_POLL)
            appear_timeout = dialog_timeout
    if not dialog_seen:
        return False, dialog_missing_msg, src2, pt2, None
    return True, f"已点击{src2}", src2, pt2, seen_frame


def follow_to_done(win, first_items=None, *, title, prefix,
                   extra_dialog_handler, fallback_keywords,
                   skip_texts=_UNSET, story_known_texts=_UNSET,
                   pre_click_handler=_UNSET, post_track_handler=_UNSET,
                   signature_key=_UNSET, signature_ratio=_UNSET,
                   task_gone_polls=_UNSET, battle_extras_tpl_gate=True,
                   recovery=None, recovery_window=30.0,
                   battle_end_handler=_UNSET, walk_track_skip=False,
                   stall_veto_handler=_UNSET):
    """寻路 + 对话开打 + 战斗：跟踪任务直到本轮完成。

    可选 recovery(win) -> (ok, info)：仅在首次跟踪（first_items 非空）、
    失败原因为「任务内容中未找到绿色文案」且仍在 recovery_window 内时
    调用一次，用于修罗的领取点补偿重试。
    signature_key / signature_ratio：透传 follow_task 的任务文本签名
    回调与相似阈值（多杀轮次/文案相近的进度变化用，如抓鬼 7 杀一轮
    每杀更新目标；默认不传，保持标题+首行签名与 0.8 阈值）。
    battle_end_handler：透传 follow_task 的战斗结束回调（修罗战斗失败
    判定用），默认不传、其它任务零影响。
    walk_track_skip：透传 follow_task——行走期跳过周期追踪面板 OCR
    （修罗/五倍开启；战斗帧本就不 OCR，任务文案只在战斗结束/到达时
    变化，5s 安全帧 + 站定强制刷新兜底）。默认关，种族比武等调用方
    零影响。
    stall_veto_handler：透传 follow_task 的统一站定看门狗豁免回调
    （任务状态机正常等待阶段不补点追踪链接；默认不传）。
    """
    def _kwargs(include_first):
        kwargs = dict(prefix=prefix,
                      extra_dialog_handler=extra_dialog_handler,
                      fallback_keywords=fallback_keywords,
                      battle_extras_tpl_gate=battle_extras_tpl_gate,
                      walk_track_skip=walk_track_skip)
        if include_first:
            kwargs["first_items"] = first_items
        if skip_texts is not _UNSET:
            kwargs["skip_texts"] = skip_texts
        if story_known_texts is not _UNSET:
            kwargs["story_known_texts"] = story_known_texts
        if pre_click_handler is not _UNSET:
            kwargs["pre_click_handler"] = pre_click_handler
        if post_track_handler is not _UNSET:
            kwargs["post_track_handler"] = post_track_handler
        if signature_key is not _UNSET:
            kwargs["signature_key"] = signature_key
        if signature_ratio is not _UNSET:
            kwargs["signature_ratio"] = signature_ratio
        if task_gone_polls is not _UNSET:
            kwargs["task_gone_polls"] = task_gone_polls
        if battle_end_handler is not _UNSET:
            kwargs["battle_end_handler"] = battle_end_handler
        if stall_veto_handler is not _UNSET:
            kwargs["stall_veto_handler"] = stall_veto_handler
        return kwargs

    t0 = time.time()
    ok, info = follow_task(win, title, **_kwargs(True))
    if not ok and first_items is not None and recovery is not None \
            and "任务内容中未找到绿色文案" in info \
            and time.time() - t0 < recovery_window:
        log(f"[{prefix}] {info}，走到领取点补偿重试跟踪（一次）", "WARN")
        ok2, info2 = recovery(win)
        if not ok2:
            return False, f"{info}；走到领取点失败: {info2}"
        ok, info = follow_task(win, title, **_kwargs(False))
    return ok, info
