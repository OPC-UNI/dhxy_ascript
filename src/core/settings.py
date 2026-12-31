"""角色/全局设置访问器（从 control_window 抽出，2026-11-13）。

本模块只做持久化读写：KeyValue（全局设置）与角色设置/状态文件。
UI 布局、窗口、桥接逻辑仍留在 control_window.py；任务/设备模块只依赖
本模块，不再间接加载 GUI 栈。

迁移约定：设置键名、默认值、夹取/迁移逻辑一律保持不变；control_window
在过渡期 re-export 本模块的名字以兼容旧 import。
"""
import re
import time
import urllib.parse

from ascript.windows.system.key_value import KeyValue

from . import app_utils
from . import role_settings
from . import user_data

# ---- 任务模式（UI 多选项，角色设置持久化，记住上次选择） ----
TASK_MODES = ["五环", "客栈", "修罗", "抓鬼", "鬼王", "阿三历练", "天庭降妖",
              "五倍", "种族比武", "玄枢轶闻", "名望", "300环", "仅战斗"]
_DEFAULT_MODES = ["五环"]  # 首次默认选中五环（与原单选默认一致）
_MODES_KEY = "task_modes"           # 多选列表（新键）
_MODE_KEY_OLD = "task_mode"         # 旧单选键（自动迁移）
BATTLE_ONLY_MODE = "仅战斗"  # 特殊任务：与其它任务互斥，启动后仅运行战斗线程

# ---- 使用环境（高级设置-使用环境展示；只读信息） ----
ENV_THEME = "水墨"               # 已适配的游戏 UI 主题
ENV_ADAPT_RES = (1378, 831)      # 坐标标定的窗口分辨率（实测布局基准）
# 是否使用摄妖香（UI 开关，角色设置持久化）
_USE_SHEYAOXIANG_KEY = "use_sheyaoxiang"
# 300环给与物品选择偏好（UI 开关，角色设置持久化；2026-11-27 用户要求）：
# 给与文案含多件可选物品（「千年魂石(40点雅誉)或天书残卷一或二(3点雅誉)」）
# 时，True=高雅誉值优先（40→千年魂石），False=低雅誉值优先（3→天书残卷）。
_GIVE_HONOR_HIGH_FIRST_KEY = "give_honor_high_first"
# 调试信息悬浮显示（UI 开关，KeyValue 持久化；游戏窗口上绘制任务/配置/进度）
_DEBUG_OVERLAY_KEY = "debug_overlay"
# 「显示与调试」卡片解锁标记（发行版默认隐藏该卡片与诊断入口；在「系统页-
# 关于」连点版本号 6 次解锁。全局设置，KeyValue 持久化，不进配置方案）
_DEBUG_UI_KEY = "debug_ui_unlocked"
# UI 主题（浅色/深色，KeyValue 持久化；首次默认浅色）
_UI_THEME_KEY = "ui_theme"
UI_THEMES = ("dark", "light")
# 左侧导航栏折叠状态（全局 UI 偏好，KeyValue 持久化；不进配置方案；默认展开）
_UI_SIDEBAR_COLLAPSED_KEY = "ui_sidebar_collapsed"
# 钉在前台（主窗口置顶；全局 UI 偏好，KeyValue 持久化；不进配置方案；默认关闭）
_UI_ALWAYS_ON_TOP_KEY = "ui_always_on_top"


# 局域网统一管理开关（全局设置，KeyValue 持久化；默认关闭：不创建服务、不监听
# 端口、不广播发现、不起任何局域网线程）
_LAN_SERVICE_ENABLED_KEY = "lan_service_enabled"


def load_lan_service_enabled():
    """读取局域网服务开关（默认关闭）。"""
    return bool(KeyValue.get(_LAN_SERVICE_ENABLED_KEY, False))


def save_lan_service_enabled(enabled):
    """保存局域网服务开关（全局设置，不进配置方案）。"""
    on = _as_bool(enabled)
    _kv_save(_LAN_SERVICE_ENABLED_KEY, on)
    return {"status": "success", "enabled": on}


def load_ui_theme():
    """读取 UI 主题（首次默认浅色）。"""
    theme = KeyValue.get(_UI_THEME_KEY, "light")
    return theme if theme in UI_THEMES else "light"


def save_ui_theme(theme):
    """保存 UI 主题（浅色/深色），返回操作结果。"""
    if theme not in UI_THEMES:
        return {"status": "error", "msg": "INVALID_THEME"}
    _kv_save(_UI_THEME_KEY, theme)
    return {"status": "success"}


def load_ui_sidebar_collapsed():
    """读取侧边栏折叠状态（首次默认展开）。"""
    return bool(KeyValue.get(_UI_SIDEBAR_COLLAPSED_KEY, False))


def save_ui_sidebar_collapsed(collapsed):
    """保存侧边栏折叠状态，返回操作结果（全局 UI 偏好，不进配置方案）。"""
    _kv_save(_UI_SIDEBAR_COLLAPSED_KEY, _as_bool(collapsed))
    return {"status": "success"}


def load_ui_always_on_top():
    """读取「钉在前台」（主窗口置顶）状态（首次默认关闭）。"""
    return bool(KeyValue.get(_UI_ALWAYS_ON_TOP_KEY, False))


def save_ui_always_on_top(pinned):
    """保存「钉在前台」状态，返回操作结果（全局 UI 偏好，不进配置方案）。"""
    _kv_save(_UI_ALWAYS_ON_TOP_KEY, _as_bool(pinned))
    return {"status": "success"}


def _sanitize_modes(modes):
    """过滤非法任务模式并强制「仅战斗」互斥，保留输入顺序。

    返回顺序 = 保存/选择顺序（任务按列表顺序执行，面板拖动排序的
    顺序必须原样保留）；仅战斗与其它任务不可共存：混合列表（页面已
    禁用互斥，正常不出现，此处兜底旧数据/方案导入）按保留普通任务、
    剔除仅战斗处理。
    """
    modes = [m for m in modes if m in TASK_MODES]
    if BATTLE_ONLY_MODE in modes and len(modes) > 1:
        modes = [m for m in modes if m != BATTLE_ONLY_MODE]
    return modes


def load_selected_modes(role=None):
    """读取选中的任务模式列表（首次默认五环；旧单选键自动迁移）。

    按保存顺序返回（= 面板已选任务的拖动顺序，执行顺序与列表一致）；
    旧数据本就按 TASK_MODES 固定顺序保存，读取结果与旧版一致。
    role 指定时读取该角色（多窗口看板逐行进度用），默认当前角色。
    """
    raw = role_settings.get(_MODES_KEY, None, role=role)
    if raw is None:
        old = role_settings.get(_MODE_KEY_OLD, None, role=role)
        raw = [old] if old in TASK_MODES else list(_DEFAULT_MODES)
    if not isinstance(raw, list):
        raw = []
    return _sanitize_modes(raw)


def _kv_save(key, value):
    """全局设置写入（主题/调试/更新等）：走 app_utils.kv_save_merged，
    锁内重读→改→写，避免旧快照整文件覆写。"""
    app_utils.kv_save_merged(key, value)


def _kv_remove(key):
    """KeyValue.remove 包装：移除前重读合并（同 _kv_save 理由）。"""
    app_utils.kv_remove_merged(key)

def save_selected_modes(modes):
    """保存任务模式多选列表（过滤非法项、强制「仅战斗」互斥并保留
    传入顺序 = 面板拖动顺序，允许空列表），返回操作结果。"""
    modes = _sanitize_modes(modes)
    role_settings.set_value(_MODES_KEY, modes)
    return {"status": "success", "modes": modes}


def load_use_sheyaoxiang():
    """读取是否使用摄妖香开关（首次默认开启）。"""
    return bool(role_settings.get(_USE_SHEYAOXIANG_KEY, True))


def save_use_sheyaoxiang(on):
    """保存是否使用摄妖香开关，返回操作结果。"""
    role_settings.set_value(_USE_SHEYAOXIANG_KEY, bool(on))
    return {"status": "success"}


def load_give_honor_high_first():
    """读取 300环给与物品雅誉偏好（首次默认高雅誉值优先）。"""
    return bool(role_settings.get(_GIVE_HONOR_HIGH_FIRST_KEY, True))


def save_give_honor_high_first(on):
    """保存 300环给与物品雅誉偏好（True=高雅誉值优先），返回结果。"""
    role_settings.set_value(_GIVE_HONOR_HIGH_FIRST_KEY, bool(on))
    return {"status": "success"}


# ---- 300环打造开关（UI 开关，角色设置持久化，默认均开启；用户 2026-12-19）----
# 庭院打造：庭院聚灵台打造 300环所需物品（耗时耗灵气）
_SANBAIHUAN_COURTYARD_CRAFT_KEY = "sanbaihuan_courtyard_craft"
# 灵力打造：老君丹房周易灵力打造 300环所需物品（耗时耗灵力）
_SANBAIHUAN_LINGLI_CRAFT_KEY = "sanbaihuan_lingli_craft"
# 无法提交物品时结束任务（用户 2026-12-31 规则，默认开启）：给与环背包
# 没有任务物品且庭院打造/灵力打造均失败时，自动结束 300环任务
# （不再原地无限重试）
_SANBAIHUAN_CRAFT_FAIL_END_KEY = "sanbaihuan_craft_fail_end"


def load_sanbaihuan_courtyard_craft():
    """读取 300环庭院打造开关（首次默认开启）。"""
    return bool(role_settings.get(_SANBAIHUAN_COURTYARD_CRAFT_KEY, True))


def save_sanbaihuan_courtyard_craft(on):
    """保存 300环庭院打造开关，返回操作结果。"""
    role_settings.set_value(_SANBAIHUAN_COURTYARD_CRAFT_KEY, bool(on))
    return {"status": "success"}


def load_sanbaihuan_lingli_craft():
    """读取 300环灵力打造开关（首次默认开启）。"""
    return bool(role_settings.get(_SANBAIHUAN_LINGLI_CRAFT_KEY, True))


def save_sanbaihuan_lingli_craft(on):
    """保存 300环灵力打造开关，返回操作结果。"""
    role_settings.set_value(_SANBAIHUAN_LINGLI_CRAFT_KEY, bool(on))
    return {"status": "success"}


def load_sanbaihuan_craft_fail_end():
    """读取 300环「无法提交物品时结束任务」开关（首次默认开启）。"""
    return bool(role_settings.get(_SANBAIHUAN_CRAFT_FAIL_END_KEY, True))


def save_sanbaihuan_craft_fail_end(on):
    """保存 300环「无法提交物品时结束任务」开关，返回操作结果。"""
    role_settings.set_value(_SANBAIHUAN_CRAFT_FAIL_END_KEY, bool(on))
    return {"status": "success"}


def load_debug_overlay():
    """读取调试信息悬浮开关（首次默认关闭）。"""
    return bool(KeyValue.get(_DEBUG_OVERLAY_KEY, False))


def save_debug_overlay(on):
    """保存调试信息悬浮开关，返回操作结果。"""
    _kv_save(_DEBUG_OVERLAY_KEY, bool(on))
    return {"status": "success"}


def load_debug_ui_unlocked():
    """读取「显示与调试」卡片解锁标记（首次默认关闭）。

    发行版默认不展示该卡片（也就没有调试信息开关与诊断入口）；
    在「系统页-关于」连点版本号 6 次解锁。全局设置，不随配置方案切换。
    """
    return bool(KeyValue.get(_DEBUG_UI_KEY, False))


def save_debug_ui_unlocked(on):
    """保存「显示与调试」卡片解锁标记（全局，不进配置方案）。"""
    _kv_save(_DEBUG_UI_KEY, bool(on))
    return {"status": "success"}


# ---- 多开窗口顶号检测（UI 开关，全局设置，KeyValue 持久化，默认关闭；
#      2026-12-01 用户要求先关掉：当前实现用通用「标准对话框」模板门控 +
#      对话区 OCR 文案判定，窗口上只要挂着任意标准对话框（战斗/任务对话）
#      主进程就每 5s（KICKED_CHECK_INTERVAL）截窗+OCR 一次，白烧 CPU。
#      等专用顶号对话框模板到位后再开启。关闭时登录态只按标题账号 ID
#      判定、不做画面检测——实现见 device/game.kicked_dialog_visible；
#      任务进程内基于已有对话区 OCR 的顶号中止（abort_if_kicked）是零
#      额外开销的兜底，不受本开关影响） ----
_KICKED_DETECT_KEY = "kicked_detect"


def load_kicked_detect():
    """读取多开窗口顶号检测开关（首次默认关闭）。"""
    return bool(KeyValue.get(_KICKED_DETECT_KEY, False))


def save_kicked_detect(on):
    """保存多开窗口顶号检测开关，返回操作结果。"""
    _kv_save(_KICKED_DETECT_KEY, bool(on))
    return {"status": "success"}


