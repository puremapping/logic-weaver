"""Pluggable single-variable storage abstraction interface (LogicGraphBackend)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from logic_weaver.models import (
    ConceptView,
    EdgeView,
    GraphSnapshot,
    LogicPatch,
    NodeKind,
    OriginType,
    PropositionView,
    RelationType,
    ReviewStatus,
    RoleType,
)


class TypeConstraintError(ValueError):
    """Raised when an edge or reference violates the architecture's type matrix."""

    def __init__(self, message: str, src_kind: str = "", relation: str = "", tgt_kind: str = ""):
        super().__init__(message)
        self.src_kind = src_kind
        self.relation = relation
        self.tgt_kind = tgt_kind


class LogicGraphBackend(ABC):
    """Abstract interface shared identically by Experimental Group A & B."""

    backend_name: str = "base"

    def __init__(self, telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None):
        self._telemetry_hook = telemetry_hook
        self.type_errors_intercepted: int = 0
        self.reify_count: int = 0
        self.alias_merge_hits: int = 0

    def set_telemetry_hook(self, hook: Optional[Callable[[str, Dict[str, Any]], None]]) -> None:
        self._telemetry_hook = hook

    def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        if self._telemetry_hook is not None:
            self._telemetry_hook(event_type, {"backend": self.backend_name, **payload})

    # --- Concept operations ---
    @abstractmethod
    def add_concept(
        self,
        label: str,
        aliases: Optional[List[str]] = None,
        role: RoleType = RoleType.ENTITY,
        origin: OriginType = OriginType.EXTRACTED,
        review_status: ReviewStatus = ReviewStatus.APPROVED,
        concept_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ConceptView:
        ...

    @abstractmethod
    def get_concept(self, concept_id: str) -> Optional[ConceptView]:
        ...

    @abstractmethod
    def list_concepts(self) -> List[ConceptView]:
        ...

    @abstractmethod
    def find_concept_by_name(self, name: str) -> Optional[ConceptView]:
        ...

    @abstractmethod
    def merge_concepts(self, keep_id: str, drop_id: str) -> ConceptView:
        ...

    @abstractmethod
    def add_alias(self, concept_id: str, alias: str) -> ConceptView:
        ...

    # --- Proposition / Combinator operations ---
    @abstractmethod
    def add_proposition(
        self,
        text: str,
        subject_id: Optional[str] = None,
        subject_ref_type: str = "term",
        predicate: str = "",
        role: RoleType = RoleType.PREMISE,
        origin: OriginType = OriginType.EXTRACTED,
        review_status: ReviewStatus = ReviewStatus.APPROVED,
        kind: str = "proposition",
        prop_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> PropositionView:
        ...

    @abstractmethod
    def get_proposition(self, prop_id: str) -> Optional[PropositionView]:
        ...

    @abstractmethod
    def list_propositions(self) -> List[PropositionView]:
        ...

    @abstractmethod
    def update_proposition(
        self,
        prop_id: str,
        text: Optional[str] = None,
        role: Optional[RoleType] = None,
        review_status: Optional[ReviewStatus] = None,
        origin: Optional[OriginType] = None,
        subject_id: Optional[str] = None,
    ) -> PropositionView:
        ...

    # --- Edge operations ---
    @abstractmethod
    def add_edge(
        self,
        src: str,
        relation: RelationType,
        tgt: str,
        origin: OriginType = OriginType.EXTRACTED,
        review_status: ReviewStatus = ReviewStatus.APPROVED,
        edge_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> EdgeView:
        ...

    @abstractmethod
    def remove_edge(self, edge_id: str) -> bool:
        ...

    @abstractmethod
    def list_edges(self) -> List[EdgeView]:
        ...

    @abstractmethod
    def get_node_kind(self, node_id: str) -> Optional[NodeKind]:
        ...

    @abstractmethod
    def reify_concept_relation(self, edge_id: str) -> PropositionView:
        """Materialize a concept-layer edge into an explicit axiom proposition."""
        ...

    @abstractmethod
    def to_snapshot(self) -> GraphSnapshot:
        ...

    @classmethod
    @abstractmethod
    def from_snapshot(
        cls,
        snapshot: GraphSnapshot,
        telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> "LogicGraphBackend":
        ...

    def apply_patch(self, patch: LogicPatch, default_origin: Optional[OriginType] = None) -> Dict[str, Any]:
        """Apply an incremental LogicPatch (concepts, propositions, edges) with alias alignment."""
        id_map: Dict[str, str] = {}
        added_concepts = 0
        added_props = 0
        added_edges = 0
        intercepted = 0

        for c in patch.concepts:
            existing = self.find_concept_by_name(c.label)
            if existing is None:
                for al in c.aliases:
                    existing = self.find_concept_by_name(al)
                    if existing is not None:
                        break
            if existing is not None:
                self.alias_merge_hits += 1
                for al in [c.label] + list(c.aliases):
                    if al and al != existing.label and al not in existing.aliases:
                        self.add_alias(existing.id, al)
                if c.id:
                    id_map[c.id] = existing.id
            else:
                origin = default_origin or OriginType.EXTRACTED
                created = self.add_concept(
                    label=c.label,
                    aliases=c.aliases,
                    role=c.role,
                    origin=origin,
                    review_status=ReviewStatus.PENDING_REVIEW if origin == OriginType.LLM_INFERRED else ReviewStatus.APPROVED,
                    concept_id=c.id,
                )
                if c.id:
                    id_map[c.id] = created.id
                id_map[c.label] = created.id
                added_concepts += 1

        for p in patch.propositions:
            origin = default_origin or p.origin
            subj_id = p.subject_id
            if subj_id and subj_id in id_map:
                subj_id = id_map[subj_id]
            elif not subj_id and p.subject_label:
                found = self.find_concept_by_name(p.subject_label)
                if found is None:
                    found = self.add_concept(
                        label=p.subject_label,
                        origin=origin,
                        review_status=ReviewStatus.PENDING_REVIEW if origin == OriginType.LLM_INFERRED else ReviewStatus.APPROVED,
                    )
                    added_concepts += 1
                subj_id = found.id

            status = ReviewStatus.PENDING_REVIEW if origin == OriginType.LLM_INFERRED else ReviewStatus.APPROVED
            created_p = self.add_proposition(
                text=p.text,
                subject_id=subj_id,
                subject_ref_type=p.subject_ref_type,
                predicate=p.predicate,
                role=p.role,
                origin=origin,
                review_status=status,
                kind=p.kind,
                prop_id=p.id,
            )
            if p.id:
                id_map[p.id] = created_p.id
            added_props += 1

        for e in patch.edges:
            src = id_map.get(e.src, e.src)
            tgt = id_map.get(e.tgt, e.tgt)
            origin = default_origin or e.origin
            status = ReviewStatus.PENDING_REVIEW if origin == OriginType.LLM_INFERRED else ReviewStatus.APPROVED
            try:
                self.add_edge(
                    src=src,
                    relation=e.relation,
                    tgt=tgt,
                    origin=origin,
                    review_status=status,
                    edge_id=e.id,
                )
                added_edges += 1
            except TypeConstraintError:
                intercepted += 1

        return {
            "id_map": id_map,
            "added_concepts": added_concepts,
            "added_propositions": added_props,
            "added_edges": added_edges,
            "type_errors_intercepted": intercepted,
        }

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_snapshot().json(indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(
        cls,
        path: str | Path,
        telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> "LogicGraphBackend":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        snap = GraphSnapshot.parse_obj(data)
        return cls.from_snapshot(snap, telemetry_hook=telemetry_hook)
