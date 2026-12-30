import hashlib
import math
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pipelines.video_intake import asr, ocr
from pipelines.video_intake.schemas import Product


class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.product = Product("KM0001", "键盘", "WOBKEY", "Rainy 75")
        self.meta = SimpleNamespace(
            platform="bilibili", duration_sec=10, video_type="review", audio=SimpleNamespace(file="audio.m4a"),
            title="Rainy75 评测", description="", chapters=[], is_compilation=False,
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.timeline = self.directory / "timeline.srt"
        self.native = self.directory / "native.srt"
        self.transcriber = asr.Transcriber(SimpleNamespace(root=self.directory))
        self.backend = Mock(engine="silero-vad", source="asr_sensevoice")
        self.backend.detect.return_value = [(1, 3)]
        self.transcriber.backend = self.backend
        pcm = patch.object(asr, "_decode_pcm", return_value=[0.0] * (10 * 16000))
        pcm.start()
        self.addCleanup(pcm.stop)

    def transcribe(self):
        return self.transcriber.transcribe(self.meta, [self.product], self.directory)

    def test_srt_milliseconds_bom_and_invalid_cues(self):
        cues = [(0.0, 0.456, "键帽\n键盘"), (3601.009, 3612.0, "Switch")]
        text = asr.format_srt(cues)
        self.assertIn("01:00:01,009 --> 01:00:12,000", text)
        self.assertEqual(asr.parse_srt("\ufeff" + text.replace("\n", "\r\n")), cues)
        self.assertTrue(asr.validate_srt(text, 3612))
        self.assertFalse(asr.validate_srt(text, 3611))
        for bad in ("", "冒名顶替", text.replace("00:12,000", "00:61,000"),
                    text.replace("Switch", "   "), text.replace("01:00:01,009", "00:00:00,240"),
                    text.replace("00:00:00,456", "00:00:00,000"), text.replace("\n\n", "\n")):
            self.assertFalse(asr.validate_srt(bad, 5000))

    def test_hotwords_include_aliases_and_domain_terms(self):
        switch = Product("KM0949", "轴体", "Gateron (佳达隆)", "磁玉轴 (Magnetic Jade)")
        words = asr.build_hotwords([self.product, switch])
        for word in ("Gateron", "佳达隆", "磁玉轴", "Magnetic Jade", "Rainy75", "卫星轴", "Gasket"):
            self.assertIn(word, words)
        self.assertEqual(words, asr.build_hotwords([self.product, switch, switch]))

    def test_native_cc_avoids_recognizer_but_runs_vad(self):
        self.native.write_text(asr.format_srt([(0, 2.3, "原生字幕")]), encoding="utf-8-sig")
        subtitle, voice = self.transcribe()
        self.assertEqual(subtitle.source, "native_cc")
        self.assertEqual(subtitle.sha256, hashlib.sha256(self.timeline.read_bytes()).hexdigest())
        self.assertEqual(voice.voice_spans, [[1, 3]])
        self.assertEqual(voice.bgm_spans, [])
        self.assertEqual(voice.speech_ratio, 0.2)
        self.backend.recognize.assert_not_called()

    def test_fallback_tags_and_temporal_alignment(self):
        self.native.write_text("非法 SRT", encoding="utf-8")
        self.backend.recognize.return_value = ("<|zh|><|BGM|>声音", "")
        subtitle, voice = self.transcribe()
        self.assertEqual(subtitle.source, "asr_sensevoice")
        self.assertEqual(voice.bgm_ratio, 0.2)
        self.assertIn("Rainy75", self.backend.recognize.call_args.args[1])
        self.assertEqual(asr.parse_srt(self.timeline.read_text(encoding="utf-8")), [(1, 3, "声音")])
        self.meta.platform = "douyin"
        self.native.write_text(asr.format_srt([(0, 1, "错误来源")]), encoding="utf-8")
        self.assertEqual(self.transcribe()[0].source, "asr_sensevoice")

    def test_submillisecond_vad_does_not_invert_srt_or_invoke_recognizer(self):
        self.backend.detect.return_value = [(1.0006, 1.0009), (2.0, 4.0), (4.5, 4.5002)]
        self.backend.recognize.return_value = ("有效口播", "")
        subtitle, _ = self.transcribe()
        self.assertEqual(self.backend.recognize.call_count, 1)
        self.assertEqual(subtitle.line_count, 1)
        self.assertEqual(asr.parse_srt(self.timeline.read_text("utf-8")), [(2.0, 4.0, "有效口播")])

    def test_empty_pcm_chunk_is_skipped_before_recognition(self):
        self.backend.detect.return_value = [(0.1006, 0.9007), (2, 4)]
        self.backend.recognize.return_value = ("声音", "")
        with patch.object(asr, "_decode_pcm", return_value=[0.0] * asr.RATE):
            self.transcribe()
        self.assertEqual(self.backend.recognize.call_count, 1)
        self.assertEqual(asr.parse_srt(self.timeline.read_text("utf-8")), [(0.101, 0.9, "声音")])

    def test_touching_vad_spans_merge_into_one_cue(self):
        self.backend.detect.return_value = [(1.0, 2.0), (2.0, 3.0)]
        self.backend.recognize.return_value = ("连续口播", "")
        _, voice = self.transcribe()
        self.assertEqual(voice.voice_spans, [[1.0, 3.0]])
        self.assertEqual(self.backend.recognize.call_count, 1)
        self.assertEqual(asr.parse_srt(self.timeline.read_text("utf-8")), [(1.0, 3.0, "连续口播")])

    def test_short_speech_typing_removes_stale_subtitle(self):
        self.meta.video_type = "typing"
        self.backend.detect.return_value = [(0, 0.6), (1, 1.8)]
        self.timeline.write_bytes(b"stale")
        subtitle, voice = self.transcribe()
        self.assertEqual(subtitle.source, "none")
        self.assertFalse(self.timeline.exists())
        self.assertAlmostEqual(voice.speech_ratio, 0.14)
        self.backend.recognize.assert_not_called()
        self.backend.detect.return_value = [(0, 1.5)]
        self.backend.recognize.return_value = ("口播", "")
        self.assertEqual(self.transcribe()[0].source, "asr_sensevoice")

    def test_typing_tone_with_empty_asr_preserves_both_timelines(self):
        # 真实 440 Hz AAC 样本，FSMN 误判为口播，SeACo 返回空文本。
        self.meta.video_type = "typing"
        self.backend.detect.return_value = [(0.2, 2.98)]
        self.backend.recognize.return_value = ("", "")
        self.transcriber.bgm_detector = lambda samples: [[0, 3]]
        self.timeline.write_bytes(b"stale")
        subtitle, voice = self.transcribe()
        self.assertEqual(subtitle.source, "none")
        self.assertEqual(voice.voice_spans, [[0.2, 2.98]])
        self.assertEqual(voice.bgm_spans, [[0, 3]])
        self.assertFalse(self.timeline.exists())
        self.backend.recognize.return_value = ("保留真实口播", "")
        self.assertEqual(self.transcribe()[0].line_count, 1)

    def test_empty_asr_does_not_hide_reviews_or_uncovered_speech(self):
        self.backend.detect.return_value = [(0.2, 2.98), (4, 6)]
        self.backend.recognize.return_value = ("", "")
        self.transcriber.bgm_detector = lambda samples: [[0, 10]]
        with self.assertRaises(ValueError):
            self.transcribe()
        self.meta.video_type = "typing"
        self.transcriber.bgm_detector = lambda samples: [[0, 3], [4.1, 6]]
        with self.assertRaises(ValueError):
            self.transcribe()
        self.backend.recognize.side_effect = RuntimeError("推理失败")
        self.transcriber.bgm_detector = lambda samples: [[0, 10]]
        with self.assertRaises(RuntimeError):
            self.transcribe()

    def test_cuda_model_preparation_separate_from_local_inference(self):
        hub = Mock()
        torch = Mock()
        funasr = Mock()
        vad, recognizer = Mock(), Mock()
        funasr.AutoModel.side_effect = [vad, recognizer]
        vad.generate.return_value = [{"value": [[1000, 3000]]}]
        recognizer.generate.return_value = [{"text": "键盘"}]
        with patch.dict(sys.modules, {"torch": torch, "funasr": funasr, "numpy": Mock(),
                                      "modelscope.hub.snapshot_download": hub}):
            asr.prepare_cuda_models(self.directory)
            self.assertEqual(hub.snapshot_download.call_count, 3)
            self.assertEqual(hub.snapshot_download.call_args_list[0].args[0], asr.SEACO_MODEL)
            for call in hub.snapshot_download.call_args_list:
                Path(call.kwargs["local_dir"]).mkdir(parents=True)
            hub.reset_mock()
            torch.cuda.is_available.return_value = True
            self.transcriber.backend = None
            subtitle, voice = self.transcribe()
            self.assertEqual(subtitle.source, "asr_funasr")
            self.assertEqual(voice.voice_spans, [[1, 3]])
            self.assertIn("Rainy75", recognizer.generate.call_args.kwargs["hotword"])
            for call in funasr.AutoModel.call_args_list:
                self.assertTrue(call.kwargs["local_files_only"])
                self.assertFalse(call.kwargs["check_latest"])
                self.assertTrue(call.kwargs["disable_pbar"])
                self.assertTrue(call.kwargs["disable_update"])
                self.assertEqual(call.kwargs["device"], "cuda:0")
                self.assertTrue(Path(call.kwargs["model"]).is_dir())
            self.assertTrue(funasr.AutoModel.call_args.kwargs["punc_model"].endswith("ct-punc"))
            vad.generate.return_value = [{"key": "silent", "value": []}]
            self.meta.video_type = "typing"
            recognizer.reset_mock()
            self.assertEqual(self.transcribe()[0].source, "none")
            recognizer.generate.assert_not_called()
            hub.snapshot_download.assert_not_called()
            torch.cuda.is_available.return_value = False
            self.assertIsInstance(asr._load_backend(self.directory), asr._SenseVoice)

    def test_empty_review_fails_and_tonal_estimation_rejects_clicks(self):
        self.backend.detect.return_value = []
        with self.assertRaises(ValueError):
            self.transcribe()
        tone = [0.25 * math.sin(i * 440 * math.tau / 16000) for i in range(32000)]
        self.assertEqual(asr.estimate_bgm(tone), [[0.0, 2.0]])
        self.assertEqual(asr.estimate_bgm(([1.0] + [0.0] * 1599) * 20), [])

    def test_ocr_only_when_necessary_and_confined_to_chapters(self):
        products = [self.product]
        self.assertFalse(ocr.needs_ocr(self.meta, products, ""))
        self.meta.title = "试用分享"
        self.assertTrue(ocr.needs_ocr(self.meta, products, ""))
        self.assertFalse(ocr.needs_ocr(self.meta, products, "Rainy75"))
        self.meta.is_compilation = True
        self.assertTrue(ocr.needs_ocr(self.meta, products, "Rainy75"))
        self.meta.chapters = [{"title": "Rainy 75", "start_sec": 3, "end_sec": 6}]
        self.assertFalse(ocr.needs_ocr(self.meta, products, ""))
        self.meta.platform = "douyin"
        self.assertTrue(ocr.needs_ocr(self.meta, products, ""))
        times = list(ocr.sample_times(self.meta, products))
        self.assertTrue(times and all(3 <= t < 6 for t in times))
        self.meta.chapters = [{"title": "开头", "start_sec": 0, "end_sec": 2},
                              {"title": "试打", "start_sec": 4, "end_sec": 8}]
        times = list(ocr.sample_times(self.meta, products))
        self.assertTrue(times and all(4 <= t < 8 for t in times))

    def test_multi_switch_requires_separate_bilibili_chapters_for_every_hint(self):
        meta = self.meta
        meta.switch_hints = ["海棠轴", "冰羽轴", "流星轴"]
        for kind in ("review", "typing"):
            meta.video_type = kind
            self.assertTrue(ocr.needs_ocr(meta, [self.product], "Rainy75 海棠轴 冰羽轴 流星轴"))
        meta.chapters = [{"title": "Rainy 75 海棠轴", "start_sec": 0, "end_sec": 3},
                         {"title": "冰羽轴 / 流星轴", "start_sec": 3, "end_sec": 6},
                         {"title": "流星轴试打", "start_sec": 6, "end_sec": 10},
                         {"title": "冰羽轴", "start_sec": 10, "end_sec": 12}]
        meta.is_compilation = True
        self.assertTrue(ocr.needs_ocr(meta, [self.product]))
        self.assertEqual(list(ocr.sample_times(meta, [self.product])), [1, 3, 5, 7, 9])
        meta.chapters[1]["title"] = "冰羽轴"
        self.assertFalse(ocr.needs_ocr(meta, [self.product]))
        meta.chapters[0]["title"] = "海棠轴"
        self.assertTrue(ocr.needs_ocr(meta, [self.product]))  # 合集仍缺型号章节
        meta.is_compilation = False
        self.assertFalse(ocr.needs_ocr(meta, [self.product]))
        meta.platform = "douyin"
        self.assertTrue(ocr.needs_ocr(meta, [self.product]))

    def test_dense_sampling_switches_step_after_240_seconds_only_for_multi_switch(self):
        self.meta.switch_hints = ["轻羽轴", "焦糖拿铁轴", "风灵轴"]
        for duration, step in [(240, 2), (241, 3)]:
            self.meta.duration_sec = duration
            self.assertEqual(list(ocr.sample_times(self.meta, [self.product])), list(range(1, duration, step)))
        self.meta.switch_hints = ["风灵轴"]
        self.assertFalse(ocr.needs_ocr(self.meta, [self.product]))
        self.assertEqual(list(ocr.sample_times(self.meta, [self.product])), list(range(1, 241, 5)))

    def test_only_one_moving_quadrant_with_four_labels_can_anchor_an_ocr_frame(self):
        def frame(*moving):
            return bytes(80 if (y // 36 * 2 + x // 64) in moving else 0
                         for y in range(72) for x in range(128))

        for motion, expected in [((2,), 2), ((0, 1), None), ((), None)]:
            self.assertEqual(ocr._moving_panel((frame() + frame(*motion)) * 2), expected)
        self.assertIsNone(ocr._moving_panel(b""))
        self.assertIsNone(ocr._moving_panel(frame() * 2 + frame(0) * 2))  # 只有一次切镜
        self.meta.switch_hints = ["轻羽轴", "风灵轴"]
        self.meta.duration_sec = 2
        video = self.directory / "ocr.mp4"
        video.touch()
        rows = [([[x, y]], label, 0.96) for x, y, label in [
            (10, 10, "轻羽轴"), (330, 10, "焦糖拿铁轴V2"), (10, 190, "风灵轴"), (330, 190, "云母轴")]]
        engine = ocr.OcrEngine(SimpleNamespace())
        engine.reader = Mock(return_value=(rows, None))
        png = b"\x00" * 16 + (640).to_bytes(4) + (360).to_bytes(4)
        with (patch.object(ocr, "_frame", return_value=png),
              patch.object(ocr, "_scene_times", return_value=[0.6]),
              patch.object(ocr, "_panel_frames", side_effect=[(frame() + frame(2)) * 2, frame() * 4])):
            cards = engine.process(self.meta, [self.product], self.directory)
        self.assertEqual([c.text for c in cards if c.active_panel], ["风灵轴"])
        self.assertEqual([c.time_sec for c in cards], [0.6] * 4 + [1] * 4)
        self.assertEqual([c.active_panel for c in cards[4:]], [None] * 4)

    def test_ocr_sibling_chapter_does_not_clear_ambiguity(self):
        product = Product("KM0028", "键盘", "狼蛛 (AULA)", "F75")
        self.meta.is_compilation = True
        self.meta.chapters = [{"title": "狼蛛 F75 Pro", "start_sec": 0, "end_sec": 3},
                              {"title": "试打", "start_sec": 3, "end_sec": 7}]
        self.assertTrue(ocr.needs_ocr(self.meta, [product]))
        engine = ocr.OcrEngine(SimpleNamespace())
        with self.assertRaises(FileNotFoundError):
            engine.process(self.meta, [product], self.directory)
        (self.directory / "ocr.mp4").touch()
        engine.reader = Mock(return_value=([[None, "F75", 0.95]], None))
        with patch.object(ocr, "_frame", return_value=b"frame"):
            cards = engine.process(self.meta, [product], self.directory)
        self.assertEqual([(c.time_sec, c.text) for c in cards], [(4, "F75")])
