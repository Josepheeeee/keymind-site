"""合成瞬态和干扰对照，只在内存生成测试信号。"""
import unittest
from unittest.mock import patch

import numpy as np

from pipelines.video_intake.audio import LENGTH, RATE, _card_ranges, metrics, select, speech


def knocks(seconds):
    """具有随机起始相位、间距和短衰减尾部的宽带敲击。"""
    rng = np.random.default_rng(1205)
    x = rng.normal(0, 4, round(seconds * RATE))
    start = RATE // 20
    while start + 480 < len(x):
        pulse = rng.normal(0, 3200, 480) * np.exp(-np.arange(480)/95)
        x[start:start+480] += pulse
        start += rng.integers(1350, 2600)
    return x.astype("<i2")


class AcousticTests(unittest.TestCase):
    def test_clip_in_short_gap(self):
        x = knocks(8)
        spans = [(0, 1.08), (4.15, 8)]
        clips = select(x, [(0, 8)], spans)
        self.assertEqual(len(clips), 1)
        a, b = clips[0]
        self.assertTrue(1.08 <= a and b <= 4.15)
        result = metrics(x[round(a*RATE):round(b*RATE)])
        self.assertGreaterEqual(result["broadband_hits"], 5)
        self.assertTrue(result["accepted"])

    def test_no_silence_clipping_or_digital_spikes(self):
        x = knocks(2)
        for sample in (32760, -32768):
            y = x.copy()
            y[10] = sample
            self.assertEqual(select(y, [(0, 2)], []), [])
        self.assertFalse(select(x // 100, [(0, 2)], []))
        self.assertFalse(select(np.zeros_like(x), [(0, 2)], []))
        y = np.zeros_like(x)
        y[320::2000] = 9000
        self.assertFalse(select(y, [(0, 2)], []))

    def test_tonal_bursts_and_continuous_background(self):
        # 旁白由上游 VAD 和字幕共同封锁；条带音调与持续底噪还要过频谱检查。
        tone = np.sin(2 * np.pi * np.arange(LENGTH) * 400 / RATE)
        gate = np.zeros(LENGTH)
        for i in (3, 16, 30, 47, 68, 89, 101, 126, 146, 161, 178):
            gate[i*160:(i+3)*160] = 6000
        m = metrics((tone * gate).astype("<i2"))
        self.assertGreaterEqual(m["hits"], 5)
        self.assertFalse(m["accepted"])
        self.assertFalse(select((tone * 6000).astype("<i2"), [(0, 2)], []))
        noise = np.random.default_rng(18).normal(0, 1000, LENGTH)
        self.assertFalse(select(noise.astype("<i2"), [(0, 2)], []))
        self.assertFalse(select(knocks(6), [(0, 6)], [(0, 6)]))

    def test_nonoverlap_and_no_stitch(self):
        x = knocks(7)
        self.assertFalse(select(x, [(1, 2.8), (2.8, 4.5)], []))
        clips = select(x, [(0, 7)], [(0, .32), (6.32, 7)])
        self.assertEqual(len(clips), 3)
        self.assertTrue(all(b <= c for (_, b), (c, _) in zip(clips, clips[1:])))

    def test_loop_and_isolated_pop(self):
        self.assertFalse(metrics(np.tile(knocks(1), 2))["accepted"])
        x = knocks(2) // 4
        x[1000] = 29500
        self.assertFalse(metrics(x)["accepted"])

    def test_continuous_tones_under_realistic_transients(self):
        x = knocks(2)
        t = np.arange(LENGTH)/RATE
        mixed = x + 320*np.sin(2*np.pi*480*t) + 280*np.sin(2*np.pi*740*t)
        result = metrics(mixed.astype("<i2"))
        self.assertGreaterEqual(result["broadband_hits"], 5)
        self.assertGreater(result["sustained"], .25)
        self.assertFalse(result["accepted"])

    def test_card_intervals_keep_absolute_time(self):
        self.assertEqual(_card_ranges([]), [])
        self.assertEqual(_card_ranges([(8, 12), (12, 13.5), (11.5, 12.5), (1.6, 3.8)]),
                         [(2, 4), (8, 13)])

    def test_vad_uses_previous_tail_and_zero_pads_only_last_block(self):
        x = np.arange(1041, dtype="<i2")
        frames = []

        def capture(_, inputs):
            frames.append(inputs["input"].copy()[0])
            return np.array(.6), inputs["state"]

        with patch("pipelines.video_intake.audio.vad") as vad:
            vad.return_value.run.side_effect = capture
            self.assertEqual(speech(x), [(0, len(x)/RATE)])
        padded = np.pad(x.astype(np.float32)/32768, (64, 1536-len(x)))
        for i, frame in enumerate(frames):
            np.testing.assert_array_equal(frame, padded[i*512:i*512+576])
