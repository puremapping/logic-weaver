"""FastAPI backend for LogicWeaver 3-pane WebUI & A/B Blind Test Workbench."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from logic_weaver.llm_gateway import LLMProfile
from logic_weaver.models import OriginType, RelationType
from logic_weaver.pipeline import parse_and_apply, review_proposition, run_ab_comparison
from logic_weaver.planner import export_linear
from logic_weaver.project import ProjectWorkspace
from logic_weaver.projector import project_tree
from logic_weaver.telemetry import aggregate_metrics
from logic_weaver.validator import validate_backend

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ParseRequest(BaseModel):
    text: str
    auto_complete: bool = True
    max_rounds: int = 2


class SwitchBackendRequest(BaseModel):
    backend: Literal["unified", "dual_layer"]


class ReviewRequest(BaseModel):
    prop_id: str
    action: Literal["accept", "edit", "reject"]
    new_text: Optional[str] = None


class AddEdgeRequest(BaseModel):
    src: str
    relation: RelationType
    tgt: str


class MergeConceptsRequest(BaseModel):
    keep_id: str
    drop_id: str


class ABCompareRequest(BaseModel):
    text: str
    auto_complete: bool = True


class ABVoteRequest(BaseModel):
    winner: Literal["unified", "dual_layer", "tie"]
    blind_mode: bool = True


class RouteStageRequest(BaseModel):
    stage: Literal["default", "extractor", "completer", "realizer"]
    profile_name: str


def create_app(project_dir: str | Path = ".") -> FastAPI:
    app = FastAPI(title="LogicWeaver Workbench API", version="0.3.0")
    ws = ProjectWorkspace(project_dir)
    if not ws.exists:
        ws.init("logic-weaver-workspace", backend="dual_layer")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html_file = STATIC_DIR / "index.html"
        return HTMLResponse(content=html_file.read_text(encoding="utf-8"))

    @app.get("/api/status")
    def get_status() -> Dict[str, Any]:
        b = ws.load_backend()
        rep = validate_backend(b)
        return {
            "meta": ws.get_meta(),
            "backend": b.backend_name,
            "snapshot": b.to_snapshot().dict(),
            "validation": rep.dict(),
        }

    @app.post("/api/backend/switch")
    def switch_backend(req: SwitchBackendRequest) -> Dict[str, Any]:
        b = ws.migrate(req.backend)
        return {"backend": b.backend_name, "snapshot": b.to_snapshot().dict()}

    @app.post("/api/parse")
    def api_parse(req: ParseRequest) -> Dict[str, Any]:
        b = ws.load_backend()
        res = parse_and_apply(
            b, req.text, ws.gateway(), telemetry=ws.telemetry(),
            auto_complete=req.auto_complete, max_rounds=req.max_rounds,
        )
        ws.save_backend(b)
        return {"snapshot": b.to_snapshot().dict(), **res}

    @app.post("/api/check")
    def api_check() -> Dict[str, Any]:
        b = ws.load_backend()
        return validate_backend(b).dict()

    @app.post("/api/complete")
    def api_complete() -> Dict[str, Any]:
        b = ws.load_backend()
        rep = validate_backend(b)
        actionable = [d for d in rep.diagnostics if d.code.value == "NO_PREMISE_CONCLUSION"]
        if actionable:
            patch, _ = ws.gateway().complete_gaps(actionable, b.backend_name)
            b.apply_patch(patch, default_origin=OriginType.LLM_INFERRED)
            ws.save_backend(b)
        return {"snapshot": b.to_snapshot().dict(), "validation": validate_backend(b).dict()}

    @app.post("/api/review")
    def api_review(req: ReviewRequest) -> Dict[str, Any]:
        b = ws.load_backend()
        try:
            updated = review_proposition(b, req.prop_id, req.action, new_text=req.new_text, telemetry=ws.telemetry())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        ws.save_backend(b)
        return {"updated": updated, "snapshot": b.to_snapshot().dict()}

    @app.post("/api/edges")
    def api_add_edge(req: AddEdgeRequest) -> Dict[str, Any]:
        b = ws.load_backend()
        try:
            edge = b.add_edge(req.src, req.relation, req.tgt, origin=OriginType.USER_EDITED)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        ws.save_backend(b)
        return {"edge": edge.dict(), "snapshot": b.to_snapshot().dict()}

    @app.post("/api/reify/{edge_id}")
    def api_reify(edge_id: str) -> Dict[str, Any]:
        b = ws.load_backend()
        try:
            prop = b.reify_concept_relation(edge_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        ws.save_backend(b)
        return {"proposition": prop.dict(), "snapshot": b.to_snapshot().dict()}

    @app.post("/api/concepts/merge")
    def api_merge_concepts(req: MergeConceptsRequest) -> Dict[str, Any]:
        b = ws.load_backend()
        merged = b.merge_concepts(req.keep_id, req.drop_id)
        ws.save_backend(b)
        return {"merged": merged.dict(), "snapshot": b.to_snapshot().dict()}

    @app.get("/api/export")
    def api_export(
        fmt: Literal["outline", "prose", "yaml", "json"] = "prose",
        direction: Literal["backward", "forward"] = "backward",
        ref_mode: Literal["pronoun", "anchor", "expand"] = "pronoun",
        show_origin: bool = False,
    ) -> Dict[str, Any]:
        b = ws.load_backend()
        res = export_linear(b, fmt=fmt, direction=direction, ref_mode=ref_mode, show_origin=show_origin)
        tree = project_tree(b, direction=direction, ref_mode=ref_mode)
        return {"export": res.dict(), "tree": tree.dict()}

    @app.post("/api/ab/compare")
    def api_ab_compare(req: ABCompareRequest) -> Dict[str, Any]:
        return run_ab_comparison(req.text, ws.gateway(), telemetry=ws.telemetry(), auto_complete=req.auto_complete)

    @app.post("/api/ab/vote")
    def api_ab_vote(req: ABVoteRequest) -> Dict[str, Any]:
        ws.telemetry().emit(
            event_type="blind_vote",
            backend=req.winner,
            stage="webui_blind",
            payload={"winner": req.winner, "blind_mode": req.blind_mode},
        )
        return {"ok": True, "metrics": aggregate_metrics(ws.telemetry_path)}

    @app.get("/api/metrics")
    def api_metrics() -> Dict[str, Any]:
        return aggregate_metrics(ws.telemetry_path)

    @app.get("/api/llm/profiles")
    def api_llm_profiles() -> Dict[str, Any]:
        return ws.llm_config().load().dict()

    @app.post("/api/llm/profiles")
    def api_add_llm_profile(profile: LLMProfile) -> Dict[str, Any]:
        return ws.llm_config().add_profile(profile).dict()

    @app.post("/api/llm/route")
    def api_route_llm(req: RouteStageRequest) -> Dict[str, Any]:
        return ws.llm_config().use_profile(req.profile_name, stage=req.stage).dict()

    @app.post("/api/llm/test")
    def api_test_llm(profile_name: Optional[str] = None) -> Dict[str, Any]:
        return ws.gateway().test_connection(profile_name)

    return app
