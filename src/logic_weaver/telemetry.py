"""Structured experiment telemetry bus (telemetry.jsonl) & 4D KPI aggregator."""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


class TelemetryBus:
    def __init__(self, log_path: str | Path, default_profile: str = "heuristic"):
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.default_profile = default_profile

    def new_run_id(self) -> str:
        return f"run_{uuid.uuid4().hex[:10]}"

    def emit(
        self,
        event_type: str,
        backend: str,
        stage: str = "core",
        run_id: Optional[str] = None,
        model_profile: Optional[str] = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        retry_count: int = 0,
        latency_ms: float = 0.0,
        accept_rate: Optional[float] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        record: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id or self.new_run_id(),
            "event_type": event_type,
            "backend": backend,
            "model_profile": model_profile or self.default_profile,
            "stage": stage,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "retry_count": retry_count,
            "latency_ms": round(latency_ms, 3),
            "accept_rate": accept_rate,
            "payload": payload or {},
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def read_all(self) -> List[Dict[str, Any]]:
        if not self.log_path.exists():
            return []
        events: List[Dict[str, Any]] = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return events


def aggregate_metrics(log_path: str | Path) -> Dict[str, Any]:
    bus = TelemetryBus(log_path)
    events = bus.read_all()
    by_backend: Dict[str, Dict[str, Any]] = {}

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for ev in events:
        grouped[ev.get("backend", "unknown")].append(ev)

    for backend, evs in grouped.items():
        extractions = [e for e in evs if e.get("event_type") == "extraction_completed"]
        completions = [e for e in evs if e.get("event_type") == "completion_round"]
        type_errors = [e for e in evs if e.get("event_type") == "type_error_intercepted"]
        hitl = [e for e in evs if e.get("event_type") == "hitl_review"]
        exports = [e for e in evs if e.get("event_type") == "projection_exported"]
        blind_votes = [e for e in evs if e.get("event_type") == "blind_vote"]

        first_pass_ok = sum(1 for e in extractions if e.get("retry_count", 0) == 0)
        first_pass_rate = round(first_pass_ok / len(extractions), 3) if extractions else 0.0

        tok_in_avg = round(sum(e.get("tokens_in", 0) for e in extractions) / max(1, len(extractions)), 1)
        tok_out_avg = round(sum(e.get("tokens_out", 0) for e in extractions) / max(1, len(extractions)), 1)
        lat_list = sorted(e.get("latency_ms", 0.0) for e in exports)
        p95_ms = lat_list[int(0.95 * (len(lat_list) - 1))] if lat_list else 0.0

        accepted = sum(1 for e in hitl if e.get("payload", {}).get("action") == "accept")
        accept_rate = round(accepted / len(hitl), 3) if hitl else None

        redundancy_vals = [e.get("payload", {}).get("redundancy_ratio", 0.0) for e in exports]
        avg_redundancy = round(sum(redundancy_vals) / len(redundancy_vals), 3) if redundancy_vals else 0.0

        wins = sum(1 for e in blind_votes if e.get("payload", {}).get("winner") == backend)

        by_backend[backend] = {
            "total_events": len(evs),
            "extraction": {
                "runs": len(extractions),
                "first_pass_rate": first_pass_rate,
                "type_errors_intercepted": len(type_errors),
                "alias_merge_hits": sum(e.get("payload", {}).get("alias_merge_hits", 0) for e in extractions),
            },
            "tokens_and_latency": {
                "avg_tokens_in": tok_in_avg,
                "avg_tokens_out": tok_out_avg,
                "completion_rounds": len(completions),
                "projection_p95_ms": round(p95_ms, 3),
            },
            "hitl": {
                "reviews": len(hitl),
                "accept_rate": accept_rate,
            },
            "readability": {
                "exports": len(exports),
                "avg_redundancy_ratio": avg_redundancy,
                "blind_test_wins": wins,
            },
        }

    return {"total_events": len(events), "by_backend": by_backend}
