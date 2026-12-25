import tempfile
import csv
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
from pipelines.video_intake import rules, __main__ as cli
from pipelines.video_intake.core import active, pieces

from pipelines.video_intake.core import cut, extract, inspect_wav, parse, queue, stage, windows
from pipelines.video_intake.catalog import links

SRT = """1
00:00:00,000 --> 00:00:01,000
F24 pm LEOBRK 3.5mm 裸按听听

2
00:00:09,000 --> 00:00:11,000
上机打字音
"""


class Intake(unittest.TestCase):
    def test_clean_tags(self):
        cue = {"text": "享介绍几款轴，推出的几款轴，是一个段落轴、灵动轴，上机，POM定位板"}
        self.assertEqual(extract([cue])[0]["tags"], ["段落轴", "灵动轴", "上机", "POM", "定位板"])

    def test_rule_override(self):
        path = self.root/"rules.json"
        path.write_text(json.dumps({"tags":["测试轴"], "suspects":{"q.1":"待核"},
                                    "videos":{"x":{"frameHint":{"ms":123}}}}))
        config = rules.load(path)
        row = extract([{"text":"Q.1 Qx1 PQ.1 测试轴 线性轴"}], config)[0]
        self.assertEqual(row["conflicts"], ["Q.1"])
        self.assertEqual(row["tags"], ["测试轴"])
        self.assertEqual(config["videos"]["x"]["frameHint"]["ms"], 123)

    def test_segment_inventory(self):
        one = dict(start=0, end=6000, 原表ID="id", versionId="v", 方式="裸按")
        two = dict(start=6000, end=11000, 原表ID="id", configuration="自装", 键位="空格")
        with self.assertRaises(ValueError):
            rules.validate({"segments":[one,one]})
        parts = list(pieces(0, 11000, [one,two]))
        self.assertEqual(parts, [(0,3000,one),(3000,6000,one),(6000,11000,two)])
        clips = [dict(start=a,end=b,binding=s,file="same.wav",context=[]) for a,b,s in parts]
        rows = list(rules.inventory({"x":{"clips":clips,"refs":[]}}))
        self.assertEqual([r["分类"][-1] for r in rows], ["v","v","自装"])
        self.assertEqual(rows[-1]["键位"], "空格")
        self.assertEqual(rows[-1]["授权状态"], "待核")

    def test_restrictions_persist_and_isolate(self):
        args = SimpleNamespace(out=self.root, links={}, fetch="audio", stopped={}, second={},
                               restricted={"old":"kept"}, rules=rules.load())
        keys = ["BV000000000"+str(i)+"_p1" for i in range(4)]
        with patch.object(cli, "BASE", self.root), patch.object(cli.media, "fetch",
                side_effect=[RuntimeError("HTTP 412"), None, RuntimeError("HTTP 429")]) as fetch:
            for key in [keys[0], *keys]:
                cli.process(key, [], args)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(json.loads((self.root/"restricted.json").read_text()),
                             {"old":"kept",keys[0]:"HTTP 412",keys[2]:"HTTP 429"})
            self.assertEqual(args.stopped, {"www.bilibili.com":"HTTP 429"})
            args.links = {"other":{"url":"https://example.invalid/a.mp3","video":False}}
            args.fetch, args.limit = None, 1
            with patch.object(cli.catalog,"download") as download:
                cli.process("other", [], args)
                download.assert_called_once()

    def test_continuous_and_clipped(self):
        for raw in [bytes([0,16])*5000, bytes([255,127])*5000,
                    bytes(4000)+bytes([0,16])*500+bytes(5000)]:
            self.assertFalse(active(raw, 1000, 1, 100))

    def test_long_gap_and_tail(self):
        path = self.root/"long.wav"
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 1000, 0, "NONE", ""))
            w.writeframes((bytes([0, 16])*50 + bytes(400))*120)
        cues = parse(SRT.replace("09,000", "14,500").replace("11,000", "16,000"))
        clips = cut(path, cues, self.root)
        self.assertEqual([c["kind"] for c in clips], ["gap"]*3 + ["tail"]*3)
        self.assertTrue(all(c["context"] and 3000 <= c["end"]-c["start"] <= 5000 for c in clips))
        self.assertTrue(all(a["end"] <= b["start"] for a,b in zip(clips, clips[1:])))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_alias_part_and_config(self):
        bv = "BV1J1421R7iT"
        rows = [{"id": "av1", "versionId": "v"}, {"id": bv, "versionId": "v"},
                {"id": bv, "configuration": "改装"}, {"id": bv, "p": 2}]
        jobs = queue(rows, {"av1": bv})
        self.assertEqual([len(v) for v in jobs.values()], [2, 1])
        with self.assertRaises(ValueError):
            queue(rows, {})

    def test_conflicts(self):
        first = extract(parse("\ufeff"+SRT))[0]
        self.assertEqual(first["conflicts"], ["F24", "pm", "LEOBRK"])
        self.assertEqual(first["params"], [("3.5", "mm")])
        self.assertEqual(first["text"], SRT.splitlines()[2])
        self.assertEqual(first["end"], 1000)
        self.assertEqual(first["unverified"], ["FR4", "POM", "LEOBOG"])

    def test_direct_refs(self):
        url = "https://example.invalid/example.mp3"
        tables = {
            "01": {"产品名称": "样本", "品牌/工作室": "测试"},
            "02": {"versionId": "v", "配置": "改装", "记录类型": "试听装机"},
            "07": {"来源ID": "s"},
            "05": {"来源ID": "s", "媒体链接": url, "类型": "页面"},
            "25": {"versionId": "v", "录音或视频链接": url, "类型": "试听"},
        }
        for n, r in tables.items():
            r["原表ID"] = "id"
            with (self.root/(n+"_sample.csv")).open("w", encoding="utf8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=r)
                writer.writeheader()
                writer.writerow(r)
        self.assertEqual(links(self.root, []), {})
        job, = links(self.root, ["example.invalid"]).values()
        self.assertEqual([r["configuration"] for r in job["refs"]], ["改装", ""])
        self.assertTrue(job["refs"][1]["来源已匹配"])

    def test_bad_timeline(self):
        for text in ("", SRT.replace("09,000", "00,500"), SRT.replace(",000", ".000")):
            with self.assertRaises(ValueError):
                parse(text)
        with self.assertRaises(ValueError):
            parse(SRT, 10500)

    def test_gap_and_tail(self):
        self.assertEqual([(a,b,k) for a,b,_,k in windows(parse(SRT), 16000)],
                         [(1250,8750,"gap"), (11250,15750,"tail")])

    def test_speech_exclusion(self):
        for a,b,_,_ in windows([], 120000, [(96000,101000)], True):
            self.assertTrue(b <= 96000 or a >= 101000)
        self.assertFalse(list(windows([], 50000)))
        self.assertFalse(list(windows(parse(SRT), 12000, [(1100,8900)], True)))

    def test_wav_and_hash(self):
        path = self.root/"source.wav"
        # 周期性测试脉冲只用于验证采样拷贝和静音拒收。
        for peak in (0, 4096):
            with wave.open(str(path), "wb") as w:
                w.setparams((1,2,1000,0,"NONE",""))
                w.writeframes((peak.to_bytes(2,"little")*50 + bytes(400))*68)
            clips = cut(path, parse(SRT.replace("09,000", "06,500")), self.root)
            if not peak:
                self.assertEqual(clips, [])
                continue
            self.assertEqual(len(clips), 2)
            self.assertEqual(clips[0]["file"], clips[1]["file"])
            dest = self.root/clips[0]["file"]
            self.assertEqual(inspect_wav(dest), 5000)
            with wave.open(str(path)) as src, wave.open(str(dest)) as out:
                src.setpos(1250)
                self.assertEqual(src.readframes(5000), out.readframes(5000))
        path.write_bytes(path.read_bytes()[:-100])
        with self.assertRaises(ValueError):
            inspect_wav(path)

    def test_resume_damage_and_change(self):
        state, path, output = {}, self.root/"state.json", self.root/"clip"
        fn = Mock(side_effect=lambda: output.write_bytes(b"ok"))
        def run(version):
            return stage(state, path, "slicing", version, fn, [output])
        run(1)
        run(1)
        self.assertEqual(fn.call_count, 1)
        output.write_bytes(b"bad")
        run(1)
        run(2)
        state["slicing"]["status"] = "running"
        run(2)
        self.assertEqual(fn.call_count, 4)
