# ONNX 的内容、导出与使用

本项目的 ONNX 保存确定性策略推理链：**原始观测 → 归一化 → 神经网络均值 → 动作映射**。物理仿真、观测构造、人体 PD 控制、外骨骼延迟与噪声在环境中完成。

导出不依赖采样文件。独立 ONNX 推理只需要当前观测和 ONNX Runtime；Isaac Lab、MuJoCo 或后续实机程序负责提供相同语义的观测。

## 1. 四个模型分别是什么

| ONNX 文件 | PT 来源 | 输入 | 用途 |
|---|---|---|---|
| `assets/models/human_base.onnx` | `assets/models/human_base.pt` | 人体观测 `[B,55]` | 冻结人体基座 |
| `assets/models/human_with_residual.onnx` | 基座 PT + `assets/models/mappo.pt` 的 `human` | 人体观测 `[B,55]` | 一个图内融合基座和人体残差 |
| `assets/models/exo_policy.onnx` | `assets/models/mappo.pt` 的 `exo` | 外骨骼观测 `[B,43]` | 普通外骨骼助力策略 |
| `assets/models/exo_policy_dr.onnx` | `assets/models/mappo_dr.pt` 的 `exo` | 外骨骼观测 `[B,43]` | DR 外骨骼助力策略 |

`B` 是批量大小，单个机器人取 `B=1`。所有输入输出均为 `float32`。人体模型二选一，外骨骼模型可关闭或二选一；不应把两个完整人体模型的关节目标相加。

现有普通 MAPPO 和 DR checkpoint 指向同一个基座 PT，但**人体残差权重及其观测归一化统计量不同**。当前训练代码并未冻结 DR 的人体残差。默认四文件方案共用普通 MAPPO 导出的人体融合模型，便于固定人体控制器比较两种外骨骼策略；这种组合不等同于完整重放原 DR 的双策略组合。

如果要使用 DR checkpoint 的人体残差，可显式替换融合模型：

```bash
uv run python sim2sim/export.py --policy human_with_residual --mappo-checkpoint assets/models/mappo_dr.pt
uv run python experiments/test/inference_consistency/run.py --policy human_with_residual --mappo-checkpoint assets/models/mappo_dr.pt --observations experiments/data/captures/isaaclab_dr_pt.npz
```

该命令会覆盖 `human_with_residual.onnx`。替换后应检查模型导出来源，并与对应 PT 一起做一致性验证；比较外骨骼策略时要保持选用的人体模型一致。

## 2. ONNX 文件是什么格式

`.onnx` 是基于 Protocol Buffers 的二进制 `ModelProto`，不是 Python 源码，也不是 PyTorch checkpoint。当前导出使用 ONNX opset 17，权重和常量保存在同一个文件中，批量维度动态，观测和动作维度固定。

主要内容包括：

- **计算图**：张量如何经过减法、除法、限幅、线性层、ReLU、Tanh 和动作缩放等运算；部分常量运算可能在导出时折叠。
- **权重与常量**：FP32 网络权重、冻结的观测均值/方差、动作缩放与关节限位。
- **接口描述**：输入输出名称、数据类型、张量形状。
- **元数据**：策略类型、关节顺序、观测排列、频率和控制参数，供调用端解释张量。

ONNX 不包含 optimizer、价值网络、AMP 判别器、训练用探索采样，也不包含人体几何模型、仿真器或环境状态。运行 ONNX 所需的观测由调用端提供。

项目用 `deploy_config.py` 集中定义 checkpoint 本身缺少的部署参数。导出时把必要参数写进 ONNX 的 `metadata_props["contract"]`，内容用 JSON 字符串编码，仍在同一个 ONNX 文件内部；不需要额外的 `contracts/*.json`。`policy.py` 的 `OnnxPolicy` 只是读取模型接口与内部元数据的薄包装，不承担 PT 加载、采样或实验统计。

## 3. 输入和输出约定

人体原始观测的排列如下，索引采用 Python 左闭右开切片：

| 切片 | 内容 | 维度 |
|---|---|---:|
| `0:17` | 训练关节顺序的位置，rad | 17 |
| `17:34` | 训练坐标约定下的关节速度，rad/s | 17 |
| `34:35` | 骨盆高度，m | 1 |
| `35:41` | 骨盆方向的切向量与法向量 | 6 |
| `41:44` | 骨盆 COM 线速度，m/s | 3 |
| `44:47` | 骨盆角速度，rad/s | 3 |
| `47:53` | 右脚、左脚相对骨盆的位置，m | 6 |
| `53:55` | 水平目标相对位置，m | 2 |

