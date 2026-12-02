# LogicWeaver 文档打包说明（A/B 实验与可观测性驱动版 v3）

本压缩包包含 LogicWeaver 逻辑建模、校验与线性导出引擎的最新全套设计交付物，围绕**“同底层（Unified）vs 双层分离（Dual-Layer）受控 A/B 实验与后续架构收敛”**重构：

1. `01_context_summary.md`：上下文演进摘要（包含问题定义、对称逻辑词表、双底层路线及实验可观测性原则）。
2. `02_system_architecture.md`：系统架构设计文档（包含单一变量存储抽象架构、实验组 A/B Schema 设计、无损互转及全链路埋点总线设计）。
3. `03_prd.md`：产品需求文档 v3（包含 A/B 实验对照 KPI 矩阵、自动化评测 `lw eval` 与埋点规范、自定义 LLM 配置接口、CLI 规范、WebUI 并排盲测工作台及后续收敛决策矩阵）。
