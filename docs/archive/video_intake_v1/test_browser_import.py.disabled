import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipelines.video_intake import browser_import as importer


class BrowserImport(unittest.TestCase):
    bv = "BV1vZ4y1r7JJ"
    first = bv+"_p1"
    second = bv+"_p2"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base/f"视频标题_{self.bv}.srt"
        self.src.write_text("1\n00:00:00,100 --> 00:00:01,200\n试听\n", encoding="utf8")

    def test_titled_subtitle_dedup_and_conflict(self):
        original = self.src.read_bytes()
        target = self.base/"视频补采/字幕"/(self.first+".srt")
        allowed = {self.first, "BV1Rb4y1R7N7_p2"}
        for result in ("已导入", "同内容去重"):
            self.src.write_bytes(original)
            self.assertEqual(importer.ingest(self.src, self.base, allowed, {}), result)
            self.assertFalse(self.src.exists())
            self.assertEqual(target.read_bytes(), original)
        self.src.write_bytes(original+b"other")
        with self.assertRaisesRegex(ValueError, "冲突"):
            importer.ingest(self.src, self.base, allowed, {})
        self.assertTrue(self.src.exists())
        self.assertEqual(target.read_bytes(), original)

    def test_titled_video_validated_before_removal(self):
        video = self.src.with_suffix(".mp4")
        video.write_bytes(b"\x00\x00\x00\x18ftypisom")
        target = self.base/"cache"/self.first/"source.mp4"
        with patch.object(importer.media,"video_duration",return_value=6000), \
                patch.object(importer.media,"decode",side_effect=[2000,6000]):
            with self.assertRaisesRegex(ValueError,"音画"):
                importer.ingest(video,self.base,{self.first},{})
            self.assertTrue(video.exists())
            self.assertFalse(target.exists())
            importer.ingest(video,self.base,{self.first},{})
        self.assertTrue(target.exists())
        self.assertFalse(video.exists())

    def test_ambiguous_or_unlisted_keeps_source(self):
        for name, allowed in [
            (self.src.stem, {self.first, self.second}),
            (self.bv, {self.first, self.second}),
            (self.src.stem, {self.second}),
            (self.src.stem, set()),
            (self.bv+"_BV1Rb4y1R7N7", {self.first}),
            (self.bv+"_p1_p2", {self.first}),
            (self.bv+"_p2", {self.first}),
            (self.bv+"x", {self.first}),
        ]:
            with self.subTest(name=name, allowed=allowed):
                src = self.base/(name+".srt")
                src.write_bytes(self.src.read_bytes())
                with self.assertRaises(ValueError):
                    importer.ingest(src,self.base,allowed,{})
                self.assertTrue(src.exists())

    def test_explicit_part_or_verified_mapping(self):
        for stem in ("标题_"+self.bv+"_P02", self.bv+" 第2P", "分P2_"+self.bv):
            self.assertEqual(importer.identity(stem,{self.first,self.second}),self.second)
        importer.ingest(self.src,self.base,{self.first,self.second},{self.src.name:self.second})
        self.assertTrue((self.base/"视频补采/字幕"/(self.second+".srt")).exists())
