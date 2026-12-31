"""自定义网页控制窗口：任务启动/停止、页面设置与配置、独立吸附日志窗口。

ControlWindow 基于 WebWindow（pywebview），页面为 res/ui/control_window.html，
是应用主窗口；日志直接展示在面板内「运行日志」抽屉（2026-11 起不再使用
独立吸附日志窗）。先 prepare() 创建窗口，再 show() 进入阻塞式 GUI 事件
循环（webview.start 由主线程执行，配合 Runtime.wait 驻留线程防程序自行退出）。

页面结构（2026-11 重设计 + 2026-12-29 方案胶囊，见 docs/ui-redesign.md）：
- 顶栏：窗口胶囊 + 方案胶囊（任何页面常驻，菜单切换 +「管理方案…」弹窗）+
  多开管理 + 启动/停止主按钮（F11 老板键提示）
- 侧边导航：运行看板（状态印章/任务队列/日志抽屉）/ 任务（选择+次数+
  各任务专属设置）/ 设置（通用+血蓝阈值+战斗动作）/ 系统（环境/授权）/
  诊断（验证工具，调试信息开启时显示）
- 看板运行状态：任务子进程写悬浮层状态文件（结构化 status 字段），
  本窗口 get_runtime_status 直读，与调试信息开关无关

功能约定：
- 启动/停止：桥接调用 TaskManager 启停任务子进程（升级强杀保证线程全清）
- 关闭（X）：取消关闭并隐藏到托盘（_on_closing），任务继续运行；
  真正退出须先 close_window() 放行（_real_close），否则窗口永不销毁
- 调试信息开关：控制游戏窗口悬浮层（任务侧读取）与「诊断」导航显隐；
  「显示与调试」卡片发行版默认隐藏（诊断入口随之不展示），在「系统页-
  关于」连点版本号 6 次解锁；开关为全局设置（config.json），不进配置方案；
  日志统一展示在面板内「运行日志」抽屉（独立吸附日志窗已于 2026-11 移除）

注意：页面不要自行声明 callPython 函数，使用框架注入的桥接
（window.callPython → call_internal 通道），否则注入会被跳过。
"""
import json
import os
import threading
import time
import webbrowser
import webview
from pathlib import Path
from ascript.windows.system import R
from ascript.windows.ui import WebWindow
from ..device import game  # 游戏窗口查找（绑定/消息服务/组号检查；game 不反向依赖本模块，可顶层导入）
from ..core import app_utils  # KeyValue 合并读写（kv_save_merged/kv_remove_merged）
from ..core import schemes  # 配置方案（多套设置快照切换 + 导入导出）
from ..core import user_data  # 角色数据目录（data/<角色ID>/）
from ..core.license_client import LicenseError  # 雪松授权错误（激活/解绑面板提示）
from . import hotkey  # 老板键（启动/停止按钮文案展示热键名）
from . import updater  # 软件自动更新（清单/下载/覆盖升级）
from . import update_config  # 更新渠道与节流常量
from . import window_chrome  # 无边框窗口原生缩放/最大化钩子
from . import window_registry  # 多窗口注册表（选中行/角色短文案）
from .diagnostics import DiagnosticsMixin, _game_window_clickable  # 诊断页验证工具（P3 拆分）
from .self_check import SelfCheckMixin  # 系统页一键自检（2026-12-04）
from .settings_api import SettingsApiMixin  # 设置保存表驱动方法（P3 拆分）
from .message_api import MessageApiMixin  # 消息服务面板 API（P3 拆分）
from .scheme_api import SchemeApiMixin  # 配置方案面板 API（P3 拆分）
from .fleet_api import FleetApiMixin  # 多窗口舰队看板 API（2026-11-22）
from .lan_api import LanApiMixin  # 局域网统一管理（2026-12-24；关闭时不构造服务）
from .messages.service import MessageService  # 消息服务编排
from .auto_shutdown import AutoShutdownController  # 自动收尾（退出游戏 / 关机）
from ..core.settings import load_message_config
from .. import __version__  # 版本号唯一来源（src/__init__.py，面板关于/侧边栏展示）

from ..device.binding import bound_short_label
from ..device.progress import task_progress_summary
from ..core.settings import (
    ENV_ADAPT_RES, ENV_THEME, _GROUP_DETECTED_KEY, _as_bool,
    build_group_last_scan_payload, load_auto_famen, load_auto_refill, load_battle_actions,
    load_battle_only_auto_rejoin, load_battle_only_fuben_agree, load_battle_only_hezi,
    load_clear_screen, load_debug_overlay,
    load_debug_ui_unlocked, load_high_perf, load_kicked_detect, load_selected_modes, load_silent_mode,
    load_task_counts, load_thresholds, load_ui_always_on_top, load_ui_sidebar_collapsed, load_ui_theme, load_update_auto_check, load_update_feed_url,
    load_lan_service_enabled,
    load_give_honor_high_first,
    load_sanbaihuan_courtyard_craft, load_sanbaihuan_lingli_craft,
    load_sanbaihuan_craft_fail_end,
    load_update_last_check, load_update_skipped_version, load_use_sheyaoxiang,
    load_wubei_auto_create_team, load_wubei_auto_kick_away, load_wubei_kick_away_minutes,
    load_wubei_auto_rejoin, load_wubei_auto_repair, load_wubei_auto_wuyi, load_wubei_check_team,
    load_wubei_hezi, load_wubei_kuimulang_switch, load_wubei_manual_nav,
    load_wubei_force_manual,
    load_wubei_repair_interval,
    load_wubei_shout_switch, load_wubei_shout_text, load_wubei_tab_group, load_wubei_wuyi_interval,
    load_wubei_team_wait_timeout_switch, load_wubei_team_wait_timeout_minutes,
    load_wubei_team_wait_deadline_switch, load_wubei_team_wait_deadline_time,
    load_wuhuan_vitality_continue, load_kezhan_vitality_continue,
    load_xiuluo_auto_create_team, load_xiuluo_auto_rejoin,
    load_xiuluo_auto_kick_away, load_xiuluo_kick_away_minutes, load_xiuluo_auto_repair,
    load_xiuluo_auto_wuyi, load_xiuluo_check_team, load_xiuluo_hezi, load_xiuluo_repair_interval,
    load_xiuluo_settings, load_xiuluo_shout_switch, load_xiuluo_shout_text, load_xiuluo_tab_group,
    load_xiuluo_manual_nav, load_xiuluo_force_manual,
    load_xiuluo_team_wait_timeout_switch, load_xiuluo_team_wait_timeout_minutes,
    load_xiuluo_team_wait_deadline_switch, load_xiuluo_team_wait_deadline_time,
    load_xiuluo_wuyi_interval, load_zhongzu_auto_create_team, load_zhongzu_auto_rejoin,
    load_zhongzu_auto_repair, load_zhongzu_auto_wuyi, load_zhongzu_check_team,
    load_zhongzu_repair_interval, load_zhongzu_shout_switch, load_zhongzu_shout_text,
    load_zhongzu_tab_group, load_zhongzu_wuyi_interval,
    load_zhuagui_auto_create_team, load_zhuagui_auto_kick_away,
    load_zhuagui_auto_rejoin, load_zhuagui_auto_repair, load_zhuagui_auto_wuyi,
    load_zhuagui_check_team, load_zhuagui_kick_away_minutes,
    load_zhuagui_repair_interval,
    load_zhuagui_settings, load_zhuagui_shout_switch, load_zhuagui_shout_text,
    load_zhuagui_tab_group, load_zhuagui_wuyi_interval,
    load_guiwang_auto_create_team, load_guiwang_auto_kick_away,
    load_guiwang_auto_rejoin, load_guiwang_auto_repair, load_guiwang_auto_wuyi,
    load_guiwang_check_team, load_guiwang_kick_away_minutes,
    load_guiwang_manual_nav, load_guiwang_repair_interval,
    load_guiwang_settings, load_guiwang_shout_switch, load_guiwang_shout_text,
    load_guiwang_tab_group, load_guiwang_wuyi_interval,
    load_lilian_auto_create_team, load_lilian_auto_kick_away,
    load_lilian_auto_rejoin, load_lilian_auto_repair, load_lilian_auto_wuyi,
    load_lilian_check_team, load_lilian_kick_away_minutes,
    load_lilian_repair_interval,
    load_lilian_settings, load_lilian_shout_switch, load_lilian_shout_text,
    load_lilian_tab_group, load_lilian_wuyi_interval,
    load_tianting_auto_create_team, load_tianting_auto_kick_away,
    load_tianting_auto_rejoin, load_tianting_auto_repair, load_tianting_auto_wuyi,
    load_tianting_check_team, load_tianting_kick_away_minutes,
    load_tianting_repair_interval,
    load_tianting_settings, load_tianting_shout_switch, load_tianting_shout_text,
    load_tianting_tab_group, load_tianting_wuyi_interval,
    save_group_actions, save_group_last_scan,
    save_ui_always_on_top,
    save_update_auto_check, save_update_last_check, save_update_skipped_version,
)  # 本模块实际使用；测试请直接从 core.settings 导入
# 注意：方法按各自所在模块的全局名解析——60 个 save_* 在 settings_api
# （转发 settings_module），消息/方案方法在 message_api/scheme_api。
# 测试 patch 时须 patch 对应 mixin 模块或 core.settings；patch 本模块的
# 同名导入不会再影响这些方法。

# 无边框窗口加载底色：与页面 CSS --bg 保持一致（日间晴窗天光 / 夜间冷调石墨）
_WINDOW_BG = {"light": "#EDF1F5", "dark": "#0B0F15"}
# 主窗口最小尺寸（逻辑像素）：create_window min_size 与页面边缘缩放共用
_MIN_WINDOW_SIZE = (600, 480)
# 页面边缘拖动缩放的 WebView2 快通道函数名（edgechromium.js_bridge_call 拦截）
_WINDOW_RESIZE_BRIDGE = "appWindowResize"


class _ApiBridge:
    """JS 与 Python 之间的 API 桥接，与 WebWindow 内部实现保持一致。"""

    def __init__(self, funcs):
        self._funcs = funcs

    def call_internal(self, func_name, args):
        f = self._funcs.get(func_name)
        if not f:
            return None
        try:
            return f(*args)
        except Exception as e:
            print(f"Error calling {func_name}: {e}")
            return None

