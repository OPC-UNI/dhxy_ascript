"""Telegram 适配器：请求构造/错误分类/重放防护/验证/发送（全部无网络）。"""
import time
from io import BytesIO

from src.app.messages.channel_telegram import (TelegramAdapter, TelegramError,
                                               _encode, classify_poll_error)


def _adapter(**overrides):
    config = {"token": "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ",
              "chat_ids": ["42"], "proxy": "", "poll_timeout": 20,
              "photo_original": False}
    config.update(overrides)
    return TelegramAdapter(config)


def test_error_public_redacts_token():
    error = TelegramError(
        401, "Unauthorized 123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    text = error.public()
    assert "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in text
    assert "<token>" in text


def test_send_text_splits_long_text():
    adapter = _adapter()
    calls = []

    def fake_api(method, params=None, files=None, timeout=15):
        calls.append((method, params))
        return {"message_id": 1}

    adapter._api = fake_api
    result = adapter.send_text("42", "a" * 4500)
    assert result.ok is True
    assert len(calls) == 2
    assert all(call[0] == "sendMessage" for call in calls)


def _png_bytes():
    from PIL import Image
    buffer = BytesIO()
    Image.new("RGB", (20, 10), "white").save(buffer, format="PNG")
    return buffer.getvalue()


