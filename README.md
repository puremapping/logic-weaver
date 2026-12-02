# LogicWeaver (v3)

自然语言逻辑建模、确定性校验与线性导出引擎，围绕**同底层（Unified）vs 双层分离（Dual-Layer）受控 A/B 实验与全链路可观测性**构建。

## 核心特性

- **单一变量 A/B 双底层存储（`LogicGraphBackend`）：**
  - `UnifiedGraphBackend`（实验组 A）：单一 `nodes + edges` 表，支持零转换跨层引用与运行时类型约束矩阵拦截。
  - `DualLayerGraphBackend`（实验组 B）：物理隔离的 `ConceptGraph`（TBox）与 `PropositionGraph`（ABox），通过 `CrossLayerBridge` 执行 `reify` 与 `PropRef` 桥接。
  - 支持 `unified <-> dual_layer` 无损双向互转。
- **对称逻辑词表与溯源：** 统一跨层关系词表（`therefore`、`implies`、`iff`、`unless`、`restricts`、`subsumes`、`equivalent`、`and`、`or`、`not`）、正交认识论角色及 `Origin` 溯源状态。
- **全链路埋点与基准评测：** 自动写入 `telemetry.jsonl`，内置 4 类标准基准语料与 `lw eval` 一键对照评测。
- **自定义 LLM 网关：** 支持 OpenAI-Compatible、Anthropic、Ollama 及内置离线启发式回退，支持分阶段模型路由与 Schema 自动修复重试。
- **CLI 与三栏式 WebUI：** 提供 `lw` 命令行工具及含 A/B 并排盲测模式的 WebUI 工作台。

## 快速开始

```bash
pip install -e .
lw init my_project --backend dual_layer
lw eval
lw ui --port 8765
```

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
