"""Project workspace manager (.lw_project.json, graph.json, telemetry.jsonl, llm_profiles.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Optional

from logic_weaver.backends.base import LogicGraphBackend
from logic_weaver.backends.converter import convert_backend, create_backend
from logic_weaver.backends.dual_layer import DualLayerGraphBackend
from logic_weaver.backends.unified import UnifiedGraphBackend
from logic_weaver.llm_gateway import LLMConfigManager, LLMGateway
from logic_weaver.models import GraphSnapshot
from logic_weaver.telemetry import TelemetryBus


class ProjectWorkspace:
    def __init__(self, root_dir: str | Path = "."):
        self.root_dir = Path(root_dir).resolve()
        self.meta_path = self.root_dir / ".lw_project.json"
        self.graph_path = self.root_dir / "graph.json"
        self.telemetry_path = self.root_dir / "telemetry.jsonl"
        self.llm_config_path = self.root_dir / "llm_profiles.json"

    @property
    def exists(self) -> bool:
        return self.meta_path.exists()

    def init(self, name: str, backend: Literal["unified", "dual_layer"] = "dual_layer") -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.meta_path.write_text(
            json.dumps({"name": name, "backend": backend}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        b = create_backend(backend)
        b.save(self.graph_path)
        LLMConfigManager(self.llm_config_path)
        TelemetryBus(self.telemetry_path)

    def get_meta(self) -> dict:
        if not self.meta_path.exists():
            return {"name": self.root_dir.name, "backend": "dual_layer"}
        return json.loads(self.meta_path.read_text(encoding="utf-8"))

    def set_backend_type(self, backend: Literal["unified", "dual_layer"]) -> None:
        meta = self.get_meta()
        meta["backend"] = backend
        self.meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    def telemetry(self) -> TelemetryBus:
        return TelemetryBus(self.telemetry_path)

    def llm_config(self) -> LLMConfigManager:
        return LLMConfigManager(self.llm_config_path)

    def gateway(self) -> LLMGateway:
        return LLMGateway(self.llm_config(), telemetry=self.telemetry())

    def load_backend(self) -> LogicGraphBackend:
        meta = self.get_meta()
        btype = meta.get("backend", "dual_layer")
        tbus = self.telemetry()
        hook = lambda ev, p: tbus.emit(ev, backend=btype, stage="backend", payload=p)
        if not self.graph_path.exists():
            b = create_backend(btype)  # type: ignore[arg-type]
            b.set_telemetry_hook(hook)
            return b
        snap = GraphSnapshot.parse_obj(json.loads(self.graph_path.read_text(encoding="utf-8")))
        if btype == "unified":
            return UnifiedGraphBackend.from_snapshot(snap, telemetry_hook=hook)
        return DualLayerGraphBackend.from_snapshot(snap, telemetry_hook=hook)

    def save_backend(self, backend: LogicGraphBackend) -> None:
        backend.save(self.graph_path)
        self.set_backend_type(backend.backend_name)  # type: ignore[arg-type]

    def migrate(self, target: Literal["unified", "dual_layer"]) -> LogicGraphBackend:
        current = self.load_backend()
        converted = convert_backend(current, target)
        self.save_backend(converted)
        return converted
