# 产品需求文档（PRD v3 — 实验与可观测性驱动版）

## 1. 产品概述
- **产品名称：** LogicWeaver——自然语言逻辑建模、校验与线性导出引擎
- **目标用户：** 研究者、系统架构师、法务/政策分析师、技术文档作者及逻辑推理开发者。
- **核心价值：** 将非结构化文本拆解为可校验、可复用的结构化逻辑图谱，通过 LLM 回路补齐隐含前提与边界例外，并一键导出为高度可读的树状大纲或自然语言段落。
- **核心交付目标（A/B 实验驱动）：**
  1. **严守单一变量的 A/B 双底层实现：** 同时交付 **实验组 A（同底层统一图 `UnifiedBackend`）** 与 **实验组 B（双层分离图 `DualLayerBackend`）**，共用同一套上层算法、Prompt 骨架与渲染管线，支持初始化指定、并行对照与无损互转；
  2. **内建全链路可观测性与自动化评测套件：** 内置结构化埋点日志、标准基准评测集与 CLI/WebUI 对照评测工具，直接量化对比两组架构的准确率、Token 成本、人工修正率与可读性；
  3. **双端交互交付与自定义 LLM 网关：** 提供 **CLI 命令行工具**、**WebUI 可视化工作台（含 A/B 并排盲测视图）** 以及**多厂商/本地端点自定义 LLM 配置接口**。

---

## 2. A/B 实验对照矩阵与核心评估指标（KPIs）

本阶段研发的核心目的之一是通过受控 A/B 实验为后续架构收敛提供数据依据。系统必须自动采集以下四维量化指标：

| 评估维度 | 具体量化指标 | 采集埋点位置 | 优化决策指导意义 |
| :--- | :--- | :--- | :--- |
| **LLM 抽取与补全质量** | • 首轮 JSON/Schema 一次通过率<br>• 范畴类型错误拦截率<br>• 跨层引用（名物化/物化）准确率<br>• 概念同义归并召回率 | `LLM Gateway` + `Validator` | 验证同底层统一表是否因结构过自由导致小模型更易犯范畴错误，或反而因减少嵌套提升一次通过率。 |
| **Token 成本与延迟** | • 单次拆解平均 Input/Output Token 数<br>• 补全回路收敛所需平均轮次<br>• 校验与树投影 P95 耗时（ms） | `Completer Loop` + `Backend` | 对比双层结构（双套 Schema 上下文）与单层结构在 Token 消耗与收敛速度上的开销差异。 |
| **人工干预与修正成本** | • LLM 补全项采纳率（Accept Rate）<br>• 人工手动修改/重连边的操作次数<br>• 跨层操作平均交互步数 | `WebUI Action Logger` + `Patch History` | 衡量哪种模型更贴合人类心智——例如双层版的显式物化是否比同底层的直接连边更繁琐。 |
| **导出文本可读性** | • 共享节点代词/别名替换准确度<br>• 导出段落冗余重复句比例<br>• WebUI 并排盲测偏好胜率 | `TreeProjector` + `SentencePlanner` + `WebUI` | 检验双层版的独立 `ConceptGraph` 别名索引是否在长文本指代消解上显著优于同底层标签。 |

---

## 3. 功能需求清单（Functional Requirements）

### 模块一：双底层存储引擎实现（核心必选）
| 需求编号 | 功能点 | 详细说明 | 验收标准 |
| :--- | :--- | :--- | :--- |
| **FR-ARCH-01** | 实验组 A：同底层统一图存储 (`unified`) | 实现单一 `nodes` + `edges` 存储引擎，`term`、`proposition`、`combinator` 共存同表，支持命题直接作 `subject_id`、概念关系与推理边同图遍历，并内置**运行时类型约束矩阵**拦截范畴错误。 | 初始化 `--backend unified` 后所有增删改查、跨层直连、图算法遍历与持久化（单表 JSON / SQLite / DuckDB 邻接表）正常运行；非法连边被精准拦截并写入埋点。 |
| **FR-ARCH-02** | 实验组 B：不同底层双层图存储 (`dual_layer`) | 实现物理隔离的 `ConceptGraph`（TBox）与 `PropositionGraph`（ABox）双层引擎，维护独立概念别名倒排索引与动态主称呼，通过显式 `PropRef` 包装与 `reify`（概念关系物化为公理）实现跨层桥接。 | 初始化 `--backend dual_layer` 后概念层与命题层独立维护；执行“物化为公理”能正确生成带 `origin: "reified"` 的 `axiom` 节点。 |
| **FR-ARCH-03** | 双版本无损互转与兼容 | 提供双向迁移器（`unified <-> dual_layer`），确保同一套业务数据、投影结果与线性导出文本在两个底层版本下语义完全一致。 | 对同一测试语料分别运行两个版本并执行互转，校验诊断结果与导出文本树结构 100% 一致。 |

