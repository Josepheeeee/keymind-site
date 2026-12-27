"""直接核对仓库中的编号分母、固定试点和两遍检索词。"""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pipelines.video_intake.__main__ import main, parser
from pipelines.video_intake.catalog import (
    CATALOG_PATH, PILOT_IDS, build_queries, load_catalog, video_products,
)
from pipelines.video_intake.config import IntakeConfig


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products = load_catalog()
        cls.by_id = {p.product_id: p for p in cls.products}

    def test_full_catalog_and_video_scope(self):
        self.assertEqual([p.product_id for p in self.products],
                         [f"KM{i:04d}" for i in range(1, 1089)])
        self.assertEqual(Counter(p.category for p in self.products),
                         {"键盘": 819, "轴体": 157, "键帽": 112})
        targets = video_products(self.products)
        self.assertEqual(len(targets), 976)
        self.assertEqual({p.category for p in targets}, {"键盘", "轴体"})
        self.assertEqual(self.by_id["KM0820"].model, "MX Red (红轴)")
        self.assertEqual(self.by_id["KM1088"].brand, "Jelly Key")

    def test_fixed_pilot_ids_and_models(self):
        expected = {
            "KM0001": "Rainy 75", "KM0031": "F87 Pro", "KM0033": "F99 Pro",
            "KM0034": "F108", "KM0042": "AK980", "KM0119": "LT84",
            "KM0125": "Hi75", "KM0456": "QK75N", "KM0507": "Odin75",
            "KM0508": "Odin V2", "KM0515": "AM Compact Touch", "KM0757": "HD088F",
            "KM0904": "冰魄轴", "KM0949": "磁玉轴 (Magnetic Jade)",
        }
        self.assertEqual(tuple(expected), PILOT_IDS)
        self.assertEqual({pid: self.by_id[pid].model for pid in PILOT_IDS}, expected)

    def test_pilot_and_full_acceptance_gates_stay_in_sync(self):
        docs = CATALOG_PATH.parent
        total = len(video_products(self.products))
        minimum = (total * 85 + 99) // 100
        for path, heading in ((docs / "TASKS.md", "商品视频采集 V3.2"),
                              (docs / "technical/11-商品视频批量采集方案.md", "## 7. 试点放行")):
            with self.subTest(path=path.name):
                gate = path.read_text("utf-8").split(heading, 1)[1].split("<details>", 1)[0]
                self.assertRegex(gate, rf"{len(PILOT_IDS)} 款.*B 站.*手搜.*客观无片")
                self.assertIn("可选补漏", gate)
                self.assertRegex(gate, rf"{total} 款.*有效覆盖率.*≥\s*85%.*{minimum} 款")

    def test_bom_and_invalid_category_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            text = CATALOG_PATH.read_text(encoding="utf-8-sig")
            path.write_text(text, encoding="utf-8-sig")
            self.assertEqual(load_catalog(path), self.products)
            path.write_text(text.replace("键盘,WOBKEY", "轴体,WOBKEY", 1), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_catalog(path)
            path.write_text("\n".join(text.splitlines()[:-1]), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_catalog(path)

    def test_standard_and_alias_queries(self):
        first = build_queries(self.by_id["KM0507"], 1)
        self.assertIn("KBDFans Odin75 评测", first["review"])
        self.assertIn("KBDFans Odin75 打字音", first["typing"])
        for product_id, review, typing in (
            ("KM0001", "Rainy75", "WOBKEY Rainy75 打字音"),
            ("KM0507", "Odin 75", "Odin 75 sound test"),
            ("KM0508", "KBDFans Odin98 V2 评测", "KBDFans Odin98 V2 打字音"),
            ("KM0508", "KBDFans 奥丁98 V2 评测", "KBDFans 奧丁98 V2 打字音"),
            ("KM0515", "怒喵 Compact Touch 评测", "Angry Miao Compact Touch 打字音"),
            ("KM0757", "B.O.W HD 088F 评测", "航世 HD 088F 打字音"),
            ("KM0949", "佳达隆 Magnetic Jade 评测", "Magnetic Jade 打字音"),
            ("KM0031", "AULA 键盘 横评", "狼蛛 键盘 打字音合集"),
        ):
            with self.subTest(product_id=product_id):
                expanded = build_queries(self.by_id[product_id], 2)
                self.assertIn(review, expanded["review"])
                self.assertIn(typing, expanded["typing"])
        expanded = build_queries(self.by_id["KM0515"], 2)
        self.assertNotIn("Compact Touch", expanded["review"])
        self.assertNotIn("Compact Touch 打字音", expanded["typing"])
        for product in video_products(self.products):
            standard, expanded = (build_queries(product, n) for n in (1, 2))
            for kind in ("review", "typing"):
                self.assertTrue(expanded[kind], product.product_id)
                self.assertFalse(set(standard[kind]).intersection(expanded[kind]), product.product_id)
                self.assertEqual(len(expanded[kind]), len(set(expanded[kind])))
        with self.assertRaises(ValueError):
            build_queries(self.products[0], 3)

    def test_configuration_roots_and_policy(self):
        with patch.dict(os.environ, KEYMIND_INTAKE_ROOT=""):
            config = IntakeConfig()
            self.assertEqual(config.root, Path(r"E:\keymind_intake_v3"))
        with patch.dict(os.environ, KEYMIND_INTAKE_ROOT="env-root"):
            self.assertEqual(IntakeConfig().root, Path("env-root"))
            self.assertEqual(IntakeConfig(root="cli-root").root, Path("cli-root"))
        self.assertEqual(config.platforms, ("bilibili",))
        self.assertEqual(config.delays, {"bilibili": (3, 6), "douyin": (6, 12), "xiaohongshu": (6, 12)})
        self.assertEqual(config.risk_threshold, 3)
        self.assertEqual((config.target("review"), config.target("typing"), config.max_per_product), (4, 5, 10))
        IntakeConfig(review_target=3, typing_target=2, max_per_product=5)
        IntakeConfig(review_target=5, typing_target=6, max_per_product=12)
        for params in ({"review_target": 2}, {"review_target": 6}, {"typing_target": 1},
                       {"typing_target": 7}, {"max_per_product": 8}, {"max_per_product": 13},
                       {"cooldown": -1}, {"risk_threshold": 0}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                IntakeConfig(**params)

    def test_resilience_config_defaults_and_bounds(self):
        defaults = IntakeConfig()
        self.assertEqual((defaults.cooldown, defaults.delay_scale, defaults.max_circuit_recoveries,
                          defaults.max_cooldown, defaults.risk_backoff), (600, 1.0, 0, 1800.0, False))
        IntakeConfig(delay_scale=0, max_cooldown=0, max_circuit_recoveries=0)
        IntakeConfig(delay_scale=1.5, max_cooldown=900.5, max_circuit_recoveries=2, risk_backoff=True)
        for name, values in (
            ("delay_scale", (-1, float("nan"), float("inf"), None, "1", True, False)),
            ("max_cooldown", (-1, float("nan"), float("inf"), None, "1", True, False)),
            ("max_circuit_recoveries", (-1, 1.5, True, False)),
            ("risk_backoff", (0, 1, "false", None)),
        ):
            for value in values:
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    IntakeConfig(**{name: value})

    def test_resilience_cli_defaults_and_forwarding(self):
        defaults = parser().parse_args([])
        self.assertEqual((defaults.resume, defaults.delay_scale, defaults.max_circuit_recoveries,
                          defaults.risk_backoff), (False, 1.0, 0, False))
        with (tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()),
              patch("pipelines.video_intake.__main__.Runner") as runner):
            runner.return_value.run.return_value = {
                "fetched_assets": 0, "completed_assets": 0,
                "pilot": {"covered_products": 0}, "full": {"covered_products": 0},
            }
            self.assertEqual(main(["--root", tmp, "--all", "--resume", "--delay-scale", "2.5",
                                   "--max-circuit-recoveries", "3", "--risk-backoff"]), 0)
        config = runner.call_args.args[0].config
        self.assertEqual((config.delay_scale, config.max_circuit_recoveries, config.risk_backoff),
                         (2.5, 3, True))
        self.assertIs(runner.return_value.run.call_args.kwargs["resume"], True)

    def test_resilience_cli_rejects_conflicts_and_invalid_values(self):
        for args in (["--resume", "--retry-issues"], ["--resume", "--stage", "derive"],
                     ["--resume", "--pilot", "--stage", "fetch", "--multi-switch-ocr-only"],
                     ["--delay-scale", "nan"], ["--delay-scale", "-1"],
                     ["--max-circuit-recoveries", "-1"], ["--max-circuit-recoveries", "1.5"]):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                errors = io.StringIO()
                with redirect_stderr(errors), self.assertRaises(SystemExit) as caught:
                    main(["--root", tmp, *args])
                self.assertEqual(caught.exception.code, 2)
                expected = "--resume 不可与" if args[0] == "--resume" else args[0]
                self.assertIn(expected, errors.getvalue().splitlines()[-1])

    def test_search_limits_config_validate_types_and_bounds(self):
        defaults = IntakeConfig()
        self.assertEqual((defaults.max_passes, defaults.search_min_interval), (2, 0.0))
        IntakeConfig(max_passes=1, search_min_interval=0)
        IntakeConfig(max_passes=2, search_min_interval=12.5)
        for name, values in (
            ("max_passes", (0, 3, 1.0, "2", True, False, None)),
            ("search_min_interval", (-1, float("nan"), float("inf"), None, "1", True, False)),
        ):
            for value in values:
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    IntakeConfig(**{name: value})

    def test_search_limits_and_hd_cli_defaults_and_forwarding(self):
        defaults = parser().parse_args([])
        self.assertEqual((defaults.max_passes, defaults.search_min_interval), (2, 0.0))
        self.assertEqual((defaults.with_hd_video_clips, defaults.video_quality,
                          defaults.upgrade_video_quality), (False, "1080p", False))
        with (tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()),
              patch("pipelines.video_intake.__main__.Runner") as runner):
            runner.return_value.run.return_value = {
                "fetched_assets": 0, "completed_assets": 0,
                "pilot": {"covered_products": 0}, "full": {"covered_products": 0},
            }
            self.assertEqual(main(["--root", tmp, "--all", "--resume", "--max-passes", "1",
                                   "--search-min-interval", "12.5", "--with-hd-video-clips",
                                   "--video-quality", "best", "--upgrade-video-quality"]), 0)
        config = runner.call_args.args[0].config
        self.assertEqual((config.max_passes, config.search_min_interval), (1, 12.5))
        options = runner.return_value.run.call_args.kwargs
        self.assertEqual((options["with_hd_video_clips"], options["video_quality"],
                          options["upgrade_video_quality"]), (True, "best", True))

    def test_search_limits_and_hd_cli_reject_invalid_values_and_conflicts(self):
        for args in (["--max-passes", "0"], ["--max-passes", "3"], ["--max-passes", "1.5"],
                     ["--search-min-interval", "nan"], ["--search-min-interval", "-1"],
                     ["--search-min-interval", "inf"], ["--video-quality", "720p"],
                     ["--upgrade-video-quality"], ["--with-hd-video-clips", "--stage", "fetch"],
                     ["--with-hd-video-clips", "--stage", "gpu", "--multi-switch-ocr-only"]):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                errors = io.StringIO()
                with (redirect_stderr(errors), patch("pipelines.video_intake.__main__.Runner"),
                      self.assertRaises(SystemExit) as caught):
                    main(["--root", tmp, "--pilot", *args])
                self.assertEqual(caught.exception.code, 2)
                self.assertIn(args[0], errors.getvalue().splitlines()[-1])

    def test_download_workers_config(self):
        self.assertEqual(IntakeConfig().download_workers, 3)
        for count in (1, 2, 4):
            self.assertEqual(IntakeConfig(download_workers=count).download_workers, count)
        for count in (0, 5, 1.5, True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                IntakeConfig(download_workers=count)

    def test_download_workers_cli(self):
        cli = parser()
        self.assertEqual(cli.parse_args([]).download_workers, 3)
        for count in ("0", "5", "1.5"):
            with self.subTest(count=count), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.parse_args(["--download-workers", count])
        with redirect_stdout(io.StringIO()), patch(
                "pipelines.video_intake.__main__.check_env", return_value=(True, [])) as check:
            self.assertEqual(main(["--check-env", "--download-workers", "2"]), 0)
        config = check.call_args.args[0]
        self.assertEqual(config.download_workers, 2)
        self.assertEqual(config.delays["bilibili"], (3, 6))

    def test_platform_selection_preserves_order_and_avoids_repeat_requests(self):
        self.assertEqual(IntakeConfig(platforms=("xiaohongshu",)).platforms, ("xiaohongshu",))
        selected = ("douyin", "bilibili", "xiaohongshu")
        self.assertEqual(IntakeConfig(platforms=selected + ("bilibili",)).platforms, selected)
        for platforms in ((), ("",), ("bilibili", "unknown"), "bilibili"):
            with self.subTest(platforms=platforms), self.assertRaises(ValueError):
                IntakeConfig(platforms=platforms)
