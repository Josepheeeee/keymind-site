import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipelines.video_intake import bili_search as search, browser_import as browser, __main__ as cli
from pipelines.video_intake.core import save, asr_intervals, cut


class SearchBatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = "BV0000000001_p1"
        self.products = {k: dict(原表ID=k, 品类="键盘", 细分="机械键盘", 品牌="测试", 型号=m)
                         for k,m in [("a","AL75"),("b","AL80")]}

    def candidate(self, pid="a", title="测试 AL75 试听", duration="01:00", part=1):
        return dict(原表ID=pid,BV=self.key[:12],分P=part,标题=title,时长=duration,UP主="测试")

    def test_title_duration(self):
        for bad in [self.candidate(title="测试 AL80 打字音"),self.candidate(title="opal75 试听"),
                    self.candidate(title="AL75 Pro 试听"),self.candidate(title="AL75 抽奖"),
                    self.candidate(duration=59), self.candidate(duration="00:85"),
                    self.candidate(title="AL75 直播回放")]:
            with self.subTest(row=bad):
                self.assertFalse(search.filter_rows([bad], self.products)[0])
        result,_ = search.filter_rows([self.candidate()], self.products)
        self.assertEqual(result[self.key]["建议形式"],search.AUDIO)

    def test_missing_duration_is_not_short(self):
        jobs, errors = search.filter_rows([self.candidate(duration="")],self.products)
        self.assertFalse(errors)
        self.assertEqual(search.flatten(jobs[self.key])["状态"],"待核时长/可导出")
        self.assertIsNone(jobs[self.key]["时长秒"])
        jobs,_ = search.filter_rows([self.candidate(duration=""),self.candidate(duration=52)],self.products)
        self.assertFalse(jobs)
        jobs,_ = search.filter_rows([self.candidate(duration=""),self.candidate(duration=75)],self.products)
        self.assertEqual(jobs[self.key]["时长秒"],75)

    def test_keywords(self):
        self.assertEqual(search.keywords({"品牌":"华硕 ROG","型号":"ROG RX 红轴"})[0],"华硕 ROG RX 红轴")
        self.assertEqual(search.keywords({"品牌":"冰豹 (Turtle Beach / ROCCAT)","型号":"Vulcan II"}),
                         ("冰豹 Vulcan II","ROCCAT Vulcan II"))
        self.assertEqual(search.keywords({"品牌":"DAREU (达尔优)","型号":"天空轴 V3 / V4"}),
                         ("达尔优 天空轴 V3","DAREU 天空轴 V3"))
        products = {
            "a":dict(原表ID="a",品牌="Gateron (佳达隆)",型号="莫兰迪轴",品类="轴体",细分=""),
            "b":dict(原表ID="b",品牌="HMX",型号="Honey （蜂蜜轴）",品类="轴体",细分="")}
        a,b = search.tasks(products,set(),[])
        self.assertEqual((a["主词"],a["备选词"]),("佳达隆 莫兰迪轴","Gateron 莫兰迪轴"))
        self.assertEqual(a["关键词"],"佳达隆 莫兰迪轴 试听")
        self.assertEqual(a["别名关键词"],"Gateron 莫兰迪轴 试听")
        self.assertEqual(b["关键词"],"HMX 蜂蜜轴 试听")
        self.assertEqual(b["别名关键词"],"HMX Honey 轴体 试听")
        self.assertTrue(search.matches("Honey (蜂蜜轴)","HMX 蜂蜜轴 试听"))

    def test_short_independent_audio(self):
        path = self.root/"short.wav"
        for duration in [2000, 3395, 10000]:
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,1000,0,"NONE",""))
                w.writeframes(((bytes([0,16])*50+bytes(400))*40)[:duration*2])
            clips = cut(path,[],self.root,second=True,standalone=True)
            self.assertEqual((clips[0]["start"],clips[-1]["end"]),(0,duration))
            if duration<3500:
                self.assertFalse(cut(path,[],self.root,second=True))
                self.assertFalse(cut(path,[],self.root,[(1000,1500)],True,standalone=True))

    def test_video_retry_and_diagnostics(self):
        path = self.root/"long.wav"
        for ticks,reason in [([], "全轨数字静音"),(range(400), "突升不足"),([82,83,96,97,110,111],None)]:
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,1000,0,"NONE",""))
                w.writeframes(b"".join((bytes([0,16]) if i in ticks else bytes(2))*50 for i in range(400)))
            report = {}
            clips = cut(path,[],self.root,second=True,diagnostics=report)
            if reason:
                self.assertFalse(clips)
                self.assertEqual(report["reason"],reason)
            else:
                self.assertEqual(len(clips),1)
                self.assertTrue(clips[0]["retry"])

    def test_keep_references_and_parts(self):
        rows = [self.candidate(pid, "AL75 和 AL80 横评") for pid in ("a","b","b")]
        rows.append(self.candidate(part=2))
        jobs,_ = search.filter_rows(rows, self.products)
        self.assertEqual(len(jobs),2)
        self.assertEqual(len(jobs[self.key]["refs"]),2)
        self.assertEqual(jobs[self.key]["建议形式"],search.VIDEO)
        self.assertEqual(list(jobs)[0],self.key)

    def test_conflicting_duration(self):
        jobs, errors = search.filter_rows([self.candidate(),self.candidate(duration=73)],self.products)
        self.assertFalse(jobs)
        self.assertIn("冲突",errors[0]["原因"])

    def test_gap_tasks(self):
        self.products["c"] = dict(self.products["b"], 品类="键帽")
        tasks = search.tasks(self.products,{"a"},[])
        self.assertEqual([r["原表ID"] for r in tasks],["b"])
        self.assertIn("AL80 打字音",tasks[0]["关键词"])
        packs = search.batches(list(range(706)))
        self.assertTrue(all(30<=len(p)<=50 for p in packs))
        self.assertEqual(sum(packs,[]),list(range(706)))

    def test_regression_ids_are_separate_candidates(self):
        sample = dict(id=self.key[:12], 型号="对比")
        settings = {"videos":{self.key:{"原表ID":["a","b"],"category":"键盘"}}}
        with patch.object(cli,"samples",return_value=[sample]), patch.object(cli.rules,"load",return_value=settings):
            rows = cli.mapped_samples(self.root)
        self.assertEqual([r["原表ID"] for r in rows],["a","b"])
        self.assertFalse(any(r.get("versionId") for r in rows))

    def test_first_50(self):
        jobs,_ = search.filter_rows([self.candidate()],self.products)
        regression = [dict(id=f"BV{i:010}",型号="回归") for i in range(10,20)]
        gaps = [dict(原表ID=str(i),品类="轴体" if i%2 else "键盘") for i in range(100)]
        rows = search.first_list(regression,jobs,gaps)
        self.assertEqual(len(rows),50)
        self.assertEqual(rows[10]["原表ID"],"a")
        self.assertEqual({r["品类"] for r in rows[11:]},{"轴体","键盘"})

    def test_union_allowlist(self):
        platform = self.root/"平台"
        (platform/"B站检索").mkdir(parents=True)
        save(platform/"统一队列.json", {"bili_"+self.key:{"refs":[]}, "yt_example":{}})
        other = self.key[:-1]+"2"
        save(platform/"B站检索/待导出.json",{other:{"通过":True},"BV0000000002_p1":{"通过":False}})
        with patch.object(browser,"mapped_samples",return_value=[]):
            allowed = browser.approved(self.root)
        self.assertEqual(set(allowed),{self.key,other})
        with self.assertRaises(ValueError):
            browser.identity(self.key[:12],allowed)

    def test_local_audio_and_aux(self):
        audio = self.root/(self.key+".wav")
        with wave.open(str(audio),"wb") as f:
            f.setparams((1,2,1000,0,"NONE",""))
            f.writeframes((bytes([0,16])*50+bytes(400))*80)
        def decode(src,dest):
            dest.write_bytes(src.read_bytes())
            return 20000
        (self.root/"试听").mkdir()
        (self.root/"asr_aux").mkdir()
        aux = self.root/"asr_aux"/(self.key+".json")
        args = SimpleNamespace(links={},rules={"videos":{}},restricted={},stopped={},second={},fetch=None)
        with patch.object(cli,"BASE",self.root),patch.object(cli.media,"decode",side_effect=decode):
            browser.ingest(audio,self.root,{self.key},{})
            first = cli.process(self.key,[],args)
            self.assertGreaterEqual(len(first["clips"]),3)
            save(aux,{"source":"asr_aux","segments":[{"start":5000,"end":12000,"text":"假参数 50g"}]})
            second = cli.process(self.key,[],args)
            self.assertTrue(second["clips"])
            self.assertTrue(all(c["end"]<=5000 or c["start"]>=12000 for c in second["clips"]))
            self.assertFalse(second["cues"])
            self.assertNotIn("假参数",json.dumps(second,ensure_ascii=False))
            self.assertEqual(second["hits"],1)
            self.assertEqual(second["asr_aux"]["source"],"asr_aux")
            save(aux,{"source":"asr_aux","segments":[{"start":0,"end":30000}]})
            self.assertFalse(cli.process(self.key,[],args)["clips"])

    def test_asr_cannot_be_original(self):
        path=self.root/(self.key+"_asr_aux.srt")
        path.write_text("1\n00:00:01,000 --> 00:00:02,000\nword\n")
        with self.assertRaises(ValueError):
            browser.ingest(path,self.root,{self.key},{})
        self.assertTrue(path.exists())
        save(path,{"source":"srt","segments":[]})
        with self.assertRaises(ValueError):
            asr_intervals(path,5000)