# ---- 自动收尾（退出游戏 / 关机；按窗口配置，config.json，不进配置方案；一次性） ----
# 配置存 config.json 的 auto_shutdown_windows：{角色ID: 配置}（每个窗口独立
# 设置/触发/取消；"应用到所有窗口"由控制器把同一配置写到全部参与窗口）。
# 旧版单份配置键 auto_shutdown 在首次读取时迁移到当前角色名下。
# 操作 action：exit_game（停止任务并退出游戏）| shutdown（关机前置 + 关机）。
# 触发 trigger：timer（定时：今天晚于当前时间的 HH:MM，过期时刻保存直接拒绝）|
# complete（任务完成：退出游戏看目标窗口，关机看全部运行窗口）。
# 触发或显式取消后该窗口本次解除（enabled=False），需要重新启用。
# timer_at 是启用定时触发时算出的今天绝对时间戳（跨重启保留）；非定时/停用
# 清空。程序未运行期间错过的定时在启动时解除（见 app.auto_shutdown）。
# label 是保存时的窗口显示名（日志/其他窗口已启用提示用）；exit_game 启用时
# 绑定目标窗口：target_role / target_label / target_hwnd。
AUTO_SHUTDOWN_KEY = "auto_shutdown_windows"
AUTO_SHUTDOWN_LEGACY_KEY = "auto_shutdown"
AUTO_SHUTDOWN_GLOBAL_ROLE = "_global"  # 未选中任何游戏窗口时的全局回退键（仅关机）
AUTO_SHUTDOWN_ACTIONS = ("shutdown", "exit_game")
AUTO_SHUTDOWN_TRIGGERS = ("timer", "complete")
AUTO_SHUTDOWN_DEFAULT_ACTION = "shutdown"
AUTO_SHUTDOWN_DEFAULT_TRIGGER = "complete"
AUTO_SHUTDOWN_DEFAULT_TIME = "23:00"
_AUTO_SHUTDOWN_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _norm_auto_shutdown_time(text):
    """把 'H:MM' / 'HH:MM' 归一化为 'HH:MM'；非法返回 None。"""
    m = _AUTO_SHUTDOWN_TIME_RE.match(str(text or "").strip())
    if not m:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def shutdown_timestamp_today(hhmm, now=None):
    """HH:MM 对应今天的绝对时间戳（可能已过，由调用方校验）。"""
    from datetime import datetime
    now_ts = time.time() if now is None else float(now)
    now_dt = datetime.fromtimestamp(now_ts)
    hour, minute = (int(x) for x in hhmm.split(":"))
    return now_dt.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()


def _default_auto_shutdown_entry():
    return {"enabled": False, "action": AUTO_SHUTDOWN_DEFAULT_ACTION,
            "trigger": AUTO_SHUTDOWN_DEFAULT_TRIGGER,
            "time": AUTO_SHUTDOWN_DEFAULT_TIME, "timer_at": None,
            "label": "", "target_role": "", "target_label": "",
            "target_hwnd": 0}


def _norm_auto_shutdown_entry(raw, role=""):
    """归一化单个窗口的自动收尾配置。"""
    raw = raw if isinstance(raw, dict) else {}
    enabled = _as_bool(raw.get("enabled", False))
    action = raw.get("action")
    if action not in AUTO_SHUTDOWN_ACTIONS:
        action = AUTO_SHUTDOWN_DEFAULT_ACTION
    trigger = raw.get("trigger")
    if trigger == "both":  # 旧版「两者」配置兼容：有定时时刻归定时，否则任务完成
        trigger = "timer" if raw.get("timer_at") is not None else "complete"
    if trigger not in AUTO_SHUTDOWN_TRIGGERS:
        trigger = AUTO_SHUTDOWN_DEFAULT_TRIGGER
    time_str = _norm_auto_shutdown_time(raw.get("time")) or AUTO_SHUTDOWN_DEFAULT_TIME
    try:
        timer_at = float(raw.get("timer_at")) if raw.get("timer_at") is not None else None
    except (TypeError, ValueError):
        timer_at = None
    if not enabled or trigger != "timer":
        timer_at = None
    label = str(raw.get("label") or raw.get("target_label") or "")
    target_role = str(raw.get("target_role") or "")
    target_label = str(raw.get("target_label") or "")
    try:
        target_hwnd = int(raw.get("target_hwnd") or 0)
    except (TypeError, ValueError):
        target_hwnd = 0
    if not enabled or action != "exit_game":
        target_role, target_label, target_hwnd = "", "", 0
    elif not target_role and role and role != AUTO_SHUTDOWN_GLOBAL_ROLE:
        target_role = role
    return {"enabled": enabled, "action": action, "trigger": trigger,
            "time": time_str, "timer_at": timer_at, "label": label,
            "target_role": target_role, "target_label": target_label,
            "target_hwnd": target_hwnd}


def load_auto_shutdown_windows():
    """读取全部窗口的自动收尾配置：{role_id: cfg}（含未启用记录用于回显）。

    旧版单份配置（auto_shutdown 为单个 dict）首次读取时迁移到当前角色
    （无角色时落到全局键），之后不再读取旧键。
    """
    raw = KeyValue.get(AUTO_SHUTDOWN_KEY, None)
    windows = {}
    if isinstance(raw, dict):
        for role, entry in raw.items():
            rid = str(role or "")
            if not rid or not isinstance(entry, dict):
                continue
            windows[rid] = _norm_auto_shutdown_entry(entry, rid)
    if not windows:
        legacy = KeyValue.get(AUTO_SHUTDOWN_LEGACY_KEY, None)
        if isinstance(legacy, dict) and any(
                k in legacy for k in ("enabled", "action", "trigger")):
            rid = str(legacy.get("target_role")
                      or user_data.current_role_id()
                      or AUTO_SHUTDOWN_GLOBAL_ROLE)
            windows[rid] = _norm_auto_shutdown_entry(legacy, rid)
            _kv_save(AUTO_SHUTDOWN_KEY, windows)
    return windows


def load_auto_shutdown(role=None):
    """读取指定窗口（默认当前角色）的自动收尾配置；无记录返回默认值。"""
    rid = str(role or user_data.current_role_id()
              or AUTO_SHUTDOWN_GLOBAL_ROLE)
    windows = load_auto_shutdown_windows()
    if rid in windows:
        return dict(windows[rid])
    return _default_auto_shutdown_entry()


def save_auto_shutdown(enabled=None, action=None, trigger=None,
                       time_str=None, now=None, target_role=None,
                       target_label=None, target_hwnd=None, label=None,
                       role=None):
    """保存某个窗口的自动收尾配置（role 缺省为当前角色/全局键）。

    启用 + 定时触发时要求 HH:MM 为今天晚于当前的时刻（已过直接拒绝）；
    停用/任务完成触发清空 timer_at。退出游戏启用时必须带目标窗口身份
    （角色 ID 或句柄），目标随配置持久化。返回 {"status", ...}。"""
    rid = str(role or target_role or user_data.current_role_id()
              or AUTO_SHUTDOWN_GLOBAL_ROLE)
    windows = load_auto_shutdown_windows()
    cur = windows.get(rid) or _default_auto_shutdown_entry()
    enabled = cur["enabled"] if enabled is None else _as_bool(enabled)
    action = cur["action"] if action is None else str(action)
    if action not in AUTO_SHUTDOWN_ACTIONS:
        return {"status": "error", "msg": "收尾操作无效"}
    trigger = cur["trigger"] if trigger is None else str(trigger)
    if trigger not in AUTO_SHUTDOWN_TRIGGERS:
        return {"status": "error", "msg": "触发方式无效"}
    raw_time = cur["time"] if time_str is None else time_str
    norm_time = _norm_auto_shutdown_time(raw_time)
    if norm_time is None:
        if trigger == "timer":
            return {"status": "error", "msg": "定时时刻格式无效（需 HH:MM）"}
        norm_time = cur["time"]  # 非定时触发时忽略空/非法时间，保留旧值
    label = cur["label"] if label is None else str(label)
    target_role = cur["target_role"] if target_role is None else str(target_role)
    target_label = cur["target_label"] if target_label is None else str(target_label)
    if target_hwnd is None:
        target_hwnd = cur["target_hwnd"]
    else:
        try:
            target_hwnd = int(target_hwnd or 0)
        except (TypeError, ValueError):
            target_hwnd = 0
    if not enabled or action != "exit_game":
        target_role, target_label, target_hwnd = "", "", 0
    elif not (target_role or target_hwnd):
        if rid and rid != AUTO_SHUTDOWN_GLOBAL_ROLE:
            target_role = rid
        else:
            return {"status": "error",
                    "msg": "未选中游戏窗口，无法设置退出游戏，请先选择窗口"}
    if action == "exit_game" and not target_label and target_role:
        target_label = label
    if not label and action == "exit_game":
        label = target_label
    timer_at = None
    now_ts = time.time() if now is None else float(now)
    if enabled and trigger == "timer":
        target = shutdown_timestamp_today(norm_time, now=now_ts)
        if target <= now_ts:
            cur_text = time.strftime("%H:%M", time.localtime(now_ts))
            return {"status": "error",
                    "msg": f"定时时刻已过（当前 {cur_text}），"
                           f"请选择今天更晚的时刻"}
        timer_at = target
    cfg = {"enabled": bool(enabled), "action": action, "trigger": trigger,
           "time": norm_time, "timer_at": timer_at, "label": label,
           "target_role": target_role, "target_label": target_label,
           "target_hwnd": target_hwnd}
    windows[rid] = cfg
    _kv_save(AUTO_SHUTDOWN_KEY, windows)
    return {"status": "success", "role": rid, **cfg}


# ---- 软件更新（系统页「关于」；config.json 持久化，覆盖升级保留） ----
_UPDATE_AUTO_CHECK_KEY = "update_auto_check"
_UPDATE_LAST_CHECK_KEY = "update_last_check_ts"
_UPDATE_SKIPPED_KEY = "update_skipped_version"
_UPDATE_FEED_KEY = "update_feed_url"


def load_update_auto_check():
    """读取自动检查更新开关（首次默认开启）。"""
    return bool(KeyValue.get(_UPDATE_AUTO_CHECK_KEY, True))


def save_update_auto_check(on):
    """保存自动检查更新开关，返回操作结果。"""
    _kv_save(_UPDATE_AUTO_CHECK_KEY, bool(on))
    return {"status": "success"}


