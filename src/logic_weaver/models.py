"""Core symmetric vocabulary, canonical views, and patch schemas for LogicWeaver v3."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class RelationType(str, Enum):
    THEREFORE = "therefore"
    IMPLIES = "implies"
    IFF = "iff"
    UNLESS = "unless"
    RESTRICTS = "restricts"
    SUBSUMES = "subsumes"
    EQUIVALENT = "equivalent"
    AND = "and"
    OR = "or"
    NOT = "not"


CONCEPT_RELATIONS = {
    RelationType.SUBSUMES,
    RelationType.RESTRICTS,
    RelationType.EQUIVALENT,
}

PROPOSITION_RELATIONS = {
    RelationType.THEREFORE,
    RelationType.IMPLIES,
    RelationType.IFF,
    RelationType.UNLESS,
    RelationType.RESTRICTS,
    RelationType.AND,
    RelationType.OR,
    RelationType.NOT,
}


class RoleType(str, Enum):
    AXIOM = "axiom"
    PREMISE = "premise"
    IMPLICIT_PREMISE = "implicit_premise"
    ASSUMPTION = "assumption"
    LEMMA = "lemma"
    CONCLUSION = "conclusion"
    COMBINATOR = "combinator"
    ENTITY = "entity"
    EVENT = "event"


class OriginType(str, Enum):
    EXTRACTED = "extracted"
    REIFIED = "reified"
    LLM_INFERRED = "llm_inferred"
    USER_EDITED = "user_edited"


class ReviewStatus(str, Enum):
    APPROVED = "approved"
    PENDING_REVIEW = "pending_review"
    REJECTED = "rejected"


class NodeKind(str, Enum):
    TERM = "term"
    PROPOSITION = "proposition"
    COMBINATOR = "combinator"


class SubjectRef(BaseModel):
    """Explicit reference to either a concept term or a nominalized proposition."""

    ref_type: Literal["term", "prop"] = "term"
    id: str


class ConceptView(BaseModel):
    id: str
    label: str
    aliases: List[str] = Field(default_factory=list)
    role: RoleType = RoleType.ENTITY
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


class PropositionView(BaseModel):
    id: str
    text: str
    subject_id: Optional[str] = None
    subject_ref_type: Literal["term", "prop"] = "term"
    predicate: str = ""
    role: RoleType = RoleType.PREMISE
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    kind: Literal["proposition", "combinator"] = "proposition"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class EdgeView(BaseModel):
    id: str
    src: str
    relation: RelationType
    tgt: str
    origin: OriginType = OriginType.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.APPROVED
    metadata: Dict[str, Any] = Field(default_factory=dict)


class GraphSnapshot(BaseModel):
    """Backend-agnostic canonical snapshot used for lossless A/B conversion & diffing."""

    backend: Literal["unified", "dual_layer"]
    concepts: List[ConceptView] = Field(default_factory=list)
    propositions: List[PropositionView] = Field(default_factory=list)
    edges: List[EdgeView] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DiagnosticCode(str, Enum):
    NO_PREMISE_CONCLUSION = "NO_PREMISE_CONCLUSION"
    CYCLE_DETECTED = "CYCLE_DETECTED"
    DANGLING_REFERENCE = "DANGLING_REFERENCE"
    ISOLATED_NODE = "ISOLATED_NODE"
    TYPE_CONSTRAINT_ERROR = "TYPE_CONSTRAINT_ERROR"
    PENDING_REVIEW = "PENDING_REVIEW"


class DiagnosticItem(BaseModel):
    code: DiagnosticCode
    severity: Literal["error", "warning", "info"]
    node_id: Optional[str] = None
    edge_id: Optional[str] = None
    message: str


class ValidationReport(BaseModel):
    valid: bool
    latency_ms: float
    diagnostics: List[DiagnosticItem] = Field(default_factory=list)
    counts: Dict[str, int] = Field(default_factory=dict)


class PatchConcept(BaseModel):
    id: Optional[str] = None
    label: str
    aliases: List[str] = Field(default_factory=list)
    role: RoleType = RoleType.ENTITY


class PatchProposition(BaseModel):
    id: Optional[str] = None
    text: str
    subject_id: Optional[str] = None
    subject_label: Optional[str] = None
    subject_ref_type: Literal["term", "prop"] = "term"
    predicate: str = ""
    role: RoleType = RoleType.PREMISE
    origin: OriginType = OriginType.EXTRACTED
    kind: Literal["proposition", "combinator"] = "proposition"


class PatchEdge(BaseModel):
    id: Optional[str] = None
    src: str
    relation: RelationType
    tgt: str
    origin: OriginType = OriginType.EXTRACTED


class LogicPatch(BaseModel):
    concepts: List[PatchConcept] = Field(default_factory=list)
    propositions: List[PatchProposition] = Field(default_factory=list)
    edges: List[PatchEdge] = Field(default_factory=list)
