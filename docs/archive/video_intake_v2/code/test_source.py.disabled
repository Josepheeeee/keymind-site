"""只使用临时目录与本地传输替身，测试不会访问 B 站。"""
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from pipelines.video_intake import source


class SourceTests(unittest.TestCase):
    def setUp(self):
        source.ROOT.mkdir(parents=True, exist_ok=True)
        folder = TemporaryDirectory(dir=source.ROOT)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bv = "BV0000000001"
        self.page = dict(bvid=self.bv, number=1, key=self.bv+"_p1", cid=125, title="A11 开箱", duration=130)
        self.client = source.Bili(self.root)
        self.client.views[self.bv] = [self.page]
        self.client.pilot = ["test-id"]
        self.client.save()
        self.sleep = self.enterContext(patch.object(source.time, "sleep"))
        self.enterContext(patch.object(source.time, "monotonic", return_value=100))

    def transport(self, *responses):
        tool = self.root / "tools/bdown/node_modules/bilibilidown-cli/dist/bdown.js"
        tool.parent.mkdir(exist_ok=True, parents=True)
        tool.touch()
        return self.enterContext(patch.object(source.subprocess, "run", side_effect=responses))

    @staticmethod
    def error(reason):
        return Mock(returncode=1, stderr=reason.encode("utf8"), stdout=b"{}")

    def test_retry_then_success(self):
        success = {"status":"ok", "bvid":self.bv, "pages":[{"page":1, "cid":125, "artifacts":{"subtitle":None}}]}
        call = self.transport(self.error("fetch failed"), self.error("HTTP 502"),
                              Mock(returncode=0, stderr=b"", stdout=json.dumps(success).encode()))
        self.assertEqual(self.client.cc(self.page), [])
        self.assertEqual(call.call_count, 3)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [6, 12])
        self.assertFalse(self.client.failures)
        self.assertEqual(source.Bili(self.root).pilot, ["test-id"])

    def test_search_page_caches_across_restarts_and_waits_ten_seconds(self):
        term = "A11 打字音"
        search = Mock(side_effect=[[self.bv,self.bv], []])
        with patch.object(source.time, "time", return_value=1000):
            a = source.Bili(self.root,searcher=search)
            self.assertEqual(a.search_page(term,1),[self.bv])
            b = source.Bili(self.root,searcher=search)
            self.assertEqual(b.search_page(term,1),[self.bv])
            self.assertFalse(b.search_page(term,2))
            self.assertFalse(source.Bili(self.root).search_page(term,2))
        self.assertEqual([x.args for x in search.call_args_list],[(term,1),(term,2)])
        self.sleep.assert_called_once_with(10)

    def test_restricted_search_never_advances_page_or_resumes_automatically(self):
        term = "A11 原声"
        for code in ("HTTP 412","HTTP 429","API_ERROR -352","-412","-429","v_voucher","验证码","HTTP 302"):
            with self.subTest(code=code), TemporaryDirectory(dir=self.root) as folder:
                search = Mock(side_effect=source.Pause(code))
                a = source.Bili(Path(folder),{term:[self.bv]},search)
                with self.assertRaises(source.Pause):
                    a.search_page(term,2)
                b = source.Bili(Path(folder),searcher=search)
                self.assertEqual(b.pending,dict(reason=code,term=term,page=2))
                self.assertEqual(b.candidates[term],[[self.bv]])
                with self.assertRaises(source.Pause):
                    b.search_page(term,2)
                with self.assertRaises(source.Pause):
                    b.search_page(term,2,retry_network=True)
                with self.assertRaises(source.Pause):
                    b.call(self.bv,"info")
                self.assertEqual(search.call_count,1)
                b.ingest({term:{"1":[self.bv]}})
                self.assertTrue(b.pending)
                b.ingest({term:{"2":["BV0000000002"]}})
                c = source.Bili(Path(folder))
                self.assertIsNone(c.pending)
                self.assertEqual(c.search_page(term,2),["BV0000000002"])
                self.assertEqual(c.search_page(term,1),[self.bv])

    def test_network_retry_is_opt_in_bounded_and_only_for_the_interrupted_page(self):
        t = "A11 讲解"
        search = Mock(side_effect=source.Pause("SEARCH_ECONNRESET"))
        a = source.Bili(self.root,searcher=search)
        with self.assertRaises(source.Pause):
            a.search_page(t,1)
        b = source.Bili(self.root,searcher=search)
        with self.assertRaises(source.Pause):
            b.search_page("A11 拆解",1,retry_network=True)
        with self.assertRaises(source.Pause):
            b.search_page(t,1,retry_network=True)
        with self.assertRaises(source.Pause):
            source.Bili(self.root,searcher=search).search_page(t,1,retry_network=True)
        self.assertEqual(search.call_count,2)

    def test_partial_page_does_not_cost_an_extra_search(self):
        ids = [f"BV{i:010d}" for i in range(9)]
        c = source.Bili(self.root,{"A11 打字音":ids},Mock(side_effect=AssertionError("第九条还没测")))
        c.pages = lambda bv: [dict(self.page,bvid=bv,key=bv+"_p1",title="A11 打字音")]
        c.cc = lambda page: []
        it = source.choose(c,("MX","A11","键盘"),lambda _:True,{},pid="test-id",gap=lambda:"缺合格音频")
        self.assertEqual({next(it)[0]["bvid"] for _ in range(9)},set(ids))

    def test_reserve_only_actual_alias_count_before_requesting_more_audio(self):
        ids = [f"BV{i:010d}" for i in range(8)]
        search = Mock(side_effect=source.Pause("HTTP 412"))
        c = source.Bili(self.root,{"MX 键盘 横评":ids[:2],"MX A11 测评":ids[2:7],
                                  "MX A11 打字音":ids[7:]},search)
        c.views.clear()
        c.pages = lambda bv: [dict(self.page,bvid=bv,key=bv+"_p1")]
        c.cc = Mock(return_value=[(1,2,"A11")])
        with self.assertRaises(source.Pause):
            list(source.choose(c,("MX","A11","键盘"),lambda _:True,{},pid="test-id",gap=lambda:"缺合格音频"))
        self.assertEqual(c.cc.call_count,8)
        self.assertEqual(c.progress["test-id"],ids)
        search.assert_called_once_with("A11 打字音",1)

    def test_generated_page_names_are_valid_browser_inputs(self):
        product = ("MX (明)", "Alpha80: Sun (太阳) / J1", "键盘")
        allowed = set(source.keywords(product))
        for gap in ("缺合格音频","缺字幕参数","证据不足"):
            pages = list(source.plan(product,gap))
            self.assertEqual(len(pages),len(set(pages)))
            self.assertTrue(all(term in allowed and source.valid_term(term) for term,_ in pages))
            self.assertIn(3,{n for _,n in pages})

    def test_search_auth_and_markup_guard_offline(self):
        script = r"""
        import assert from 'node:assert/strict'
        let status, html, n = 0
        globalThis.fetch = async (url, options) => {
          n++
          assert.equal(url.hostname,'search.bilibili.com')
          assert.equal(url.protocol,'https:')
          assert.equal(url.searchParams.get('keyword'),'A11 sound test')
          assert.equal(url.searchParams.get('page'),'2')
          assert.equal(options.redirect,'manual')
          assert.equal(options.headers.cookie,'fixture')
          return new Response(html,{status,headers:{'content-type':'text/html',location:'/login'}})
        }
        const {publicPage,searchFailure} = await import('./pipelines/video_intake/bdown.mjs')
        const search = () => publicPage('A11 sound test',2,'fixture')
        await assert.rejects(publicPage('test',1,''),/AUTH_REQUIRED/)
        const link = '<a href="//www.bilibili.com/zh-Hans/video/BV0000000001/">A11</a>'
        for ([status,html] of [[412,''],[429,''],[302,''],[200,'-412'],[200,'{"code":-352}'],
            [200,'-429'],[200,'v_voucher'],[200,'验证码'],[200,'请先登录'],[200,'captcha']]) {
          html += link
          await assert.rejects(search(), /HTTP |API_ERROR |LOGIN_OR_VERIFY|V_VOUCHER/)
        }
        assert.equal(n,10)
        html = '<div id="app"></div><script>'+link+'</script>'
        await assert.rejects(search(), e => searchFailure(e)==='SEARCH_RENDER_REQUIRED')
        assert.equal(searchFailure({cause:{code:'ECONNRESET'}}),'SEARCH_ECONNRESET')
        assert.equal(searchFailure(Error('Cookie=secret')),'SEARCH_FAILED')
        html = '暂无搜索结果'
        assert.deepEqual(await search(),[])
        html = link + link + '<a href="https://outside.invalid/video/BV0000000002/"></a>'
        assert.deepEqual(await search(),['BV0000000001'])
        """
        subprocess.run(["node","--input-type=module","-e",script],check=True,cwd=source.ROOT.parents[1])

    def test_no_response_text_or_cookie_in_search_checkpoint(self):
        with patch.object(source.subprocess,"run",return_value=self.error("Cookie=private.invalid")) as proc:
            with patch.dict(source.os.environ,{"BILI_COOKIE":"private.invalid"}):
                client = source.Bili(self.root,searcher=source.public_search)
                with self.assertRaisesRegex(source.Pause,"SEARCH_FAILED"):
                    client.search_page("A11 打字音",1)
        self.assertNotIn("BILI_COOKIE",proc.call_args.kwargs["env"])
        self.assertNotIn("private.invalid",client.path.read_text("utf8"))
        self.assertFalse(client.candidates)

    def test_expansion_pages_deduplicate_and_stop_at_24_even_after_restart(self):
        product = ("MX (明)", "A11 (黑) / Alpha", "键盘")
        ids = [f"BV{i:010d}" for i in range(35)]
        searches = []
        def provider(term,page):
            searches.append((term,page))
            if term == "A11 打字音":
                return {1:ids[:8],2:ids[5:16],3:ids[13:]}[page]
            return []
        def transport(bv, channel, page=1, cid=None):
            if channel=="info":
                return dict(title="A11 打字音",pages=[dict(page=1,cid=123)])
            self.assertEqual(channel,"subtitle")
            return []
        client = source.Bili(self.root, searcher=provider)
        client.views.clear()
        client.call = Mock(side_effect=transport)
        def consume(c):
            return [p["bvid"] for p,_,_ in source.choose(c,product,lambda _: True,{},pid="test-id",
                                                         gap=lambda:"缺合格音频")]
        self.assertEqual(consume(client),ids[:24])
        self.assertEqual([n for k,n in searches if k=="A11 打字音"],[1,2,3])
        self.assertEqual(len(searches),len(set(searches)))
        self.assertTrue(any("黑" in k for k,_ in searches))
        self.assertFalse(any(set("()（）/／") & set(k) for k,_ in searches))
        self.assertEqual(client.call.call_count,48)
        other = source.Bili(self.root,searcher=Mock(side_effect=AssertionError("超预算")))
        other.call = Mock(side_effect=AssertionError("重复联网"))
        self.assertEqual(consume(other),ids[:24])
        self.assertEqual(other.progress["test-id"],ids[:24])

    def test_full_brand_page_cannot_exhaust_model_budget_or_start_early_asr(self):
        product = ("MX","A11","键盘")
        brand = [f"BV{i:010d}" for i in range(30)]
        target = "BV0000000040"
        client = source.Bili(self.root,searcher=lambda term,page: brand if "键盘" in term else [target])
        client.views.clear()
        client.pages = lambda bv: [dict(self.page,bvid=bv,key=bv+"_p1",title="A11 详细评测")]
        client.cc = lambda p: [(1,2,"A11")] if p["bvid"]==target else []
        it = source.choose(client,product,lambda _:True,{},pid="test-id",gap=lambda:"证据不足")
        page,_,mode = next(it)
        self.assertEqual((page["bvid"],mode),(target,"native_cc"))
        self.assertLessEqual(len(client.progress["test-id"]),8)

    def test_external_title_cache_checks_last_card_before_spending_budget(self):
        product = ("MX","A11","键盘")
        ids = [f"BV{i:010d}" for i in range(32)]
        c = source.Bili(self.root,{"MX 键盘 横评":ids})
        c.views = {bv:[dict(self.page,bvid=bv,key=bv+"_p1",title="A11 评测" if bv==ids[-1] else "其他型号")]
                   for bv in ids}
        c.call = Mock(side_effect=AssertionError("不得重复搜源或查询元信息"))
        c.cc = Mock(return_value=[(0,1,"A11")])
        items = list(source.choose(c,product,lambda title:"A11" in title,{},pid="test-id"))
        self.assertEqual(c.progress["test-id"],[ids[-1]])
        self.assertEqual([page["bvid"] for page,_,_ in items],[ids[-1]])
        c.cc.assert_called_once()

    def test_restart_skips_gone_candidates_and_unknown_cc_still_blocks_asr(self):
        product = ("MX","A11","键盘")
        dead, unknown = "BV0000000030","BV0000000031"
        c = self.client
        c.ingest({"A11 测评":[dead,unknown,self.bv]})
        c.views[unknown]=[dict(self.page,bvid=unknown,key=unknown+"_p1")]
        c.tracks[self.page["key"]]=dict(native_cc=False,cid=125)
        c.failures={dead+"_p1/info":dict(reason="API_ERROR -404",attempts=1),
                    unknown+"_p1/subtitle":dict(reason="NETWORK_TIMEOUT",attempts=3)}
        c.save()
        other = source.Bili(self.root)
        other._attempt = Mock(side_effect=AssertionError("不应访问已失败候选"))
        self.assertFalse(list(source.choose(other,product,lambda _:True,{},pid="test-id",gap=lambda:"证据不足")))

    def test_retry_exhaustion_and_continue_to_next_candidate(self):
        calls = self.transport(*[self.error("fetch failed https://private.invalid/secret")]*3)
        later = dict(self.page, bvid="BV0000000002", key="BV0000000002_p1", title="A11 评测")
        self.client.views[later["bvid"]] = [later]
        src = self.root / "视频补采/字幕" / (later["key"] + ".srt")
        src.parent.mkdir(parents=True)
        src.write_text(source.srt([(1, 2, "搭载三模")]), encoding="utf8")
        self.client.batches = lambda p: [[self.bv, later["bvid"]]]
        candidates = list(source.choose(self.client, (), lambda _: True, {"原生CC": False}))
        self.assertEqual([p["key"] for p, _, _ in candidates], [later["key"]])
        self.assertEqual(calls.call_count, 3)
        with self.assertRaises(source.Skipped):
            self.client.cc(self.page)
        self.assertEqual(calls.call_count, 3)
        reloaded = source.Bili(self.root)
        self.assertEqual(reloaded.failures[self.page["key"]+"/subtitle"]["attempts"], 3)
        self.assertNotIn(self.page["key"], reloaded.tracks)
        self.assertNotIn("secret", reloaded.path.read_text("utf8"))

    def test_restricted_response_beats_network_diagnostic(self):
        for kind in ("HTTP 302", "HTTP 412", "HTTP 429", "LOGIN_OR_VERIFY", "验证码", "captcha", "need_login_subtitle"):
            with self.subTest(kind=kind):
                calls = self.transport(self.error("fetch failed " + kind))
                with self.assertRaises(source.Pause):
                    self.client.cc(self.page)
                calls.assert_called_once()
        self.assertFalse(self.client.failures)

    def test_gone_video_no_retry(self):
        call = self.transport(self.error("API_ERROR -404"))
        with patch.dict("sys.modules", imageio_ffmpeg=Mock(get_ffmpeg_exe=lambda: "ffmpeg")), self.assertRaises(source.Skipped):
            self.client.download(self.page, [])
        call.assert_called_once()
        self.assertEqual(self.client.failures[self.page["key"]+"/video"]["attempts"], 1)

    def test_stage_failure_classification_never_copies_response(self):
        for detail,kind in (
                ("INTAKE video_cdn ECONNRESET\nfetch failed","video_cdn/ECONNRESET"),
                ("INTAKE audio_cdn START\nsocket hang up","audio_cdn/STREAM_INTERRUPTED"),
                ("INTAKE video_cdn START\nterminated","video_cdn/terminated"),
                ("INTAKE playurl START\nHTTP 503","playurl/HTTP 503"),
                ("ffmpeg version 7.1 moov atom not found","ffmpeg/INCOMPLETE_STREAM"),
                ("ffmpeg exited with code 2","ffmpeg/MERGE_FAILED")):
            with self.subTest(kind=kind), self.assertRaises(source.Transient) as caught:
                source.failure((detail+" https://private.invalid/signed?secret=abc Cookie=test").encode(),"video")
            self.assertEqual(str(caught.exception),kind)
        with self.assertRaisesRegex(source.Skipped,"^video_cdn/REDIRECT_HOST$"):
            source.failure(b"INTAKE video_cdn REDIRECT_HOST\nUNEXPECTED_REDIRECT","video")
        with self.assertRaisesRegex(source.Skipped,"^FFMPEG_NOT_FOUND$"):
            source.failure(b"FFMPEG_NOT_FOUND /path/secret","video")
        with self.assertRaisesRegex(source.Transient,"BDOWN_PROCESS_EXIT"):
            source.failure(b"", "video", -9)
        with self.assertRaises(source.Pause):
            source.failure(b"INTAKE audio_cdn START\nsocket hang up HTTP 429", "video")

    def test_retry_videos_only_failed_verified_pages_and_skip_failed_cc(self):
        task = self.page["key"]+"/video"
        self.client.failures={k:dict(reason=r,attempts=n) for k,r,n in [
            (task,"请求失败",1),("BV0000000002_p1/video","NO_PLAYABLE_STREAM",1),
            ("BV0000000003_p1/subtitle","请求失败",1),("BV0000000004_p1/video","fetch failed",3)]}
        self.client.tracks[self.page["key"]]=dict(native_cc=False,cid=125)
        self.client.save()
        self.client.call=Mock(side_effect=AssertionError("不应重新预查"))
        self.client.download=Mock(side_effect=source.Pause("HTTP 412"))
        with self.assertRaises(source.Pause):
            self.client.retry_videos()
        self.assertIn(task,source.Bili(self.root).failures)
        self.client.download=Mock()
        self.client.retry_videos()
        self.client.download.assert_called_once_with(self.page,[])
        state=source.Bili(self.root)
        self.assertNotIn(task,state.failures)
        self.assertEqual(len(state.failures),3)
        self.assertEqual(state.replayed[self.page["key"]]["intent"],"typing")

    def test_video_subprocess_crash_and_temporary_reset_are_retried(self):
        failure = subprocess.CalledProcessError(1, "bdown", stderr=b"child process error")
        calls = self.transport(failure, self.error("INTAKE audio_cdn START\nterminated"),
                               self.error("INTAKE audio_cdn START\nERR_STREAM_PREMATURE_CLOSE"))
        with patch.dict("sys.modules", imageio_ffmpeg=Mock(get_ffmpeg_exe=lambda: "ffmpeg")), self.assertRaises(source.Skipped):
            self.client.download(self.page, [])
        self.assertEqual(calls.call_count,3)
        self.assertEqual(self.client.failures[self.page["key"]+"/video"],
                         dict(attempts=3,reason="audio_cdn/STREAM_INTERRUPTED"))

    def test_legacy_missing_srt_fetches_again_and_refreshes_cid(self):
        self.client.tracks[self.page["key"]] = dict(native_cc=True, cid=None, no_signal=True)
        self.page["cid"] = None
        self.client.call = Mock(side_effect=[
            dict(title="A11 开箱", pages=[dict(page=1, cid=234, duration=130)]),
            [(1, 2, "夹心棉")]
        ])
        self.client.batches = lambda p: [[self.bv]]
        candidates = list(source.choose(self.client, (), lambda _: True, {"原生CC": False}))
        self.assertEqual([mode for _, _, mode in candidates], ["native_cc"])
        self.client.call.assert_called_with(self.bv, "subtitle", 1, 234)
        self.assertEqual(self.client.tracks[self.page["key"]]["cid"], 234)
        self.assertNotIn("no_signal", self.client.tracks[self.page["key"]])

    def test_subtitle_unknown_does_not_enable_asr(self):
        client = Mock()
        client.batches.return_value = [[self.bv, "BV0000000002"]]
        client.pages.side_effect = [[self.page], [dict(self.page, bvid="BV0000000002")]]
        client.cc.side_effect = [[], source.Skipped("未识别字幕状态")]
        self.assertFalse(list(source.choose(client, (), lambda _: True, {"原生CC": False})))

    def test_native_without_sound_can_complement_pure_typing(self):
        client = Mock()
        client.batches.return_value = [[self.bv], ["BV0000000002"], ["BV0000000003"]]
        client.pages.side_effect = [
            [self.page], [dict(self.page, bvid="BV0000000002", title="A11 打字音")],
            [dict(self.page, bvid="BV0000000003", title="A11 与 B12 打字音对比")],
        ]
        client.cc.side_effect = [[(1, 2, "轴下垫")], [], []]
        candidates = list(source.choose(client, (), lambda _: True, {"原生CC": False}))
        self.assertEqual([(p["bvid"], mode) for p, _, mode in candidates],
                         [(self.bv, "native_cc"), ("BV0000000002", "typing")])

    def choices(self, names, with_cc=()):
        pages = {f"BV{i:010d}":dict(self.page, title=name, bvid=f"BV{i:010d}", key=f"BV{i:010d}_p1")
                 for i, name in enumerate(names)}
        client = Mock()
        client.batches.return_value = [list(pages)]
        client.pages.side_effect = lambda bv: [pages[bv]]
        client.cc.side_effect = lambda p: [(1,2,"三模")] if p["title"] in with_cc else []
        return [(p["bvid"], mode) for p, _, mode in source.choose(client, (), lambda _: True, {"原生CC":False})]

    def test_typing_order_after_native_includes_unboxing(self):
        names = ["A11 开箱与打字音", "A11 测评", "A11 打字音", "A11 打字音"]
        self.assertEqual(self.choices(names, {names[1]}), [
            ("BV0000000001","native_cc"), ("BV0000000002","typing"),
            ("BV0000000003","typing"), ("BV0000000000","typing")])

    def test_dual_use_asr_not_emitted_twice(self):
        self.assertEqual(self.choices(["A11 开箱原声", "A11 拆解评测与打字音", "A11 试打"]), [
            ("BV0000000001","asr_aux"), ("BV0000000002","typing"), ("BV0000000000","typing")])

    def test_detailed_review_before_short_description(self):
        names = ["A11 开箱", "A11 全面拆解测评", "A11 开箱实录原声"]
        self.assertEqual([bv for bv,_ in self.choices(names,names)],
                         ["BV0000000001","BV0000000002","BV0000000000"])

    def test_302_rejects_non_video_and_verification_without_leaking_location(self):
        script = """
        import assert from 'node:assert/strict'
        let now = 10000, count = 0, target
        Date.now = () => (now += 7000)
        globalThis.fetch = async () => {
          count++
          return new Response(null,{status:302,headers:{location:target}})
        }
        await import('./pipelines/video_intake/bdown.mjs')
        target = 'https://edge.bilivideo.com/path/a.m4s?secret=fixture'
        await assert.rejects(fetch('https://one.bilivideo.com/a.m4s'),/UNEXPECTED_REDIRECT/)
        target = 'https://passport.bilibili.com/login/a.m4s?secret=fixture'
        await assert.rejects(fetch('https://one.bilivideo.com/a.m4s'),/LOGIN_OR_VERIFY/)
        assert.equal(count,2)
        """
        result = subprocess.run(["node","--input-type=module","-e",script],check=True,
                                cwd=source.ROOT.parents[1],capture_output=True)
        self.assertNotIn(b"secret",result.stderr)
        self.assertIn(b"REDIRECT_POLICY",result.stderr)
        self.assertIn(b"LOGIN_OR_VERIFY",result.stderr)

    def test_media_redirect_stays_credential_free_and_stops_on_verification(self):
        # 本地 fetch 替身。既不发送请求，也不读取用户凭据。
        script = """
        import assert from 'node:assert/strict'
        process.argv.push('--with', 'video')
        let now = 10000
        Date.now = () => (now += 7000)
        let answers = []
        let calls = 0
        globalThis.fetch = async (url, opts) => {
          calls++
          assert.equal(opts.redirect, 'manual')
          if (url.hostname !== 'api.bilibili.com') {
            assert(!opts.headers.has('cookie'))
            assert(!opts.headers.has('authorization'))
          }
          const item = answers.shift()
          if (typeof item === 'string') return new Response(null,{status:302,headers:{location:item}})
          return new Response(null,{status:item})
        }
        await import('./pipelines/video_intake/bdown.mjs')
        const cdn = 'https://edge.bilivideo.com/video'
        const headers = {cookie:'test', authorization:'test'}
        answers = ['https://media.bilivideo.cn/clip', 200]
        assert((await fetch(cdn,{headers})).ok)
        assert.equal(calls,2)
        for (const target of ['https://notbilivideo.com/file','http://media.bilivideo.cn/x',
                              'https://api.bilibili.com/file','https://user@media.bilivideo.cn/x']) {
          answers = [target]
          await assert.rejects(fetch(cdn,{headers}), /UNEXPECTED_REDIRECT/)
        }
        answers = [cdn]
        await assert.rejects(fetch('https://api.bilibili.com/view',{headers}),/UNEXPECTED_REDIRECT/)
        answers = ['/a','/b','/c']
        await assert.rejects(fetch(cdn,{headers}),/UNEXPECTED_REDIRECT/)
        answers = ['/a','https://passport.bilibili.com/login']
        await assert.rejects(fetch(cdn,{headers}),/LOGIN_OR_VERIFY/)
        answers = ['/a',412]
        await assert.rejects(fetch(cdn,{headers}),/HTTP 412/)
        answers = [302,200]
        await assert.rejects(fetch(cdn,{headers}),/UNEXPECTED_REDIRECT/)
        assert.deepEqual(answers,[200])
        """
        subprocess.run(["node","--input-type=module","-e",script], check=True, cwd=source.ROOT.parents[1])

    def test_only_playurl_supplied_same_stream_backup_and_no_retry_on_control(self):
        script = """
        import assert from 'node:assert/strict'
        process.argv.push('--with','video')
        let now = 10000
        Date.now = () => (now += 7000)
        const a='https://one.bilivideo.com/foo/a.m4s', b='https://two.bilivideo.cn/foo/a.m4s'
        const log = []
        let location = 'https://outside.invalid/foo/a.m4s'
        globalThis.fetch = async (url,opts) => {
          if (url.hostname === 'api.bilibili.com') return Response.json({code:0,data:{dash:{
            video:[{height:360,base_url:'https://one.bilivideo.com/foo/v.m4s'}],
            audio:[{base_url:a,backup_url:['https://outside.invalid/foo/a.m4s',b]}]
          }}})
          assert(!opts.headers.has('cookie'))
          assert(!opts.headers.has('authorization'))
          log.push(url.href)
          if (url.href===b) return new Response(null,{status:200})
          return new Response(null,{status:302,headers:{location}})
        }
        await import('./pipelines/video_intake/bdown.mjs')
        await fetch('https://api.bilibili.com/x/player/playurl')
        const headers={cookie:'test',authorization:'test'}
        assert((await fetch(a,{headers})).ok)
        assert.deepEqual(log,[a,b])
        location='https://outside.invalid/verify/a.m4s'
        await assert.rejects(fetch(a,{headers}),/LOGIN_OR_VERIFY/)
        location='https://outside.invalid/different.m4s'
        await assert.rejects(fetch(a,{headers}),/UNEXPECTED_REDIRECT/)
        assert.deepEqual(log,[a,b,a,a])
        """
        subprocess.run(["node","--input-type=module","-e",script],check=True,cwd=source.ROOT.parents[1])

    def test_top_three_reviews_then_distinct_typing(self):
        choices = self.choices(["A11 开箱", "A11 评测", "A11 详细拆解打字音", "A11 讲解", "A11 打字音"])
        self.assertEqual(choices, [("BV0000000002", "asr_aux"), ("BV0000000000", "asr_aux"),
                                   ("BV0000000001", "asr_aux"), ("BV0000000004", "typing")])

    def test_invalid_media_does_not_block_review(self):
        for reason in ("API_ERROR -404", "NO_PLAYABLE_STREAM", "元数据格式异常"):
            with self.subTest(reason=reason):
                client = Mock()
                client.batches.return_value = [["a", "b", "c"]]
                client.pages.side_effect = [source.Skipped("视频元信息异常"),
                                            [dict(self.page, bvid="b")], [dict(self.page, bvid="c")]]
                client.cc.side_effect = [source.Skipped(reason), []]
                result = list(source.choose(client, (), lambda _: True, {"原生CC":False}))
                self.assertEqual([(p["bvid"], mode) for p, _, mode in result], [("c","asr_aux")])

    def test_multipart_review_only_checked_once(self):
        client = Mock()
        client.batches.return_value = [[self.bv]]
        sub = dict(self.page, number=2, key=self.bv+"_p2", title="A11 打字音")
        client.pages.return_value = [self.page, self.page.copy(), sub, sub.copy()]
        client.cc.return_value = []
        result = list(source.choose(client, (), lambda _: True, {"原生CC":False}))
        self.assertEqual(client.cc.call_count, 2)
        self.assertEqual([(p["number"],mode) for p,_,mode in result], [(1,"asr_aux"), (2,"typing")])

    def test_dead_media_after_cc_keeps_hit_but_skips_unavailable_video(self):
        for reason, expected in [("NO_PLAYABLE_STREAM", ["asr_aux", "typing"]),
                                 ("API_ERROR -404", ["asr_aux", "typing"]),
                                 ("网络超时", ["typing"])]:
            with self.subTest(reason=reason):
                client = Mock(failures={})
                client.batches.return_value = [["a"], ["b"], ["c"]]
                client.pages.side_effect = [[dict(self.page,bvid="a")], [dict(self.page,bvid="b")],
                                            [dict(self.page,bvid="c",title="A11 纯打字音")]]
                client.cc.side_effect = [[(1,2,"字幕")], [], []]
                stats = {"原生CC":False}
                it = source.choose(client, (), lambda _: True, stats)
                page, _, mode = next(it)
                self.assertEqual(mode, "native_cc")
                client.failures[page["key"]+"/video"] = {"reason":reason}
                self.assertEqual([m for _,_,m in it], expected)
                self.assertTrue(stats["原生CC"])
