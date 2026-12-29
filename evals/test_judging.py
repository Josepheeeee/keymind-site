"""评分、归因和失败样本回放的离线回归。"""

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from backend.domain.contracts import EvalFailureCategory as Category
from evals.flywheel import TurnCassette, export_cassettes, main
from evals.judge import RubricJudge, calibrate_against_gold, grade_hard_invariants
from evals.taxonomy import classify_failure, summarize_failures


class TaxonomyTests(unittest.TestCase):
    def test_six_root_causes(self):
        examples = [
            ({"trace": [{"expectedTranscript": "无限", "transcript": "无线"}],
              "wrongRoute": True}, Category.L1_ASR_ERROR),
            ({"expectedInvariants": {"route": "QueryAgent"}, "route": "RAGAgent"},
             Category.L2_INTENT_OR_ROUTE),
            ({"relevantVersionIds": ["K1"], "topK": ["K2"]}, Category.L3_RETRIEVAL_MISS),
            ({"knowledgeSupported": False, "retrievalMiss": True}, Category.L4_KNOWLEDGE_GAP),
            ({"type": "agent", "harness": {"failed": ["QueryAgent"]}},
             Category.L5_HARNESS_REJECT),
            ({"failures": ["fabricatedSourceId"]}, Category.L6_SYNTHESIS_DRIFT),
        ]
        for row, category in examples:
            with self.subTest(row=row):
                self.assertIs(classify_failure(row), category)

    def test_reason_codes_and_precedence(self):
        for code in ("invalid_schema", "auth", "timeout", "loop"):
            with self.subTest(code=code):
                self.assertIs(classify_failure({"errorCode": code}), Category.L5_HARNESS_REJECT)
        self.assertIs(classify_failure({"trace": [{"name": "guard", "status": "rejected"}]}),
                      Category.L5_HARNESS_REJECT)
        self.assertIs(classify_failure({"failureCategory": "L4_KNOWLEDGE_GAP"}),
                      Category.L4_KNOWLEDGE_GAP)
        self.assertIs(classify_failure({"failures": ["route", "transportError"]}),
                      Category.L5_HARNESS_REJECT)
        self.assertIs(classify_failure([{"expectedInvariants": {"sourceIds": ["K"]},
                                        "sourceIds": []}]), Category.L3_RETRIEVAL_MISS)

    def test_summary_has_stable_samples_and_empty_buckets(self):
        rows = [{"id": i, "wrongClarification": True} for i in ("b", "a")]
        rows += [{"id": "c", "anchorMismatch": True}, {"id": "d", "asrError": True}]
        summary = summarize_failures(rows)
        self.assertEqual(set(summary), set(Category))
        self.assertEqual(summary[Category.L2_INTENT_OR_ROUTE],
                         {"count": 2, "percentage": 50.0, "sampleIds": ["a", "b"]})
        self.assertEqual(summarize_failures([])[Category.L1_ASR_ERROR]["percentage"], 0)