### 模块二：自动化评测与全链路可观测性（A/B 实验核心）
| 需求编号 | 功能点 | 详细说明 | 验收标准 |
| :--- | :--- | :--- | :--- |
| **FR-EVAL-01** | 结构化实验埋点总线 | 每次执行拆解、校验、补全、人工审批与导出操作时，自动向项目级 `telemetry.jsonl` 写入标准化指标事件（含 `run_id`、`backend`、`model_profile`、`tokens`、`retry_count`、`accept_rate`、`latency_ms`）。 | 任意操作均产生完整可解析的 JSONL 日志，且支持按 `backend` 与 `model_profile` 聚合统计。 |
| **FR-EVAL-02** | 内置标准基准评测集 | 系统内置 4 类标准测试语料包：① 单主线深度论证；② 多主体外部条件阻断（如电网停电例外）；③ 高频同义概念跨段复现；④ 循环论证与缺前提陷阱，附带标准参考答案（Golden Graph）。 | 开箱即用，支持用户扩充自定义评测用例目录。 |
| **FR-EVAL-03** | 自动化 A/B 对比评测命令 | 提供 `lw eval` 命令，一键驱动 `unified` 与 `dual_layer` 在同一评测集和同一 LLM 配置下运行完整闭环，输出 Markdown/JSON 横向对比报告与结构差异 Diff。 | 单条命令即可跑完全量对比并输出四维指标对照表。 |

### 模块三：自定义 LLM 配置接口（核心必选）
| 需求编号 | 功能点 | 详细说明 | 验收标准 |
| :--- | :--- | :--- | :--- |
| **FR-LLM-01** | 多提供商适配器 | 支持 OpenAI 官方及所有 **OpenAI-Compatible 接口**（DeepSeek、Qwen、OpenRouter、vLLM、OneAPI 等）、Anthropic 原生接口、以及本地 **Ollama / LM Studio**。 | 可配置 `base_url`、`api_key`（支持 `${ENV_VAR}`）、`model_name`、`timeout`、`max_retries`、`temperature` 与自定义 HTTP Headers。 |
| **FR-LLM-02** | 分阶段模型路由 | 允许用户为不同阶段指定不同 LLM Profile：**文本拆解（Extractor）**、**缺口补全（Completer）**、**分句润色（Realizer，可选关闭）**。 | 配置文件或 WebUI 设置页可独立绑定三个阶段的 Profile，未单独指定时回退至 `default` Profile。 |
| **FR-LLM-03** | 连通性与 Schema 能力检测 | 提供一键“测试连接（Test Connection）”功能，验证端点连通性、鉴权状态及 Structured Outputs / JSON Mode 支持度。 | CLI 执行 `lw llm test` 与 WebUI 点击测试按钮，能在 5 秒内返回延迟、模型响应及 JSON 遵循状态提示。 |
| **FR-LLM-04** | 结构化输出容错与重试 | 当自定义小模型输出非标准 JSON 或违反词表枚举时，自动触发 Schema 校验错误回传与局部修复重试（最多 3 次），并记录重试次数至埋点总线。 | 即使使用非严格 JSON Mode 的本地模型，常规拆解任务成功率达到预期且重试指标可追踪。 |

### 模块四：逻辑图谱建模、补全回路与线性导出
| 需求编号 | 功能点 | 详细说明 | 验收标准 |
| :--- | :--- | :--- | :--- |
| **FR-CORE-01** | 文本拆解与概念对齐 | 输入自然语言文本，自动提取概念/词项（含别名与短指代）和命题（含主语引用、谓词、角色与对称逻辑边），自动对齐已有概念节点。 | 相同概念的不同表述在两个底层版本中均能自动归并并写入 `aliases`。 |
| **FR-CORE-02** | 确定性逻辑诊断 | 内置静态规则校验器：检测无前提推论、循环依赖、悬空引用、范畴类型错误及孤立节点。 | 校验耗时 < 50ms，精准定位问题节点 ID 与错误类型代码。 |
| **FR-CORE-03** | LLM 增量补全回路 | 针对诊断出的漏洞，一键触发或自动执行最多 $N$ 轮增量补全，生成 `implicit_premise` 或 `unless`/`restricts` 补丁。 | 补全内容必须带有 `origin: "llm_inferred"` 标记；支持用户逐条**采纳（Accept）**、**修改（Edit）**或**驳回（Reject）**并记录采纳率。 |
| **FR-EXP-01** | 多视角树投影与分句导出 | 支持逆向追因树与正向推果树投影、共享节点代词/别名折叠、环路截断，并经分句规划器导出为 **Markdown 大纲**、**自然语言段落**或 **YAML/JSON**。 | 超过 3 层嵌套的复合条件自动切分为独立短句，无超过 80 字的连续套娃长句。 |

### 模块五：CLI 命令行工具交付规格
CLI 命令统一入口为 `logic-weaver`（简写 `lw`），支持 `--json` 机器可读输出与管道输入：

- **项目与底层架构管理：**
  - `lw init <project_name> [--backend unified|dual_layer]`：初始化逻辑项目工作区，指定实验分组（默认 `dual_layer`）。
  - `lw migrate --to <unified|dual_layer>`：在同底层与双层架构之间无损转换当前项目存储格式。
  - `lw status`：查看当前激活的底层架构版本、节点统计、待审阅补全项及累计埋点摘要。
