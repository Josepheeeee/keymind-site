import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipelines.video_intake import draft, evidence, media, planning
from pipelines.video_intake.core import queue, save


class Batches(unittest.TestCase):
    def test_reference_suffix(self):
        for sep in ("_", "__"):
            path = Path("KM0803_Binepad_BNK16"+sep+"Sf5c0b3b49b848a.jpg")
            self.assertEqual(evidence.source_id(path), "Sf5c0b3b49b848a")
        self.assertEqual(evidence.source_id(Path("KM0803_no_id.jpg")), "")

    def test_pilot_skip_unrelated_and_duplicate(self):
        jobs = {"yt_a":[{"原表ID":"a","类型":"商品页影音链接"}],
                "yt_b":[{"原表ID":"b","类型":"试听视频入口"}],
                "yt_c":[{"原表ID":"b","类型":"试听视频入口"}]}
        self.assertEqual(list(planning.pilot(jobs,5)), ["yt_b"])
    def test_platform_dedup(self):
        rows = [{"url":u,"表":"09","核验状态":"待核","versionId":"不能继承"} for u in [
            "https://www.youtube.com/watch?v=ABC_DEF-012&t=1",
            "https://youtu.be/ABC_DEF-012?si=a",
            "https://www.youtube.com/embed/ABC_DEF-012",
            "https://www.bilibili.com/video/BV1234567890/?p=2&t=1",
            "https://www.bilibili.com/video/BV1234567890/"]]
        jobs = queue(rows, {})
        self.assertEqual(set(jobs), {"yt_ABC_DEF-012","bili_BV1234567890_p1","bili_BV1234567890_p2"})
        for key, refs in jobs.items():
            self.assertEqual(len(refs),1)
            self.assertEqual(refs[0]["versionId"],"")
            self.assertEqual(refs[0]["核验状态"],"待核")
            self.assertEqual(list(queue([{"url":planning.url_for(key)}],{})),[key])
        with self.assertRaises(ValueError):
            queue([{"url":"https://www.youtube.com/embed/shorts?start=0"}],{})

    def test_pilot_limits(self):
        jobs = {f"{prefix}_{i}":[{"类型":"试听视频入口","原表ID":str(i)}]
                for prefix in ["yt","bili"] for i in range(40)}
        picked = planning.pilot(jobs,5)
        self.assertEqual(len(picked),10)
        self.assertEqual(sum(k.startswith("yt_") for k in picked),5)

    def test_static_first(self):
        refs = [{"原表ID":"id","versionId":"v"}]
        for category in ("键盘","轴体","键帽"):
            refs[0]["品类"] = category
            records = {"id":{"photos":[{"类型":"商品图"},{"versionId":"other"}]}}
            groups,reasons = evidence.assess(refs,records,{},False)
            self.assertEqual(len(groups[0]["photos"]),1)
            self.assertFalse(reasons)
            self.assertTrue(evidence.assess(refs,{}, {},False)[1])
            self.assertTrue(evidence.assess(refs,records,{"frameHint":{"ms":1}},False)[1])
            self.assertTrue(evidence.assess(refs,records,{},True)[1])
            records["id"]["photos"][0]["file"] = "local.jpg"
            groups,_ = evidence.assess(refs, records, {"verifiedPhotos":{"v":"local.jpg"}}, False)
            self.assertEqual(groups[0]["同版实拍"], "local.jpg")

    def test_metadata_redaction(self):
        with patch.object(media.subprocess,"run") as run:
            result = run.return_value
            result.stderr, result.returncode = b"",0
            result.stdout = json.dumps({"title":"test","subtitles":{"zh":[{"url":"private"}]},
                                        "formats":[{"acodec":"aac","vcodec":"none"}]}).encode()
            record = media.probe("https://example.invalid")
            self.assertNotIn("private",str(record))
            self.assertTrue(record["audioOnly"])
            self.assertEqual(record["subtitles"],["zh"])
            result.returncode,result.stderr = 1,b"Sign in required"
            with self.assertRaisesRegex(RuntimeError,"登录"):
                media.probe("https://example.invalid")

    def test_unverified_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/"直链").mkdir()
            (base/"试听").mkdir()
            (base/"试听/sample.wav").write_bytes(b"fixture")
            (base/"group.jpg").write_bytes(b"fixture")
            records = {}
            for vid in ("a","b","c"):
                ref = dict(原表ID="id", versionId=vid, configuration=vid, 品类="轴体", 型号="示例",
                           品牌="测试", 记录类型="厂商规格款")
                group = dict(ref, photos=[dict(file="group.jpg",来源ID="s")],
                             params=[dict(versionId=vid, 来源ID="s")])
                records[vid] = dict(refs=[ref],evidence=[group],clips=[dict(file="sample.wav",start=0,end=3000)])
            save(base/"直链/复核索引.json",records)
            rows = draft.export(base)
            self.assertEqual(len(rows),3)
            for row in rows:
                self.assertEqual(row["switchName"],"测试 "+row["configuration"])
                self.assertEqual(row["offers"],[])
                self.assertIsNone(row["authorization"])
                self.assertIsNone(row["evidence"]["level"]["dba"])
                self.assertFalse(any(e["verified"] for e in row["evidence"].values()))
            records["c"]["evidence"][0]["params"][0]["versionId"] = "other"
            self.assertEqual(len(draft.candidates(records)),2)
