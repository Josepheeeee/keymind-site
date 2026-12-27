"""评测画面选段和预切。只使用临时素材库与命令替身。"""
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from pipelines.video_intake.asr import format_srt
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.schemas import AudioMeta, RawMeta
from pipelines.video_intake.showcase import (ensure_showcase_clips, locate_showcase_windows,
                                             precut_showcase_clips)
from pipelines.video_intake.state import IntakeState


def review(*chapters, source="BV1test", duration=120, platform="bilibili", kind="review", ids=("KM0001",)):
    audio = AudioMeta("audio.m4a", "aac", 48000, 2, 100, "0" * 64, True, duration)
    return RawMeta(platform, source, "https://example.invalid/", "键盘评测", list(ids), kind,
                   len(ids) > 1, duration, audio, 1, chapters=[
                       dict(start_sec=a, end_sec=b, title=title) for a, b, title in chapters])


class ShowcaseWindowTests(unittest.TestCase):
    def test_diverse_chapters_win_before_repeated_angles_and_tied_cues(self):
        meta = review((0, 20, "开箱"), (22, 35, "键帽"), (40, 60, "拆解 PCB 和定位板"),
                      (70, 95, "总结外观配色、外观设计"), (97, 120, "背面和侧面"))
        clips = locate_showcase_windows(meta, [(24, 26, "键帽")])
        self.assertEqual([c["angle"] for c in clips], ["detail", "teardown", "appearance"])
        self.assertEqual([c["file"] for c in clips], [f"showcase_{i:02}.mp4" for i in (1, 2, 3)])
        self.assertEqual([c["start_sec"] for c in clips], [22, 42, 72])
        self.assertEqual(clips[-1]["keywords"], sorted(["外观", "设计", "配色"]))
        for clip in clips:
            self.assertEqual(clip["source"], "chapter")
            self.assertTrue(10 <= clip["duration_sec"] <= 14)
            self.assertEqual(clip["duration_sec"], round(clip["end_sec"] - clip["start_sec"], 2))
        best, = locate_showcase_windows(meta, [], max_clips=1)
        self.assertEqual(best["angle"], "appearance")

    def test_cues_deduplicate_nearby_windows_and_shift_at_video_end(self):
        cues = [(0, 1, "打字音测试"), (4, 5, "机身外观"), (6, 7, "结构"),
                (17, 19, "内部"), (58, 60, "接口 https://example.invalid/private " + "长" * 100)]
        clips = locate_showcase_windows(review(duration=60), cues)
        self.assertEqual([c["angle"] for c in clips], ["appearance", "detail"])
        self.assertTrue(all(c["source"] == "subtitle" for c in clips))
        self.assertGreaterEqual(clips[1]["start_sec"] - clips[0]["end_sec"], 5)
        self.assertEqual(clips[1]["end_sec"], 60)
        self.assertTrue(8 <= clips[1]["duration_sec"] <= 15)
        self.assertLessEqual(len(clips[1]["label"]), 80)
        self.assertNotIn("example.invalid", clips[1]["label"])

    def test_fill_remaining_slots_with_repeat_angles_inside_short_chapters(self):
        meta = review((0, 8, "配色"), (13, 22, "阳极"), (30, 90, "旋钮"), duration=38)
        clips = locate_showcase_windows(meta, [])
        self.assertEqual([(c["start_sec"], c["end_sec"]) for c in clips], [(0, 8), (13, 22), (30, 38)])

    def test_mixed_chapter_titles_keep_distinct_topics_and_clean_labels(self):
        clips = locate_showcase_windows(review((0, 20, "外观\x00配色"), (20, 40, "结构设计"),
                                               (40, 60, "键帽细节")), [])
        self.assertEqual([c["angle"] for c in clips], ["appearance", "teardown", "detail"])
        self.assertEqual(clips[0]["label"], "外观 配色")

    def test_short_unrelated_or_noisy_sources(self):
        for opts in (dict(duration=7.99), dict(platform="douyin"), dict(kind="typing")):
            self.assertEqual(locate_showcase_windows(review(**opts), [(2, 3, "外观")]), [])
        self.assertEqual(locate_showcase_windows(review((0, 40, "声音测试和试打")), [(61, 72, "总结价格")]), [])
        clip, = locate_showcase_windows(review(duration=8), [(7, 8, "内部")])
        self.assertEqual((clip["start_sec"], clip["end_sec"]), (0, 8))


def option(cmd, name):
    return cmd[cmd.index(name) + 1]


def fake_run(cmd, **options):
    output = Path(option(cmd, "-o") if "yt_dlp" in cmd else cmd[-1])
    (Path(options["cwd"]) / output).write_bytes(b"video")
    return subprocess.CompletedProcess(cmd, 0, "", "")