方向、速度、双脚和目标的向量特征按训练任务定义消除骨盆水平朝向。MuJoCo 的多轴关节速度需要转换到训练所用的子坐标系角速度；不能直接用其 XYZ hinge 速度填充所有相应维度。

外骨骼观测从人体观测选取：14 维下肢位置、14 维下肢速度、6 维双脚相对位置、6 维骨盆方向和 3 维骨盆角速度，共 43 维。下肢顺序沿用模型元数据中的 `hip_`、`knee_`、`ankle_` 关节顺序，不含目标位置、基座高度或线速度。

两个人体 ONNX 均提供：

| 输出名 | 形状 | 含义 |
|---|---|---|
| `latent_action` | `[B,17]` | 最终人体确定性均值，尚未经过 Tanh |
| `normalized_obs` | `[B,55]` | 基座网络的归一化观测，用于诊断 |
| `bounded_action` | `[B,17]` | Tanh 后的动作，范围 `[-1,1]` |
| `joint_target` | `[B,17]` | 缩放并限幅后的目标关节位置，rad |

融合模型额外提供 `base_action[B,17]`、`residual_action[B,17]` 和 `residual_normalized_obs[B,55]`，分别为基座原始均值、残差原始均值及残差网络的归一化观测。

两个外骨骼 ONNX 均提供：

| 输出名 | 形状 | 含义 |
|---|---|---|
| `latent_action` | `[B,2]` | 外骨骼确定性原始均值 |
| `normalized_obs` | `[B,43]` | 外骨骼网络的归一化观测 |
| `bounded_action` | `[B,2]` | Tanh 后的动作，范围 `[-1,1]` |
| `torque_command` | `[B,2]` | 外骨骼目标助力力矩，Nm；顺序为右膝、左膝 |

## 4. 导出时具体保留了哪些计算

各策略使用自己的冻结归一化统计量：

```text
normalized = clip((observations - running_mean) / (sqrt(running_variance) + 1e-8), -5, 5)
```

基座网络为 `55 → 1024 → 512 → 17`，人体残差为 `55 → 512 → 256 → 17`，外骨骼为 `43 → 512 → 256 → 2`，隐藏层使用 ReLU。基座和残差虽然接收同一份原始人体观测，但分别归一化，不能共用一份归一化结果。

人体融合发生在 Tanh 之前：

```text
base_action     = base_network(base_normalized_obs)
residual_action = residual_network(residual_normalized_obs)
latent_action   = base_action + 0.05 * residual_action
bounded_action  = tanh(latent_action)
joint_target    = clip((lower + upper)/2 + (upper - lower)/2 * bounded_action, lower, upper)
```

基座模型省略残差相加，其余映射相同。`lower`、`upper` 是训练任务的软关节限位。

外骨骼动作映射为：

```text
latent_action  = exo_network(exo_normalized_obs)
bounded_action = tanh(latent_action)
torque_command = 5.0 * bounded_action
```

现有 checkpoint 的残差系数为 `0.05`，助力力矩范围为每个膝关节 `[-5,5] Nm`。外骨骼力矩通过环境与人体 PD 力矩合成。DR 的增益损耗、延迟、噪声和接触参数属于环境扰动，没有固化为 ONNX 随机运算。

导出过程从 PT 中读取 actor 权重和 scaler，构造上述纯前向推理模块，用 `torch.onnx.export` 转换计算图。示例零观测仅用于描述计算图的输入形状，不是训练、校准或真实数据采样。导出前固定为评估模式，使用高斯策略的**均值**，不使用带探索噪声的采样动作。`log_std_parameter` 无需参与确定性部署；归一化统计量也不在部署期间继续更新。

在项目根目录执行：

```bash
uv run python sim2sim/export.py --policy all
```

`--policy` 也可选择 `human_base`、`human_with_residual`、`exo_policy` 或 `exo_policy_dr`。导出完成即可运行；一致性检验另由实验脚本执行。

## 5. 如何调用 ONNX

使用项目接口，只索取控制所需的输出：

