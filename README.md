# PCB 布线与复核助手

**从非隔离闭环双向 DC-DC 设计中提炼的 Agent Skill。** 读取嘉立创 EDA 工程或通用 PCB 坐标，定位布线风险，对比改版前后，给出能回到板图逐项核对的建议。

[运行演示](#本地演示)　·　[查看 Skill](SKILL.md)　·　[三家模型实测](benchmarks/BENCHMARK.md)　·　[用自己的板](docs/GUIDE.md#使用自己的板)

## 改完之后，干扰风险真的消失了吗？

![合成电源板案例，驱动线 HO_DR 与故障线 FAULT_N 的平行长度不变，铜边距从 0.254 增至 0.762 毫米](assets/comparison.svg)

这组模拟走线的铜边距增至原来的 **3 倍**，两线仍平行 **7.62 mm**。用 0.5 mm 筛查，新版零命中。把上限放宽到 1 mm，两版各命中一次。助手会提醒工程师核查回流和故障输入波形，避免把零命中当作串扰已消除的证据。

## 三个关键设计

| 工程问题 | 助手如何处理 |
|---|---|
| 哪些地方值得先查？ | [七项筛查](docs/AUDIT7.md)覆盖过孔扇出、立碑风险、焊盘间穿线、同网直连、参考面缺口、平行串扰风险和转角。报告给出图元、坐标与测量值。 |
| 资料不全，还能判断吗？ | [适应型 Skill](SKILL.md)让模型按证据选择工具。隐藏参考铜时保留“待确认”。补回一层后，定位 TX 跨过的 1 mm 缺口，另一层仍待核实。 |
| 换模型，结论可靠吗？ | [脚本](scripts/evidence.py)核对候选数、阈值和图元归属，工程师复核解释。检查了 6 段走线、发现 1 处缺口，两个数字分开报告。 |

## 三家模型，同一套八项判据

| 完全符合项 | OpenAI · GPT-6.3 Astra | DeepSeek · Flash | 阿里云 · Qwen4-Max |
|---|:---:|:---:|:---:|
| 首轮 | 8/8 | 7/8 | 7/8 |
| 改进后 | 8/8 | 7/8 | 8/8 |

千问纠正了候选计数。DeepSeek 分清了两版图元，但文字总结仍与一档数据矛盾。每家每轮评阅一份完整答卷，测试范围是模型解读几何报告的能力。[查看逐项判定](benchmarks/BENCHMARK.md) · [核对六份答卷](benchmarks/benchmark.json)

## 本地演示

在仓库根目录用 Python 3.10+ 运行，无需模型账号、EDA 或实板。打开生成的 **demo.html**，切换网络对，查看改版前后的走线位置。

```bash
python scripts/review.py --demo --html demo.html
```

体验缺失参考铜的对照实验和七项报告，再运行以下命令。

```bash
python -m pip install "shapely>=2,<3"
python scripts/evidence_demo.py
python scripts/audit7.py examples/sample7.json --html audit.html
```

[审板操作手册](docs/GUIDE.md) · [MATLAB / Simulink 闭环验证](simulation/SIMULATION.md) · [离线测试](tests/) · [MIT 许可](LICENSE)

公开演示使用合成样例。PCB 分析只读，投板前仍需原生 DRC、工艺复核与实测。

#嘉立创EDA AI生态热身赛
