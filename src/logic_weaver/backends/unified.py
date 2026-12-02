"""Experimental Group A: UnifiedGraphBackend (Single nodes + edges pool with runtime Type Matrix)."""

from __future__ import annotations

import uuid
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

from logic_weaver.backends.base import LogicGraphBackend, TypeConstraintError
from logic_weaver.models import (
    ConceptView,
    EdgeView,
    GraphSnapshot,
    NodeKind,
    OriginType,
    PropositionView,
    RelationType,
    ReviewStatus,
    RoleType,
)


class UnifiedNode(BaseModel):
    id: str
    kind: NodeKind
    label: str  # concept label or proposition text
    aliases: List[str] = Field(default_factory=list)
    subject_id: Optional[str] = None
    predicate: str = ""
    role: RoleType = RoleType.PREMISE
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


class UnifiedEdge(BaseModel):
    id: str
    src: str
    relation: RelationType
    tgt: str
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


# Runtime Type Constraint Matrix: (src_kind, relation, tgt_kind)
ALLOWED_TYPE_MATRIX: Dict[RelationType, Set[Tuple[NodeKind, NodeKind]]] = {
    RelationType.SUBSUMES: {(NodeKind.TERM, NodeKind.TERM)},
    RelationType.EQUIVALENT: {(NodeKind.TERM, NodeKind.TERM)},
    RelationType.RESTRICTS: {
        (NodeKind.TERM, NodeKind.TERM),
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
        (NodeKind.TERM, NodeKind.PROPOSITION),
    },
    RelationType.THEREFORE: {
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
        (NodeKind.PROPOSITION, NodeKind.COMBINATOR),
    },
    RelationType.IMPLIES: {
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
        (NodeKind.PROPOSITION, NodeKind.COMBINATOR),
    },
    RelationType.IFF: {
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
    },
    RelationType.UNLESS: {
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
    },
    RelationType.AND: {
        (NodeKind.PROPOSITION, NodeKind.COMBINATOR),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
    },
    RelationType.OR: {
        (NodeKind.PROPOSITION, NodeKind.COMBINATOR),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
    },
    RelationType.NOT: {
        (NodeKind.PROPOSITION, NodeKind.COMBINATOR),
        (NodeKind.COMBINATOR, NodeKind.PROPOSITION),
        (NodeKind.PROPOSITION, NodeKind.PROPOSITION),
    },
}


