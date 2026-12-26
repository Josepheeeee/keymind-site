"""离线生成双声道 48 kHz 原音，模拟 FFmpeg 边界，实际执行检测与摘要校验。"""
from array import array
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
                    inp.setpos(round(float(command[command.index("-ss") + 1]) * 48000))
                    out.writeframes(inp.readframes(round(float(command[command.index("-t") + 1]) * 48000)))
            return subprocess.CompletedProcess(command, 0, "out_time_us=4500000\nprogress=end\n",
                                               "Stream #0:0: Audio: pcm_s16le, 48000 Hz, stereo, s16\n")

        with patch.object(subprocess, "run", side_effect=ffmpeg):
            manifest = slicer.slice_asset(self.config, self.asset)
        self.assertEqual(manifest, json.loads((dest / "clips.json").read_text("utf-8")))
        self.assertEqual(manifest["source_audio_sample_rate"], 48000)
        self.assertEqual(manifest["switch_hints"], ["青轴"])
        self.assertEqual(manifest["color_hints"], ["白色"])
        clip, = manifest["clips"]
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
