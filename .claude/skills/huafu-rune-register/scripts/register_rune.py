# -*- coding: utf-8 -*-
"""新符文配方入库：成功帧 + 运笔点列 → 掩码模板 + res/huafu_runes.json。

用法（仓库根运行，用项目 venv 的 python）：

    python .claude/skills/huafu-rune-register/scripts/register_rune.py \
        --frame /tmp/zfN_success_X.png \
        --winner /tmp/zfN_winner.json \
        --note "2026-XX-XX 制符实机：<画法>；完成按钮绿框亮起（未点完成）"

约定：
- frame：制符窗口的成功帧（「完成」按钮绿框亮起，验证期不点完成）。
- winner：试画脚本保存的 JSON，{"candidate": "...", "strokes": [[[x,y],...],...]}，
  坐标为**左侧模板空间的全帧坐标**（试画脚本绘制时 +RIGHT_PAPER_DX 移到右纸）。
- 输出：res/img/huafu_rune_<id>.png（3 通道）+ res/huafu_runes.json
  追加/覆盖同 id 条目，并用写好的库回匹配该帧自检（IoU 必须 ≈1.0）。

退出码非 0 即失败：窗口未命中、绿框未亮（未加 --force）、笔画为空、
自检不通过都会拒绝写盘/报错。
"""
import argparse
import hashlib
import json
import sys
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

from src.minigames import huafu  # noqa: E402

GREEN_MIN = 150          # 完成按钮 ROI 绿色像素阈值（灰框 0 / 绿框 363）
GREEN_MARGIN_X = 35      # 完成按钮 ROI 半宽
GREEN_MARGIN_Y = 19      # 完成按钮 ROI 半高
LIB_NOTE = ("画符符文配方库。mask=左侧符纸 inset 区域墨迹掩码(0/255)，"
            "按「重画」锚点裁取同尺寸(135x325)；strokes=相对锚点的左侧"
            "模板空间点列，播放时 +RIGHT_PAPER_DX 移到右纸。")


def _finish_green(img):
    """完成按钮 ROI 的绿色像素数（绿框=画对）。"""
    arr = np.asarray(img)[:, :, :3].astype(int)
    cx = anchor[0] + huafu.FINISH_REL[0]
    cy = anchor[1] + huafu.FINISH_REL[1]
    roi = arr[cy - GREEN_MARGIN_Y:cy + GREEN_MARGIN_Y,
               cx - GREEN_MARGIN_X:cx + GREEN_MARGIN_X]
    if roi.size == 0:
        return 0
    r, g, b = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    return int(((g > r + 12) & (g > b + 12)).sum())


anchor = None


def main():
    global anchor
    ap = argparse.ArgumentParser(description="符文配方入库（掩码模板 + 配方 JSON）")
    ap.add_argument("--frame", required=True, help="成功帧 PNG 路径")
    ap.add_argument("--winner", required=True,
                    help='试画脚本的 winner JSON（{"strokes": [[[x,y],...]]}）')
    ap.add_argument("--note", default="",
                    help="verified 说明（默认写通用实机验证说明）")
    ap.add_argument("--force", action="store_true",
                    help="完成按钮未亮绿时仍入库（确认画对但截图时机特殊）")
    ap.add_argument("--dry-run", action="store_true", help="只校验不写盘")
    args = ap.parse_args()

    pil = Image.open(args.frame).convert("RGB")
    anchor = huafu._locate(huafu._bgr(pil))
    if anchor is None:
        raise SystemExit("这张帧里找不到制符窗口（「重画」锚点未命中）")
    paper = huafu._paper_rect(anchor)
    mask, _origin = huafu._ink_mask(pil, paper)
    if mask is None or int(mask.sum()) == 0:
        raise SystemExit("左侧符纸未提取到墨迹（纸上没有符文？）")

    green = _finish_green(pil)
    print(f"窗口锚点 {anchor}，完成按钮绿像素 {green}")
    if green < GREEN_MIN and not args.force:
        raise SystemExit("完成按钮未亮绿：这张符文尚未画对（确认无误可加 --force）")

    rid = hashlib.md5(mask.tobytes()).hexdigest()[:8]
    try:
        data = json.loads(Path(args.winner).read_text(encoding="utf-8"))
    except Exception as exc:
        raise SystemExit(f"winner JSON 读取失败：{exc}")
    raw = data.get("strokes") or []
    strokes = []
    for s in raw:
        pts = [(int(x) - anchor[0], int(y) - anchor[1]) for (x, y) in s]
        pts = huafu._simplify(pts)
        if len(pts) >= 2:
            strokes.append([list(p) for p in pts])
    if not strokes:
        raise SystemExit("winner JSON 里没有可用的 strokes")
    print(f"符文 id {rid}，笔画数 {len(strokes)}，"
          f"各笔点数 {[len(s) for s in strokes]}")

    mask_name = f"huafu_rune_{rid}.png"
    mask_path = REPO / "res" / "img" / mask_name
    lib_path = REPO / "res" / "huafu_runes.json"
    note = args.note or "制符实机验证：完成按钮绿框亮起（未点完成）"
    if args.dry_run:
        print(f"dry-run：将写 {mask_path.name} 并追加/覆盖配方 {rid}")
        return

    # 掩码必须 3 通道（SDK IMREAD_UNCHANGED 灰度崩溃规则）
    if not cv2.imwrite(str(mask_path),
                       cv2.cvtColor(mask * 255, cv2.COLOR_GRAY2BGR)):
        raise SystemExit(f"掩码写入失败：{mask_path}")

    lib = {"version": 1, "note": LIB_NOTE, "runes": []}
    if lib_path.exists():
        try:
            lib = json.loads(lib_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SystemExit(f"配方库 JSON 损坏：{exc}")
    lib["runes"] = [r for r in lib.get("runes", [])
                    if r.get("id") != rid]
    lib["runes"].append({"id": rid, "mask": mask_name,
                         "strokes": strokes, "verified": note})
    lib_path.write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")

    # 自检：用写好的库回匹配该帧，必须命中新 id 且 IoU≈1.0
    strokes2, rid2, score = huafu._recipe_strokes(pil, paper, anchor)
    print(f"自检：命中 {rid2} IoU {score:.4f}（期望 {rid} ≈1.0）")
    if rid2 != rid or score < 0.99:
        raise SystemExit("自检失败：检查 winner strokes 与成功帧是否同一窗口状态")
    print(f"完成：{mask_path}")
    print(f"配方库现有 {len(lib['runes'])} 条："
          f"{[(r['id'], len(r['strokes'])) for r in lib['runes']]}")


if __name__ == "__main__":
    main()
