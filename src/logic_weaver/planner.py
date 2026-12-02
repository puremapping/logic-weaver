"""Sentence Planner & Linear Exporter (Outline, Prose, YAML, JSON)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Literal, Set
from pydantic import BaseModel

from logic_weaver.backends.base import LogicGraphBackend
from logic_weaver.projector import ProjectedTree, TreeNode, project_tree


RELATION_ZH = {
    "therefore": "因此",
    "implies": "蕴涵",
    "iff": "当且仅当",
    "unless": "除非",
    "restricts": "限定",
    "subsumes": "包含",
    "equivalent": "等价于",
    "and": "并且",
    "or": "或者",
    "not": "并非",
}


class ExportResult(BaseModel):
    format: Literal["outline", "prose", "yaml", "json"]
    content: str
    node_spans: Dict[str, str]  # node_id -> rendered snippet for bidirectional hover highlight
    metrics: Dict[str, Any]


def _split_long_clause(sentence: str, max_len: int = 80) -> List[str]:
    """Ensure no continuous nested clause exceeds max_len characters."""
    if len(sentence) <= max_len:
        return [sentence]
    # Split on natural punctuation delimiters
    for sep in ("；", "。", "; ", "，但是", "，除非", "，因此", "，"):
        if sep in sentence:
            parts = [p.strip() for p in sentence.split(sep) if p.strip()]
            if len(parts) > 1:
                out: List[str] = []
                for idx, part in enumerate(parts):
                    if not part.endswith(("。", ".", "；", ";")):
                        part += "。"
                    out.extend(_split_long_clause(part, max_len=max_len))
                return out
    return [sentence]


def _to_yaml(obj: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(obj, dict):
        lines = []
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                lines.append(f"{pad}{k}:")
                lines.append(_to_yaml(v, indent + 1))
            else:
                lines.append(f"{pad}{k}: {json.dumps(v, ensure_ascii=False)}")
        return "\n".join(lines)
    if isinstance(obj, list):
        lines = []
        for item in obj:
            if isinstance(item, dict):
                first = True
                for k, v in item.items():
                    prefix = f"{pad}- " if first else f"{pad}  "
                    first = False
                    if isinstance(v, (dict, list)):
                        lines.append(f"{prefix}{k}:")
                        lines.append(_to_yaml(v, indent + 2))
                    else:
                        lines.append(f"{prefix}{k}: {json.dumps(v, ensure_ascii=False)}")
            else:
                lines.append(f"{pad}- {json.dumps(item, ensure_ascii=False)}")
        return "\n".join(lines)
    return f"{pad}{json.dumps(obj, ensure_ascii=False)}"


def export_linear(
    backend: LogicGraphBackend,
    root_id: Optional[str] = None,
    fmt: Literal["outline", "prose", "yaml", "json"] = "prose",
    direction: Literal["backward", "forward"] = "backward",
    ref_mode: Literal["pronoun", "anchor", "expand"] = "pronoun",
    show_origin: bool = False,
) -> ExportResult:
    tree: ProjectedTree = project_tree(backend, root_id=root_id, direction=direction, ref_mode=ref_mode)
    node_spans: Dict[str, str] = {}

    if fmt == "json":
        content = tree.json(indent=2, ensure_ascii=False)
        return ExportResult(
            format="json",
            content=content,
            node_spans={},
            metrics={"total_nodes": tree.total_nodes, "folded_hits": tree.folded_hits, "cycles_truncated": tree.cycles_truncated},
        )

    if fmt == "yaml":
        content = _to_yaml(json.loads(tree.json()))
        return ExportResult(
            format="yaml",
            content=content,
            node_spans={},
            metrics={"total_nodes": tree.total_nodes, "folded_hits": tree.folded_hits, "cycles_truncated": tree.cycles_truncated},
        )

    if fmt == "outline":
        lines: List[str] = []

        def walk_outline(node: TreeNode, depth: int) -> None:
            pad = "  " * depth
            rel_tag = f"[{node.relation_to_parent}] " if node.relation_to_parent else ""
            orig_tag = f" `{node.origin}`" if show_origin else ""
            suffix = ""
            if node.cycle_truncated:
                suffix = f" [CYCLE_TRUNCATED: {node.node_id}]"
            elif node.folded_ref:
                suffix = f" [REF:{node.folded_ref} -> {node.node_id}]"
            line_text = f"{rel_tag}{node.text}{orig_tag}{suffix}"
            lines.append(f"{pad}- {line_text}")
            node_spans[node.node_id] = node.text
            for ch in node.children:
                walk_outline(ch, depth + 1)

        walk_outline(tree.root, 0)
        return ExportResult(
            format="outline",
            content="\n".join(lines),
            node_spans=node_spans,
            metrics={"total_nodes": tree.total_nodes, "folded_hits": tree.folded_hits, "cycles_truncated": tree.cycles_truncated},
        )

    # fmt == "prose"
    sentences: List[str] = []
    seen_subjects: Set[str] = set()
    pronoun_replacements = 0
    seen_texts: Set[str] = set()
    redundant_sentences = 0

    def render_text_with_ref(node: TreeNode) -> str:
        nonlocal pronoun_replacements
        text = node.text.strip()
        if node.subject_label and ref_mode == "pronoun":
            subj = node.subject_label
            if subj in seen_subjects and subj in text and len(text) > len(subj) + 2:
                # Replace repeated subject with concise pronoun/reference
                text = text.replace(subj, "该主体", 1)
                pronoun_replacements += 1
            else:
                seen_subjects.add(subj)
        return text

    def walk_prose(node: TreeNode, depth: int) -> None:
        nonlocal redundant_sentences
        if node.cycle_truncated:
            sent = f"（注：节点「{node.text}」存在循环依赖，此处已截断。）"
            sentences.append(sent)
            node_spans[node.node_id] = sent
            return

        if node.folded_ref == "pronoun":
            sent = f"如前所述（{node.node_id}）。"
            sentences.append(sent)
            node_spans[node.node_id] = sent
            return
        if node.folded_ref == "anchor":
            sent = f"参见前文节点 [{node.node_id}]：{node.text}。"
            sentences.append(sent)
            node_spans[node.node_id] = sent
            return

        # Depth > 3 nesting control: break out into standalone paragraph/sentence
        rendered = render_text_with_ref(node)
        orig_tag = f"（来源：{node.origin}）" if show_origin else ""

        if node.children:
            # First emit children (supporting premises or downstream consequences)
            for ch in node.children:
                walk_prose(ch, depth + 1)

            if direction == "backward":
                rel_words = [RELATION_ZH.get(c.relation_to_parent or "therefore", "基于上述") for c in node.children]
                connector = rel_words[0] if len(set(rel_words)) == 1 else "综合上述条件"
                if "unless" in [c.relation_to_parent for c in node.children]:
                    raw = f"除非存在上述例外情形，否则{rendered}{orig_tag}。"
                else:
                    raw = f"{connector}，{rendered}{orig_tag}。"
            else:
                raw = f"{rendered}{orig_tag}。"
        else:
            prefix = "假设" if node.role == "assumption" else ("隐含前提：" if node.role == "implicit_premise" else "")
            if node.relation_to_parent == "unless":
                raw = f"例外条件：{rendered}{orig_tag}。"
            elif node.relation_to_parent == "restricts":
                raw = f"限定条件：{rendered}{orig_tag}。"
            else:
                raw = f"{prefix}{rendered}{orig_tag}。"

        for piece in _split_long_clause(raw, max_len=80):
            if piece in seen_texts:
                redundant_sentences += 1
            seen_texts.add(piece)
            sentences.append(piece)
            node_spans[node.node_id] = piece

    walk_prose(tree.root, 0)
    content = "\n".join(sentences)
    redundancy_ratio = round(redundant_sentences / max(1, len(sentences)), 3)
    return ExportResult(
        format="prose",
        content=content,
        node_spans=node_spans,
        metrics={
            "total_nodes": tree.total_nodes,
            "sentence_count": len(sentences),
            "folded_hits": tree.folded_hits,
            "pronoun_replacements": pronoun_replacements,
            "cycles_truncated": tree.cycles_truncated,
            "redundancy_ratio": redundancy_ratio,
        },
    )
