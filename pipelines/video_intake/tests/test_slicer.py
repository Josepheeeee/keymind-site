"""离线生成双声道 48 kHz 原音，模拟 FFmpeg 边界，实际执行检测与摘要校验。"""
from array import array
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from pipelines.video_intake import download, slicer
from pipelines.video_intake.asr import RATE, format_srt
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.schemas import AudioMeta, RawMeta, VoiceInfo


def keystrokes(seconds, rate=RATE, period=0.2):
    pcm = array("f", [0]) * round(seconds * rate)
    rng = random.Random(17)
    burst = array("f", (rng.uniform(-0.65, 0.65) * math.exp(-i / (0.012 * rate))
                        for i in range(round(0.05 * rate))))
    for start in range(round(rate * 0.1), len(pcm) - len(burst), round(rate * period)):
        pcm[start:start + len(burst)] = burst
    return pcm


class SlicerTests(unittest.TestCase):
    def test_equal_stereo_mix_only_for_clip_analysis(self):
        with (patch.object(download, "resolve_ffmpeg", return_value="ffmpeg"),
              patch.object(subprocess, "run") as run):
            run.return_value.stdout = array("f", [0.8]).tobytes()
            slicer._decode_pcm("audio.wav", stereo_average=True)
            self.assertIn("pan=mono|c0=0.5*c0+0.5*c1", run.call_args.args[0])
            slicer._decode_pcm("audio.wav")
            self.assertNotIn("-af", run.call_args.args[0])
            self.assertIn("-ac", run.call_args.args[0])

    def detect(self, pcm, speech=(), music=(), chapters=(), cues=()):
        return slicer.select_windows(pcm, speech, music, chapters, cues)

    def test_three_non_overlapping_segments_and_padded_vad_bgm(self):
        windows = self.detect(keystrokes(28), [[5, 7]], [[14, 17]])
        self.assertEqual(len(windows), 3)
        self.assertEqual([w["score"] for w in windows], sorted(
            (w["score"] for w in windows), reverse=True))
        end = -0.5
        for w in sorted(windows, key=lambda w: w["start_sec"]):
            self.assertGreaterEqual(w["start_sec"], end + 0.5)
            self.assertEqual(w["end_sec"] - w["start_sec"], 4.5)
            self.assertGreaterEqual(w["onset_count"], 6)
            for a, b in [(4.75, 7.25), (13.75, 17.25)]:
                self.assertTrue(w["end_sec"] <= a or w["start_sec"] >= b)
            end = w["end_sec"]

    def test_short_gap_and_overlapping_blocks(self):
        pcm = keystrokes(10)
        self.assertEqual(self.detect(pcm, [[0, 6]], [[5, 10]]), [])
        self.assertEqual(self.detect(pcm, [[0, 6.76]]), [])
        w, = self.detect(pcm, [[0, 6.75]])
        self.assertEqual((w["start_sec"], w["end_sec"]), (7.0, 10.0))

    def test_priority_never_overrides_speech_or_music(self):
        chapter = {"title": "ASMR 打字", "start_sec": 15, "end_sec": 20}
        pcm = keystrokes(20)
        baseline = self.detect(pcm)[0]["score"]
        best = self.detect(pcm, chapters=[chapter])[0]
        self.assertEqual(best["source_hint"], "chapter")
        self.assertGreater(best["score"], baseline)
        self.assertGreaterEqual(best["start_sec"], 15)
        cue = (6.0, 7.0, "现在来听一下打字音")
        best = self.detect(pcm, [[6, 7], [13, 14]], [[15, 20]], [chapter], [cue])[0]
        self.assertEqual(best["source_hint"], "cue")
        self.assertGreater(best["score"], baseline)
        self.assertGreaterEqual(best["start_sec"], 7.25)
        self.assertLessEqual(best["end_sec"], 12.75)

    def test_silence_clipped_tone_rumble_and_single_knock_are_rejected(self):
        pcm = keystrokes(4.5)
        clipped = pcm[:]
        clipped[RATE] = 1
        for samples in (array("f", [0]) * len(pcm), clipped, keystrokes(4.5, period=5),
                        keystrokes(1) + array("f", [0]) * int(3.5 * RATE),
                        [0.4 * math.sin(2 * math.pi * 440 * i / RATE) for i in range(len(pcm))],
                        [0.4 * math.sin(2 * math.pi * 100 * i / RATE) * (i % 3200 < 1500)
                         for i in range(len(pcm))]):
            self.assertEqual(self.detect(samples), [])

    def test_reject_packaging_rattle_loud_music_and_speech_outside_vad(self):
        pcm = keystrokes(4.5)
        self.assertFalse(self.detect(pcm, cues=[(1, 3, "先看一下情况好不好")]))
        # 原声有高底噪时，偶发强冲击不能替代整段按键的信噪比。
        music = [x + 0.05 * math.sin(2 * math.pi * 440 * i / RATE) for i, x in enumerate(pcm)]
        self.assertFalse(self.detect(music))
        # 快速交替的薄膜沙沙声与低频碰撞，单个峰足够清晰，但各次音色相差很大。
        rattle = pcm[:]
        for start in range(RATE // 10, len(rattle) - 800, int(RATE * 0.4)):
            for i in range(800):
                rattle[start+i] = 0.5 * math.sin(2 * math.pi * 900 * i / RATE) * math.exp(-i/192)
        self.assertFalse(self.detect(rattle))

    def setUp(self):
        self.config = IntakeConfig(Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.key = ("bilibili", "BV001")
        self.asset = dict(zip(("platform", "source_id"), self.key))

    def slice_fixture(self, seconds=5, *, product="KM0001", title="打字音", hints=(),
                      chapters=(), cards=(), cues=(), specs=None, speech=(), bgm=(), reuse=False):
        if not reuse:
            self.config = IntakeConfig(Path(self.enterContext(tempfile.TemporaryDirectory())))
        directory = self.config.asset_dir(*self.key)
        directory.mkdir(parents=True, exist_ok=True)
        audio = AudioMeta("audio.wav", "pcm_s16le", RATE, 1, 100, "a" * 64, True, seconds)
        meta = RawMeta(*self.key, "https://example.org", title, [product], "typing",
                       False, seconds, audio, 1, switch_hints=list(hints),
                       chapters=[dict(start_sec=a, end_sec=b, title=t) for a, b, t in chapters])
        voice = VoiceInfo("test", seconds, sum(b-a for a, b in speech) / seconds,
                          sum(b-a for a, b in bgm) / seconds, list(speech), list(bgm))
        (directory / "meta.json").write_text(meta.to_json(), encoding="utf-8")
        (directory / "voice.json").write_text(voice.to_json(), encoding="utf-8")
        if cues:
            (directory / "timeline.srt").write_text(format_srt(cues), encoding="utf-8")
        if cards:
            rows = [dict(time_sec=t, text=text, confidence=.99) for t, text in cards]
            (directory / "ocr_cards.json").write_text(json.dumps(rows), encoding="utf-8")
        spec = self.config.specs_dir(*self.key) / "extracted.json"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text(json.dumps(specs or {}), encoding="utf-8")
        originals = {path: path.read_bytes() for path in [spec, *directory.iterdir()]}

        def cut(source, audio, window, work, rank):
            file = f"clip_{rank:02d}.wav"
            (work / file).write_bytes(b"wav")
            return dict(window, file=file, rank=rank)

        with (patch.object(slicer, "_decode_pcm", return_value=keystrokes(seconds)),
              patch.object(slicer, "_cut", side_effect=cut)):
            result = slicer.slice_asset(self.config, self.asset)
        self.assertEqual(originals, {path: path.read_bytes() for path in originals})
        clips = result["clips"]
        dest = self.config.clips_dir(*self.key)
        self.assertEqual(result, json.loads((dest / "clips.json").read_text("utf-8")))
        self.assertEqual({clip["file"] for clip in clips}, {p.name for p in dest.glob("*.wav")})
        for clip in clips:
            self.assertIn("host_board_hint", clip)
            self.assertGreaterEqual(clip["end_sec"] - clip["start_sec"], 3)
            self.assertLessEqual(clip["end_sec"] - clip["start_sec"], 6)
        return clips

    def test_chapters_override_ocr_and_two_clips_per_switch_including_repeats(self):
        chapters = [(0, 12, "海棠轴"), (12, 24, "冰羽轴"), (24, 36, "流星轴"), (36, 48, "海棠轴")]
        clips = self.slice_fixture(48, chapters=chapters, cards=[(1, "冰羽轴"), (18, "海棠轴")])
        self.assertEqual(Counter(c["attributed_switch"] for c in clips),
                         {"海棠轴": 2, "冰羽轴": 2, "流星轴": 2})
        for clip in clips:
            self.assertEqual((clip["attribution_status"], clip["attribution_source"]), ("anchored", "chapter"))
            self.assertIsNone(clip["host_board_hint"])
            self.assertTrue(any(a <= clip["start_sec"] < clip["end_sec"] <= b
                                and switch == clip["attributed_switch"] for a, b, switch in chapters))
        ordered = sorted(clips, key=lambda c: c["start_sec"])
        self.assertTrue(all(a["end_sec"] <= b["start_sec"] for a, b in zip(ordered, ordered[1:])))
        # 重切结果少于旧文件数时须移除 clip_04.wav 等旧分轴文件。
        self.assertEqual(len(self.slice_fixture(5, chapters=[(0, 5, "海棠轴")], reuse=True)), 1)

    def test_time_sorted_ocr_runs_ignore_multi_label_frames_and_expire(self):
        clips = self.slice_fixture(85, hints=["海棠轴", "冰羽轴", "流星轴"],
                                   cards=[(25, "流星轴"), (13, "冰羽轴"), (3, "海棠轴"),
                                          (1, "海棠轴"), (8, "流星轴"), (8, "冰羽轴"),
                                          (15, "海棠轴/流星轴"), (27, "流星轴")],
                                   speech=[[25, 58]])
        self.assertEqual(Counter(c["attributed_switch"] for c in clips),
                         {"海棠轴": 2, "冰羽轴": 2, "流星轴": 1})
        for clip in clips:
            a, b = {"海棠轴": (1, 13), "冰羽轴": (13, 25), "流星轴": (58.25, 62)}[clip["attributed_switch"]]
            self.assertTrue(a <= clip["start_sec"] < clip["end_sec"] <= b)
            self.assertEqual((clip["attribution_status"], clip["attribution_source"]), ("anchored", "ocr"))

    def test_active_panel_filters_only_explicitly_frozen_labels(self):
        cards = [
            dict(time_sec=1, text="青轴", active_panel=True),
            dict(time_sec=1, text="茶轴", active_panel=False),
            dict(time_sec=7, text="红轴", active_panel=None),
            dict(time_sec=7, text="茶轴", active_panel=False),
            dict(time_sec=12, text="茶轴"),
            dict(time_sec=17, text="红轴", active_panel=False),
        ]
        self.assertEqual(list(slicer._ocr_segments(cards, 20, [])),
                         [(1, 7, "青轴", "ocr"), (7, 12, "红轴", "ocr"), (12, 20, "茶轴", "ocr")])

    def test_leave_a_margin_before_the_next_sampled_title_when_the_window_allows(self):
        clips = self.slice_fixture(12, cards=[(0, "青轴"), (4, "茶轴"), (7, "红轴")])
        self.assertEqual(len(clips), 3)
        first, second, _ = sorted(clips, key=lambda c: c["start_sec"])
        self.assertLessEqual(first["end_sec"], 3.85)
        self.assertEqual((second["start_sec"], second["end_sec"]), (4, 7))

    def test_ocr_abbreviation_requires_unique_spec_quote_at_the_same_time(self):
        spec = dict(switch_name="定制金轴", value="金轴", quote="它配套的是这一个金轴",
                    start_sec=.5, end_sec=2)
        for rows, expected in [
            ([spec], "定制金轴"),
            ([dict(spec, start_sec=2, end_sec=3)], None),
            ([dict(spec, quote="没有提及型号")], None),
            ([spec, dict(spec, switch_name="太空金轴")], None),
        ]:
            with self.subTest(rows=rows):
                clips = self.slice_fixture(30, hints=["定制金轴", "水蜜桃轴"],
                                           cards=[(1, "出厂配套的是这一个金轴"), (24, "水蜜桃轴")],
                                           speech=[[0, 15]], bgm=[[24, 30]], specs={"variant_specs": rows})
                self.assertTrue(clips)
                self.assertEqual({c["attributed_switch"] for c in clips}, {expected})
                self.assertEqual({c["attribution_source"] for c in clips}, {"ocr" if expected else "none"})

    def test_quiet_switch_requires_a_clean_anchored_typing_run_with_consistent_onsets(self):
        # 低电平静音轴，12 次起音中有两次较尖锐的回弹，底噪 -60 dBFS。
        hits = list(range(10, 300, 25))
        energy = [1e-6] * 300
        high = [0.] * 300
        peaks = [0.002] * 300
        for i in hits:
            energy[i], high[i], peaks[i] = 2.5e-5, 2.5e-6, 0.03
        for i in hits[:2]:
            high[i] = 5e-5
        def score(anchored):
            return slicer._score(energy, high, peaks, hits, 0, 300, anchored_typing=anchored)
        self.assertIsNone(score(False))
        self.assertIsNotNone(score(True))
        for i in hits[2:6]:
            high[i] = 5e-5
        self.assertIsNone(score(True))  # 持续交替的杂音
        energy[:] = [1e-5] * 300
        for i in hits:
            energy[i] = 2.5e-4
            high[i] = 2.5e-5
        self.assertIsNone(score(True))

    def test_multi_switch_shorter_windows_keep_quality_bar(self):
        pcm = keystrokes(10)
        for index in (int(3.8 * RATE), int(8.8 * RATE)):
            pcm[index] = 1  # 每段后 1.2 秒各有一次削波，常规窗口全部不合格。
        clips = slicer.select_windows(pcm, segments=[(0, 5, "青轴"), (5, 10, "茶轴")], limit=2)
        self.assertEqual(len(clips), 2)
        for clip in clips:
            self.assertLessEqual(clip["end_sec"] % 5, 3.8)
            self.assertGreaterEqual(clip["end_sec"] - clip["start_sec"], 3)

    def test_multi_switch_cut_inside_short_anchor_and_respect_vad_bgm_and_subtitles(self):
        clips = self.slice_fixture(28, cards=[(0, "青轴"), (3.3, "茶轴"), (15, "红轴")],
                                   speech=[[3.3, 8]], bgm=[[8, 15]], cues=[(15, 23, "红轴")])
        early, late = sorted(clips, key=lambda c: c["start_sec"])
        self.assertEqual([early["attributed_switch"], late["attributed_switch"]], ["青轴", "红轴"])
        self.assertLessEqual(early["end_sec"], 3.05)
        self.assertGreaterEqual(late["start_sec"], 23.25)

    def test_top_three_and_single_switch_backfill_never_guess_conflicting_or_missing(self):
        for hints, names, expected in [
            (["茶轴"], [], ("茶轴", "single_switch", "video_metadata")),
            (["灰木轴 V4"], ["灰木轴V4"], ("灰木轴 V4", "single_switch", "video_metadata")),
            ([], ["海棠轴", "海棠轴", ""], ("海棠轴", "single_switch", "specs_backfill")),
            (["海棠轴"], ["冰羽轴"], (None, "multi_switch_ambiguous", "none")),
            ([], ["海棠轴", "冰羽轴"], (None, "multi_switch_ambiguous", "none")),
            ([], [""], (None, "unattributed", "none")),
        ]:
            with self.subTest(hints=hints, names=names):
                rows = [dict(start_sec=0, end_sec=0, switch_name=n) for n in names]
                clips = self.slice_fixture(20, hints=hints, specs={"variant_specs": rows})
                self.assertEqual(len(clips), 3)
                for clip in clips:
                    self.assertEqual((clip["attributed_switch"], clip["attribution_status"],
                                      clip["attribution_source"]), expected)

    def test_single_anchored_window_only_when_fully_covered(self):
        clips = self.slice_fixture(20, hints=["青轴", "茶轴"], chapters=[(0, 10, "茶轴")])
        self.assertEqual(len(clips), 3)
        self.assertEqual({c["attribution_status"] for c in clips}, {"anchored", "multi_switch_ambiguous"})
        for clip in clips:
            expected = ("茶轴", "chapter") if clip["end_sec"] <= 10 else (None, "none")
            self.assertEqual((clip["attributed_switch"], clip["attribution_source"]), expected)

    def test_timed_variant_specs_segments_and_subtitles_with_priority(self):
        for row, group in [({"switch_name": "青轴"}, "variant_specs"),
                           ({"summary": "青轴打字音"}, "classified_segments")]:
            with self.subTest(group=group):
                specs = {group: [dict(row, start_sec=1, end_sec=3)]}
                clip, = self.slice_fixture(hints=["青轴", "茶轴"], specs=specs)
                self.assertEqual((clip["attributed_switch"], clip["attribution_source"]), ("青轴", "specs"))
        clip, = self.slice_fixture(6, hints=["青轴", "茶轴"], cues=[(.1, .8, "茶轴")],
                                   specs={"classified_segments": [dict(start_sec=1, end_sec=2,
                                                                      is_competitor=True, summary="青轴")]})
        self.assertEqual((clip["attributed_switch"], clip["attribution_source"]), ("茶轴", "subtitle"))
        clip, = self.slice_fixture(6, hints=["青轴", "茶轴"], cards=[(0, "青轴")])
        self.assertEqual((clip["attributed_switch"], clip["attribution_source"]), ("青轴", "ocr"))

    def test_no_weak_anchor_for_distant_or_conflicting_mentions(self):
        rows = [dict(start_sec=1, end_sec=2, switch_name="青轴")]
        clip, = self.slice_fixture(20, hints=["青轴", "茶轴"], speech=[[0, 15]], specs={"variant_specs": rows})
        self.assertEqual(clip["attribution_status"], "multi_switch_ambiguous")
        rows.append(dict(start_sec=2, end_sec=3, switch_name="茶轴"))
        clip, = self.slice_fixture(hints=["青轴", "茶轴"], specs={"variant_specs": rows})
        self.assertEqual(clip["attribution_status"], "multi_switch_ambiguous")

    def test_switch_product_defaults_to_target_and_rejects_foreign_anchors(self):
        clip, = self.slice_fixture(product="KM0904", title="Hi75 打字音")
        self.assertEqual((clip["attributed_switch"], clip["host_board_hint"]), ("冰魄轴", "Hi75"))
        clips = self.slice_fixture(24, product="KM0904", title="KK64 打字音",
                                   hints=["冰魄轴", "灰木轴"], cards=[(1, "冰魄轴"), (12, "灰木轴")])
        self.assertEqual(len(clips), 2)
        for clip in clips:
            self.assertEqual((clip["attributed_switch"], clip["host_board_hint"]), ("冰魄轴", "KK64"))
            self.assertLessEqual(clip["end_sec"], 12)
        self.assertEqual(self.slice_fixture(24, product="KM0904", hints=["冰魄轴", "灰木轴"],
                                            cards=[(1, "茶轴"), (12, "灰木轴")]), [])

    def test_switch_product_single_foreign_anchor_or_unresolved_roundup_not_playable(self):
        clips = self.slice_fixture(20, product="KM0904", hints=["冰魄轴", "灰木轴"], chapters=[(0, 10, "灰木轴")])
        self.assertTrue(clips)
        self.assertIn("multi_switch_ambiguous", {clip["attribution_status"] for clip in clips})
        self.assertTrue(all(c["attribution_status"] in ("multi_switch_ambiguous", "other_switch") for c in clips))

    def test_window_crossing_foreign_anchor_cannot_fall_back_to_target(self):
        clip, = self.slice_fixture(product="KM0904", hints=["冰魄轴"], chapters=[(0, 3, "茶轴")])
        self.assertEqual((clip["attributed_switch"], clip["attribution_status"]),
                         (None, "multi_switch_ambiguous"))

    def test_noisy_embedded_switch_in_asr_or_ocr_does_not_override_target(self):
        clip, = self.slice_fixture(6, product="KM0949", title="ATK RS7 试打", hints=["磁玉轴"],
                                   cards=[(0, "瓷玉轴的换色")], cues=[(.1, .6, "就是换这个加德龙新出的词语轴")])
        self.assertEqual((clip["attributed_switch"], clip["attribution_source"], clip["host_board_hint"]),
                         ("磁玉轴", "video_metadata", "ATK RS7"))

    def test_mixed_chapter_and_ocr_strict_boundaries(self):
        clips = self.slice_fixture(24, hints=["茶轴", "冰羽轴"],
                                   chapters=[(0, 12, "茶轴")], cards=[(1, "冰羽轴")])
        self.assertEqual(len(clips), 4)
        for clip in clips:
            if clip["start_sec"] < 12:
                self.assertLessEqual(clip["end_sec"], 12)
                self.assertEqual(clip["attribution_source"], "chapter")
            else:
                self.assertEqual(clip["attribution_source"], "ocr")

    def test_multi_switch_metadata_inside_one_spec_field_cannot_mark_single_switch(self):
        clip, = self.slice_fixture(specs={"variant_specs": [
            dict(start_sec=1, end_sec=3, switch_name="海棠轴/冰羽轴")]})
        self.assertEqual((clip["attributed_switch"], clip["attribution_status"]), (None, "multi_switch_ambiguous"))

    def write_archive(self):
        directory = self.config.asset_dir(*self.key)
        directory.mkdir(parents=True)
        source = directory / "audio.wav"
        pcm = keystrokes(5, 48000)
        with wave.open(str(source), "wb") as output:
            output.setparams((2, 2, 48000, 0, "NONE", ""))
            output.writeframes(array("h", (int(x * 32767) for x in pcm for _ in range(2))))
        audio = AudioMeta(source.name, "pcm_s16le", 48000, 2, source.stat().st_size,
                          hashlib.sha256(source.read_bytes()).hexdigest(), True, 5)
        meta = RawMeta(*self.key, "https://example.org", "打字音", ["KM0001"], "typing",
                       False, 5, audio, 1, color_hints=["白色"], switch_hints=["青轴"])
        voice = VoiceInfo("test", 5, 0, 0, [], [])
        (directory / "meta.json").write_text(meta.to_json(), encoding="utf-8")
        (directory / "voice.json").write_text(voice.to_json(), encoding="utf-8")
        (directory / "timeline.srt").write_text(format_srt([(0, 0.1, "试听")]), encoding="utf-8")
        self.enterContext(patch.object(slicer, "_decode_pcm", return_value=pcm[::3]))
        self.enterContext(patch.object(slicer, "resolve_ffmpeg", return_value="ffmpeg"))
        self.enterContext(patch.object(download, "resolve_ffmpeg", return_value="ffmpeg"))
        return source

    def test_three_seconds_at_44100_hz_selects_exactly_132300_frames(self):
        # BV19rtMzeEsK 在 14.95s 处用输入时间戳 seek 再按 -t 截取会少一帧。
        audio = AudioMeta("audio.m4a", "aac", 44100, 2, 1, "a" * 64, True, 30)
        window = dict(start_sec=14.95, end_sec=17.95)

        def cut(command, **kwargs):
            self.assertIn("atrim=start_sample=659295:end_sample=791595", command)
            with wave.open(command[-1], "wb") as out:
                out.setparams((2, 2, 44100, 0, "NONE", ""))
                out.writeframes(array("h", [100, 50]) * 132300)

        result = AudioMeta("audio.wav", "pcm_s16le", 44100, 2, 1, "a" * 64, True, 3)
        with (patch.object(slicer, "resolve_ffmpeg", return_value="ffmpeg"),
              patch.object(subprocess, "run", side_effect=cut),
              patch.object(slicer, "verify_audio", return_value=result)):
            clip = slicer._cut(audio.file, audio, window, self.config.root, 1)
        self.assertEqual(clip["duration_sec"], 3)

    def test_stereo_archive_cut_and_verified_at_original_rate(self):
        source = self.write_archive()
        original = source.read_bytes()
        dest = self.config.clips_dir(*self.key)

        def ffmpeg(command, **kwargs):
            self.assertNotIn("-ar", command)
            self.assertNotIn("-ac", command)
            if "-c:a" in command:
                self.assertEqual(command[command.index("-i") + 1], str(source))
                self.assertEqual(command[command.index("-c:a") + 1], "pcm_s16le")
                self.assertTrue(Path(command[-1]).is_relative_to(dest))
                with wave.open(str(source)) as inp, wave.open(command[-1], "wb") as out:
                    out.setparams(inp.getparams())
                    trim = command[command.index("-af") + 1]
                    start, end = (int(arg.split("=")[-1]) for arg in trim.split(":"))
                    inp.setpos(start)
                    out.writeframes(inp.readframes(end - start))
            return subprocess.CompletedProcess(command, 0, "out_time_us=4500000\nprogress=end\n",
                                               "Stream #0:0: Audio: pcm_s16le, 48000 Hz, stereo, s16\n")

        with patch.object(subprocess, "run", side_effect=ffmpeg):
            manifest = slicer.slice_asset(self.config, self.asset)
        self.assertEqual(manifest, json.loads((dest / "clips.json").read_text("utf-8")))
        self.assertEqual(manifest["source_audio_sample_rate"], 48000)
        self.assertEqual(manifest["switch_hints"], ["青轴"])
        self.assertEqual(manifest["color_hints"], ["白色"])
        clip, = manifest["clips"]
        self.assertEqual((clip["attributed_switch"], clip["attribution_status"],
                          clip["attribution_source"], clip["host_board_hint"]),
                         ("青轴", "single_switch", "video_metadata", None))
        self.assertEqual((clip["rank"], clip["file"]), (1, "clip_01.wav"))
        self.assertEqual((clip["sample_rate"], clip["channels"], clip["duration_sec"]), (48000, 2, 4.5))
        self.assertEqual(clip["sha256"], hashlib.sha256((dest / clip["file"]).read_bytes()).hexdigest())
        self.assertEqual(source.read_bytes(), original)

    def test_no_clip_writes_empty_manifest_without_cutting(self):
        self.write_archive()
        dest = self.config.clips_dir(*self.key)
        dest.mkdir(parents=True)
        (dest / "clip_01.wav").write_bytes(b"stale")
        with patch.object(slicer, "_decode_pcm", return_value=[0.] * (5 * RATE)), \
                patch.object(subprocess, "run") as cut:
            manifest = slicer.slice_asset(self.config, self.asset)
        cut.assert_not_called()
        self.assertEqual(manifest["clips"], [])
        self.assertEqual(manifest, json.loads((dest / "clips.json").read_text("utf-8")))
        self.assertEqual(list(dest.glob("*.wav")), [])

    def test_invalid_rate_or_channels_does_not_replace_prior_result(self):
        self.write_archive()
        dest = self.config.clips_dir(*self.key)
        dest.mkdir(parents=True)
        (dest / "clips.json").write_text("{}", encoding="utf-8")
        for rate, channels, duration in ((16000, 2, 4.5), (48000, 1, 4.5), (48000, 2, 2.8)):
            output = AudioMeta("audio.wav", "pcm_s16le", rate, channels, 1, "a" * 64, True, duration)
            with patch.object(subprocess, "run"), patch.object(slicer, "verify_audio", return_value=output):
                with self.assertRaises(ValueError):
                    slicer.slice_asset(self.config, self.asset)
            self.assertEqual((dest / "clips.json").read_text("utf-8"), "{}")
            self.assertEqual(list(dest.iterdir()), [dest / "clips.json"])

    def test_clipped_original_channel_hidden_by_mono_mix_is_rejected(self):
        self.write_archive()

        def clipped(command, **kwargs):
            with wave.open(command[-1], "wb") as out:
                out.setparams((2, 2, 48000, 0, "NONE", ""))
                out.writeframes(array("h", [32767, 0]) * 216000)

        output = AudioMeta("audio.wav", "pcm_s16le", 48000, 2, 1, "a" * 64, True, 4.5)
        with patch.object(subprocess, "run", side_effect=clipped), \
                patch.object(slicer, "verify_audio", return_value=output):
            self.assertEqual(slicer.slice_asset(self.config, self.asset)["clips"], [])
        self.assertEqual(list(self.config.clips_dir(*self.key).glob("*.wav")), [])