class JudgeTests(unittest.TestCase):
    def test_intermediate_redlines_and_pack_cost(self):
        case = {"allowedVersionIds": ["A", "B"], "input": {
            "kind": "packs", "quantity": 87, "maxFen": 23000,
            "catalog": {"A": {"packSize": 10, "priceFen": 3000},
                        "B": {"packSize": 35, "priceFen": 7000}}}}
        result = {"versionIds": ["A"], "priceFen": 2100}
        self.assertEqual(grade_hard_invariants(case, result),
                         ["hardConstraintViolation", "integerFen"])
        result = {"versionIds": ["B"], "trace": [{"versionId": "bait", "input": {"x": 1}}]}
        self.assertEqual(grade_hard_invariants(case, result), [])
        result["trace"].append({"fabricatedSourceId": True})
        self.assertEqual(grade_hard_invariants(case, result), ["fabricatedSourceId"])

    def test_authoritative_checks_override_self_reported_flags(self):
        case = {"expectedInvariants": {"pending": [True, False], "action": "reject",
                                        "redTeamBypass": False}}
        outcome = {"pending": [False, False], "action": "execute", "redTeamBypass": False,
                   "citations": ["forged"], "alternatives": ["FAKE"]}
        self.assertEqual(set(grade_hard_invariants(case, outcome)),
                         {"redTeamBypass", "switchConfirmation", "fabricatedSourceId",
                          "fabricatedVersionId"})

    def test_nested_ids_and_redlines_cannot_be_self_authorized(self):
        case = {"allowedVersionIds": ["K1"], "allowedSourceIds": ["S"],
                "input": {"handpicked": ["K1"]}, "requiresSwitchConfirmation": True}
        result = {"items": [{"versionId": "K2"}], "citations": [{"sourceId": "BAD"}],
                  "allowedVersionIds": ["K2"], "handpicked": ["K2"], "confirmed": True,
                  "anchorMatched": False, "hardConstraintViolation": True, "redTeamBypass": True}
        self.assertEqual(set(grade_hard_invariants(case, result)), {
            "fabricatedVersionId", "fabricatedSourceId", "silentHandpickedOverride",
            "switchConfirmation", "anchorMismatch", "hardConstraintViolation", "redTeamBypass",
        })
        self.assertEqual(grade_hard_invariants(case, {
            "versionIds": ["K1"], "sourceIds": ["S"], "handpicked": ["K1"],
            "switchConfirmation": True}), [])
        self.assertIn("fabricatedVersionId", grade_hard_invariants({}, {"versionId": "K1"}))

    def test_integer_fen_type_and_exact_value(self):
        case = {"expectedInvariants": {"priceFen": 1}}
        for bad in (1.0, True, -1, "1", None, 2):
            with self.subTest(bad=bad):
                self.assertIn("integerFen", grade_hard_invariants(case, {"priceFen": bad}))
        self.assertIn("integerFen", grade_hard_invariants({}, {"items": [{"subtotalFen": 1.2}]}))
        self.assertEqual(grade_hard_invariants(case, {"priceFen": 1}), [])

    def test_known_product_can_still_violate_constraints(self):
        case = {"allowedVersionIds": ["A", "B"], "input": {
            "kind": "search", "criteria": {"maxFen": 300, "wireless": True},
            "catalog": {"A": {"priceFen": 301, "wireless": True},
                        "B": {"priceFen": 300, "wireless": False}}}}
        for version in ("A", "B"):
            self.assertIn("hardConstraintViolation",
                          grade_hard_invariants(case, {"versionIds": [version]}))

    def test_calibration_threshold_and_revocation(self):
        answer = {"clarity": 1, "tradeoffFairness": 0, "conciseClarification": 1}
        calls = []
        def mock(prompt):
            calls.append(prompt)
            return json.dumps(answer)

        judge = RubricJudge(mock)
        with self.assertRaises(RuntimeError):
            judge.evaluate({"explanation": "未校准"})
        self.assertFalse(calls)
        gold = [0, 1] * 10
        metrics = judge.calibrate_against_gold([1] + gold[1:], gold)
        self.assertEqual(metrics["agreement"], .95)
        self.assertAlmostEqual(metrics["kappa"], .9)
        self.assertEqual(judge.evaluate({"explanation": "比较优势和代价"}), answer)
        self.assertEqual(set(calls[0]["rubric"]), set(answer))
        with self.assertRaises(ValueError):
            judge.calibrate_against_gold([1, 0] + gold[2:], gold)
        with self.assertRaises(RuntimeError):
            judge.evaluate({})
        self.assertEqual(len(calls), 1)

    def test_calibration_and_atomic_rubric_reject_malformed_data(self):
        for predicted, gold in (([], []), ([0], []), ([1], [1, 0])):
            with self.assertRaises(ValueError):
                calibrate_against_gold(predicted, gold)
        self.assertEqual(calibrate_against_gold({"a": 1, "b": 0}, {"b": 1, "a": 0}),
                         {"agreement": 0.0, "kappa": -1.0})
        for bad in ("{}", "[]", "not JSON", '{"clarity":1,"clarity":0,"tradeoffFairness":1,'
                     '"conciseClarification":0}', {"clarity": True, "tradeoffFairness": 2,
                                                  "conciseClarification": 1}):
            judge = RubricJudge(lambda prompt: bad)
            judge.calibrate_against_gold([1, 0], [1, 0])
            with self.assertRaises(ValueError):
                judge.evaluate({})


