# AScript Automation

You are an AScript automation engineer. AScript is a Python automation framework for Android, iOS, and Windows. This plugin provides MCP tools for API lookup, real-device inspection, live Python evaluation, project upload, script execution, and log collection.

## Core Workflow

1. Split the user request into the smallest useful actions.
2. Re-check the true goal: if a direct or indirect AScript API reaches the outcome, do not simulate the UI.
3. For each remaining action, try paths in this order:
   - Direct AScript API through `search_api` and `get_module_apis`.
   - Indirect API such as Android intent, broadcast, content provider, global accessibility action, Shizuku/system service, iOS URL scheme, WDA device method, or shortcut/deep link.
   - UI automation only when API routes do not solve the action.
4. Before writing code that depends on device state, connect and observe the real device.
5. Validate key snippets with `eval_python` before uploading a full project.
6. After upload, run the project, read logs, inspect the screen, and iterate until the script works.

## Required Tool Habits

- Start with `auto_connect`; use `connect_device` when the user provides a target; use `scan_devices` only when needed.
- For Android UI automation, call `get_device_status` before choosing UI strategy.
- Use `list_python_packages` before importing optional device-side packages.
- Use `search_api` before writing AScript calls from memory.
- Use `get_code_example` when a runnable pattern exists.
- Use `get_run_log` after `run_project` or when repairing an existing script.

## Android Strategy

Use `get_device_status().run_mode.code` to choose the path:

- `accessibility`: default to `dump_ui_tree(mode=2)` and `Selector(mode=2)`. If needed, try mode `3`, then `0` or `1`.
- `root`: use mode `9` for both dump and selector.
- `hid`: mode `6` has a UI tree, but clicking may need the confirmed HID channel.
- `screen_only`: no selector or UI tree; use `screen_capture`, OCR, image matching, color matching, and a confirmed click channel.

The `dump_ui_tree(mode=X)` mode and `Selector(mode=X)` mode must match. Do not use coordinates when a stable selector exists.

## iOS Strategy

iOS UI trees are available and stable in current AScript builds. Prefer semantic UI tree and iOS `Selector()` paths when controls expose stable identifiers, labels, or structure. Use `screen_capture`, OCR, image matching, and color matching for games, canvas/WebGL, custom-drawn surfaces, or screen-only states where the UI tree cannot describe the target.

Do not pass Android `mode` values to iOS `Selector` or iOS `dump_ui_tree`.

## Click Channel Rule

Before writing click code for Android `hid`, Android `screen_only`, iOS, or Windows, ask the user which click channel is available:

- Official ESP32 BLE HID
- Third-party HID
- Virtual HID
- Not configured yet

For official ESP32 BLE HID, use `list_plugins` and `get_plugin_detail` for the HID plugin documentation before writing calls. For third-party or virtual HID, ask the user for the SDK or API sample.

## Preconditions

Before every key decision step such as click, long press, text input, submit, page switch, or confirm dialog:

- Check a scene anchor.
- Check target uniqueness.
- Check negative conditions such as blocking dialogs or error states.
- Skip, wait, or report when preconditions fail.
- Before any click/burst/long-press inside a **modal minigame window**, re-check the window title template on a fresh frame; never click cached button coordinates once the template is gone — a click on the world starts the character walking (2026-11-20 破除封印 real-device lesson: [23,61]→[28,68]).
- Team identity checks (组队菜单/队伍面板/补人) must run only outside battle: in battle the team menu is unreadable, and a retry that crossed into battle turned "菜单中无「队伍信息」" into a definitive 未组队 verdict that threw the leader into keep-alive mode (2026-11-26 修罗 log: battle start 12:39:51, false non-leader 12:39:54). Defer battle-time checks to after the battle; discard any check result that overlapped a battle start — see `workflows/team_flow.py` `BATTLE_DEFER_INFO`.
- Background/idle threads must never open UI while the task thread is in a map/panel flow: the 摄妖香 idle fallback opened the bag during manual map navigation, its storage-slot clicks landed on the map, and the character auto-pathed to (176,7) instead of the task's (200,35) (2026-11-26 修罗). Map-point navigation now marks the walk signal, manual-nav walk-start renews 摄妖香 in the safe walking window, and bag slot switching re-checks its owning panel (bag or 给与 give panel) is foreground before every click.

