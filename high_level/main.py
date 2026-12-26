"""装配并管理 Sim2Real 高层控制线程。"""

from __future__ import annotations

from functools import partial
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from high_level.config import config_from_cli, resolve_path
from high_level.data import ObservationFrame, PolicyOutput
from high_level.runtime import LatestValue, Supervisor
from high_level.thread_logging import LoggingThread
from high_level.thread_perception import PerceptionThread
from high_level.thread_policy import PolicyRunner, PolicyThread
from high_level.thread_transport import TransportThread
from high_level.utils import discard_log, timestamp_ns


class HighLevelProcess:
    def __init__(self, config: dict) -> None:
        self.supervisor = Supervisor()
        stop = self.supervisor.stop
        safety = config["safety"]
        transport = config["transport"]
        feedback = transport["feedback"]
        log = config["logging"]

        self.observations: LatestValue[ObservationFrame | None] = LatestValue(None)
        # 先放入无效零指令，UDP 线程启动时即可读取一个完整的策略结果对象。
        self.commands: LatestValue[PolicyOutput] = LatestValue(
            PolicyOutput(-1, timestamp_ns(), None, False, (0.0, 0.0)),
        )

        model = config["model"]
        policy = PolicyRunner(
            resolve_path(model["path"]), model["input_dim"], model["output_dim"],
        )
        self.logger = None
        if log["enabled"]:
            self.logger = LoggingThread(resolve_path(log["directory"]), log["rate_hz"])

        log_submit = self.logger.submit if self.logger is not None else discard_log
        self.perception_thread = PerceptionThread.from_config(
            config, self.observations, stop, log_submit,
        )
        self.policy_thread = PolicyThread(
            policy=policy,
            observations=self.observations,
            commands=self.commands,
            max_observation_age_ms=safety["max_observation_age_ms"],
            torque_limit_nm=safety["torque_limit_nm"],
            torque_filter_alpha=safety.get("torque_filter_alpha", 1.0),
            stop=stop,
            log_submit=log_submit,
        )
        self.transport_thread = TransportThread(
            commands=self.commands,
            stop=stop,
            host=transport["host"],
            port=transport["port"],
            send_hz=transport["send_hz"],
            feedback_enabled=feedback["enabled"],
            feedback_host=feedback["host"],
            feedback_port=feedback["port"],
            max_command_age_ms=safety["max_command_age_ms"],
            log_submit=log_submit,
        )

        self.workers = {
            "perception": self.perception_thread,
            "policy": self.policy_thread,
            "transport": self.transport_thread,
        }
        offsets = config.get("phase_ms", {})
        self.phase_ms = {name: offsets.get(name, 0.0) for name in self.workers}
        if self.logger is not None:
            self.workers["logging"] = self.logger

    def run(self) -> None:
        threads = {}
        # 模型加载后统一定时，预留时间启动线程和打开套接字
        self.t0_ns = timestamp_ns() + 10_000_000
        try:
            for name, worker in self.workers.items():
                target = worker.run
                if name in self.phase_ms:
                    first_deadline = self.t0_ns / 1e9 + self.phase_ms[name] / 1000
                    target = partial(worker.run, first_deadline=first_deadline)
                threads[name] = self.supervisor.start(name, target)
            self.supervisor.wait()  # 主线程等待停止请求，遇到异常进入finally块
        finally:
            self.supervisor.stop.set()  # stop被设置为True，所有线程退出循环
            logger_thread = threads.pop("logging", None)
            for thread in threads.values():
                thread.join()
            if logger_thread is not None:
                self.logger.stop.set()
                logger_thread.join()
        self.supervisor.raise_worker_error()


def main() -> None:
    process = HighLevelProcess(config_from_cli("高层控制进程"))
    process.run()


if __name__ == "__main__":
    main()
