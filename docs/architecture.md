# 高层控制结构

```text
IMU
 │  observation.rate_hz
 ▼
PerceptionThread ── ObservationFrame ──▶ LatestValue[观测]
                                             │ policy 周期读取最新帧
                                             ▼
                                        PolicyThread
                                      ONNX + safe.py
                                             │
                                             ▼
                                   LatestValue[PolicyOutput]
                                             │ transport.send_hz
                                             ▼
                                       TransportThread ── UDP ──▶ 低层

PerceptionThread ─┐
PolicyThread ─────┼── 有界日志队列 ──▶ LoggingThread ──▶ CSV
TransportThread ─┘
```

## 线程边界

感知线程只读取 IMU，生成 `ObservationFrame` 并覆盖观测单槽。策略线程按模型控制周期取最新帧，推理后覆盖指令单槽。指令单槽启动时先放入无效零力矩命令，UDP 线程每轮都能直接读取，不需要空槽分支。

UDP 发送按 `transport.send_hz` 调度。可选反馈由同文件内的 `FeedbackReceiver` 用 socket 可读事件接收，仍运行在 UDP 线程中。线程等待时同时等待下一次发送截止时间或反馈到达，发送循环不再维护反馈轮询周期。

`LatestValue` 保存最新快照，不积累历史数据。消费者可能多次读到同一观测，也可能跳过中间策略输出。`data.py` 集中定义感知的 `ObservationFrame`、策略的 `PolicyOutput`、传输的 `TransportSendRecord` 和 `TransportFeedbackRecord`。四种记录共用日志队列，日志关闭时三个线程使用同一个空回调。

日志线程启动时在 `logging.directory` 下按本机日期和时间建立子目录，保存 `observation.csv`、`policy.csv` 和 `transport.csv`。三个文件的第一列都是事件发生时的单调时间戳 `timestamp_ns`。各线程的序号独立计数，不能按相同序号对齐三个文件。

日志队列最多保存 2000 条记录。日志线程按自身周期批量排空队列，并逐条写入观测、策略和 UDP 收发记录。队列满时新提交的数据会被丢弃。

## 安全处理

`safe.py` 中的 `ObservationFreshness` 限制策略使用的观测年龄，`CommandFreshness` 限制 UDP 发送的策略结果年龄。

`ActionPostProcessor` 每个有效策略周期按 `α × 当前模型力矩 + (1 − α) × 上次限幅输出` 对双膝分别滤波，然后限幅。`α` 由 `safety.torque_filter_alpha` 设置，范围为 `(0, 1]`，默认值 `1.0` 保留原有限幅行为。历史只保存在策略线程内部。观测缺失或过期时立即输出无效零力矩并清空历史，启动和恢复后的首个有效结果直接限幅。

观测维数不在高层重复核验。IMU 接入函数负责按模型约定提供 43 维物理特征。`ObservationFrame` 在发布时复制数组，避免 SDK 复用缓冲区时改变已发布数据。

## 生命周期

`main.py` 负责装配和启动线程。`Supervisor` 将线程异常传回主线程并请求统一停止。退出时先等待感知、策略和传输线程，再停止日志线程并排空剩余记录。

模型加载完成后，主进程以单调时钟的当前时间加 10 ms 作为共同起点 `t0`，为启动线程和打开套接字预留时间。感知、策略和 UDP 发送的计划执行时刻均为 `t0 + 初始偏移 + n × 各自周期`，其中 `n` 从 0 开始。旧配置中缺失的 `phase_ms` 项按 0 ms 处理。日志线程不参与相位调度。单独调用任一控制线程的 `run()` 时，省略首个截止时间即可立即开始。

`PeriodicDeadline` 按绝对时间推进，超期后跳过错过的周期，保留原定相位。高层控制采用软实时调度，线程可能晚于计划时刻唤醒。若 UDP 读取指令槽时新一轮推理仍在进行，就使用上一次已发布的结果，并照常检查指令年龄。

## 测试目录

高层测试与生产代码分离，并按验证顺序放在 `tests/` 下：

1. `1_components/` 验证共享槽、协议、策略和安全处理等基础组件。
2. `2_thread_timing/` 由两个终端分别启动 UDP 接收端和高层发送端，检查线程周期、数据年龄和报文接收。
3. `3_imu/` 单独运行感知线程，当前默认使用变化的模拟观测，后续可替换为真实 IMU 接口。

## CPython GIL 影响

高层使用 `threading.Thread`，因此在 CPython 中存在解释器全局锁（GIL）。当前代码没有单独的 GIL 锁。`LatestValue` 内部的 `threading.Lock` 只负责让快照替换和读取保持一致，即使使用无 GIL 的 Python 解释器也仍有必要。

当前线程的主要工作是等待周期、等待 UDP、队列提交和调用 ONNX Runtime。它们大多会释放 GIL，NumPy 数组复制和力矩后处理也很短，所以 GIL 没有成为已测 60 Hz UDP 发送的瓶颈。GIL 不能提供实时性保证，线程仍可能受到操作系统调度影响。

真实 IMU 接入后，如果在 Python 中加入较重的纯 Python 解码、运动学或滤波计算，这段计算会占用 GIL，可能增加其他线程的周期抖动。优先使用 SDK 提供的 C/C++ 解码接口，或把重计算放到独立进程。实时内核可以改善操作系统调度延迟，但不会消除 GIL。
