# MATLAB / Simulink 闭环仿真与记录复核

## 复现任务

> 请按 SKILL.md 比较两个电流指令上限下的闭环表现。给出变化的工况、末值和判据，说明过载项为什么仍有偏差。区分本次仿真、已有记录和需要硬件实测的内容。

在 simulation 目录运行本文的 MATLAB 和 Python 示例。MATLAB R2020b 已验证。输出路径必须是新目录，支持绝对路径。第二种运行方式额外需要 Simulink。均不依赖 Simscape。

```matlab
dcdc_check('run_demo','matlab')
% 或使用含 Simulink 的交叉检查
dcdc_check('run_cross','simulink')
```

从终端运行以下命令，Python 3.10+，仅用标准库。若选第二种方式，将 run_demo 换成 run_cross。

```bash
python sim_review.py --csv run_demo/A/review.csv --after run_demo/B/review.csv --traces --key buck_load
```

没有 MATLAB 时可执行 `python sim_review.py --demo --key buck_overload`。这会读取随附的 Simulink A 组结果，不执行模型。若只需单次求解，执行 `dcdc_sim('trial','matlab',5)`。用 `dcdc_plot('run_demo/A','run_demo/B')` 打开图窗。

## 结果如何判读

A、B 组的 Buck 电流指令上限分别为 5 A、2.5 A，Boost 均为 6 A。5 ms 时施加事件，输入跌落在 10 ms 恢复。判据为最后 2 ms 电压最大绝对相对误差不超过 1%，同时从事件起最大绝对相对误差不超过 15%。这些阈值仅用于演示。

| 工况 | 条件 | A 组末值 | B 组末值 | 结论 |
| --- | --- | ---: | ---: | --- |
| buck_load | 24 V 降至 12 V，负载从 12 Ω 切至 4 Ω | 11.999 V | 10.000 V | 符合 → 偏差 |
| boost_load | 12 V 升至 24 V，负载切至 12 Ω | 24.000 V | 24.000 V | 均符合 |
| buck_dip | 输入从 24 V 降至 12.4 V 再恢复 | 12.001 V | 12.001 V | 均符合 |
| boost_dip | 输入从 12 V 降至 9.6 V 再恢复 | 24.000 V | 24.000 V | 均符合 |
| buck_overload | 负载切至 1.5 Ω | 7.500 V | 3.750 V | 均偏差 |

在 4 Ω 负载上保持 12 V 需要 3 A，B 组的 2.5 A 指令上限使稳态输出降至约 10 V。1.5 Ω 负载需要 8 A，超过两组指令上限。此例说明比较时还要看数值，状态未变化的过载项仍有明显差异。

## 模型、输入与边界

- 两个功率方向分别使用连续导通平均模型，独立从稳态启动。正电流沿各自功率方向定义，不模拟在线换向。电感 150 µH、串联电阻 50 mΩ、输出电容 470 µF。外环 PI 生成电流指令，内环按电流误差与输入、输出电压计算占空比，范围 0.02 至 0.95。
- Buck 采用 L·di/dt = d·Vin − v − r·i，C·dv/dt = i − G·v。Boost 采用 L·di/dt = Vin − (1−d)·v − r·i，C·dv/dt = (1−d)·i − G·v。G 是负载电导。前向欧拉步长 2 µs，每段 25 ms，共 12,501 点。
- MATLAB 循环求解与 Simulink 标准模块分别实现同一套离散方程。Simulink 模型在内存临时创建并关闭，不编辑现有模型。逐点比较输出电压、电感电流、占空比、电流指令、输入电压、负载电导，各列按自身单位，任一绝对差超过 1e-7 则停止。MATLAB 单独运行时差异列为 NaN，表示未比较。
- 案例使用合成参数，未从 PCB 提取寄生参数，不模拟开关纹波、死区、短路保护、热或 EMI。两种实现相符仅说明数值一致，不能证明实物性能。用户工程的 Simscape 模型单独核对依赖与工况。

## 复核已有工况表

`python sim_review.py --csv review.csv` 接受 UTF-8 表，至少含唯一工况标识 key、判据 criterion、状态 status。支持“符合、偏差、需实测”及 pass、deviation、needs_test。可加 `--after other.csv` 比较同一工况集合、同一判据下的状态变化。先人工核对模型版本、单位、初始条件与变更变量。重复键、空判据、未知状态及工况不匹配时退出码为 2。工况出现偏差属于有效结果，命令仍可成功退出。

`--traces` 只适用于本示例生成的 5 份波形，检查时间轴、样点数和数值范围，复算末值、末段误差、事件后误差及电感峰值。其他工程只汇总已有状态。处理故障保护时应区分 PWM 停发、驱动关断、锁存和主回路断流，保留复跑日志及待实测项目。
