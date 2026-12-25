"""发送最新策略指令，并在同一线程中处理可选反馈。"""

from __future__ import annotations

import select
import socket
import threading
import time

from common.protocol.codec import encode_packet, make_torque_packet
from high_level.data import (
    LogSubmit, PolicyOutput, TransportFeedbackRecord, TransportSendRecord,
)
from high_level.runtime import LatestValue, PeriodicDeadline
from high_level.safe import CommandFreshness
from high_level.utils import discard_log, timestamp_ns


class FeedbackReceiver:
    """在 UDP 发送线程等待 socket 可读并收取反馈。"""

    def __init__(self, enabled: bool, host: str, port: int, log_submit: LogSubmit) -> None:
        self.socket = None
        self.log_submit = log_submit
        if enabled:
            receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                receiver.bind((host, port))
                receiver.setblocking(False)
            except BaseException:
                receiver.close()
                raise
            self.socket = receiver

    def wait(self, stop: threading.Event, timeout_s: float) -> None:
        if self.socket is None:
            stop.wait(timeout_s)
            return
        readable, _, _ = select.select([self.socket], [], [], timeout_s)
        if readable:
            self._drain()

    def _drain(self) -> None:
        for _ in range(32):
            try:
                payload, address = self.socket.recvfrom(4096)
            except BlockingIOError:
                return
            self.log_submit(TransportFeedbackRecord(
                timestamp_ns=timestamp_ns(),
                bytes_count=len(payload),
                source=f"{address[0]}:{address[1]}",
            ))

    def close(self) -> None:
        if self.socket is not None:
            self.socket.close()


class TransportThread:
    def __init__(self, commands: LatestValue[PolicyOutput], stop: threading.Event,
                 host: str, port: int, send_hz: float,
                 feedback_enabled: bool = False, feedback_host: str = "0.0.0.0",
                 feedback_port: int = 9001, max_command_age_ms: float = 40.0,
                 log_submit: LogSubmit = discard_log) -> None:
        self.commands = commands
        self.stop = stop
        self.log_submit = log_submit
        self.address = (host, port)
        self.send_period_s = 1.0 / send_hz
        self.feedback_enabled = feedback_enabled
        self.feedback_address = (feedback_host, feedback_port)
        self.command_freshness = CommandFreshness(max_command_age_ms)

    def send_command(self, sender: socket.socket, output: PolicyOutput,
                     packet_sequence: int) -> None:
        now_ns = timestamp_ns()
        command_age_ms = self.command_freshness.age_ms(output.timestamp_ns, now_ns)
        valid = output.valid and self.command_freshness.accepts(output.timestamp_ns, now_ns)
        packet = make_torque_packet(packet_sequence, now_ns, output.torque, valid)
        try:
            sender.sendto(encode_packet(packet), self.address)
            sent = True
        except OSError:
            sent = False
        self.log_submit(TransportSendRecord(
            timestamp_ns=now_ns,
            sequence=packet_sequence,
            success=sent,
            valid=valid,
            age_ms=command_age_ms,
        ))

    def _send_loop(self, sender: socket.socket, feedback: FeedbackReceiver,
                   scheduler: PeriodicDeadline) -> None:
        packet_sequence = 0
        while not self.stop.is_set():
            if time.monotonic() >= scheduler.next_deadline:
                self.send_command(sender, self.commands.read(), packet_sequence)
                packet_sequence += 1
                scheduler.advance()
            timeout_s = max(0.0, scheduler.next_deadline - time.monotonic())
            feedback.wait(self.stop, timeout_s)

    def run(self, first_deadline: float | None = None) -> None:
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        feedback = None
        try:
            feedback = FeedbackReceiver(
                self.feedback_enabled, self.feedback_address[0], self.feedback_address[1],
                self.log_submit,
            )
            self._send_loop(sender, feedback, PeriodicDeadline(self.send_period_s, first_deadline))
        finally:
            sender.close()
            if feedback is not None:
                feedback.close()