def load_update_last_check():
    """上次成功检查时间戳（秒），用于 24 小时节流。"""
    try:
        return float(KeyValue.get(_UPDATE_LAST_CHECK_KEY, 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def save_update_last_check(ts):
    _kv_save(_UPDATE_LAST_CHECK_KEY, float(ts))


def load_update_skipped_version():
    """用户选择跳过的版本（空串 = 未跳过）。"""
    return str(KeyValue.get(_UPDATE_SKIPPED_KEY, "") or "")


def save_update_skipped_version(version):
    _kv_save(_UPDATE_SKIPPED_KEY, str(version or ""))


def load_update_feed_url():
    """config.json 覆盖清单地址（测试/应急；默认空）。"""
    return str(KeyValue.get(_UPDATE_FEED_KEY, "") or "")


def _as_bool(value):
    """桥接参数归一化：兼容 true/false 布尔与 "true"/"false" 字符串。"""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


# ---- 任务次数设置（每个任务模式独立，步进 1，下限 0；部分模式有上限） ----
TASK_COUNT_DEFAULTS = {"五环": 2, "客栈": 20, "修罗": 90, "抓鬼": 90,
                       "鬼王": 90, "阿三历练": 90, "天庭降妖": 90,
                       "五倍": 100, "种族比武": 10,
                       "玄枢轶闻": 5, "名望": 5,
                       "300环": 1, "仅战斗": 0}  # 仅战斗持续运行无次数概念（0=不限；页面无步进器，
                                     # 方案快照 _settings_spec 按 _COUNT_KEYS 展开需要该键）
# 上限约束：未列出的模式（修罗、五倍）无上限
TASK_COUNT_MAX = {"五环": 2, "客栈": 20, "种族比武": 100,
                  "玄枢轶闻": 5, "名望": 5}
_COUNT_KEYS = {mode: f"task_count_{mode}" for mode in TASK_MODES}


def _clamp_count(mode, value):
    """按模式夹取次数：下限 0，上限取 TASK_COUNT_MAX（未限定则无上限）。"""
    value = max(0, int(value))
    return min(value, TASK_COUNT_MAX[mode]) if mode in TASK_COUNT_MAX else value


def load_task_counts(role=None):
    """读取各任务模式的执行次数（首次使用各自默认值，并夹在上下限内）。

    role 指定时读取该角色（多窗口看板逐行进度用），默认当前角色。
    """
    return {mode: _clamp_count(mode, role_settings.get(
                _COUNT_KEYS[mode], TASK_COUNT_DEFAULTS.get(mode, 0), role=role))
            for mode in TASK_MODES}


def save_task_count(mode, value):
    """保存某任务模式的执行次数（按模式上下限夹取），返回操作结果。"""
    if mode not in _COUNT_KEYS:
        return {"status": "error", "msg": "INVALID_MODE"}
    value = _clamp_count(mode, value)
    role_settings.set_value(_COUNT_KEYS[mode], value)
    return {"status": "success", "count": value}


# ---- 任务总进度（页面进度条数据源；任务子进程写入进度后主进程
#      经 get_task_progress 实时读取） ----
_TASK_PROGRESS_KEY = "task_progress"  # 与 app_utils._TASK_PROGRESS_KEY 同键


# ---- 血蓝条阈值设置（各条独立，步进 5%，默认 50%） ----
_THRESHOLD_KEYS = {
    "char_hp": "threshold_char_hp",
    "char_mp": "threshold_char_mp",
    "beast_hp": "threshold_beast_hp",
    "beast_mp": "threshold_beast_mp",
}
DEFAULT_THRESHOLD = 50


def load_thresholds():
    """读取各条血蓝阈值（百分比，默认 50）。"""
    return {name: role_settings.get(key, DEFAULT_THRESHOLD)
            for name, key in _THRESHOLD_KEYS.items()}


def save_threshold(name, value):
    """保存某条血蓝阈值，返回操作结果。"""
    if name not in _THRESHOLD_KEYS:
        return {"status": "error", "msg": "INVALID"}
    value = int(value)
    if value < 5 or value > 95:
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_THRESHOLD_KEYS[name], value)
    return {"status": "success", "threshold": value}


# ---- 缺人自动喊话公共部分（修罗/五倍/种族比武设置，角色设置持久化） ----
# 喊话内容可在任务设置里修改保存；{种族} 占位符仅修罗使用——喊话时
# 替换为必须种族（顿号连接，无必须种族时替换为「随意来人」）。
# 清空内容保存恢复默认（开关才是喊话的总开关，避免误清空静默不喊）。
SHOUT_TEXT_MAX_LEN = 60
XIULUO_SHOUT_TEXT_DEFAULT = "百次修罗来人，效率队，来{种族}"
WUBEI_SHOUT_TEXT_DEFAULT = "百次五倍来人，效率队"
ZHONGZU_SHOUT_TEXT_DEFAULT = "种族比武来人，效率队"


def _norm_shout_text(raw, default):
    """喊话内容规范化：去首尾空白、超长截断、空内容恢复默认。"""
    text = str(raw if raw is not None else "").strip()
    if not text:
        text = default
    return text[:SHOUT_TEXT_MAX_LEN]


# ---- 修罗设置（最少人数 + 必须有的种族，仅队长时生效，角色设置持久化） ----
XIULUO_MIN_DEFAULT = 5
XIULUO_MIN_RANGE = (3, 5)  # 最少人数范围：最小 3，最大 5
XIULUO_RACES = ["男人", "女人", "男鬼", "女鬼", "男仙", "女仙", "男魔", "女魔", "男巫", "女巫",
                "男龙", "女龙"]
XIULUO_RACES_DEFAULT = ["男人", "男鬼"]
_XIULUO_MIN_KEY = "xiuluo_min_members"
_XIULUO_RACES_KEY = "xiuluo_required_races"


def load_xiuluo_settings():
    """读取修罗设置：最少人数（3~5，默认 5）与必须有的种族。

    种族语义（2026-10-14 确认）：首次无配置用默认（男人+男鬼）；
    用户显式清空 = 无种族要求（空列表，领取前种族检查与缺人喊话
    均按无要求处理）——不再强制回退默认。
    """
    min_members = int(role_settings.get(_XIULUO_MIN_KEY, XIULUO_MIN_DEFAULT))
    min_members = min(XIULUO_MIN_RANGE[1], max(XIULUO_MIN_RANGE[0], min_members))
    raw = role_settings.get(_XIULUO_RACES_KEY, None)
    if raw is None:
        races = list(XIULUO_RACES_DEFAULT)
    else:
        races = [r for r in str(raw).replace("，", ",").split(",") if r in XIULUO_RACES]
    return {"min_members": min_members,
            "races": races}


def save_xiuluo_min(value):
    """保存修罗最少人数（夹取 3~5），返回操作结果。"""
    value = min(XIULUO_MIN_RANGE[1], max(XIULUO_MIN_RANGE[0], int(value)))
    role_settings.set_value(_XIULUO_MIN_KEY, value)
    return {"status": "success", "min_members": value}


def save_xiuluo_races(races):
    """保存修罗必须有的种族（过滤非法项，按逗号串存储），返回操作结果。"""
    races = [r for r in (races or []) if r in XIULUO_RACES]
    role_settings.set_value(_XIULUO_RACES_KEY, ",".join(races))
    return {"status": "success", "races": races}


# ---- 五环设置：活力不足继续任务（UI 开关，角色设置持久化，默认开启；
#      开启时活力值不足对话框点「不差那点小钱，快给我任务吧。」花钱
#      领取继续任务；关闭时点「那可不行，我一会再来。」结束任务） ----
_WUHUAN_VITALITY_CONTINUE_KEY = "wuhuan_vitality_continue"


def load_wuhuan_vitality_continue():
    """读取五环活力不足继续任务开关（首次默认开启）。"""
    return bool(role_settings.get(_WUHUAN_VITALITY_CONTINUE_KEY, True))


def save_wuhuan_vitality_continue(on):
    """保存五环活力不足继续任务开关，返回操作结果。"""
    role_settings.set_value(_WUHUAN_VITALITY_CONTINUE_KEY, bool(on))
    return {"status": "success"}


# ---- 客栈设置：活力不足继续领取（UI 开关，角色设置持久化，默认关闭；
#      开启时活力值不足对话框点「不差那点小钱，快给我任务吧。」花钱
#      领取继续任务；关闭时点「钱少了？那可不行，我一会再来。」结束
#      任务循环——与五环同款分流，默认值按用户 2026-12-04 要求关闭） ----
_KEZHAN_VITALITY_CONTINUE_KEY = "kezhan_vitality_continue"


def load_kezhan_vitality_continue():
    """读取客栈活力不足继续领取开关（首次默认关闭）。"""
    return bool(role_settings.get(_KEZHAN_VITALITY_CONTINUE_KEY, False))


def save_kezhan_vitality_continue(on):
    """保存客栈活力不足继续领取开关，返回操作结果。"""
    role_settings.set_value(_KEZHAN_VITALITY_CONTINUE_KEY, bool(on))
    return {"status": "success"}


# 五倍设置：是否自动抢盒子（默认关闭；仅非队长时生效，队长一定抢）
_WUBEI_HEZI_KEY = "wubei_auto_hezi"


# ---- 五倍检查队伍（UI 开关，角色设置持久化；默认开启，关闭时
#      跳过全部队伍检查直接领取——可能不是队长，被拒也不补人） ----
_WUBEI_CHECK_TEAM_KEY = "wubei_check_team"


def load_wubei_check_team():
    """读取五倍检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_CHECK_TEAM_KEY, True))


def save_wubei_check_team(on):
    """保存五倍检查队伍开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


# ---- 五倍自动创建队伍（UI 开关，角色设置持久化；默认开启。开启时
#      任务启动若无队伍自动创建——点组队按钮 → 菜单「创建队伍」，
#      创建成功后走正常队伍检查与补人流程；已有队伍无操作。
#      实现见 team.ensure_team_created） ----
_WUBEI_AUTO_CREATE_TEAM_KEY = "wubei_auto_create_team"


def load_wubei_auto_create_team():
    """读取五倍自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_AUTO_CREATE_TEAM_KEY, True))


def save_wubei_auto_create_team(on):
    """保存五倍自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


# ---- 仅战斗自动归队（UI 开关，角色设置持久化，默认开启；仅战斗
#      模式不判定身份——非战斗轮询条状区「归队」按钮模板，命中直接
#      点击归队（2026-12-23 条带识别，不依赖轮回司位置；队长视角
#      条状区显示暂离标记而不是归队按钮，不会触发）。实现见
#      main._battle_only_loop / team.maybe_rejoin） ----
_BATTLE_ONLY_AUTO_REJOIN_KEY = "battle_only_auto_rejoin"


def load_battle_only_auto_rejoin():
    """读取仅战斗自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_BATTLE_ONLY_AUTO_REJOIN_KEY, True))


def save_battle_only_auto_rejoin(on):
    """保存仅战斗自动归队开关，返回操作结果。"""
    role_settings.set_value(_BATTLE_ONLY_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


# ---- 仅战斗自动抢盒子（UI 开关，角色设置持久化，默认关闭；仅战斗
#      不判定队伍身份（known_leader 恒为未知），开关开启才在福源广泽盒
#      出现时点「我需要」——实现见 battle._handle_hezi） ----
_BATTLE_ONLY_HEZI_KEY = "battle_only_hezi"


def load_battle_only_hezi():
    """读取仅战斗自动抢盒子开关（首次默认关闭）。"""
    return bool(role_settings.get(_BATTLE_ONLY_HEZI_KEY, False))


def save_battle_only_hezi(on):
    """保存仅战斗自动抢盒子开关，返回操作结果。"""
    role_settings.set_value(_BATTLE_ONLY_HEZI_KEY, bool(on))
    return {"status": "success"}


# ---- 仅战斗副本自动同意（UI 开关，角色设置持久化，默认关闭；仅战斗
#      模式检测到副本「准备」对话框时自动点击「同意」——实现见
#      battle._handle_fuben_ready） ----
_BATTLE_ONLY_FUBEN_AGREE_KEY = "battle_only_fuben_agree"


def load_battle_only_fuben_agree():
    """读取仅战斗副本自动同意开关（首次默认关闭）。"""
    return bool(role_settings.get(_BATTLE_ONLY_FUBEN_AGREE_KEY, False))


def save_battle_only_fuben_agree(on):
    """保存仅战斗副本自动同意开关，返回操作结果。"""
    role_settings.set_value(_BATTLE_ONLY_FUBEN_AGREE_KEY, bool(on))
    return {"status": "success"}


# ---- 五倍自动归队（UI 开关，角色设置持久化；默认开启。仅非队长
#      生效：非战斗轮询条状区「归队」按钮模板，命中直接点击归队
#      （2026-12-23 条带识别），实现见 team.maybe_rejoin） ----
_WUBEI_AUTO_REJOIN_KEY = "wubei_auto_rejoin"


def load_wubei_auto_rejoin():
    """读取五倍自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_AUTO_REJOIN_KEY, True))


def save_wubei_auto_rejoin(on):
    """保存五倍自动归队开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


# ---- 五倍缺人自动喊话（UI 开关 + 喊话内容，角色设置持久化；默认开启。
#      喊话内容可在五倍设置里修改保存，默认「百次五倍来人，效率队」
#      （2026-11-12 用户要求内容可设置） ----
_WUBEI_SHOUT_SWITCH_KEY = "wubei_shout"
_WUBEI_SHOUT_TEXT_KEY = "wubei_shout_text"


def load_wubei_shout_switch():
    """读取五倍缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_SHOUT_SWITCH_KEY, True))


def save_wubei_shout_switch(on):
    """保存五倍缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_wubei_shout_text():
    """读取五倍喊话内容（默认「百次五倍来人，效率队」）。"""
    return _norm_shout_text(role_settings.get(_WUBEI_SHOUT_TEXT_KEY, None),
                            WUBEI_SHOUT_TEXT_DEFAULT)


def save_wubei_shout_text(text):
    """保存五倍喊话内容（去空白/截断，空内容恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, WUBEI_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_WUBEI_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


def load_wubei_hezi():
    """读取五倍自动抢盒子开关（首次默认关闭）。"""
    return bool(role_settings.get(_WUBEI_HEZI_KEY, False))


def save_wubei_hezi(on):
    """保存五倍自动抢盒子开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_HEZI_KEY, bool(on))
    return {"status": "success"}


# 修罗设置：是否自动抢盒子（福源广泽盒出现时自动点「我需要」，默认关闭）
_XIULUO_HEZI_KEY = "xiuluo_auto_hezi"


def load_xiuluo_hezi():
    """读取修罗自动抢盒子开关（首次默认关闭）。"""
    return bool(role_settings.get(_XIULUO_HEZI_KEY, False))


def save_xiuluo_hezi(on):
    """保存修罗自动抢盒子开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_HEZI_KEY, bool(on))
    return {"status": "success"}


# ---- 高性能模式（UI 开关，通用设置，角色设置持久化，默认开启；
#      开启后各任务模块固定位置 UI（按钮/对话框选项）首次识别记录
#      坐标，后续直接按坐标点击 + 效果校验，失败回退识别路径——
#      位置漂移/窗口缩放时自动失效并自愈；旧修罗键自动迁移） ----
_HIGH_PERF_KEY = "high_perf"
_XIULUO_HIGH_PERF_KEY_OLD = "xiuluo_high_perf"


def load_high_perf():
    """读取高性能开关（首次默认开启；旧修罗高性能键自动迁移到通用键）。"""
    if role_settings.get(_HIGH_PERF_KEY) is None \
            and role_settings.get(_XIULUO_HIGH_PERF_KEY_OLD) is not None:
        role_settings.set_value(_HIGH_PERF_KEY, bool(role_settings.get(_XIULUO_HIGH_PERF_KEY_OLD)))
    return bool(role_settings.get(_HIGH_PERF_KEY, True))


def save_high_perf(on):
    """保存高性能开关，返回操作结果。"""
    role_settings.set_value(_HIGH_PERF_KEY, bool(on))
    return {"status": "success"}


# ---- 战斗结束自动补血量蓝量（UI 开关，通用设置，角色设置持久化，
#      默认开启；关闭后战斗结束不再检测血蓝条、不自动右键回满——
#      battle.watch_loop 战后分支门控） ----
_AUTO_REFILL_KEY = "auto_refill"


def load_auto_refill():
    """读取战斗结束自动补血量蓝量开关（首次默认开启）。"""
    return bool(role_settings.get(_AUTO_REFILL_KEY, True))


def save_auto_refill(on):
    """保存战斗结束自动补血量蓝量开关，返回操作结果。"""
    role_settings.set_value(_AUTO_REFILL_KEY, bool(on))
    return {"status": "success"}


# ---- 启动清屏（UI 开关，通用设置，角色设置持久化，默认开启；
#      每次任务启动时执行一次：Alt+6 屏蔽非队伍玩家 + Alt+5 屏蔽摊位，
#      实现见 src/device/clear_screen.py） ----
# 注意：这是 role_settings 里的清屏开关；app_utils 的
# _CLEAR_SCREEN_STATE_KEY 是 state 文件里的清屏幂等状态，两者不是同一个键。
_CLEAR_SCREEN_KEY = "clear_screen"


def load_clear_screen():
    """读取启动清屏开关（首次默认开启）。"""
    return bool(role_settings.get(_CLEAR_SCREEN_KEY, True))


def save_clear_screen(on):
    """保存启动清屏开关，返回操作结果。"""
    role_settings.set_value(_CLEAR_SCREEN_KEY, bool(on))
    return {"status": "success"}


# ---- 静默操作（UI 开关，通用设置，角色设置持久化，默认开启；
#      开启后全部点击走窗口消息通道、鼠标移动变空操作，游戏窗口
#      可不前台——实现见 app_utils._SILENT_CLICK 与 silent_click.py；
#      关闭时保持原物理鼠标方案（各键盘/激活类操作恢复原行为）） ----
_SILENT_MODE_KEY = "silent_mode"


def load_silent_mode(role=None):
    """读取静默操作开关（首次默认开启；role 指定时读该角色）。"""
    return bool(role_settings.get(_SILENT_MODE_KEY, True, role=role))


def save_silent_mode(on):
    """保存静默操作开关并让主进程立即生效（验证/诊断流程），
    返回操作结果。任务子进程在启动时按配置置位。"""
    role_settings.set_value(_SILENT_MODE_KEY, bool(on))
    app_utils.set_silent_mode(bool(on))
    return {"status": "success"}


