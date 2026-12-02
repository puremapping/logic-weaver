"""Unit tests for Milestone 1: Dual Backends, Lossless Conversion, Validator, Projector & Planner."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from logic_weaver.backends import (
    DualLayerGraphBackend,
    TypeConstraintError,
    UnifiedGraphBackend,
    convert_backend,
)
from logic_weaver.models import OriginType, RelationType, RoleType
from logic_weaver.planner import export_linear
from logic_weaver.projector import project_tree
from logic_weaver.validator import validate_backend


class TestCoreEngine(unittest.TestCase):
    def _build_sample(self, backend):
        c1 = backend.add_concept("电网系统", aliases=["电网", "供电网络"])
        c2 = backend.add_concept("城市供电", aliases=["市区供电"])
        e_sub = backend.add_edge(c1.id, RelationType.SUBSUMES, c2.id)

        p1 = backend.add_proposition(
            "电网系统正常运行", subject_id=c1.id, role=RoleType.PREMISE
        )
        p2 = backend.add_proposition(
            "城市供电保持稳定", subject_id=c2.id, role=RoleType.CONCLUSION
        )
        p_exc = backend.add_proposition(
            "发生极端雷暴导致主变电站跳闸",
            subject_id=p1.id,
            subject_ref_type="prop",
            role=RoleType.ASSUMPTION,
            origin=OriginType.LLM_INFERRED,
        )
        backend.add_edge(p1.id, RelationType.THEREFORE, p2.id)
        backend.add_edge(p_exc.id, RelationType.UNLESS, p2.id)
        return c1, c2, e_sub, p1, p2, p_exc

    def test_type_matrix_interception(self):
        for cls in (UnifiedGraphBackend, DualLayerGraphBackend):
            b = cls()
            c1 = b.add_concept("概念A")
            c2 = b.add_concept("概念B")
            with self.assertRaises(TypeConstraintError):
                b.add_edge(c1.id, RelationType.THEREFORE, c2.id)
            self.assertEqual(b.type_errors_intercepted, 1)

    def test_lossless_bidirectional_conversion(self):
        u = UnifiedGraphBackend()
        self._build_sample(u)
        d = convert_backend(u, "dual_layer")
        u2 = convert_backend(d, "unified")

        self.assertEqual(len(u.list_concepts()), len(d.list_concepts()))
        self.assertEqual(len(u.list_propositions()), len(d.list_propositions()))
        self.assertEqual(len(u.list_edges()), len(d.list_edges()))
        self.assertEqual(
            export_linear(u, fmt="outline").content,
            export_linear(d, fmt="outline").content,
        )
        self.assertEqual(
            export_linear(u, fmt="prose").content,
            export_linear(u2, fmt="prose").content,
        )

    def test_reify_concept_relation(self):
        d = DualLayerGraphBackend()
        _, _, e_sub, _, _, _ = self._build_sample(d)
        axiom = d.reify_concept_relation(e_sub.id)
        self.assertEqual(axiom.role, RoleType.AXIOM)
        self.assertEqual(axiom.origin, OriginType.REIFIED)

    def test_validator_speed_and_cycle(self):
        u = UnifiedGraphBackend()
        p1 = u.add_proposition("命题1", role=RoleType.PREMISE)
        p2 = u.add_proposition("命题2", role=RoleType.CONCLUSION)
        u.add_edge(p1.id, RelationType.IMPLIES, p2.id)
        u.add_edge(p2.id, RelationType.IMPLIES, p1.id)
        report = validate_backend(u)
        self.assertLess(report.latency_ms, 50.0)
        codes = {diag.code.value for diag in report.diagnostics}
        self.assertIn("CYCLE_DETECTED", codes)

    def test_sentence_length_and_folding(self):
        d = DualLayerGraphBackend()
        c1, _, _, p1, p2, _ = self._build_sample(d)
        p3 = d.add_proposition("电网系统需要定期巡检", subject_id=c1.id, role=RoleType.PREMISE)
        d.add_edge(p3.id, RelationType.THEREFORE, p1.id)
        res = export_linear(d, root_id=p2.id, fmt="prose", ref_mode="pronoun")
        for line in res.content.splitlines():
            self.assertLessEqual(len(line), 80)
        self.assertGreaterEqual(res.metrics["sentence_count"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
