# -*- coding: utf-8 -*-
"""已入库符文直接试画：取实机帧 → 左纸掩码匹配配方库 → 命中则按库内配方
静默试画到右纸（只画不点「完成」）→ 校验「完成」按钮绿框亮起。

用法（仓库根运行，用项目 venv 的 python）：

    python .claude/skills/huafu-rune-register/scripts/draw_rune.py
    python .claude/skills/huafu-rune-register/scripts/draw_rune.py --dry-run
    python .claude/skills/huafu-rune-register/scripts/draw_rune.py --save
    python .claude/skills/huafu-rune-register/scripts/draw_rune.py --role 286958560

约定：
- 全程走项目自身窗口通道（find_main_window/list_main_windows +
  win.capture(force_activate=False) + 静默拖拽），不抢前台；
- 左纸符文已在 res/huafu_runes.json（掩码 IoU ≥ RUNE_MATCH_THRESHOLD）
  才试画；未入库退出码 2（转 register_rune.py 入库流程）；
- 右纸已有墨迹且绿框未亮：先静默点「重画」清空右纸再画（重画不换符文）；
  绿框本来就亮着：不重复画，直接报已成功；
- 铁律：不点「完成」。绿框亮起（ROI 绿色像素 ≥150）= 画对；验证期只画不点；
- --save：绿框亮起后把成功帧 + winner JSON 存到临时目录
  （hf_refresh_<id>_success.png / hf_refresh_<id>_winner.json），供随后
  用 register_rune.py 刷新库内条目（同 id 覆盖）。

退出码：0=已画对（绿框亮起或原本已亮）；1=窗口/定位/绘制失败；
2=符文未入库；3=画完但绿框未亮。
"""
import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _find_repo_root():
    """从脚本位置向上找仓库根（含 src/minigames/huafu.py 的目录）。"""
    for p in Path(__file__).resolve().parents:
        if (p / "src" / "minigames" / "huafu.py").exists():
            return p
    raise SystemExit("未找到仓库根（向上找不到 src/minigames/huafu.py）")


REPO = _find_repo_root()
sys.path.insert(0, str(REPO))

from ascript.windows.system import R  # noqa: E402

# R 的资源根默认按 sys.argv[0] 目录解析——必须改回仓库根
R._BASE_DIR = REPO

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from src.core import app_utils  # noqa: E402
from src.device import game  # noqa: E402
from src.minigames import huafu  # noqa: E402

GREEN_MIN = 150          # 完成按钮 ROI 绿色像素阈值（灰框 0 / 绿框 363）
GREEN_MARGIN_X = 35      # 完成按钮 ROI 半宽
GREEN_MARGIN_Y = 19      # 完成按钮 ROI 半高
RIGHT_INK_MIN = 40       # 右纸残留墨迹阈值（空白实测 0）
GREEN_POLLS = 3          # 画完等绿框的取帧次数（0.3s + 0.2s + 0.2s）
STROKE_GAP = 0.04        # 笔间隔（同 huafu.play）


def _to_pil(frame):
    """窗口截帧 → RGB PIL Image。"""
    if frame is None:
        return None
    if isinstance(frame, Image.Image):
        return frame.convert("RGB")
    arr = np.asarray(frame)
    if arr.ndim == 3 and arr.shape[2] >= 3:
        return Image.fromarray(cv2.cvtColor(arr[:, :, :3], cv2.COLOR_BGR2RGB))
    return Image.fromarray(arr)


def _capture(win):
    try:
        return _to_pil(win.capture(force_activate=False))
    except Exception:
        return None


def _green_count(pil, anchor):
    """完成按钮 ROI 的绿色像素数（绿框=画对）。"""
    arr = np.asarray(pil)[:, :, :3].astype(int)
    cx = anchor[0] + huafu.FINISH_REL[0]
    cy = anchor[1] + huafu.FINISH_REL[1]
    roi = arr[cy - GREEN_MARGIN_Y:cy + GREEN_MARGIN_Y,
               cx - GREEN_MARGIN_X:cx + GREEN_MARGIN_X]
    if roi.size == 0:
        return 0
    r, g, b = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    return int(((g > r + 12) & (g > b + 12)).sum())