# ---- 修罗检查队伍（UI 开关，角色设置持久化；关闭时领取前跳过全部
#      队伍检查，默认开启（关闭时每轮回程后开面板检查 5~7s 的耗时
#      也一并跳过——用户可按需关闭）） ----
_XIULUO_CHECK_TEAM_KEY = "xiuluo_check_team"


def load_xiuluo_check_team():
    """读取修罗检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_CHECK_TEAM_KEY, True))


def save_xiuluo_check_team(on):
    """保存修罗检查队伍开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


# ---- 修罗兼容无快捷寻路（UI 开关，角色设置持久化；默认开启。
#      领取后追踪面板没有修罗任务（快捷寻路被消耗）时：从领取对话框
#      解析目的地 → 手动寻路（map_nav）→ 到达后点任务标记开打；
#      有任务追踪时完全走原 follow 流程，不受影响。实现见
#      xiuluo._manual_nav_round） ----
_XIULUO_MANUAL_NAV_KEY = "xiuluo_manual_nav"


def load_xiuluo_manual_nav():
    """读取修罗兼容无快捷寻路开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_MANUAL_NAV_KEY, True))


def save_xiuluo_manual_nav(on):
    """保存修罗兼容无快捷寻路开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_MANUAL_NAV_KEY, bool(on))
    return {"status": "success"}


# ---- 修罗强制手动寻路（UI 开关，角色设置持久化；默认关闭。
#      即使有任务追踪（快捷寻路可用）也强制走手动寻路——角色通常都有
#      快捷寻路次数，否则很难测试手动链路。实现见 xiuluo.run_loop 的
#      manual_enabled / force_manual 分支） ----
_XIULUO_FORCE_MANUAL_KEY = "xiuluo_force_manual"


def load_xiuluo_force_manual():
    """读取修罗强制手动寻路开关（首次默认关闭）。"""
    return bool(role_settings.get(_XIULUO_FORCE_MANUAL_KEY, False))


def save_xiuluo_force_manual(on):
    """保存修罗强制手动寻路开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_FORCE_MANUAL_KEY, bool(on))
    return {"status": "success"}


# ---- 修罗自动创建队伍（UI 开关，角色设置持久化；默认开启。开启时
#      任务启动若无队伍自动创建——点组队按钮 → 菜单「创建队伍」，
#      创建成功后走正常队伍检查与补人流程；已有队伍无操作。
#      实现见 team.ensure_team_created） ----
_XIULUO_AUTO_CREATE_TEAM_KEY = "xiuluo_auto_create_team"


def load_xiuluo_auto_create_team():
    """读取修罗自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_AUTO_CREATE_TEAM_KEY, True))


def save_xiuluo_auto_create_team(on):
    """保存修罗自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


# ---- 修罗自动归队（UI 开关，角色设置持久化；默认开启。仅非队长
#      生效：非战斗轮询条状区「归队」按钮模板，命中直接点击归队
#      （2026-12-23 条带识别），实现见 team.maybe_rejoin；与五倍同款） ----
_XIULUO_AUTO_REJOIN_KEY = "xiuluo_auto_rejoin"


def load_xiuluo_auto_rejoin():
    """读取修罗自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_AUTO_REJOIN_KEY, True))


def save_xiuluo_auto_rejoin(on):
    """保存修罗自动归队开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


# ---- 暂离超时自动请离（修罗/五倍各一套 UI 开关 + 超时分钟，角色设置
#      持久化；默认开启、默认 5 分钟。仅队长且检查队伍开启时生效：队伍
#      检查扫描到暂离成员按「名字模糊+种族精确」记账，超时未归队即请离，
#      实现见 team._auto_kick_overdue） ----
_KICK_AWAY_MINUTES_MIN = 1
_KICK_AWAY_MINUTES_MAX = 60


def _load_kick_away_minutes(key):
    """读取暂离超时（分钟，首次默认 5），结果夹取到 1~60。"""
    try:
        value = int(role_settings.get(key, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_KICK_AWAY_MINUTES_MIN, min(_KICK_AWAY_MINUTES_MAX, value))


def _save_kick_away_minutes(key, value):
    """保存暂离超时（1~60 分钟），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_KICK_AWAY_MINUTES_MIN <= value <= _KICK_AWAY_MINUTES_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(key, value)
    return {"status": "success", "interval": value}


_XIULUO_AUTO_KICK_AWAY_KEY = "xiuluo_auto_kick_away"
_XIULUO_KICK_AWAY_MINUTES_KEY = "xiuluo_kick_away_minutes"


def load_xiuluo_auto_kick_away():
    """读取修罗暂离超时自动请离开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_AUTO_KICK_AWAY_KEY, True))


def save_xiuluo_auto_kick_away(on):
    """保存修罗暂离超时自动请离开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_AUTO_KICK_AWAY_KEY, bool(on))
    return {"status": "success"}


def load_xiuluo_kick_away_minutes():
    """读取修罗暂离超时（分钟，首次默认 5）。"""
    return _load_kick_away_minutes(_XIULUO_KICK_AWAY_MINUTES_KEY)


def save_xiuluo_kick_away_minutes(value):
    """保存修罗暂离超时（1~60 分钟），返回操作结果。"""
    return _save_kick_away_minutes(_XIULUO_KICK_AWAY_MINUTES_KEY, value)


_WUBEI_AUTO_KICK_AWAY_KEY = "wubei_auto_kick_away"
_WUBEI_KICK_AWAY_MINUTES_KEY = "wubei_kick_away_minutes"


def load_wubei_auto_kick_away():
    """读取五倍暂离超时自动请离开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_AUTO_KICK_AWAY_KEY, True))


def save_wubei_auto_kick_away(on):
    """保存五倍暂离超时自动请离开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_AUTO_KICK_AWAY_KEY, bool(on))
    return {"status": "success"}


def load_wubei_kick_away_minutes():
    """读取五倍暂离超时（分钟，首次默认 5）。"""
    return _load_kick_away_minutes(_WUBEI_KICK_AWAY_MINUTES_KEY)


def save_wubei_kick_away_minutes(value):
    """保存五倍暂离超时（1~60 分钟），返回操作结果。"""
    return _save_kick_away_minutes(_WUBEI_KICK_AWAY_MINUTES_KEY, value)


# ---- 修罗自动巫医（UI 开关+间隔，角色设置持久化；默认开启、每 5 轮
#      一次——每 N 轮领取后无条件前往巫医 NPC 医治，血蓝正常也照常） ----
# ---- 修罗缺人自动喊话（UI 开关 + 喊话内容，角色设置持久化；默认开启。
#      内容支持 {种族} 占位符：喊话时替换为必须种族，见
#      xiuluo._build_shout_text） ----
_XIULUO_SHOUT_SWITCH_KEY = "xiuluo_shout"
_XIULUO_SHOUT_TEXT_KEY = "xiuluo_shout_text"


def load_xiuluo_shout_switch():
    """读取修罗缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_SHOUT_SWITCH_KEY, True))


def save_xiuluo_shout_switch(on):
    """保存修罗缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_xiuluo_shout_text():
    """读取修罗喊话内容（默认「百次修罗来人，效率队，来{种族}」）。"""
    return _norm_shout_text(role_settings.get(_XIULUO_SHOUT_TEXT_KEY, None),
                            XIULUO_SHOUT_TEXT_DEFAULT)


def save_xiuluo_shout_text(text):
    """保存修罗喊话内容（去空白/截断，空内容恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, XIULUO_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_XIULUO_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


_XIULUO_AUTO_WUYI_KEY = "xiuluo_auto_wuyi"
_XIULUO_WUYI_INTERVAL_KEY = "xiuluo_wuyi_interval"
_WUYI_INTERVAL_MIN = 1
_WUYI_INTERVAL_MAX = 90


def load_xiuluo_auto_wuyi():
    """读取修罗自动巫医开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_AUTO_WUYI_KEY, True))


def save_xiuluo_auto_wuyi(on):
    """保存修罗自动巫医开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_xiuluo_wuyi_interval():
    """读取修罗自动巫医间隔（轮，首次默认 5）。"""
    try:
        value = int(role_settings.get(_XIULUO_WUYI_INTERVAL_KEY, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_xiuluo_wuyi_interval(value):
    """保存修罗自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_XIULUO_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


_WUBEI_AUTO_WUYI_KEY = "wubei_auto_wuyi"
_WUBEI_WUYI_INTERVAL_KEY = "wubei_wuyi_interval"


def load_wubei_auto_wuyi():
    """读取五倍自动巫医开关（首次默认开启，与修罗一致）。"""
    return bool(role_settings.get(_WUBEI_AUTO_WUYI_KEY, True))


def save_wubei_auto_wuyi(on):
    """保存五倍自动巫医开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_wubei_wuyi_interval():
    """读取五倍自动巫医间隔（轮，首次默认 5，与修罗一致）。"""
    try:
        value = int(role_settings.get(_WUBEI_WUYI_INTERVAL_KEY, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_wubei_wuyi_interval(value):
    """保存五倍自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_WUBEI_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


# ---- 自动修理装备（UI 开关+间隔场次，角色设置持久化；默认开启、每 30
#      场战斗一次——领取任务后按今日累计场次判断，前往洛阳城修理。
#      实现在 src/device/repair.py，战斗线程预期窗口处理对话框） ----
_XIULUO_AUTO_REPAIR_KEY = "xiuluo_auto_repair"
_XIULUO_REPAIR_INTERVAL_KEY = "xiuluo_repair_interval"
_WUBEI_AUTO_REPAIR_KEY = "wubei_auto_repair"
_WUBEI_REPAIR_INTERVAL_KEY = "wubei_repair_interval"
_REPAIR_INTERVAL_MIN = 1
_REPAIR_INTERVAL_MAX = 999
_REPAIR_INTERVAL_DEFAULT = 30


def load_xiuluo_auto_repair():
    """读取修罗自动修理装备开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_AUTO_REPAIR_KEY, True))


def save_xiuluo_auto_repair(on):
    """保存修罗自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_xiuluo_repair_interval():
    """读取修罗自动修理间隔（场战斗，首次默认 30）。"""
    try:
        value = int(role_settings.get(_XIULUO_REPAIR_INTERVAL_KEY,
                                      _REPAIR_INTERVAL_DEFAULT))
    except (TypeError, ValueError):
        value = _REPAIR_INTERVAL_DEFAULT
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_xiuluo_repair_interval(value):
    """保存修罗自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_XIULUO_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_wubei_auto_repair():
    """读取五倍自动修理装备开关（首次默认开启，与修罗一致）。"""
    return bool(role_settings.get(_WUBEI_AUTO_REPAIR_KEY, True))


def save_wubei_auto_repair(on):
    """保存五倍自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_wubei_repair_interval():
    """读取五倍自动修理间隔（场战斗，首次默认 30，与修罗一致）。"""
    try:
        value = int(role_settings.get(_WUBEI_REPAIR_INTERVAL_KEY,
                                      _REPAIR_INTERVAL_DEFAULT))
    except (TypeError, ValueError):
        value = _REPAIR_INTERVAL_DEFAULT
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_wubei_repair_interval(value):
    """保存五倍自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_WUBEI_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


# ---- 五倍是否领取奎木狼任务（UI 开关，角色设置持久化，默认开启；
#      关闭时领取到奎木狼任务自动重新领取替换，逻辑同锁妖网） ----
_WUBEI_KUIMULANG_KEY = "wubei_kuimulang"


def load_wubei_kuimulang_switch():
    """读取五倍领取奎木狼任务开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_KUIMULANG_KEY, True))


def save_wubei_kuimulang_switch(on):
    """保存五倍领取奎木狼任务开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_KUIMULANG_KEY, bool(on))
    return {"status": "success"}


# ---- 五倍兼容无快捷寻路（UI 开关，角色设置持久化，默认开启）：
#      领取成功后任务追踪面板没有降魔任务时，打开任务栏（Alt+Q）识别
#      任务目标并手动寻路（2026-11-23 用户需求）。关闭时保持原行为：
#      只认任务追踪，无追踪按领取失败/重走处理。
_WUBEI_MANUAL_NAV_KEY = "wubei_manual_nav"


def load_wubei_manual_nav():
    """读取五倍兼容无快捷寻路开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_MANUAL_NAV_KEY, True))


def save_wubei_manual_nav(on):
    """保存五倍兼容无快捷寻路开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_MANUAL_NAV_KEY, bool(on))
    return {"status": "success"}


# ---- 五倍强制手动寻路（UI 开关，角色设置持久化，默认关闭。
#      即使有任务追踪（快捷寻路可用）也强制走手动寻路——打开任务栏
#      识别降魔任务并手动寻路；开启时视同打开兼容无快捷寻路。实现见
#      wubei.run_loop 的 manual_enabled / force_manual 分支） ----
_WUBEI_FORCE_MANUAL_KEY = "wubei_force_manual"


def load_wubei_force_manual():
    """读取五倍强制手动寻路开关（首次默认关闭）。"""
    return bool(role_settings.get(_WUBEI_FORCE_MANUAL_KEY, False))


def save_wubei_force_manual(on):
    """保存五倍强制手动寻路开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_FORCE_MANUAL_KEY, bool(on))
    return {"status": "success"}


# ---- 组号专用（UI 开关，修罗/五倍/种族比武各一，角色设置持久化，默认开启；
#      一个窗口内多个登录 Tab 视为一组号：队长带队，队员 Tab 自动挂
#      战斗/巫医/补血蓝，实现见 src/device/tab_group.py。单号（已登录 Tab<2）
#      不激活，行为与关闭时完全一致） ----
_XIULUO_TAB_GROUP_KEY = "xiuluo_tab_group"


def load_xiuluo_tab_group():
    """读取修罗组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_XIULUO_TAB_GROUP_KEY, True))


def save_xiuluo_tab_group(on):
    """保存修罗组号专用开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


_WUBEI_TAB_GROUP_KEY = "wubei_tab_group"


def load_wubei_tab_group():
    """读取五倍组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_WUBEI_TAB_GROUP_KEY, True))


def save_wubei_tab_group(on):
    """保存五倍组号专用开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