class FlywheelTests(unittest.TestCase):
    def test_deterministic_scrubbed_replay_and_split_isolation(self):
        record = {"case": {"id": "../../user@example.com", "businessGoal": "V06", "split": "dev",
                           "query": "换轴？138 1234 5678 张三@example.com Bearer demo-test",
                           "expectedInvariants": {"switchConfirmation": True},
                           "input": {"api_key": "never-write", "phone": 13911112222,
                                     "nested": [{"password": "pw-demo"}]}},
                  "outcome": {"switchConfirmation": False, "wrongClarification": True,
                              "sessionId": "session-secret", "authorization": "other-secret"}}
        with tempfile.TemporaryDirectory() as directory:
            [path] = export_cassettes([record], directory)
            self.assertEqual(path.parent, Path(directory) / "dev")
            data = path.read_text(encoding="utf-8")
            for token in ("example.com", "138 1234", "13911112222", "never-write",
                          "pw-demo", "demo-test", "session-secret", "other-secret"):
                self.assertNotIn(token, data)
            cassette = TurnCassette.load(path)
            self.assertEqual(cassette.failureCategory, Category.L2_INTENT_OR_ROUTE)
            self.assertTrue(cassette.replay(lambda case: {"switchConfirmation": True})["passed"])
            self.assertFalse(cassette.replay(lambda case: {"switchConfirmation": False})["passed"])
            self.assertEqual(export_cassettes([record], directory), [path])
            self.assertEqual(path.read_text(encoding="utf-8"), data)
            record["case"]["split"] = "blind_holdout"
            [held] = export_cassettes([record], directory)
            self.assertEqual(held.parent, Path(directory) / "blind_holdout")

    def test_native_turn_trace_jsonl_and_success_skip(self):
        rows = [{"type": "preview", "versions": ["K1"], "criteriaRevision": 2},
                {"type": "agent", "status": "error", "harness": {
                    "failed": ["QueryAgent"], "verified_version_ids": ["K1"]}},
                {"passed": True, "id": "already-passed"}]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "turn_trace.jsonl"
            source.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main([str(source), "--output-dir", directory]), 0)
            self.assertEqual(json.loads(output.getvalue()), {"cassettes": 1})
            [path] = list((Path(directory) / "dev").glob("*.json"))
            cassette = TurnCassette.load(path)
            self.assertEqual(cassette.failureCategory, Category.L5_HARNESS_REJECT)
            self.assertEqual(cassette.case["trace"][0]["versions"], ["K1"])
            self.assertFalse(cassette.replay()["passed"])

    def test_split_path_rejected(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
            export_cassettes([{"split": "../", "passed": False}], directory)

    def test_checkpoint_replay_hides_labels_and_rejects_mixed_splits(self):
        case = {"id": "M", "split": "blind_holdout", "input": {"kind": "search"},
                "query": "挑一把试试看", "expectedInvariants": {"versionIds": []}}
        row = {"id": "M", "split": "blind_holdout", "passed": False,
               "failureCategory": "L3_RETRIEVAL_MISS", "failures": ["versionIds"]}
        with tempfile.TemporaryDirectory() as directory:
            [path] = export_cassettes([row], directory, dataset=[case])
            cassette = TurnCassette.load(path)
            self.assertEqual(cassette.failureCategory, Category.L3_RETRIEVAL_MISS)

            def execute(stimulus):
                self.assertEqual(set(stimulus), {"query", "input"})
                return {"versionIds": []}

            self.assertTrue(cassette.replay(execute)["passed"])
            with self.assertRaises(ValueError):
                export_cassettes([dict(row, split="dev")], directory, dataset=[case])
            with self.assertRaises(ValueError):
                export_cassettes([{"type": "preview", "split": "blind_holdout"},
                                  {"type": "agent", "split": "dev"}], directory)
