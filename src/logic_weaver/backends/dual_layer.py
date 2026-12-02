"""Experimental Group B: DualLayerGraphBackend (ConceptGraph TBox + PropositionGraph ABox + CrossLayerBridge)."""

from __future__ import annotations

import uuid
from typing import Any, Callable, Dict, List, Optional
from pydantic import BaseModel, Field

from logic_weaver.backends.base import LogicGraphBackend, TypeConstraintError
from logic_weaver.models import (
    CONCEPT_RELATIONS,
    PROPOSITION_RELATIONS,
    ConceptView,
    EdgeView,
    GraphSnapshot,
    NodeKind,
    OriginType,
    PropositionView,
    RelationType,
    ReviewStatus,
    RoleType,
    SubjectRef,
)


class ConceptNode(BaseModel):
    id: str
    primary_label: str
    aliases: List[str] = Field(default_factory=list)
    role: RoleType = RoleType.ENTITY
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ConceptEdge(BaseModel):
    id: str
    src: str
    relation: RelationType
    tgt: str
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


class PropositionNode(BaseModel):
    id: str
    text: str
    subject_ref: Optional[SubjectRef] = None
    predicate: str = ""
    role: RoleType = RoleType.PREMISE
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    kind: str = "proposition"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class PropEdge(BaseModel):
    id: str
    src: str
    relation: RelationType
    tgt: str
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ConceptGraph:
    """TBox: Concept terminology network with inverted alias index."""

    def __init__(self) -> None:
        self.nodes: Dict[str, ConceptNode] = {}
        self.edges: List[ConceptEdge] = []
        self.alias_index: Dict[str, str] = {}

    def register(self, node: ConceptNode) -> None:
        self.nodes[node.id] = node
        self.alias_index[node.primary_label.strip().lower()] = node.id
        for a in node.aliases:
            self.alias_index[a.strip().lower()] = node.id

    def add_alias(self, concept_id: str, alias: str) -> ConceptNode:
        node = self.nodes[concept_id]
        if alias and alias != node.primary_label and alias not in node.aliases:
            node.aliases.append(alias)
        self.alias_index[alias.strip().lower()] = concept_id
        return node

    def lookup(self, name: str) -> Optional[ConceptNode]:
        cid = self.alias_index.get(name.strip().lower())
        return self.nodes.get(cid) if cid else None


class PropositionGraph:
    """ABox: Proposition & combinator reasoning network."""

    def __init__(self) -> None:
        self.nodes: Dict[str, PropositionNode] = {}
        self.edges: List[PropEdge] = []


class CrossLayerBridge:
    """Explicit bridge handling PropRef nominalization and reify_concept_relation()."""

    def __init__(self, tbox: ConceptGraph, abox: PropositionGraph) -> None:
        self.tbox = tbox
        self.abox = abox

    def wrap_subject(self, subject_id: Optional[str], ref_type: Optional[str] = None) -> Optional[SubjectRef]:
        if subject_id is None:
            return None
        if ref_type in ("term", "prop"):
            resolved = ref_type
        elif subject_id in self.abox.nodes:
            resolved = "prop"
        else:
            resolved = "term"
        return SubjectRef(ref_type=resolved, id=subject_id)

    def reify_concept_relation(self, edge: ConceptEdge) -> PropositionNode:
        src = self.tbox.nodes.get(edge.src)
        tgt = self.tbox.nodes.get(edge.tgt)
        src_label = src.primary_label if src else edge.src
        tgt_label = tgt.primary_label if tgt else edge.tgt
        pid = f"prop_{uuid.uuid4().hex[:8]}"
        node = PropositionNode(
            id=pid,
            text=f"{src_label} {edge.relation.value} {tgt_label}",
            subject_ref=SubjectRef(ref_type="term", id=edge.src),
            predicate=f"{edge.relation.value} {tgt_label}",
            role=RoleType.AXIOM,
            origin=OriginType.REIFIED,
            review_status=ReviewStatus.APPROVED,
            metadata={"reified_from_edge": edge.id},
        )
        self.abox.nodes[pid] = node
        return node