class UnifiedGraphBackend(LogicGraphBackend):
    """Single-table unified hypergraph backend (Group A)."""

    backend_name = "unified"

    def __init__(self, telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None):
        super().__init__(telemetry_hook=telemetry_hook)
        self.nodes: Dict[str, UnifiedNode] = {}
        self.edges: List[UnifiedEdge] = []

    def _new_id(self, prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex[:8]}"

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
        cid = concept_id or self._new_id("term")
        node = UnifiedNode(
            id=cid,
            kind=NodeKind.TERM,
            label=label,
            aliases=list(dict.fromkeys(aliases or [])),
            role=role,
            origin=origin,
            review_status=review_status,
            metadata=dict(metadata or {}),
        )
        self.nodes[cid] = node
        return self._to_concept_view(node)

    def get_concept(self, concept_id: str) -> Optional[ConceptView]:
        node = self.nodes.get(concept_id)
        if node and node.kind == NodeKind.TERM:
            return self._to_concept_view(node)
        return None

    def list_concepts(self) -> List[ConceptView]:
        return [self._to_concept_view(n) for n in self.nodes.values() if n.kind == NodeKind.TERM]

    def find_concept_by_name(self, name: str) -> Optional[ConceptView]:
        target = name.strip().lower()
        for n in self.nodes.values():
            if n.kind != NodeKind.TERM:
                continue
            if n.label.strip().lower() == target:
                return self._to_concept_view(n)
            if any(a.strip().lower() == target for a in n.aliases):
                return self._to_concept_view(n)
        return None

    def merge_concepts(self, keep_id: str, drop_id: str) -> ConceptView:
        keep = self.nodes.get(keep_id)
        drop = self.nodes.get(drop_id)
        if not keep or keep.kind != NodeKind.TERM or not drop or drop.kind != NodeKind.TERM:
            raise KeyError(f"Invalid concept IDs for merge: {keep_id}, {drop_id}")
        merged_aliases = list(dict.fromkeys(keep.aliases + [drop.label] + drop.aliases))
        if keep.label in merged_aliases:
            merged_aliases.remove(keep.label)
        keep.aliases = merged_aliases
        # Redirect references
        for n in self.nodes.values():
            if n.subject_id == drop_id:
                n.subject_id = keep_id
        for e in self.edges:
            if e.src == drop_id:
                e.src = keep_id
            if e.tgt == drop_id:
                e.tgt = keep_id
        del self.nodes[drop_id]
        self.alias_merge_hits += 1
        return self._to_concept_view(keep)

    def add_alias(self, concept_id: str, alias: str) -> ConceptView:
        node = self.nodes.get(concept_id)
        if not node or node.kind != NodeKind.TERM:
            raise KeyError(f"Concept not found: {concept_id}")
        if alias and alias != node.label and alias not in node.aliases:
            node.aliases.append(alias)
        return self._to_concept_view(node)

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
        pid = prop_id or self._new_id("prop" if kind == "proposition" else "comb")
        nkind = NodeKind.COMBINATOR if kind == "combinator" else NodeKind.PROPOSITION
        node = UnifiedNode(
            id=pid,
            kind=nkind,
            label=text,
            subject_id=subject_id,
            predicate=predicate,
            role=role,
            origin=origin,
            review_status=review_status,
            metadata=dict(metadata or {}),
        )
        self.nodes[pid] = node
        return self._to_prop_view(node)

    def get_proposition(self, prop_id: str) -> Optional[PropositionView]:
        node = self.nodes.get(prop_id)
        if node and node.kind in (NodeKind.PROPOSITION, NodeKind.COMBINATOR):
            return self._to_prop_view(node)
        return None

    def list_propositions(self) -> List[PropositionView]:
        return [
            self._to_prop_view(n)
            for n in self.nodes.values()
            if n.kind in (NodeKind.PROPOSITION, NodeKind.COMBINATOR)
        ]

    def update_proposition(
        self,
        prop_id: str,
        text: Optional[str] = None,
        role: Optional[RoleType] = None,
        review_status: Optional[ReviewStatus] = None,
        origin: Optional[OriginType] = None,
        subject_id: Optional[str] = None,
    ) -> PropositionView:
        node = self.nodes.get(prop_id)
        if not node or node.kind not in (NodeKind.PROPOSITION, NodeKind.COMBINATOR):
            raise KeyError(f"Proposition not found: {prop_id}")
        if text is not None:
            node.label = text
        if role is not None:
            node.role = role
        if review_status is not None:
            node.review_status = review_status
        if origin is not None:
            node.origin = origin
        if subject_id is not None:
            node.subject_id = subject_id
        return self._to_prop_view(node)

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
        src_node = self.nodes.get(src)
        tgt_node = self.nodes.get(tgt)
        if src_node is not None and tgt_node is not None:
            allowed = ALLOWED_TYPE_MATRIX.get(relation, set())
            if (src_node.kind, tgt_node.kind) not in allowed:
                self.type_errors_intercepted += 1
                self._emit(
                    "type_error_intercepted",
                    {
                        "src": src,
                        "src_kind": src_node.kind.value,
                        "relation": relation.value,
                        "tgt": tgt,
                        "tgt_kind": tgt_node.kind.value,
                    },
                )
                raise TypeConstraintError(
                    f"Invalid edge in UnifiedGraphBackend: {src_node.kind.value} --{relation.value}--> {tgt_node.kind.value}",
                    src_kind=src_node.kind.value,
                    relation=relation.value,
                    tgt_kind=tgt_node.kind.value,
                )

        eid = edge_id or self._new_id("edge")
        edge = UnifiedEdge(
            id=eid,
            src=src,
            relation=relation,
            tgt=tgt,
            origin=origin,
            review_status=review_status,
            metadata=dict(metadata or {}),
        )
        self.edges.append(edge)
        return EdgeView(**edge.dict())

    def remove_edge(self, edge_id: str) -> bool:
        before = len(self.edges)
        self.edges = [e for e in self.edges if e.id != edge_id]
        return len(self.edges) < before

    def list_edges(self) -> List[EdgeView]:
        return [EdgeView(**e.dict()) for e in self.edges]

    def get_node_kind(self, node_id: str) -> Optional[NodeKind]:
        node = self.nodes.get(node_id)
        return node.kind if node else None

    def reify_concept_relation(self, edge_id: str) -> PropositionView:
        edge = next((e for e in self.edges if e.id == edge_id), None)
        if edge is None:
            raise KeyError(f"Edge not found: {edge_id}")
        src = self.nodes.get(edge.src)
        tgt = self.nodes.get(edge.tgt)
        src_label = src.label if src else edge.src
        tgt_label = tgt.label if tgt else edge.tgt
        text = f"{src_label} {edge.relation.value} {tgt_label}"
        prop = self.add_proposition(
            text=text,
            subject_id=edge.src,
            subject_ref_type="term" if (src and src.kind == NodeKind.TERM) else "prop",
            predicate=f"{edge.relation.value} {tgt_label}",
            role=RoleType.AXIOM,
            origin=OriginType.REIFIED,
            review_status=ReviewStatus.APPROVED,
            metadata={"reified_from_edge": edge_id},
        )
        self.reify_count += 1
        return prop

    def _to_concept_view(self, node: UnifiedNode) -> ConceptView:
        return ConceptView(
            id=node.id,
            label=node.label,
            aliases=list(node.aliases),
            role=node.role,
            origin=node.origin,
            review_status=node.review_status,
            metadata=dict(node.metadata),
        )

    def _to_prop_view(self, node: UnifiedNode) -> PropositionView:
        subj_type = "term"
        if node.subject_id and node.subject_id in self.nodes:
            if self.nodes[node.subject_id].kind != NodeKind.TERM:
                subj_type = "prop"
        return PropositionView(
            id=node.id,
            text=node.label,
            subject_id=node.subject_id,
            subject_ref_type=subj_type,
            predicate=node.predicate,
            role=node.role,
            origin=node.origin,
            review_status=node.review_status,
            kind="combinator" if node.kind == NodeKind.COMBINATOR else "proposition",
            metadata=dict(node.metadata),
        )

    def to_snapshot(self) -> GraphSnapshot:
        return GraphSnapshot(
            backend="unified",
            concepts=self.list_concepts(),
            propositions=self.list_propositions(),
            edges=self.list_edges(),
        )

    @classmethod
    def from_snapshot(
        cls,
        snapshot: GraphSnapshot,
        telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> "UnifiedGraphBackend":
        backend = cls(telemetry_hook=telemetry_hook)
        for c in snapshot.concepts:
            backend.add_concept(
                label=c.label,
                aliases=c.aliases,
                role=c.role,
                origin=c.origin,
                review_status=c.review_status,
                concept_id=c.id,
                metadata=c.metadata,
            )
        for p in snapshot.propositions:
            backend.add_proposition(
                text=p.text,
                subject_id=p.subject_id,
                subject_ref_type=p.subject_ref_type,
                predicate=p.predicate,
                role=p.role,
                origin=p.origin,
                review_status=p.review_status,
                kind=p.kind,
                prop_id=p.id,
                metadata=p.metadata,
            )
        for e in snapshot.edges:
            backend.add_edge(
                src=e.src,
                relation=e.relation,
                tgt=e.tgt,
                origin=e.origin,
                review_status=e.review_status,
                edge_id=e.id,
                metadata=e.metadata,
            )
        return backend
