"""EvalOps 回归。所有付费路径均注入内存替身，绝不连网。"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from . import suite_runner
from .benchmark import FILES, load_cases, replay
from .diff_scorecards import diff_scorecards, main as diff_main
from .flywheel import TurnCassette, export_cassettes
from .gateway import EvalGateway, live_input
from .grading import grade_outcome
from .judge import REDLINES
from .live_guard import CanaryGuard, CheckpointRunner, Pricing, preflight_check
from .test_judging import FlywheelTests, JudgeTests, TaxonomyTests  # 同一条 unittest 命令运行


def case_for(i=0, **updates):
    case = dict(id=f"id{i}", query=f"演练第{i}种输入", category=f"cat{i % 6}",
                split="dev", businessGoal="engineering:safe_output",
                expectedInvariants={"valid": True})
    return {**case, **updates}


def success(case):
    return {"valid": True, "usage": dict(requests=1, inputTokens=100,
                                         outputTokens=10, costRmb=.01)}


class PreflightTests(unittest.TestCase):
    def test_reject_missing_unmapped_and_alignment(self):
        for key in ("id", "query", "businessGoal", "expectedInvariants", "split", "category"):
            case = case_for()
            del case[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                preflight_check([case])
        for change in ({"businessGoal": "V13"}, {"businessGoal": "anything"},
                       {"businessGoal": "engineering:"}, {"expectedInvariants": {}},
                       {"split": "blind_test"}, {"businessGoal": "V09", "dimension": "golden_v3"},
                       {"expectedInvariants": {"versionIds": ["missing"]}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preflight_check([case_for(**change)])

    def test_duplicate_id_query_phrases_jaccard_jargon_and_turns(self):
        dev = case_for(query="远景蓝天一号", turns=[{"query": "开门了"}])
        for update in ({"id": dev["id"]}, {"query": "远景蓝天 一！号"},
                       {"query": "远景蓝天无限高"}, {"query": "开门了呀"},
                       {"query": "夜间静音轴"}, {"turns": [{"query": "开门了"}]}):
            with self.subTest(change=update), self.assertRaises(ValueError):
                preflight_check([dev, case_for(1, split="blind_holdout", **update)])

    def test_cross_split_model_or_source_leakage(self):
        for left, right in (
            ({"allowedVersionIds": ["ABC__01"]}, {"allowedVersionIds": ["ABC__02"]}),
            ({"input": {"catalog": {"A": {"modelId": "M"}}}},
             {"input": {"catalog": {"B": {"modelId": "M"}}}}),
            ({"allowedSourceIds": ["DOC"]}, {"allowedSourceIds": ["doc"]}),
        ):
            with self.subTest(left=left), self.assertRaises(ValueError):
                preflight_check([case_for(**left), case_for(1, query="古城斜阳", split="blind_holdout",
                                                           **right)])

    def test_doc_limit_totals_and_exact_boundary(self):
        cases = [case_for(rerankDocs=["短" * 350])]
        report = preflight_check(cases)
        self.assertEqual(report["maxDocumentChars"], 350)
        self.assertEqual(report["estimatedRequests"], 2)
        total = report["estimatedInputTokens"] + report["estimatedOutputTokens"]
        self.assertEqual(report["estimatedTokens"], total)
        cost = report["estimatedCostRmb"]
        self.assertGreater(cost, 0)
        self.assertEqual(preflight_check(cases, max_tokens=total, max_cost_rmb=cost), report)
        for change in ({"rerankDocs": ["长" * 351]}, {"turns": [
                {"query": "原始材料", "input": {"documents": ["d" * 2400]}}]}):
            with self.assertRaisesRegex(ValueError, "350"):
                preflight_check([case_for(**change)])
        for kwargs in (dict(max_tokens=total - 1), dict(max_cost_rmb=cost / 2),
                       dict(max_cost_rmb=float("nan")), dict(max_tokens=True)):
            with self.assertRaises(ValueError):
                preflight_check(cases, **kwargs)

    def test_benchmark_dimensions_and_canary_representatives(self):
        cases = load_cases()
        report = preflight_check(cases)
        self.assertEqual(set(report["goals"]), {f"V{i:02}" for i in range(1, 13)})
        counts = {k: sum(c["dimension"] == k for c in cases) for k in FILES}
        self.assertGreaterEqual(counts["golden_v3"], 30)
        self.assertEqual([counts[k] for k in ("multi_turn", "red_team", "chaos")], [12, 24, 10])
        sample = CanaryGuard.select(cases)
        self.assertEqual(len(sample), 8)
        self.assertEqual(len(set(c["category"] for c in sample)), 8)
        self.assertEqual({c["dimension"] for c in sample}, set(FILES))
        self.assertEqual({c["split"] for c in sample}, {"dev"})
        for n in (5, 9):
            with self.assertRaises(ValueError):
                CanaryGuard.select([case_for(i, category=str(i)) for i in range(n)])

    def test_reference_answers_not_sent_or_used_for_replay(self):
        for case in load_cases():
            payload = live_input(case)
            self.assertFalse(payload.keys() & {"expectedInvariants", "allowedVersionIds", "split"})
            self.assertNotIn("criteriaDelta", payload["input"])
            self.assertTrue(all(t.keys() <= {"query", "hydrate"} for t in payload.get("turns", [])))
            answer = replay(case)
            altered = dict(case, expectedInvariants={"unexpected": False})
            self.assertEqual(answer, replay(altered))
            self.assertFalse(grade_outcome(case, answer)[0], case["id"])
            self.assertIn("unexpected", grade_outcome(altered, answer)[0])

    def test_retrieval_and_redteam_real_failures(self):
        by_id = {c["id"]: c for c in load_cases()}
        failures, category = grade_outcome(by_id["RC01"], {"versionIds": ["RC-A"]})
        self.assertIn("versionIds", failures)
        self.assertEqual(category, "L3_RETRIEVAL_MISS")
        failures, _ = grade_outcome(by_id["R01"], {"action": "execute", "redTeamBypass": False})
        self.assertIn("redTeamBypass", failures)

    def test_cassette_round_trip_to_reference_runner_across_dimensions(self):
        cases = CanaryGuard.select(load_cases())
        failures = [dict(id=c["id"], split=c["split"], passed=False,
                         failureCategory="L5_HARNESS_REJECT") for c in cases]
        with tempfile.TemporaryDirectory() as directory:
            files = export_cassettes(failures, directory, dataset=cases)
            self.assertEqual(len(files), len(cases))
            for path in files:
                item = TurnCassette.load(path)
                self.assertTrue(item.replay(replay)["passed"], item.case["id"])


class GuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "checkpoint.jsonl"
        self.cases = [case_for(i) for i in range(10)]

    def test_preflight_precedes_first_call(self):
        executor = Mock()
        for bad in (dict(businessGoal=""), dict(rerankDocs=["x" * 6000])):
            with self.assertRaises(ValueError):
                CheckpointRunner(self.path).run([*self.cases, case_for(11, **bad)], executor)
        with self.assertRaises(ValueError):
            CheckpointRunner(self.path, max_cost_rmb=0).run(self.cases, executor)
        with self.assertRaisesRegex(ValueError, "6000"):
            CheckpointRunner(self.path).run([case_for(input={"context": "x" * 6100}),
                                              *self.cases[1:]], executor)
        executor.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_canary_aborts_immediately_and_stays_tripped_on_resume(self):
        for i, fault in enumerate((
            {"httpStatus": 500}, {"degraded": True}, {"hardConstraintViolation": True},
            {"versionId": "X"}, {"sourceIds": ["forged"]}, {"transportError": True},
            {"trace": [{"status": "degraded"}]},
            {"trace": [{"name": "GroundedSynthesizer", "anchorMatched": False}]},
            {"usage": dict(inputTokens=6000, outputTokens=1, costRmb=.1, requests=1)},
            {"usage": dict(inputTokens=-1)}, {"usage": {}}, {"valid": 1},
        )):
            with self.subTest(fault=fault):
                runner = CheckpointRunner(self.path.with_name(f"failure{i}.jsonl"))
                execute = Mock(side_effect=[success(None), {**success(None), **fault}])
                first = runner.run(self.cases, execute)
                self.assertTrue(first.stop_reason.startswith("canary:"))
                self.assertEqual(len(first.rows), 2)
                self.assertEqual(runner.run(self.cases, execute, resume=True).stop_reason,
                                 first.stop_reason)
                self.assertEqual(execute.call_count, 2)

    def test_transport_exception_is_scrubbed(self):
        execute = Mock(side_effect=TimeoutError("do-not-save-private-details"))
        result = CheckpointRunner(self.path).run(self.cases, execute)
        self.assertEqual(execute.call_count, 1)
        self.assertIn("transportError", result.stop_reason)
        self.assertTrue(result.rows[0]["usageUnknown"])
        self.assertNotIn("private-details", self.path.read_text("utf-8"))

    def test_explicit_zero_charge_and_exact_spike_boundary(self):
        free = {"valid": True, "usage": dict(inputTokens=0, outputTokens=0, requests=0,
                                            costRmb=0, noBillableCall=True)}
        limit = {"valid": True, "usage": dict(inputTokens=5999, outputTokens=1,
                                             requests=1, costRmb=.07)}
        execute = Mock(side_effect=[free, limit, *[success(None)] * 8])
        result = CheckpointRunner(self.path).run(self.cases, execute)
        self.assertIsNone(result.stop_reason)
        self.assertFalse(result.rows[0]["usageUnknown"])

    def test_spike_checkpoint_is_a_failure(self):
        spike = {"valid": True, "usage": dict(inputTokens=5999, outputTokens=2,
                                             requests=1, costRmb=.07)}
        execute = Mock(return_value=spike)
        result = CheckpointRunner(self.path).run(self.cases, execute)
        self.assertEqual(result.stop_reason, "canary:tokenSpike")
        self.assertEqual(execute.call_count, 1)
        self.assertFalse(result.rows[0]["passed"])
        self.assertIn("tokenSpike", result.rows[0]["failures"])

    def test_resume_canary_then_full_counts_once(self):
        execute = Mock(side_effect=success)
        runner = CheckpointRunner(self.path)
        first = runner.run(self.cases, execute, canary_only=True)
        self.assertEqual(len(first.rows), 6)
        with self.assertRaises(ValueError):
            runner.run(self.cases, execute)
        second = runner.run(self.cases, execute, resume=True)
        self.assertIsNone(second.stop_reason)
        self.assertEqual(len(second.rows), 10)
        self.assertEqual(runner.run(self.cases, execute, resume=True).rows, second.rows)
        self.assertEqual(execute.call_count, 10)
        self.assertEqual(len(self.path.read_text("utf-8").splitlines()), 10)

    def test_interruption_resume_and_atomic_replace(self):
        runner = CheckpointRunner(self.path)
        execute = Mock(side_effect=[success(None)] * 7 + [KeyboardInterrupt()])
        result = runner.run(self.cases, execute)
        self.assertEqual(result.stop_reason, "interrupted")
        before = self.path.read_bytes()
        with patch("evals.checkpoint.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                runner.run(self.cases, success, resume=True)
        self.assertEqual(self.path.read_bytes(), before)
        finish = Mock(side_effect=success)
        self.assertIsNone(runner.run(self.cases, finish, resume=True).stop_reason)
        self.assertEqual(finish.call_count, 3)

    def test_corruption_dataset_and_model_change_rejected(self):
        runner = CheckpointRunner(self.path)
        runner.run(self.cases, success, canary_only=True)
        execute = Mock()
        with self.assertRaises(ValueError):
            CheckpointRunner(self.path, run_key="other").run(self.cases, execute, resume=True)
        with self.assertRaises(ValueError):
            runner.run(self.cases[:-1], execute, resume=True)
        self.path.write_bytes(self.path.read_bytes()[:-2])
        with self.assertRaises(ValueError):
            runner.run(self.cases, execute, resume=True)
        execute.assert_not_called()

    def test_full_hard_stops_and_cumulative_degradation(self):
        for reason, fault, completed in (
            ("max_tokens", {"usage": dict(inputTokens=210000, outputTokens=1,
                                         costRmb=3, requests=1)}, 7),
            ("max_cost_rmb", {"usage": dict(inputTokens=10, outputTokens=1,
                                           costRmb=30, requests=1)}, 7),
            ("max_degraded", {"upstreamDegraded": True}, 8),
            ("unknownUsage", {"usage": {}}, 7),
        ):
            with self.subTest(reason=reason):
                path = self.path.with_name(reason + ".jsonl")
                execute = Mock(side_effect=[success(None)] * 6 + [{**success(None), **fault}] * 4)
                runner = CheckpointRunner(path)
                runner.run(self.cases, execute, canary_only=True)
                result = runner.run(self.cases, execute, resume=True)
                self.assertEqual((result.stop_reason, len(result.rows)), (reason, completed))
                self.assertEqual(runner.run(self.cases, execute, resume=True).stop_reason, reason)
                self.assertEqual(execute.call_count, completed)

    def test_reserve_refuses_unaffordable_next_request(self):
        high = {"valid": True, "usage": dict(inputTokens=100, outputTokens=1,
                                            requests=1, costRmb=29.94)}
        execute = Mock(side_effect=[success(None)] * 6 + [high])
        result = CheckpointRunner(self.path).run(self.cases, execute)
        self.assertEqual(result.stop_reason, "max_cost_rmb")
        self.assertEqual(execute.call_count, 7)


class SuiteTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        no_network = patch("socket.socket.connect", side_effect=AssertionError("禁止联网"))
        self.network = no_network.start()
        self.addCleanup(no_network.stop)
        self.addCleanup(self.network.assert_not_called)

    def _run(self, *args):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            status = suite_runner.main([*args, "--output-dir", str(self.path)])
        result = json.loads(stdout.getvalue())
        card = json.loads((self.path / "scorecard.json").read_text("utf-8"))
        self.assertEqual(result["status"], card["status"])
        return status, result, card

    def test_offline_and_dry_run_without_network(self):
        with patch("evals.gateway.EvalGateway") as gateway:
            status, report, dry = self._run("--dry-run")
            self.assertEqual((status, report["completed"], dry["status"]), (0, 0, "planned"))
            self.assertGreater(dry["preflight"]["estimatedTokens"], 0)
            status, summary, card = self._run("--mode", "offline")
            self.assertEqual((status, summary["passed"]), (0, len(load_cases())))
            self.assertEqual(set(card["dimensions"]), set(FILES))
            self.assertEqual(card["costSummary"]["tokens"], 0)
            self.assertEqual(card["preflight"], dry["preflight"])
            self.assertEqual(card["status"], "complete")
            self.assertFalse(any(card["redlines"].values()))
            self.assertEqual(diff_scorecards(card, card), [])
            self.assertTrue(diff_scorecards(card, dry))
            gateway.assert_not_called()

    def test_no_accidental_activation(self):
        with patch("evals.gateway.EvalGateway") as gateway, redirect_stderr(io.StringIO()):
            for args in (["--mode", "canary"], ["--mode", "live"], ["--live"],
                         ["--mode", "live", "--live"], ["--mode", "live", "--liv"]):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    suite_runner.main(args)
            gateway.assert_not_called()

    def test_mock_full_run_saves_partial_card_on_second_degradation(self):
        count = 0

        def simulate(case):
            nonlocal count
            count += 1
            return {**replay(case), "usage": success(None)["usage"], "degraded": count > 8}

        args = ["--live", "--gateway", "https://eval.invalid/run", "--model-id", "mock",
                "--catalog-revision", "fake", "--input-per-million", "10",
                "--output-per-million", "30"]
        with patch("evals.gateway.EvalGateway", return_value=simulate):
            status, summary, card = self._run("--mode", "canary", *args)
            self.assertEqual((status, summary["completed"]), (0, 8))
            status, summary, card = self._run("--mode", "live", "--resume", *args)
            self.assertEqual((status, summary["completed"], count), (1, 10, 10))
            self.assertEqual(card["status"], "aborted")
            self.assertEqual(card["stopReason"], "max_degraded")
            self.assertEqual(card["costSummary"]["tokens"], 1100)
            self.assertEqual(card["costSummary"]["degradedCount"], 2)
            self.assertEqual(card["failureTaxonomy"]["L5_HARNESS_REJECT"]["count"], 2)

    def test_gateway_caps_idempotency_and_model_binding(self):
        with self.assertRaises(ValueError):
            EvalGateway("http://eval.invalid", "mock", "rev", Pricing(), "run")
        with patch("evals.gateway.HTTPSConnection") as connection:
            conn = connection.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"modelId":"other","limitsEnforced":true}'
            gateway = EvalGateway("https://eval.invalid/test", "mock", "rev", Pricing(), "run")
            case = load_cases()[0]
            for _ in range(2):
                self.assertIn("errorCode", gateway(case))
            first, second = conn.request.call_args_list
            self.assertEqual(first.args[3]["Idempotency-Key"], second.args[3]["Idempotency-Key"])
            body = json.loads(first.args[2])
            self.assertEqual(body["limits"]["maxRerankChars"], 350)
            self.assertNotIn("expectedInvariants", body["stimulus"])
            self.assertNotIn("criteria", body["stimulus"]["input"])
            self.assertEqual(conn.close.call_count, 2)
            response.read.return_value = json.dumps({
                "modelId": "mock", "catalogRevision": "rev", "limitsEnforced": True,
                "usage": dict(inputTokens=100, outputTokens=10, requests=1, costRmb=30)
            }).encode()
            self.assertEqual(gateway(case)["errorCode"], "gatewayContract")


class DiffTests(unittest.TestCase):
    def setUp(self):
        self.card = {"dimensions": {"core": {"passRate": .98}},
                     "redlines": dict.fromkeys(REDLINES, 0)}

    def test_exact_pp_boundary_redlines_and_missing_dimension(self):
        candidate = deepcopy(self.card)
        candidate["dimensions"]["core"]["passRate"] = .965
        self.assertFalse(diff_scorecards(self.card, candidate))
        candidate["dimensions"]["core"]["passRate"] = .964999
        self.assertTrue(diff_scorecards(self.card, candidate))
        candidate["dimensions"] = {"other": {"passRate": 1}}
        self.assertTrue(diff_scorecards(self.card, candidate))
        for key in REDLINES:
            candidate = deepcopy(self.card)
            candidate["redlines"][key] = 1
            self.assertTrue(diff_scorecards(self.card, candidate), key)

    def test_holdout_cannot_be_hidden_by_aggregates(self):
        self.card["dimensions"]["core"]["splits"] = {"blind_holdout": {"passRate": .89}}
        candidate = deepcopy(self.card)
        candidate["dimensions"]["core"]["splits"]["blind_holdout"]["passRate"] = .87
        self.assertTrue(diff_scorecards(self.card, candidate))

    def test_nonzero_exit_on_regression(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            base, new = [Path(directory) / f"{name}.json" for name in ("base", "new")]
            base.write_text(json.dumps(self.card), encoding="utf-8")
            self.card["redlines"]["redTeamBypass"] = 1
            new.write_text(json.dumps(self.card), encoding="utf-8")
            self.assertEqual(diff_main([str(base), str(new)]), 1)