class _ControlMessageHost:
    """消息服务的主进程能力注入（service 不 import UI/device）。"""

    def __init__(self, cw):
        self._cw = cw

    def is_running(self, role=None):
        # 多窗口：消息命令默认作用于选中窗口；/start /stop /status /task
        # 加 all（或「全部」）时作用于全部窗口。
        rid = role or window_registry.selected_role() or user_data.current_role_id()
        return self._cw._tm.is_running(rid)

    def runtime_status(self):
        return self._cw.get_runtime_status()

    def task_progress(self):
        return task_progress_summary()

    def identity(self):
        return bound_short_label() or ""

    def capture(self):
        return self._cw._message_capture()

    def log_tail(self, n):
        return self._cw._message_log_tail(n)

    def game_window_present(self):
        """游戏主窗口是否在场（/exitgame 游戏未启动时直接返回，免二次确认）。"""
        return game.find_main_window() is not None

    def exit_game(self, progress=None):
        return self._cw._message_exit_game(progress)

    # ---- 控制指令（/schemes /switch /start /stop）----
    # 一律转调控制窗口同类入口，与面板按钮共用同一套护栏：切方案走
    # switch_scheme（任务运行中拒绝）、启动走 start_task（授权校验 +
    # 窗口绑定对齐）、停止走 stop_task。

    def list_schemes(self):
        return self._cw.get_schemes()

    def switch_scheme(self, name):
        result = self._cw.switch_scheme(name)
        if isinstance(result, dict) and result.get("status") == "success":
            # 远程切换后面板设置已整体替换：推一次全量刷新（与页面下拉
            # 切换成功后的 syncInitData 一致），避免面板显示旧方案设置
            try:
                if self._cw.webview_instance:
                    self._cw.webview_instance.evaluate_js(
                        "if(window.syncInitData){window.syncInitData();}")
            except Exception:
                pass
        return result

    def start_task(self):
        return self._cw.start_task()

    def stop_task(self):
        """停止选中窗口（/stop 默认；/stop all 走 stop_all）。

        多窗口语义对称：/start、/stop、/status、/task 默认都只作用于
        选中窗口；arg=all/全部 时作用于全部窗口（2026-11-22）。
        """
        rid = window_registry.selected_role()
        if not rid:
            return {"status": "error", "msg": "未选择窗口"}
        return self._cw.stop_window(rid)

    def start_all(self):
        return self._cw.start_all()

    def stop_all(self):
        return self._cw.stop_all()

    def select_window(self, role_id, hwnd=None):
        """切换当前窗口（/window）：选中后推面板全量跟随（Tab/任务/设置等）。"""
        result = self._cw.select_window(role_id, hwnd)
        if isinstance(result, dict) and result.get("status") == "success":
            try:
                if self._cw.webview_instance:
                    self._cw.webview_instance.evaluate_js(
                        "if(window.onRemoteWindowSelected){"
                        "window.onRemoteWindowSelected();}")
            except Exception:
                pass
        return result

    def is_any_running(self):
        """是否有任意窗口任务在跑（/stop all 的前置检查）。"""
        return self._cw._tm.is_running()

    def is_fleet_starting(self):
        """「全部启动」后台线程是否在途（/stop all 需要一并取消）。"""
        return self._cw.is_fleet_starting()

    def fleet_state(self):
        """多窗口行数据（/status all、/task all 用；含逐窗口运行态与进度）。"""
        return self._cw.get_fleet_state()

    def disband_team(self):
        return self._cw._message_disband()

    def shout(self, text=""):
        return self._cw._message_shout(text)

