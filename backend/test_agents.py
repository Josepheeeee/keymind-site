import asyncio
import json
import secrets
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agentscope.credential import OpenAICredential
from agentscope.model import OpenAIChatModel
from fastapi.testclient import TestClient

from backend.application.agents import MainAgent, RAGAgent
from backend.application.catalog import CatalogQueryUseCase
from backend.application.guard import SequencingTracker, Session, VerificationError
from backend.application.orchestrator import Orchestrator
from backend.infrastructure.agentscope_adapter import DispatchContext
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.store import snapshot
from backend.presentation.api import Cancel, Page, Turn


def call(name, **args):
    return dict(
        id="call_" + str(args.get("agent", name)),
        type="function",
        function=dict(name=name, arguments=json.dumps(args)),
    )


class ModelStub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["content-length"])))
        tools = [v["function"]["name"] for v in payload["tools"]]
        if "catalog_search" in tools:
            self.server.query_tools = {
                t["function"]["name"]: t["function"]["parameters"]
                for t in payload["tools"]
            }
        last = payload["messages"][-1]
        response = {"role": "assistant", "content": None}
        scenario = self.server.fake
        if last["role"] == "tool":
            if "task_dispatch" in tools:
                self.server.main_results = [
                    json.loads(m["content"])
                    for m in payload["messages"]
                    if m["role"] == "tool"
                ]
                if scenario == "dependent" and len(self.server.main_results) == 1:
                    version = self.server.main_results[0]["items"][0]["versionId"]
                    response["tool_calls"] = [
                        call(
                            "task_dispatch",
                            agent="RAGAgent",
                            demands=f"{version} 为什么调大试听音量分贝没变",
                        )
                    ]
                else:
                    response["content"] = (
                        "编造型号 K999999，1 元" if scenario == "fenced" else "done"
                    )
            else:
                data = json.loads(last["content"])
                if "catalog_search" in tools:
                    self.server.selection = data.get("selection")
                response["content"] = json.dumps(
                    dict(
                        versionIds=["K999999"]
                        if self.server.fake is True and "catalog_search" in tools
                        else [r["versionId"] for r in data.get("items", [])],
                        refs=[
                            [r["sourceId"], r["passageId"]]
                            for r in data.get("refs", [])[:1]
                        ],
                    )
                )
                if scenario == "fenced":
                    response["content"] = (
                        " \n```json\n" + response["content"] + "\n```\n "
                    )
        elif "task_dispatch" in tools:
            response["tool_calls"] = [
                call("task_dispatch", agent="QueryAgent", demands="450元以内"),
                call(
                    "task_dispatch",
                    agent="RAGAgent",
                    demands="为什么调大试听音量分贝没变",
                ),
            ]
            if scenario in ("unknown", "knowledge"):
                response["tool_calls"] = response["tool_calls"][1:]
            elif scenario == "dependent":
                response["tool_calls"] = response["tool_calls"][:1]
        elif "catalog_search" in tools:
            response["tool_calls"] = [
                call(
                    "catalog_search",
                    changes={"maxFen": 45000, "layout": "65%"}
                    if scenario == "switch"
                    else {
                        "maxFen": 50000,
                        "wireless": "must",
                        "equalPriorityGroups": [["quiet", "price"]],
                    }
                    if scenario == "equal"
                    else {"maxFen": 45000},
                )
            ]
        else:
            if scenario == "dependent":
                # AgentScope 可能在需求后追加时间提示，正文也可能分块。
                self.server.rag_demand = json.dumps(
                    [m["content"] for m in payload["messages"] if m["role"] == "user"],
                    ensure_ascii=False,
                )
            response["tool_calls"] = [
                call(
                    "knowledge_search",
                    question="云核紫光谐振系数 ZXQ987"
                    if scenario == "unknown"
                    else "调大试听音量分贝没变",
                )
            ]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps(
                dict(
                    id="mock",
                    object="chat.completion",
                    created=1,
                    model="mock",
                    choices=[
                        dict(
                            index=0,
                            message=response,
                            finish_reason="tool_calls"
                            if response.get("tool_calls")
                            else "stop",
                        )
                    ],
                    usage=dict(prompt_tokens=10, completion_tokens=10, total_tokens=20),
                )
            ).encode()
        )


