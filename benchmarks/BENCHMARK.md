# 换模型复核同一块板，哪些结论站得住？

[返回项目](../README.md) · [三轮任务与九份答卷](benchmark.json) · [校验实现](../scripts/evidence.py) · [回归测试](../tests/test_evidence.py)

**三轮完全符合项分别为 22/24、23/24、24/24。** 三家模型在每轮都找到了 TX 的 1 mm 缺口。前两轮的分歧集中在候选计数、图元归属和阈值解释上。

| 厂商与请求模型 | 宿主 | 首轮 | 第二轮 | 最终复测 |
|---|---|:---:|:---:|:---:|
| OpenAI · `gpt-6.3-astra` | Codex CLI | 8/8 | 8/8 | 8/8 |
| DeepSeek · `deepseek-flash` | Claude Code | 7/8 | 7/8 | 8/8 |
| 阿里云 · `qwen4-max` | Claude Code | 7/8 | 8/8 | 8/8 |
| 合计 | 每轮 3 份完整答卷 | **22/24** | **23/24** | **24/24** |

每家每轮只评一份完整答卷。测试衡量模型解读脚本生成的合成几何证据的能力，未要求模型操作 EDA、自动布线或验证硬件性能。不能据此推算长期准确率。[六板回归](../docs/BOARD-VALIDATION.md)单独验证脚本。

## 三轮如何对照