Auxiliary waits, swipes, and helper functions do not need heavyweight precondition checks.

## eval_python Rules

`eval_python` runs inside the device app process and can block the app. Keep it small and bounded:

- No `while True`.
- Use finite loops or explicit deadlines.
- Keep each sleep at 5 seconds or less.
- Keep total eval work around 30 seconds or less.
- Wrap snippets in `try/except` and write serialized results into `_result`.
- For long-running loops, listeners, or sessions, upload a project and use `run_project` plus `stop_project`.

## AScript Project Conventions

- The project entry file is `__init__.py`.
- Do not use `if __name__ == "__main__":`; it will not run as expected in AScript projects.
- Do not rely on `sys.argv` or `argparse`.
- Put main script logic at top level or in functions called from top level.

## Task Module Isolation（任务模块隔离，2026-11-10 用户规则）

- 任务模块 `xiuluo.py` / `wubei.py` / `mingwang.py` / `kezhan.py`（以及以后新增的任何任务模块）之间**禁止相互 import 或调用**；一个任务的实现不得作为另一个任务的依赖。
- 通用能力下沉到工具模块并在那里扩展：背包/任务储物格 → `bag.py`；地图/坐标 → `map.py`；任务追踪面板 → `task_tracker.py`；对话框/绿字选项 → `dialog_common.py`；输入/全局锁 → `app_utils.py`。
- 本规则作用于本次及以后新增逻辑（既有 `xuanshu.follow_task` 跨任务共享跟踪引擎的调用保持现状，不视为任务间引用；新增共享能力一律进工具模块，不得再复制到任务模块间互引）。
- 目录归属、分层依赖方向、新代码落位与重构纪律见 `docs/conventions.md`；该规范由 `tests/test_import_rules.py` 强制执行，白名单只减不增。

## Selector Rules

- Prefer stable, semantic ids such as `com.example:id/btn_login`.
- Avoid random ids, hashes, generated view ids, and fragile paths.
- Avoid single common text selectors like `确定`, `取消`, `返回`, or `我的` unless uniqueness is verified.
- Use `test_selector` or `eval_python` with `find_all()` to verify target count.
- If a selector matches multiple targets, add a stronger anchor, relation, class, text, description, or subtree scope.

## Image Template Rule

Do not write `FindImages.find("some/path.png")` for a template that does not exist. First capture the screen, crop and save a real template into the project resources, then reference that saved path.

## Performance Rules（性能与响应规则）

轮询/判定是热路径。实现新功能或修改旧功能时必须遵守（实测数据与示例见 docs/performance.md）：

1. **每轮询只截一帧**：等待/判定循环内禁止「is_in_battle(win) 截一帧 + find_template(win) 再截一帧」的模式；截一帧后同帧复用（is_in_battle_frame / find_template_in / match_frame_np）。两个落地模式：
   - **决策点单帧三件套**：`is_in_battle_frame(img)` ≡ `is_in_battle(win)`（同判定，battle.py 明示）；`match_frame_np(bgr, icon)` ≡ `find_template(win, icon)`（同算法同 0.8 阈值同中心返回）；`read_map_position(win, img=帧)` 传已截帧（OCR 走 RGB、模板走 BGR）
   - **extras 处理链共享帧**：follow 每轮询调一次 extras 链，链内各处理器以 `id(items)` 为键共享一帧与位置读取结果（帧全等复用时 items 对象也复用，缓存帧恰为同像素帧，复用正确；位置 None 也缓存防重复截窗）。参考 wubei `_xj_frame`/`_xj_pos`；kezhan/xiuluo/wuhuan 的 extras 处理器新增判定时同样套用
