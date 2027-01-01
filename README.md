# 非隔离双向 DC-DC PCB 布线复核与闭环仿真

### 三家模型同题复测

[查看两轮实测对比](BENCHMARK.md) · [下载任务、八项判据和六份脱敏答卷](benchmark.json)

**检查了 6 段走线，到底有几处缺口？** 这块合成板只命中 1 处。首轮千问把检查数当成候选数。把两个数字分开标注、按版本列出图元后，三家在本次复测中都报对了数量和图元。DeepSeek 的文字总结仍把两档阈值混为一谈。脚本现在能分档生成结论，便于核实这类矛盾。

| 请求模型 | 首轮完全符合项 | 复测完全符合项 |
|---|---:|---:|
| OpenAI · gpt-6.3-astra | 8/8 | 8/8 |
| DeepSeek · deepseek-flash | 7/8 | 7/8 |
| 阿里云 · qwen4-max | 7/8 | 8/8 |

每家每轮取一份完整答卷，按同样八项人工核对。测试覆盖 Skill 的几何报告解读，未测模型自主操作 EDA。结果只适用于这组输入。安装 Shapely 2 后，运行 `python -m unittest -v test_evidence` 可离线复查，零模型调用。

**模型会更新，PCB 复核方法也可以变。怎样让每个结论都能复查？**

这套适应型 Skill 把验收要求和实现方法分开。Agent 可以选择随附脚本、原生 EDA 接口或新算法，交付时要给出图元、位置、测量值和未覆盖范围。新方法可以提出七项之外的发现，也可以用原始证据纠正旧方法。详见[方法选择与对照实验](AUDIT7.md)。

### 同一块板，给它不同的证据

合成传感器接口板的走线保持不变，只改变可见的参考铜数据。

| 输入 | 第五项判断 | Agent 接下来要做什么 |
|---|---|---|
| A · 只有走线和层映射 | 待确认，0 段可查 | 获取已填充的参考铜，避免把缺数据当成无问题 |
| B · 恢复一层参考铜 | 6 段可查，TX 线 L5 在 (5.5, 7.0) mm 处跨过 1.000 mm 缺口 | 回查该处回流路径，第 2 层继续标记待确认 |

两次都发现 IC3 的同网焊盘直连，是否保留取决于载流、散热和阻焊。这个实验展示工作流如何随证据调整。跨模型表现需要另做同任务实测。

在仓库根目录用 Python 3.10+ 运行[对照演示](evidence_demo.py)，无需真实板卡或模型账号。

```bash
python -m pip install "shapely>=2,<3"
python evidence_demo.py
python audit7.py sample7.json --html demo7.html
```

### 电源板案例 · 哪些驱动线和保护线值得先改？

这套 Agent Skill 面向使用嘉立创 EDA 的电源设计者。给出工程文件、板名和网络对，Python 脚本定位同层平行段并计算信号过孔到最近参考过孔的中心距，Agent 根据网络用途和回流条件解释结果。PCB 分析只读。[MATLAB 与 Simulink 示例](SIMULATION.md)可独立运行，比较限流参数变化前后的闭环响应。

![底层驱动线与故障线的改线对比，平行长度保持 7.62 mm，铜边距从 0.254 mm 增加至 0.762 mm](comparison.svg)

上图来自合成案例。两条线的平行长度没有变，改动的是**铜边距**。若筛选上限设为 0.5 mm，改版后名单会变空。把上限调到 1 mm，能看到它们仍在并行。

## 快速复现指定网络对的测量

使用 Python 3.10 或更新版本，仅用标准库。克隆后在仓库根目录运行。没有 MATLAB、EDA 或模型账号也能复算几何结果。

```bash
git clone https://github.com/Jerry-LI-2026/dcdc-pcb-skill.git
cd dcdc-pcb-skill
python review.py --demo --html demo.html
python demo.py samples
python -m unittest -v
```

双击生成的 **demo.html**。在上方切换网络对，展开“查看图元与坐标”，再对照换层位置附近的参考过孔。报告不需服务器或外部资源。每次生成请换用新文件名，以免覆盖原有结果。

`demo.py` 只向新目录生成四个合成片段。若目录已存在，可直接使用原有示例，或指定另一个新目录。示例只用于算法复现，不能用于生产。