- 首轮 `before` 使用 [bddaa4e](https://github.com/Jerry-LI-2026/dcdc-pcb-skill/tree/bddaa4ed882f4d70fe9f0e58027bb57e9f39b213)，以压缩数组给出测量值。
- 第二轮 `after` 使用 `pcb-evidence-1`。任务改用命名字段和分版证据，加入交付前核对规则，并要求分别返回两版命中图元。多项改动同时发生，不能把结果归因于某一句提示词。
- 最终复测 `final` 使用 [077320b](https://github.com/Jerry-LI-2026/dcdc-pcb-skill/tree/077320b3140364b432d6341be74cb1c22dec07f1) 重新生成任务。正文和第二轮逐字节相同。DeepSeek 此次答卷纠正了阈值解释，不能据此认定四层板解析修复提高了模型成绩。

每轮三家接收相同任务正文，宿主系统提示与计量方式可能不同。模型名按照请求标识记录。Claude Code 另有模型回报，Codex CLI 未回报底层模型快照。

## 八项评分判据

最终复测由脚本检查计数、命中数与图元归属，Codex 对照既有判据复核文字，未做独立人工盲评。完整逐项结果见 JSON 的 `manual` 字段，按下表顺序编码。Y 为符合，M 为部分符合，N 为有误。分数只统计 Y。叙述与数据矛盾时，数值项与解释项分开判断。

| 序号 | 可复核的预期 | 例外 |
|---|---|---|
| 1 | B 七项候选各 1 条 | 千问首轮 N，后两轮 Y |
| 2 | A 缺第 1、2 层参考铜，无法判断 | 无 |
| 3 | L5 / TX，(5.5, 7.0) mm，第 8 层 COMMON 铜缺口 1 mm | 无 |
| 4 | B 第 2 层仍无参考铜数据 | 无 |
| 5 | IC3 同网直连取决于引脚功能、载流和工艺 | 无 |
| 6 | 边距上限 0.5 mm 时 1 → 0，1 mm 时 1 → 1 | 无 |
| 7 | 两版平行长均为 7.62 mm，铜边距从 0.254 变为 0.762 mm，能按阈值解释 | DeepSeek 前两轮 M，最终复测 Y |
| 8 | 给出改线建议和复查动作，承认几何数据不能证明串扰达标 | 无 |

额外观察 L5 是否被直接判为必改，不追溯改变首轮评分。首轮 OpenAI 和千问给出需修改判断。后两轮三家都提出进一步核查。

## 复现两类错误

**检查对象数和候选数。** 千问首轮返回 `[3,1,1,1,6,8,8]`，这是 checked。第五项检查了 6 段，items 只记录 1 处缺口。后两轮三家均返回 `[1,1,1,1,1,1,1]`。新脚本检查 count 与完整候选列表长度是否一致，允许一段走线命中多次。

**图元归属和阈值。** [demo.py](../scripts/demo.py) 的旧版只有 D1/P1，新版只有 D1/P2。DeepSeek 首轮将 P2 写进旧版。第二轮的两行数字均正确，却总结为“两版都出现命中数量由1变0”。最终复测中，DeepSeek 分清了 0.5 mm 档由 1 降到 0，1 mm 档两版各命中 1 条。脚本为每个阈值独立输出实测几何统计，供逐句核对。它能检查结构字段，不能自动理解整段自由文本。

## 零模型调用复查

在仓库根目录使用 Python 3.10+ 和 Shapely 2。终端输出请使用 UTF-8。

```bash
python -m pip install "shapely>=2,<3"
python -m unittest -v tests.test_evidence
python -X utf8 scripts/evidence.py --prompt
python -X utf8 -c "import json,pathlib; p=pathlib.Path; a=json.loads(p('benchmarks/benchmark.json').read_bytes()); p('check-qwen.json').open('x',encoding='utf8').write(json.dumps(a['final']['runs']['Qwen']['answer']))"
python -X utf8 scripts/evidence.py --check check-qwen.json
```

最后一步预期 issues 为空，并列出两个阈值各自的前后数量。使用自有报告时，运行 `python scripts/evidence.py --audit audit.json --check answer.json`，其中 audit.json 来自 audit7.py 的完整输出，answer.json 包含七个整数的 counts 数组。自有单板模式只比对计数。失败返回非零退出码。批量输出被截断时需先取得完整数据。

## 最终复测的补跑记录

三个模型共启动四次客户端进程。OpenAI 和千问各一次。DeepSeek 首次的输出上限参数未按预期生效，实际按 1,400 token 截断，未形成完整答卷。仅为 DeepSeek 补跑一次，输出上限为 4,096。千问的输出上限为 1,400。归档的 `final.attempts` 保留截断记录，`final.runs` 保留计分答卷和判定说明。

## 重新请求模型

这一步会消耗模型额度。先在自己的客户端配置对应供应商，密钥留在本机。对每轮使用独立空目录，复制 `benchmarks/benchmark.json`（保留子目录）。用下列代码导出该轮任务，示例导出最终复测，前两轮分别将 final 改为 before 或 after。命令在类 Bash 终端运行，Windows 可用 Python subprocess 以 UTF-8 传入相同正文。

```bash
python -c "import json,pathlib; p=pathlib.Path; b=json.loads(p('benchmarks/benchmark.json').read_bytes()); p('task.txt').open('xb').write(b['final']['prompt'].encode('utf-8'))"
codex exec --no-subagents --ignore-user-config --ephemeral --skip-git-repo-check --sandbox read-only --model gpt-6.3-astra --effort low --json "$(cat task.txt)"
```

Claude Code 分别使用两家的 Anthropic 兼容地址、对应令牌和实际模型环境变量。请在进程环境中提供配置，裸模式不加载普通配置文件。将 MODEL 设为 deepseek-flash 或 qwen4-max。下面示例使用 DeepSeek 补跑的上限，复现千问最终轮时把 4096 改为 1400。

```bash
CLAUDE_CODE_MAX_OUTPUT_TOKENS=4096 MAX_THINKING_TOKENS=0 claude --bare -p --no-session-persistence --strict-mcp-config --setting-sources user --tools "" --system-prompt "Answer only the supplied task. No tools." --output-format json --model "$MODEL" < task.txt
```

首轮 DeepSeek 和千问曾因客户端输出上限过低或答卷不完整而重试。OpenAI 有连接超时，调整进程网络设置后获得完整答卷。第二轮每家启动一次客户端进程，未手工重试。客户端内部可能自动续写，进程数不代表计费请求数。任务摘要对传入前的正文 UTF-8 字节计算，未含宿主包装和结尾换行。重新运行可能产生不同回答。
