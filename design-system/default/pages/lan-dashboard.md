# 局域网控制台页面覆盖规则（lan-dashboard）

> 覆盖 `design-system/default/MASTER.md` 中与本页冲突的条目；其余沿用 Master。

## 定位与模式

- 产品类型：RPA / 自动化运维大屏（10 设备 × 10 窗口 = 100 窗口）。
- 模式：深色终端为主（`body.light` 提供浅色），高密度 9/10，动效 3/10，Variance 5/10。
- 数据模式：Real-Time Monitoring + Data-Dense Dashboard（技能检索结果：Status Page /
  RPA Dashboard / Data-Dense Dashboard / Real-Time Operations）。

## 颜色（语义令牌，禁止在组件里写裸 hex）

- 深色：`--bg #020617`、`--panel #0E1223`、`--panel2 #151B30`、`--border #27324A`、
  `--text #F8FAFC`、`--muted #94A3B8`。
- 状态：运行 `--accent #22C55E`、注意 `--warn #F59E0B`、异常 `--danger #EF4444`、
  信息/队伍 `--info #38BDF8` / `--team #A78BFA`、选中/当前 `--gold #EAB308`。
- 装订规则：状态不单靠颜色——徽章同时带文字（运行中/未登录/有告警/离线）；
  缩略图上的状态胶囊使用深色玻璃底（`rgba(2,6,23,.76)`）保证图像上方对比度。
- 浅色：背景 `#F1F5F9`、面板 `#FFFFFF`、正文 `#0F172A`、次要 `#334155`、
  强调 `#15803D`，强调按钮文字 `#FFFFFF`；保持 4.5:1 正文对比。

## 排版

- 标题/正文：`"Fira Sans", "Segoe UI", "Microsoft YaHei", "微软雅黑", system-ui, sans-serif`；
  数字/ID/时间/日志：`"Fira Code", "Cascadia Mono", Consolas, monospace`（`font-variant-numeric: tabular-nums`）。
- 不引入 Google Fonts 外链：局域网/离线环境必须可独立渲染，未装 Fira 时回退系统字体。
- 密度：正文 11-13px、卡片标题 12.5px、KPI 数值 16px、标签 9.5-10px；
  圆角：卡片 10px、按钮/输入 6-7px、状态胶囊 999px。

## 实时数据与预览（Real-Time Operations 规则）

- 实时优先：SSE 推送状态（连接即推、变化即推、动作即推、10s 心跳）；显示
  `实时 / 轮询 / 重连中 / 离线` 与最近事件时间，断线自动退避重连并降级 5s 轮询。
- 100 窗口：主页面卡片内直接展示缩略预览；**默认静图一帧**（IntersectionObserver
  视口懒加载、全局 2 并发同实例串行、无定时轮询）；**鼠标悬停该卡片**时升级为
  `/api/live` 二进制 JPEG 帧视频流（15fps、560px、canvas 绘制、绿边+「实时」胶囊），移开/离屏/
  隐藏立即 AbortController 断流并保留最后一帧；顶栏「悬停实时」开关可关闭。
- 陈旧与错误必须可见：缩略图显示最后更新时间、错误覆盖层说明原因并保留上一帧、
  离线实例整块置灰、异常卡片红边+红胶囊+告警计数。
- 渲染纪律：卡片 DOM 只做签名增量更新，不整页重建；不因状态刷新重置滚动、
  搜索框或缩略图。

## 交互与可达性

- 顶栏：品牌 + 6 个 KPI（设备/实例在线/窗口/运行中/异常/离线窗口）+ 实时胶囊 +
  搜索 + 预览频率 + 暂停预览 + 刷新 + 主题；第二行筛选 chip（带计数）+ 可见/预览/
  更新时间元信息。所有控件含可见 focus ring、键盘可达、图标按钮带 aria-label。
- 卡片：点击缩略图或「详情」打开居中详情弹窗（大图 1/2/5 秒 + 完整状态 + 方案
  切换 + 日志 + 启停）；「日志」打开日志弹窗；启停按钮直接操作。不提供侧边抽屉。
- 批量：仅单实例「全部启动/全部停止」；跨设备不提供一键全启。
- 移动端：卡片单列、按钮最小触控高度 36-40px、无横向滚动；`prefers-reduced-motion`
  关闭所有过渡与脉冲动画。
- 禁止：emoji 当图标（统一内联 SVG）；hover-only 操作；布局抖动 hover 缩放；
  无反馈的长耗时操作（操作按钮 disabled + 状态更新）；固定像素大容器（用
  `max-width: 1920px` + 响应式网格）。
