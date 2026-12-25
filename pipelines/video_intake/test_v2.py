import json
import unittest
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
from pathlib import Path
import wave
import numpy as np
from pipelines.video_intake.__main__ import catalog, process, merge, assemble, report, run, inspect_media, digest
from pipelines.video_intake.source import ROOT, Pause, keywords, choose, read_cc, srt, Bili
from pipelines.video_intake.extract import Index, evidence
from pipelines.video_intake.audio import select
from pipelines.video_intake.test_audio import knocks


class Tests(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.index = Index({"a": ("狼蛛", "F99", "键盘"), "b": ("狼蛛", "F99 Pro", "键盘")})
        self.page = dict(title="狼蛛全系横评", bvid="BV1iktVefEPD")
        self.client = Mock()
        self.client.batches.return_value = [["1"], ["2"], ["3"]]
        self.client.pages.side_effect = lambda bv: [dict(bvid=bv, title=["打字音", "开箱", "测评"][int(bv)-1], desc="")]

    def choices(self, rows):
        self.client.cc.side_effect = rows
        return [(p["bvid"], mode) for p, _, mode in choose(self.client, (), lambda _: True, {"原生CC": False})]

    def test_order(self):
        self.assertEqual(self.choices([[], [(1, 2, "介绍")], [(3, 4, "听一下")]]), [("2", "native_cc"), ("3", "native_cc"), ("1", "typing")])

    def test_no_fallback_if_cc(self):
        self.assertEqual(self.choices([[], [(1, 2, "介绍")], []]), [("2", "native_cc"), ("1", "typing")])

    def test_fallback(self):
        self.assertEqual(self.choices([[], [], []]), [("2", "asr_aux"), ("3", "asr_aux"), ("1", "typing")])

    def test_stop(self):
        with self.assertRaises(Pause):
            self.choices([[], Pause("412"), []])
        self.assertEqual(self.client.cc.call_count, 2)
    def test_queries(self):
        product = ("Cherry (樱桃)", "MX Red (红轴) / Red", "轴体")
        terms = keywords(product)
        self.assertIn("MX Red 测评", terms)
        self.assertIn("Cherry 红轴 测评", keywords(("Cherry (樱桃)", "MX Red (红轴)", "轴体")))
        self.assertFalse(any(set("()（）/／") & set(s) for s in terms))
        self.assertEqual(terms[0], "Cherry 轴体 全系合集")
        self.assertTrue(terms[-1].endswith("打字音"))
        with TemporaryDirectory(dir=ROOT) as tmp:
            client = Bili(Path(tmp), {terms[0]: ["BV1iktVefEPD"]*2})
            self.assertEqual(list(client.search(product)), ["BV1iktVefEPD"])
        with self.assertRaises(Pause):
            list(Bili(candidates={terms[0]: "412"}).search(product))

    def test_boundaries(self):
        rows = [(1, 2, "F99 试听"), (3, 4, "再听一下"), (6, 7, "F99 Pro 三模"), (8, 9, "打字音")]
        w, tags = evidence(self.index, "a", self.page, rows, "native_cc")
        self.assertEqual((w, tags), ([(2, 6), (4, 6)], []))
        _, tags = evidence(self.index, "b", self.page, rows, "asr_aux")
        self.assertEqual(tags[0]["原句"], "F99 Pro 三模")
        self.assertEqual(tags[0]["来源"], "asr_aux")

    def test_cards(self):
        self.assertEqual(evidence(self.index, "a", self.page, [(1, 2, "打字音")], "native_cc")[0], [])
        self.assertEqual(evidence(self.index, "a", self.page, [(1, 2, "打字音")], "native_cc",
                                  [(0, "F99"), (5, "F99Pro")])[0], [])

    def test_false_parameters(self):
        rows = [(0, 1, "F99 采用的调制卫星轴"), (1, 2, "硅胶防滑垫"), (2, 3, "没有蓝牙")]
        self.assertFalse(evidence(self.index, "a", self.page, rows, "native_cc")[1])

    def test_negative_component_is_not_positive_evidence(self):
        for mode in ("native_cc","asr_aux"):
            rows = [(0,2,"介绍F99"), (2,4,"无底棉声音也很好"),(4,6,"移除了夹心棉"),
                    (6,8,"去掉了轴下垫"),(8,10,"不带屏幕")]
            self.assertFalse(self.sample("F99 评测",rows,mode)["参数"])
            rows.append((10,11,"键盘自带一块彩色屏幕"))
            tags = self.sample("F99 评测",rows,mode)["参数"]
            self.assertEqual([(t["参数"],t["原句"]) for t in tags],[("屏幕",rows[-1][2])])

    def test_future_versions_do_not_supply_current_specs(self):
        rows = [(0,1,"今天开箱 F99"),(1,2,"后续会有一款带屏幕的版本"),
                (2,3,"另一版本是三模"), (3,4,"我这把采用PC定位板")]
        self.assertEqual([t["值"] for t in self.sample("F99 评测",rows)["参数"]],["PC定位板"])

    def test_optional_keycaps_do_not_switch_keyboard(self):
        rows = [(0, 1, "F99 开箱"), (4, 5, "键帽如果换成厚一点"), (50, 51, "采用PC定位板")]
        page = dict(title="F99 开箱", bvid="BV1iktVefEPD")
        self.assertEqual(evidence(self.index, "a", page, rows, "native_cc")[1][0]["值"], "PC定位板")

    def test_price_comparison_keeps_subject(self):
        rows = [(0, 1, "今天带来F99 Pro"), (1, 2, "在原版F99价格相同的前提下"), (3, 4, "增加侧刻键帽")]
        page = dict(title="F99 Pro", bvid="BV1iktVefEPD")
        self.assertEqual(evidence(self.index, "b", page, rows, "native_cc")[1][0]["值"], "侧刻键帽")
        self.assertEqual(evidence(self.index, "a", page, rows, "native_cc")[1], [])

    def test_speech(self):
        x = knocks(8)
        clips = select(x, [(0, 8)], [(2, 4)])
        self.assertEqual(len(clips), 3)
        self.assertTrue(all(a >= 4 or b <= 2 for a, b in clips))
        self.assertEqual(len(select(x, [(0, 3)], [])), 1)

    def test_report(self):
        self.assertEqual(report({"x": dict(搜源=True, 原生CC=False, WAV=[1, 2], 参数=[])})["距90%还差"], 879)

    @unittest.skipUnless((ROOT/"cache/BV1iktVefEPD_p1/source.mp4").exists(), "需要本机原料")
    def test_smoke(self):
        products, images = catalog()
        self.assertEqual((len(products), len(images)), (976, 784))
        key = "BV1iktVefEPD_p1"
        rows = read_cc(ROOT / "视频补采/字幕" / (key+".srt"))
        with TemporaryDirectory(dir=ROOT) as tmp:
            out = Path(tmp)
            (out/"test.srt").write_text(srt(rows), encoding="utf8")
            self.assertEqual(read_cc(out/"test.srt"), rows)
            page = dict(title="狼蛛 F99 Pro 打字音", key=key, bvid=key.split("_")[0])
            src = ROOT/"cache"/key/"source.mp4"
            samples, spans, transcript, mode = inspect_media(Index(products), page, src, rows, digest(src))
            result = process("KM0033", Index(products), page, transcript, mode, samples, spans)
            self.assertTrue(2 <= len(result["WAV"]) <= 3)
            self.assertIn("结构", [t["参数"] for t in result["参数"]])
            for clip in result["WAV"]:
                self.assertTrue(clip["声学"]["accepted"])

    @unittest.skipUnless((ROOT/"cache/BV1iktVefEPD_p1/source.mp4").exists(), "需要本机原料")
    def test_pipeline_replay(self):
        """只替换网络传输，第二条使用真实 MP4 和 CC。"""
        import json
        import shutil
        first, second = "BV0000000000", "BV1iktVefEPD"
        rows = read_cc(ROOT / "视频补采/字幕" / (second + "_p1.srt"))
        requests = []
        with TemporaryDirectory(dir=ROOT) as tmp:
            folder = Path(tmp)
            (folder/"视频补采/字幕").mkdir(parents=True)
            products, images = catalog()
            client = Bili(folder, {keywords(products["KM0033"])[2]: [first, second]})
            def transport(bv, channel, page=1, cid=None):
                if channel == "info":
                    return {"title": "狼蛛 F99 Pro 开箱", "pages": [{"cid": 1, "page": 1}]}
                requests.append(channel)
                if channel == "subtitle":
                    return [] if bv == first else rows
                self.assertEqual(bv, second)
                return ROOT/"cache"/(second+"_p1")/"source.mp4"
            client.call = transport
            run(["KM0033"], products, images, client, folder/"v2")
            self.assertEqual(requests, ["subtitle", "subtitle", "video"])
            record = json.loads((folder/"v2/products.json").read_text("utf8"))["KM0033"]
            self.assertEqual(record["视频"], second+"_p1")
            self.assertIn(len(record["WAV"]), (2, 3))
            self.assertIn("烈焰紫轴", [t["值"] for t in record["参数"]])
            self.assertTrue((folder/"视频补采/字幕"/(second+"_p1.srt")).is_file())
            for clip in record["WAV"]:
                with wave.open(str(folder/"v2"/clip["文件"])) as f:
                    self.assertEqual(f.getnframes(), 32000)

    def test_login_is_not_empty_cc(self):
        from unittest.mock import patch
        from pipelines.video_intake.source import invoke
        with TemporaryDirectory(dir=ROOT) as tmp, patch.object(Path, "is_file", return_value=True), patch("subprocess.run") as call:
            call.return_value = Mock(returncode=1, stdout=b"{}", stderr=b"LOGIN_OR_VERIFY")
            with self.assertRaisesRegex(Pause, "LOGIN_OR_VERIFY"):
                invoke(ROOT, "BV1iktVefEPD", Path(tmp), "subtitle")
            self.assertNotIn("BILI_COOKIE", call.call_args.kwargs["env"])

    def test_no_cross_product_clips(self):
        from unittest.mock import patch
        page = dict(title="狼蛛 F99 打字音", bvid="BV0000000000", key="BV0000000000_p1")
        result = process("a", self.index, page, [], "typing", knocks(8), [], occupied=[(1,7)])
        self.assertFalse(result["WAV"])

    def test_unknown_switch_closes_windows(self):
        rows = [(0, 1, "F99 试听"), (4, 5, "下一款听一下")]
        self.assertEqual(evidence(self.index, "a", self.page, rows, "native_cc")[0], [(1, 4)])

    def test_rounds_and_pages(self):
        from pipelines.video_intake.source import rounds
        product = ("Cherry（樱桃）", "MX Red / 红轴", "轴体")
        first, second, third = rounds(product)
        self.assertIn("Cherry 红轴 测评", third)
        self.assertNotIn("Cherry 红轴 测评", second)
        a, b, c, d = [f"BV{i:010d}" for i in range(4)]
        with TemporaryDirectory(dir=ROOT) as tmp:
            Bili(Path(tmp), {third[0]: [c], first[0]: [[a], [d]], second[0]: [a, b]})
            client = Bili(Path(tmp))
            self.assertEqual(list(client.batches(product)), [[a], [b], [c, d]])
            self.assertEqual(list(client.search(("Cherry（樱桃）", "另一款", "轴体"))), [a, d])

    def test_cache_restart_and_pause(self):
        product = ("狼蛛", "F99", "键盘")
        bv = "BV1iktVefEPD"
        with TemporaryDirectory(dir=ROOT) as tmp:
            root = Path(tmp)
            client = Bili(root, {keywords(product)[0]: [bv]})
            view = dict(title="狼蛛横评", uploader="无关信息", pages=[
                dict(page=i, title="F99", cid=i, duration=200) for i in range(1, 4)])
            client.call = Mock(side_effect=[view, [], [(1, 2, "听听")], Pause("429")])
            p1, p2, p3 = client.pages(bv)
            self.assertFalse(client.cc(p1))
            self.assertTrue(client.cc(p2))
            with self.assertRaises(Pause):
                client.cc(p3)
            other = Bili(root)
            other.call = Mock(side_effect=AssertionError("重复联网"))
            self.assertEqual(list(other.pages(bv)), [p1, p2, p3])
            self.assertEqual(other.cc(p1), [])
            self.assertEqual(other.cc(p2), [(1, 2, "听听")])
            self.assertNotIn(p3["key"], other.tracks)
            self.assertEqual(other.tracks[p1["key"]]["duration"], 200)
            self.assertNotIn("无关信息", other.path.read_text("utf8"))

    def test_cap_and_ranking(self):
        self.client.batches.return_value = [["0", "1", "2", "3", "4", "5", "6", "7"], ["8", "9", "10"], ["11", "12"]]
        def pages(bv):
            title = {"0":"鼠标垫", "1":"狼蛛横评", "2":"F99 开箱", "3":"F99 拆解"}.get(bv, "F99 打字音")
            return [dict(bvid=bv, title=title, duration=40 if bv == "2" else 120)]
        self.client.pages.side_effect = pages
        self.client.cc.return_value = []
        result = list(choose(self.client, (), lambda _: True, {"原生CC": False}, lambda s: "F99" in s))
        called = [c.args[0]["bvid"] for c in self.client.cc.call_args_list]
        self.assertEqual(called[0], "3")
        self.assertNotIn("0", called)
        self.assertEqual(len(set(called)), 8)
        self.assertEqual(result[0][0]["bvid"], "3")
        self.assertEqual([r[2] for r in result], ["asr_aux"]*2 + ["typing"]*6)

    def test_stop_early(self):
        self.client.cc.return_value = [(0, 1, "打字音")]
        next(choose(self.client, (), lambda _: True, {"原生CC": False}))
        self.client.pages.assert_called_once_with("1")

    def test_unknown_is_not_fallback(self):
        self.assertEqual(self.choices([[], None, []]), [])

    def test_multi_sound_needs_cards(self):
        rows = [(0, 1, "F99"), (2, 3, "听一下三款的声音")]
        cards = [(i, "F99") for i in range(4, 9)] + [(9, "F99 Pro")]
        self.assertEqual(evidence(self.index, "a", self.page, rows, "native_cc", cards)[0], [(4, 8)])

    def test_download_uses_anonymous_home_and_low_quality(self):
        from unittest.mock import patch
        import os
        from pipelines.video_intake.source import invoke
        with TemporaryDirectory(dir=ROOT) as tmp, patch.object(Path, "is_file", return_value=True), patch("subprocess.run") as call, patch.dict(
            os.environ, {"BILI_COOKIE":"test", "NODE_OPTIONS":"test"}
        ):
            call.return_value = Mock(returncode=1, stdout=b"{}", stderr=b"HTTP 412")
            with self.assertRaisesRegex(Pause, "HTTP 412"):
                invoke(ROOT, "BV1iktVefEPD", Path(tmp), "video")
            env = call.call_args.kwargs["env"]
            self.assertNotIn("BILI_COOKIE", env)
            self.assertNotIn("NODE_OPTIONS", env)
            self.assertEqual(Path(env["USERPROFILE"]).parent, Path(tmp))
            self.assertEqual(call.call_args.args[0][-2:], ["--quality", "16"])

    def test_keyboard_only(self):
        with self.assertRaises(Pause):
            keywords(("Cherry", "MX", "键帽"))

    def test_short_switch_alias_requires_brand(self):
        idx = Index({"red": ("Cherry（樱桃）", "MX Red／红轴", "轴体")})
        self.assertEqual(idx.ids("Cherry 红轴 开箱"), {"red"})
        self.assertEqual(idx.ids("红轴 开箱"), set())

    def test_brand_cache_no_network_across_products(self):
        a = ("狼蛛", "F99", "键盘")
        b = ("狼蛛", "F87", "键盘")
        with TemporaryDirectory(dir=ROOT) as tmp:
            root = Path(tmp)
            client = Bili(root, {keywords(a)[0]: ["BV1iktVefEPD"]})
            client.call = Mock(side_effect=[
                dict(title="狼蛛全系横评", pages=[dict(page=1, cid=123, duration=300)]),
                [(0, 1, "听一下")]
            ])
            self.assertEqual(len(list(choose(client, a, lambda _: True, {"原生CC": False}))), 1)
            other = Bili(root)
            other.call = Mock(side_effect=AssertionError("重复请求"))
            self.assertEqual(len(list(choose(other, b, lambda _: True, {"原生CC": False}))), 1)
            other.call.assert_not_called()

    def test_signal_without_cc_does_not_win(self):
        self.client.batches.return_value = [["1"], ["2"], ["3"]]
        self.assertEqual(self.choices([[], [], [(1, 2, "听一下")]]), [("3", "native_cc"), ("1", "typing")])
        self.assertEqual(self.client.cc.call_count, 3)

    def sample(self, title, rows, mode="native_cc", spans=(), cards=(), pid="a", bv="BV0000000001"):
        page = dict(bvid=bv, key=bv+"_p1", title=title)
        return process(pid, self.index, page, rows, mode, knocks(12), spans, cards)

    def test_single_needs_two_independent_signals(self):
        rows = [(0, 2, "今天开箱 F99 三模")]
        self.assertIsNone(self.sample("", rows))
        self.assertIsNone(self.sample("F99 Pro 打字音", rows))
        self.assertIsNone(self.sample("F99 开箱", [(0, 2, "这把键盘三模")]))
        self.assertIsNone(self.sample("F990 打字音", rows))
        self.assertTrue(self.sample("F99 开箱", rows)["参数"])

    def test_typing_title_and_vad(self):
        for title in ("打字音", "F99 开箱原声", "F99 Pro 打字音", "F99 与 F99 Pro 打字音", "F99 多款 打字音",
                      "F99 全系横评 试听", "F99 对比打字音", "F99 音乐欣赏 打字音"):
            self.assertIsNone(self.sample(title, [], "typing"), title)
        self.assertIsNone(self.sample("F99 打字音", [], "typing", [(4, 6)]))
        self.assertEqual(len(self.sample("F99 打字音", [], "typing")["WAV"]), 3)

    def test_keyboard_sound_title_still_needs_unique_id_and_silent_vad(self):
        for signal in ("键盘声音","按键录音","击键声"):
            self.assertTrue(self.sample("F99 "+signal, [], "typing")["WAV"])
            self.assertIsNone(self.sample("F99 与 F99 Pro "+signal, [], "typing"))
            self.assertIsNone(self.sample("F99 "+signal, [], "typing", [(1,1.4)]))

    def test_cc_and_asr_unannounced_short_and_terminal_gaps(self):
        rows = [(0, 2, "今天带来 F99"), (5.3, 8.5, "三模连接")]
        for mode in ("native_cc", "asr_aux"):
            item = self.sample("F99 开箱", rows, mode)
            clips = item["WAV"]
            self.assertEqual(len(clips), 2)
            self.assertTrue(all(c["止秒"] <= 5.3 or c["起秒"] >= 8.5 for c in clips))
            self.assertEqual(item["参数"][0]["来源"], mode)
            blocked = self.sample("F99 开箱", rows, mode, [(2, 4), (9.5, 11.5)])
            self.assertFalse(blocked["WAV"])
        self.assertFalse(self.sample("F99 开箱", [(0, 9.1, "今天介绍F99")])["WAV"])

    def test_competitor_cuts_even_when_ocr_persists(self):
        rows = [(0, 1, "F99 试听"), (4, 5, "换成 F99 Pro"), (6, 7, "使用PC定位板")]
        cards = [(t, "F99") for t in range(12)]
        for title in ("F99 评测", "狼蛛全系横评"):
            item = self.sample(title, rows, cards=cards)
            self.assertEqual(item["归属"], "group")
            self.assertTrue(item["WAV"])
            self.assertTrue(all(c["止秒"] <= 4 for c in item["WAV"]))
            self.assertFalse(item["参数"])

    def test_cross_source_pairing_is_by_id(self):
        param = self.sample("F99 评测", [(0, 12, "F99 采用PC定位板")])
        typing = self.sample("F99 纯打字音", [], "typing", bv="BV0000000002")
        other = self.sample("F99 Pro 打字音", [], "typing", pid="b", bv="BV0000000003")
        self.assertFalse(merge("a", [param, other], {})[0])
        paired = assemble({}, {"a":[param, typing]}, {})["a"]
        self.assertEqual(paired["状态"], "双齐")
        self.assertEqual(paired["参数"][0]["BV"], "BV0000000001")
        self.assertEqual(paired["WAV"][0]["视频"], "BV0000000002_p1")
        self.assertIsNone(paired["视频"])
        self.assertFalse(assemble({}, {"a":[typing]}, {})["a"]["WAV"])

    def test_late_model_confirmed_and_old_result_cannot_survive(self):
        rows = [(0, 1, "开箱"), (90, 93, "本次主角 F99 三模")]
        page = dict(title="F99 开箱", bvid="BV0000000001")
        self.assertTrue(evidence(self.index,"a",page,rows,"native_cc")[1])
        old = dict(原表ID="a", WAV=[{},{}], 参数=[{}], 状态="双齐")
        self.assertFalse(assemble({"a":old}, {}, {})["a"]["WAV"])

    def test_connection_mode_does_not_switch_product(self):
        for text in ("切换到蓝牙模式", "切换到2.4G", "我换上蓝牙", "换成有线连接"):
            item = self.sample("F99 开箱", [(0,1,"介绍 F99"),(1,3,text),(3,4,"使用PC定位板")])
            self.assertTrue(item["WAV"])
            self.assertIn("PC定位板", [t["值"] for t in item["参数"]])
        for text in ("换到其他型号", "换成下一款", "换到另一把键盘", "对比一下", "换到蓝牙键盘"):
            self.assertFalse(self.sample("F99 开箱", [(0,1,"介绍 F99"),(1,3,text)])["WAV"])

    def test_handling_and_side_by_side_do_not_prove_keystrokes(self):
        for s in ("我先拆开给大家看", "打开看看", "旋钮的声音", "再拧紧螺丝"):
            self.assertFalse(self.sample("F99 开箱", [(4,5,"介绍 F99"), (5,7,s)])["WAV"])
        rows = [(0,1,"介绍 F99"),(1,2,"对比一下"),(2,3,"左边这个 F99 听一下")]
        self.assertFalse(self.sample("F99 测评", rows)["WAV"])
        self.assertIsNone(self.sample("F99 与 Q999 打字音", [], "typing"))
        self.assertIsNone(self.sample("F99 开箱", [(1,2,"如果是 F99 三模")]))

    def test_color_needs_spoken_and_title_evidence(self):
        rows = [(0,2,"F99 的星辰灰的开箱")]
        self.assertFalse(self.sample("F99 评测",rows)["参数"])
        item = self.sample("F99 星辰灰开箱",rows)
        self.assertEqual([t["值"] for t in item["参数"]], ["星辰灰"])

    def test_confirmed_switch_design_needs_positive_speech_and_continuous_intro(self):
        idx = Index({"sw":("工作室","甲乙轴","轴体")})
        page = dict(key="BV0000000000_p1",bvid="BV0000000000",title="甲乙轴 测评")
        rows = [(0,2,"大家好，来看这颗轴"),(2,4,"采用了长轴心触底的设计"),(4,5,"不是提前触底的设计")]
        labels = [(1,"工作室 甲乙轴"),(2,"甲乙轴")]
        self.assertIsNone(process("sw",idx,page,rows,"native_cc",knocks(12),[],labels[:1]))
        item = process("sw",idx,page,rows,"native_cc",knocks(12),[],labels)
        self.assertEqual([t["值"] for t in item["参数"]],["长轴心触底"])
        self.assertEqual(item["WAV"][0]["依据"],[[1,"工作室 甲乙轴"],[2,"甲乙轴"]])

    def test_fresh_run_does_not_reuse_any_state(self):
        from unittest.mock import patch
        from pipelines.video_intake import __main__ as main
        products = {"a":("狼蛛","F99","键盘")}
        term = keywords(products["a"])[0]
        with TemporaryDirectory(dir=ROOT) as folder, patch.object(main,"ROOT",Path(folder)), patch.object(main,"run") as dispatch:
            Bili(Path(folder),{term:["BV0000000000"]})
            data = {"a":{term:["BV0000000001"]}}
            main.fresh_run("new", data, products)
            ids,_,images,client,out = dispatch.call_args.args
            self.assertEqual((ids,images,client.pilot),(["a"],{},["a"]))
            self.assertEqual(out, Path(folder)/"fresh/new/v2")
            self.assertEqual(list(client.search(products["a"])), ["BV0000000001"])
            self.assertFalse(client.views or client.replayed or client.tracks)
            for name in ("new","../outside"):
                with self.assertRaises(Pause):
                    main.fresh_run(name,data,products)

    def test_query_template_only_uses_the_catalog(self):
        from contextlib import redirect_stdout
        import io, json
        from unittest.mock import patch
        from pipelines.video_intake import __main__ as main
        products = {"a":("狼蛛","F99","键盘"),"b":("狼蛛","F87","键盘")}
        with patch.object(main,"catalog",return_value=(products,{})) as catalog_only, \
                patch.object(main,"Bili",side_effect=AssertionError("读取了历史索引")), \
                patch("sys.argv",["intake","--query-template","a","b"]), redirect_stdout(io.StringIO()) as stream:
            main.main()
            catalog_only.assert_called_once_with(include_images=False)
            result = json.loads(stream.getvalue())
            self.assertIn("F87 测评",result["b"])
            self.assertFalse(set(result["a"]) & set(result["b"]))
            self.assertIsNone(result["a"]["F99 测评"])

    def test_typing_candidate_with_speech_must_not_run_asr(self):
        from unittest.mock import patch
        from pipelines.video_intake import audio
        with TemporaryDirectory(dir=ROOT) as folder, patch.object(audio,"speech",return_value=[(0,3)]), \
                patch.object(audio,"decode",return_value=knocks(8)), patch.object(audio,"transcribe") as asr:
            path = Path(folder)/"video.mp4"
            samples,spans,rows,mode = inspect_media(self.index, self.page, path, [], "abc", "typing")
            asr.assert_not_called()
            self.assertIsNone(self.sample("F99 打字音", rows,mode,spans))

    def test_unrelated_prior_review_is_not_a_live_switch(self):
        rows = [(0,1,"之前做过F99的评测"),(1,2,"本期带来 F99 Pro"),(2,3,"采用PC定位板")]
        item = self.sample("F99 Pro 开箱", rows, pid="b")
        self.assertEqual(item["归属"],"single")
        self.assertTrue(item["参数"])
        rows.append((4,5,"下面这个是 F99"))
        item = self.sample("F99 Pro 开箱", rows, pid="b")
        self.assertEqual(item["归属"],"group")
        self.assertFalse(item["WAV"])

    def test_dominant_single_excludes_rivals_until_explicit_return(self):
        for rival in ("比如 F99 Pro 采用了铝合金定位板", "对比 F99 Pro 的三模", "F99 Pro 有蓝牙"):
            rows = [(0,1,"本期主角 F99 开箱"),(1,2,"听一下它的声音"),
                    (2,3,rival),(3,4,"它还支持蓝牙"),(7.5,8,"回到 F99 采用PC定位板")]
            item = self.sample("F99 单品测评", rows)
            self.assertEqual(item["归属"],"single")
            self.assertEqual([t["值"] for t in item["参数"]],["PC定位板"])
            self.assertTrue(item["WAV"])
            self.assertTrue(all(w["起秒"] >= 8 for w in item["WAV"]))

    def test_balanced_topics_and_explicit_handoff_remain_segmented(self):
        for rival in ("这把 F99 Pro 支持蓝牙","下一款 F99 Pro 听一下"):
            rows = [(0,1,"今天带来 F99"),(1,2,"听一下"),(5,6,rival),(6,7,"三模连接")]
            item = self.sample("F99 评测",rows)
            self.assertEqual(item["归属"],"group")
            self.assertFalse(item["参数"])
            self.assertTrue(all(w["止秒"] <= 5 for w in item["WAV"]))

    def test_group_never_promoted_by_dominant_name(self):
        rows = [(0,1,"主角是 F99"),(1,2,"F99 三模"),(2,3,"F99 开箱")]
        item = self.sample("F99 横评合集",rows)
        self.assertEqual(item["归属"],"group")
        self.assertFalse(item["WAV"])

    def test_configuration_counts_are_not_competing_models(self):
        rows = [(0,1,"今天介绍 F99"),(1,2,"一共六款颜色"),(2,3,"三种模式随意切换"),(3,4,"采用PC定位板")]
        self.assertEqual(self.sample("F99 评测",rows)["归属"], "single")
        self.assertEqual(self.sample("F99 评测",[(0,1,"今天介绍三款键盘"), *rows[1:], (5,6,"第一款 F99")])["归属"],"group")

    def test_prefer_same_configuration_and_enforce_occupied_globally(self):
        a = self.sample("F99 测评", [(0,2,"F99 三模")])
        b = self.sample("F99 Pro 测评", [(0,2,"F99 Pro 三模")],pid="b")
        pure = self.sample("F99 打字音", [], "typing",bv="BV0000000002")
        out = assemble({}, {"a":[pure,a], "b":[b]}, {})
        self.assertTrue(out["a"]["参数"][0]["录音同源"])
        self.assertTrue(all(w["视频"] == a["视频"] for w in out["a"]["WAV"]))
        self.assertFalse(out["b"]["WAV"])

    def test_cached_scans_the_whole_transcript_and_rechecks_title(self):
        from unittest.mock import patch
        from pipelines.video_intake import __main__ as main
        from pipelines.video_intake.source import Skipped
        bv, key = "BV0000000001", "BV0000000001_p1"
        self.index.rules = "test"
        with TemporaryDirectory(dir=ROOT) as tmp, patch.object(main, "inspect_media") as inspect, \
                patch.object(main, "proof_cards",return_value=[]):
            root = Path(tmp)
            path = root/"cache"/key/"source.mp4"
            path.parent.mkdir(parents=True)
            path.touch()
            c = Bili(root)
            rows = [(0,1,"开始"),(91,93,"本期主角 F99 三模")]
            inspect.return_value = knocks(100), [], rows, "native_cc"
            with self.assertRaises(Skipped):
                main.cached(key,self.index,c,rows=rows)
            c.views[bv] = [dict(title="F99 开箱",bvid=bv,key=key)]
            items, reused = main.cached(key,self.index,c,rows=rows)
            self.assertFalse(reused)
            self.assertEqual(items[0]["参数"][0]["秒"],91)
            self.assertTrue(all(w["起秒"]>=93 for w in items[0]["WAV"]))
            self.assertTrue(main.cached(key,self.index,c,rows=rows)[1])
            c.views[bv][0]["title"] = "F99 Pro 开箱"
            self.assertEqual(main.cached(key,self.index,c,rows=rows),([],False))


class SearchLoopTests(unittest.TestCase):
    """模拟检索和传输，保留真实的候选选择、归属、声学筛选、落盘和重启。"""

    review = "BV0000000001"
    typing = "BV0000000002"
    products = {"KM0001": ("狼蛛", "F99", "键盘")}

    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.root = Path(self.enterContext(TemporaryDirectory(dir=ROOT)))
        self.output = self.root / "v2"
        self.enterContext(patch("pipelines.video_intake.source.time.sleep"))
        self.enterContext(patch("pipelines.video_intake.audio.decode", return_value=knocks(8)))
        self.enterContext(patch("pipelines.video_intake.audio.speech", return_value=[]))
        self.enterContext(patch("pipelines.video_intake.audio.transcribe",
                                side_effect=AssertionError("纯音补声不能改走转写")))

    def transport(self, bv, channel, page=1, cid=None):
        self.assertIn(bv, (self.review, self.typing))
        if channel == "info":
            title = "狼蛛 F99 拆解" if bv == self.review else "狼蛛 F99 纯打字音"
            return dict(title=title, pages=[dict(page=1, cid=1, duration=8)])
        if channel == "subtitle":
            # 评测字幕占满 8 秒，只能供参数。另一条无字幕，只能供音频。
            return [(0, 8, "F99 采用PC定位板")] if bv == self.review else []
        self.assertEqual(channel, "video")
        path = self.root / "cache" / (bv + "_p1") / "source.mp4"
        path.parent.mkdir(parents=True)
        path.write_bytes(bv.encode())
        return path

    def collect(self, seed, searcher):
        term = "F99 测评" if seed == self.review else "F99 打字音"
        client = Bili(self.root, candidates={term: [seed]}, searcher=searcher)
        client.call = self.transport
        run(["KM0001"], self.products, {}, client, self.output)

    def record(self):
        return json.loads((self.output / "products.json").read_text("utf8"))["KM0001"]

    def check_pair(self):
        entry = self.record()
        self.assertEqual(entry["状态"], "双齐")
        self.assertEqual(entry["参数"][0]["BV"], self.review)
        self.assertEqual(entry["参数"][0]["来源"], "native_cc")
        self.assertIn(len(entry["WAV"]), (2, 3))
        for clip in entry["WAV"]:
            self.assertEqual((clip["视频"], clip["来源"]), (self.typing + "_p1", "typing"))
            self.assertTrue((self.output / clip["文件"]).is_file())

    def test_missing_audio_targets_typing_and_stops_after_pair_even_on_restart(self):
        search = Mock(return_value=[self.typing])
        self.collect(self.review, search)
        search.assert_called_once()
        self.assertRegex(search.call_args.args[0], r"打字音|原声|纯享|sound test")
        self.check_pair()
        client = Bili(self.root, searcher=Mock(side_effect=AssertionError("双齐后不再检索")))
        client.call = Mock(side_effect=AssertionError("双齐后不再预查或下载"))
        run(["KM0001"], self.products, {}, client, self.output)
        self.check_pair()

    def test_missing_parameters_targets_teardown_after_typing(self):
        search = Mock(return_value=[self.review])
        self.collect(self.typing, search)
        search.assert_called_once()
        self.assertRegex(search.call_args.args[0], r"拆解|全面评测|讲解")
        self.check_pair()

    def test_search_pause_stops_and_publishes_prior_evidence(self):
        search = Mock(side_effect=Pause("HTTP 412"))
        with self.assertRaises(Pause):
            self.collect(self.review, search)
        search.assert_called_once()
        entry = self.record()
        self.assertEqual(entry["状态"], "缺合格音频")
        self.assertEqual(entry["参数"][0]["BV"], self.review)
        self.assertFalse(entry["WAV"])
        self.assertTrue((self.output / "source_cache.json").is_file())

    def test_paused_main_batch_counts_only_started_ids(self):
        products = {**self.products, "KM0002": ("MX","A11","键盘")}
        client = Bili(self.root,searcher=Mock(side_effect=Pause("SEARCH_RENDER_REQUIRED")))
        with self.assertRaises(Pause):
            run(list(products),products,{},client,self.output)
        self.assertEqual(list(json.loads((self.output/"products.json").read_text("utf8"))),["KM0001"])
        self.assertEqual(json.loads((self.output/"coverage.json").read_text("utf8"))["已处理"],1)

