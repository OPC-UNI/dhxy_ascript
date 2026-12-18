---
name: huafu-rune-register
description: 300环画符/庭院制符小游戏的符文配方入库。当前制符窗口的符文若已在库（左纸掩码命中 res/huafu_runes.json）就直接按库内配方试画到右纸并校验「完成」按钮绿框（只画不点完成），不用再问用户；未入库才用实机确认绿框后的成功帧与本次成功运笔点列生成符文掩码模板（res/img/huafu_rune_<id>.png，3 通道）并追加/更新 res/huafu_runes.json 配方。当用户说「新符文画成功了，存下来」「给这张符文建掩码模板」「加入符文配方库」「这张符文验证完了」「把这张符文画出来」时使用。
---

# 符文配方入库（画符）

把**实机验证成功**的一张符文固化成配方：左纸墨迹掩码（识别用）+
本次运笔点列（回放用）。之后同一符文再次出现时，`huafu.play()` 先按
掩码命中配方（同符文逐像素一致，实测 IoU=1.000，换符纸背景也命中），
直接按已验证画法回放，不再走骨架推断。

**已入库就直接画**：进入本 skill 先跑 `draw_rune.py`——左纸掩码命中
配方库就按库内配方静默试画到右纸（只画不点「完成」）并校验绿框，
**不要再停下来问用户要不要画/刷新**。只有未入库（退出码 2）才走下面的
新符文入库流程。

## 铁律

- **验证期不要点「完成」**（用户 2026-11-28 规则）：成功信号是「完成」
  按钮边框由灰变绿（70x38 ROI 绿色像素 0→363，阈值 ≥150）。生产代码
  才点完成；探针/入库阶段只画不点。
- 只用项目自身窗口通道（`src.device.game.find_main_window` +
  `win.capture(force_activate=False)` + 静默拖拽）；严禁 windows-mcp /
  桌面级键鼠（CLAUDE.md 禁用）。
- 入库的运笔必须来自**同一窗口状态的成功帧**：窗口拖动/重开会让锚点
  变化，脚本按帧内锚点换算坐标，跨帧混用会错位。

## 第一步：已入库就直接画

```bash
cd <仓库根>
python .claude/skills/huafu-rune-register/scripts/draw_rune.py
```

脚本做的事（全程走项目自身窗口通道，静默拖拽，`force_activate=False`）：
- 枚举主窗口找制符窗口（「重画」锚点命中）；`--role <账号ID>` 可指定多开窗口；
- 裁左侧符纸墨迹掩码，按 IoU 匹配 `res/huafu_runes.json`
  （`RUNE_MATCH_THRESHOLD=0.85`；同符文 1.000，不同符文 ≤0.37）；
- **命中**：按库内配方运笔到右纸（与 `huafu.play()` 同一套
  `_simplify → _draw_points`（模板笔宽变点距重采样）`→ drag_path`，
  `DRAW_FLAT_INTERVAL=16ms`），**不点「完成」**，随后取帧复核「完成」
  按钮 ROI 绿色像素（≥150 = 绿框亮起 = 画对）并打印 SUCCESS；
  - 绿框本来就亮着：不重复画，直接报已成功；
  - 右纸有残留墨迹且绿框未亮：先用当帧复核锚点再静默点「重画」清空右纸
    后重画（重画不换符文，清空后复核 id 不变才继续）；
- **未命中**：退出码 2 并打印当前掩码 md5 与最高 IoU → 走下面
  「新符文入库」流程（在制符窗口重新试画并记录成功帧 + winner）。

选项与退出码：
- `--dry-run` 只识别并打印结果，不运笔；
- `--save` 绿框亮起后把成功帧 + winner JSON 存到临时目录
  （`hf_refresh_<id>_success.png` / `hf_refresh_<id>_winner.json`），
  需要随后刷新库内条目时拿它们跑 `register_rune.py`（见下）；
- 退出码：`0`=已画对（绿框亮起）；`1`=窗口不在/定位或绘制失败；
  `2`=符文未入库；`3`=画完但绿框未亮（窗口保持试画后状态，供排查）。
- 绿框亮起即完成，报告 id / IoU / 笔数 / 绿像素即可，不要再问用户。

## 新符文入库（左纸符文不在库内）

前提：

1. 制符窗口在场（「重画」按钮锚点可命中）。
2. 这张符文已经画对：**完成按钮绿框亮起**。
3. 手上有成功帧 PNG + 试画脚本保存的 winner JSON：
   ```json
   {"candidate": "single", "strokes": [[[x, y], ...], ...]}
   ```
   `strokes` 是**左侧模板空间的全帧坐标**（试画脚本绘制时统一
   `+huafu.RIGHT_PAPER_DX` 移到右纸）。没有 winner JSON（纯手动画的）
   无法还原笔顺，需回到试画流程重新画一次并记录。

