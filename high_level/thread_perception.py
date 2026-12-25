"""读取 IMU 并发布最新观测帧。"""

from __future__ import annotations

import threading

import numpy as np

from high_level.data import LogSubmit, ObservationFrame
from high_level.runtime import LatestValue, PeriodicDeadline
from high_level.utils import discard_log, timestamp_ns


# 软件链路测试用的近似站立观测，不代表真实 IMU 数据。
_STANDING_OBSERVATION = np.array(
    [0.0] * 28
    + [0.0, -0.10, -0.85, 0.0, 0.10, -0.85]
    + [1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    + [0.0, 0.0, 0.0],
    dtype=np.float32,
)


def receive_imu_data() -> np.ndarray | None:
    """接入 SDK 后返回已标定、对齐、解算的物理观测，暂无新帧时返回 None。"""
    return _STANDING_OBSERVATION.copy()


class ImuObservation:
    """43 维
    [0:14] 髋 XYZ、膝 Y、踝 XYZ 角度(rad)
    [14:28] 同序角速度(rad/s)
    [28:34] 右、左足相对骨盆位置(m)
    [34:40] 骨盆 X/Z 方向(无量纲)
    [40:43] 骨盆角速度(rad/s)"""
    def read(self) -> np.ndarray | None:
        return receive_imu_data()


class PerceptionThread:
    def __init__(self, output: LatestValue[ObservationFrame | None], rate_hz: float,
                 stop: threading.Event,
                 log_submit: LogSubmit = discard_log) -> None:
        self.imu = ImuObservation()
        self.output = output
        self.stop = stop
        self.log_submit = log_submit
        self.period_s = 1.0 / rate_hz

    @classmethod
    def from_config(cls, config: dict, output: LatestValue[ObservationFrame | None],
                    stop: threading.Event,
                    log_submit: LogSubmit = discard_log) -> PerceptionThread:
        """从 YAML 读取观测频率并构造感知线程。"""
        return cls(output, config["observation"]["rate_hz"], stop, log_submit)

    def _read_and_publish(self, sequence: int) -> bool:
        values = self.imu.read()
        if values is None:
            return False
        frame = ObservationFrame(sequence, timestamp_ns(), values)
        self.output.publish(frame)
        self.log_submit(frame)
        return True

    def run(self, first_deadline: float | None = None) -> None:
        sequence = 0
        scheduler = PeriodicDeadline(self.period_s, first_deadline)
        for _ in scheduler.cycles(self.stop):
            if self._read_and_publish(sequence):
                sequence += 1