class Dispatch(unittest.IsolatedAsyncioTestCase):
    async def test_knowledge_category_fallback(self):
        for category, label in (
            ("keyboard", "键盘"),
            ("keycap", "键帽"),
            ("switch", "轴体"),
            ("mouse", "mouse"),
            ("monitor", "monitor"),
        ):
            with self.subTest(category=category):
                g = SequencingTracker(Session(), 0, 0, "a")
                knowledge = SimpleNamespace(retrieve=AsyncMock(return_value=[]))
                page = SimpleNamespace(category=category)
                ctx = DispatchContext(None, g, page, None, knowledge, None)
                ctx.agent = lambda role, prompt, tools, iters: tools[0]

                async def result(search, demand):
                    g.pre("RAGAgent", "knowledge_search", {"question": demand})
                    await search(demand)
                    return SimpleNamespace(versionIds=[], refs=[])

                ctx.result = result
                await RAGAgent(ctx).run("测量条件")
                knowledge.retrieve.assert_awaited_once_with(
                    "测量条件", label, cross_category=True
                )

    async def test_dispatch_limits_even_after_empty(self):
        g = SequencingTracker(Session(), 0, 0, "a")
        page = Page(category="keyboard")
        ctx = DispatchContext(None, g, page, None, None, lambda *args: None)
        ctx.agent = lambda role, prompt, tools, *args: SimpleNamespace(
            dispatch=tools[0], state=page
        )

        async def reply(worker, *args):
            dispatch = worker.dispatch
            for demand in (None, "", "  ", "x" * 801):
                with self.assertRaises(VerificationError):
                    await dispatch("RAGAgent", demand)
            g.pre("MainAgent", "task_dispatch", {"agent": "RAGAgent"})
            await dispatch("RAGAgent", "定义")
            with self.assertRaises(VerificationError):
                await dispatch("RAGAgent", "换个说法")
            return "done"

        ctx.reply = reply
        empty = dict(status="empty", refs=[])
        with patch.object(RAGAgent, "run", return_value=(empty, empty)) as run:
            await MainAgent(ctx).run("定义")
        run.assert_awaited_once_with("定义")


