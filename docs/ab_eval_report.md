# LogicWeaver v3 真实模型 A/B 基准对照评测报告

- **评测模型：** `gemini-3.1-flash-lite`（OpenAI 兼容接口）
- **评测范围：** 4 组内置标准基准语料 + 4 组跨类型/跨长度扩展语料（`benchmarks/diverse_corpus/`），共 8 组语料 × 双底层（16 轮完整闭环）

## 1. 四维量化指标总览

| 后端架构 | 抽取次数 | 首轮一次通过率 | 范畴拦截数 | 平均 Input / Output Tokens | 补全轮次 | P95 耗时 (ms) | 导出冗余率 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `unified`（实验组 A） | 8 | 0.50 | 0 | 224.9 / 545.5 | 2 | 33508.367 | 0.0 |
| `dual_layer`（实验组 B） | 8 | 0.75 | 0 | 222.1 / 544.5 | 2 | 31895.816 | 0.0 |

## 2. 分用例结构对照

| 用例 ID | 类型 | `unified` 结果 | `dual_layer` 结果 |
| :--- | :--- | :--- | :--- |
| `bench_01_single_chain` | 单主线深度论证 | 3 概念 / 3 命题 / 3 边 · `valid: true` · 26785.0 ms | 3 概念 / 3 命题 / 3 边 · `valid: true` · 4965.8 ms |
| `bench_02_external_exception` | 多主体外部条件阻断 | 4 概念 / 4 命题 / 1 边 · `valid: true` · 33508.4 ms | 4 概念 / 4 命题 / 1 边 · `valid: true` · 92558.2 ms |
| `bench_03_synonym_recurrence` | 高频同义概念跨段复现 | 4 概念 / 3 命题 / 3 边 · `valid: true` · 1839.4 ms | 4 概念 / 3 命题 / 3 边 · `valid: true` · 26261.8 ms |
| `bench_04_cycle_and_gap` | 循环论证与缺前提陷阱 | 3 概念 / 3 命题 / 1 边 · `valid: false` · 32019.5 ms | 3 概念 / 3 命题 / 1 边 · `valid: false` · 2592.6 ms |
| `01_short_incident` | 短文本 · 故障因果与熔断例外 | 3 概念 / 4 命题 / 1 边 · `valid: true` · 2740.5 ms | 3 概念 / 3 命题 / 2 边 · `valid: true` · 31895.8 ms |
| `02_medium_legal_policy` | 中等 · 法务退款条款与双重例外 | 6 概念 / 4 命题 / 2 边 · `valid: true` · 35770.2 ms | 6 概念 / 5 命题 / 3 边 · `valid: true` · 2497.2 ms |
| `03_medium_arch_tradeoff` | 中等 · 分布式缓存架构权衡 | 7 概念 / 4 命题 / 1 边 · `valid: false` · 2224.7 ms | 7 概念 / 6 命题 / 2 边 · `valid: true` · 2553.5 ms |
| `04_long_policy_analysis` | 长文本 · 微电网多条件政策分析 | 7 概念 / 6 命题 / 4 边 · `valid: true` · 1999.9 ms | 7 概念 / 6 命题 / 4 边 · `valid: true` · 1930.1 ms |

## 3. 核心观察

1. **Token 成本几乎持平：** 两组平均输入/输出 Token 基本一致（~222–225 in / ~545 out），验证单一变量隔离下双层结构未增加上下文开销。
2. **首轮通过率与补全：** 8 组全量测试下 `dual_layer` 首轮一次通过率达 `0.75`（`unified` 为 `0.50`），且在 `03_medium_arch_tradeoff` 中完成前提闭合（`valid: true`）。
3. **长文本表现稳定：** 在 300+ 字微电网长文本上，两组均稳定抽取 7 概念 / 6 命题 / 4 边并通过静态校验（耗时约 2 秒）。
