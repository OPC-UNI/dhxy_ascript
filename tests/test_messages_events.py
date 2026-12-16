"""消息事件：日志行分类、去重窗口、ERROR 升级/预算。"""
from src.app.messages.events import (EventDeduper, classify_log_line,
                                     format_event)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_lifecycle_dedupe_window():
    clock = Clock()
    deduper = EventDeduper(clock=clock)
    first = classify_log_line("[系统] 检测到游戏窗口已关闭，任务自动终止")
    second = classify_log_line("[系统] 任务已停止")
    assert deduper.accept(first)
    assert deduper.accept(second) is None
    clock.advance(16)
    assert deduper.accept(second)


