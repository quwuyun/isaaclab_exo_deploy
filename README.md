# Sim2Real 分层控制

项目分为高层控制进程和低层控制进程。高层按周期获取观测、运行 ONNX 策略并通过 UDP 发送双膝力矩指令。低层计划负责接收指令、读取电机及传感器反馈、执行安全限制并控制电机。

## 配置环境

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和 Python 3.10.19 后，在项目根目录运行：

```bash
uv python install 3.10.19
uv sync
```

依赖由 `pyproject.toml` 和 `uv.lock` 管理。日常可直接用 `uv run python ...` 启动，无需手动激活虚拟环境。

## 高层控制进程

入口为 `high_level/main.py`，主要由感知、策略、UDP 传输和日志线程组成。模型路径、观测与力矩维度、线程频率、UDP 地址和安全参数见 `config/high_level.yaml`。

目前实际 IMU 尚未接入。感知线程使用模拟站立观测验证链路，UDP 报文中 `enable = false`。

```bash
cd high_level
uv run python -m high_level.main
```

默认向 `127.0.0.1:9000` 发送，按 `Ctrl+C` 停止

## 低层控制进程

`low_level/` 目前只预留目录，尚无可运行的电机控制进程。需下载宇树Go-M8010电机 SDK放入  `third_partys/` 中，并完成编译


## 验证 UDP 输出

在终端 A 启动 UDP 接收端：

先安装 netcat，Ubuntu 可运行 `sudo apt install netcat-openbsd`

```bash
nc -u -l 9000
```

或者执行本地 receiver

```bash
uv run python -m udp_receiver.py
```

在终端 B 启动高层进程：

```bash
uv run python -m high_level.main
```

终端 A 应持续看到 JSON 报文，包含递增的 `sequence`、`valid`、`enable` 和双膝力矩 `tau`。当前 `enable=false`。测试完成后在终端 B 按 `Ctrl+C`

完整协议字段见 `common/protocol/codec.py`，高层线程结构见 `docs/architecture.md`