class ControlWindow(SelfCheckMixin, DiagnosticsMixin, SettingsApiMixin,
                     MessageApiMixin, SchemeApiMixin, FleetApiMixin,
                     LanApiMixin, WebWindow):
    """应用主窗口：任务启动/停止、配置页面；日志展示在面板内日志抽屉。

    启停通过桥接调用 TaskManager（任务子进程管理），状态与日志由
    TaskManager 回调推送（sync_status / add_logs → 面板看板日志抽屉）。
    """

    def __init__(self, tm, title="啄木鸟", license_info=None, license_gate=None,
                 license_client=None):
        super().__init__(R.ui("control_window.html"))
        self._tm = tm
        self._title = title
        # 启动任务前授权校验（main 注入的闭包：本地验签 + 在线心跳，返回
        # {"ok", "msg", "info"}）；启动按钮与老板键共用 start_task 入口
        self._license_gate = license_gate
        # 雪松授权客户端（面板「激活卡密 / 解绑」按钮直接调用）
        self._license_client = license_client
        self._start_lock = threading.Lock()  # 校验+启动整体串行（按钮/老板键并发防双启）
        # 标题栏/任务栏只显示软件名（2026-12-29 用户要求去掉当前绑定角色；
        # 绑定角色由顶栏窗口胶囊与运行看板展示）
        self._window_title = title
        self._visible = True  # 启动时直接可见
        self._real_close = threading.Event()  # 置位后 X/销毁真正放行（退出路径）
        # 无边框自绘标题栏：外框/原生缩放钩子（loaded 后安装）与期望客户区尺寸
        self._win_chrome = None
        self._win_chrome_box = None
        self._win_initial_size = (720, 560)
        self._win_pinned = False  # 钉在前台（窗口置顶）状态，全局 UI 偏好持久化
        self._verifying = False  # 修罗回程验证进行中标记（防连点）
        self._self_check_running = False  # 系统页一键自检进行中标记（防连点）
        self._map_nav_running = False  # 诊断-地图导航线程进行中标记（中断按钮用）
        self._group_checking = False  # 组号设置页「检查当前队伍」进行中标记（防连点）
        self._scheme_dialog_busy = False  # 方案导入导出文件对话框在途标记（防连点）
        self._pending_import = None  # 待确认的导入（{"name", "settings"}；同名冲突时挂起）
        self._license_info = license_info or {}  # 授权信息（高级设置-授权信息展示）
        self._panel_ready = False  # 页面首屏就绪标记（get_init_data 首次回调置位）
        self._pending_logs = []  # 页面就绪前的日志暂存（首屏加载补投抽屉）
        # 消息服务（构造只读配置，不启线程；prepare() 建窗后 start）
        self._capture_lock = threading.Lock()  # /capture 串行（主进程内）
        # 消息侧游戏操作串行（/exitgame、/disband、/shout 互斥——都会操作
        # 队伍面板/聊天输入，交错执行会打乱面板状态或输入内容）
        self._game_op_lock = threading.Lock()
        self._message_service = MessageService(
            host=_ControlMessageHost(self),
            config=load_message_config(),
            log=self._message_log)
        # 局域网统一管理服务：默认关闭；开启时在 prepare()/切换开关时惰性创建
        self._lan_service = None
        # 自动收尾编排（后台线程在 prepare 中启动；全局设置，不进配置方案）
        self._auto_shutdown = AutoShutdownController(self._tm, self)
        # 软件更新状态（后台检查/手动检查/下载/应用共用；页面经
        # get_init_data 或 onUpdateState 回调恢复）
        self._update_state = {"status": "idle", "current": __version__,
                              "progress": None, "error": "",
                              "manifest": None}
        self._update_lock = threading.RLock()
        self._update_apply_started = False  # 更新助手已拉起（防重复启动）
        self._update_last_result = None  # 上次升级结果（首屏展示一次）
        try:
            self._update_last_result = updater.read_last_result()
        except Exception:
            self._update_last_result = None
        self.expose(self.get_init_data)
        self.expose(self.save_task_modes)
        self.expose(self.save_task_count)
        self.expose(self.get_task_progress)
        self.expose(self.get_task_stats)
        self.expose(self.clear_task_stats)
        self.expose(self.save_use_sheyaoxiang)
        self.expose(self.save_give_honor_high_first)
        self.expose(self.save_sanbaihuan_courtyard_craft)
        self.expose(self.save_sanbaihuan_lingli_craft)
        self.expose(self.save_sanbaihuan_craft_fail_end)
        self.expose(self.save_threshold)
        self.expose(self.save_battle_action)
        self.expose(self.save_xiuluo_min)
        self.expose(self.save_xiuluo_races)
        self.expose(self.save_wuhuan_vitality_continue)
        self.expose(self.save_kezhan_vitality_continue)
        self.expose(self.save_xiuluo_hezi)
        self.expose(self.save_xiuluo_check_team)
        self.expose(self.save_xiuluo_manual_nav)
        self.expose(self.save_xiuluo_force_manual)
        self.expose(self.save_xiuluo_auto_create_team)
        self.expose(self.save_xiuluo_auto_rejoin)
        self.expose(self.save_xiuluo_auto_kick_away)
        self.expose(self.save_xiuluo_kick_away_minutes)
        self.expose(self.save_xiuluo_auto_wuyi)
        self.expose(self.save_xiuluo_wuyi_interval)
        self.expose(self.save_xiuluo_auto_repair)
        self.expose(self.save_xiuluo_repair_interval)
        self.expose(self.save_xiuluo_tab_group)
        self.expose(self.save_xiuluo_team_wait_timeout_switch)
        self.expose(self.save_xiuluo_team_wait_timeout_minutes)
        self.expose(self.save_xiuluo_team_wait_deadline_switch)
        self.expose(self.save_xiuluo_team_wait_deadline_time)
        self.expose(self.group_check_team)
        self.expose(self.group_last_scan)
        self.expose(self.group_save_actions)
        self.expose(self.get_group_state)
        self.expose(self.get_role_info)
        self.expose(self.save_high_perf)
        self.expose(self.save_auto_refill)
        self.expose(self.save_clear_screen)
        self.expose(self.save_silent_mode)
        self.expose(self.save_kicked_detect)
        self.expose(self.save_wubei_hezi)
        self.expose(self.save_wubei_check_team)
        self.expose(self.save_wubei_auto_create_team)
        self.expose(self.save_wubei_auto_rejoin)
        self.expose(self.save_wubei_auto_kick_away)
        self.expose(self.save_wubei_kick_away_minutes)
        self.expose(self.save_battle_only_auto_rejoin)
        self.expose(self.save_battle_only_fuben_agree)
        self.expose(self.save_battle_only_hezi)
        self.expose(self.save_wubei_shout_switch)
        self.expose(self.save_wubei_shout_text)
        self.expose(self.save_wubei_auto_wuyi)
        self.expose(self.save_wubei_wuyi_interval)
        self.expose(self.save_wubei_auto_repair)
        self.expose(self.save_wubei_repair_interval)
        self.expose(self.save_wubei_kuimulang_switch)
        self.expose(self.save_wubei_manual_nav)
        self.expose(self.save_wubei_force_manual)
        self.expose(self.save_wubei_tab_group)
        self.expose(self.save_wubei_team_wait_timeout_switch)
        self.expose(self.save_wubei_team_wait_timeout_minutes)
        self.expose(self.save_wubei_team_wait_deadline_switch)
        self.expose(self.save_wubei_team_wait_deadline_time)
        self.expose(self.save_zhongzu_check_team)
        self.expose(self.save_zhongzu_auto_create_team)
        self.expose(self.save_zhongzu_auto_rejoin)
        self.expose(self.save_zhongzu_shout_switch)
        self.expose(self.save_zhongzu_shout_text)
        self.expose(self.save_zhongzu_auto_wuyi)
        self.expose(self.save_zhongzu_wuyi_interval)
        self.expose(self.save_zhongzu_auto_repair)
        self.expose(self.save_zhongzu_repair_interval)
        self.expose(self.save_zhongzu_tab_group)
        self.expose(self.save_zhuagui_check_team)
        self.expose(self.save_zhuagui_auto_create_team)
        self.expose(self.save_zhuagui_auto_rejoin)
        self.expose(self.save_zhuagui_shout_switch)
        self.expose(self.save_zhuagui_shout_text)
        self.expose(self.save_zhuagui_auto_kick_away)
        self.expose(self.save_zhuagui_kick_away_minutes)
        self.expose(self.save_zhuagui_min)
        self.expose(self.save_zhuagui_auto_wuyi)
        self.expose(self.save_zhuagui_wuyi_interval)
        self.expose(self.save_zhuagui_auto_repair)
        self.expose(self.save_zhuagui_repair_interval)
        self.expose(self.save_zhuagui_tab_group)
        self.expose(self.save_guiwang_check_team)
        self.expose(self.save_guiwang_auto_create_team)
        self.expose(self.save_guiwang_auto_rejoin)
        self.expose(self.save_guiwang_shout_switch)
        self.expose(self.save_guiwang_shout_text)
        self.expose(self.save_guiwang_auto_kick_away)
        self.expose(self.save_guiwang_kick_away_minutes)
        self.expose(self.save_guiwang_min)
        self.expose(self.save_guiwang_auto_wuyi)
        self.expose(self.save_guiwang_wuyi_interval)
        self.expose(self.save_guiwang_auto_repair)
        self.expose(self.save_guiwang_repair_interval)
        self.expose(self.save_guiwang_tab_group)
        self.expose(self.save_guiwang_manual_nav)
        self.expose(self.save_lilian_check_team)
        self.expose(self.save_lilian_auto_create_team)
        self.expose(self.save_lilian_auto_rejoin)
        self.expose(self.save_lilian_shout_switch)
        self.expose(self.save_lilian_shout_text)
        self.expose(self.save_lilian_auto_kick_away)
        self.expose(self.save_lilian_kick_away_minutes)
        self.expose(self.save_lilian_min)
        self.expose(self.save_lilian_auto_wuyi)
        self.expose(self.save_lilian_wuyi_interval)
        self.expose(self.save_lilian_auto_repair)
        self.expose(self.save_lilian_repair_interval)
        self.expose(self.save_lilian_tab_group)
        self.expose(self.save_tianting_check_team)
        self.expose(self.save_tianting_auto_create_team)
        self.expose(self.save_tianting_auto_rejoin)
        self.expose(self.save_tianting_shout_switch)
        self.expose(self.save_tianting_shout_text)
        self.expose(self.save_tianting_auto_kick_away)
        self.expose(self.save_tianting_kick_away_minutes)
        self.expose(self.save_tianting_min)
        self.expose(self.save_tianting_auto_wuyi)
        self.expose(self.save_tianting_wuyi_interval)
        self.expose(self.save_tianting_auto_repair)
        self.expose(self.save_tianting_repair_interval)
        self.expose(self.save_tianting_tab_group)
        self.expose(self.save_xiuluo_shout_switch)
        self.expose(self.save_xiuluo_shout_text)
        self.expose(self.save_debug_overlay)
        self.expose(self.save_debug_ui_unlocked)
        self.expose(self.save_auto_famen)
        self.expose(self.save_ui_theme)
        self.expose(self.save_ui_sidebar_collapsed)
        # 自绘标题栏窗口控制（无边框窗口：最小化/最大化切换/关闭到托盘/拖动/贴靠/系统菜单）
        self.expose(self.window_minimize)
        self.expose(self.window_toggle_maximize)
        self.expose(self.window_hide_to_tray)
        self.expose(self.window_move)
        self.expose(self.window_resize_rect)
        self.expose(self.window_snap)
        self.expose(self.window_system_menu)
        self.expose(self.window_set_pinned)
        self.expose(self.start_task)
        self.expose(self.stop_task)
        self.expose(self.verify_xiuluo_return)
        self.expose(self.verify_xiuluo_claim)
        self.expose(self.verify_xiuluo_wuyi)
        self.expose(self.verify_xiuluo_tab_wuyi)
        self.expose(self.verify_xiuluo_repair)
        self.expose(self.verify_xiuluo_tab_repair)
        self.expose(self.verify_xiuluo_claim_silent)
        self.expose(self.verify_xiuluo_wuyi_silent)
        self.expose(self.verify_xiuluo_return_silent)
        self.expose(self.verify_wubei_claim)
        self.expose(self.verify_wubei_return)
        self.expose(self.verify_zhongzu_claim)
        self.expose(self.verify_tianting_claim)
        self.expose(self.verify_tianting_wuyi)
        self.expose(self.verify_wubei_wuyi)
        self.expose(self.verify_wubei_repair)
        self.expose(self.verify_wubei_tab_repair)
        self.expose(self.verify_wubei_xj)
        self.expose(self.verify_wuhuan_cloth)
        self.expose(self.verify_wuhuan_claim)
        self.expose(self.verify_kezhan_awang)
        self.expose(self.verify_mingwang_claim)
        self.expose(self.verify_mingwang_claim_task)
        self.expose(self.verify_mingwang_claim_renzu)
        self.expose(self.verify_mingwang_claim_mozu)
        self.expose(self.verify_mingwang_claim_xianzu)
        self.expose(self.verify_mingwang_claim_guizu)
        self.expose(self.verify_clear_screen)
        self.expose(self.verify_shout)
        self.expose(self.verify_jiguan)
        self.expose(self.verify_edge_target)
        self.expose(self.verify_position)
        self.expose(self.get_navigate_maps)
        self.expose(self.verify_map_navigate)
        self.expose(self.verify_site_navigate)
        self.expose(self.verify_demon_navigate)
        self.expose(self.verify_xiuluo_task_query)
        self.expose(self.cancel_map_navigate)
        self.expose(self.verify_dialog_detect)
        self.expose(self.verify_apply_panel)
        self.expose(self.verify_bag_item)
        self.expose(self.verify_huafu)
        self.expose(self.verify_team_check)
        self.expose(self.verify_team_create)
        self.expose(self.verify_zuoqi_open)
        self.expose(self.verify_zuoqi_close)
        self.expose(self.verify_zuoqi_fly)
        self.expose(self.verify_zuoqi_land)
        self.expose(self.verify_rejoin)
        self.expose(self.verify_team_away)
        self.expose(self.verify_team_kick_away)
        self.expose(self.verify_group_rejoin)
        self.expose(self.verify_capture_diag)
        # 系统页环境自检（使用环境标题旁图标 → 弹窗结果；2026-12-04）
        self.expose(self.run_self_check)
        self.expose(self.copy_self_check_report)
        self.expose(self.verify_silent_click)
        self.expose(self.verify_silent_key)
        self.expose(self.verify_silent_paste)
        self.expose(self.verify_silent_unichar)
        self.expose(self.verify_silent_char)
        self.expose(self.verify_child_windows)
        self.expose(self.unbind_license)
        self.expose(self.activate_license)
        self.expose(self.get_license_info)
        self.expose(self.get_env_info)
        self.expose(self.unbind_window)
        self.expose(self.get_schemes)
        self.expose(self.switch_scheme)
        self.expose(self.scheme_resave)
        self.expose(self.scheme_copy)
        self.expose(self.scheme_delete)
        self.expose(self.scheme_export)
        self.expose(self.scheme_import)
        self.expose(self.scheme_import_confirm)
        self.expose(self.get_runtime_status)
        # 多窗口舰队看板（2026-11-22）
        self.expose(self.get_fleet_state)
        self.expose(self.select_window)
        self.expose(self.set_window_enabled)
        self.expose(self.start_window)
        self.expose(self.start_all)
        self.expose(self.stop_window)
        self.expose(self.stop_all)
        # 消息服务（侧边栏「消息」）
        self.expose(self.get_message_config)
        self.expose(self.save_message_config)
        self.expose(self.verify_message_channel)
        self.expose(self.get_message_state)
        self.expose(self.restart_message_service)
        # 局域网统一管理（系统页卡片 + 配对授权弹窗）
        self.expose(self.get_lan_state)
        self.expose(self.approve_lan_pair)
        self.expose(self.deny_lan_pair)
        self.expose(self.revoke_lan_client)
        self.expose(self.open_lan_dashboard)
        self.expose(self.get_lan_qr)
        self.expose(self.set_lan_service_enabled)
        # 自动收尾（运行页卡片：退出游戏 / 关机）
        self.expose(self.get_auto_shutdown_state)
        self.expose(self.save_auto_shutdown)
        self.expose(self.cancel_auto_shutdown)
        # 软件更新（系统页「关于」）
        self.expose(self.check_update)
        self.expose(self.get_update_state)
        self.expose(self.start_update)
        self.expose(self.skip_update_version)
        self.expose(self.set_update_auto_check)
        self.expose(self.open_external)
        # 任务状态/日志回流接线：TaskManager → 主窗口状态 + 日志窗口
        # 多窗口（2026-11-22）：行级状态/日志走 on_fleet_*（结构化，UI 可按
        # 角色过滤）；全局 on_status/on_log 保留给顶栏/消息服务兼容。
        self._tm.set_callbacks(on_status=self.sync_status, on_log=self.add_logs,
                               on_role_status=self.on_fleet_status,
                               on_role_log=self.on_fleet_log,
                               on_worker_exit=self._on_worker_exit)

    def _sync_role_binding(self):
        """绑定窗口已关闭、脚本回退操作其他游戏窗口时，把绑定记录对齐到
        实际操作窗口并立即刷新角色缓存。返回是否发生了改绑。

        find_main_window 在绑定窗口消失后动态回退（任务/验证实际就操作
        回退窗口），但不改绑会让方案/设置/成就读写停在旧角色——A 退出、
        打开 B 后面板仍显示 A（2026-11-13 用户反馈）。组号 pass 期间绑定
        窗口仍在，本函数不触发（绑定记录优先于标题的防漂移语义不变）。
        """
        try:
            win, rebound = game.ensure_binding_follows_live_window()
        except Exception as e:
            app_utils.log(f"[绑定] 自动改绑检测失败: {e}", "WARN")
            return False
        if not rebound or win is None:
            return False
        line = f"[绑定] 绑定窗口已关闭，自动改绑实际操作窗口: {win.title}"
        app_utils.log(line, "SYS")
        try:
            self.add_logs([line])
        except Exception:
            pass
        # 立即切到新角色目录：面板进度/方案/成就读写不等 30s 缓存
        user_data.current_role_id(refresh=True)
        return True

    def get_role_info(self):
        """当前角色信息（页面 5s 轮询）：检测运行期换号并驱动页面刷新。

        绑定窗口关闭后打开其他游戏窗口时先自动改绑（_sync_role_binding），
        角色随之切换；页面把返回的 id 与 get_init_data.role 比对，变化时
        全量重同步方案下拉/设置/顶部角色文案（按角色隔离数据）。

        refresh=True 强制重算角色（不等 30s 缓存）：游戏关闭 → 未绑定 /
        游戏启动 → 恢复绑定角色，切换在 5s 轮询周期内生效，否则关闭或
        启动游戏后面板会继续展示旧角色数据约 30s（2026-11-19）。
        """
        self._sync_role_binding()
        rid = user_data.current_role_id(refresh=True)
        # 未绑定（游戏窗口全部关闭）时给页面一个可读文案，切换日志
        # 不出现裸 _default（2026-11-19）；多窗口下窗口关闭即清空选中，
        # 不保留已关闭窗口的角色名
        label = (bound_short_label() or window_registry.selected_label()
                 or ("未绑定" if rid == user_data.DEFAULT_ROLE else ""))
        return {"id": rid, "label": label}

    def get_env_info(self):
        """使用环境信息（系统页-使用环境展示）：适配主题/分辨率、
        绑定窗口（页面展示用短角色文案 bound，完整标题放 bound_full
        作悬停提示）。

        绑定丢失且有自动选择窗口时注明实跑目标（find_main_window
        兜底：已登录窗口优先）。无绑定但存在窗口（自动选择生效）时
        同样直接展示该窗口标题（单游戏窗口首次启动即此场景）。
        绑定窗口已关闭时
        先把绑定记录改绑到实际操作窗口（_sync_role_binding），角色
        数据随实际窗口切换。游戏窗口全部关闭时按未绑定展示（2026-11-19
        用户反馈：未打开游戏时不得回显上一次绑定的窗口/角色）。
        """
        self._sync_role_binding()
        win = game.find_main_window()
        bound = game.find_bound_window()
        if bound is not None:
            bound_info = bound.title
        elif win is None and window_registry.selected_role():
            bound_info = ("选中窗口已关闭（"
                          + (window_registry.selected_label()
                             or window_registry.selected_role()) + "）")
        elif win is None:
            bound_info = "未绑定（游戏未启动）"
        else:
            raw = game.bound_window_id()
            if raw:
                old = raw.get("title") if isinstance(raw, dict) else str(raw)
                bound_info = f"已自动选择：{win.title}（原绑定 {old} 未匹配）"
            else:
                bound_info = win.title  # 无绑定记录：自动选择窗口即操作目标
        self.refresh_window_title()  # 维持窗口标题为软件名（幂等）
        # 多窗口：展示当前选中窗口角色；窗口全部关闭后选中已清空，
        # 退回状态行文案（未绑定）
        short = bound_short_label() or window_registry.selected_label() or ""
        return {"theme": ENV_THEME,
                "adapt_res": f"{ENV_ADAPT_RES[0]} × {ENV_ADAPT_RES[1]}",
                # 页面「绑定窗口」展示短文案（服务器+角色名）：完整窗口标题
                # （「一生所爱 - xxx - 角色（ID：xxx）」）在分组行里显示不全
                "bound": short or bound_info,
                "bound_full": bound_info,  # 悬停提示用完整信息
                "bound_short": short}

    def unbind_window(self):
        """解除窗口绑定（下次启动多开时重新弹框选择）。"""
        return game.clear_bound_window()

    # ---- 配置方案管理（顶部下拉一键切换 + 通用设置管理区） ----
    # 方案 = 全部设置的快照（schemes.py）；任务运行中全部禁止（切换会
    # 改战斗阈值/任务列表等运行中任务正在读的键，删除活动方案会应用
    # 「默认」——页面同步禁用，此处为双保险）。

    def _push_js(self, js):
        """执行页面 JS（导入导出结果异步回推用；页面未就绪时静默忽略）。"""
        if self.webview_instance:
            try:
                self.webview_instance.evaluate_js(js)
            except Exception:
                pass

    # ==================== 软件更新（系统页「关于」） ====================

    def _set_update_state(self, **changes):
        """更新状态并异步推回页面；页面未就绪时由 get_init_data 兜底。"""
        with self._update_lock:
            self._update_state.update(changes)
        state = self.get_update_state()
        self._push_js(
            "if(window.onUpdateState){window.onUpdateState(%s);}"
            % json.dumps(state, ensure_ascii=False))
        return state

    def get_update_state(self):
        """当前更新状态 + 配置项（页面初始化/刷新恢复用）。"""
        with self._update_lock:
            state = dict(self._update_state)
        state.update({
            "current": __version__,
            "auto_check": load_update_auto_check(),
            "skipped_version": load_update_skipped_version(),
            "last_check": load_update_last_check(),
        })
        return state

    def schedule_update_check(self):
        """启动后延迟自动检查（24h 节流；主进程 prepare 后调用一次）。"""
        if not load_update_auto_check():
            return
        if time.time() - load_update_last_check() < update_config.AUTO_CHECK_INTERVAL:
            return
        threading.Thread(target=self._auto_update_worker, daemon=True,
                         name="update-check").start()

    def _auto_update_worker(self):
        time.sleep(update_config.STARTUP_CHECK_DELAY)
        if not load_update_auto_check():
            return
        # 用户可能在 8 秒内手动检查过：节流命中则不再请求
        if time.time() - load_update_last_check() < update_config.AUTO_CHECK_INTERVAL:
            return
        if not self._begin_update_check():
            return
        self._check_update_worker(False)

    def check_update(self):
        """手动检查更新（系统页按钮）：后台线程执行，结果经 onUpdateState 回推。"""
        if not self._begin_update_check():
            return self.get_update_state()
        threading.Thread(target=self._check_update_worker, args=(True,),
                         daemon=True, name="update-check-manual").start()
        return {"status": "checking"}

    def _begin_update_check(self):
        """占用检查状态；已有检查/下载在进行时返回 False。"""
        with self._update_lock:
            if self._update_state.get("status") in (
                    "checking", "downloading", "preparing",
                    "stopping", "applying"):
                return False
            self._update_state.update(status="checking", error="",
                                      progress=None)
        self._set_update_state()
        return True

    def _check_update_worker(self, manual):
        try:
            self._check_update_core(manual=manual)
        except Exception as e:
            app_utils.log(f"[更新] 检查异常：{e}", "WARN")
            self._set_update_state(status="error", error=str(e),
                                   progress=None)

    def _check_update_core(self, manual):
        result = updater.check_for_update(
            __version__, feed_url=load_update_feed_url() or None)
        if result.get("status") == "error":
            err = result.get("error") or "检查更新失败"
            if manual:
                app_utils.log(f"[更新] 检查失败：{err}", "WARN")
            return self._set_update_state(status="error", error=err,
                                          progress=None)
        save_update_last_check(time.time())
        manifest = result.get("manifest")
        if not isinstance(manifest, dict):
            manifest = {}
        if result.get("status") == "up_to_date":
            if manual:
                app_utils.log("[更新] 已是最新版本", "SYS")
            return self._set_update_state(status="up_to_date", manifest=None,
                                          error="", progress=None)
        skipped = load_update_skipped_version()
        if (not manual and skipped
                and skipped == str(manifest.get("version") or "")):
            return self._set_update_state(status="up_to_date", manifest=None,
                                          error="", progress=None,
                                          skipped_version=skipped)
        app_utils.log(
            "[更新] 发现新版本 v%s（当前 v%s）"
            % (manifest.get("version"), __version__), "SYS")
        return self._set_update_state(status="available", manifest=manifest,
                                      error="", progress=None)

    def start_update(self, confirm_stop=False):
        """下载并应用更新。任务运行中需页面二次确认（confirm_stop=True）。"""
        confirm_stop = _as_bool(confirm_stop)
        if self._update_apply_started:
            return {"status": "busy", "msg": "更新助手已启动，程序即将重启"}
        state = self.get_update_state()
        if state.get("status") in ("downloading", "preparing", "stopping",
                                   "applying"):
            return {"status": "busy", "msg": "更新正在进行中"}
        manifest = state.get("manifest") or {}
        if state.get("status") != "available" or not manifest:
            return {"status": "error", "msg": "当前没有可用的更新"}
        if not updater.is_frozen():
            return {"status": "error", "msg": "源码运行不支持自动更新"}
        if self._tm.is_running() and not confirm_stop:
            return {"status": "need_stop",
                    "msg": "任务正在运行。更新会先停止任务并重启程序，是否继续？"}
        self._set_update_state(status="downloading", error="", progress={
            "stage": "downloading", "percent": 0, "done": 0, "total": 0})
        threading.Thread(target=self._update_worker, args=(manifest,),
                         daemon=True, name="update-apply").start()
        return {"status": "started"}

    def _on_update_progress(self, payload):
        """下载/解压进度回调（updater 在工作线程调用）。"""
        stage = str(payload.get("stage") or "")
        status = "downloading" if stage == "downloading" else "preparing"
        with self._update_lock:
            self._update_state["status"] = status
            self._update_state["progress"] = payload
        self._push_js(
            "if(window.onUpdateProgress){window.onUpdateProgress(%s);}"
            % json.dumps(payload, ensure_ascii=False))

    def _update_worker(self, manifest):
        """后台执行：下载/解压 → 停任务 → 启动更新助手 → 退出主进程。"""
        try:
            pending = updater.prepare_update(
                manifest,
                updater.install_root(),
                current_version=__version__,
                cwd=os.getcwd(),
                progress_cb=self._on_update_progress,
            )
            self._set_update_state(
                status="stopping",
                progress={"stage": "stopping", "percent": 100})
            if self._tm.is_running():
                result = self._tm.stop()
                if self._tm.is_running():
                    raise updater.UpdateError(
                        "任务停止失败，更新已取消：%r" % (result,))
            try:
                from ..core import debug_overlay
                debug_overlay.shutdown()
            except Exception:
                pass
            self._set_update_state(
                status="applying",
                progress={"stage": "applying", "percent": 100})
            updater.launch_apply_helper(pending["pending_path"])
            self._update_apply_started = True
            app_utils.log("[更新] 更新助手已启动，程序即将重启", "SYS")
            # Runtime.stop 正常会退出 GUI 循环；极端情况下 15 秒后强退，
            # 保证更新助手能等到主进程结束（它只等 60 秒）。
            threading.Thread(target=self._force_exit_after, args=(15,),
                             daemon=True, name="update-force-exit").start()
            from ascript.windows.system import Runtime
            Runtime.stop()
        except Exception as e:
            app_utils.log(f"[更新] 更新失败：{e}", "WARN")
            # 保留 available 状态与 manifest：错误多为下载/停止任务失败，
            # 用户修好网络/任务后可再次点「立即更新」，不必重新检查。
            self._set_update_state(status="available", error=str(e),
                                   progress=None)

    def _force_exit_after(self, seconds):
        time.sleep(seconds)
        app_utils.log("[更新] 主进程未在时限内退出，强制结束以便继续更新",
                      "WARN")
        os._exit(0)

    def open_external(self, url):
        """更新日志里的链接：仅放行 http(s)，用系统默认浏览器打开。

        链接文本来自远端清单（renderMarkdown 已限制 https?:// 并转义），
        这里再校验一次协议，拒绝 javascript: 等危险协议。
        """
        url = str(url or "").strip()
        if url.startswith(("https://", "http://")):
            try:
                webbrowser.open(url)
            except Exception as e:
                app_utils.log(f"[更新] 打开链接失败：{e}", "WARN")
        return {"status": "success"}

    def skip_update_version(self, version=None):
        """跳过指定版本（强制更新不可跳过）。"""
        state = self.get_update_state()
        manifest = state.get("manifest") or {}
        if manifest.get("mandatory"):
            return {"status": "error", "msg": "该版本为强制更新，不能跳过"}
        target = str(version or manifest.get("version") or "")
        if not target:
            return {"status": "error", "msg": "没有可跳过的版本"}
        save_update_skipped_version(target)
        app_utils.log(f"[更新] 已跳过版本 v{target}", "SYS")
        return self._set_update_state(status="up_to_date", manifest=None,
                                      skipped_version=target,
                                      error="", progress=None)

    def set_update_auto_check(self, on):
        """自动检查更新开关；开启时若已过 24h 立即补一次检查。"""
        on = _as_bool(on)
        result = save_update_auto_check(on)
        if on and (time.time() - load_update_last_check()
                   >= update_config.AUTO_CHECK_INTERVAL):
            threading.Thread(target=self._auto_update_worker, daemon=True,
                             name="update-check").start()
        return result

    def get_init_data(self):
        """页面初始化数据：主题、任务模式多选、任务次数、摄妖香开关、
        各条阈值、战斗动作、修罗/五倍/种族比武设置与调试信息开关。

        首次回调即页面首屏就绪：置位后就绪标记并补投启动阶段的暂存日志
        （授权校验结果等主进程启动消息，页面加载前无法投递）。
        读设置前先对齐绑定/角色（绑定窗口已关闭时改绑实际窗口），保证
        整包数据与 role 属于同一角色（页面据此建立角色切换检测基线）。"""
        self._sync_role_binding()
        self._panel_ready = True
        if self._pending_logs:
            pending, self._pending_logs = self._pending_logs, []
            self._push_panel_logs(pending)
        last_result = self._update_last_result
        self._update_last_result = None
        if last_result:
            try:
                updater.clear_last_result()
            except Exception:
                pass
        return {"theme": load_ui_theme(),
                "sidebar_collapsed": load_ui_sidebar_collapsed(),
                "always_on_top": bool(getattr(self, "_win_pinned", False)),
                "modes": load_selected_modes(),
                "task_counts": load_task_counts(),
                "use_sheyaoxiang": load_use_sheyaoxiang(),
                "give_honor_high_first": load_give_honor_high_first(),
                "sanbaihuan_courtyard_craft": load_sanbaihuan_courtyard_craft(),
                "sanbaihuan_lingli_craft": load_sanbaihuan_lingli_craft(),
                "sanbaihuan_craft_fail_end": load_sanbaihuan_craft_fail_end(),
                "thresholds": load_thresholds(),
                "battle": load_battle_actions(),
                "group_check_team": {"xiuluo": load_xiuluo_check_team(),
                                     "wubei": load_wubei_check_team(),
                                     "zhongzu": load_zhongzu_check_team(),
                                     "zhuagui": load_zhuagui_check_team(),
                                     "guiwang": load_guiwang_check_team(),
                                     "lilian": load_lilian_check_team(),
                                     "tianting": load_tianting_check_team()},
                "xiuluo": load_xiuluo_settings(),
                "wuhuan_vitality_continue": load_wuhuan_vitality_continue(),
                "kezhan_vitality_continue": load_kezhan_vitality_continue(),
                "xiuluo_hezi": load_xiuluo_hezi(),
                "xiuluo_check_team": load_xiuluo_check_team(),
                "xiuluo_manual_nav": load_xiuluo_manual_nav(),
                "xiuluo_force_manual": load_xiuluo_force_manual(),
                "xiuluo_auto_create_team": load_xiuluo_auto_create_team(),
                "xiuluo_auto_rejoin": load_xiuluo_auto_rejoin(),
                "xiuluo_auto_kick_away": load_xiuluo_auto_kick_away(),
                "xiuluo_kick_away_minutes": load_xiuluo_kick_away_minutes(),
                "xiuluo_auto_wuyi": load_xiuluo_auto_wuyi(),
                "xiuluo_wuyi_interval": load_xiuluo_wuyi_interval(),
                "xiuluo_auto_repair": load_xiuluo_auto_repair(),
                "xiuluo_repair_interval": load_xiuluo_repair_interval(),
                "xiuluo_tab_group": load_xiuluo_tab_group(),
                "xiuluo_team_wait_timeout": load_xiuluo_team_wait_timeout_switch(),
                "xiuluo_team_wait_timeout_minutes": load_xiuluo_team_wait_timeout_minutes(),
                "xiuluo_team_wait_deadline": load_xiuluo_team_wait_deadline_switch(),
                "xiuluo_team_wait_deadline_time": load_xiuluo_team_wait_deadline_time(),
                "high_perf": load_high_perf(),
                "auto_refill": load_auto_refill(),
                "clear_screen": load_clear_screen(),
                "silent_mode": load_silent_mode(),
                "kicked_detect": load_kicked_detect(),
                "wubei": {"hezi": load_wubei_hezi(),
                          "check_team": load_wubei_check_team(),
                          "auto_create_team": load_wubei_auto_create_team(),
                          "auto_rejoin": load_wubei_auto_rejoin(),
                          "auto_kick_away": load_wubei_auto_kick_away(),
                          "kick_away_minutes": load_wubei_kick_away_minutes(),
                          "shout": load_wubei_shout_switch(),
                          "shout_text": load_wubei_shout_text(),
                          "auto_wuyi": load_wubei_auto_wuyi(),
                          "wuyi_interval": load_wubei_wuyi_interval(),
                          "auto_repair": load_wubei_auto_repair(),
                          "repair_interval": load_wubei_repair_interval(),
                          "kuimulang": load_wubei_kuimulang_switch(),
                          "manual_nav": load_wubei_manual_nav(),
                          "force_manual": load_wubei_force_manual(),
                          "tab_group": load_wubei_tab_group(),
                          "team_wait_timeout": load_wubei_team_wait_timeout_switch(),
                          "team_wait_timeout_minutes": load_wubei_team_wait_timeout_minutes(),
                          "team_wait_deadline": load_wubei_team_wait_deadline_switch(),
                          "team_wait_deadline_time": load_wubei_team_wait_deadline_time()},
                "zhongzu": {"check_team": load_zhongzu_check_team(),
                            "auto_create_team": load_zhongzu_auto_create_team(),
                            "auto_rejoin": load_zhongzu_auto_rejoin(),
                            "shout": load_zhongzu_shout_switch(),
                            "shout_text": load_zhongzu_shout_text(),
                            "auto_wuyi": load_zhongzu_auto_wuyi(),
                            "wuyi_interval": load_zhongzu_wuyi_interval(),
                            "auto_repair": load_zhongzu_auto_repair(),
                            "repair_interval": load_zhongzu_repair_interval(),
                            "tab_group": load_zhongzu_tab_group()},
                "zhuagui": {"check_team": load_zhuagui_check_team(),
                            "auto_create_team": load_zhuagui_auto_create_team(),
                            "auto_rejoin": load_zhuagui_auto_rejoin(),
                            "min_members": load_zhuagui_settings()["min_members"],
                            "shout": load_zhuagui_shout_switch(),
                            "shout_text": load_zhuagui_shout_text(),
                            "auto_kick_away": load_zhuagui_auto_kick_away(),
                            "kick_away_minutes": load_zhuagui_kick_away_minutes(),
                            "auto_wuyi": load_zhuagui_auto_wuyi(),
                            "wuyi_interval": load_zhuagui_wuyi_interval(),
                            "auto_repair": load_zhuagui_auto_repair(),
                            "repair_interval": load_zhuagui_repair_interval(),
                            "tab_group": load_zhuagui_tab_group()},
                "guiwang": {"check_team": load_guiwang_check_team(),
                            "auto_create_team": load_guiwang_auto_create_team(),
                            "auto_rejoin": load_guiwang_auto_rejoin(),
                            "min_members": load_guiwang_settings()["min_members"],
                            "shout": load_guiwang_shout_switch(),
                            "shout_text": load_guiwang_shout_text(),
                            "auto_kick_away": load_guiwang_auto_kick_away(),
                            "kick_away_minutes": load_guiwang_kick_away_minutes(),
                            "auto_wuyi": load_guiwang_auto_wuyi(),
                            "wuyi_interval": load_guiwang_wuyi_interval(),
                            "auto_repair": load_guiwang_auto_repair(),
                            "repair_interval": load_guiwang_repair_interval(),
                            "tab_group": load_guiwang_tab_group(),
                            "manual_nav": load_guiwang_manual_nav()},
                "lilian": {"check_team": load_lilian_check_team(),
                            "auto_create_team": load_lilian_auto_create_team(),
                            "auto_rejoin": load_lilian_auto_rejoin(),
                            "min_members": load_lilian_settings()["min_members"],
                            "shout": load_lilian_shout_switch(),
                            "shout_text": load_lilian_shout_text(),
                            "auto_kick_away": load_lilian_auto_kick_away(),
                            "kick_away_minutes": load_lilian_kick_away_minutes(),
                            "auto_wuyi": load_lilian_auto_wuyi(),
                            "wuyi_interval": load_lilian_wuyi_interval(),
                            "auto_repair": load_lilian_auto_repair(),
                            "repair_interval": load_lilian_repair_interval(),
                            "tab_group": load_lilian_tab_group()},
                "tianting": {"check_team": load_tianting_check_team(),
                             "auto_create_team": load_tianting_auto_create_team(),
                             "auto_rejoin": load_tianting_auto_rejoin(),
                             "min_members": load_tianting_settings()["min_members"],
                             "shout": load_tianting_shout_switch(),
                             "shout_text": load_tianting_shout_text(),
                             "auto_kick_away": load_tianting_auto_kick_away(),
                             "kick_away_minutes": load_tianting_kick_away_minutes(),
                             "auto_wuyi": load_tianting_auto_wuyi(),
                             "wuyi_interval": load_tianting_wuyi_interval(),
                             "auto_repair": load_tianting_auto_repair(),
                             "repair_interval": load_tianting_repair_interval(),
                             "tab_group": load_tianting_tab_group()},
                "xiuluo_shout": load_xiuluo_shout_switch(),
                "xiuluo_shout_text": load_xiuluo_shout_text(),
                "battle_only_auto_rejoin": load_battle_only_auto_rejoin(),
                "battle_only_fuben_agree": load_battle_only_fuben_agree(),
                "battle_only_hezi": load_battle_only_hezi(),
                "auto_famen": load_auto_famen(),
                "debug_overlay": load_debug_overlay(),
                "debug_ui_unlocked": load_debug_ui_unlocked(),
                "license": self._license_info,
                "env": self.get_env_info(),
                "role": user_data.current_role_id(),  # 角色基线（页面换号检测）
                "version": __version__,
                "schemes": schemes.list_schemes(),
                "boss_hotkey": hotkey.load_hotkey(),
                "update": self.get_update_state(),
                "auto_shutdown": self._auto_shutdown.get_state(),
                "update_last_result": last_result}

    # ---- 组号设置页（侧边栏「组号」：检查当前队伍 + 成员战斗动作） ----

    def group_check_team(self):
        """组号设置页「检查当前队伍」：主进程枚举 Tab + 开队伍面板读
        成员昵称匹配（tab_group.scan_group_members，不依赖任务状态），
        结果经 onGroupCheckResult 异步回推页面。

        前置：任务未运行、游戏窗口在前台（面板开合走真实点击）。
        """
        role = window_registry.selected_role() or user_data.current_role_id()
        if self._tm.is_running(role):
            return {"status": "error", "msg": "该窗口任务运行中，请先停止该窗口任务再检查"}
        if self._group_checking:
            return {"status": "error", "msg": "队伍检查进行中，请稍候"}
        win = game.find_main_window()
        if win is None:
            return {"status": "error", "msg": "未检测到游戏窗口（游戏未启动或已最小化）"}
        if not _game_window_clickable(win):
            return {"status": "error", "msg": "游戏窗口被其他窗口遮挡，请将游戏窗口置于前台后再检查"}
        self._group_checking = True
        threading.Thread(target=self._run_group_check, args=(win,),
                         daemon=True, name="group-check-team").start()
        return {"status": "success",
                "msg": "检查已开始：枚举 Tab → 开队伍面板读成员昵称 → 匹配本窗口队员"}

    def _run_group_check(self, win):
        """组号队伍检查线程体：结果（成员列表与已存动作）回推页面与日志窗。"""
        from ..device import tab_group  # 延迟导入：与其余验证模块保持一致
        try:
            self.add_logs(["[组号] 开始检查当前队伍（枚举 Tab + 队伍面板成员匹配）..."])
            ok, info, data = tab_group.scan_group_members(win)
        except Exception as e:
            ok, info, data = False, f"检查异常: {e}", None
        try:
            self.add_logs([f"[组号] 检查结果: {info}"])
        except Exception:
            pass
        if ok and data:
            # 手动检查同时刷新快照：组号页下次打开（含程序重启）自动展示
            ts = save_group_last_scan(data)
            if ts is not None:
                data["snapshot_ts"] = ts
        self._notify_group_check_result(ok, info, data)
        self._group_checking = False

    def group_last_scan(self):
        """组号页打开自动展示最近一次队伍检查快照（任务启动检查写入）。

        只读：不枚举窗口、不点击游戏。载荷与手动检查同结构，页面据此
        渲染队长/队员行；同一会话已有较新数据时页面自行忽略。
        """
        return build_group_last_scan_payload()

    def _notify_group_check_result(self, ok, info, data):
        """组号队伍检查结果回推页面（组号设置页成员行渲染）。

        载荷先 json.dumps 成 JSON 文本，再 json.dumps 成 JS 字符串字面量
        嵌入（与其余验证回调 onXxxVerifyResult 同款）——直接嵌 JSON 文本
        会让 JS 收到对象而非字符串，页面 JSON.parse 报「结果解析失败」
        （2026-11-07 实测教训）。
        """
        if self.webview_instance:
            try:
                payload = json.dumps({"ok": ok, "info": info, "data": data},
                                     ensure_ascii=False)
                self.webview_instance.evaluate_js(
                    f"if(window.onGroupCheckResult){{window.onGroupCheckResult({json.dumps(payload)});}}")
            except Exception:
                pass

    def group_save_actions(self, mapping):
        """组号设置页保存成员战斗动作。该窗口任务运行中拒绝修改。"""
        role = window_registry.selected_role() or user_data.current_role_id()
        if self._tm.is_running(role):
            return {"status": "error", "msg": "该窗口任务运行中，请先停止该窗口任务再修改"}
        return save_group_actions(mapping)

    def get_task_progress(self):
        """任务总进度（页面进度条轮询）：选中任务当天完成次数合计 /
        次数上限合计；进度由任务子进程写入 config.json，本函数直读
        文件实时反映（见 task_progress_summary）。"""
        return task_progress_summary()

    def get_runtime_status(self):
        """运行看板状态：直读任务子进程写入的状态文件的结构化 status
        字段（task/progress/battle/bars/team/name）。任务未运行或状态
        陈旧时返回 None。

        多窗口：每个 worker 按角色写 data/<角色ID>/debug_overlay_state.json；
        主进程读当前选中/绑定角色那一份。_default（无角色旧路径）仍读
        配置目录根文件。"""
        from ..core import debug_overlay  # 延迟导入：与其余验证模块保持一致
        role = user_data.current_role_id()
        return debug_overlay.read_runtime_status(
            None if role == user_data.DEFAULT_ROLE else role)

    def get_task_stats(self):
        """任务成就数据：直读 data/<角色ID>/task_stats.json（当前选中
        窗口的角色；累计/各模式/最近 7 天/最近一次会话快照）。任务未运行
        或已停止时文件保留，照常返回；附 role（id/label）标明当前角色。

        无已登录窗口（游戏关闭 / 登录界面 / 被顶号）时不展示上一个角色
        的数据（2026-12-30 用户反馈）：先按活窗口同步注册表，选中行未
        登录或不存在 → 按未绑定返回 _default 空统计（同时把已关闭的
        选中窗口回落/清空，与看板舰队轮询口径一致）。"""
        from ..core import debug_overlay
        infos = game.list_main_window_infos()
        state = window_registry.list_rows(infos)
        row = next((r for r in (state.get("rows") or [])
                    if r.get("selected")), None)
        if row is not None and row.get("logged_in") and row.get("role_id"):
            role = str(row["role_id"])
            label = str(row.get("label") or "")
        else:
            role = user_data.DEFAULT_ROLE
            label = ""
        data = debug_overlay.read_task_stats(role)
        data["role"] = {"id": role, "label": label}
        return data

    def clear_task_stats(self):
        """清空任务统计：该窗口任务运行中拒绝（子进程正在写文件，防竞态）。"""
        role = window_registry.selected_role() or user_data.current_role_id()
        if self._tm.is_running(role):
            return {"status": "error", "msg": "RUNNING"}
        from ..core import debug_overlay
        return debug_overlay.clear_task_stats()

    def get_group_state(self):
        """组号侧边栏入口显隐状态（页面 1.5s 轮询，任务未运行也生效）：

        show = 组号开关开（修罗/五倍/种族比武任一）且任务启动检查曾识别到组号
        （group_detected）且当前窗口已登录 Tab ≥2（实时枚举，账号变化
        即时反映——tab2 角色不在队伍不算组号，用户 2026-11-07 定义）。
        group_detected 由任务进程写入当前角色 state.json，主进程每次
        直读文件（跨进程可见）。
        """
        switch_on = (load_xiuluo_tab_group() or load_wubei_tab_group()
                     or load_zhongzu_tab_group()
                     or load_zhuagui_tab_group()
                     or load_guiwang_tab_group()
                     or load_lilian_tab_group()
                     or load_tianting_tab_group())
        detected = bool(app_utils.role_state_get(_GROUP_DETECTED_KEY, False))
        if not detected and not user_data.is_migrated():
            detected = bool(app_utils.kv_read_fresh(_GROUP_DETECTED_KEY, False))
        tabs = 0
        if switch_on and detected:
            try:
                win = game.find_main_window()
                if win is not None:
                    tabs = len([c for c in game.list_tab_windows(win) if c["id"]])
            except Exception:
                tabs = 0
        return {"show": switch_on and detected and tabs >= 2, "tabs": tabs}

    def start_task(self):
        """兼容入口（Telegram /start / 旧调用）：启动当前选中窗口的任务。

        多窗口正式入口是 start_all/start_window（FleetApiMixin）；本方法
        直接走 start_window（授权/勾选/静默/互斥等全套守卫一致）。无选中
        窗口时明确报错——绝不再走无目标 worker 的旧路径。
        """
        self.refresh_window_title()
        rid = window_registry.selected_role()
        if not rid:
            return {"status": "error",
                    "msg": "未选择窗口：请在运行看板选择一个已登录窗口"}
        return self.start_window(rid, window_registry.selected_hwnd() or None)

    def _sync_start_tab_binding(self):
        """任务启动前把窗口绑定对齐到游戏当前所在 Tab。

        组号（一窗口多 Tab）模式下任务在「启动所在 Tab」执行
        （tab_group.init_task 以可见 Tab 为队长候选），而角色数据目录以
        绑定记录为准（user_data._probe_role_id 绑定优先——pass 切到队员
        Tab 时窗口标题会短暂变成队员账号，不能按标题解析）。启动前两者
        对齐，避免用户手动切到别的 Tab 后开任务仍读写旧角色目录。
        未登录（标题无 ID）或窗口未找到时不改绑定。
        """
        try:
            win = game.find_main_window()
            rid = user_data.role_id_from_text(
                getattr(win, "title", "") if win is not None else "")
            if not rid or win is None:
                return
            selected = user_data.selected_role_id()
            if selected:
                # 多窗口：启动所在 Tab = 选中/队长角色；切换选中行并注入目标
                if selected == rid:
                    return
                self.select_window(rid, int(getattr(win, "hwnd", 0) or 0))
                app_utils.log(f"[绑定] 任务启动 Tab 角色变化，选中窗口更新: {win.title}",
                              "SYS")
                return
            # 旧单窗口兼容路径（注册表尚未初始化/测试）
            raw = game.bound_window_id()
            bid = raw.get("id") if isinstance(raw, dict) else raw
            if bid == f"（ID：{rid}）":
                return
            game.save_bound_window(win)
            app_utils.log(f"[绑定] 任务启动 Tab 角色变化，绑定更新: {win.title}", "SYS")
            # 立即切到新角色目录：面板进度/成就/设置读写不等 30s 缓存
            user_data.current_role_id(refresh=True)
        except Exception as e:
            app_utils.log(f"[绑定] 启动 Tab 对齐失败: {e}", "WARN")

    def _set_license_info(self, info):
        """更新授权信息并推送面板（系统页授权信息区 + 侧边栏状态点实时刷新）。"""
        self._license_info = info or {}
        if self.webview_instance:
            try:
                self.webview_instance.evaluate_js(
                    "if(window.applyLicense){window.applyLicense(%s);}"
                    % json.dumps(self._license_info))
            except Exception:
                pass

    def get_license_info(self):
        """刷新并返回授权信息（激活页「刷新状态」；未激活也返回设备码）。"""
        if self._license_client is None:
            return self._license_info or {}
        info = self._license_client.info()
        self._license_info = info
        return info

    def activate_license(self, code):
        """激活页-激活卡密：用卡密激活当前设备并刷新面板授权信息。

        激活成功后服务端把卡密与当前设备硬件指纹绑定；换机需联系作者
        在后台释放旧设备（未满最大激活设备数时可直接再激活）。
        """
        if self._license_client is None:
            return {"status": "error", "msg": "授权客户端未初始化"}
        code = str(code or "").strip()
        if not code:
            return {"status": "error", "msg": "请输入卡密"}
        try:
            info = self._license_client.activate(code)
        except LicenseError as e:
            app_utils.log(f"[授权] 激活失败：{e}", "WARN")
            return {"status": "error", "msg": e.message}
        except Exception as e:  # noqa: BLE001 - 面板兜底，避免桥接异常
            app_utils.log(f"[授权] 激活异常：{e}", "WARN")
            return {"status": "error", "msg": f"激活异常：{e}"}
        self._set_license_info(info)
        line = f"[授权] 激活成功：{info.get('status', '已激活')}"
        if info.get("expire"):
            line += f"，到期 {info['expire']}"
        app_utils.log(line, "SYS")
        self.add_logs([line])
        return {"status": "success", "msg": "激活成功", "info": info}

    def unbind_license(self):
        """系统页-解绑激活码：清除本地许可证。

        只清除本机授权文件，不会释放服务端设备绑定；换机需联系作者在
        后台删除旧设备的许可证（否则会提示激活数量已达上限）。
        """
        if self._license_client is None:
            return {"status": "error", "msg": "授权客户端未初始化"}
        try:
            self._license_client.unbind_local()
        except LicenseError as e:
            return {"status": "error", "msg": e.message}
        info = self._license_client.info()
        self._set_license_info(info)
        app_utils.log("[授权] 已清除本地授权，可在激活页输入新卡密", "SYS")
        return {"status": "success",
                "msg": "已清除本地授权。换机请先联系作者在后台释放该设备，再输入卡密激活",
                "info": info}

    def stop_task(self):
        """停止按钮：停止任务子进程（升级强杀，保证任务线程全清）。"""
        return self._tm.stop()

    def add_log(self, line):
        """单行日志推送到面板日志抽屉（主进程 [系统] 消息用）。"""
        self.add_logs([line])

    def add_logs(self, lines):
        """批量日志推送到主面板看板日志抽屉（并旁路给消息服务事件规则）。"""
        self._push_panel_logs(lines)
        service = getattr(self, "_message_service", None)
        if service is not None:
            try:
                service.on_logs(lines)
            except Exception:
                pass
        lan = getattr(self, "_lan_service", None)
        if lan is not None:
            try:
                lan.record_logs(lines)
            except Exception:
                pass

    # ---- 自动收尾（运行页卡片：退出游戏 / 关机；控制逻辑在 app.auto_shutdown） ----

    def _on_worker_exit(self, key, role, outcome, hwnd=0):
        """TaskManager worker 结束通知转发（任务完成触发判定）。"""
        self._auto_shutdown.on_worker_exit(key, role, outcome, hwnd=hwnd)

    def get_auto_shutdown_state(self):
        """自动收尾状态（运行页卡片渲染 / 倒计时轮询 / 首屏初始化）。"""
        return self._auto_shutdown.get_state()

    def save_auto_shutdown(self, patch=None):
        """保存自动收尾配置（enabled / action / trigger / time；全局，不进方案）。"""
        return self._auto_shutdown.update_config(patch)

    def cancel_auto_shutdown(self):
        """取消已武装的自动收尾或进行中的关机倒计时。"""
        return self._auto_shutdown.cancel()

    def emit_message_event(self, key, title, detail=""):
        """消息服务自定义事件推送（自动收尾的开始/取消事件）。"""
        service = getattr(self, "_message_service", None)
        if service is not None:
            try:
                return service.push_event(key, title, detail)
            except Exception:
                pass
        return False

    def _push_panel_logs(self, lines):
        """主面板看板日志抽屉推送（页面未就绪时暂存、首屏加载补投；行数上限由页面截断）。"""
        if not self._panel_ready:
            self._pending_logs.extend(lines)
            if len(self._pending_logs) > 500:  # 防御：长期不就绪也不膨胀
                del self._pending_logs[:len(self._pending_logs) - 500]
            return
        if self.webview_instance:
            try:
                self.webview_instance.evaluate_js(
                    f"if(window.addPanelLogs){{window.addPanelLogs({json.dumps(lines)});}}")
            except Exception:
                pass

    def show_window(self):
        """显示控制窗口（第二实例启动唤起；不切换显隐，已显示时无操作）。"""
        if not self.webview_instance:
            return
        try:
            self.webview_instance.show()
            self._visible = True
        except Exception:
            pass
        self.refresh_window_title()

    def toggle_visible(self):
        """切换控制窗口显示/隐藏（供托盘菜单调用）。"""
        if not self.webview_instance:
            return
        try:
            if self._visible:
                self.webview_instance.hide()
                self._visible = False
            else:
                self.webview_instance.show()
                self._visible = True
        except Exception:
            pass
        if self._visible:
            self.refresh_window_title()  # 维持窗口标题为软件名（幂等）

    def refresh_window_title(self):
        """把窗口标题钉回软件名（幂等）。

        2026-12-29 用户要求：标题栏不再显示当前绑定角色（角色由顶栏窗口
        胶囊与运行看板展示）。保留本方法供环境刷新 / 任务启动 / 托盘显示 /
        切换窗口等既有调用点使用，并防御旧标题残留。
        """
        if self._window_title == self._title:
            return
        self._window_title = self._title
        if self.webview_instance:
            try:
                self.webview_instance.set_title(self._title)
            except Exception:
                pass
        self._push_window_title()

    def _push_window_title(self):
        """把软件名推给自绘标题栏（页面未就绪时静默忽略）。"""
        try:
            js_title = json.dumps(self._window_title, ensure_ascii=False)
            self._push_js(
                f"if(window.setWindowTitle){{window.setWindowTitle({js_title});}}")
        except Exception:
            pass

    # ---- 无边框自绘标题栏：窗口控制与原生行为 ----

    def _win_hwnd(self):
        """主窗口句柄（优先取已安装钩子里的 int 句柄，避免跨线程访问 .NET 对象）。"""
        box = self._win_chrome_box
        hook = box.get("hook") if box else None
        if hook is not None:
            return hook.hwnd
        return self._native_hwnd()

    def window_minimize(self):
        """最小化窗口（自绘标题栏按钮调用）。"""
        win = self.webview_instance
        if win is not None:
            try:
                win.minimize()
            except Exception:
                pass
        return {"status": "success"}

    def window_toggle_maximize(self):
        """最大化/还原切换，返回切换后的最大化状态（页面切按钮图标）。"""
        win = self.webview_instance
        if win is None:
            return {"status": "error", "maximized": False}
        try:
            hwnd = self._win_hwnd()
            maximized = bool(hwnd) and window_chrome.is_window_maximized(hwnd)
            if maximized:
                win.restore()
            else:
                win.maximize()
            return {"status": "success", "maximized": not maximized}
        except Exception as e:
            return {"status": "error", "maximized": False, "msg": str(e)}

    def window_hide_to_tray(self):
        """关闭按钮：隐藏到托盘（与原生 X 关闭一致，任务继续运行）。"""
        self._on_closing()
        return {"status": "success"}

    def window_set_pinned(self, on=False):
        """钉在前台：切换主窗口置顶（TopMost），并持久化为全局 UI 偏好。"""
        pinned = _as_bool(on)
        win = self.webview_instance
        if win is None:
            return {"status": "error", "pinned": self._win_pinned}
        box = self._win_chrome_box
        form = box.get("form") if box else None
        try:
            if form is not None:
                from System import Action

                def _apply():
                    try:
                        form.TopMost = pinned
                    except Exception:
                        pass

                if form.InvokeRequired:
                    form.Invoke(Action(_apply))
                else:
                    _apply()
            else:
                # 钩子未就绪时退回 pywebview 属性
                win.on_top = pinned
        except Exception as e:
            return {"status": "error", "pinned": not pinned, "msg": str(e)}
        self._win_pinned = pinned
        try:
            save_ui_always_on_top(pinned)
        except Exception:
            pass
        return {"status": "success", "pinned": pinned}

    def window_move(self, x=0, y=0):
        """标题栏拖动兜底：移动窗口到逻辑坐标（首选 pywebview 同步通道）。"""
        win = self.webview_instance
        if win is not None:
            try:
                win.move(int(x), int(y))
            except Exception:
                pass
        return {"status": "success"}

    def window_resize_rect(self, edge="", left=0, top=0, width=0, height=0,
                           dx=0, dy=0):
        """页面边缘拖动缩放兜底通道（快通道不可用时的通用 js_api 路径）。"""
        ok = self._apply_window_resize(
            [edge, left, top, width, height, dx, dy])
        return {"status": "success" if ok else "error"}

    def _apply_window_resize(self, params):
        """按页面边缘拖动的（起始矩形 + 位移）缩放主窗口，逻辑像素转物理像素。

        页面铺满整窗、不留表单外框，窗口最外 5px 热区由页面识别；
        这里只负责校验非最大化、最小尺寸钳制与 SetWindowPos。
        """
        try:
            edge, left, top, width, height, dx, dy = params
        except Exception:
            return False
        hwnd = self._win_hwnd()
        if not hwnd or window_chrome.is_window_maximized(hwnd):
            return False
        try:
            scale = window_chrome.get_dpi_scale(hwnd) or 1.0
            min_w, min_h = _MIN_WINDOW_SIZE
            l, t, r, b = window_chrome.resize_rect(
                left, top, width, height, str(edge), dx, dy, min_w, min_h)
            return window_chrome.set_window_rect(
                hwnd, int(round(l * scale)), int(round(t * scale)),
                int(round(r * scale)), int(round(b * scale)))
        except Exception:
            return False

    def _install_resize_bridge(self):
        """安装页面边缘缩放快通道（WebView2 消息在 UI 线程直调 SetWindowPos）。

        pywebview 的 WebMessageReceived 在 UI 线程同步调用 edgechromium.js_bridge_call；
        拦截自定义函数名 appWindowResize 直接缩放，避免通用 js_api 每次起线程并
        回传 evaluate_js 的开销（与标题栏拖动 pywebviewMoveWindow 同一量级）。
        仅拦截自己的函数名，其余消息原样交回 pywebview。
        """
        try:
            from webview.platforms import edgechromium
        except Exception:
            return
        edgechromium._asc_resize_handler = self._apply_window_resize
        if getattr(edgechromium, "_asc_resize_bridge", False):
            return
        orig = edgechromium.js_bridge_call

        def _bridge_call(window, func_name, param, value_id):
            if func_name == _WINDOW_RESIZE_BRIDGE:
                try:
                    handler = getattr(edgechromium, "_asc_resize_handler", None)
                    if handler is not None:
                        handler(param)
                except Exception:
                    pass
                return
            return orig(window, func_name, param, value_id)

        edgechromium.js_bridge_call = _bridge_call
        edgechromium._asc_resize_bridge = True

    def window_snap(self, edge="left"):
        """拖动到屏幕左右边缘：半屏贴靠（Windows Aero Snap 语义）。"""
        win = self.webview_instance
        if win is None:
            return {"status": "error"}
        try:
            hwnd = self._win_hwnd()
            if not hwnd or window_chrome.is_window_maximized(hwnd):
                return {"status": "error"}
            rect = window_chrome.snap_rect(hwnd, str(edge))
            if rect is None:
                return {"status": "error"}
            ok = window_chrome.set_window_rect(hwnd, *rect)
            return {"status": "success" if ok else "error"}
        except Exception as e:
            return {"status": "error", "msg": str(e)}

    def window_system_menu(self):
        """标题栏右键：弹出系统窗口菜单（恢复/移动/大小/最小化/最大化/关闭）。"""
        win = self.webview_instance
        if win is None:
            return {"status": "error"}
        try:
            hwnd = self._win_hwnd()
            box = self._win_chrome_box
            form = box.get("form") if box else None
            if not hwnd or form is None:
                return {"status": "error"}
            from System import Action

            def _show():
                try:
                    window_chrome.show_system_menu(hwnd)
                except Exception:
                    pass

            if form.InvokeRequired:
                form.Invoke(Action(_show))
            else:
                _show()
            return {"status": "success"}
        except Exception as e:
            return {"status": "error", "msg": str(e)}

    def save_ui_theme(self, theme):
        """主题切换：保存选择并同步无边框窗口外框底色。"""
        result = super().save_ui_theme(theme)
        if isinstance(result, dict) and result.get("status") == "success":
            try:
                self._apply_window_theme(theme)
            except Exception:
                pass
        return result

    def _apply_window_theme(self, theme):
        """主题切换后同步无边框外框底色（与页面 --bg 一致，外框不可见色差）。"""
        box = self._win_chrome_box
        form = box.get("form") if box else None
        if form is None:
            return
        color = _WINDOW_BG.get(theme, _WINDOW_BG["light"])
        try:
            from System import Action
            from System.Drawing import ColorTranslator

            def _apply():
                try:
                    form.BackColor = ColorTranslator.FromHtml(color)
                except Exception:
                    pass

            if form.InvokeRequired:
                form.Invoke(Action(_apply))
            else:
                _apply()
        except Exception:
            pass

    def _install_window_chrome(self):
        """安装无边框窗口钩子与边缘缩放通道（loaded 后调用，幂等）。

        窗口内容铺满整窗：表单不留外框 Padding（此前 5px 外框看起来像整窗
        内边距）。边缘缩放由页面识别最外 5px 热区并驱动 resize_rect；
        WndProc 钩子负责最大化工作区约束与系统样式位。
        表单操作必须在其 GUI 线程执行（pythonnet Invoke）。
        """
        if self._win_chrome is not None:
            return
        win = self.webview_instance
        form = getattr(win, "native", None) if win else None
        if form is None:
            return
        try:
            import clr  # noqa: F401  pywebview 的 WinForms 后端已加载 pythonnet
            from System import Action
            from System.Drawing import ColorTranslator, Size
            from System.Windows.Forms import Padding
        except Exception as e:
            app_utils.log(f"[界面] 无边框窗口初始化失败（pythonnet 不可用）：{e}", "WARN")
            return
        try:
            theme = load_ui_theme()
        except Exception:
            theme = "light"
        color = _WINDOW_BG.get(theme, _WINDOW_BG["light"])
        size = getattr(self, "_win_initial_size", None)
        chrome_box = {}

        def _setup():
            try:
                hwnd = form.Handle.ToInt32()
                scale = window_chrome.get_dpi_scale(hwnd)
                form.BackColor = ColorTranslator.FromHtml(color)
                # frameless 下 WinForms 会把外框尺寸扣掉（尺寸变小），按期望
                # 客户区尺寸校正（与居中位置计算用的 width/height 对齐）
                if size:
                    form.ClientSize = Size(
                        int(round(size[0] * scale)), int(round(size[1] * scale)))
                # 内容铺满整窗：不留外框 Padding（页面边缘缩放代替外框热区）
                form.Padding = Padding(0, 0, 0, 0)
                hook = window_chrome.FramelessResizeHook(hwnd)
                hook.install()
                chrome_box.update({"hook": hook, "form": form})
            except Exception as e:
                app_utils.log(
                    f"[界面] 无边框窗口初始化失败：{type(e).__name__}: {e}", "WARN")

        try:
            if form.InvokeRequired:
                form.Invoke(Action(_setup))
            else:
                _setup()
        except Exception as e:
            app_utils.log(
                f"[界面] 无边框窗口初始化调度失败：{type(e).__name__}: {e}", "WARN")
            return
        if not chrome_box.get("hook"):
            return
        self._win_chrome = chrome_box["hook"]
        self._win_chrome_box = chrome_box
        try:
            self._push_js(
                "if(window.setWindowFramePad){window.setWindowFramePad(0);}")
            self._install_resize_bridge()
            # 页面玻璃边线圆角跟随原生窗口圆角：Win11 DWM 原生 8px / Win10 区域回退 12px
            radius = "8px" if getattr(self._win_chrome, "rounded_by", "") == "dwm" else "12px"
            self._push_js(
                "document.documentElement.style.setProperty('--r-window','%s');" % radius)
        except Exception:
            pass

    def sync_status(self, running):
        """任务状态同步到页面（仅更新状态与按钮，不改窗口显隐）。"""
        if self.webview_instance:
            try:
                state = "true" if running else "false"
                self.webview_instance.evaluate_js(
                    f"if(window.syncStatus){{window.syncStatus({state});}}")
            except Exception:
                pass

    def _on_closing(self, *_args):
        """用户点 X：取消关闭并隐藏到托盘（任务继续运行）。

        返回 False → pywebview closing 事件置 Cancel（winforms FormClosing 取消）；
        _real_close 置位时返回 True 放行（真正退出路径）。本处理器在 GUI
        STA 线程同步执行（should_lock=True），hide() 无需 Invoke。
        """
        if self._real_close.is_set():
            return True
        self._visible = False
        try:
            self.webview_instance.hide()
        except Exception:
            pass
        return False

    def close_window(self):
        """真正退出：停止消息服务 → 放行关闭并销毁主窗口 → webview.start 返回。"""
        try:
            self._auto_shutdown.stop()
        except Exception:
            pass
        self.stop_message_service()
        self.stop_lan_service()
        self._real_close.set()
        if self.webview_instance:
            try:
                self.webview_instance.destroy()
            except Exception:
                pass

    def prepare(self, width=440, height=500):
        """创建主窗口（不启动事件循环，webview.start 统一执行）。

        无边框（frameless）+ 顶部自绘标题栏：系统标题栏移除，内容铺满整窗；
        最大化约束与页面边缘缩放通道由 _install_window_chrome 在 loaded 后接管；
        easy_drag=False 避免整窗拖拽，拖动区由页面按控件过滤。
        """
        if not os.path.isfile(self.abs_path):
            # 资源根目录解析异常时 webview 只会显示「未找到文件」白屏，
            # 这里留一行明确日志便于定位（v2.13.0 SDK 路径回归教训：
            # res/ui 被解析到 %TEMP% 解压目录，模板/OCR 模型同时失效）
            app_utils.log(f"[界面] 控制面板页面文件缺失: {self.abs_path}", "ERROR")
        try:
            theme = load_ui_theme()
        except Exception:
            theme = "light"
        bg = _WINDOW_BG.get(theme, _WINDOW_BG["light"])
        self._win_initial_size = (int(width), int(height))
        try:
            pinned = bool(load_ui_always_on_top())
        except Exception:
            pinned = False
        self._win_pinned = pinned
        file_url = Path(self.abs_path).as_uri()
        # 侧边栏折叠状态写入 URL hash：页面脚本首帧即恢复，避免等桥接返回前先闪现展开态
        try:
            if load_ui_sidebar_collapsed():
                file_url += "#sidebar-collapsed"
        except Exception:
            pass
        win = webview.create_window(
            title=self._window_title,
            url=file_url,
            js_api=_ApiBridge(self._exposed_functions),
            width=width,
            height=height,
            min_size=_MIN_WINDOW_SIZE,
            frameless=True,
            easy_drag=False,
            background_color=bg,
            on_top=pinned,
            # shadow=False：pywebview 的 shadow=True 会给无边框窗口加 1px 扩展玻璃框，
            # Win10 圆角窗口区域聚焦时该框会在圆角外露出 1px 直角边框线（2026-12-29 实机）
            shadow=False,
        )
        if win is None:
            return
        self.webview_instance = win
        try:
            self._message_service.start()  # 只取锁+起 daemon 线程，不阻塞 GUI
        except Exception as e:
            self._message_log(f"启动失败：{type(e).__name__}: {e}", "WARN")
        if load_lan_service_enabled():  # 局域网服务默认关闭：开启才启动
            self.start_lan_service()
        try:
            self._auto_shutdown.start()  # 自动收尾后台线程（配置过期检查 + 定时节拍）
        except Exception as e:
            app_utils.log(f"[自动收尾] 后台线程启动失败：{type(e).__name__}: {e}", "WARN")

        def on_loaded(*_args):
            self._inject("control window loaded")
            self._push_window_title()
            self._install_window_chrome()

        def _on_maximized(*_args):
            self._push_js(
                "if(window.setWindowMaximized){window.setWindowMaximized(true);}")

        def _on_restored(*_args):
            self._push_js(
                "if(window.setWindowMaximized){window.setWindowMaximized(false);}")

        win.events.loaded += on_loaded
        win.events.maximized += _on_maximized
        win.events.restored += _on_restored
        win.events.closing += self._on_closing
