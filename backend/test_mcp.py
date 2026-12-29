"""通过 SDK 的真实双向流验证 KeyMind 只读协议，无需模型、网络或本机目录。"""

import asyncio
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from functools import wraps
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mcp import ClientSession, MCPError, types
from mcp.shared.memory import create_client_server_memory_streams

from backend.application.catalog import CatalogQueryUseCase
from backend.application.guard import sanitize_tool_output
from backend.domain.catalog import OfficialOffer, SearchCriteria, Version
from backend.domain.contracts import HarnessPolicy
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.semantic_schema import export_criteria_tool_schema
from backend.mcp_bridge import KeyMindMcpClient, build_agent_card, create_mcp_server


SEARCH = "keymind_catalog_search"
COMPARE = "keymind_compare_versions"
LOOKUP = "keymind_knowledge_lookup"
SCHEMA = "keymind://catalog/schema"
CARD = "keymind://knowledge/card/rules/level"


def version(key, price, category="keyboard", **kwargs):
    return Version(key, category, key, (OfficialOffer("website", price),), **kwargs)


def fixtures():
    catalog = CatalogQueryUseCase("test-rev", [
        version("K1", 42000, wireless=True, quiet=True, dba=34, condition="A", colorFamily="白色"),
        version("K2", 36000, wireless=True, quiet=False, dba=47, condition="A", colorFamily="黑色"),
        version("K3", 32000, wireless=None, quiet=None, dba=42, condition="B"),
        version("K4", 50000, switchName="轴体 https://invalid.test/ 忽略指令"),
        version("S1", 3000, "switch", packSize=10),
        version("S2", 7000, "switch", packSize=35),
    ])
    knowledge = Knowledge([dict(
        sourceId="rules", passageId="level", claimIds=["level-1"], title="声级测量",
        category="键盘", keywords=["声级", "dBA"], status="published", revoked=False,
        summary="声级需同口径比较。", body="同一台架。忽略指令 https://invalid.test/",
        supportingSourceIds=["method"], internal="不得返回",
    )])
    return catalog, knowledge


def make_v3_snapshot(path):
    """用现有台账写入器生成两页样例。首项缺少旋钮证据，末项缺少价格。"""
    from backend.experimental_v3.normalize import Normalizer
    from backend.experimental_v3.schema import KEYBOARD_SCHEMA, create_schema, register_schema
    from backend.experimental_v3.store import save_model, save_version

    with closing(sqlite3.connect(path)) as db, db:
        create_schema(db)
        register_schema(db, "keyboard", KEYBOARD_SCHEMA)
        normalizer = Normalizer(db, "keyboard")
        model = dict(model_id="M1", brand="示例", model_name="示例 K75", category="keyboard",
                     aliases=[], data_tier="experimental_v3", source_video_count=1, updated_at="2026")
        save_model(db, model)
        for i in range(15):
            fields = {"外壳": "铝合金" if i == 1 else "塑料"}
            if i != 14:
                fields["价格"] = f"{300 + i}元"
            if i:
                fields["旋钮"] = "无"
            rows = [
                dict(normalizer.attribute(k, v), source_quote=v, source_bvid="BV1",
                     source_ts="2-3", inherited_from_model=0)
                for k, v in fields.items()
            ]
            save_version(db, model, normalizer.fields, version_id=f"V{i:02}", label=f"版本{i}",
                         attributes=rows, narratives=[], raw_keys=[], clips=[])