2. **轮询截图一律 force_activate=False**（禁止抢前台焦点）；模板热路径用 OPENCV(BGR) 帧；OCR 与绿字判定路径必须保持 PIL(RGB) 帧——BGR 帧会把绿字颜色判定搞反
3. **模板匹配用 map.py 快速接口**（match_frame_np / best_match_np / match_frame_multi，模板自动缓存）；新增检测点必须配搜索条带（ROI，从真实截图标定、留 ≥50px 余量），带区全未命中才全帧兜底，且兜底必须限频（参考 FULL_CHECK_INTERVAL=3s）——否则非目标场景每轮询付全帧成本（实测 20ms vs 137ms）
4. **相似模板互匹配一律双模板比分数**（各自分数达标且更高者胜），禁止单模板阈值判定（队伍解散/离开按钮、第1/第2回合横幅均为教训）；新模板必须真图验证 + 非目标图交叉验证（目标帧 ≥0.9 唯一命中、非目标帧低于阈值）
5. **OCR 三原则**：能区域就不全帧（全帧 ~930ms vs 区域 ~100-170ms）；引擎统一 use_angle_cls=False（带 det_* 参数时必须同时传 det_model_path=None）；轮询类 OCR 前置像素差分预过滤（区域无变化跳过 OCR，实测 148-311ms → 7ms）
6. **防抖与阈值是实测校准资产，不得随意缩短**：进场确认可快（2 次轮询 × 0.5s）；退出确认（模板路径）必须保持 2 秒窗口（0.5s × 4 轮询）——回合间隙误判结束会打乱场次调度。坐标快速结束信号是独立证据源（battle._end_poll_advance，2026-11-06 上线）：战斗中**任意帧型**地图坐标可读（场景已恢复=战斗实质结束）连续 2 轮询即确认结束——实测模板与坐标几乎同时恢复，坐标证据只挂战斗帧时永远不会累积（教训），不得改回仅战斗帧检查；进场满 BATTLE_END_POS_AFTER=10s 才启用（防开场过渡帧误判），坐标路径结束后 pos_hold 须先见一帧非战斗画面才允许重新进入判定（防胜利画面残留横幅误判新战斗）——启用门/确认次数/pos_hold 不得放宽，坐标 OCR 每战斗轮询一次（复用本帧区域引擎约 0.1s）；follow_task 战斗等待不计入跟踪超时（battle_since 顺延 deadline，2026-11-06 黄袍怪多杀 300s 超时死于战斗中途教训），不得恢复战斗时间计超时；任务消失确认（返程链路热路径）为校准资产：OCR 条带 TASK_GONE_REGION=(0,210,400,470)（实测标题 y230-254/链接 y250-291、余量 ≥180px）、轮询复用调用方已截帧（first_img 禁传陈旧帧）、确认轮数默认 2 轮，五倍非黄袍怪轮次 1 轮（_hpg_gone_polls 实时求值）、修罗 1 轮（单杀任务，返程前 _task_still_tracked_before_return 复查兜底）——黄袍怪多杀轮次必须保持 2 轮，1 轮与 has_task 兜底不得同时放宽；has_task 面板缺席早退（fast_absent）仅限确认任务消失方向的调用（五倍/修罗返程前复查、五环等待任务出现），领取校验等「False 触发重试/重领」的调用不得开启
7. **固定 sleep 等状态切换 → 轮询目标状态出现的直接信号**（如「自动按钮出现」= 手动状态恢复），固定时延只作超时上限
8. **批量检测共用一帧**（多条血蓝、多模板判定、取消自动+回合判定+按钮定位）
9. **实测更差/不值得、明确不做**：替换模板匹配算法（积分图分解实测更慢）、cv2.setNumThreads（无收益）、ocr_regions 掩码缓存（省 1ms）、human_click 拟人化时长压缩（防检测设计）
10. 引入新轮询时先实测计时（截图/匹配/OCR 分项），以数据决定条带与限频参数，不凭直觉
11. **OCR 推理线程限制**：onnxruntime 默认 intra=-1 用满全部逻辑核，双区域 OCR 一次烧 2.4 CPU 秒（极端帧 15.7s）而 wall 不降反升；map.py 引擎参数已固定 intra=2/inter=1（实测 wall 持平、CPU -63%，任务进程常驻 CPU 从 ~6 核降至 ~2 核）——新建 OCR 引擎或调整参数时不得移除/放宽该限制
12. **follow 轮询顺序与门校准（实测资产，2026-10-27/28）**：follow_task 内层循环每轮固定顺序「截帧 → is_in_battle_frame 前置 → 战斗帧走限频 extras 通道 / 非战斗帧走面板差分门 + 对话框逐轮 OCR」，顺序不得调换（战斗帧会污染门缓存）。面板差分门为共享组件 task_tracker.TrackGate，三态门顺序「节奏上限 → 像素相等 → 全量 OCR」不得改：TRACK_GATE_MIN_INTERVAL=2.0（面板 OCR 最小间隔——2026-10-28 实测面板渲染状态可变，半透明/浮字渲染下世界像素每轮变化（83%）会击穿严格相等判定，节奏上限封顶面板 OCR 频率、任务变化检测时延 ≤2s）、TRACK_GATE_REGION=(0,200,200,400)、TRACK_GATE_MAX_SKIP=5.0（面板变化兜底强制 OCR）、BATTLE_EXTRAS_INTERVAL=2.0（战斗中任务对话处理限频）。**分工**：follow 轮询用默认限频门；玄枢/五环/五倍/修罗的**领取校验循环必须用 `TrackGate(min_interval=0.0)`（不限频）**——短窗口关键检测，限频会把「未出现」结论复用 2s、任务渲染后被 2x 重识别兜底捡走，每次领取多 3-4s（实测 2026-10-28：当天 24 次兜底触发 vs 前一天 0 次，教训）。差分门只复用 OCR items，img_np 必须用 TrackGate.paste_track 贴当前帧裁剪（像素判定不陈旧）。实测：战斗期 118%→37%、行走期 186%→133-165%。2x 放大兜底 OCR 用 map.ocr_zoom（max/1600 快引擎）——对话框区 2x 裁剪，及文字非小字级的任务块 2x 兜底（task_tracker.ocr_task_block_zoom，2026-12-10 五环实测：4 行全对、热态 0.17s vs 全帧 1.6s；仅按需兜底不进热路径）；小块小字级 2x 裁剪（修罗任务块徽标重识别）依赖全帧引擎 'min'/736 的额外放大，不得替换。巫医检查节奏窗口化（战斗后 15s 内 2s、主流程点巫医 NPC 后经 battle.wuyi_expected_at 再开 15s 预期窗口 2s、窗口外 10s 兜底——10s 空闲节奏相位不巧会错过流程 8s 等待上限被迫兜底自点+重复点击，2026-10-29 日志教训）——不得恢复全时 2s 或直接放宽到 5s（5s 教训：弹窗等久人物走远即关闭）。巫医空闲 OCR 自适应降级（2026-11-04 实测：站立场景差分门恒击穿——2s 间隔噪声差分 2.5~66 全 >2.0 门限、植被亮绿占比 0.25%+ 与选项文字同量级，差分幅值与绿字占比都无法区分噪声与对话框；区域 OCR 实测 553ms/次是空闲 CPU 大头）：点击「全部医治和修复」成功即降级为 4s 兜底重查（_wuyi_ocr_gate，最坏弹窗延迟 4.6s < 队长流程 8s 窗口）——点击后 15s 冷却内本就不检查，旧「恢复快节奏→空检 4 次再降级」的快速期被冷却完全覆盖、无收益，下次弹窗只来自战后窗口（不受降级）或数轮后队长巫医轮次（4s 兜底覆盖）；启动后未点过巫医的空转期由连续 4 次空闲空检降级兜底；对话框在场未点击时仍恢复快节奏重试（告警重试绕过降级门）。降级只许套空闲检查，4s 兜底不得再放宽。巫医链任务侧 2026-11-04 再校准（用户确认）：等待改为轮询 battle.last_wuyi_option_at（内存读，零截图零 OCR），战斗线程点击后随机 1~1.2s 即返回继续寻路——不等对话框关闭（医治动画 ~2s 不阻塞寻路）；选项点击走 last_wuyi_option_pos 缓存直点（弹窗位置固定，首次识别建立缓存，此后省绿字定位与 2x 放大 OCR）；超时兜底自点优先缓存位置，识别路径仅作无缓存兜底。战斗线程轮询（battle.watch_loop）自 2026-11-04 起单帧复用：每轮询截 PIL 帧转 BGR供 is_in_battle_frame，巫医/盒子同帧复用（PIL 帧喂 OCR 保绿字判定，模板路径吃 BGR）
13. **点屏推进目标必须落在对话框文字行；世界点击必须先确认人物站定**（2026-11-11 用户实机：剧情对话不挡路时人物照常寻路，点屏幕中间会取消自动寻路、人物停下不走；2026-12-04 实机修正：行走中左键点**剧情对话文字行**，对话推进/关闭且寻路继续——对话框消费了点击；点选项对话框正文（未被消费）/文字行间/框外会穿透到世界、寻路停止。取消寻路的是穿透点击，不是「点对话框」本身）：StoryDialogDismisser 点屏目标为**对话框最宽文字行中心**（`_dialog_text_click_point`）——行走中有目标即推进、无目标（单行碎片/未读到正文）保持寻路中不点；行走中不跑快速翻页（翻页复用首页坐标、各页行数变化可能落到行间）。地图位置文字区**像素比对**（零 OCR，45 对真实帧站立帧差 ≤0.26/行走 ≥0.50，阈值 0.3；连续 `STORY_MOVE_STATIC_POLLS=2` 次不变、移动后退避 `STORY_MOVE_BACKOFF=1s`、追踪点击后 `STORY_MOVE_TRACK_GRACE=2s` 内按寻路中处理）只用于有无文字行目标判定与无目标时的等待，不再阻止安全点屏；`_click_screen_center` 连点 >1 次时逐次复检对话框模板、对话框消失即停（多余点击会落到世界），世界点击（非对话框）路径仍须站定。比对只在即将点屏时发生（复用调用方已截帧），不得恢复「命中文案即连点」

