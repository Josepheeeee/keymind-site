"""V3 离线批任务的恢复、重试与发布前清单测试。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.experimental_v3.checkpoint_dag import CheckpointDAG


class CheckpointDAGTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "batch.sqlite"
        self.now = 100.0

    def open_ledger(self):
        return CheckpointDAG(self.path, base_delay_s=2, max_attempts=3, clock=lambda: self.now)

    def test_crash_resume_skips_done_and_retries_only_interrupted_stage(self):
        plan = {"ingest": "snapshot", "audio": "wave", "check": "v09"}
        needs = {"audio": ["ingest"], "check": ["audio"]}
        with self.open_ledger() as dag:
            dag.register("K01", plan, dependencies=needs)
            self.assertIsNone(dag.claim("K01", "audio"))
            dag.complete(dag.claim("K01", "ingest"), "catalog-sha")
            interrupted = dag.claim("K01", "audio")
            self.assertFalse(dag.export_run_manifest()["allDone"])
            # 模拟进程在领取任务且提交事务后退出，未报告执行结果。
        with self.open_ledger() as dag:
            dag.register("K01", plan, dependencies=needs)
            self.assertIsNone(dag.claim("K01", "ingest"))
            self.assertEqual(dag.recover_interrupted(), 1)
            self.assertEqual(dag.recover_interrupted(), 0)
            self.assertIsNone(dag.claim("K01", "audio"))
            self.now += 2
            resumed = dag.claim("K01", "audio")
            self.assertEqual(resumed.attempts, 2)
            with self.assertRaises(RuntimeError):
                dag.complete(interrupted, "stale-sha")
            dag.complete(resumed, "audio-sha")
            dag.complete(dag.claim("K01", "check"), "verified-sha")
            manifest = dag.export_run_manifest()
            self.assertTrue(manifest["allDone"])
            self.assertEqual([row["attempts"] for row in manifest["stages"]], [2, 1, 1])
        with self.open_ledger() as dag:
            self.assertEqual(dag.export_run_manifest(), manifest)

    def test_exponential_backoff_dead_letter_and_new_input(self):
        with self.open_ledger() as dag:
            dag.register("K02", {"price": "old"})
            for attempt, delay in enumerate((2, 4), 1):
                dag.fail(dag.claim("K02", "price"), "missing_price")
                row, = dag.export_run_manifest()["stages"]
                self.assertEqual(row["attempts"], attempt)
                self.assertEqual(row["next_retry_at"], self.now + delay)
                self.now += delay - 0.1
                self.assertIsNone(dag.claim("K02", "price"))
                self.now += 0.1
            dag.fail(dag.claim("K02", "price"), "missing_price")
        with self.open_ledger() as dag:
            self.now += 100
            dag.register("K02", {"price": "old"})
            self.assertIsNone(dag.claim("K02", "price"))
            row, = dag.export_run_manifest()["stages"]
            self.assertEqual((row["status"], row["error_code"]), ("dead_letter", "missing_price"))
            self.assertIsNone(row["next_retry_at"])
            self.assertFalse(dag.export_run_manifest()["allDone"])
            dag.register("K02", {"price": "fixed"})
            attempt = dag.claim("K02", "price")
            self.assertEqual(attempt.attempts, 1)
            dag.complete(attempt, "verified-sha")
            self.assertTrue(dag.export_run_manifest()["allDone"])

    def test_changed_input_invalidates_only_downstream_stages(self):
        plan = {"catalog": "a", "image": "b", "audio": "c", "check": "d"}
        needs = {"audio": ["catalog"], "check": ["image", "audio"]}
        with self.open_ledger() as dag:
            dag.register("K03", plan, dependencies=needs)
            for stage in plan:
                dag.complete(dag.claim("K03", stage), "sha-" + stage)
            dag.register("K03", {**plan, "catalog": "new"}, dependencies=needs)
            rows = {row["stage"]: row for row in dag.export_run_manifest()["stages"]}
            self.assertIsNone(dag.claim("K03", "image"))
            self.assertEqual(rows["image"]["artifact_sha"], "sha-image")
            for stage in ("catalog", "audio", "check"):
                self.assertEqual(rows[stage]["status"], "pending")
                self.assertIsNone(rows[stage]["artifact_sha"])
                self.assertEqual(rows[stage]["attempts"], 0)
            self.assertIsNone(dag.claim("K03", "check"))

    def test_claim_is_exclusive_and_late_results_are_fenced(self):
        with self.open_ledger() as first, self.open_ledger() as second:
            first.register("K04", {"clip": "a"})
            attempt = first.claim("K04", "clip")
            self.assertIsNone(second.claim("K04", "clip"))
            with self.assertRaises(RuntimeError):
                second.register("K04", {"clip": "b"})
            first.complete(attempt, "a-sha")
            with self.assertRaises(RuntimeError):
                second.fail(attempt, "late_error")
            self.assertTrue(second.export_run_manifest()["allDone"])

    def test_interruption_at_limit_dead_letters_and_blocks_dependents(self):
        with CheckpointDAG(self.path, max_attempts=1) as dag:
            dag.register("K08", {"fetch": "input", "verify": "v09"},
                         dependencies={"verify": ["fetch"]})
            dag.claim("K08", "fetch")
        with CheckpointDAG(self.path, max_attempts=1) as dag:
            self.assertEqual(dag.recover_interrupted(), 1)
            self.assertIsNone(dag.claim("K08", "fetch"))
            self.assertIsNone(dag.claim("K08", "verify"))
            failed, blocked = dag.export_run_manifest()["stages"]
            self.assertEqual((failed["status"], failed["error_code"]), ("dead_letter", "interrupted"))
            self.assertEqual(blocked["status"], "pending")

    def test_input_change_rolls_back_if_descendant_is_running(self):
        needs = {"verify": ["source"]}
        with self.open_ledger() as dag:
            dag.register("K09", {"source": "a", "verify": "v09"}, dependencies=needs)
            dag.complete(dag.claim("K09", "source"), "sha")
            running = dag.claim("K09", "verify")
            before = dag.export_run_manifest()
            with self.assertRaises(RuntimeError):
                dag.register("K09", {"source": "b", "verify": "v09"}, dependencies=needs)
            self.assertEqual(dag.export_run_manifest(), before)
            dag.complete(running, "verified-sha")
            self.assertTrue(dag.export_run_manifest()["allDone"])

    def test_manifest_sorted_nonempty_and_json_serializable(self):
        with self.open_ledger() as dag:
            self.assertFalse(dag.export_run_manifest()["allDone"])
            for task in ("K06", "K05"):
                dag.register(task, {"z": "version", "a": "price"})
            first = dag.export_run_manifest()
            self.assertEqual(json.loads(json.dumps(first)), first)
            self.assertEqual([(r["task_key"], r["stage"]) for r in first["stages"]],
                             [("K05", "a"), ("K05", "z"), ("K06", "a"), ("K06", "z")])
            dag.claim("K05", "a")
            self.assertEqual(dag.export_run_manifest(), dag.export_run_manifest())

    def test_invalid_graph_and_invalid_result_do_not_advance_workflow(self):
        with self.open_ledger() as dag:
            plan = {"a": "s1", "b": "s2"}
            for needs in ({"a": ["b"], "b": ["a"]}, {"a": ["unknown"]}, {"unknown": []}):
                with self.subTest(needs=needs), self.assertRaises(ValueError):
                    dag.register("K07", plan, dependencies=needs)
            self.assertEqual(dag.export_run_manifest()["stages"], [])
            dag.register("K07", plan)
            attempt = dag.claim("K07", "a")
            with self.assertRaises(ValueError):
                dag.complete(attempt, "")
            dag.complete(attempt, "a-sha")
            with self.assertRaises(ValueError):
                dag.register("K07", {"a": "s1"})
            self.assertEqual(len(dag.export_run_manifest()["stages"]), 2)


if __name__ == "__main__":
    unittest.main()