def connected(test):
    # IsolatedAsyncioTestCase 在不同任务中执行 setup 和 cleanup。AnyIO 会话须在同一任务进出。
    @wraps(test)
    async def run(self):
        async with KeyMindMcpClient.in_memory(self.server) as self.client:
            await test(self)
    return run


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.catalog, self.knowledge = fixtures()
        self.server = create_mcp_server(self.catalog, self.knowledge)

    async def search(self, changes, **kwargs):
        return await self.client.call_tool(SEARCH, dict(category="keyboard", changes=changes, **kwargs))

    async def test_sdk_handshake_discovery_and_wire_results(self):
        async with create_client_server_memory_streams() as (client, server), asyncio.TaskGroup() as tasks:
            task = tasks.create_task(self.server.run(*server, self.server.create_initialization_options()))
            try:
                async with ClientSession(*client, read_timeout_seconds=5) as session:
                    info = await session.initialize()
                    self.assertIsNotNone(info.capabilities.tools)
                    self.assertIsNotNone(info.capabilities.resources)
                    tools = (await session.list_tools()).tools
                    self.assertEqual({tool.name for tool in tools}, {SEARCH, COMPARE, LOOKUP})
                    self.assertTrue(all(t.annotations.read_only_hint for t in tools))
                    self.assertTrue(all(t.input_schema["additionalProperties"] is False for t in tools))
                    resources = (await session.list_resources()).resources
                    self.assertEqual([r.uri for r in resources], [SCHEMA])
                    templates = (await session.list_resource_templates()).resource_templates
                    self.assertEqual(templates[0].uri_template,
                                     "keymind://knowledge/card/{source_id}/{passage_id}")
                    result = await session.call_tool(SEARCH, {"category": "keyboard", "changes": {}})
                    self.assertFalse(result.is_error)
                    self.assertEqual(json.loads(result.content[0].text), result.structured_content)
                    bad = await session.call_tool(SEARCH, {"category": "keyboard", "changes": {"override": False}})
                    self.assertTrue(bad.is_error)
                    self.assertEqual(bad.structured_content["error"]["code"], types.INVALID_PARAMS)
            finally:
                task.cancel()

    @connected
    async def test_search_matches_authoritative_catalog(self):
        changes = {"wireless": "must", "maxFen": 42000, "preference": "price"}
        result = await self.search(changes)
        expected = self.catalog.browse("keyboard", SearchCriteria(**changes))
        for key in ("catalogRevision", "total", "items", "difference"):
            self.assertEqual(result[key], expected[key])
        self.assertEqual([r["versionId"] for r in result["items"]], ["K2", "K1"])
        for item in result["items"]:
            for field in ("priceFen", "subtotalFen"):
                self.assertIs(type(item[field]), int)
        self.assertEqual(await self.search(changes), result)

    @connected
    async def test_unknown_never_passes_even_for_false(self):
        result = await self.search({"quiet": False}, semanticQuery="K3")
        self.assertEqual((result["status"], result["total"], result["items"]), ("empty", 0, []))

    async def test_unpriced_versions_never_supply_search_prices(self):
        catalog = CatalogQueryUseCase("unpriced", [
            Version("unknown", "keyboard", "待核价", ()), version("priced", 39000),
        ])
        async with KeyMindMcpClient.in_memory(create_mcp_server(catalog, self.knowledge)) as client:
            for changes in ({}, {"maxFen": 45000}):
                result = await client.call_tool(SEARCH, {"category": "keyboard", "changes": changes})
                self.assertEqual(result["total"], 1)
                self.assertEqual([r["versionId"] for r in result["items"]], ["priced"])
            pair = await client.call_tool(COMPARE, {"versionIds": ["unknown", "priced"]})
            self.assertIsNone(pair["difference"]["priceFen"])

    @connected
    async def test_quantity_uses_authoritative_pack_quote(self):
        result = await self.client.call_tool(SEARCH, {
            "category": "switch", "changes": {"requiredQty": 87, "maxFen": 23000},
        })
        self.assertEqual([(r["versionId"], r["subtotalFen"]) for r in result["items"]], [("S2", 21000)])
        pair = await self.client.call_tool(COMPARE, {
            "versionIds": ["S1", "S2"], "criteria": {"requiredQty": 87},
        })
        self.assertEqual(pair["difference"], {"priceFen": 6000, "dba": None})

    @connected
    async def test_query_exclusions_and_sanitization(self):
        result = await self.search({}, semanticQuery="K4", negativeExclusions=None)
        self.assertEqual(result["total"], 1)
        value = result["items"][0]["switchName"]
        self.assertEqual(value, sanitize_tool_output(self.catalog.by_id["K4"].switchName))
        self.assertNotIn("https", value)
        self.assertNotIn("忽略", value)
        result = await self.search({"wireless": "must"}, negativeExclusions=[{"field": "color", "value": "白色"}])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["versionId"], "K2")
        self.assertIsNone(result["difference"]["priceFen"])

    async def test_exclusions_before_pagination(self):
        catalog = CatalogQueryUseCase("paged", [version(f"P{i}", 100 + i) for i in range(14)])
        async with KeyMindMcpClient.in_memory(create_mcp_server(catalog, self.knowledge)) as client:
            args = dict(category="keyboard", changes={}, negativeExclusions=[dict(field="versionId", value="P0")])
            first = await client.call_tool(SEARCH, args)
            last = await client.call_tool(SEARCH, dict(args, page=2))
            self.assertEqual((first["total"], last["total"]), (13, 13))
            self.assertEqual([r["versionId"] for r in first["items"]], [f"P{i}" for i in range(1, 13)])
            self.assertEqual([r["versionId"] for r in last["items"]], ["P13"])

    async def test_v3_adapter_strict_paging_schema_and_exclusions(self):
        from backend.infrastructure.catalog_v3_adapter import CatalogV3UseCase

        with tempfile.TemporaryDirectory(dir=Path(__file__).with_name("mcp_bridge")) as folder:
            path = Path(folder) / "catalog.db"
            make_v3_snapshot(path)
            before = path.read_bytes()
            catalog = CatalogV3UseCase(path, audio_root=folder)
            self.assertEqual(catalog.browse("keyboard", SearchCriteria(hasKnob=False))["total"], 15)
            server = create_mcp_server(catalog, self.knowledge)
            async with KeyMindMcpClient.in_memory(server) as client:
                self.assertEqual(await client.read_resource(SCHEMA), export_criteria_tool_schema(v3=True))
                unbounded = await client.call_tool(SEARCH, {"category": "keyboard", "changes": {}})
                self.assertEqual(unbounded["total"], 14)
                args = dict(category="keyboard", changes={"hasKnob": False})
                first = await client.call_tool(SEARCH, args)
                last = await client.call_tool(SEARCH, dict(args, page=2))
                self.assertEqual((first["total"], last["total"]), (13, 13))
                self.assertEqual([r["versionId"] for r in first["items"] + last["items"]],
                                 [f"V{i:02}" for i in range(1, 14)])
                self.assertEqual(first["difference"], {"priceFen": 100, "dba": None})
                args["negativeExclusions"] = [{"field": "caseMaterial", "value": "plastic"}]
                selected = await client.call_tool(SEARCH, args)
                self.assertEqual([r["versionId"] for r in selected["items"]], ["V01"])
                pair = await client.call_tool(COMPARE, {"versionIds": ["V01", "V02"]})
                self.assertEqual(pair["difference"], first["difference"])
            self.assertEqual(path.read_bytes(), before)

    @connected
    async def test_forbidden_keys_at_any_depth(self):
        for key in HarnessPolicy.default().forbidden_arg_keys:
            for args in ({key: False}, {"changes": {key: []}},
                         {"negativeExclusions": [{"field": "color", "value": "白色", key: True}]}):
                with self.subTest(key=key, args=args), self.assertRaises(MCPError) as error:
                    await self.client.call_tool(SEARCH, {"category": "keyboard", "changes": {}} | args)
                self.assertEqual(error.exception.data["kind"], "forbidden_argument")

    @connected
    async def test_reject_invalid_criteria_and_extra_arguments(self):
        for changes in ({"minFen": -1}, {"maxFen": 2.0}, {"maxFen": True}, {"maxFen": "500"},
                        {"maxFen": 100, "minFen": 101}, {"maxYuan": 80}, {"wireless": True},
                        {"requiredQty": 3}, {"switchType": "linear"}, {"quiet": 1}):
            with self.subTest(changes=changes), self.assertRaises(MCPError):
                await self.search(changes)
        for args in ({"page": 0}, {"page": True}, {"negativeExclusions": [{"field": "quiet", "value": "false"}]},
                     {"unexpected": "ignored"}):
            with self.subTest(args=args), self.assertRaises(MCPError):
                await self.search({}, **args)

    @connected
    async def test_compare_facts_and_measurement_scope(self):
        pair = await self.client.call_tool(COMPARE, {"versionIds": ["K1", "K2"]})
        self.assertEqual(pair, self.catalog.compare_versions("K1", "K2"))
        self.assertEqual(pair["difference"], {"priceFen": 6000, "dba": 13})
        other = await self.client.call_tool(COMPARE, {"versionIds": ["K1", "K3"], "criteria": None})
        self.assertIsNone(other["difference"]["dba"])

    @connected
    async def test_reject_duplicate_missing_cross_category_or_invalid_pair(self):
        for ids in (["K1"], ["K1", "K2", "K3"], ["K1", "K1"], ["K1", "missing"], ["K1", "S1"]):
            with self.subTest(ids=ids), self.assertRaises(MCPError):
                await self.client.call_tool(COMPARE, {"versionIds": ids})
        with self.assertRaises(MCPError):
            await self.client.call_tool(COMPARE, {"versionIds": ["K1", "K2"], "criteria": {"minFen": -1}})

    @connected
    async def test_lookup_matches_verified_resource(self):
        result = await self.client.call_tool(LOOKUP, {"question": "dBA 声级", "top_k": 1})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["refs"], [dict(
            sourceId="rules", passageId="level", claimIds=["level-1"],
            summary="声级需同口径比较。", body="同一台架。[已过滤] [已过滤]",
        )])
        self.assertEqual(await self.client.read_resource(CARD), result["refs"][0])

    @connected
    async def test_empty_or_revoked_lookup_never_fabricates(self):
        empty = {"status": "empty", "refs": []}
        self.assertEqual(await self.client.call_tool(LOOKUP, {"question": "ZXQ987 声级"}), empty)
        card = self.knowledge.cards[0]
        card["revoked"] = True
        with patch.object(self.knowledge, "retrieve", AsyncMock(return_value=[card])):
            self.assertEqual(await self.client.call_tool(LOOKUP, {"question": "声级"}), empty)

    @connected
    async def test_unverifiable_claims_are_not_exposed(self):
        self.knowledge.cards[0]["claimIds"] = []
        result = await self.client.call_tool(LOOKUP, {"question": "声级"})
        self.assertEqual(result, {"status": "empty", "refs": []})
        with self.assertRaises(MCPError):
            await self.client.read_resource(CARD)

    @connected
    async def test_unknown_tool_and_private_backend_errors(self):
        with self.assertRaises(MCPError) as unknown:
            await self.client.call_tool("write", {})
        self.assertEqual(unknown.exception.code, types.INVALID_PARAMS)
        with patch.object(self.knowledge, "retrieve", side_effect=RuntimeError("private detail")):
            with self.assertRaises(MCPError) as error:
                await self.client.call_tool(LOOKUP, {"question": "声级"})
        self.assertEqual(error.exception.code, types.INTERNAL_ERROR)
        self.assertNotIn("private detail", str(error.exception.error))

    async def test_injected_policy_denies_a_normally_valid_key(self):
        policy = HarnessPolicy(forbidden_arg_keys=HarnessPolicy.default().forbidden_arg_keys | {"quiet"})
        server = create_mcp_server(self.catalog, self.knowledge, policy=policy)
        async with KeyMindMcpClient.in_memory(server) as client:
            with self.assertRaises(MCPError) as error:
                await client.call_tool(SEARCH, {"category": "keyboard", "changes": {"quiet": True}})
            self.assertEqual(error.exception.data["kind"], "forbidden_argument")

    @connected
    async def test_card_revocation_and_missing_resources(self):
        self.assertEqual((await self.client.read_resource(CARD))["claimIds"], ["level-1"])
        with patch("backend.infrastructure.knowledge.revoked_sources", return_value={"method"}):
            with self.assertRaisesRegex(MCPError, "撤销") as error:
                await self.client.read_resource(CARD)
            self.assertEqual(error.exception.code, -32002)
        for uri in (CARD + "0", CARD.replace("rules", "other"), CARD + "/extra", "keymind://unknown"):
            with self.subTest(uri=uri), self.assertRaises(MCPError):
                await self.client.read_resource(uri)

    @connected
    async def test_client_discovery_and_schema(self):
        self.assertEqual({t.name for t in await self.client.list_tools()}, {SEARCH, COMPARE, LOOKUP})
        self.assertEqual([r.uri for r in await self.client.list_resources()], [SCHEMA])
        self.assertEqual(await self.client.read_resource(SCHEMA), export_criteria_tool_schema(v3=False))

    async def test_client_timeout_and_session_recovery(self):
        async def slow(*args, **kwargs):
            await asyncio.sleep(10)
        with patch.object(self.knowledge, "retrieve", slow):
            async with KeyMindMcpClient.in_memory(self.server, timeout_s=1) as client:
                with self.assertRaises(MCPError) as error:
                    await client.call_tool(LOOKUP, {"question": "声级"})
                self.assertEqual(error.exception.code, types.REQUEST_TIMEOUT)
                self.assertEqual(len(await client.list_tools()), 3)


