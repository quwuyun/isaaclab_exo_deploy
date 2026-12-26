"""周期调度、线程间最新值共享和统一退出。"""

from __future__ import annotations

import queue
import threading
import time
from typing import Callable, Generic, Iterator, TypeVar


T = TypeVar("T")


class PeriodicDeadline:
    """按绝对截止时间调度，并跳过已经错过的周期。"""

    def __init__(self, period_s: float, first_deadline: float | None = None) -> None:
        self.period_s = float(period_s)
        # 未指定单调时钟上的首个截止时间时，单独运行的线程立即开始。
        self.next_deadline = time.monotonic() if first_deadline is None else first_deadline

    def wait(self, stop: threading.Event) -> bool:
        return not stop.wait(max(0.0, self.next_deadline - time.monotonic()))

    def advance(self, now: float | None = None) -> None:
        self.next_deadline += self.period_s
        now = time.monotonic() if now is None else now
        if self.next_deadline <= now:
            skipped = int((now - self.next_deadline) // self.period_s) + 1
            self.next_deadline += skipped * self.period_s

    def cycles(self, stop: threading.Event) -> Iterator[int]:
        sequence = 0
        while self.wait(stop):
            yield sequence
            self.advance()
            sequence += 1


class LatestValue(Generic[T]):
    """构造时给定初始值，并在线程间安全发布和读取最新数据。"""

    def __init__(self, initial_value: T) -> None:
        self._lock = threading.Lock()
        self._value = initial_value

    def publish(self, value: T) -> None:
        with self._lock:
            self._value = value

    def read(self) -> T:
        with self._lock:
            return self._value


class Supervisor:
    """启动工作线程、响应停止请求并向主线程转交异常。"""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.errors: queue.Queue[tuple[str, BaseException]] = queue.Queue()

    def start(self, name: str, function: Callable[[], None]) -> threading.Thread:
        thread = threading.Thread(target=self._guard, args=(name, function), name=name)
        thread.start()
        return thread

    def _guard(self, name: str, function: Callable[[], None]) -> None:
        try:
            function()
        except BaseException as exc:
            self.errors.put((name, exc))
            self.stop.set()

    def wait(self) -> None:
        try:
            while not self.stop.wait(timeout=0.1):  # 等待100ms后返回false重新进入下一轮等待
                pass
        except KeyboardInterrupt:
            self.stop.set()

    def raise_worker_error(self) -> None:
        if not self.errors.empty():
            name, error = self.errors.get()
            raise RuntimeError(f"{name} thread failed") from error
