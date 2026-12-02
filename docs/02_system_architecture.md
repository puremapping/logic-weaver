# 系统架构设计文档（System Architecture Design v3）

## 1. 总体架构拓扑（单一变量 A/B 实验架构）

为确保 A/B 测试结论真实反映底层数据模型的差异，系统采用**存储抽象接口（`LogicGraphBackend`）**严守单一变量原则：上层 LLM 网关、确定性校验规则集、树投影器与分句规划器完全共用同一套代码，仅替换底层存储与 Schema 适配实现，并接入统一**可观测性埋点总线（Telemetry Bus）**。

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                          交互与接入层 (Access Layer)                     │
│  CLI (含 lw eval 自动化评测)        │  WebUI (含 A/B 并排对照与盲测打标)  │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ 统一本地内核 / REST & SSE API
┌────────────────────────────────────▼────────────────────────────────────┐
│                    核心引擎层 (Core Logic Engine)                        │
│  ┌──────────────────────────────┐  ┌─────────────────────────────────┐  │
│  │  LLM 拆解与补全闭环控制器     │  │  确定性校验与诊断器 (Validator)  │  │
│  │  • Text -> Unified Patch     │◄─┤  • 类型矩阵 / 悬空引用检测       │  │
│  │  • Diagnostics -> Gap Patch  │  │  • 环路检测 / 无前提推论扫描     │  │
│  └──────────────┬───────────────┘  └────────────────┬────────────────┘  │
│                 │ 增量应用 Patch                     │                   │
│  ┌──────────────▼───────────────────────────────────▼────────────────┐  │
│  │          可插拔存储抽象接口 (LogicGraphBackend Interface)          │  │
│  ├─────────────────────────────────┬─────────────────────────────────┤  │
│  │   [实验组 A：同底层统一图]        │   [实验组 B：双层分离图]        │  │
│  │   UnifiedGraphBackend           │   DualLayerGraphBackend         │  │
│  │   • 单一 nodes + edges 表       │   • ConceptGraph (TBox)         │  │
│  │   • kind: term|prop|combinator  │   • PropositionGraph (ABox)     │  │
│  │   • 运行时类型约束矩阵防错       │   • 显式 Bridge (reify/PropRef) │  │
│  └─────────────────────────────────┴─────────────────────────────────┘  │
│                                     │ 统一视图适配输出                  │
│  ┌──────────────────────────────────▼────────────────────────────────┐  │
│  │            视图投影与线性导出管线 (Projection & NLG Pipeline)      │  │
│  │  图 -> 树投影器 (指代折叠/环截断) -> 分句规划器 -> Markdown/段落    │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└──────────────┬───────────────────────────────────────┬──────────────────┘
               │ 指标与事件流                           │ 标准适配器接口
┌──────────────▼──────────────────┐  ┌─────────────────▼──────────────────┐
│  可观测性与实验埋点总线          │  │  自定义 LLM 配置与网关层            │
│  • telemetry.jsonl 结构化日志    │  │  OpenAI-Compat / Anthropic /       │
│  • Token/重试/采纳率/耗时指标    │  │  Ollama / 分阶段模型路由            │
└─────────────────────────────────┘  └────────────────────────────────────┘
```

## 2. 对称逻辑词表（跨版本严格对齐）

- **统一逻辑关系词表（`RelationType`）：** `therefore`（推理支撑）、`implies`（条件蕴涵）、`iff`（充要等价）、`unless`（例外阻断）、`restricts`（限定/收紧）、`subsumes`（上下位包含）、`equivalent`（等价同指）、`and`、`or`、`not`。
- **认识论角色词表（`RoleType`）：** `axiom`、`premise`、`implicit_premise`、`assumption`、`lemma`、`conclusion`、`combinator`、`entity`、`event`。
- **节点溯源标记（`Origin`）：** `extracted`（原文提取）、`reified`（跨层物化生成）、`llm_inferred`（LLM 补全，默认 `pending_review`）、`user_edited`（人工修订）。

---

## 3. 两种底层存储架构详细设计

### 3.1 实验组 A：同底层架构（`UnifiedGraphBackend`）
- **数据结构：** 仅维护一张 `nodes: dict[str, UnifiedNode]` 表和一张 `edges: list[UnifiedEdge]` 表。
- **核心机制：**
  - **零转换跨层引用：** `subject_id` 可直接指向任意 `term` 或 `proposition`；概念边（`subsumes`）与推理边（`therefore`）共存于同一邻接表。
  - **运行时类型矩阵校验（Type Guard）：** 写入边时校验 `(src.kind, relation, tgt.kind)` 合法性（如拦截 `term --therefore--> term` 或 `proposition --subsumes--> proposition`），并将拦截记录上报至埋点总线以统计范畴错误率。

### 3.2 实验组 B：不同底层架构（`DualLayerGraphBackend`）
- **数据结构：** 物理隔离为 `ConceptGraph`（TBox 概念术语网）与 `PropositionGraph`（ABox 命题推理网）两套存储结构，通过 `CrossLayerBridge` 协同。
- **核心机制：**
  - **结构期类型隔离：** 概念关系表只允许 `subsumes` / `restricts` / `equivalent`，命题边表只允许推理与条件算子；独立维护概念别名倒排索引与动态主称呼。
  - **显式跨层桥接（Bridge）：** 提供 `reify_concept_relation()` 将概念层的上下位/限定关系物化为推理层 `axiom` 命题；名物化引用通过显式 `{"type": "prop", "id": "..."}` 包装实现。

### 3.3 无损双向互转与混合收敛路径钩子
系统提供无损双向转换器（`Unified <-> DualLayer`），支持实验期横向对比，并在未来收敛时支撑“**抽取与交互用 Dual-Layer 防错 + 落库与图查询用 Unified 单表引擎**”的混合演进架构。

---

## 4. 可观测性与实验埋点设计（Telemetry Architecture）

为量化评估 A/B 两组架构在真实使用中的表现，全链路埋点总线在以下四个关键切面自动写入 `telemetry.jsonl`：
1. **抽取切面（Extraction Telemetry）：** 记录首轮 JSON 解析成功率、Schema 校验失败重试次数、范畴类型错误拦截数、输入/输出 Token 数。
2. **对齐与补全切面（Alignment & Completion Telemetry）：** 记录同义概念合并命中数、补全收敛轮次、LLM 生成补丁条数。
3. **人机交互切面（HITL Action Telemetry）：** 记录用户对补全项的采纳（Accept）/修改（Edit）/驳回（Reject）比例、手动重连边次数、跨层操作步数及 WebUI 盲测偏好投票。
4. **投影与性能切面（Projection & NLG Telemetry）：** 记录校验与树投影 P95 耗时（ms）、共享节点代词/别名替换命中数、导出文本冗余度指标。