## 通用 PCB 七项筛查

电源板、传感器接口板和控制板都可以按几何与网络关系检查。无需预设位号、网络名或电源拓扑。先在新环境中运行以下命令，打开生成的七项报告。合成样例预期每项各一个候选，第四项按用途复核。详见[输入格式与检测范围](AUDIT7.md)。

```bash
python -m pip install "shapely>=2,<3"
python audit7.py sample7.json --html audit.html
```

## 闭环仿真演示

同一个 4 Ω 负载，为什么一次能恢复到 12 V，另一次只能到 10 V？在 MATLAB 中进入仓库目录，执行以下任一命令。已在 R2020b 验证。

```matlab
dcdc_check('run_demo','matlab')     % 只需要 MATLAB
% dcdc_check('run_demo','simulink') % 可选替代方案，同时运行两种实现
```

打开生成的 `run_demo/compare.png`。两组分别运行 Buck、Boost 负载阶跃及输入跌落，另含一个故意过载的 Buck 工况。回到终端核对 10 条波形记录。

```bash
python sim_review.py --csv run_demo/A/review.csv --after run_demo/B/review.csv --traces --key buck_load
python sim_review.py --demo
```

第一条命令从 CSV 波形复算指标。第二条可单独运行，只查看随附的 A 组记录，无需 MATLAB。A 组 4 项符合、1 项偏差。B 组将 Buck 电流指令上限从 5 A 降到 2.5 A，3 项符合、2 项偏差。原过载项仍有偏差，新增偏差为 `buck_load`。

![合成闭环仿真，比较两种限流参数下的输出电压和电感电流](simulation.png)

## 三个 PCB 复核案例

**1 · 对比驱动与保护线改版**

```bash
python parallel.py samples/before.txt --nets HO_DR FAULT_N --after samples/after.txt
python parallel.py samples/before.txt --nets HO_DR FAULT_N --after samples/after.txt --max-gap 1
```

第一条命令应从 1 对变成 0 对。第二条命令应在底层找到 D1/P1 和 D1/P2，两版共同投影均为 7.62 mm，铜边距分别为 0.254 mm 和 0.762 mm。

**2 · 检查斜向采样线，排除异层干扰项**

```bash
python parallel.py samples/diagonal.txt --nets ADC_I PWM_A
```

只列出顶层 S1/C1，平行 7.184205 mm，铜边距 0.156010 mm。底层 C2 不参与同层计算，邻层耦合仍需另行判断。

**3 · 改版网络缺失时拒绝给出结论**

```bash
python parallel.py samples/before.txt --nets HO_DR FAULT_N --after samples/missing.txt
```

预期退出码为 2，并提示 FAULT_N 缺少外层 LINE。示例中网络已更名。先核对网表和版本，不能把缺失的数据当成没有风险。

## 交给 Agent 复核

在支持本地文件与 Python 的 Agent 中打开本仓库，指定读取 [SKILL.md](SKILL.md)，也可将仓库目录作为名为 `dcdc-pcb-skill` 的 Skill 安装到宿主中。示例任务如下。

> 请按 SKILL.md 复核 samples/before.txt 和 samples/after.txt。HO_DR 为门极驱动，FAULT_N 为故障输入。先用默认筛选，再将铜边距上限改成 1 mm。列出定位证据，说明是哪项几何量变化，以及哪些问题还需要板图或实测确认。

评估时应保留代码提交号、宿主、模型厂商、实际模型版本、输入、命令及回答。脚本单元测试与模型兼容性验证分别记录。