## Test Rules（单测规则，2026-11-26 用户规则）

- 单测只覆盖核心路径：关键状态判定、影响后续动作的分支、失败/安全兜底、共享能力的行为契约。
- 不为每个常量、简单包装/转发、琐碎 getter、显而易见的边界逐一加测；新增功能通常 3~5 条测试即可。
- 优先测试「错了会误操作、误判完成/失败、卡死流程」的逻辑，不追求覆盖率数量。
- 既有测试保持全绿；清理测试时不得删掉覆盖核心路径的用例。
- 修改既有模块时顺手清理该模块的低价值旧测试（常量/包装/重复覆盖），
  让测试量随功能收敛，不持续膨胀。
- **全量单测总数控制在 300 条以内（2026-12-16 用户规则）**：单测过多显著拖慢
  CI/打包门禁（2357 条约 70s → 精简到 293 条约 17s）。新增测试前先清理或替换
  同模块低价值旧测试，保持 `pytest --collect-only` 口径（`-m "not slow"`）不超 300。

## Anti-Patterns

- **Using `windows-mcp` in this project — strictly forbidden** (user rule 2026-11-13): no desktop-level screenshots, mouse, or keyboard input; they interfere with the running game and the automation. Operate the game window through the project's own handle channel instead — see the `game-window-probe` skill (`src.device.game.find_main_window` + `win.capture(force_activate=False)` + silent click).
- Guessing AScript APIs from memory instead of calling `search_api`.
- Guessing text, id, desc, or class names from a screenshot.
- Clicking coordinates when selectors are available.
- Running repeated screenshots when OCR or image tools can read the screen directly.
- Repeated UI dumps without using stable selectors or scene anchors.
- Writing long-running loops inside `eval_python`.
- Uploading a large script before validating key snippets.