class DualLayerGraphBackend(LogicGraphBackend):
    """Physically separated TBox + ABox dual-layer backend (Group B)."""

    backend_name = "dual_layer"

    def __init__(self, telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None):
        super().__init__(telemetry_hook=telemetry_hook)
        self.concept_graph = ConceptGraph()
        self.proposition_graph = PropositionGraph()
        self.bridge = CrossLayerBridge(self.concept_graph, self.proposition_graph)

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
        node = ConceptNode(
            id=cid,
            primary_label=label,
            aliases=list(dict.fromkeys(aliases or [])),
            role=role,
            origin=origin,
            review_status=review_status,
            metadata=dict(metadata or {}),
        )
        self.concept_graph.register(node)
        return self._to_concept_view(node)

    def get_concept(self, concept_id: str) -> Optional[ConceptView]:
        node = self.concept_graph.nodes.get(concept_id)
        return self._to_concept_view(node) if node else None

    def list_concepts(self) -> List[ConceptView]:
        return [self._to_concept_view(n) for n in self.concept_graph.nodes.values()]

    def find_concept_by_name(self, name: str) -> Optional[ConceptView]:
        node = self.concept_graph.lookup(name)
        return self._to_concept_view(node) if node else None

    def merge_concepts(self, keep_id: str, drop_id: str) -> ConceptView:
        keep = self.concept_graph.nodes.get(keep_id)
        drop = self.concept_graph.nodes.get(drop_id)
        if not keep or not drop:
            raise KeyError(f"Invalid concept IDs for merge: {keep_id}, {drop_id}")
        merged_aliases = list(dict.fromkeys(keep.aliases + [drop.primary_label] + drop.aliases))
        if keep.primary_label in merged_aliases:
            merged_aliases.remove(keep.primary_label)
        keep.aliases = merged_aliases
        self.concept_graph.register(keep)

        for p in self.proposition_graph.nodes.values():
            if p.subject_ref and p.subject_ref.ref_type == "term" and p.subject_ref.id == drop_id:
                p.subject_ref.id = keep_id
        for e in self.concept_graph.edges:
            if e.src == drop_id:
                e.src = keep_id
            if e.tgt == drop_id:
                e.tgt = keep_id
        for e in self.proposition_graph.edges:
            if e.src == drop_id:
                e.src = keep_id
            if e.tgt == drop_id:
                e.tgt = keep_id

        del self.concept_graph.nodes[drop_id]
        self.alias_merge_hits += 1
        return self._to_concept_view(keep)

    def add_alias(self, concept_id: str, alias: str) -> ConceptView:
        if concept_id not in self.concept_graph.nodes:
            raise KeyError(f"Concept not found: {concept_id}")
        node = self.concept_graph.add_alias(concept_id, alias)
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
        ref = self.bridge.wrap_subject(subject_id, ref_type=subject_ref_type)
        node = PropositionNode(
            id=pid,
            text=text,
            subject_ref=ref,
            predicate=predicate,
            role=role,
            origin=origin,
            review_status=review_status,
            kind=kind,
            metadata=dict(metadata or {}),
        )
        self.proposition_graph.nodes[pid] = node
        return self._to_prop_view(node)

    def get_proposition(self, prop_id: str) -> Optional[PropositionView]:
        node = self.proposition_graph.nodes.get(prop_id)
        return self._to_prop_view(node) if node else None

    def list_propositions(self) -> List[PropositionView]:
        return [self._to_prop_view(n) for n in self.proposition_graph.nodes.values()]

    def update_proposition(
        self,
        prop_id: str,
        text: Optional[str] = None,
        role: Optional[RoleType] = None,
        review_status: Optional[ReviewStatus] = None,
        origin: Optional[OriginType] = None,
        subject_id: Optional[str] = None,
    ) -> PropositionView:
        node = self.proposition_graph.nodes.get(prop_id)
        if not node:
            raise KeyError(f"Proposition not found: {prop_id}")
        if text is not None:
            node.text = text
        if role is not None:
            node.role = role
        if review_status is not None:
            node.review_status = review_status
        if origin is not None:
            node.origin = origin
        if subject_id is not None:
            node.subject_ref = self.bridge.wrap_subject(subject_id)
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
        src_is_concept = src in self.concept_graph.nodes
        tgt_is_concept = tgt in self.concept_graph.nodes
        src_is_prop = src in self.proposition_graph.nodes
        tgt_is_prop = tgt in self.proposition_graph.nodes

        eid = edge_id or self._new_id("edge")

        # Structural isolation check
        if src_is_concept and tgt_is_concept:
            if relation not in CONCEPT_RELATIONS:
                self._record_type_error("term", relation, "term", src, tgt)
            edge = ConceptEdge(
                id=eid, src=src, relation=relation, tgt=tgt,
                origin=origin, review_status=review_status, metadata=dict(metadata or {}),
            )
            self.concept_graph.edges.append(edge)
            return EdgeView(**edge.dict())

        if src_is_prop and tgt_is_prop:
            if relation not in PROPOSITION_RELATIONS:
                self._record_type_error("proposition", relation, "proposition", src, tgt)
            edge = PropEdge(
                id=eid, src=src, relation=relation, tgt=tgt,
                origin=origin, review_status=review_status, metadata=dict(metadata or {}),
            )
            self.proposition_graph.edges.append(edge)
            return EdgeView(**edge.dict())

        if src_is_concept and tgt_is_prop and relation == RelationType.RESTRICTS:
            edge = PropEdge(
                id=eid, src=src, relation=relation, tgt=tgt,
                origin=origin, review_status=review_status, metadata=dict(metadata or {}),
            )
            self.proposition_graph.edges.append(edge)
            return EdgeView(**edge.dict())

        if (src_is_concept or tgt_is_concept) and (src_is_prop or tgt_is_prop):
            sk = "term" if src_is_concept else "proposition"
            tk = "term" if tgt_is_concept else "proposition"
            self._record_type_error(sk, relation, tk, src, tgt)

        # Dangling edge stored in proposition layer so validator can report DANGLING_REFERENCE
        edge = PropEdge(
            id=eid, src=src, relation=relation, tgt=tgt,
            origin=origin, review_status=review_status, metadata=dict(metadata or {}),
        )
        self.proposition_graph.edges.append(edge)
        return EdgeView(**edge.dict())

    def _record_type_error(self, sk: str, relation: RelationType, tk: str, src: str, tgt: str) -> None:
        self.type_errors_intercepted += 1
        self._emit(
            "type_error_intercepted",
            {"src": src, "src_kind": sk, "relation": relation.value, "tgt": tgt, "tgt_kind": tk},
        )
        raise TypeConstraintError(
            f"Invalid edge in DualLayerGraphBackend: {sk} --{relation.value}--> {tk}",
            src_kind=sk,
            relation=relation.value,
            tgt_kind=tk,
        )

    def remove_edge(self, edge_id: str) -> bool:
        b1 = len(self.concept_graph.edges)
        b2 = len(self.proposition_graph.edges)
        self.concept_graph.edges = [e for e in self.concept_graph.edges if e.id != edge_id]
        self.proposition_graph.edges = [e for e in self.proposition_graph.edges if e.id != edge_id]
        return len(self.concept_graph.edges) < b1 or len(self.proposition_graph.edges) < b2

    def list_edges(self) -> List[EdgeView]:
        return [EdgeView(**e.dict()) for e in self.concept_graph.edges] + [
            EdgeView(**e.dict()) for e in self.proposition_graph.edges
        ]

    def get_node_kind(self, node_id: str) -> Optional[NodeKind]:
        if node_id in self.concept_graph.nodes:
            return NodeKind.TERM
        p = self.proposition_graph.nodes.get(node_id)
        if p:
            return NodeKind.COMBINATOR if p.kind == "combinator" else NodeKind.PROPOSITION
        return None

    def reify_concept_relation(self, edge_id: str) -> PropositionView:
        edge = next((e for e in self.concept_graph.edges if e.id == edge_id), None)
        if edge is None:
            raise KeyError(f"Concept edge not found: {edge_id}")
        pnode = self.bridge.reify_concept_relation(edge)
        self.reify_count += 1
        return self._to_prop_view(pnode)

    def _to_concept_view(self, node: ConceptNode) -> ConceptView:
        return ConceptView(
            id=node.id,
            label=node.primary_label,
            aliases=list(node.aliases),
            role=node.role,
            origin=node.origin,
            review_status=node.review_status,
            metadata=dict(node.metadata),
        )

    def _to_prop_view(self, node: PropositionNode) -> PropositionView:
        return PropositionView(
            id=node.id,
            text=node.text,
            subject_id=node.subject_ref.id if node.subject_ref else None,
            subject_ref_type=node.subject_ref.ref_type if node.subject_ref else "term",
            predicate=node.predicate,
            role=node.role,
            origin=node.origin,
            review_status=node.review_status,
            kind="combinator" if node.kind == "combinator" else "proposition",
            metadata=dict(node.metadata),
        )

    def to_snapshot(self) -> GraphSnapshot:
        return GraphSnapshot(
            backend="dual_layer",
            concepts=self.list_concepts(),
            propositions=self.list_propositions(),
            edges=self.list_edges(),
        )

    @classmethod
    def from_snapshot(
        cls,
        snapshot: GraphSnapshot,
        telemetry_hook: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> "DualLayerGraphBackend":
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