def _right_ink(pil, anchor):
    """右纸墨迹像素数（判定是否有残留画作）。"""
    mask, _origin = huafu._ink_mask(pil, huafu._paper_rect(anchor, right=True))
    return int(mask.sum()) if mask is not None else 0


def _find_huafu_window(role=""):
    """枚举主窗口找制符窗口：返回 (win, pil, anchor) 或 (None, None, None)。

    多开时优先绑定窗口；每个候选窗口都重置 huafu._locate 的全帧兜底限频，
    避免窗口被拖到条带外时因限频漏检。
    """
    wins = []
    try:
        bound = game.find_main_window()
    except Exception:
        bound = None
    bound_hwnd = int(getattr(bound, "hwnd", 0) or 0) if bound is not None else 0
    if bound is not None:
        wins.append(bound)
    for w in game.list_main_windows():
        if int(getattr(w, "hwnd", 0) or 0) != bound_hwnd:
            wins.append(w)
    for w in wins:
        title = getattr(w, "title", "") or ""
        if role and role not in title:
            continue
        pil = _capture(w)
        if pil is None:
            continue
        huafu._last_full_check = 0.0  # 该窗口允许一次全帧兜底
        anchor = huafu._locate(huafu._bgr(pil))
        if anchor is not None:
            return w, pil, anchor
    return None, None, None


def _redraw(win):
    """静默点「重画」清空右纸；返回重画后的 (pil, anchor) 或 (None, None)。

    点之前必须用当帧复核锚点（CLAUDE.md 前置条件规则）：锚点不在场不点。
    """
    fresh = _capture(win)
    if fresh is None:
        return None, None
    anchor = huafu._locate(huafu._bgr(fresh))
    if anchor is None:
        return None, None
    app_utils.human_click(win, anchor[0], anchor[1])
    time.sleep(0.35)
    pil = _capture(win)
    if pil is None:
        return None, None
    return pil, huafu._locate(huafu._bgr(pil))