# ---- 组队等待超时/到点切换（修罗/五倍各一套，角色设置持久化；默认关闭。
#      仅队长缺人等待（检查队伍开启）且非组号模式生效：连续缺人等待超过
#      设定分钟数，或本地时间到达每日截止时刻仍未组满 → 放弃本次运行该
#      任务，队列继续下一任务。实现见 workflows/team_flow.py） ----
TEAM_WAIT_TIMEOUT_MIN_DEFAULT = 30
TEAM_WAIT_TIMEOUT_MIN_RANGE = (1, 360)
TEAM_WAIT_DEADLINE_DEFAULT = "18:00"

_XIULUO_TEAM_WAIT_TIMEOUT_KEY = "xiuluo_team_wait_timeout"
_XIULUO_TEAM_WAIT_TIMEOUT_MIN_KEY = "xiuluo_team_wait_timeout_min"
_XIULUO_TEAM_WAIT_DEADLINE_KEY = "xiuluo_team_wait_deadline"
_XIULUO_TEAM_WAIT_DEADLINE_TIME_KEY = "xiuluo_team_wait_deadline_time"
_WUBEI_TEAM_WAIT_TIMEOUT_KEY = "wubei_team_wait_timeout"
_WUBEI_TEAM_WAIT_TIMEOUT_MIN_KEY = "wubei_team_wait_timeout_min"
_WUBEI_TEAM_WAIT_DEADLINE_KEY = "wubei_team_wait_deadline"
_WUBEI_TEAM_WAIT_DEADLINE_TIME_KEY = "wubei_team_wait_deadline_time"


def parse_hhmm(text):
    """解析 HH:MM（24 小时制）为 (时, 分)；非法返回 None。"""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(text or "").strip())
    if m is None:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _load_team_wait_minutes(key):
    """读取组队等待超时（分钟，首次默认 30），结果夹取到 1~360。"""
    try:
        value = int(role_settings.get(key, TEAM_WAIT_TIMEOUT_MIN_DEFAULT))
    except (TypeError, ValueError):
        value = TEAM_WAIT_TIMEOUT_MIN_DEFAULT
    lo, hi = TEAM_WAIT_TIMEOUT_MIN_RANGE
    return max(lo, min(hi, value))


def _save_team_wait_minutes(key, value):
    """保存组队等待超时（1~360 分钟），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    lo, hi = TEAM_WAIT_TIMEOUT_MIN_RANGE
    if not (lo <= value <= hi):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(key, value)
    return {"status": "success", "minutes": value}


def _load_team_wait_deadline_time(key):
    """读取每日组队等待截止时刻（HH:MM，默认 18:00；存储非法回默认）。"""
    parsed = parse_hhmm(role_settings.get(key, TEAM_WAIT_DEADLINE_DEFAULT))
    if parsed is None:
        return TEAM_WAIT_DEADLINE_DEFAULT
    return f"{parsed[0]:02d}:{parsed[1]:02d}"


def _save_team_wait_deadline_time(key, text):
    """保存每日组队等待截止时刻（HH:MM），返回操作结果。"""
    parsed = parse_hhmm(text)
    if parsed is None:
        return {"status": "error", "msg": "INVALID_TIME"}
    norm = f"{parsed[0]:02d}:{parsed[1]:02d}"
    role_settings.set_value(key, norm)
    return {"status": "success", "time": norm}


def _team_wait_policy(timeout_on, timeout_minutes, deadline_on, deadline_text):
    """组装 TeamFlow 等待切换条件；两项均关闭返回 None。"""
    minutes = timeout_minutes if timeout_on else None
    deadline = parse_hhmm(deadline_text) if deadline_on else None
    if minutes is None and deadline is None:
        return None
    return {"timeout_minutes": minutes, "deadline": deadline}


def load_xiuluo_team_wait_timeout_switch():
    """读取修罗组队等待超时结束任务开关（首次默认关闭）。"""
    return bool(role_settings.get(_XIULUO_TEAM_WAIT_TIMEOUT_KEY, False))


def save_xiuluo_team_wait_timeout_switch(on):
    """保存修罗组队等待超时结束任务开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_TEAM_WAIT_TIMEOUT_KEY, bool(on))
    return {"status": "success"}


def load_xiuluo_team_wait_timeout_minutes():
    """读取修罗组队等待超时（分钟，首次默认 30）。"""
    return _load_team_wait_minutes(_XIULUO_TEAM_WAIT_TIMEOUT_MIN_KEY)


def save_xiuluo_team_wait_timeout_minutes(value):
    """保存修罗组队等待超时（1~360 分钟），返回操作结果。"""
    return _save_team_wait_minutes(_XIULUO_TEAM_WAIT_TIMEOUT_MIN_KEY, value)


def load_xiuluo_team_wait_deadline_switch():
    """读取修罗到点结束任务开关（首次默认关闭）。"""
    return bool(role_settings.get(_XIULUO_TEAM_WAIT_DEADLINE_KEY, False))


def save_xiuluo_team_wait_deadline_switch(on):
    """保存修罗到点结束任务开关，返回操作结果。"""
    role_settings.set_value(_XIULUO_TEAM_WAIT_DEADLINE_KEY, bool(on))
    return {"status": "success"}


def load_xiuluo_team_wait_deadline_time():
    """读取修罗组队等待截止时刻（HH:MM，首次默认 18:00）。"""
    return _load_team_wait_deadline_time(_XIULUO_TEAM_WAIT_DEADLINE_TIME_KEY)


def save_xiuluo_team_wait_deadline_time(text):
    """保存修罗组队等待截止时刻（HH:MM），返回操作结果。"""
    return _save_team_wait_deadline_time(
        _XIULUO_TEAM_WAIT_DEADLINE_TIME_KEY, text)


def load_xiuluo_team_wait_policy():
    """修罗组队等待切换条件（TeamFlow 注入）；两项均关闭返回 None。"""
    return _team_wait_policy(load_xiuluo_team_wait_timeout_switch(),
                             load_xiuluo_team_wait_timeout_minutes(),
                             load_xiuluo_team_wait_deadline_switch(),
                             load_xiuluo_team_wait_deadline_time())


def load_wubei_team_wait_timeout_switch():
    """读取五倍组队等待超时结束任务开关（首次默认关闭）。"""
    return bool(role_settings.get(_WUBEI_TEAM_WAIT_TIMEOUT_KEY, False))


def save_wubei_team_wait_timeout_switch(on):
    """保存五倍组队等待超时结束任务开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_TEAM_WAIT_TIMEOUT_KEY, bool(on))
    return {"status": "success"}


def load_wubei_team_wait_timeout_minutes():
    """读取五倍组队等待超时（分钟，首次默认 30）。"""
    return _load_team_wait_minutes(_WUBEI_TEAM_WAIT_TIMEOUT_MIN_KEY)


def save_wubei_team_wait_timeout_minutes(value):
    """保存五倍组队等待超时（1~360 分钟），返回操作结果。"""
    return _save_team_wait_minutes(_WUBEI_TEAM_WAIT_TIMEOUT_MIN_KEY, value)


def load_wubei_team_wait_deadline_switch():
    """读取五倍到点结束任务开关（首次默认关闭）。"""
    return bool(role_settings.get(_WUBEI_TEAM_WAIT_DEADLINE_KEY, False))


def save_wubei_team_wait_deadline_switch(on):
    """保存五倍到点结束任务开关，返回操作结果。"""
    role_settings.set_value(_WUBEI_TEAM_WAIT_DEADLINE_KEY, bool(on))
    return {"status": "success"}


def load_wubei_team_wait_deadline_time():
    """读取五倍组队等待截止时刻（HH:MM，首次默认 18:00）。"""
    return _load_team_wait_deadline_time(_WUBEI_TEAM_WAIT_DEADLINE_TIME_KEY)


def save_wubei_team_wait_deadline_time(text):
    """保存五倍组队等待截止时刻（HH:MM），返回操作结果。"""
    return _save_team_wait_deadline_time(
        _WUBEI_TEAM_WAIT_DEADLINE_TIME_KEY, text)


def load_wubei_team_wait_policy():
    """五倍组队等待切换条件（TeamFlow 注入）；两项均关闭返回 None。"""
    return _team_wait_policy(load_wubei_team_wait_timeout_switch(),
                             load_wubei_team_wait_timeout_minutes(),
                             load_wubei_team_wait_deadline_switch(),
                             load_wubei_team_wait_deadline_time())


# ---- 种族比武设置（UI 开关，角色设置持久化；队伍任务固定 5 人。
#      检查队伍/自动创建队伍/自动归队/缺人喊话/组号专用与修罗同款；
#      无最少人数设置、无必须种族（用户 2026-11-12 确认）；自动巫医
#      （洛阳城巫医，2026-12-17 接入，见 workflows/wuyi_flow.py）、
#      自动修理复用 repair.py） ----
_ZHONGZU_CHECK_TEAM_KEY = "zhongzu_check_team"


def load_zhongzu_check_team():
    """读取种族比武检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_CHECK_TEAM_KEY, True))


def save_zhongzu_check_team(on):
    """保存种族比武检查队伍开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


_ZHONGZU_AUTO_CREATE_TEAM_KEY = "zhongzu_auto_create_team"


def load_zhongzu_auto_create_team():
    """读取种族比武自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_AUTO_CREATE_TEAM_KEY, True))


def save_zhongzu_auto_create_team(on):
    """保存种族比武自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


_ZHONGZU_AUTO_REJOIN_KEY = "zhongzu_auto_rejoin"


def load_zhongzu_auto_rejoin():
    """读取种族比武自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_AUTO_REJOIN_KEY, True))


def save_zhongzu_auto_rejoin(on):
    """保存种族比武自动归队开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


# 种族比武缺人自动喊话（UI 开关 + 喊话内容，角色设置持久化；默认开启，
# 2026-11-12 用户要求与修罗/五倍一致——缺人等待时周期性喊话招募，
# 仅队长生效）
_ZHONGZU_SHOUT_SWITCH_KEY = "zhongzu_shout"
_ZHONGZU_SHOUT_TEXT_KEY = "zhongzu_shout_text"


def load_zhongzu_shout_switch():
    """读取种族比武缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_SHOUT_SWITCH_KEY, True))


def save_zhongzu_shout_switch(on):
    """保存种族比武缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_zhongzu_shout_text():
    """读取种族比武喊话内容（默认「种族比武来人，效率队」）。"""
    return _norm_shout_text(role_settings.get(_ZHONGZU_SHOUT_TEXT_KEY, None),
                            ZHONGZU_SHOUT_TEXT_DEFAULT)


def save_zhongzu_shout_text(text):
    """保存种族比武喊话内容（去空白/截断，空恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, ZHONGZU_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_ZHONGZU_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


_ZHONGZU_AUTO_WUYI_KEY = "zhongzu_auto_wuyi"
_ZHONGZU_WUYI_INTERVAL_KEY = "zhongzu_wuyi_interval"


def load_zhongzu_auto_wuyi():
    """读取种族比武自动巫医开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_AUTO_WUYI_KEY, True))


def save_zhongzu_auto_wuyi(on):
    """保存种族比武自动巫医开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_zhongzu_wuyi_interval():
    """读取种族比武自动巫医间隔（轮，首次默认 5）。"""
    try:
        value = int(role_settings.get(_ZHONGZU_WUYI_INTERVAL_KEY, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_zhongzu_wuyi_interval(value):
    """保存种族比武自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_ZHONGZU_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


_ZHONGZU_AUTO_REPAIR_KEY = "zhongzu_auto_repair"
_ZHONGZU_REPAIR_INTERVAL_KEY = "zhongzu_repair_interval"


def load_zhongzu_auto_repair():
    """读取种族比武自动修理装备开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_AUTO_REPAIR_KEY, True))


def save_zhongzu_auto_repair(on):
    """保存种族比武自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_zhongzu_repair_interval():
    """读取种族比武自动修理间隔（场战斗，首次默认 30）。"""
    try:
        value = int(role_settings.get(_ZHONGZU_REPAIR_INTERVAL_KEY, 30))
    except (TypeError, ValueError):
        value = 30
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_zhongzu_repair_interval(value):
    """保存种族比武自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_ZHONGZU_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


_ZHONGZU_TAB_GROUP_KEY = "zhongzu_tab_group"


def load_zhongzu_tab_group():
    """读取种族比武组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHONGZU_TAB_GROUP_KEY, True))


def save_zhongzu_tab_group(on):
    """保存种族比武组号专用开关，返回操作结果。"""
    role_settings.set_value(_ZHONGZU_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


# ---- 抓鬼设置（UI 开关，角色设置持久化；与修罗同款队伍任务，差异：
#      无必须种族/无自动抢盒子；最少人数 3~5 默认 5；自动巫医走洛阳城
#      共享流程） ----
ZHUAGUI_MIN_DEFAULT = 5
ZHUAGUI_MIN_RANGE = (3, 5)
ZHUAGUI_SHOUT_TEXT_DEFAULT = "百次抓鬼来人，效率队"
_ZHUAGUI_MIN_KEY = "zhuagui_min_members"
_ZHUAGUI_CHECK_TEAM_KEY = "zhuagui_check_team"
_ZHUAGUI_AUTO_CREATE_TEAM_KEY = "zhuagui_auto_create_team"
_ZHUAGUI_AUTO_REJOIN_KEY = "zhuagui_auto_rejoin"
_ZHUAGUI_SHOUT_SWITCH_KEY = "zhuagui_shout"
_ZHUAGUI_SHOUT_TEXT_KEY = "zhuagui_shout_text"
_ZHUAGUI_AUTO_KICK_AWAY_KEY = "zhuagui_auto_kick_away"
_ZHUAGUI_KICK_AWAY_MINUTES_KEY = "zhuagui_kick_away_minutes"
_ZHUAGUI_AUTO_WUYI_KEY = "zhuagui_auto_wuyi"
_ZHUAGUI_WUYI_INTERVAL_KEY = "zhuagui_wuyi_interval"
_ZHUAGUI_AUTO_REPAIR_KEY = "zhuagui_auto_repair"
_ZHUAGUI_REPAIR_INTERVAL_KEY = "zhuagui_repair_interval"
_ZHUAGUI_TAB_GROUP_KEY = "zhuagui_tab_group"


def load_zhuagui_settings():
    """读取抓鬼设置：最少人数（3~5，默认 5）。"""
    try:
        min_members = int(role_settings.get(_ZHUAGUI_MIN_KEY,
                                            ZHUAGUI_MIN_DEFAULT))
    except (TypeError, ValueError):
        min_members = ZHUAGUI_MIN_DEFAULT
    min_members = min(ZHUAGUI_MIN_RANGE[1],
                      max(ZHUAGUI_MIN_RANGE[0], min_members))
    return {"min_members": min_members}


def save_zhuagui_min(value):
    """保存抓鬼最少人数（夹取 3~5），返回操作结果。"""
    value = min(ZHUAGUI_MIN_RANGE[1], max(ZHUAGUI_MIN_RANGE[0], int(value)))
    role_settings.set_value(_ZHUAGUI_MIN_KEY, value)
    return {"status": "success", "min_members": value}


def load_zhuagui_check_team():
    """读取抓鬼检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_CHECK_TEAM_KEY, True))


