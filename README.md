# DeepSeek-V4.1-Flash in Claude Code: Native Thinking (`max` / `high` / `low`) vs. Thinking Disabled + `think` MCP Tool

本仓库记录了在 **Claude Code (`v2.1.353`)** 中为 **`deepseek-v4.1-flash`** 接入零依赖 `think`（「思考」）MCP 工具，并将两套**官方发布核心基准**完整移植到 Claude Code 上运行的系统性实测：

1. **[`sierra-research/tau2-bench` Airline](https://github.com/sierra-research/tau2-bench)**（Anthropic 官方发布 `think` 工具时的核心基准）—— 完整移植 7MB 官方业务数据库 `db.json`、官方 `policy.md` 与全套 14 个航司工具为本地 MCP Server，在 **20 道官方任务 × 4 种思考模式（共 80 轮）** 上采用官方确定性数据库哈希（`gold_db_hash`）判分；
2. **[`MathArena/apex_2025`](https://huggingface.co/datasets/MathArena/apex_2025)**（DeepSeek-V4.1-Flash 官方发布评测表中的高难竞赛数学基准，全部 12 题）—— 使用 `sympy` 符号等价判分；
3. **12 题多领域纯推理自建套件**（数论计数、约束满足、Python/JS 事件循环追踪、带券图 DP、禁手博弈、规则合规、条件概率、6×7 钥匙门迷宫等）与 **2 题完整 Claude Code 编码/调试任务**。

---

## 核心发现速览（TL;DR）

1. **原生思考三档（`max` / `high` / `low`）呈现完美的单调精度—成本阶梯**：
   - 在 20 道官方 `tau2-bench Airline` 任务上，完成轮次 DB 精确匹配率依次为 **`max` 100.0% (18/18) → `high` 94.7% (18/19) → `low` 89.5% (17/19)**，端到端 Pass@20 三档持平均为 **85% (17/20)**；
   - 平均输出 Token 从 `max` 的 **5,730** 降至 `high` 的 **4,430（-23%）** 与 `low` 的 **3,210（-44%）**；
   - **`effort=low` 与 `effort=high` 是综合性价比最高的原生档位**（尤其 `low` 以接近一半的 Token 拿到与 `max` 相同的 Pass@20）。
2. **「不开思考 + 思考工具（`mcp__think__think`）」Token 最省（-73%），但瓶颈在“多工具竞争下的自主触发率”，而非推理质量**：
   - 平均输出 Token 仅 **1,534（比 `max` 省 73%，比 `low` 省 52%）**，完成均耗时仅 **49.1s**；
   - 在 `tau2-bench Airline` 中，当模型**主动调用了 `mcp__think__think`（7/20 题，触发率 35%）**时，DB 匹配率高达 **85.7%（6/7）**，紧贴 `effort=low`（89.5%），且耗时更短（51s vs 83s）、Token 更省（2,586 vs 3,210）；
   - 当模型**跳过未调用（13/20 题，65%）**时，DB 匹配率骤降至 **53.8%（7/13）**，差距高达 **+31.9 个百分点**；
   - 而在**无竞争业务工具的 12 题纯推理集**中，模型自主触发率高达 **91.7%（11/12）**，调用思考工具的 11 题达成 **11/11（100%）全对**，且总耗时比 `max` 快 **46%**、Token 少 **52%**。
3. **在超长极限推理题（`MathArena/apex_2025`）上，思考工具能突破 Claude Code 单轮 `max_tokens=32k` 上限**：
   - 在 P05（CMM 2025 Individual P10）上，`effort=max` 受限于单轮推理时长在 360s 超时；而 `Disabled + Think Tool` 通过**连续两次调用 `mcp__think__think`**（跨轮累计 **54,813 output tokens / 19.5 万字推导**）成功解出，360s 内解题数达到 **3/12**（`max` 为 **2/12**）。
4. **两个极易踩坑的 Claude Code + DeepSeek 工程细节（抓包实证）**：
   - **坑 1（仅关设置关不掉 DeepSeek 思考）**：Claude Code 设 `alwaysThinkingEnabled: false` + `MAX_THINKING_TOKENS=0` 时只是**省略** `thinking` 字段，而 DeepSeek 端点在缺省时默认开启原生思考；必须显式发送 `{"thinking": {"type": "disabled"}}` 才能真正将原生思考归零。
   - **坑 2（`settings.json` 覆盖 CLI `--effort`）**：若 `~/.claude/settings.json` 的 `env` 中写死了 `"CLAUDE_CODE_EFFORT_LEVEL": "max"`，命令行传入 `--effort low` 或 `--effort high` 会被静默覆盖回 `effort: "max"`，必须同步覆盖 `CLAUDE_CODE_EFFORT_LEVEL` 并在请求中确认 `{"thinking": {"type": "enabled"}, "output_config": {"effort": "low|high|max"}}`。

---

## 实验图表

### 1. 官方 `tau2-bench Airline`（20 题）四模式准确率与 Token 单调缩放

![4-mode accuracy and token scaling](charts/01_tau2_effort_comparison.png)

### 2. 「思考工具」的触发率效应：调用时接近原生思考，多工具环境下易偷懒跳过

![Think tool trigger effect](charts/02_think_tool_trigger_effect.png)

### 3. 成本—准确率帕累托前沿（气泡大小 = 平均耗时）

![Cost-accuracy Pareto frontier](charts/04_pareto_efficiency_frontier.png)

### 4. 20 道官方 `tau2-bench Airline` 逐题结果矩阵（80 轮全量透明）

![Per-task heatmap](charts/03_tau2_per_task_heatmap.png)

---

## 详细数据表

### A. 官方 `sierra-research/tau2-bench` Airline（20 题 × 4 模式，抓包核验）

评测任务 ID：`0, 1, 2, 7, 8, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 25, 29, 30, 35`（涵盖改签、取消与拒绝非法取消、转人工、补办行李与舱位升级、多支付方式组合与礼券规则等），统一 240s 单题超时限制。

| 模式 | Wire 验证参数 | Pass@20 | DB 精确匹配@20 | 完成轮次 DB 准确率 | 超时数 (240s) | 平均输出 Tokens（完成） | 平均原生思考字数（完成） | 平均耗时（完成） |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`effort=max`** | `adaptive` + `effort:max` | 17/20 (85.0%) | **18/20 (90.0%)** | **18/18 (100.0%)** | 2 | 5,730 | 19,461 | 77.4s |
| **`effort=high`** | `enabled` + `effort:high` | 17/20 (85.0%) | **18/20 (90.0%)** | 18/19 (94.7%) | 1 | 4,430 (-23%) | 13,871 | 99.3s |
| **`effort=low`** | `enabled` + `effort:low` | 17/20 (85.0%) | 17/20 (85.0%) | 17/19 (89.5%) | 1 | 3,210 (-44%) | 9,148 | 83.4s |
| **`Disabled + Think Tool`** | `thinking:disabled` + `mcp__think__think` | 13/20 (65.0%) | 13/20 (65.0%) | 13/19 (68.4%) | 1 | **1,534 (-73%)** | **0** | **49.1s** |
| ↳ *主动调用思考工具子集 (7/20)* | `think_tool_calls >= 1` | *6/7 (85.7%)* | *6/7 (85.7%)* | *6/7 (85.7%)* | *0* | *2,586 (-55%)* | *0* | *51.0s* |
| ↳ *跳过未调用子集 (13/20)* | `think_tool_calls == 0` | *7/13 (53.8%)* | *7/13 (53.8%)* | *7/12 (58.3%)* | *1* | *919 (-84%)* | *0* | *48.0s* |

### B. 官方 `MathArena/apex_2025`（全部 12 题 × 2 模式，360s 超时限制）

| 模式 | 360s 内解出题数 | 解出的题目 | 关键观察 |
| :--- | :---: | :--- | :--- |
| **`effort=max`** | 2 / 12 (16.7%) | P06 (ELMO Shortlist 2025 N7, 131s), P09 (SMT 2025 P8, 144s) | 其余 10 题均在单轮 10 万~12 万字深度思考中触发 360s 超时 |
| **`Disabled + Think Tool`** | **3 / 12 (25.0%)** | **P05 (CMM 2025 P10, 348s)**, P06 (97s), P09 (156s) | P05 通过**连续 2 次调用 `mcp__think__think`**（累计 54,813 tok）跨轮接力求解成功 |

### C. 12 题纯推理套件（无其他业务工具干扰）

| 模式 | 通过率 | 平均分 | 总耗时（均耗时） | 总输出 Tokens | 思考工具调用率 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`effort=max`** | 12 / 12 (100.0%) | 1.000 | 287.2s (23.9s) | 32,572 | — |
| **`Disabled + Think Tool`** | 11 / 12 (91.7%) | 0.983 | **156.2s (13.0s)** | **15,613 (-52%)** | **11/12 (91.7%)**（调用时 11/11 全对） |
| **`Disabled Baseline`（对照组）** | 9 / 12 (75.0%) | 0.750 | 93.1s (7.8s) | 5,974 | —（3 题未提示无工具时出现 DSML 工具幻觉） |

---

## 仓库结构

```text
├── mcp/
│   ├── think-tool/server.mjs          # 零依赖 Node.js MCP 服务（提供 mcp__think__think）
│   └── tau2-airline/
│       ├── tau2_airline_core.py       # 官方 tau2-bench Airline 14 个工具与 FlightDB 精确移植
│       └── tau2_airline_mcp.py        # 供 Claude Code 调用的 14 工具航司 MCP Server
├── benchmarks/
│   ├── streaming_proxy.py             # 本地透明流式代理（精确控制 thinking / output_config 并留证）
│   ├── run_tau2_airline.py            # 官方 tau2-bench Airline Claude Code 评测脚本
│   └── run_matharena.py               # 官方 MathArena/apex_2025 Claude Code 评测脚本
├── scripts/
│   ├── download_data.py               # 一键拉取两套官方公开原始数据集
│   └── generate_charts.py             # 复现全部 4 张 200 DPI 对比图表
├── results/
│   ├── tau2_airline_20tasks_4modes.json
│   ├── matharena_apex_2025.json
│   └── pure_reasoning_12tasks.json
└── charts/
    ├── 01_tau2_effort_comparison.png
    ├── 02_think_tool_trigger_effect.png
    ├── 03_tau2_per_task_heatmap.png
    └── 04_pareto_efficiency_frontier.png
```

---

## 快速复现

### 1. 仅安装「思考」MCP 工具到你的 Claude Code

```bash
claude mcp add -s user think -- node /path/to/mcp/think-tool/server.mjs
```

> 注：Claude Code 会将非 ASCII 的 MCP 工具名清洗为下划线（例如 `思考` 会变为 `mcp__think____`），因此协议名保持 ASCII `think`（暴露为 `mcp__think__think`），并在工具 `title` 和 `description` 中使用中文「思考」。

### 2. 拉取官方测试集并运行评测

```bash
pip install pydantic sympy matplotlib
python scripts/download_data.py

# 运行官方 tau2-bench Airline（四模式任选）
python benchmarks/run_tau2_airline.py \
  --tasks 0,1,2,7,8,11,12,13,14,15,16,17,18,19,20,21,25,29,30,35 \
  --modes A_max,A_high,A_low,B_disabled_think_tool \
  --workers 8

# 运行官方 MathArena/apex_2025
python benchmarks/run_matharena.py --indices all --workers 6

# 重新生成图表
python scripts/generate_charts.py
```

---

## 实战选型建议（Claude Code + DeepSeek-V4.1-Flash）

- **日常开发 / 多工具 Agent（最推荐）**：使用原生 **`effort=low`** 或 **`effort=high`**（注意同步设置 `CLAUDE_CODE_EFFORT_LEVEL`，避免被 `settings.json` 覆盖为 `max`），相比 `max` 可省 **23%–44%** Token，同时保持 **85%–90%** 的高准确率。
- **极致省钱 / 低延迟场景**：使用 **`thinking: disabled` + `mcp__think__think`**（省 **73%** Token），但**强烈建议**在 `CLAUDE.md` 或系统提示词中加入显式规则（例如“在执行复杂政策判断、数据库写入或多步代码修改前，先调用 `mcp__think__think` 核对所有约束”），以把多工具环境下的触发率从 35% 拉升到接近 100%。
- **极限难题 / 容易撞单轮 `max_tokens` 上限的场景**：保留 `mcp__think__think` 作为显式草稿纸，可让模型跨轮分段推导，突破单轮生成长度限制。
