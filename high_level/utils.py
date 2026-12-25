"""高层线程共用的小型工具函数。"""

from __future__ import annotations

import time

from high_level.data import LogItem


def timestamp_ns() -> int:
    """返回本机单调时钟时间戳，适合计算进程内的时间间隔。"""
    return time.monotonic_ns()


def discard_log(_: LogItem) -> None:
    """日志关闭时统一使用的空回调。"""
