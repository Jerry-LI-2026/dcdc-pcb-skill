# 非隔离双向 DC-DC PCB 布线与复核

**哪些驱动线和保护线值得先改？改完以后，距离真的拉开了吗？**

这套 Agent Skill 面向使用嘉立创 EDA 的电源设计者。给出两个网络名和 PCB 文本快照，Python 脚本定位同层平行段，Agent 根据网络用途和回流条件解释结果。支持在同一组筛选条件下对比两个版本，全程只读。

![底层驱动线与故障线的改线对比，平行长度保持 7.62 mm，铜边距从 0.254 mm 增加至 0.762 mm](comparison.svg)

上图来自合成案例。两条线的平行长度没有变，改动的是**铜边距**。若筛选上限设为 0.5 mm，改版后名单会变空。把上限调到 1 mm，能看到它们仍在并行。

## 快速复现

使用 Python 3.10 或更新版本，仅用标准库。克隆后在仓库根目录运行。没有 MATLAB、EDA 或模型账号也能复算几何结果。

```bash
git clone https://github.com/516679ljr-rgb/dcdc-pcb-skill.git
cd dcdc-pcb-skill
python demo.py samples
python -m unittest -v
```

`demo.py` 只向新目录生成四个合成片段。若目录已存在，可直接使用原有示例，或指定另一个新目录。示例只用于算法复现，不能用于生产。

## 三个可运行案例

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

## 使用自己的板

输入单板导出的 UTF-8 文本快照，每行由 JSON 头、`||`、JSON 数据和可选尾符 `|` 构成。需有唯一的 `DOCHEAD`（PCB）与 `CANVAS`（mil）。只把坐标和线宽确为 mil 的快照交给脚本。生成样例可作为字段示范。不直接读取工程压缩包、Gerber、截图或在线账号。建议将原始数据放在仓库外。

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
| 双向 DC-DC PCB 布线复核 | 网络、层号、线段 ID、坐标与间距 | 已实现外层平行段筛查 |
| 复查布线改进 | 案例 1 的两次筛选 | 已实现前后版本对比 |
| 检查误判与异常 | 案例 2、3 和 [自动化测试](test_parallel.py) | 可本地复现 |
| 结合板图提出改线建议 | [Skill 工作流](SKILL.md) 与人工复核 | 已提供流程，模型验收记录待补 |
| 完整 PCB 交付与物理验证 | 完整工程、制造检查和样机证据 | 本仓库未发布整板，未声明实测通过 |

本项目从非隔离双向 DC-DC 布线实践中提取复核方法。当前版本不自动修改 PCB，不代替原生 DRC、回流检查或串扰实测。代码、文档和合成示例按 [MIT 许可证](LICENSE) 发布。

#嘉立创EDA AI生态热身赛