[七项布线与装配复核](SKILL.md#结合板图复核七项布线与装配问题)提供几何候选、位置及建议。工艺与电气结论需要板图、封装资料和实测证据。例如相邻同网的功率脚可以按载流和散热需要直连，细间距逻辑脚则要看阻焊与邻近焊盘。

## 使用自己的板

### 直接读取本地工程

用 [review.py](review.py) 读取嘉立创 EDA 专业版导出的 `.epro2`、原始 `.epru` 或单板快照。先列出所有板，再按显示的准确名称选择。下列工程名、板名和网络名均为示例。

```bash
python review.py design.epro2 --list-boards
python review.py design.epro2 --pcb RevA --after-pcb RevB --pair HO_DR FAULT_N --pair ADC_I PWM_A --html compare.html
python review.py old.epro2 --pcb RevA --after new.epro2 --after-pcb RevB --pair HO_DR FAULT_N --reference GND
```

不填 `--after` 或 `--after-pcb` 可只看一块板。省略 `--html` 输出 JSON。多板未选、重名、网络缺失或单位不明确时停止。工程包须包含唯一、未加密且解压后不超过 128 MiB 的 `.epru`，工具不释放附件到磁盘。只支持已确认坐标和线宽以 mil 表示的 PCB，不能直接解析 `.eprj3`、Gerber 或截图。

报告把信号孔与距离最近的同名参考网普通过孔配对。引用其他地网时改用 `--reference`。缺少对应参考孔时显示空值，最近直线距离无法反映参考面开槽及实际电流路径。两版无自动图元对应，请结合位置复核。

**数据范围**　报告包含板名、所选网络、局部坐标和图元 ID。真实数据和输出建议留在仓库外。仓库只带合成案例。

### 使用单板文本

输入单板 UTF-8 文本快照，每行由 JSON 头、`||`、JSON 数据和可选尾符 `|` 构成。需有唯一的 `DOCHEAD`（PCB）与 `CANVAS`（mil）。生成样例可作为字段示范。

```bash
python parallel.py my-board.txt --nets HO_DR FAULT_N --min-length 3 --max-gap 0.5
```

- `layer` 为 1 或 2，分别表示顶层和底层。`ids` 顺序与命令中的网络名一致。`on_first_mm` 给出共同投影在第一条线上的端点，保留原始坐标方向。
- `gap_mm` 为平行中心线垂距减去两条线宽之和的一半。`length_mm` 为沿线方向的区间交集长度。负边距或边界接触优先列出，需回到 EDA 核查。
- `count` 按线段对计数，`longest_mm` 是最长候选单段。无候选时最长值为 `null`。拆分线段会改变统计，不能将各段长度直接相加。
- `lines_by_layer` 显示选定网络的外层直线数，`skipped` 记录部分跳过的几何类型。仅分析同层平行直线，不覆盖拐角端帽、弧线、焊盘、覆铜、过孔、相邻层或全部近似平行情况。阈值是示例筛选条件，不是制造规则。

## 目标验收表

| 任务 | 可核验依据 | 当前状态 |
| --- | --- | --- |
| 通用七项几何筛查 | [接口板样例](sample7.json)、[正反例测试](test_audit7.py) | 支持 JSON 和离线 HTML，标注未覆盖部分 |
| 闭环工况与参数对照 | [模型说明与判据](SIMULATION.md)、[MATLAB 入口](dcdc_check.m) | 5 个工况、2 组参数，支持 Simulink 逐点比对 |
| 仿真记录及波形核验 | [示例记录](simulation_example.csv)、[自动化测试](test_sim_review.py) | 汇总三种状态，复算公开示例指标，检查缺样及重复键 |
| 双向 DC-DC PCB 布线复核 | 网络、层号、线段 ID、坐标与间距 | 已实现外层平行段筛查 |
| 复查布线改进 | 案例 1 的两次筛选 | 已实现前后版本对比 |
| 检查误判与异常 | 案例 2、3 和 [自动化测试](test_parallel.py) | 可本地复现 |
| 读取包含多个 PCB 的工程包 | [合成多板测试](test_review.py)，验证板名选择、缺失报错与不覆盖已有文件 | 已支持指定结构的 .epro2 |
| 离线复核过孔与平行段 | 运行 `python review.py --demo --html demo.html` | 可切换网络、展开坐标、对比间距 |
| 结合板图提出改线建议 | [Skill 工作流](SKILL.md) 与人工复核 | 已提供流程，模型验收记录待补 |
| 完整 PCB 交付与物理验证 | 完整工程、制造检查和样机证据 | 本仓库未发布整板，未声明实测通过 |

本项目从非隔离双向 DC-DC 布线实践中提取复核方法。当前版本不自动修改 PCB，不代替原生 DRC、回流检查或串扰实测。代码、文档和合成示例按 [MIT 许可证](LICENSE) 发布。

#嘉立创EDA AI生态热身赛
