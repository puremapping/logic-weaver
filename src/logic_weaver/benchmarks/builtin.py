"""Built-in 4-category benchmark suite & lw eval runner (FR-EVAL-02 / FR-EVAL-03)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from logic_weaver.backends.converter import create_backend
from logic_weaver.llm_gateway import LLMGateway
from logic_weaver.pipeline import parse_and_apply
from logic_weaver.planner import export_linear
from logic_weaver.telemetry import TelemetryBus, aggregate_metrics

BUILTIN_BENCHMARKS: List[Dict[str, Any]] = [
    {
        "id": "bench_01_single_chain",
        "category": "单主线深度论证",
        "text": "自动化测试覆盖核心路径。代码变更在合并前经过回归验证。因此主干分支稳定性显著提升。",
        "expected_min_propositions": 3,
    },
    {
        "id": "bench_02_external_exception",
        "category": "多主体外部条件阻断",
        "text": "电网系统正常运行。因此城市供电保持稳定。除非发生极端雷暴导致主变电站跳闸。",
        "expected_min_propositions": 3,
    },
    {
        "id": "bench_03_synonym_recurrence",
        "category": "高频同义概念跨段复现",
        "text": "LogicWeaver引擎拆解自然语言论证。该引擎校验隐含前提。LogicWeaver引擎导出线性段落。",
        "expected_min_propositions": 3,
    },
    {
        "id": "bench_04_cycle_and_gap",
        "category": "循环论证与缺前提陷阱",
        "text": "系统具备高可用性，因此服务不会中断；服务不会中断，因此系统具备高可用性；因此SLA必然达标。",
        "expected_min_propositions": 3,
    },
]


def run_eval_suite(
    gateway: LLMGateway,
    telemetry_path: str | Path,
    backends: Optional[List[str]] = None,
    dataset_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    backends = backends or ["unified", "dual_layer"]
    telemetry = TelemetryBus(telemetry_path)
    cases = list(BUILTIN_BENCHMARKS)

    if dataset_dir:
        dpath = Path(dataset_dir)
        for txt_file in sorted(dpath.glob("*.txt")):
            cases.append({
                "id": txt_file.stem,
                "category": "custom",
                "text": txt_file.read_text(encoding="utf-8"),
                "expected_min_propositions": 1,
            })

    per_case: List[Dict[str, Any]] = []
    for case in cases:
        case_res: Dict[str, Any] = {"id": case["id"], "category": case["category"], "backends": {}}
        for btype in backends:
            t0 = time.perf_counter()
            backend = create_backend(btype)  # type: ignore[arg-type]
            parse_res = parse_and_apply(backend, case["text"], gateway, telemetry=telemetry, auto_complete=True)
            exp = export_linear(backend, fmt="prose")
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            telemetry.emit(
                event_type="projection_exported",
                backend=btype,
                stage="eval",
                latency_ms=elapsed,
                payload=exp.metrics,
            )
            case_res["backends"][btype] = {
                "concepts": len(backend.list_concepts()),
                "propositions": len(backend.list_propositions()),
                "edges": len(backend.list_edges()),
                "valid": parse_res["validation"]["valid"],
                "elapsed_ms": elapsed,
                "sentence_count": exp.metrics.get("sentence_count", 0),
            }
        per_case.append(case_res)

    summary = aggregate_metrics(telemetry_path)
    return {"cases": per_case, "summary": summary}


def format_eval_markdown(eval_res: Dict[str, Any]) -> str:
    lines = [
        "# LogicWeaver A/B 自动化对照评测报告",
        "",
        "## 1. 四维量化指标总览",
        "",
        "| 后端架构 | 抽取次数 | 一次通过率 | 范畴拦截数 | 平均耗时(ms) | 导出冗余率 |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for bname, stats in eval_res["summary"]["by_backend"].items():
        ext = stats["extraction"]
        tl = stats["tokens_and_latency"]
        rd = stats["readability"]
        lines.append(
            f"| `{bname}` | {ext['runs']} | {ext['first_pass_rate']} | {ext['type_errors_intercepted']} | {tl['projection_p95_ms']} | {rd['avg_redundancy_ratio']} |"
        )
    lines.extend(["", "## 2. 分用例结构对照", ""])
    for c in eval_res["cases"]:
        lines.append(f"- **{c['id']}** ({c['category']}): " + json.dumps(c["backends"], ensure_ascii=False))
    return "\n".join(lines)
