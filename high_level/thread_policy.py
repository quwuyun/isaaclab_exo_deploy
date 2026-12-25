"""策略推理与策略线程。"""

from __future__ import annotations

import json
from pathlib import Path
import threading

import numpy as np

from high_level.data import LogSubmit, ObservationFrame, PolicyOutput
from high_level.runtime import LatestValue, PeriodicDeadline
from high_level.safe import ActionPostProcessor, ObservationFreshness
from high_level.utils import discard_log, timestamp_ns


class OnnxPolicy:
    """读取 ONNX 模型元数据并运行策略推理。"""

    def __init__(self, path: Path, input_dim: int, output_dim: int) -> None:
        import onnxruntime as ort

        self.path = Path(path).expanduser().resolve()
        self.input_dim = input_dim
        self.output_dim = output_dim
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(self.path), sess_options=options, providers=["CPUExecutionProvider"],
        )
        self.contract = json.loads(self.session.get_modelmeta().custom_metadata_map["contract"])

    def __call__(self, observations: np.ndarray) -> np.ndarray:
        observations = np.ascontiguousarray(observations, dtype=np.float32)
        result = self.session.run(["torque_command"], {"observations": observations})[0]
        return result


class PolicyRunner:
    """ONNX 模型及其推理周期。"""

    def __init__(self, model_path: Path, input_dim: int, output_dim: int) -> None:
        self.model = OnnxPolicy(model_path, input_dim, output_dim)
        contract = self.model.contract
        self.control_dt = float(contract["physics_dt"]) * int(contract["decimation"])

    def infer(self, observation: np.ndarray) -> np.ndarray:
        return self.model(observation[None])[0]


class PolicyThread:
    def __init__(self, policy: PolicyRunner,
                 observations: LatestValue[ObservationFrame | None],
                 commands: LatestValue[PolicyOutput], max_observation_age_ms: float,
                 torque_limit_nm: float, stop: threading.Event,
                 log_submit: LogSubmit = discard_log, torque_filter_alpha: float = 1.0) -> None:
        self.policy = policy
        self.observations = observations
        self.commands = commands
        self.freshness = ObservationFreshness(max_observation_age_ms)
        self.action_processor = ActionPostProcessor(torque_limit_nm, torque_filter_alpha)
        self.stop = stop
        self.log_submit = log_submit

    def _invalid(self, sequence: int, timestamp: int, age_ms: float | None) -> PolicyOutput:
        # 无效指令立即归零，恢复时从新的有效力矩开始滤波。
        self.action_processor.reset()
        return PolicyOutput(sequence, timestamp, age_ms, False, (0.0, 0.0))

    def _process_cycle(self, sequence: int) -> PolicyOutput:
        frame = self.observations.read()
        start_ns = timestamp_ns()
        observation_timestamp = None if frame is None else frame.timestamp_ns
        age_ms = self.freshness.age_ms(observation_timestamp, start_ns)
        if frame is None or not self.freshness.accepts(observation_timestamp, start_ns):
            return self._invalid(sequence, start_ns, age_ms)

        torque = self.policy.infer(frame.values)
        end_ns = timestamp_ns()
        age_ms = self.freshness.age_ms(frame.timestamp_ns, end_ns)
        if not self.freshness.accepts(frame.timestamp_ns, end_ns):
            return self._invalid(sequence, end_ns, age_ms)

        torque = self.action_processor.process(torque)
        return PolicyOutput(sequence, end_ns, age_ms, True,
                            (float(torque[0]), float(torque[1])))

    def run(self, first_deadline: float | None = None) -> None:
        scheduler = PeriodicDeadline(self.policy.control_dt, first_deadline)
        for sequence in scheduler.cycles(self.stop):
            output = self._process_cycle(sequence)
            self.commands.publish(output)
            self.log_submit(output)