### 步骤

```bash
cd <仓库根>

# 1) 预演（只校验，不写盘）：确认窗口定位、绿框、笔画解析都正常
python .claude/skills/huafu-rune-register/scripts/register_rune.py \
    --frame /tmp/zfN_success_X.png --winner /tmp/zfN_winner.json --dry-run

# 2) 正式入库：写掩码模板 + 配方 JSON + 自检（IoU 必须 ≈1.0）
python .claude/skills/huafu-rune-register/scripts/register_rune.py \
    --frame /tmp/zfN_success_X.png --winner /tmp/zfN_winner.json \
    --note "2026-XX-XX 制符实机：<画法一句话>；完成按钮绿框亮起（未点完成）"

# 3) 相关测试（掩码模板命名/引用/公式库 JSON 扫描）
python -m pytest tests/test_huafu.py tests/test_res_templates.py -q
```

脚本做的事：
- 用 `huafu._locate` 找「重画」锚点 → 裁左侧符纸 → 墨迹掩码；
- 计算 `id = md5(mask)[:8]`，掩码存 `res/img/huafu_rune_<id>.png`
  （**必须 3 通道**：灰度 PNG 在 SDK 1.3.29+ 的 IMREAD_UNCHANGED 下崩溃）；
- winner strokes 减去锚点得到配方坐标（左侧模板空间），抽稀后写入
  `res/huafu_runes.json`（同 id 覆盖，不同符文各一条、互不影响）；
- 用写好的库重新匹配该帧，自检必须命中新 id 且 IoU≈1.0；
- 绿框未亮默认拒绝（`--force` 可绕过，确认画对但截图时机特殊时用）。

## 数据格式（res/huafu_runes.json）

```json
{
  "version": 1,
  "note": "画符符文配方库。mask=左侧符纸 inset 区域墨迹掩码(0/255)，按「重画」锚点裁取同尺寸(135x325)；strokes=相对锚点的左侧模板空间点列，播放时 +RIGHT_PAPER_DX 移到右纸。",
  "runes": [
    {"id": "32ba6a4a", "mask": "huafu_rune_32ba6a4a.png",
     "strokes": [[[...], ...]], "verified": "实机验证说明"}
  ]
}
```

- 掩码尺寸固定 135×325（`PAPER_INSET_X/Y` 内缩后的左纸区域）；
- 命中判据 `RUNE_MATCH_THRESHOLD=0.85`（同符文 1.000，不同符文实测
  ≤0.37，区分度足够）；
- 新增掩码不需要改模板引用测试：`tests/test_res_templates.py` 会扫描
  `res/*.json` 里的文件名 token。

## 文档同步（用户约定）

- `src/minigames/huafu.py` 模块 docstring 的「实机画法清单」追加该符文
  一笔（id + 笔数 + 画法要点/踩坑）；
- `README.md` 功能列表里的配方库数量与描述同步。

## 实测坑位

- **重笔画、轻外形**（用户 2026-11-28，最重要）：判定看**自然笔顺/笔画**，
  不是把模板外形描出来。不要为了贴合骨架把笔画拧歪——骨架照描会把
  连笔写成带环的怪形（实机不过）；按自然书写拆分（如实机「天」+「2」
  字形 = 横、横、撇、捺、一个2，五笔）一次通过。
- **自交环字形**（如 32ba6a4a）：骨架是「环弧 + 10px 缺口」，普通最长
  路径只走半圈；配方必须记录「绕环一圈→经缺口回主干」的完整一笔。
- **闭环字形**（如 1ac0c63f）：环可能是独立一笔且最后画；拆成撇+竖
  等多笔的组合实机不过。
- **笔宽由消息点距决定**（用户 2026-11-28：画快线细、画慢线粗）：最终方案
  为固定 **16ms**（≥一帧）间隔 + 按模板局部笔宽**变点距重采样**（点距
  2→18px、6→14px、10→10px、14~18→6px、22→4px；3 次重复 0 抖动）。间隔
  低于一帧（如 6ms/1~2ms）时多条消息挤进同一渲染帧被批处理，实测同参数
  笔宽 4~10px 乱跳、回放偶发整体变粗（2026-12-04 用户实机反馈根因），
  已弃用。配方仍只存路径不存速度；换笔刷/游戏版本需重新标定。
- 符文「重画」只清空右纸、不换符文；同一符文可反复重试同一张。
- 失败回放（如误点打断）不会亮绿框——绿框是可靠的成败信号。