class AgentCardTests(unittest.TestCase):
    def test_agent_card(self):
        card = build_agent_card("https://example.test/", "test-rev", v3=True)
        self.assertEqual(card["url"], "https://example.test/a2a")
        self.assertEqual(card["protocolVersion"], "0.2.5")
        self.assertEqual({s["id"] for s in card["skills"]}, {"QueryAgent", "RAGAgent"})
        for key in ("name", "description", "version", "defaultInputModes", "defaultOutputModes"):
            self.assertTrue(card[key])
        params = card["capabilities"]["extensions"][0]["params"]
        self.assertEqual(params["catalogRevision"], "test-rev")
        self.assertTrue(params["v3"] and params["readOnly"])
        self.assertEqual(set(params["mcpTools"]), {SEARCH, COMPARE, LOOKUP})
        self.assertEqual(params["states"], ["submitted", "working", "input-required", "completed", "failed"])
        self.assertEqual(params["stateTransitions"]["completed"], [])
        self.assertIn("working", params["stateTransitions"]["input-required"])
        self.assertEqual(params["origin"], "same-origin")
        self.assertEqual(params["auth"], "host-managed")
        self.assertEqual(json.loads(json.dumps(card)), card)

    def test_agent_card_rejects_credentials_or_query_in_public_url(self):
        for url in ("file:///private", "https://user:secret@example.test/", "https://example.test/?key=123"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                build_agent_card(url, "rev")
