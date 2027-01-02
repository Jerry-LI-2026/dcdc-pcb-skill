# PCB 布线与复核助手

**用 AI 复核 PCB 布线，让每条建议都能回到板图上查证。** 这套 Agent Skill 源于非隔离闭环双向 DC-DC 设计。脚本测量几何关系，模型结合电路用途解释风险，缺少证据时标出待确认项。

[运行演示](#本地演示)　·　[查看 Skill](SKILL.md)　·　[六板回归报告](docs/BOARD-VALIDATION.md)　·　[三家模型实测](benchmarks/BENCHMARK.md)　·　[用自己的板](docs/GUIDE.md#使用自己的板)

**六块真实 PCB 均已完成回归筛查。** 四层板曾因内层铺铜连接线无法解析而中断。修复后，原有五块板的输出保持一致。六板共抽查 127 对同网端点，113 对找到几何路径，其余 14 对保留待核。公开仓库提供脱敏汇总和[内层合成测试](tests/test_inner_plane.py)。

在 Agent 中打开本仓库，试着问“请读 SKILL.md，用合成样例对比隐藏和恢复参考铜的两份报告。哪一条线有证据支持，哪一层还不能判断？”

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

三家模型解读同一份公开合成 PCB 报告，按八项判据逐条评分。六块真实板的回归由本地脚本另行完成。

| 轮次 | OpenAI · GPT-6.3 Astra | DeepSeek · Flash | 阿里云 · Qwen4-Max | 合计 |
|---|:---:|:---:|:---:|:---:|
| 首轮 | 8/8 | 7/8 | 7/8 | 22/24 |
| 第二轮 · 改进证据格式 | 8/8 | 7/8 | 8/8 | 23/24 |
| 最终复测 · 沿用第二轮题目 | 8/8 | 8/8 | 8/8 | **24/24** |

千问从第二轮起分清了检查对象数与候选数。最终复测中，DeepSeek 也正确解释了为何只有 0.5 mm 档的命中数下降。每家每轮只评一份完整答卷，不能据此推算长期准确率。

[查看三轮评分与补跑说明](benchmarks/BENCHMARK.md) · [核对九份答卷](benchmarks/benchmark.json)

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
python -m unittest -v
```

生成报告时请使用新文件名，已有文件不会被覆盖。安装上述 Shapely 依赖后，当前版本应运行 90 项测试，结尾为 OK 且没有 skipped。

## 用自己的 PCB

可读取支持的嘉立创 EDA 专业版 `.epro2`、`.epru`、旧版 `.epro` 1.8 或通用毫米坐标 JSON。先[选择工程中的板](docs/GUIDE.md#使用自己的板)，再按需要核对[同网铜路径](docs/AUDIT7.md#同网铜路径)、[供电与回流](docs/AUDIT7.md#多路供电与回流)或[四层板内层铜](docs/AUDIT7.md#四层板的内层铺铜连接线)。

[审板操作手册](docs/GUIDE.md) · [MATLAB / Simulink 闭环验证](simulation/SIMULATION.md) · [离线测试](tests/) · [MIT 许可](LICENSE)

公开演示使用合成样例。PCB 分析只读，投板前仍需原生 DRC、工艺复核与实测。

#嘉立创EDA AI生态热身赛