```python
import numpy as np
from sim2sim.policy import OnnxPolicy

human = OnnxPolicy("assets/models/human_with_residual.onnx")
exo = OnnxPolicy("assets/models/exo_policy_dr.onnx")

human_obs = np.zeros((1, 55), dtype=np.float32)  # 示例形状；实用时须从当前仿真状态构造
exo_obs = np.zeros((1, 43), dtype=np.float32)
joint_target = human(human_obs, outputs=["joint_target"])[0]
torque_command = exo(exo_obs, outputs=["torque_command"])[0]
```

也可以直接使用 ONNX Runtime；此方式只需 NumPy 和 ONNX Runtime，无需 PyTorch 或 Isaac Lab：

```python
import numpy as np
import onnxruntime as ort

session = ort.InferenceSession("assets/models/human_base.onnx", providers=["CPUExecutionProvider"])
for item in session.get_inputs() + session.get_outputs():
    print(item.name, item.shape, item.type)

observations = np.zeros((1, 55), dtype=np.float32)
joint_target = session.run(["joint_target"], {"observations": observations})[0]
```

向 ONNX 传原始观测，调用端无需再次归一化。MuJoCo 使用 `joint_target` 后无需再做 Tanh 或缩放，`torque_command` 已是 Nm，无需再次乘以 5。

原 Isaac Lab 单策略任务接收 `latent_action`，由原环境做动作映射。MAPPO 任务已经在内部运行冻结基座，因此人体输入应使用融合模型输出的 `residual_action`，外骨骼输入使用 `latent_action`，由原环境完成残差融合、Tanh 和缩放。融合模型的完整 `latent_action` 不能再当作残差与基座相加。

### 推理频率、观测对齐与输出处理

当前策略控制周期为 `physics_dt × decimation = (1/480) × 4 = 1/120 s`。ONNX 文件描述一次输入输出运算，**本身没有计时器**；调用端需要按 120 Hz 提供一帧观测并更新动作。MuJoCo 的 480 Hz 物理步之间保持该目标，PD 控制器随实时关节状态计算力矩。推理频率是部署接口的一部分，应随原训练设置保持；单次推理速度快，不表示可以任意提高动作更新频率。

观测对齐不仅是凑满 55 或 43 个数。调用端需要按约定统一关节顺序、角度单位、Z 轴朝上、骨盆 heading 局部坐标、COM 线速度和多轴关节速度。一次推理的各项观测应对应同一控制时刻；实际部署还需处理传感器时间戳、状态估计和目标更新。MuJoCo 从当前物理状态构造这些量；实机程序可以从编码器、IMU 和估计器构造，同样不依赖 MuJoCo。

人体 ONNX 只生成目标关节位置，后续 PD 力矩、总力矩上限和执行器接口由调用端完成。外骨骼 ONNX 生成目标助力力矩，实际设备的执行器限幅、延迟与滤波也在调用端。应清楚选择原始动作或最终命令接口，避免重复归一化、Tanh、缩放或残差融合。

## 6. 一致性与闭环性能如何区分

推理一致性实验把**同一批原始观测**交给对应 PT 参考推理和 ONNX，比较原始均值、归一化观测、限幅动作及最终关节目标/力矩，报告 RMSE、最大绝对误差等。融合人体的 PT 参考也必须包含同一基座、残差和系数。该实验验证推理链转换是否正确。

```bash
uv run python experiments/test/inference_consistency/run.py --policy all --seed 1001
```

PT 真实观测记录只放在 `experiments/data/captures/`，只用于实验。可以通过 `sim2sim/run_isaaclab.py --backend pt --capture ...` 重新采集，运行方法见 [Sim2Sim README](../README.md)。固定记录隔离转换误差；更换随机种子、motion、时间相位和目标序列扩大输入分布覆盖。一致性脚本还加入随机输入和限幅边界，固定种子用于复现，不表示固定少数观测足以证明所有情况。

物理引擎间的轨迹会因接触与积分误差逐步分离，跨引擎实验应比较存活率、目标完成率、行走距离、运动误差和机械功等统计指标。助力节能实验中的 `力矩 × 角速度` 衡量机械功率，使用人体 PD 力矩估计时应注明；它不是直接测量的人体代谢能耗。推理一致性通过本身不能证明 MuJoCo 行走稳定或外骨骼具有节能效果。
