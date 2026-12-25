"""高层线程通过最新值单槽和日志队列共享的数据。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ObservationFrame:
    """感知线程发布的观测快照。"""

    sequence: int
    timestamp_ns: int  # 观测读取完成时的本机单调时间
    values: np.ndarray

    def __post_init__(self) -> None:
        # SDK 可能复用接收缓冲区，发布时复制为只读快照。
        values = np.array(self.values, dtype=np.float32, copy=True)
        values.setflags(write=False)
        object.__setattr__(self, "values", values)


@dataclass(frozen=True)
class PolicyOutput:
    """策略线程交给 UDP 线程和日志线程的结果。"""

    sequence: int
    timestamp_ns: int  # 推理结束时刻，跳过推理时取判定无效的时刻
    observation_age_ms: float | None  # 从观测读取完成到上述时刻的间隔，缺帧时为空
    valid: bool
    torque: tuple[float, float]  # 后处理后的右膝、左膝力矩，单位 N·m


@dataclass(frozen=True)
class TransportSendRecord:
    """一次 UDP 发送尝试的日志。"""

    timestamp_ns: int  # UDP 打包前的本机单调时间
    sequence: int
    success: bool  # 本机 sendto 调用是否成功
    valid: bool
    age_ms: float  # 从策略结果打时间戳到 UDP 打包前的间隔


@dataclass(frozen=True)
class TransportFeedbackRecord:
    """一次 UDP 反馈接收的日志。"""

    timestamp_ns: int
    bytes_count: int
    source: str


LogItem = ObservationFrame | PolicyOutput | TransportSendRecord | TransportFeedbackRecord
LogSubmit = Callable[[LogItem], None]
