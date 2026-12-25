"""分别保存观测、策略和 UDP 传输记录。"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
import queue
import threading

from high_level.data import (
    LogItem, ObservationFrame, PolicyOutput, TransportFeedbackRecord, TransportSendRecord,
)
from high_level.runtime import PeriodicDeadline


OBSERVATION_FIELDS = ("timestamp_ns", "sequence", *(f"observation_{i:02d}" for i in range(43)))
POLICY_FIELDS = ("timestamp_ns", "sequence", "observation_age_ms", "valid", "tau_right", "tau_left")
TRANSPORT_FIELDS = (
    "timestamp_ns", "event", "sequence", "success", "valid", "age_ms",
    "bytes_count", "source",
)


class LoggingThread:
    def __init__(self, directory: Path, sample_hz: float) -> None:
        self.directory = Path(directory)
        self.items: queue.Queue[LogItem] = queue.Queue(maxsize=2000)
        self.period_s = 1.0 / sample_hz
        self.stop = threading.Event()

    def submit(self, item: LogItem) -> None:
        """生产线程只提交结构化记录，写盘由日志线程完成。"""
        try:
            self.items.put_nowait(item)
        except queue.Full:
            return

    @staticmethod
    def _write_observation(writer: csv.DictWriter, frame: ObservationFrame) -> None:
        writer.writerow({
            "timestamp_ns": frame.timestamp_ns,
            "sequence": frame.sequence,
            **{f"observation_{i:02d}": float(value) for i, value in enumerate(frame.values)},
        })

    @staticmethod
    def _write_policy(writer: csv.DictWriter, output: PolicyOutput) -> None:
        writer.writerow({
            "timestamp_ns": output.timestamp_ns,
            "sequence": output.sequence,
            "observation_age_ms": output.observation_age_ms,
            "valid": int(output.valid),
            "tau_right": output.torque[0],
            "tau_left": output.torque[1],
        })

    @staticmethod
    def _write_transport(writer: csv.DictWriter,
                         record: TransportSendRecord | TransportFeedbackRecord) -> None:
        if isinstance(record, TransportSendRecord):
            row = {
                "timestamp_ns": record.timestamp_ns,
                "event": "send",
                "sequence": record.sequence,
                "success": int(record.success),
                "valid": int(record.valid),
                "age_ms": record.age_ms,
            }
        else:
            row = {
                "timestamp_ns": record.timestamp_ns,
                "event": "feedback",
                "bytes_count": record.bytes_count,
                "source": record.source,
            }
        writer.writerow(row)

    def _drain(self, observation_writer: csv.DictWriter,
               policy_writer: csv.DictWriter,
               transport_writer: csv.DictWriter) -> None:
        """按各线程提交顺序写入本批记录，不合并数据。"""
        # 只处理本轮开始时已入队的数量，写盘期间新到的记录留给下一轮。
        for _ in range(self.items.qsize()):
            item = self.items.get_nowait()
            if isinstance(item, ObservationFrame):
                self._write_observation(observation_writer, item)
            elif isinstance(item, PolicyOutput):
                self._write_policy(policy_writer, item)
            else:
                self._write_transport(transport_writer, item)

    def run(self) -> None:
        run_dir = self.directory / datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
        run_dir.mkdir(parents=True)
        with (
            (run_dir / "observation.csv").open("w", newline="") as observation_file,
            (run_dir / "policy.csv").open("w", newline="") as policy_file,
            (run_dir / "transport.csv").open("w", newline="") as transport_file,
        ):
            observation_writer = csv.DictWriter(observation_file, fieldnames=OBSERVATION_FIELDS)
            policy_writer = csv.DictWriter(policy_file, fieldnames=POLICY_FIELDS)
            transport_writer = csv.DictWriter(transport_file, fieldnames=TRANSPORT_FIELDS)
            observation_writer.writeheader()
            policy_writer.writeheader()
            transport_writer.writeheader()

            scheduler = PeriodicDeadline(self.period_s)
            for _ in scheduler.cycles(self.stop):
                self._drain(observation_writer, policy_writer, transport_writer)
            # 主线程已等待三个生产线程退出，最后写完队列中的剩余记录。
            self._drain(observation_writer, policy_writer, transport_writer)
