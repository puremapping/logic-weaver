"""Lossless bidirectional converter between UnifiedGraphBackend and DualLayerGraphBackend."""

from __future__ import annotations

from typing import Literal, Union

from logic_weaver.backends.base import LogicGraphBackend
from logic_weaver.backends.dual_layer import DualLayerGraphBackend
from logic_weaver.backends.unified import UnifiedGraphBackend


def create_backend(backend_type: Literal["unified", "dual_layer"] = "dual_layer") -> LogicGraphBackend:
    if backend_type == "unified":
        return UnifiedGraphBackend()
    if backend_type == "dual_layer":
        return DualLayerGraphBackend()
    raise ValueError(f"Unsupported backend type: {backend_type}")


def unified_to_dual(unified: UnifiedGraphBackend) -> DualLayerGraphBackend:
    snap = unified.to_snapshot()
    return DualLayerGraphBackend.from_snapshot(snap, telemetry_hook=unified._telemetry_hook)


def dual_to_unified(dual: DualLayerGraphBackend) -> UnifiedGraphBackend:
    snap = dual.to_snapshot()
    return UnifiedGraphBackend.from_snapshot(snap, telemetry_hook=dual._telemetry_hook)


def convert_backend(
    backend: LogicGraphBackend,
    target: Literal["unified", "dual_layer"],
) -> Union[UnifiedGraphBackend, DualLayerGraphBackend]:
    if target == "unified":
        if isinstance(backend, UnifiedGraphBackend):
            return UnifiedGraphBackend.from_snapshot(backend.to_snapshot(), telemetry_hook=backend._telemetry_hook)
        return dual_to_unified(backend)  # type: ignore[arg-type]
    if target == "dual_layer":
        if isinstance(backend, DualLayerGraphBackend):
            return DualLayerGraphBackend.from_snapshot(backend.to_snapshot(), telemetry_hook=backend._telemetry_hook)
        return unified_to_dual(backend)  # type: ignore[arg-type]
    raise ValueError(f"Unsupported target backend: {target}")