def save_zhuagui_check_team(on):
    """保存抓鬼检查队伍开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_auto_create_team():
    """读取抓鬼自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_AUTO_CREATE_TEAM_KEY, True))


def save_zhuagui_auto_create_team(on):
    """保存抓鬼自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_auto_rejoin():
    """读取抓鬼自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_AUTO_REJOIN_KEY, True))


def save_zhuagui_auto_rejoin(on):
    """保存抓鬼自动归队开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_shout_switch():
    """读取抓鬼缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_SHOUT_SWITCH_KEY, True))


def save_zhuagui_shout_switch(on):
    """保存抓鬼缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_shout_text():
    """读取抓鬼喊话内容（默认「百次抓鬼来人，效率队」）。"""
    return _norm_shout_text(role_settings.get(_ZHUAGUI_SHOUT_TEXT_KEY, None),
                            ZHUAGUI_SHOUT_TEXT_DEFAULT)


def save_zhuagui_shout_text(text):
    """保存抓鬼喊话内容（去空白/截断，空恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, ZHUAGUI_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_ZHUAGUI_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


def load_zhuagui_auto_kick_away():
    """读取抓鬼暂离超时自动请离开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_AUTO_KICK_AWAY_KEY, True))


def save_zhuagui_auto_kick_away(on):
    """保存抓鬼暂离超时自动请离开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_AUTO_KICK_AWAY_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_kick_away_minutes():
    """读取抓鬼暂离超时（分钟，首次默认 5）。"""
    return _load_kick_away_minutes(_ZHUAGUI_KICK_AWAY_MINUTES_KEY)


def save_zhuagui_kick_away_minutes(value):
    """保存抓鬼暂离超时（1~60 分钟），返回操作结果。"""
    return _save_kick_away_minutes(_ZHUAGUI_KICK_AWAY_MINUTES_KEY, value)


def load_zhuagui_auto_wuyi():
    """读取抓鬼自动巫医开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_AUTO_WUYI_KEY, True))


def save_zhuagui_auto_wuyi(on):
    """保存抓鬼自动巫医开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_wuyi_interval():
    """读取抓鬼自动巫医间隔（轮，首次默认 5）。"""
    try:
        value = int(role_settings.get(_ZHUAGUI_WUYI_INTERVAL_KEY, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_zhuagui_wuyi_interval(value):
    """保存抓鬼自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_ZHUAGUI_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_zhuagui_auto_repair():
    """读取抓鬼自动修理装备开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_AUTO_REPAIR_KEY, True))


def save_zhuagui_auto_repair(on):
    """保存抓鬼自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_zhuagui_repair_interval():
    """读取抓鬼自动修理间隔（场战斗，首次默认 30）。"""
    try:
        value = int(role_settings.get(_ZHUAGUI_REPAIR_INTERVAL_KEY,
                                      _REPAIR_INTERVAL_DEFAULT))
    except (TypeError, ValueError):
        value = _REPAIR_INTERVAL_DEFAULT
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_zhuagui_repair_interval(value):
    """保存抓鬼自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_ZHUAGUI_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_zhuagui_tab_group():
    """读取抓鬼组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_ZHUAGUI_TAB_GROUP_KEY, True))


def save_zhuagui_tab_group(on):
    """保存抓鬼组号专用开关，返回操作结果。"""
    role_settings.set_value(_ZHUAGUI_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


# ---- 鬼王设置（UI 开关，角色设置持久化；与抓鬼/修罗同款队伍任务，
#      差异：游戏要求队伍成员 3 人及以上（<3 领取被拒），最少人数设置
#      3~5 默认 5；自动巫医走洛阳城共享流程；兼容无快捷寻路在无追踪
#      面板时按领取对话框目的地坐标手动寻路） ----
GUIWANG_MIN_DEFAULT = 5
GUIWANG_MIN_RANGE = (3, 5)
GUIWANG_SHOUT_TEXT_DEFAULT = "鬼王任务来人，效率队"
_GUIWANG_MIN_KEY = "guiwang_min_members"
_GUIWANG_CHECK_TEAM_KEY = "guiwang_check_team"
_GUIWANG_AUTO_CREATE_TEAM_KEY = "guiwang_auto_create_team"
_GUIWANG_AUTO_REJOIN_KEY = "guiwang_auto_rejoin"
_GUIWANG_SHOUT_SWITCH_KEY = "guiwang_shout"
_GUIWANG_SHOUT_TEXT_KEY = "guiwang_shout_text"
_GUIWANG_AUTO_KICK_AWAY_KEY = "guiwang_auto_kick_away"
_GUIWANG_KICK_AWAY_MINUTES_KEY = "guiwang_kick_away_minutes"
_GUIWANG_AUTO_WUYI_KEY = "guiwang_auto_wuyi"
_GUIWANG_WUYI_INTERVAL_KEY = "guiwang_wuyi_interval"
_GUIWANG_AUTO_REPAIR_KEY = "guiwang_auto_repair"
_GUIWANG_REPAIR_INTERVAL_KEY = "guiwang_repair_interval"
_GUIWANG_TAB_GROUP_KEY = "guiwang_tab_group"
_GUIWANG_MANUAL_NAV_KEY = "guiwang_manual_nav"


def load_guiwang_settings():
    """读取鬼王设置：最少人数（3~5，默认 5）。"""
    try:
        min_members = int(role_settings.get(_GUIWANG_MIN_KEY,
                                            GUIWANG_MIN_DEFAULT))
    except (TypeError, ValueError):
        min_members = GUIWANG_MIN_DEFAULT
    min_members = min(GUIWANG_MIN_RANGE[1],
                      max(GUIWANG_MIN_RANGE[0], min_members))
    return {"min_members": min_members}


def save_guiwang_min(value):
    """保存鬼王最少人数（夹取 3~5），返回操作结果。"""
    value = min(GUIWANG_MIN_RANGE[1], max(GUIWANG_MIN_RANGE[0], int(value)))
    role_settings.set_value(_GUIWANG_MIN_KEY, value)
    return {"status": "success", "min_members": value}


def load_guiwang_check_team():
    """读取鬼王检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_CHECK_TEAM_KEY, True))


def save_guiwang_check_team(on):
    """保存鬼王检查队伍开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_auto_create_team():
    """读取鬼王自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_AUTO_CREATE_TEAM_KEY, True))


def save_guiwang_auto_create_team(on):
    """保存鬼王自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_auto_rejoin():
    """读取鬼王自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_AUTO_REJOIN_KEY, True))


def save_guiwang_auto_rejoin(on):
    """保存鬼王自动归队开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_shout_switch():
    """读取鬼王缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_SHOUT_SWITCH_KEY, True))


def save_guiwang_shout_switch(on):
    """保存鬼王缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_shout_text():
    """读取鬼王喊话内容（默认「鬼王任务来人，效率队」）。"""
    return _norm_shout_text(role_settings.get(_GUIWANG_SHOUT_TEXT_KEY, None),
                            GUIWANG_SHOUT_TEXT_DEFAULT)


def save_guiwang_shout_text(text):
    """保存鬼王喊话内容（去空白/截断，空恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, GUIWANG_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_GUIWANG_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


def load_guiwang_auto_kick_away():
    """读取鬼王暂离超时自动请离开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_AUTO_KICK_AWAY_KEY, True))


def save_guiwang_auto_kick_away(on):
    """保存鬼王暂离超时自动请离开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_AUTO_KICK_AWAY_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_kick_away_minutes():
    """读取鬼王暂离超时（分钟，首次默认 5）。"""
    return _load_kick_away_minutes(_GUIWANG_KICK_AWAY_MINUTES_KEY)


def save_guiwang_kick_away_minutes(value):
    """保存鬼王暂离超时（1~60 分钟），返回操作结果。"""
    return _save_kick_away_minutes(_GUIWANG_KICK_AWAY_MINUTES_KEY, value)


def load_guiwang_auto_wuyi():
    """读取鬼王自动巫医开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_AUTO_WUYI_KEY, True))


def save_guiwang_auto_wuyi(on):
    """保存鬼王自动巫医开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_wuyi_interval():
    """读取鬼王自动巫医间隔（轮，首次默认 5）。"""
    try:
        value = int(role_settings.get(_GUIWANG_WUYI_INTERVAL_KEY, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_guiwang_wuyi_interval(value):
    """保存鬼王自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_GUIWANG_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_guiwang_auto_repair():
    """读取鬼王自动修理装备开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_AUTO_REPAIR_KEY, True))


def save_guiwang_auto_repair(on):
    """保存鬼王自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_repair_interval():
    """读取鬼王自动修理间隔（场战斗，首次默认 30）。"""
    try:
        value = int(role_settings.get(_GUIWANG_REPAIR_INTERVAL_KEY,
                                      _REPAIR_INTERVAL_DEFAULT))
    except (TypeError, ValueError):
        value = _REPAIR_INTERVAL_DEFAULT
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_guiwang_repair_interval(value):
    """保存鬼王自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_GUIWANG_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_guiwang_tab_group():
    """读取鬼王组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_GUIWANG_TAB_GROUP_KEY, True))


def save_guiwang_tab_group(on):
    """保存鬼王组号专用开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


def load_guiwang_manual_nav():
    """读取鬼王兼容无快捷寻路开关（首次默认开启：无追踪面板时按
    领取对话框目的地坐标手动寻路）。"""
    return bool(role_settings.get(_GUIWANG_MANUAL_NAV_KEY, True))


def save_guiwang_manual_nav(on):
    """保存鬼王兼容无快捷寻路开关，返回操作结果。"""
    role_settings.set_value(_GUIWANG_MANUAL_NAV_KEY, bool(on))
    return {"status": "success"}


# ---- 阿三历练设置（UI 开关，角色设置持久化；与抓鬼/修罗同款队伍任务，
#      差异：领取地图东海渔村，自动巫医走东海渔村 (150,9)（共享
#      wuyi_flow 参数化地图/坐标）；寻路走追踪绿色链接，无手动寻路） ----
LILIAN_MIN_DEFAULT = 5
LILIAN_MIN_RANGE = (3, 5)
LILIAN_SHOUT_TEXT_DEFAULT = "历练任务来人，效率队"
_LILIAN_MIN_KEY = "lilian_min_members"
_LILIAN_CHECK_TEAM_KEY = "lilian_check_team"
_LILIAN_AUTO_CREATE_TEAM_KEY = "lilian_auto_create_team"
_LILIAN_AUTO_REJOIN_KEY = "lilian_auto_rejoin"
_LILIAN_SHOUT_SWITCH_KEY = "lilian_shout"
_LILIAN_SHOUT_TEXT_KEY = "lilian_shout_text"
_LILIAN_AUTO_KICK_AWAY_KEY = "lilian_auto_kick_away"
_LILIAN_KICK_AWAY_MINUTES_KEY = "lilian_kick_away_minutes"
_LILIAN_AUTO_WUYI_KEY = "lilian_auto_wuyi"
_LILIAN_WUYI_INTERVAL_KEY = "lilian_wuyi_interval"
_LILIAN_AUTO_REPAIR_KEY = "lilian_auto_repair"
_LILIAN_REPAIR_INTERVAL_KEY = "lilian_repair_interval"
_LILIAN_TAB_GROUP_KEY = "lilian_tab_group"


def load_lilian_settings():
    """读取阿三历练设置：最少人数（3~5，默认 5）。"""
    try:
        min_members = int(role_settings.get(_LILIAN_MIN_KEY,
                                            LILIAN_MIN_DEFAULT))
    except (TypeError, ValueError):
        min_members = LILIAN_MIN_DEFAULT
    min_members = min(LILIAN_MIN_RANGE[1],
                      max(LILIAN_MIN_RANGE[0], min_members))
    return {"min_members": min_members}


def save_lilian_min(value):
    """保存阿三历练最少人数（夹取 3~5），返回操作结果。"""
    value = min(LILIAN_MIN_RANGE[1], max(LILIAN_MIN_RANGE[0], int(value)))
    role_settings.set_value(_LILIAN_MIN_KEY, value)
    return {"status": "success", "min_members": value}


def load_lilian_check_team():
    """读取阿三历练检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_CHECK_TEAM_KEY, True))


def save_lilian_check_team(on):
    """保存阿三历练检查队伍开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_lilian_auto_create_team():
    """读取阿三历练自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_AUTO_CREATE_TEAM_KEY, True))


def save_lilian_auto_create_team(on):
    """保存阿三历练自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_lilian_auto_rejoin():
    """读取阿三历练自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_AUTO_REJOIN_KEY, True))


def save_lilian_auto_rejoin(on):
    """保存阿三历练自动归队开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


