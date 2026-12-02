"""LogicWeaver CLI (lw / logic-weaver)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table

from logic_weaver.benchmarks.builtin import format_eval_markdown, run_eval_suite
from logic_weaver.llm_gateway import LLMProfile
from logic_weaver.models import OriginType, ReviewStatus
from logic_weaver.pipeline import parse_and_apply, review_proposition
from logic_weaver.planner import export_linear
from logic_weaver.project import ProjectWorkspace
from logic_weaver.telemetry import aggregate_metrics
from logic_weaver.validator import validate_backend

console = Console()


def _ws(project_dir: Optional[str] = None) -> ProjectWorkspace:
    return ProjectWorkspace(project_dir or ".")


@click.group()
@click.option("--project-dir", default=".", help="LogicWeaver project directory.")
@click.pass_context
def main(ctx: click.Context, project_dir: str) -> None:
    """LogicWeaver: Natural-language logic modeling, validation & linear export engine."""
    ctx.ensure_object(dict)
    ctx.obj["project_dir"] = project_dir


@main.command()
@click.argument("project_name")
@click.option("--backend", type=click.Choice(["unified", "dual_layer"]), default="dual_layer")
@click.pass_context
def init(ctx: click.Context, project_name: str, backend: str) -> None:
    """Initialize a LogicWeaver workspace."""
    base = Path(ctx.obj["project_dir"])
    target = base if base.name == project_name else (base / project_name if ctx.obj["project_dir"] == "." else base)
    ws = ProjectWorkspace(target)
    ws.init(project_name, backend=backend)  # type: ignore[arg-type]
    console.print(f"[green]Initialized LogicWeaver project '{project_name}'[/green] (backend={backend}) at {target}")


@main.command()
@click.option("--to", "target", type=click.Choice(["unified", "dual_layer"]), required=True)
@click.pass_context
def migrate(ctx: click.Context, target: str) -> None:
    """Losslessly convert project storage between unified and dual_layer."""
    ws = _ws(ctx.obj["project_dir"])
    b = ws.migrate(target)  # type: ignore[arg-type]
    console.print(f"[green]Migrated project to {b.backend_name}[/green] ({len(b.list_concepts())} concepts, {len(b.list_propositions())} propositions, {len(b.list_edges())} edges)")


@main.command()
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def status(ctx: click.Context, as_json: bool) -> None:
    """Show active backend, node counts, pending reviews, and telemetry summary."""
    ws = _ws(ctx.obj["project_dir"])
    meta = ws.get_meta()
    b = ws.load_backend()
    pending = [p.id for p in b.list_propositions() if p.review_status == ReviewStatus.PENDING_REVIEW]
    metrics = aggregate_metrics(ws.telemetry_path)
    data = {
        "project": meta.get("name"),
        "backend": b.backend_name,
        "concepts": len(b.list_concepts()),
        "propositions": len(b.list_propositions()),
        "edges": len(b.list_edges()),
        "pending_review_count": len(pending),
        "telemetry_events": metrics["total_events"],
    }
    if as_json:
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        console.print_json(data=data)


@main.command("eval")
@click.option("--dataset", default="builtin", help="builtin or path to directory of .txt files.")
@click.option("--backends", default="unified,dual_layer", help="Comma-separated backends.")
@click.option("--profile", default=None, help="LLM profile override.")
@click.option("--output", default=None, help="Output Markdown report path.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def eval_cmd(ctx: click.Context, dataset: str, backends: str, profile: Optional[str], output: Optional[str], as_json: bool) -> None:
    """Run automated A/B benchmark evaluation across backends."""
    ws = _ws(ctx.obj["project_dir"])
    if profile:
        ws.llm_config().use_profile(profile, stage="default")
    backend_list = [x.strip() for x in backends.split(",") if x.strip()]
    ds_dir = None if dataset == "builtin" else dataset
    res = run_eval_suite(ws.gateway(), ws.telemetry_path, backends=backend_list, dataset_dir=ds_dir)
    md = format_eval_markdown(res)
    if output:
        Path(output).write_text(md, encoding="utf-8")
    if as_json:
        click.echo(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        click.echo(md)


@main.command()
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
@click.pass_context
def metrics(ctx: click.Context, fmt: str) -> None:
    """Display aggregated 4D A/B experiment metrics."""
    ws = _ws(ctx.obj["project_dir"])
    data = aggregate_metrics(ws.telemetry_path)
    if fmt == "json":
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
        return
    table = Table(title="LogicWeaver 4D A/B Metrics")
    table.add_column("Backend")
    table.add_column("Runs")
    table.add_column("1st Pass")
    table.add_column("Type Intercepts")
    table.add_column("P95 (ms)")
    table.add_column("Accept Rate")
    table.add_column("Blind Wins")
    for bname, s in data["by_backend"].items():
        table.add_row(
            bname,
            str(s["extraction"]["runs"]),
            str(s["extraction"]["first_pass_rate"]),
            str(s["extraction"]["type_errors_intercepted"]),
            str(s["tokens_and_latency"]["projection_p95_ms"]),
            str(s["hitl"]["accept_rate"]),
            str(s["readability"]["blind_test_wins"]),
        )
    console.print(table)


@main.group()
def llm() -> None:
    """Manage custom LLM profiles and stage routing."""


@llm.command("list")
@click.pass_context
def llm_list(ctx: click.Context) -> None:
    cfg = _ws(ctx.obj["project_dir"]).llm_config().load()
    click.echo(cfg.json(indent=2, ensure_ascii=False))


@llm.command("add")
@click.argument("name")
@click.option("--provider", type=click.Choice(["openai_compat", "anthropic", "ollama", "heuristic"]), default="openai_compat")
@click.option("--base-url", default="https://api.openai.com/v1")
@click.option("--api-key", default="${OPENAI_API_KEY}")
@click.option("--model", "model_name", default="gpt-4o-mini")
@click.pass_context
def llm_add(ctx: click.Context, name: str, provider: str, base_url: str, api_key: str, model_name: str) -> None:
    mgr = _ws(ctx.obj["project_dir"]).llm_config()
    mgr.add_profile(LLMProfile(name=name, provider=provider, base_url=base_url, api_key=api_key, model_name=model_name))  # type: ignore[arg-type]
    console.print(f"[green]Saved LLM profile '{name}'[/green]")


@llm.command("use")
@click.argument("name")
@click.option("--stage", type=click.Choice(["default", "extractor", "completer", "realizer"]), default="default")
@click.pass_context
def llm_use(ctx: click.Context, name: str, stage: str) -> None:
    _ws(ctx.obj["project_dir"]).llm_config().use_profile(name, stage=stage)
    console.print(f"[green]Routed stage '{stage}' -> '{name}'[/green]")


@llm.command("test")
@click.argument("name", required=False)
@click.pass_context
def llm_test(ctx: click.Context, name: Optional[str]) -> None:
    res = _ws(ctx.obj["project_dir"]).gateway().test_connection(name)
    click.echo(json.dumps(res, indent=2, ensure_ascii=False))


@main.command()
@click.argument("input_file", type=click.Path(exists=True))
@click.option("--auto-complete", is_flag=True)
@click.option("--max-rounds", default=2, type=int)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def parse(ctx: click.Context, input_file: str, auto_complete: bool, max_rounds: int, as_json: bool) -> None:
    """Parse natural-language text into the active logic graph."""
    ws = _ws(ctx.obj["project_dir"])
    b = ws.load_backend()
    text = Path(input_file).read_text(encoding="utf-8")
    res = parse_and_apply(b, text, ws.gateway(), telemetry=ws.telemetry(), auto_complete=auto_complete, max_rounds=max_rounds)
    ws.save_backend(b)
    if as_json:
        click.echo(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        console.print(f"Parsed into [bold]{b.backend_name}[/bold]: +{res['apply']['added_concepts']} concepts, +{res['apply']['added_propositions']} propositions, +{res['apply']['added_edges']} edges (valid={res['validation']['valid']})")


@main.command()
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def check(ctx: click.Context, as_json: bool) -> None:
    """Run deterministic logic diagnostics."""
    ws = _ws(ctx.obj["project_dir"])
    report = validate_backend(ws.load_backend())
    if as_json:
        click.echo(report.json(indent=2, ensure_ascii=False))
    else:
        console.print(f"Valid: {report.valid} | Latency: {report.latency_ms}ms | Diagnostics: {len(report.diagnostics)}")
        for d in report.diagnostics:
            console.print(f"  - [{d.severity}] {d.code.value}: {d.message}")


@main.command()
@click.option("--max-rounds", default=2, type=int)
@click.option("--interactive", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def complete(ctx: click.Context, max_rounds: int, interactive: bool, as_json: bool) -> None:
    """Run incremental LLM gap completion loop."""
    ws = _ws(ctx.obj["project_dir"])
    b = ws.load_backend()
    gw = ws.gateway()
    tbus = ws.telemetry()
    added_ids = []
    for _ in range(max_rounds):
        rep = validate_backend(b)
        actionable = [d for d in rep.diagnostics if d.code.value == "NO_PREMISE_CONCLUSION"]
        if not actionable:
            break
        patch, _ = gw.complete_gaps(actionable, b.backend_name)
        if not patch.propositions and not patch.edges:
            break
        res = b.apply_patch(patch, default_origin=OriginType.LLM_INFERRED)
        added_ids.extend([v for k, v in res["id_map"].items() if k.startswith("imp_")])
    if interactive:
        for pid in added_ids:
            p = b.get_proposition(pid)
            if p and click.confirm(f"Accept inferred premise '{p.text}'?", default=True):
                review_proposition(b, pid, "accept", telemetry=tbus)
            elif p:
                review_proposition(b, pid, "reject", telemetry=tbus)
    ws.save_backend(b)
    if as_json:
        click.echo(json.dumps({"added": added_ids}, ensure_ascii=False))
    else:
        console.print(f"Completion finished. Added {len(added_ids)} inferred nodes.")


@main.command("export")
@click.option("--root", "root_id", default=None)
@click.option("--format", "fmt", type=click.Choice(["outline", "prose", "yaml", "json"]), default="prose")
@click.option("--direction", type=click.Choice(["backward", "forward"]), default="backward")
@click.option("--ref-mode", type=click.Choice(["pronoun", "anchor", "expand"]), default="pronoun")
@click.option("--show-origin", is_flag=True)
@click.pass_context
def export_cmd(ctx: click.Context, root_id: Optional[str], fmt: str, direction: str, ref_mode: str, show_origin: bool) -> None:
    """Project graph into tree and export linear outline/prose/yaml/json."""
    ws = _ws(ctx.obj["project_dir"])
    b = ws.load_backend()
    res = export_linear(b, root_id=root_id, fmt=fmt, direction=direction, ref_mode=ref_mode, show_origin=show_origin)  # type: ignore[arg-type]
    ws.telemetry().emit("projection_exported", backend=b.backend_name, stage="exporter", payload=res.metrics)
    click.echo(res.content)


@main.command()
@click.option("--port", default=8765, type=int)
@click.option("--host", default="127.0.0.1")
@click.pass_context
def ui(ctx: click.Context, port: int, host: str) -> None:
    """Launch FastAPI backend and WebUI workbench."""
    import uvicorn
    from logic_weaver.web.app import create_app

    app = create_app(ctx.obj["project_dir"])
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
