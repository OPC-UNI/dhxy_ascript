"""发布通知脚本测试：消息拼装、Markdown 清理、超长截断、未配置跳过。

不触碰网络与 Telegram API（send_message 仅由 main 在配置齐全时调用）。
"""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "notify_telegram", ROOT / "scripts" / "notify_telegram.py")
assert _SPEC and _SPEC.loader
notify_telegram = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(notify_telegram)

def test_build_message_contains_version_and_notes():
    message = notify_telegram.build_message(
        "v2.13.2", "- 修复领取误判\n- 新增客栈小游戏")

    assert "啄木鸟 v2.13.2 已发布" in message
    assert "修复领取误判" in message
    assert "新增客栈小游戏" in message
    assert "检查更新" in message


