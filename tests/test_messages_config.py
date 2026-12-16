"""消息服务全局配置：默认值/深合并/掩码/校验。"""
import pytest

from src.core import settings


@pytest.fixture
def store(monkeypatch):
    data = {}

    def _read(key, default=None):
        return data.get(key, default)

    def _update(key, fn):
        data[key] = fn(data.get(key))

    monkeypatch.setattr(settings.app_utils, "kv_read_fresh", _read)
    monkeypatch.setattr(settings.app_utils, "kv_update_merged", _update)
    return data


def _telegram(**overrides):
    base = {"enabled": True, "token": "123:ABCdef456",
            "chat_ids": ["42"], "proxy": "", "poll_timeout": 20,
            "photo_original": False}
    base.update(overrides)
    return base


def test_save_partial_keeps_unknown_keys(store):
    store[settings.MESSAGE_SERVICE_KEY] = {
        "future": {"x": 1},
        "channels": {"wecom": {"token": "keep"}},
    }
    result = settings.save_message_config({"enabled": True})
    assert result["status"] == "success"
    merged = result["config"]
    assert merged["enabled"] is True
    assert merged["future"] == {"x": 1}
    assert merged["channels"]["wecom"] == {"token": "keep"}


