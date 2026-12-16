"""日志末尾读取：行数/半行截断/编码容错。"""
import pytest

from src.app.messages.log_tail import read_tail_lines


def test_drops_partial_first_line(tmp_path):
    path = tmp_path / "a.log"
    path.write_text("X" * 1000 + "\na\nb\n", encoding="utf-8")
    lines = read_tail_lines(path, 10, max_bytes=10)
    assert lines == ["a", "b"]


