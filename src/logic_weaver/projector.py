"""Tree projection engine: backward/forward projection, shared-node folding, cycle truncation."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional, Set
from pydantic import BaseModel, Field

from logic_weaver.backends.base import LogicGraphBackend
from logic_weaver.models import OriginType, RelationType, RoleType


class TreeNode(BaseModel):
    node_id: str
    text: str
    role: str
    origin: str
    relation_to_parent: Optional[str] = None
    subject_label: Optional[str] = None
    subject_aliases: List[str] = Field(default_factory=list)
    folded_ref: Optional[str] = None  # e.g. "pronoun" / "anchor" when already expanded
    cycle_truncated: bool = False
    depth: int = 0
    children: List["TreeNode"] = Field(default_factory=list)


TreeNode.update_forward_refs()


class ProjectedTree(BaseModel):
    root: TreeNode
    direction: Literal["backward", "forward"]
    ref_mode: Literal["pronoun", "anchor", "expand"]
    total_nodes: int
    folded_hits: int
    cycles_truncated: int


def project_tree(
    backend: LogicGraphBackend,
    root_id: Optional[str] = None,
    direction: Literal["backward", "forward"] = "backward",
    ref_mode: Literal["pronoun", "anchor", "expand"] = "pronoun",
) -> ProjectedTree:
    props = {p.id: p for p in backend.list_propositions()}
    concepts = {c.id: c for c in backend.list_concepts()}
    edges = backend.list_edges()

    if not props:
        empty = TreeNode(node_id="empty", text="(empty graph)", role="premise", origin="extracted")
        return ProjectedTree(
            root=empty, direction=direction, ref_mode=ref_mode,
            total_nodes=0, folded_hits=0, cycles_truncated=0,
        )

    if root_id is None or root_id not in props:
        # Pick first conclusion, else last proposition
        conclusions = [p.id for p in props.values() if p.role == RoleType.CONCLUSION]
        root_id = conclusions[0] if conclusions else list(props.keys())[-1]

    expanded_once: Set[str] = set()
    stats = {"total": 0, "folded": 0, "cycles": 0}

    def get_subject_info(subj_id: Optional[str]) -> tuple[Optional[str], List[str]]:
        if not subj_id:
            return None, []
        if subj_id in concepts:
            c = concepts[subj_id]
            return c.label, c.aliases
        if subj_id in props:
            return props[subj_id].text, []
        return None, []

    def build_node(nid: str, rel: Optional[str], depth: int, path: Set[str]) -> TreeNode:
        stats["total"] += 1
        p = props.get(nid)
        c = concepts.get(nid)
        text = p.text if p else (c.label if c else nid)
        role = p.role.value if p else (c.role.value if c else "entity")
        origin = p.origin.value if p else (c.origin.value if c else OriginType.EXTRACTED.value)
        subj_label, subj_aliases = get_subject_info(p.subject_id if p else None)

        if nid in path:
            stats["cycles"] += 1
            return TreeNode(
                node_id=nid,
                text=text,
                role=role,
                origin=origin,
                relation_to_parent=rel,
                subject_label=subj_label,
                subject_aliases=subj_aliases,
                cycle_truncated=True,
                depth=depth,
            )

        if ref_mode != "expand" and nid in expanded_once:
            stats["folded"] += 1
            return TreeNode(
                node_id=nid,
                text=text,
                role=role,
                origin=origin,
                relation_to_parent=rel,
                subject_label=subj_label,
                subject_aliases=subj_aliases,
                folded_ref=ref_mode,
                depth=depth,
            )

        expanded_once.add(nid)
        next_path = set(path) | {nid}

        children: List[TreeNode] = []
        if direction == "backward":
            # Children are incoming premises / exceptions / restrictions
            rel_edges = [e for e in edges if e.tgt == nid]
            for e in rel_edges:
                children.append(build_node(e.src, e.relation.value, depth + 1, next_path))
        else:
            # Forward: children are outgoing conclusions / implications
            rel_edges = [e for e in edges if e.src == nid]
            for e in rel_edges:
                children.append(build_node(e.tgt, e.relation.value, depth + 1, next_path))

        return TreeNode(
            node_id=nid,
            text=text,
            role=role,
            origin=origin,
            relation_to_parent=rel,
            subject_label=subj_label,
            subject_aliases=subj_aliases,
            depth=depth,
            children=children,
        )

    root_node = build_node(root_id, None, 0, set())
    return ProjectedTree(
        root=root_node,
        direction=direction,
        ref_mode=ref_mode,
        total_nodes=stats["total"],
        folded_hits=stats["folded"],
        cycles_truncated=stats["cycles"],
    )
