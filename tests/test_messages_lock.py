"""消息服务单实例锁：原子获取/占用/stale 接管/释放归属。"""
import os
import time

from src.app.messages.lockfile import LOCK_FILENAME, InstanceLock


def _lock(tmp_path, alive=True, create=1000.0):
    return InstanceLock(tmp_path,
                        pid_alive=lambda pid: alive,
                        pid_create_time=lambda pid: create)


def test_dead_pid_takes_over(tmp_path):
    first = _lock(tmp_path)
    first.acquire()
    second = _lock(tmp_path, alive=False)
    info = second.acquire()
    assert info.acquired is True
    assert info.stale_taken is True


