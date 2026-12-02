"""Deterministic static logic validator (< 50ms target)."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Dict, List, Set

from logic_weaver.backends.base import LogicGraphBackend
from logic_weaver.models import (
    DiagnosticCode,
    DiagnosticItem,
    RelationType,
    ReviewStatus,
    RoleType,
    ValidationReport,
)

INFERENCE_RELATIONS = {
    RelationType.THEREFORE,
    RelationType.IMPLIES,
    RelationType.IFF,
    RelationType.UNLESS,
    RelationType.AND,
    RelationType.OR,
    RelationType.NOT,
}


def validate_backend(backend: LogicGraphBackend) -> ValidationReport:
    t0 = time.perf_counter()
    concepts = {c.id: c for c in backend.list_concepts()}
    props = {p.id: p for p in backend.list_propositions()}
    edges = backend.list_edges()
    all_node_ids = set(concepts.keys()) | set(props.keys())

    diagnostics: List[DiagnosticItem] = []

    incoming_inf: Dict[str, List[str]] = defaultdict(list)
    outgoing_all: Dict[str, List[str]] = defaultdict(list)
    incoming_all: Dict[str, List[str]] = defaultdict(list)
    referenced_subjects: Set[str] = set()

    # 1. Dangling references on proposition subjects
    for p in props.values():
        if p.subject_id:
            referenced_subjects.add(p.subject_id)
            if p.subject_id not in all_node_ids:
                diagnostics.append(
                    DiagnosticItem(
                        code=DiagnosticCode.DANGLING_REFERENCE,
                        severity="error",
                        node_id=p.id,
                        message=f"Proposition '{p.id}' references missing subject_id '{p.subject_id}'.",
                    )
                )
        if p.review_status == ReviewStatus.PENDING_REVIEW:
            diagnostics.append(
                DiagnosticItem(
                    code=DiagnosticCode.PENDING_REVIEW,
                    severity="info",
                    node_id=p.id,
                    message=f"Proposition '{p.id}' ({p.origin.value}) is pending human review.",
                )
            )

    # 2. Edge dangling references & adjacency build
    adj: Dict[str, List[str]] = defaultdict(list)
    for e in edges:
        if e.src not in all_node_ids or e.tgt not in all_node_ids:
            diagnostics.append(
                DiagnosticItem(
                    code=DiagnosticCode.DANGLING_REFERENCE,
                    severity="error",
                    edge_id=e.id,
                    message=f"Edge '{e.id}' has dangling endpoint ({e.src} -> {e.tgt}).",
                )
            )
            continue
        outgoing_all[e.src].append(e.tgt)
        incoming_all[e.tgt].append(e.src)
        if e.relation in INFERENCE_RELATIONS:
            incoming_inf[e.tgt].append(e.src)
            adj[e.src].append(e.tgt)

    # 3. No-premise conclusions / lemmas
    for p in props.values():
        if p.role in (RoleType.CONCLUSION, RoleType.LEMMA) and not incoming_inf.get(p.id):
            diagnostics.append(
                DiagnosticItem(
                    code=DiagnosticCode.NO_PREMISE_CONCLUSION,
                    severity="warning",
                    node_id=p.id,
                    message=f"{p.role.value.capitalize()} '{p.id}' has no supporting premise edge.",
                )
            )

    # 4. Cycle detection (DFS 3-color)
    color: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    reported_cycles: Set[str] = set()

    def dfs(u: str) -> None:
        color[u] = 1
        for v in adj.get(u, []):
            state = color.get(v, 0)
            if state == 1 and v not in reported_cycles:
                reported_cycles.add(v)
                diagnostics.append(
                    DiagnosticItem(
                        code=DiagnosticCode.CYCLE_DETECTED,
                        severity="error",
                        node_id=v,
                        message=f"Circular reasoning cycle detected involving '{v}'.",
                    )
                )
            elif state == 0:
                dfs(v)
        color[u] = 2

    for pid in props:
        if color.get(pid, 0) == 0:
            dfs(pid)

    # 5. Isolated nodes
    for cid in concepts:
        if not outgoing_all.get(cid) and not incoming_all.get(cid) and cid not in referenced_subjects:
            diagnostics.append(
                DiagnosticItem(
                    code=DiagnosticCode.ISOLATED_NODE,
                    severity="info",
                    node_id=cid,
                    message=f"Concept '{cid}' is isolated (no edges or subject references).",
                )
            )
    for pid in props:
        if not outgoing_all.get(pid) and not incoming_all.get(pid) and pid not in referenced_subjects:
            diagnostics.append(
                DiagnosticItem(
                    code=DiagnosticCode.ISOLATED_NODE,
                    severity="warning",
                    node_id=pid,
                    message=f"Proposition '{pid}' is isolated (not connected to reasoning graph).",
                )
            )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    has_blocking = any(d.severity in ("error", "warning") and d.code != DiagnosticCode.ISOLATED_NODE for d in diagnostics)
    counts: Dict[str, int] = defaultdict(int)
    for d in diagnostics:
        counts[d.code.value] += 1

    return ValidationReport(
        valid=not has_blocking,
        latency_ms=latency_ms,
        diagnostics=diagnostics,
        counts=dict(counts),
    )
