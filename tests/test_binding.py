"""窗口绑定短文案测试（从 core.settings 拆出的 device.binding）。"""
from types import SimpleNamespace

from src.device import binding


def _win(title):
    return SimpleNamespace(title=title)


def test_short_label_parses_server_and_char():
    title = "大话西游2经典版 - 一生所爱 - 长相思（ID：12345）"
    assert binding._short_label_from_title(title) == "一生所爱长相思"


def test_bound_short_label_none_without_window_even_if_bound(monkeypatch):
    """游戏窗口全部关闭：即使有绑定记录也不回显旧角色（2026-11-19）。"""
    fake = SimpleNamespace(
        find_main_window=lambda: None,
        bound_window_id=lambda: {
            "title": "大话西游2经典版 - 一生所爱 - 长相思（ID：12345）"})
    monkeypatch.setattr(binding, "game", fake)
    assert binding.bound_short_label() is None


