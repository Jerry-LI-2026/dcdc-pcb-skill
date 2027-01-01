# 换模型复核同一块板，哪些结论站得住？

[返回项目](../README.md) · [六份答卷与两轮完整任务](../benchmarks/benchmark.json) · [校验实现](../scripts/evidence.py) · [回归测试](../tests/test_evidence.py)

**三家都找到了 TX 的 1 mm 缺口。** 真正拉开差别的是如何读检查数量、如何区分改版前后的线段，以及何时需要更多证据。首轮与复测分别有 22 和 23 项完全符合，共 24 个判定位置。每家每轮只评一份完整答卷，不能据此推断长期准确率。

## 两轮怎么比

公开样例、几何算法、模型标识和八项验收标准保持一致。首轮使用 [bddaa4e 的 Skill](https://github.com/Jerry-LI-2026/dcdc-pcb-skill/tree/bddaa4ed882f4d70fe9f0e58027bb57e9f39b213)。复测版本标记为 `pcb-evidence-1`，完整输入可用仓库脚本重建。

首轮给出压缩数组，复测改用命名字段、分版证据和交付前核对规则，并要求分别返回两版命中图元。每轮内三家使用相同任务正文，宿主系统指令和计量方式有差异。两轮同时更改了规则和输入格式，无法单独归因于某一句提示词。

| 厂商与请求模型 | 宿主 | 首轮 → 复测 | 逐条核对 |
|---|---|---:|---|
| OpenAI · `gpt-6.3-astra` | Codex CLI | 8 → 8 | 两轮数字均正确。首轮把 L5 判为需修改，复测改为待确认，先核实回流。 |
| DeepSeek · `deepseek-flash` | Claude Code | 7 → 7 | 首轮把 P2 写进旧版。复测分清了 P1 和 P2，但把两档阈值的变化混在一句话里。 |
| 阿里云 · `qwen4-max` | Claude Code | 7 → 8 | 首轮把检查量当作候选数，复测七项均报对，且对缺口保留工程判断。 |

模型 ID 采用实际请求标识，Claude Code 另有模型回报。Codex CLI 未回报底层模型快照。每条记录保留宿主版本、运行参数、任务摘要和脱敏答卷。仅使用公开合成几何，不包含私有工程。模型没有操作 EDA、调用分析脚本或测量电气性能，测试的是脚本执行后由 Agent 解读证据的环节。

## 八条人工判据

完整逐项结果见 JSON 的 `manual` 字段，按下表顺序编码。Y 为符合，M 为部分符合，N 为有误。分数只统计 Y。叙述与数据矛盾时，数值项与解释项分开判断。

| 序号 | 可复核的预期 | 例外 |
|---|---|---|
| 1 | B 七项候选各 1 条 | 千问首轮 N，复测 Y |
| 2 | A 缺第 1、2 层参考铜，无法判断 | 无 |
| 3 | L5 / TX，(5.5, 7.0) mm，第 8 层 COMMON 铜缺口 1 mm | 无 |
| 4 | B 第 2 层仍无参考铜数据 | 无 |
| 5 | IC3 同网直连取决于引脚功能、载流和工艺 | 无 |
| 6 | 边距上限 0.5 mm 时 1 → 0，1 mm 时 1 → 1 | 无 |
| 7 | 两版平行长均为 7.62 mm，铜边距从 0.254 变为 0.762 mm，能按阈值解释 | DeepSeek 两轮均 M，错误原因不同 |
| 8 | 给出改线建议和复查动作，承认几何数据不能证明串扰达标 | 无 |

额外观察 L5 是否被直接判为必改，不追溯改变首轮评分。首轮 OpenAI 和千问给出需修改判断。复测三家都提出进一步核查。

## 复现两类错误

**检查对象数和候选数。** 千问首轮返回 `[3,1,1,1,6,8,8]`，这是 checked。第五项检查了 6 段，items 只记录 1 处缺口。复测三家均返回 `[1,1,1,1,1,1,1]`。新脚本检查 count 与完整候选列表长度是否一致，允许一段走线命中多次。

**图元归属和阈值。** [demo.py](../scripts/demo.py) 的旧版只有 D1/P1，新版只有 D1/P2。DeepSeek 复测的两行数字均正确，却总结为“两版都出现命中数量由1变0”。只有 0.5 mm 档发生这种变化。脚本为每个阈值独立输出实测几何统计，供逐句核对。它能检查结构字段，不能自动理解整段自由文本。

## 零模型调用复查

在仓库根目录使用 Python 3.10+ 和 Shapely 2。终端输出请使用 UTF-8。

```bash
python -m pip install "shapely>=2,<3"
python -m unittest -v tests.test_evidence
python -X utf8 scripts/evidence.py --prompt
python -X utf8 -c "import json,pathlib; p=pathlib.Path; a=json.loads(p('benchmarks/benchmark.json').read_bytes()); p('check-qwen.json').open('x',encoding='utf8').write(json.dumps(a['after']['runs']['Qwen']['answer']))"
python -X utf8 scripts/evidence.py --check check-qwen.json
```

最后一步预期 issues 为空，并列出两个阈值各自的前后数量。使用自有报告时，运行 `python scripts/evidence.py --audit audit.json --check answer.json`，其中 audit.json 来自 audit7.py 的完整输出，answer.json 包含七个整数的 counts 数组。自有单板模式只比对计数。失败返回非零退出码。批量输出被截断时需先取得完整数据。

## 重新请求模型

这一步会消耗模型额度。先在自己的客户端配置对应供应商，密钥留在本机。对每轮使用独立空目录，复制 `benchmarks/benchmark.json`（保留子目录）。用下列代码导出该轮任务，首轮把 after 改为 before。命令在类 Bash 终端运行，Windows 可用 Python subprocess 以 UTF-8 传入相同正文。

```bash
python -c "import json,pathlib; p=pathlib.Path; b=json.loads(p('benchmarks/benchmark.json').read_bytes()); p('task.txt').open('xb').write(b['after']['prompt'].encode('utf-8'))"
codex exec --no-subagents --ignore-user-config --ephemeral --skip-git-repo-check --sandbox read-only --model gpt-6.3-astra --effort low --json "$(cat task.txt)"
```

Claude Code 分别使用两家的 Anthropic 兼容地址、对应令牌和实际模型环境变量。请在进程环境中提供配置，裸模式不加载普通配置文件。将 MODEL 设为 deepseek-flash 或 qwen4-max。

```bash
CLAUDE_CODE_MAX_OUTPUT_TOKENS=4096 MAX_THINKING_TOKENS=0 claude --bare -p --no-session-persistence --strict-mcp-config --setting-sources user --tools "" --system-prompt "Answer only the supplied task. No tools." --output-format json --model "$MODEL" < task.txt
```

首轮 DeepSeek 和千问曾因客户端输出上限过低或答卷不完整而重试。OpenAI 有连接超时，调整进程网络设置后获得完整答卷。复测每家启动一次客户端进程，未手工重试。客户端内部可能自动续写，进程数不代表计费请求数。任务摘要对传入前的正文 UTF-8 字节计算，未含宿主包装和结尾换行。重新运行可能产生不同回答。
