# Sim2Real 高层控制

高层可在无硬件环境下运行。[感知线程](high_level/thread_perception.py) 提供 43 维模拟站立观测，ONNX 策略计算双膝力矩，UDP 线程按右膝、左膝顺序发往 `127.0.0.1:9000`。**报文固定为 `enable=false`**，真实 IMU 和低层电机控制尚未接入。

## 配置

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 并获取本仓库。ONNX 模型加载和推理位于 [thread_policy.py](high_level/thread_policy.py)，输入和输出维度在 [high_level.yaml](config/high_level.yaml) 中设置。以下命令均在**仓库根目录**执行。

```bash
uv python install 3.10.19
uv sync

```

## 启动与验证

```bash
uv run python -m high_level.main
```

按 `Ctrl+C` 停止。默认配置见 [high_level.yaml](config/high_level.yaml)，也可在命令末尾加 `--config <配置文件路径>`。模型和日志的相对路径从项目根目录起算。

- 默认模型为 `models/exo_policy_dr.onnx`。感知、策略、UDP 发送分别为 100、120、60 Hz，策略周期由模型决定，`phase_ms` 设置首次执行偏移。
- 默认日志在 `logs/high_level/<运行时间>/`，包含观测、策略和传输记录。线程调度与安全处理见[架构说明](docs/architecture.md)，报文字段见 [UDP 协议](common/protocol/codec.py)。


## 电机 SDK

仅独立调试电机时需要。以下 [Unitree SDK](https://github.com/unitreerobotics/unitree_actuator_sdk) 编译和导入步骤已在 Linux x86_64、Python 3.10.19 下验证。先完成上面的环境配置，并安装 Git、CMake 和 C++ 编译器。

```bash
# Ubuntu / Debian
sudo apt install git cmake build-essential

sdk=third_partys/unitree_actuator_sdk-main
# 首次下载时执行，已有 SDK 可跳过这两行
git clone https://github.com/unitreerobotics/unitree_actuator_sdk.git "$sdk"
git -C "$sdk" checkout --detach 5b79a42d81cd69adac1367db79efdb972a898fd1

cmake -S "$sdk" -B "$sdk/build" -DPYTHON_EXECUTABLE="$PWD/.venv/bin/python" \
  -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON '-DCMAKE_INSTALL_RPATH=$ORIGIN;$ORIGIN/../lib'
cmake --build "$sdk/build" --target unitree_actuator_sdk -j2
PYTHONPATH="$sdk/lib" uv run python -c "import unitree_actuator_sdk as sdk; print(sdk.__file__)"
```

换机或移动 SDK 后，请先移走旧的 `build/`，再用上述命令重新编译 Python 扩展。CMake 缓存含绝对路径，`$ORIGIN` 让扩展从自身所在目录查找动态库。最后一条命令只验证导入，不会驱动电机。上游电机示例会发送运动指令，运行前请核对串口、电机 ID 和目标速度。