def load_lilian_shout_switch():
    """读取阿三历练缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_SHOUT_SWITCH_KEY, True))


def save_lilian_shout_switch(on):
    """保存阿三历练缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_lilian_shout_text():
    """读取阿三历练喊话内容（默认「历练任务来人，效率队」）。"""
    return _norm_shout_text(role_settings.get(_LILIAN_SHOUT_TEXT_KEY, None),
                            LILIAN_SHOUT_TEXT_DEFAULT)


def save_lilian_shout_text(text):
    """保存阿三历练喊话内容（去空白/截断，空恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, LILIAN_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_LILIAN_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


def load_lilian_auto_kick_away():
    """读取阿三历练暂离超时自动请离开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_AUTO_KICK_AWAY_KEY, True))


def save_lilian_auto_kick_away(on):
    """保存阿三历练暂离超时自动请离开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_AUTO_KICK_AWAY_KEY, bool(on))
    return {"status": "success"}


def load_lilian_kick_away_minutes():
    """读取阿三历练暂离超时（分钟，首次默认 5）。"""
    return _load_kick_away_minutes(_LILIAN_KICK_AWAY_MINUTES_KEY)


def save_lilian_kick_away_minutes(value):
    """保存阿三历练暂离超时（1~60 分钟），返回操作结果。"""
    return _save_kick_away_minutes(_LILIAN_KICK_AWAY_MINUTES_KEY, value)


def load_lilian_auto_wuyi():
    """读取阿三历练自动巫医开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_AUTO_WUYI_KEY, True))


def save_lilian_auto_wuyi(on):
    """保存阿三历练自动巫医开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_lilian_wuyi_interval():
    """读取阿三历练自动巫医间隔（轮，首次默认 5）。"""
    try:
        value = int(role_settings.get(_LILIAN_WUYI_INTERVAL_KEY, 5))
    except (TypeError, ValueError):
        value = 5
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_lilian_wuyi_interval(value):
    """保存阿三历练自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_LILIAN_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_lilian_auto_repair():
    """读取阿三历练自动修理装备开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_AUTO_REPAIR_KEY, True))


def save_lilian_auto_repair(on):
    """保存阿三历练自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_lilian_repair_interval():
    """读取阿三历练自动修理间隔（场战斗，首次默认 30）。"""
    try:
        value = int(role_settings.get(_LILIAN_REPAIR_INTERVAL_KEY,
                                      _REPAIR_INTERVAL_DEFAULT))
    except (TypeError, ValueError):
        value = _REPAIR_INTERVAL_DEFAULT
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_lilian_repair_interval(value):
    """保存阿三历练自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_LILIAN_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_lilian_tab_group():
    """读取阿三历练组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_LILIAN_TAB_GROUP_KEY, True))


def save_lilian_tab_group(on):
    """保存阿三历练组号专用开关，返回操作结果。"""
    role_settings.set_value(_LILIAN_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


# ---- 天庭降妖设置（UI 开关，角色设置持久化；参考阿三历练队伍任务设置，
#      差异：任务最低 3 人（默认 3）、领取地图天宫 (151,114)、巫医走天宫
#      小地图「普通」筛选点「超级巫医」） ----
TIANTING_MIN_DEFAULT = 3
TIANTING_MIN_RANGE = (3, 5)
TIANTING_SHOUT_TEXT_DEFAULT = "天庭任务来人，效率队"
_TIANTING_MIN_KEY = "tianting_min_members"
_TIANTING_CHECK_TEAM_KEY = "tianting_check_team"
_TIANTING_AUTO_CREATE_TEAM_KEY = "tianting_auto_create_team"
_TIANTING_AUTO_REJOIN_KEY = "tianting_auto_rejoin"
_TIANTING_SHOUT_SWITCH_KEY = "tianting_shout"
_TIANTING_SHOUT_TEXT_KEY = "tianting_shout_text"
_TIANTING_AUTO_KICK_AWAY_KEY = "tianting_auto_kick_away"
_TIANTING_KICK_AWAY_MINUTES_KEY = "tianting_kick_away_minutes"
_TIANTING_AUTO_WUYI_KEY = "tianting_auto_wuyi"
_TIANTING_WUYI_INTERVAL_KEY = "tianting_wuyi_interval"
_TIANTING_AUTO_REPAIR_KEY = "tianting_auto_repair"
_TIANTING_REPAIR_INTERVAL_KEY = "tianting_repair_interval"
_TIANTING_TAB_GROUP_KEY = "tianting_tab_group"


def load_tianting_settings():
    """读取天庭降妖设置：最少人数（3~5，默认 3——任务最低 3 人）。"""
    try:
        min_members = int(role_settings.get(_TIANTING_MIN_KEY,
                                            TIANTING_MIN_DEFAULT))
    except (TypeError, ValueError):
        min_members = TIANTING_MIN_DEFAULT
    min_members = min(TIANTING_MIN_RANGE[1],
                      max(TIANTING_MIN_RANGE[0], min_members))
    return {"min_members": min_members}


def save_tianting_min(value):
    """保存天庭降妖最少人数（夹取 3~5），返回操作结果。"""
    value = min(TIANTING_MIN_RANGE[1], max(TIANTING_MIN_RANGE[0], int(value)))
    role_settings.set_value(_TIANTING_MIN_KEY, value)
    return {"status": "success", "min_members": value}


def load_tianting_check_team():
    """读取天庭降妖检查队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_CHECK_TEAM_KEY, True))


def save_tianting_check_team(on):
    """保存天庭降妖检查队伍开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_CHECK_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_tianting_auto_create_team():
    """读取天庭降妖自动创建队伍开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_AUTO_CREATE_TEAM_KEY, True))


def save_tianting_auto_create_team(on):
    """保存天庭降妖自动创建队伍开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_AUTO_CREATE_TEAM_KEY, bool(on))
    return {"status": "success"}


def load_tianting_auto_rejoin():
    """读取天庭降妖自动归队开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_AUTO_REJOIN_KEY, True))


def save_tianting_auto_rejoin(on):
    """保存天庭降妖自动归队开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_AUTO_REJOIN_KEY, bool(on))
    return {"status": "success"}


def load_tianting_shout_switch():
    """读取天庭降妖缺人自动喊话开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_SHOUT_SWITCH_KEY, True))


def save_tianting_shout_switch(on):
    """保存天庭降妖缺人自动喊话开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_SHOUT_SWITCH_KEY, bool(on))
    return {"status": "success"}


def load_tianting_shout_text():
    """读取天庭降妖喊话内容（默认「天庭任务来人，效率队」）。"""
    return _norm_shout_text(role_settings.get(_TIANTING_SHOUT_TEXT_KEY, None),
                            TIANTING_SHOUT_TEXT_DEFAULT)


def save_tianting_shout_text(text):
    """保存天庭降妖喊话内容（去空白/截断，空恢复默认），返回生效内容。"""
    value = _norm_shout_text(text, TIANTING_SHOUT_TEXT_DEFAULT)
    role_settings.set_value(_TIANTING_SHOUT_TEXT_KEY, value)
    return {"status": "success", "text": value}


def load_tianting_auto_kick_away():
    """读取天庭降妖暂离超时自动请离开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_AUTO_KICK_AWAY_KEY, True))


def save_tianting_auto_kick_away(on):
    """保存天庭降妖暂离超时自动请离开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_AUTO_KICK_AWAY_KEY, bool(on))
    return {"status": "success"}


def load_tianting_kick_away_minutes():
    """读取天庭降妖暂离超时（分钟，首次默认 5）。"""
    return _load_kick_away_minutes(_TIANTING_KICK_AWAY_MINUTES_KEY)


def save_tianting_kick_away_minutes(value):
    """保存天庭降妖暂离超时（1~60 分钟），返回操作结果。"""
    return _save_kick_away_minutes(_TIANTING_KICK_AWAY_MINUTES_KEY, value)


def load_tianting_auto_wuyi():
    """读取天庭降妖自动巫医开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_AUTO_WUYI_KEY, True))


def save_tianting_auto_wuyi(on):
    """保存天庭降妖自动巫医开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_AUTO_WUYI_KEY, bool(on))
    return {"status": "success"}


def load_tianting_wuyi_interval():
    """读取天庭降妖自动巫医间隔（轮，首次默认 1——每轮 6 次接取/战斗，
    每轮巫医一次与阿三历练每 5 场同档；可按需调大）。"""
    try:
        value = int(role_settings.get(_TIANTING_WUYI_INTERVAL_KEY, 1))
    except (TypeError, ValueError):
        value = 1
    return max(_WUYI_INTERVAL_MIN, min(_WUYI_INTERVAL_MAX, value))


def save_tianting_wuyi_interval(value):
    """保存天庭降妖自动巫医间隔（1~90 轮），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_WUYI_INTERVAL_MIN <= value <= _WUYI_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_TIANTING_WUYI_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_tianting_auto_repair():
    """读取天庭降妖自动修理装备开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_AUTO_REPAIR_KEY, True))


def save_tianting_auto_repair(on):
    """保存天庭降妖自动修理装备开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_AUTO_REPAIR_KEY, bool(on))
    return {"status": "success"}


def load_tianting_repair_interval():
    """读取天庭降妖自动修理间隔（场战斗，首次默认 30）。"""
    try:
        value = int(role_settings.get(_TIANTING_REPAIR_INTERVAL_KEY,
                                      _REPAIR_INTERVAL_DEFAULT))
    except (TypeError, ValueError):
        value = _REPAIR_INTERVAL_DEFAULT
    return max(_REPAIR_INTERVAL_MIN, min(_REPAIR_INTERVAL_MAX, value))


def save_tianting_repair_interval(value):
    """保存天庭降妖自动修理间隔（1~999 场），返回操作结果。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return {"status": "error", "msg": "INVALID_INTERVAL"}
    if not (_REPAIR_INTERVAL_MIN <= value <= _REPAIR_INTERVAL_MAX):
        return {"status": "error", "msg": "OUT_OF_RANGE"}
    role_settings.set_value(_TIANTING_REPAIR_INTERVAL_KEY, value)
    return {"status": "success", "interval": value}


def load_tianting_tab_group():
    """读取天庭降妖组号专用开关（首次默认开启）。"""
    return bool(role_settings.get(_TIANTING_TAB_GROUP_KEY, True))


def save_tianting_tab_group(on):
    """保存天庭降妖组号专用开关，返回操作结果。"""
    role_settings.set_value(_TIANTING_TAB_GROUP_KEY, bool(on))
    return {"status": "success"}


# ---- 战斗设置（人物/召唤兽默认战斗动作，UI 单选项，角色设置持久化） ----
# 人物：技能面板 3 行 × 5 列共 15 格 + 攻击/防御/捕捉/逃跑/无
CHAR_BATTLE_ACTIONS = ([f"技能{r}-{c}" for r in range(1, 4) for c in range(1, 6)]
                       + ["攻击", "防御", "捕捉", "逃跑", "无"])
# 召唤兽：技能 6 格 + 攻击/防御/逃跑/无（召唤兽不能捕捉）
BEAST_BATTLE_ACTIONS = [f"技能{i}" for i in range(1, 7)] + ["攻击", "防御", "逃跑", "无"]
_BATTLE_KEYS = {"char": "battle_char_action", "beast": "battle_beast_action"}
_DEFAULT_BATTLE = {"char": "技能3-5", "beast": "攻击"}


def load_battle_actions():
    """读取人物与召唤兽的默认战斗动作（首次默认攻击）。"""
    result = {}
    for name, key in _BATTLE_KEYS.items():
        options = CHAR_BATTLE_ACTIONS if name == "char" else BEAST_BATTLE_ACTIONS
        value = role_settings.get(key, _DEFAULT_BATTLE[name])
        result[name] = value if value in options else _DEFAULT_BATTLE[name]
    return result


def save_battle_action(target, value):
    """保存人物/召唤兽的默认战斗动作，返回操作结果。"""
    if target not in _BATTLE_KEYS:
        return {"status": "error", "msg": "INVALID_TARGET"}
    options = CHAR_BATTLE_ACTIONS if target == "char" else BEAST_BATTLE_ACTIONS
    if value not in options:
        return {"status": "error", "msg": "INVALID_VALUE"}
    role_settings.set_value(_BATTLE_KEYS[target], value)
    return {"status": "success"}


# ---- 组号成员战斗动作（按账号 ID 持久化，组号设置面板编辑） ----
# 存当前队长角色 data/<角色ID>/state.json：{账号ID: {"char":..., "beast":...}}
# 账号 ID 来自 Tab 标题「（ID：账号）」。只增改不删——队员换队长/队伍
# 变动后旧账号设置保留（用户 2026-11-07 需求）；2026-11-11 起按队长
# 角色隔离，切换队长账号后各自一套。
_GROUP_ACTIONS_KEY = "group_member_actions"
# 组号识别状态（任务进程启动检查写入，面板「组号」侧边栏入口显隐信号）：
# 面板昵称可读且确认到 ≥1 名在队伍中的队员 Tab = 是组号 → True；可读且
# 0 名 = 非组号（Tab ≥2 但队伍里没有这些账号的角色）→ False；读不到不写
# （保留上次状态，宽松）。主进程读此键 + 组号开关 + 当前窗口已登录
# Tab ≥2 决定入口显隐（用户 2026-11-07 需求：识别到是组号才展示）。
_GROUP_DETECTED_KEY = "group_detected"
# 最近一次队伍检查快照（任务进程启动检查 / 组号页「检查当前队伍」写入）：
# 组号页打开时自动展示上次确认的队长与在队伍中的队员（此前必须手动点
# 检查才出列表，2026-11-11 用户需求）。只存账号 ID/角色名与时间戳，
# 战斗动作不复制（展示时按账号 ID 读 group_member_actions 实时合并）。
_GROUP_LAST_SCAN_KEY = "group_last_scan"


