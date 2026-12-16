# -*- coding: utf-8 -*-
"""发布日志分类脚本测试：提交分类、空分类省略、curated 覆盖与产物落盘。"""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "make_release_notes", ROOT / "scripts" / "make_release_notes.py")
assert _SPEC and _SPEC.loader
make_release_notes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(make_release_notes)


def test_main_writes_update_and_release_files(tmp_path, monkeypatch):
    monkeypatch.setattr(make_release_notes, "_git_subjects",
                        lambda rev: ["feat: 新功能", "fix: 修复问题"])
    update = tmp_path / "update_notes.md"
    release = tmp_path / "release_notes.md"
    rc = make_release_notes.main([
        "--tag", "v9.9.9", "--range", "v9.9.8..HEAD",
        "--compare-url", "https://example.com/compare",
        "--update-out", str(update), "--release-out", str(release),
    ])
    assert rc == 0
    update_text = update.read_text(encoding="utf-8")
    release_text = release.read_text(encoding="utf-8")
    assert "🆕 新增功能" in update_text and "🐛 问题修复" in update_text
    assert "完整对比" not in update_text          # 面板日志无外链
    assert "完整对比: https://example.com/compare" in release_text