class ShowcaseCutTests(unittest.TestCase):
    def setUp(self):
        self.config = IntakeConfig(root=Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("禁止外部命令")))
        self.run = Mock(side_effect=fake_run)
        self.sleeps, self.out = [], io.StringIO()
        self.meta = review((10, 40, "开箱"))
        self.directory = self.config.derived_dir / "showcase_clips" / "bilibili" / self.meta.source_id
        self.manifest = self.directory / "showcase_clips.json"
        self.mp4 = self.directory / "showcase_01.mp4"

    def ensure(self, **kwargs):
        return ensure_showcase_clips(self.config, self.meta, self.config.asset_dir(*self.meta.key),
                                     runner=self.run, ffmpeg_bin="ffmpeg", **kwargs)

    def precut(self, **kwargs):
        return precut_showcase_clips(self.config, runner=self.run, ffmpeg_bin="ffmpeg",
                                     sleep=self.sleeps.append, out=self.out, **kwargs)

    def add(self, state, meta):
        directory = self.config.asset_dir(*meta.key)
        directory.mkdir(parents=True)
        state.add(meta)
        return directory

    def test_download_section_with_isolated_cookie_and_preserve_narration(self):
        cookie = self.config.cookie_file("bilibili")
        cookie.parent.mkdir()
        cookie.write_bytes(b"fixture")

        def mutate_copy(cmd, **options):
            if "yt_dlp" in cmd:
                copy = Path(option(cmd, "--cookies"))
                self.assertNotEqual(copy, cookie)
                self.assertEqual(copy.parent.parent, cookie.parent.resolve())
                self.assertEqual(copy.read_bytes(), cookie.read_bytes())
                copy.write_bytes(b"modified")
            return fake_run(cmd, **options)

        self.run.side_effect = mutate_copy
        self.assertEqual(self.ensure()["newly_cut"], 1)
        download, mux = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(option(download, "-f"), "bv[height<=1080]+ba/b[height<=1080]/bv[width<=1920]+ba/bv+ba/b")
        self.assertEqual(option(download, "--merge-output-format"), "mp4")
        self.assertIn("--force-keyframes-at-cuts", download)
        self.assertIn("--ignore-config", download)
        self.assertEqual(cookie.read_bytes(), b"fixture")
        self.assertEqual(list(cookie.parent.iterdir()), [cookie])
        clip, = json.loads(self.manifest.read_text("utf-8"))["clips"]
        section = f"*{clip['start_sec']:.2f}-{clip['end_sec']:.2f}"
        self.assertEqual(option(download, "--download-sections"), section)
        self.assertEqual((clip["quality"], clip["crf"], clip["size_bytes"]), ("1080p", 18, 5))
        self.assertEqual(mux.count("-i"), 1)
        self.assertEqual([mux[i + 1] for i, flag in enumerate(mux) if flag == "-map"],
                         ["0:v:0", "0:a:0?"])
        for flag, value in {"-c:v": "libx264", "-crf": "18", "-preset": "veryfast", "-pix_fmt": "yuv420p",
                            "-c:a": "aac", "-b:a": "128k", "-map_metadata": "-1", "-movflags": "+faststart"}.items():
            self.assertEqual(option(mux, flag), value)
        self.assertCountEqual(self.directory.iterdir(), [self.mp4, self.manifest])

    def test_malformed_timeline_still_cuts_chapter_in_batch(self):
        with IntakeState(self.config) as state:
            directory = self.add(state, self.meta)
            (directory / "timeline.srt").write_text("1\n时间戳损坏\n拆解", encoding="utf-8")
            result = self.precut(state=state)
        self.assertEqual((result["newly_cut"], result["failed"], result["no_window"]), (1, 0, 0))
        clip, = json.loads(self.manifest.read_bytes())["clips"]
        self.assertEqual((clip["source"], clip["label"]), ("chapter", "开箱"))
        self.assertTrue(self.mp4.is_file())

    def test_timeline_read_error_falls_back_but_unsafe_path_is_rejected(self):
        with patch("pipelines.video_intake.showcase.read_cues", side_effect=OSError) as read:
            with self.assertRaises(ValueError):
                ensure_showcase_clips(self.config, self.meta, self.config.root.parent,
                                      runner=self.run, ffmpeg_bin="ffmpeg")
            read.assert_not_called()
            self.run.assert_not_called()
            self.assertEqual(self.ensure()["newly_cut"], 1)
            read.assert_called_once()

    def test_manifest_includes_all_linked_products_and_requested_quality(self):
        self.meta = review((0, 20, "外观"), ids=("KM0001", "KM0002"))
        with IntakeState(self.config) as state:
            self.add(state, self.meta)
            for quality in ("480p", "1080p"):
                result = self.precut(state=state, product_ids=["KM0002"], quality=quality, upgrade_quality=True)
                self.assertEqual(result["newly_cut"], 1)
                manifest = json.loads(self.manifest.read_bytes())
                self.assertEqual(manifest["product_ids"], ["KM0001", "KM0002"])
                self.assertEqual(manifest["quality"], quality)
                self.assertEqual(manifest["clips"][0]["quality"], quality)

    def test_upgrade_only_if_quality_too_low_or_window_changed(self):
        self.ensure(quality="480p")
        download, mux = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(option(download, "-f"), "bv[height<=480]+ba/b[height<=480]/bv[width<=480]+ba/wv+wa/w")
        self.assertEqual(option(mux, "-crf"), "24")
        self.assertEqual(self.ensure()["already_cached"], 1)
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.ensure(upgrade_quality=True)["newly_cut"], 1)
        self.assertEqual(self.ensure(upgrade_quality=True)["already_cached"], 1)
        self.assertEqual(self.run.call_count, 4)
        self.meta.chapters[0]["start_sec"] = 10.49
        self.assertEqual(self.ensure(upgrade_quality=True)["already_cached"], 1)
        self.meta.chapters[0]["start_sec"] = 10.5
        self.assertEqual(self.ensure()["already_cached"], 1)
        self.assertEqual(self.ensure(upgrade_quality=True)["newly_cut"], 1)
        self.ensure(quality="best", upgrade_quality=True)
        self.assertEqual(option(self.run.call_args_list[-2].args[0], "-f"), "bv+ba/b")
        self.assertEqual(self.ensure(upgrade_quality=True)["already_cached"], 1)

    def test_reject_unsafe_sources_and_unknown_quality_before_io(self):
        with self.assertRaises(ValueError):
            self.ensure(quality="720p")
        for value in ("../BVother", r"BV1\other", "CON", "lpt1", "other"):
            self.meta.source_id = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.ensure()
        self.run.assert_not_called()

    def test_upgrading_one_window_keeps_other_cache_entries(self):
        self.meta = review((0, 20, "外观"), (20, 40, "拆解"), (40, 60, "铭牌"))
        self.assertEqual(self.ensure()["newly_cut"], 3)
        self.assertEqual(self.ensure(max_clips=1, quality="best", upgrade_quality=True)["newly_cut"], 1)
        self.assertEqual(self.ensure(upgrade_quality=True)["already_cached"], 3)

    def test_query_filters_shared_assets_and_reads_timeline_without_rerunning_asr(self):
        with IntakeState(self.config) as state:
            shared = review(source="BVshared", ids=("KM0001", "KM0002"))
            directory = self.add(state, shared)
            (directory / "timeline.srt").write_text(format_srt([(20, 24, "看看拆解")]), encoding="utf-8")
            self.add(state, review(source="BVnoise"))
            self.add(state, review((0, 20, "外观"), source="BVother", ids=("KM0003",)))
            self.add(state, review((0, 20, "外观"), source="BVtyping", kind="typing"))
            self.add(state, review((0, 20, "外观"), platform="douyin"))
            self.add(state, self.meta)
            with state.transaction() as db:
                db.execute("UPDATE raw_assets SET fetch_status='failed' WHERE source_id=?", (self.meta.source_id,))
            self.assertEqual(self.precut(state=state, product_ids=[])["total_assets"], 0)
            summary = self.precut(state=state, product_ids={"KM0001", "KM0002"})
            self.assertEqual(summary, dict(total_assets=2, total_targets=1, already_cached=0, newly_cut=1,
                                           failed=0, no_window=1, stopped_reason="completed"))
            self.assertTrue(state.fetched(shared.key))
        self.assertEqual(self.precut(product_ids=["KM0002"])["already_cached"], 1)
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.sleeps, [3.5])

    def test_failed_upgrade_keeps_mp4_manifest_and_database(self):
        with IntakeState(self.config) as state:
            self.add(state, self.meta)
            state.record_audio(self.meta.key, "done", 2)
            state.record_specs(self.meta.key, "done", prompt_tokens=40)

            def snapshot():
                tables = ("raw_assets", "derived_audio", "derived_specs")
                return [state.rows(f"SELECT * FROM {table}") for table in tables]

            def fail_mux(cmd, **options):
                if "yt_dlp" in cmd:
                    return fake_run(cmd, **options)
                Path(cmd[-1]).write_bytes(b"partial")
                return subprocess.CompletedProcess(cmd, 1, "", "PRIVATE")

            before = snapshot()
            self.precut(state=state, quality="480p")
            original = self.manifest.read_bytes()
            self.run.side_effect = fail_mux
            self.assertEqual(self.precut(state=state, upgrade_quality=True)["failed"], 1)
            self.assertNotIn("PRIVATE", self.out.getvalue())
            self.assertEqual(self.mp4.read_bytes(), b"video")
            self.assertEqual(self.manifest.read_bytes(), original)
            self.assertEqual(snapshot(), before)

    def test_limit_resume_and_circuit_breaker_per_actual_download(self):
        with IntakeState(self.config) as state:
            self.add(state, review((0, 20, "外观"), (25, 45, "拆机"), (60, 90, "接口")))
        first = self.precut(limit=1)
        self.assertEqual((first["newly_cut"], first["stopped_reason"]), (1, "limit"))
        self.run.side_effect = OSError("PRIVATE")
        result = self.precut(delay_sec=0, cooldown_sec=7, max_consecutive_failures=1)
        self.assertEqual((result["already_cached"], result["failed"], result["stopped_reason"]),
                         (1, 2, "circuit_breaker"))
        self.assertEqual(self.sleeps, [3.5, 7])
        self.run.side_effect = fake_run
        self.assertEqual(self.precut()["newly_cut"], 2)
        self.assertEqual(self.sleeps, [3.5, 7, 3.5, 3.5])


if __name__ == "__main__":
    unittest.main()