def load_group_actions():
    """读取全部组号成员战斗动作 {账号ID: {"char":..., "beast":...}}。

    条目缺人物/召唤兽动作或值非法时丢弃（旧数据/手工改坏文件自愈）。
    单号模式不使用本数据；任务进程每次直读当前角色的 state.json。
    """
    data = app_utils.role_state_get(_GROUP_ACTIONS_KEY, None)
    if data is None and not user_data.is_migrated():
        data = KeyValue.get(_GROUP_ACTIONS_KEY, {}) or {}  # 旧版未迁移/单测兜底
    data = data if isinstance(data, dict) else {}
    result = {}
    for aid, entry in data.items():
        if not isinstance(entry, dict):
            continue
        char = entry.get("char")
        beast = entry.get("beast")
        if char not in CHAR_BATTLE_ACTIONS or beast not in BEAST_BATTLE_ACTIONS:
            continue
        result[str(aid)] = {"char": char, "beast": beast}
    return result


def save_group_actions(mapping):
    """保存组号成员战斗动作（合并写入，绝不删已有账号条目）。

    mapping：{账号ID: {"char":..., "beast":...}}（组号设置页当前展示
    的成员整表）。任一值非法即拒绝整单（UI 下拉只出合法值，此为双
    保险）。跨进程合并写（app_utils.kv_save_merged，KeyValue 整文件
    覆写时避免覆盖任务进程刚写入的其他键）。
    """
    if not isinstance(mapping, dict):
        return {"status": "error", "msg": "INVALID_MAPPING"}
    incoming = {}
    for aid, entry in mapping.items():
        if not isinstance(entry, dict):
            return {"status": "error", "msg": "INVALID_ENTRY"}
        char = entry.get("char")
        beast = entry.get("beast")
        if char not in CHAR_BATTLE_ACTIONS or beast not in BEAST_BATTLE_ACTIONS:
            return {"status": "error", "msg": "INVALID_VALUE"}
        incoming[str(aid)] = {"char": char, "beast": beast}
    cur = load_group_actions()
    cur.update(incoming)
    if not app_utils.role_state_set(_GROUP_ACTIONS_KEY, cur):
        return {"status": "error", "msg": "SAVE_FAILED"}
    return {"status": "success"}


def save_group_last_scan(data):
    """保存最近一次队伍检查快照（组号页打开自动展示的数据源）。

    data 为 tab_group.scan_group_members 的返回数据。只存队长与「确认
    在队伍中」的队员（账号 ID/角色名）——不在队伍的账号无论是否设置过
    动作都不进快照（用户 2026-11-11 要求）；战斗动作不复制，展示时按
    账号 ID 实时读 group_member_actions。panel_read=False 不覆盖（面板
    没读到不代表队伍变了，保留上次可用快照）。
    任务进程（启动检查）与主进程（手动检查）共用；跨进程合并写。
    返回快照时间戳（秒）或 None（未保存）。
    """
    if not isinstance(data, dict) or not data.get("panel_read"):
        return None
    leader = data.get("leader")
    leader = leader if isinstance(leader, dict) else {}
    snapshot = {
        "ts": time.time(),
        "leader": {"id": str(leader.get("id") or ""),
                   "name": leader.get("name") or ""},
        "members": [{"id": str(m.get("id") or ""), "name": m.get("name") or ""}
                    for m in data.get("members") or []
                    if isinstance(m, dict) and m.get("in_team") and m.get("id")],
    }
    if not app_utils.role_state_set(_GROUP_LAST_SCAN_KEY, snapshot):
        app_utils.log("[组号] 保存队伍检查快照失败", "WARN")
        return None
    return snapshot["ts"]


def load_group_last_scan():
    """读取最近一次队伍检查快照（当前角色 state.json，跨进程可见）。"""
    snap = app_utils.role_state_get(_GROUP_LAST_SCAN_KEY, None)
    if snap is None and not user_data.is_migrated():
        snap = app_utils.kv_read_fresh(_GROUP_LAST_SCAN_KEY, None)  # 旧版兜底
    return snap if isinstance(snap, dict) else None


def build_group_last_scan_payload():
    """组号页「打开自动展示上次检查」载荷（与手动检查同结构）。

    返回 {"status","ok","info","data"}；data 与 onGroupCheckResult 的
    data 同形（leader/members/panel_read/options + snapshot_ts），成员
    只含快照确认在队伍的队员，动作按账号 ID 实时合并。无快照 ok=False。
    """
    snap = load_group_last_scan()
    leader_snap = snap.get("leader") if isinstance(snap, dict) else None
    if not isinstance(leader_snap, dict) or not leader_snap.get("id"):
        return {"status": "success", "ok": False,
                "info": "暂无队伍检查记录，请点「检查当前队伍」", "data": None}
    saved = load_group_actions()
    lid = str(leader_snap.get("id") or "")
    lentry = saved.get(lid) or {}
    leader = {"id": lid, "name": leader_snap.get("name") or "",
              "char": lentry.get("char"), "beast": lentry.get("beast")}
    members = []
    for m in snap.get("members") or []:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "")
        if not mid:
            continue
        entry = saved.get(mid) or {}
        members.append({"id": mid, "name": m.get("name") or "",
                        "in_team": True,
                        "char": entry.get("char"), "beast": entry.get("beast")})
    ts = snap.get("ts")
    try:
        when = time.strftime("%m-%d %H:%M", time.localtime(float(ts))) \
            if ts else "未知时间"
    except (TypeError, ValueError, OSError):
        when = "未知时间"
    data = {"leader": leader, "members": members, "panel_read": True,
            "options": {"char": CHAR_BATTLE_ACTIONS,
                        "beast": BEAST_BATTLE_ACTIONS},
            "snapshot_ts": ts}
    info = (f"上次检查（{when}）：队长 {leader['name'] or leader['id']}，"
            f"队伍内队员 {len(members)} 名；队伍/账号变化时请重新检查")
    return {"status": "success", "ok": True, "info": info, "data": data}


# ---- 自动使用法门（UI 开关，角色设置持久化，默认关闭；开启后每场
#      战斗第 1 回合操作条出现时先点一次法门坐标再继续配置的战斗
#      操作——坐标标定见 battle.FAMEN_CLICK_POS） ----
_AUTO_FAMEN_KEY = "auto_famen"


def load_auto_famen():
    """读取自动使用法门开关（首次默认关闭）。"""
    return bool(role_settings.get(_AUTO_FAMEN_KEY, False))


def save_auto_famen(on):
    """保存自动使用法门开关，返回操作结果。"""
    role_settings.set_value(_AUTO_FAMEN_KEY, bool(on))
    return {"status": "success"}



# ==================== 消息服务（全局设置，config.json） ====================
# 与「调试信息」同类：全局、不进配置方案、不按角色隔离。通道字段文案与
# 默认值归 app/messages/registry.py（core 不依赖 app）；本模块只负责
# 顶层默认值、深合并（未知键保留）、通用校验与 secret 掩码。
MESSAGE_SERVICE_KEY = "message_service"
MESSAGE_CONFIG_VERSION = 1
MESSAGE_EVENT_KEYS = ("task_start", "task_stop", "task_end",
                      "task_crash", "error", "license_block",
                      "shutdown_start", "shutdown_cancel")
MESSAGE_DEFAULT_EVENTS = {key: True for key in MESSAGE_EVENT_KEYS}
MESSAGE_DEFAULT_CONFIG = {
    "version": MESSAGE_CONFIG_VERSION,
    "enabled": False,
    "notify_online": False,   # 服务上线提示默认关闭（避免每次开机噪音）
    "events": dict(MESSAGE_DEFAULT_EVENTS),
    "channels": {},
}
MESSAGE_SECRET_FIELD_KEYS = frozenset({"token"})
MESSAGE_CAPTURE_COOLDOWN = 3.0
MESSAGE_CHAT_IDS_MAX = 50
MESSAGE_POLL_TIMEOUT_DEFAULT = 20
MESSAGE_POLL_TIMEOUT_RANGE = (5, 50)
_MESSAGE_MASK_PREFIX = "****"


def mask_secret(value):
    """secret 掩码：仅保留尾 4 位；空值返回空串。"""
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return _MESSAGE_MASK_PREFIX
    return _MESSAGE_MASK_PREFIX + text[-4:]


def _message_deep_merge(base, patch):
    """递归深合并：未知键（含未知通道/通道内未来字段）原样保留。"""
    out = dict(base) if isinstance(base, dict) else {}
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _message_deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _message_merge_defaults(raw):
    """补顶层默认值并归一化布尔/事件表；channels 由通道注册表补默认。"""
    cfg = _message_deep_merge(
        MESSAGE_DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})
    cfg["version"] = MESSAGE_CONFIG_VERSION
    cfg["enabled"] = _as_bool(cfg.get("enabled", False))
    cfg["notify_online"] = _as_bool(cfg.get("notify_online", False))
    events = cfg.get("events") if isinstance(cfg.get("events"), dict) else {}
    cfg["events"] = {**MESSAGE_DEFAULT_EVENTS,
                     **{key: _as_bool(value) for key, value in events.items()}}
    if not isinstance(cfg.get("channels"), dict):
        cfg["channels"] = {}
    return cfg


def _message_strip_masked(base, patch):
    """UI 回写的掩码占位（****xxxx）一律不写盘：有旧值保留旧值。

    真实 token 形如「数字:字母数字」，不会以 **** 开头；空串仍表示
    显式清空（不受影响）。
    """
    if not isinstance(patch, dict):
        return {}
    out = {}
    for key, value in patch.items():
        old = base.get(key) if isinstance(base, dict) else None
        if key in MESSAGE_SECRET_FIELD_KEYS and isinstance(value, str) \
                and value.startswith(_MESSAGE_MASK_PREFIX):
            continue
        if isinstance(value, dict) and isinstance(old, dict):
            out[key] = _message_strip_masked(old, value)
        else:
            out[key] = value
    return out


def _message_normalize_chat_ids(value):
    """chat_ids 归一化：数字 ID（可负数群）、去重、上限 50；空串清空。"""
    if value is None:
        items = []
    elif isinstance(value, str):
        items = re.split(r"[\r\n,，]+", value)
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        raise ValueError("chat_ids 格式无效")
    result, seen = [], set()
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        if not re.fullmatch(r"-?\d+", text) or text == "0":
            raise ValueError(f"chat_id 格式无效：{text}（只支持数字 ID，"
                             f"可用 @userinfobot 查询）")
        seen.add(text)
        result.append(text)
    if len(result) > MESSAGE_CHAT_IDS_MAX:
        raise ValueError(f"chat_ids 最多 {MESSAGE_CHAT_IDS_MAX} 个")
    return result


def _message_normalize_proxy(value):
    """代理地址：仅 http/https；缺 scheme 自动补 http://。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("代理地址无效：仅支持 http:// 或 https://（SOCKS 暂不支持）")
    return text


def _sanitize_message_config(cfg):
    """校验并归一化已知通道字段；未知通道/未知字段原样保留、不校验。"""
    channels = cfg.get("channels")
    if not isinstance(channels, dict):
        raise ValueError("channels 格式无效")
    for name, channel in channels.items():
        if not isinstance(channel, dict):
            raise ValueError(f"通道 {name} 配置格式无效")
        if "enabled" in channel:
            channel["enabled"] = _as_bool(channel["enabled"])
        if "token" in channel:
            token = str(channel.get("token") or "").strip()
            if any(ch.isspace() for ch in token):
                raise ValueError("Bot Token 不应包含空格")
            channel["token"] = token
        if "chat_ids" in channel:
            channel["chat_ids"] = _message_normalize_chat_ids(
                channel["chat_ids"])
        if "proxy" in channel:
            channel["proxy"] = _message_normalize_proxy(channel["proxy"])
        if "poll_timeout" in channel:
            try:
                value = int(channel["poll_timeout"])
            except (TypeError, ValueError):
                value = MESSAGE_POLL_TIMEOUT_DEFAULT
            channel["poll_timeout"] = max(
                MESSAGE_POLL_TIMEOUT_RANGE[0],
                min(MESSAGE_POLL_TIMEOUT_RANGE[1], value))
        if "photo_original" in channel:
            channel["photo_original"] = _as_bool(channel["photo_original"])


def load_message_config():
    """读取消息服务配置（原始值，含真实 token；UI 展示前须 mask）。"""
    return _message_merge_defaults(
        app_utils.kv_read_fresh(MESSAGE_SERVICE_KEY, None))


def merge_message_config(patch):
    """纯函数：当前配置 + patch 深合并、掩码回填、校验；不写盘。

    供「验证通道」用表单当前值（可未保存）直接验证；校验失败抛 ValueError。
    """
    base = load_message_config()
    safe = _message_strip_masked(base, patch if isinstance(patch, dict) else {})
    merged = _message_deep_merge(base, safe)
    merged["version"] = MESSAGE_CONFIG_VERSION
    _sanitize_message_config(merged)
    return merged


def save_message_config(patch):
    """深合并保存（锁内重读→合并→校验→写）；未知键保留。

    返回 {"status":"success","config":<raw merged>} 或
    {"status":"error","msg":...}；空串 token 表示显式清空。
    """
    if not isinstance(patch, dict):
        return {"status": "error", "msg": "配置格式无效"}
    holder = {}

    def _update(current):
        base = _message_merge_defaults(current)
        safe = _message_strip_masked(base, patch)
        merged = _message_deep_merge(base, safe)
        merged["version"] = MESSAGE_CONFIG_VERSION
        _sanitize_message_config(merged)
        holder["config"] = merged
        return merged

    try:
        app_utils.kv_update_merged(MESSAGE_SERVICE_KEY, _update)
    except ValueError as e:
        return {"status": "error", "msg": str(e)}
    return {"status": "success", "config": holder["config"]}


def mask_message_config(cfg):
    """UI 展示副本：secret 字段只显示 ****+尾 4 位。"""
    def walk(node):
        if isinstance(node, dict):
            out = {}
            for key, value in node.items():
                if key in MESSAGE_SECRET_FIELD_KEYS and isinstance(value, str):
                    out[key] = mask_secret(value)
                else:
                    out[key] = walk(value)
            return out
        if isinstance(node, list):
            return [walk(value) for value in node]
        return node

    return walk(cfg)