- **A/B 评测与指标导出：**
  - `lw eval --dataset <benchmark_dir|builtin> --backends unified,dual_layer [--profile <name>] [--output report.md]`：自动运行双版本对照评测并生成对比报告。
  - `lw metrics [--format table|json]`：聚合展示当前项目的 A/B 实验四维量化指标。
- **LLM 配置管理：**
  - `lw llm list` / `lw llm add <name> ...` / `lw llm use <name> [--stage ...]` / `lw llm test [name]`。
- **核心流水线操作：**
  - `lw parse <input.txt> [--auto-complete --max-rounds 2]`
  - `lw check [--json]`
  - `lw complete [--interactive]`
  - `lw export --root <prop_id> --format <outline|prose|yaml|json> [--ref-mode pronoun|anchor|expand] [--show-origin]`
- **服务启动：**
  - `lw ui [--port 8765] [--host 127.0.0.1]`：启动内置后端服务并自动打开 WebUI。

### 模块六：WebUI 可视化工作台交付规格
WebUI 采用**三栏式逻辑工作台布局**，并原生内置 **A/B 并排对照盲测模式**：

1. **顶部全局工具栏：**
   - 项目切换器、**底层架构模式切换器（`Unified 同底层` / `Dual-Layer 双层`）**、**“A/B 并排对照模式”开关**；
   - **“输入文本拆解”弹窗按钮**、**“运行诊断 & 一键补全”按钮**（带漏洞计数徽章）、以及**“LLM 配置中心”抽屉入口**。
2. **标准工作台模式（单架构深度编辑）：**
   - **左侧面板：** 概念/命题浏览器（自适应单列表过滤或概念/命题双标签），支持合并同义概念与编辑别名；
   - **中间主画布：** 网状图谱（Graph View）与树状投影（Tree View）一键切换，支持节点拖拽连边、右键物化公理及内联审批 LLM 补全项（打勾采纳 / 叉掉拒绝，实时计入埋点）；
   - **右侧面板：** 实时线性文本预览（自然段落 / Markdown 大纲），支持文本与图谱节点**双向悬停高亮联动**。
3. **A/B 并排对照盲测模式（Side-by-Side Comparison View）：**
   - 输入同一段文本后，左右分屏同时渲染 `Unified`（A 组）与 `Dual-Layer`（B 组）生成的图谱拓扑、Token/耗时徽标及最终自然段落；
   - 支持开启**匿名盲测开关**（隐藏底层架构标签），用户点击底部**“左侧更优 / 右侧更优 / 平局”**后自动写入偏好埋点，用于后续决策统计。
4. **LLM 配置中心抽屉（WebUI Settings Modal）：**
   - 表单化增删改查 LLM Profiles（预设 OpenAI、DeepSeek、Qwen、Ollama 本地端点、自定义 OpenAI 兼容 URL）；
   - 提供拆解/补全/润色三阶段模型下拉分配器与实时“测试连接”反馈灯。

---

## 4. 后续优化与架构收敛决策矩阵（Post-Experiment Convergence Plan）

实验期积累足够基准评测与真实使用埋点后，依据以下决策矩阵收敛为最终生产主架构：

1. **决策场景一（`Dual-Layer` 在抽取准确率与指代消解上显著领先 >10%，但人工交互步数偏多）：**
   - 确立 `Dual-Layer` 为核心主架构，重点优化前端交互（将跨层“物化/名物化”自动化或简化为单步快捷操作）。
2. **决策场景二（`Unified` 在 Token 成本、开发简洁度与操作步数上显著领先，仅在弱模型下偶发范畴错误）：**
   - 确立 `Unified` 为核心主架构，重点强化运行时类型校验器的自动修复提示词（Auto-Repair Prompt），补齐类型安全短板。
3. **决策场景三（混合收敛架构 — 长期演进目标）：**
   - 利用已实现的双向无损互转器，将架构演进为**“前端交互与 LLM 抽取层采用 `Dual-Layer` 强约束（保障结构纯净与别名对齐） + 底层持久化与大规模图查询层落入 `Unified` 单表引擎（享受图遍历与零转换查询性能）”**。

---

## 5. 分阶段交付里程碑（Milestones）

- **M1（双存储内核 + 埋点总线 + CLI 基础版）：** 完成 `LogicGraphBackend` 抽象层、同底层与双层两套存储后端及无损互转器、`telemetry.jsonl` 埋点总线、自定义 LLM 配置网关、CLI 基础流水线及 `lw eval` 评测命令。
- **M2（WebUI 工作台与 A/B 盲测视图）：** 接入 FastAPI 后端，上线三栏式工作台、双视图画布、LLM 配置抽屉及 A/B 并排对照盲测视图。
- **M3（高阶 NLG 优化与首次架构收敛评审）：** 完善分句规划器复杂度预算与双向联动高亮，导出首轮完整 A/B 评测报告并按决策矩阵启动架构收敛优化。
