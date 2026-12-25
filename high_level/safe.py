"""高层控制链路中安全性"""

from __future__ import annotations

import numpy as np


class ObservationFreshness:
    """观测新鲜度检查，避免过期观测被送入策略推理"""
    def __init__(self, max_age_ms: float) -> None:
        self.max_age_ms = max_age_ms

    def age_ms(self, timestamp_ns: int | None, now_ns: int) -> float | None:
        return None if timestamp_ns is None else (now_ns - timestamp_ns) / 1e6

    def accepts(self, timestamp_ns: int | None, now_ns: int) -> bool:
        age_ms = self.age_ms(timestamp_ns, now_ns)
        return age_ms is not None and 0 <= age_ms <= self.max_age_ms


class CommandFreshness:
    """指令新鲜度检查，避免过期指令被发送到执行器"""
    def __init__(self, max_age_ms: float) -> None:
        self.max_age_ms = max_age_ms

    def age_ms(self, timestamp_ns: int, now_ns: int) -> float:
        return (now_ns - timestamp_ns) / 1e6

    def accepts(self, timestamp_ns: int, now_ns: int) -> bool:
        age_ms = self.age_ms(timestamp_ns, now_ns)
        return 0 <= age_ms <= self.max_age_ms


class ActionPostProcessor:
    """每个有效策略周期先做一阶低通滤波，再对双膝力矩限幅。"""

    def __init__(self, torque_limit_nm: float, torque_filter_alpha: float = 1.0) -> None:
        self.torque_limit_nm = torque_limit_nm
        self.alpha = torque_filter_alpha
        self._previous_torque: np.ndarray | None = None

    def reset(self) -> None:
        self._previous_torque = None

    def process(self, torque: np.ndarray) -> np.ndarray:
        # 首帧直接限幅，后续只用上一帧的限幅结果，避免超限输入积存在滤波状态中。
        if self._previous_torque is not None:
            torque = self.alpha * torque + (1.0 - self.alpha) * self._previous_torque
        limited = np.clip(torque, -self.torque_limit_nm, self.torque_limit_nm)
        if self.alpha < 1.0:
            self._previous_torque = limited.copy()
        return limited
