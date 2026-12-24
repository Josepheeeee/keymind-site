"""云端分段与浏览器录音对齐。不访问语音服务。"""
import unittest
from demo.asr import BLOCK, Utterance

QUIET = bytes(BLOCK)
VOICE = b'\x00\x08' * (BLOCK//2)


class PhraseTests(unittest.TestCase):
    def test_length_excludes_idle_audio_and_includes_tail(self):
        clips = []
        voice = Utterance(remote=lambda data: clips.append(data) or '一把键盘')
        for block in [QUIET]*20+[VOICE]*4+[QUIET]*6:
            self.assertEqual(voice.accept(block), [])
        result = voice.accept(QUIET)[0]
        self.assertEqual(result['audioBytes'],len(clips[0]))
        self.assertLess(result['audioBytes'],20*BLOCK)
        self.assertEqual(voice.accept(VOICE, final=True)[0]['audioBytes'],BLOCK)

    def test_long_sentence_waits_for_pause(self):
        clips = []
        voice = Utterance(remote=lambda data: clips.append(data) or '我还没说完')
        for _ in range(106):
            self.assertFalse(voice.accept(VOICE))
        for _ in range(7):
            voice.accept(QUIET)
        self.assertEqual(len(clips),1)
        self.assertTrue(clips[0].startswith(VOICE*106))

    def test_maximum_and_legacy(self):
        for limit in (10,15):
            voice = Utterance(remote=lambda _: '收到', max_seconds=limit)
            for _ in range(limit*10-1):
                self.assertFalse(voice.accept(VOICE))
            self.assertEqual(voice.accept(VOICE)[0]['audioBytes'],limit*10*BLOCK)