def main():
    ap = argparse.ArgumentParser(description="已入库符文直接试画（只画不点完成）")
    ap.add_argument("--role", default="", help="多开时按账号 ID 过滤窗口标题")
    ap.add_argument("--dry-run", action="store_true",
                    help="只识别符文并打印匹配结果，不运笔")
    ap.add_argument("--save", action="store_true",
                    help="绿框亮起后保存成功帧 + winner JSON 到临时目录")
    args = ap.parse_args()

    app_utils.set_silent_mode(True)  # 静默拖拽/点击，不抢前台

    win, pil, anchor = _find_huafu_window(args.role)
    if win is None or pil is None or anchor is None:
        print("没有制符窗口在场（主窗口均未命中「重画」锚点）；"
              "请先打开制符窗口（或确认 --role 账号过滤）")
        return 1
    print(f"窗口：{getattr(win, 'title', '')}，锚点 {anchor}")

    paper = huafu._paper_rect(anchor)
    mask, _origin = huafu._ink_mask(pil, paper)
    if mask is None or int(mask.sum()) == 0:
        print("左侧符纸未提取到墨迹（制符窗口状态异常）")
        return 1
    rid = hashlib.md5(mask.tobytes()).hexdigest()[:8]
    score, rune = huafu._match_rune(mask)
    if rune is None:
        print(f"符文未入库：当前掩码 md5 {rid}，最高 IoU {score:.3f} "
              f"（阈值 {huafu.RUNE_MATCH_THRESHOLD}）；"
              "按新符文入库流程走 register_rune.py")
        return 2

    print(f"命中符文配方 {rune['id']}（md5 {rid}，IoU {score:.4f}，"
          f"{len(rune['strokes'])} 笔）")
    green = _green_count(pil, anchor)
    right_ink = _right_ink(pil, anchor)
    print(f"完成按钮绿像素 {green}，右纸墨迹 {right_ink} 像素")
    if green >= GREEN_MIN:
        print(f"绿框已亮：这张符文已画对（{rune['id']}），不重复画")
        if args.save:
            _save_outputs(rune["id"], pil, [])
        return 0
    if args.dry_run:
        print(f"dry-run：将在右纸按 {rune['id']} 配方试画 "
              f"{len(rune['strokes'])} 笔（不点完成）")
        return 0

    if right_ink >= RIGHT_INK_MIN:
        print(f"右纸有残留墨迹（{right_ink} px），先点「重画」清空")
        pil2, anchor2 = _redraw(win)
        if pil2 is None or anchor2 is None:
            print("点「重画」后制符窗口不在场，终止")
            return 1
        pil, anchor = pil2, anchor2
        paper = huafu._paper_rect(anchor)
        mask2, _o = huafu._ink_mask(pil, paper)
        rid2 = hashlib.md5(mask2.tobytes()).hexdigest()[:8] if mask2 is not None else ""
        if rid2 != rid:
            print(f"重画后符文 id 变化（{rid} → {rid2}），终止（防画错符文）")
            return 1
        right_ink = _right_ink(pil, anchor)
        if right_ink >= RIGHT_INK_MIN:
            print(f"重画后右纸仍有墨迹（{right_ink} px），终止")
            return 1
        print("右纸已清空")

    recipe, rid3, sc3 = huafu._recipe_strokes(pil, paper, anchor)
    if not recipe or rid3 != rune["id"]:
        print(f"配方取用失败（{'有' if recipe else '无'}笔画，id {rid3}）")
        return 1
    dist, dorigin = huafu._template_distance(pil, paper)
    if dist is None:
        print("模板笔宽不可用，按默认点距运笔")

    drawn = []
    for i, points in enumerate(recipe, start=1):
        pts = huafu._simplify(points)
        if len(pts) < 2:
            continue
        run_pts = huafu._draw_points(pts, dist, dorigin)
        print(f"第 {i} 笔：{len(run_pts)} 点，起 {run_pts[0]} 止 {run_pts[-1]}")
        app_utils.drag_path(win, run_pts, step_px=huafu.DRAW_MAX_SPACING,
                            move_interval=huafu.DRAW_FLAT_INTERVAL)
        drawn.append([tuple(p) for p in run_pts])
        time.sleep(STROKE_GAP)
    if not drawn:
        print("没有可画的笔画")
        return 1

    green = 0
    pil2 = None
    gone = False
    for attempt in range(GREEN_POLLS):
        time.sleep(0.3 if attempt == 0 else 0.2)
        pil2 = _capture(win)
        if pil2 is None:
            print("画完后截帧失败")
            break
        a2 = huafu._locate(huafu._bgr(pil2))
        if a2 is None:
            gone = True
            break
        green = _green_count(pil2, a2)
        print(f"绿框像素 {green}（第 {attempt + 1} 次取帧）")
        if green >= GREEN_MIN:
            break
    if green < GREEN_MIN:
        if gone:
            print("画完后制符窗口消失（可能已由用户点「完成」/关闭），"
                  "未能复核绿框；以任务推进为准")
        else:
            print(f"试画未过：完成按钮未亮绿（最高绿像素 {green}），"
                  "窗口保持试画后状态；按 skill 流程排查画法")
        return 3

    print(f"SUCCESS：{rune['id']} 按库内配方试画通过，"
          f"完成按钮绿框亮起（绿像素 {green}），未点完成")
    if args.save:
        _save_outputs(rune["id"], pil2, drawn)
    return 0


def _save_outputs(rune_id, pil, drawn):
    """保存成功帧与 winner JSON（左侧模板空间全帧坐标）到临时目录。"""
    if pil is None:
        return
    out_dir = Path(tempfile.gettempdir())
    frame_path = out_dir / f"hf_refresh_{rune_id}_success.png"
    pil.save(frame_path)
    print(f"成功帧：{frame_path}")
    if not drawn:
        print("本次没有运笔（绿框原本已亮），不写 winner JSON")
        return
    winner_path = out_dir / f"hf_refresh_{rune_id}_winner.json"
    winner = {
        "candidate": f"refresh-{rune_id}",
        "strokes": [[[int(x) - huafu.RIGHT_PAPER_DX, int(y)] for (x, y) in s]
                    for s in drawn],
    }
    winner_path.write_text(json.dumps(winner, ensure_ascii=False),
                           encoding="utf-8")
    print(f"winner：{winner_path}（strokes {[len(s) for s in drawn]}）")


if __name__ == "__main__":
    sys.exit(main())
