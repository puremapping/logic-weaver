"""Custom LLM Configuration & Multi-Provider Gateway (OpenAI-Compat, Anthropic, Ollama, Heuristic)."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
import httpx
from pydantic import BaseModel, Field

from logic_weaver.models import (
    DiagnosticItem,
    LogicPatch,
    OriginType,
    PatchConcept,
    PatchEdge,
    PatchProposition,
    RelationType,
    RoleType,
)
from logic_weaver.telemetry import TelemetryBus


class LLMProfile(BaseModel):
    name: str
    provider: Literal["openai_compat", "anthropic", "ollama", "heuristic"] = "openai_compat"
    base_url: str = "https://api.openai.com/v1"
    api_key: str = "${OPENAI_API_KEY}"
    model_name: str = "gpt-4o-mini"
    timeout: float = 30.0
    max_retries: int = 3
    temperature: float = 0.1
    headers: Dict[str, str] = Field(default_factory=dict)


class LLMConfig(BaseModel):
    profiles: Dict[str, LLMProfile] = Field(default_factory=dict)
    stage_routing: Dict[str, str] = Field(
        default_factory=lambda: {
            "default": "heuristic",
            "extractor": "heuristic",
            "completer": "heuristic",
            "realizer": "heuristic",
        }
    )


def _resolve_env(val: str) -> str:
    def repl(match: re.Match) -> str:
        return os.environ.get(match.group(1), "")
    return re.sub(r"\$\{([A-Za-z0-9_]+)\}", repl, val)


class LLMConfigManager:
    def __init__(self, config_path: str | Path):
        self.config_path = Path(config_path)
        if not self.config_path.exists():
            self._init_default()

    def _init_default(self) -> None:
        cfg = LLMConfig(
            profiles={
                "heuristic": LLMProfile(
                    name="heuristic",
                    provider="heuristic",
                    base_url="local://heuristic",
                    api_key="",
                    model_name="logic-weaver-rule-v3",
                ),
                "openai-default": LLMProfile(
                    name="openai-default",
                    provider="openai_compat",
                    base_url="https://api.openai.com/v1",
                    api_key="${OPENAI_API_KEY}",
                    model_name="gpt-4o-mini",
                ),
                "ollama-local": LLMProfile(
                    name="ollama-local",
                    provider="ollama",
                    base_url="http://127.0.0.1:11434",
                    api_key="",
                    model_name="qwen2.5:7b",
                ),
            }
        )
        self.save(cfg)

    def load(self) -> LLMConfig:
        return LLMConfig.parse_obj(json.loads(self.config_path.read_text(encoding="utf-8")))

    def save(self, cfg: LLMConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(cfg.json(indent=2, ensure_ascii=False), encoding="utf-8")

    def add_profile(self, profile: LLMProfile) -> LLMConfig:
        cfg = self.load()
        cfg.profiles[profile.name] = profile
        self.save(cfg)
        return cfg

    def use_profile(self, name: str, stage: str = "default") -> LLMConfig:
        cfg = self.load()
        if name not in cfg.profiles:
            raise KeyError(f"Profile '{name}' not found.")
        cfg.stage_routing[stage] = name
        if stage == "default":
            for s in ("extractor", "completer", "realizer"):
                cfg.stage_routing[s] = name
        self.save(cfg)
        return cfg

    def get_for_stage(self, stage: str = "default") -> LLMProfile:
        cfg = self.load()
        pname = cfg.stage_routing.get(stage) or cfg.stage_routing.get("default") or "heuristic"
        return cfg.profiles.get(pname) or next(iter(cfg.profiles.values()))


def _heuristic_extract(text: str) -> LogicPatch:
    """Deterministic offline extractor for fast local testing and fallback."""
    clauses = [c.strip() for c in re.split(r"[。；;\n]+", text) if c.strip()]
    concepts: List[PatchConcept] = []
    props: List[PatchProposition] = []
    edges: List[PatchEdge] = []

    seen_concepts: Dict[str, str] = {}

    def ensure_concept(label: str) -> str:
        key = label.strip()
        if key not in seen_concepts:
            cid = f"c_{len(seen_concepts) + 1}"
            seen_concepts[key] = cid
            concepts.append(PatchConcept(id=cid, label=key))
        return seen_concepts[key]

    for idx, clause in enumerate(clauses):
        pid = f"p_{idx + 1}"
        # Heuristic subject extraction: leading noun phrase up to 4 chars or before verb/particle
        m = re.match(r"^([\u4e00-\u9fffA-Za-z0-9_]{2,8}?)(?:如果|若|在|是|会|将|能|不|出现|发生|保持)", clause)
        subj_label = m.group(1) if m else (clause[:4] if len(clause) >= 4 else clause)
        subj_id = ensure_concept(subj_label)

        role = RoleType.PREMISE
        if any(k in clause for k in ("因此", "所以", "结论", "必然", "稳定", "成立")):
            role = RoleType.CONCLUSION
        elif any(k in clause for k in ("除非", "例外", "假设", "若", "如果")):
            role = RoleType.ASSUMPTION

        props.append(
            PatchProposition(
                id=pid,
                text=clause,
                subject_id=subj_id,
                role=role,
                origin=OriginType.EXTRACTED,
            )
        )

        if idx > 0:
            prev_id = f"p_{idx}"
            if any(k in clause for k in ("除非", "例外", "跳闸", "停电", "故障")):
                edges.append(PatchEdge(src=pid, relation=RelationType.UNLESS, tgt=prev_id))
            elif any(k in clause for k in ("限定", "仅在", "只有")):
                edges.append(PatchEdge(src=pid, relation=RelationType.RESTRICTS, tgt=prev_id))
            else:
                edges.append(PatchEdge(src=prev_id, relation=RelationType.THEREFORE, tgt=pid))

    return LogicPatch(concepts=concepts, propositions=props, edges=edges)


def _heuristic_complete(diagnostics: List[DiagnosticItem]) -> LogicPatch:
    props: List[PatchProposition] = []
    edges: List[PatchEdge] = []
    for idx, d in enumerate(diagnostics):
        if d.code.value == "NO_PREMISE_CONCLUSION" and d.node_id:
            pid = f"imp_{idx + 1}"
            props.append(
                PatchProposition(
                    id=pid,
                    text=f"满足支持 {d.node_id} 成立的隐含前提条件",
                    role=RoleType.IMPLICIT_PREMISE,
                    origin=OriginType.LLM_INFERRED,
                )
            )
            edges.append(
                PatchEdge(
                    src=pid,
                    relation=RelationType.THEREFORE,
                    tgt=d.node_id,
                    origin=OriginType.LLM_INFERRED,
                )
            )
    return LogicPatch(propositions=props, edges=edges)


class LLMGateway:
    def __init__(self, config_manager: LLMConfigManager, telemetry: Optional[TelemetryBus] = None):
        self.config_manager = config_manager
        self.telemetry = telemetry

    def test_connection(self, profile_name: Optional[str] = None) -> Dict[str, Any]:
        profile = (
            self.config_manager.load().profiles[profile_name]
            if profile_name
            else self.config_manager.get_for_stage("default")
        )
        t0 = time.perf_counter()
        if profile.provider == "heuristic":
            return {
                "profile": profile.name,
                "ok": True,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "json_mode": True,
                "message": "Built-in heuristic engine ready (offline mode).",
            }

        api_key = _resolve_env(profile.api_key)
        headers = dict(profile.headers)
        try:
            with httpx.Client(timeout=min(profile.timeout, 5.0)) as client:
                if profile.provider == "ollama":
                    r = client.get(f"{profile.base_url.rstrip('/')}/api/tags", headers=headers)
                    ok = r.status_code < 400
                elif profile.provider == "anthropic":
                    headers.update({"x-api-key": api_key, "anthropic-version": "2023-06-01"})
                    r = client.post(
                        f"{profile.base_url.rstrip('/')}/v1/messages",
                        headers=headers,
                        json={"model": profile.model_name, "max_tokens": 16, "messages": [{"role": "user", "content": "ping"}]},
                    )
                    ok = r.status_code < 400
                else:
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"
                    r = client.get(f"{profile.base_url.rstrip('/')}/models", headers=headers)
                    ok = r.status_code < 400
                return {
                    "profile": profile.name,
                    "ok": ok,
                    "status_code": r.status_code,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                    "json_mode": True,
                    "message": "Connected" if ok else f"HTTP {r.status_code}",
                }
        except Exception as exc:
            return {
                "profile": profile.name,
                "ok": False,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "json_mode": False,
                "message": str(exc),
            }

    def _call_remote_json(self, profile: LLMProfile, system_prompt: str, user_prompt: str) -> tuple[str, int, int]:
        api_key = _resolve_env(profile.api_key)
        headers = {"Content-Type": "application/json", **profile.headers}
        verify = "/etc/ssl/certs/ca-certificates.crt" if os.path.exists("/etc/ssl/certs/ca-certificates.crt") else True
        headers.setdefault("User-Agent", "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)")
        with httpx.Client(timeout=profile.timeout, verify=verify) as client:
            if profile.provider == "ollama":
                r = client.post(
                    f"{profile.base_url.rstrip('/')}/api/chat",
                    headers=headers,
                    json={
                        "model": profile.model_name,
                        "stream": False,
                        "format": "json",
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                r.raise_for_status()
                data = r.json()
                return data["message"]["content"], data.get("prompt_eval_count", 0), data.get("eval_count", 0)

            if profile.provider == "anthropic":
                headers.update({"x-api-key": api_key, "anthropic-version": "2023-06-01"})
                r = client.post(
                    f"{profile.base_url.rstrip('/')}/v1/messages",
                    headers=headers,
                    json={
                        "model": profile.model_name,
                        "max_tokens": 2048,
                        "temperature": profile.temperature,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                    },
                )
                r.raise_for_status()
                data = r.json()
                usage = data.get("usage", {})
                return data["content"][0]["text"], usage.get("input_tokens", 0), usage.get("output_tokens", 0)

            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            r = client.post(
                f"{profile.base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json={
                    "model": profile.model_name,
                    "temperature": profile.temperature,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            r.raise_for_status()
            data = r.json()
            usage = data.get("usage", {})
            return data["choices"][0]["message"]["content"], usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)

    def extract_patch(self, text: str, backend_name: str, run_id: Optional[str] = None) -> tuple[LogicPatch, Dict[str, Any]]:
        profile = self.config_manager.get_for_stage("extractor")
        t0 = time.perf_counter()
        retries = 0
        tok_in = len(text) // 2
        tok_out = 0

        if profile.provider == "heuristic":
            patch = _heuristic_extract(text)
            tok_out = len(patch.json()) // 3
        else:
            sys_prompt = (
                "Extract a LogicPatch JSON object with keys: "
                "concepts ([{id, label, aliases, role}]), "
                "propositions ([{id, text, subject_id, role}]), "
                "edges ([{src, relation, tgt}]). "
                "Valid relation values: therefore, implies, iff, unless, restricts, subsumes, equivalent, and, or, not. "
                "Valid role values: axiom, premise, implicit_premise, assumption, lemma, conclusion, entity, event. "
                "Return ONLY valid JSON."
            )
            last_err = ""
            patch = None
            for attempt in range(profile.max_retries + 1):
                try:
                    raw, ti, to = self._call_remote_json(
                        profile,
                        sys_prompt,
                        text if not last_err else f"{text}\n\nFix JSON schema error: {last_err}",
                    )
                    tok_in += ti
                    tok_out += to
                    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.MULTILINE)
                    patch = LogicPatch.parse_raw(cleaned)
                    break
                except Exception as exc:
                    retries += 1
                    last_err = str(exc)
            if patch is None:
                patch = _heuristic_extract(text)

        lat = (time.perf_counter() - t0) * 1000.0
        meta = {
            "profile": profile.name,
            "tokens_in": tok_in,
            "tokens_out": tok_out,
            "retry_count": retries,
            "latency_ms": round(lat, 3),
        }
        return patch, meta

    def complete_gaps(
        self,
        diagnostics: List[DiagnosticItem],
        backend_name: str,
        run_id: Optional[str] = None,
    ) -> tuple[LogicPatch, Dict[str, Any]]:
        profile = self.config_manager.get_for_stage("completer")
        t0 = time.perf_counter()
        if profile.provider == "heuristic":
            patch = _heuristic_complete(diagnostics)
            tok_in = len(diagnostics) * 24
            tok_out = len(patch.json()) // 3
        else:
            sys_prompt = "Generate minimal LogicPatch JSON with implicit_premise propositions and edges to fix diagnostics."
            diag_text = json.dumps([d.dict() for d in diagnostics], ensure_ascii=False)
            try:
                raw, tok_in, tok_out = self._call_remote_json(profile, sys_prompt, diag_text)
                patch = LogicPatch.parse_raw(raw)
            except Exception:
                patch = _heuristic_complete(diagnostics)
                tok_in, tok_out = 0, 0
        lat = (time.perf_counter() - t0) * 1000.0
        return patch, {
            "profile": profile.name,
            "tokens_in": tok_in,
            "tokens_out": tok_out,
            "latency_ms": round(lat, 3),
        }
