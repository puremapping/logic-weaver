"""Shared core pipeline controller (single-variable across Group A & B)."""

from __future__ import annotations

import time
from typing import Any, Dict, Literal, Optional

from logic_weaver.backends.base import LogicGraphBackend
from logic_weaver.backends.converter import create_backend
from logic_weaver.llm_gateway import LLMGateway
from logic_weaver.models import OriginType, ReviewStatus
from logic_weaver.planner import export_linear
from logic_weaver.telemetry import TelemetryBus
from logic_weaver.validator import validate_backend


def parse_and_apply(
    backend: LogicGraphBackend,
    text: str,
    gateway: LLMGateway,
    telemetry: Optional[TelemetryBus] = None,
    auto_complete: bool = False,
    max_rounds: int = 2,
) -> Dict[str, Any]:
    run_id = telemetry.new_run_id() if telemetry else None
    patch, llm_meta = gateway.extract_patch(text, backend.backend_name, run_id=run_id)
    apply_res = backend.apply_patch(patch, default_origin=OriginType.EXTRACTED)

    if telemetry:
        telemetry.emit(
            event_type="extraction_completed",
            backend=backend.backend_name,
            stage="extractor",
            run_id=run_id,
            model_profile=llm_meta["profile"],
            tokens_in=llm_meta["tokens_in"],
            tokens_out=llm_meta["tokens_out"],
            retry_count=llm_meta["retry_count"],
            latency_ms=llm_meta["latency_ms"],
            payload={
                "alias_merge_hits": backend.alias_merge_hits,
                "type_errors_intercepted": apply_res["type_errors_intercepted"],
                "added_concepts": apply_res["added_concepts"],
                "added_propositions": apply_res["added_propositions"],
                "added_edges": apply_res["added_edges"],
            },
        )

    completion_rounds = 0
    if auto_complete:
        for _ in range(max_rounds):
            report = validate_backend(backend)
            actionable = [d for d in report.diagnostics if d.code.value == "NO_PREMISE_CONCLUSION"]
            if not actionable:
                break
            comp_patch, comp_meta = gateway.complete_gaps(actionable, backend.backend_name, run_id=run_id)
            if not comp_patch.propositions and not comp_patch.edges:
                break
            backend.apply_patch(comp_patch, default_origin=OriginType.LLM_INFERRED)
            completion_rounds += 1
            if telemetry:
                telemetry.emit(
                    event_type="completion_round",
                    backend=backend.backend_name,
                    stage="completer",
                    run_id=run_id,
                    model_profile=comp_meta["profile"],
                    tokens_in=comp_meta["tokens_in"],
                    tokens_out=comp_meta["tokens_out"],
                    latency_ms=comp_meta["latency_ms"],
                    payload={"round": completion_rounds, "added_props": len(comp_patch.propositions)},
                )

    final_report = validate_backend(backend)
    return {
        "run_id": run_id,
        "apply": apply_res,
        "completion_rounds": completion_rounds,
        "validation": final_report.dict(),
    }


def review_proposition(
    backend: LogicGraphBackend,
    prop_id: str,
    action: Literal["accept", "edit", "reject"],
    new_text: Optional[str] = None,
    telemetry: Optional[TelemetryBus] = None,
) -> Dict[str, Any]:
    if action == "accept":
        updated = backend.update_proposition(prop_id, review_status=ReviewStatus.APPROVED)
    elif action == "edit":
        updated = backend.update_proposition(
            prop_id,
            text=new_text,
            origin=OriginType.USER_EDITED,
            review_status=ReviewStatus.APPROVED,
        )
    elif action == "reject":
        updated = backend.update_proposition(prop_id, review_status=ReviewStatus.REJECTED)
    else:
        raise ValueError(f"Unsupported review action: {action}")

    if telemetry:
        telemetry.emit(
            event_type="hitl_review",
            backend=backend.backend_name,
            stage="hitl",
            payload={"prop_id": prop_id, "action": action},
        )
    return updated.dict()


def run_ab_comparison(
    text: str,
    gateway: LLMGateway,
    telemetry: Optional[TelemetryBus] = None,
    auto_complete: bool = True,
) -> Dict[str, Any]:
    """Run Group A (unified) and Group B (dual_layer) side-by-side on the exact same input."""
    results: Dict[str, Any] = {}
    for btype in ("unified", "dual_layer"):
        t0 = time.perf_counter()
        backend = create_backend(btype)  # type: ignore[arg-type]
        if telemetry:
            backend.set_telemetry_hook(
                lambda ev, p, b=btype: telemetry.emit(ev, backend=b, stage="backend", payload=p)
            )
        parse_res = parse_and_apply(backend, text, gateway, telemetry=telemetry, auto_complete=auto_complete)
        exp = export_linear(backend, fmt="prose", ref_mode="pronoun", show_origin=True)
        total_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        if telemetry:
            telemetry.emit(
                event_type="projection_exported",
                backend=btype,
                stage="exporter",
                latency_ms=total_ms,
                payload=exp.metrics,
            )
        results[btype] = {
            "backend": btype,
            "snapshot": backend.to_snapshot().dict(),
            "parse": parse_res,
            "export": exp.dict(),
            "total_ms": total_ms,
        }
    return results