class Integration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ModelStub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        revision, items, cards = snapshot()
        cls.catalog = CatalogQueryUseCase(revision, items)
        cls.knowledge = Knowledge(cards)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    async def run_turn(self, fake):
        self.server.fake = fake
        model = OpenAIChatModel(
            credential=OpenAICredential(
                api_key=secrets.token_urlsafe(),
                base_url=f"http://127.0.0.1:{self.server.server_port}/v1",
            ),
            model="mock",
            stream=False,
            max_retries=0,
        )
        orch = Orchestrator(self.catalog, self.knowledge, model, DispatchContext)
        turn = Turn(
            requestId="req",
            sessionId="test-session",
            turnId="turn",
            message={
                "knowledge": "黑色款标价450，试听音量与分贝的关系是什么？",
                "unknown": "云核紫光谐振系数 ZXQ987 是什么？",
                "dependent": "推荐450以内的，解释第一款的试听音量与分贝的关系",
            }.get(fake, "预算改到450，解释试听音量"),
            pageSnapshot=dict(
                category="keyboard",
                visibleIds=["K01", "K02"] if fake == "switch" else [],
                criteria=dict(maxFen=50000, wireless="must"),
            ),
        )
        run = orch.start(turn)
        self.assertIs(run, orch.start(turn))
        await run.task
        names = [v.get("name", v["type"]) for v in run.events]
        if fake not in ("unknown", "knowledge", "dependent"):
            self.assertEqual(names[1:3], ["STEP_STARTED", "STEP_STARTED"], names)
        self.assertIn("evidence.refs", names, (names, run.guard.failed))
        if fake != "unknown":
            self.assertIn(
                ("sample-playback", "playback"), run.guard.verified_evidence_refs
            )
        return run, names

    async def test_knowledge_done_for_hits_and_misses(self):
        for scenario, status in (("knowledge", "ok"), ("unknown", "empty")):
            with self.subTest(status=status):
                run, names = await self.run_turn(scenario)
                self.assertEqual(run.guard.calls["task_dispatch"], 1)
                self.assertEqual(run.guard.calls["catalog_search"], 0)
                self.assertFalse({"ui.patch", "ui.propose"} & set(names))
                self.assertEqual(run.status, "ok")
                (result,) = self.server.main_results
                self.assertEqual(result["status"], status)
                self.assertEqual(result["completedAgent"], "RAGAgent")
                self.assertIn("done", result["notice"])

    async def test_dependent_dispatch_uses_verified_version(self):
        run, names = await self.run_turn("dependent")
        self.assertEqual(run.status, "ok")
        self.assertEqual(run.guard.calls["task_dispatch"], 2)
        self.assertLess(names.index("ui.patch"), names.index("evidence.refs"))
        query, knowledge = self.server.main_results
        self.assertEqual(query["completedAgent"], "QueryAgent")
        self.assertIn("versionId", query["notice"])
        version = query["items"][0]["versionId"]
        self.assertIn(version, run.guard.verified_version_ids)
        self.assertIn(f"{version} 为什么调大试听音量分贝没变", self.server.rag_demand)
        self.assertEqual(knowledge["completedAgent"], "RAGAgent")
        self.assertIn("done", knowledge["notice"])

    async def test_catalog_replaced_before_tool_execution(self):
        class Waiting(DispatchContext):
            def agent(self, *args):
                return None

            async def reply(self, *args):
                self.guard.current()
                orch.catalog = SimpleNamespace(revision="replacement")
                self.guard.pre("QueryAgent", "catalog_search", {"changes": {}})
                return "done"

        orch = Orchestrator(self.catalog, self.knowledge, None, Waiting)
        turn = Turn(
            requestId="r",
            sessionId="session-a",
            turnId="t",
            message="查款",
            pageSnapshot={"category": "keyboard"},
        )
        run = orch.start(turn)
        with self.assertRaises(asyncio.CancelledError):
            await run.task
        self.assertTrue(run.finished)
        self.assertTrue(run.guard.cancelled)
        self.assertFalse(run.guard.calls)
        self.assertEqual([e["type"] for e in run.events], ["RUN_STARTED"])

    async def test_mixed(self):
        run, names = await self.run_turn(False)
        tools = self.server.query_tools
        self.assertEqual(set(tools), {"catalog_search"})
        changes = tools["catalog_search"]["properties"]["changes"]
        self.assertFalse(changes["additionalProperties"])
        self.assertIn("equalPriorityGroups", changes["properties"])
        self.assertIn("maxFen", changes["properties"])
        self.assertIn("ui.patch", names, (names, run.guard.failed))
        self.assertEqual(
            self.server.selection, {"versionIds": ["K01", "K03", "K07"], "refs": []}
        )
        criteria = run.events[names.index("ui.patch")]["value"]["criteria"]
        self.assertEqual((criteria["maxFen"], criteria["wireless"]), (45000, "must"))
        self.assertEqual(names[-1], "RUN_FINISHED")
        self.assertEqual(run.status, "ok")

    async def test_forgery(self):
        run, names = await self.run_turn(True)
        self.assertNotIn("ui.patch", names)
        self.assertEqual(run.status, "unverified")
        self.assertIn("商品编号未在本轮查库", " ".join(run.guard.diagnostics))
        self.assertNotIn("K999999", json.dumps(run.events))

    def test_smoke_assertions_offline(self):
        from backend.composition import build
        from backend.smoke_live import run_case

        # 复用相同 HTTP/SSE 解析和验收断言，隔离开发者的真实模型及向量配置。
        with (
            patch.dict(
                "os.environ",
                KEYMIND_STARTUP_WARMUP="0",
                KEYMIND_MODEL="mock",
                KEYMIND_API_KEY=secrets.token_urlsafe(),
                KEYMIND_MODEL_URL=f"http://127.0.0.1:{self.server.server_port}/v1",
                KEYMIND_EMBEDDING_MODEL="",
                KEYMIND_VOICE="0",
                NO_PROXY="127.0.0.1",
            ),
            TestClient(build()) as client,
        ):
            for scenario, case in [
                ("equal", "V03"),
                ("fenced", "V05"),
                ("switch", "V06"),
                ("unknown", "V07"),
            ]:
                with self.subTest(case=case):
                    self.server.fake = scenario
                    run_case(client, case)

    def test_voice_harness_trace(self):
        from backend.composition import build
        from backend.infrastructure.voice_trace import TraceStore

        self.server.fake = "fenced"
        with tempfile.TemporaryDirectory() as folder:
            traces = TraceStore(Path(folder))
            trace = traces.begin("local", "Zipformer")
            trace.close("completed")
            with (
                patch(
                    "backend.infrastructure.voice_trace.TraceStore", return_value=traces
                ),
                patch.dict(
                    "os.environ",
                    KEYMIND_STARTUP_WARMUP="0",
                    KEYMIND_MODEL="mock",
                    KEYMIND_API_KEY=secrets.token_urlsafe(),
                    KEYMIND_MODEL_URL=f"http://127.0.0.1:{self.server.server_port}/v1",
                    KEYMIND_EMBEDDING_MODEL="",
                    KEYMIND_VOICE="0",
                    KEYMIND_VOICE_LOG="1",
                    NO_PROXY="127.0.0.1",
                ),
                TestClient(build()) as client,
            ):
                request = dict(
                    requestId="trace",
                    turnId="one",
                    sessionId="session123",
                    voiceTraceId=trace.id,
                    message="预算改到450，解释试听音量",
                    pageSnapshot=dict(
                        category="keyboard",
                        criteria=dict(maxFen=50000, wireless="must"),
                    ),
                )
                for cursor in (0, 1):
                    response = client.post(
                        "/api/v1/ag-ui/run", json=dict(request, cursor=cursor)
                    )
                    self.assertIn("RUN_FINISHED", response.text)
            meta = json.loads((trace.path / "meta.json").read_text(encoding="utf8"))
            self.assertEqual(meta["criteriaSummary"], "≤ 450 元 · 必须无线")
            record = json.loads(
                (trace.path / "turn_trace.jsonl").read_text(encoding="utf8")
            )
            self.assertEqual(record["type"], "agent")
            self.assertTrue(record["harness"]["verified_version_ids"])
            self.assertIn(
                ["sample-playback", "playback"],
                record["harness"]["verified_evidence_refs"],
            )

    async def test_switch_requires_confirmation(self):
        run, names = await self.run_turn("switch")
        self.assertIn("compare_versions", self.server.query_tools)
        self.assertNotIn("ui.patch", names)
        self.assertIn("ui.propose", names)
        self.assertEqual(
            run.events[names.index("ui.propose")]["value"]["confirm"]["difference"][
                "priceFen"
            ],
            7000,
        )
        self.assertTrue(run.guard.pending_switch)
        self.assertEqual(
            [r["status"] for r in self.server.main_results if r.get("items")],
            ["propose"],
        )
        self.assertEqual(names.count("ui.propose"), 1)
        self.assertNotIn("K01", self.server.selection["versionIds"])

    async def test_cancel_only_matching_session_and_turn(self):
        started = asyncio.Event()
        released = asyncio.Event()

        class Waiting(DispatchContext):
            def agent(self, *args):
                return None

            async def reply(self, *args):
                started.set()
                try:
                    await asyncio.sleep(30)
                finally:
                    released.set()

        orch = Orchestrator(self.catalog, self.knowledge, None, Waiting)
        turn = Turn(
            requestId="a",
            sessionId="session-a",
            turnId="a",
            message="查款",
            pageSnapshot={"category": "keyboard"},
        )
        run = orch.start(turn)
        await asyncio.wait_for(started.wait(), 1)
        cancel = Cancel(requestId="b", sessionId="session-a", reason="stop")
        orch.cancel(cancel, "b")
        orch.cancel(cancel.model_copy(update={"sessionId": "session-b"}), "a")
        self.assertFalse(run.guard.cancelled)
        orch.cancel(cancel, "a")
        with self.assertRaises(asyncio.CancelledError):
            await run.task
        run.emit("ui.patch", {"status": "ok"})
        self.assertTrue(released.is_set())
        self.assertTrue(run.guard.cancelled)
        self.assertIs(orch.start(turn), run)
        self.assertEqual(len(run.events), 1)
