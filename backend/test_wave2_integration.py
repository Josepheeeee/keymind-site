"""Wave 2 集成测试：验证运维端点、安全头、分级限流、AG-UI 扩展契约与生产 Fail-Closed。"""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.application.catalog import CatalogQueryUseCase
from backend.application.orchestrator import Orchestrator
from backend.domain.contracts import HarnessPolicy, MemoryLedger
from backend.infrastructure.agentscope_adapter import DispatchContext
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.security import TieredRateLimiter, assert_production_ready
from backend.infrastructure.speech_preview import preview_transcript
from backend.infrastructure.store import snapshot
from backend.infrastructure.telemetry import CompositeTelemetrySink
from backend.presentation.api import create


class Wave2IntegrationTests(unittest.TestCase):
    def setUp(self):
        rev, items, cards = snapshot()
        self.catalog = CatalogQueryUseCase(rev, items)
        self.knowledge = Knowledge(cards)
        self.telemetry = CompositeTelemetrySink()
        self.orch = Orchestrator(
            self.catalog,
            self.knowledge,
            None,
            DispatchContext,
            telemetry=self.telemetry,
            policy=HarnessPolicy.default(),
        )
        self.limiter = TieredRateLimiter(
            tiers={"read": (20, 60.0), "preview": (10, 60.0), "voice": (5, 60.0), "agent": (2, 60.0)}
        )
        self.app = create(
            self.catalog,
            self.orch,
            None,
            preview_transcript,
            lambda *a: {"status": "ok"},
            Path("nonexistent-dist"),
            rate_limiter=self.limiter,
            telemetry=self.telemetry,
        )

    def test_ops_routes_security_headers_and_request_id(self):
        with TestClient(self.app) as client:
            res = client.get("/healthz", headers={"X-Request-Id": "req-trace-123"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["status"], "ok")
            self.assertEqual(res.headers["X-Request-Id"], "req-trace-123")
            self.assertEqual(res.headers["X-Frame-Options"], "DENY")
            self.assertIn("microphone=(self)", res.headers["Permissions-Policy"])

            card = client.get("/.well-known/agent.json")
            self.assertEqual(card.status_code, 200)
            body = card.json()
            self.assertIn("skills", body)

            metrics = client.get("/metrics")
            self.assertEqual(metrics.status_code, 200)
            self.assertEqual(metrics.headers["Cache-Control"], "no-store")
            self.assertIn("keymind_agent_turn_duration_seconds", metrics.text)

    def test_agui_emits_trace_ledger_and_relaxation_and_respects_agent_tier_limit(self):
        def payload(turn_id, message, criteria=None):
            return {
                "requestId": f"req-{turn_id}",
                "sessionId": "session-wave2-01",
                "turnId": turn_id,
                "message": message,
                "criteriaRevision": 1,
                "viewActionRevision": 1,
                "pageSnapshot": {"category": "keyboard", "criteria": criteria or {}},
                "memoryLedger": MemoryLedger(catalogRevision=self.catalog.revision).model_dump(),
            }

        with TestClient(self.app) as client:
            # 1) 零匹配反事实放宽 + trace.step + memory.ledger（走确定性预路由，0 LLM 调用）
            with client.stream(
                "POST",
                "/api/v1/ag-ui/run",
                json=payload("t1", "预算 1 元以内，必须无线"),
            ) as resp:
                self.assertEqual(resp.status_code, 200)
                events = [
                    json.loads(line[5:])
                    for line in resp.iter_lines()
                    if line.startswith("data:")
                ]
            names = [e.get("name") for e in events if e.get("type") == "CUSTOM"]
            self.assertIn("ui.patch", names)
            self.assertIn("relaxation.options", names)
            self.assertIn("trace.step", names)
            self.assertIn("memory.ledger", names)

            # 2) 第二次仍在 agent 档限流配额内（配额=2）
            r2 = client.post("/api/v1/ag-ui/run", json=payload("t2", "你好"))
            self.assertEqual(r2.status_code, 200)

            # 3) 第三次触发 agent 档 429，且不影响 read 档目录浏览
            r3 = client.post("/api/v1/ag-ui/run", json=payload("t3", "你好"))
            self.assertEqual(r3.status_code, 429)
            self.assertEqual(r3.json()["tier"], "agent")
            browse = client.post(
                "/api/v1/catalog/browse",
                json={"requestId": "req-b1", "category": "keyboard"},
            )
            self.assertEqual(browse.status_code, 200)

    def test_production_fail_closed_gate(self):
        with self.assertRaises(RuntimeError):
            assert_production_ready(
                {"voiceLog": False, "mediaReview": False, "simulatedCatalog": True},
                {"KEYMIND_ENV": "production", "KEYMIND_VOICE_LOG": "0", "KEYMIND_ALLOWED_HOSTS": "example.com"},
            )


if __name__ == "__main__":
    unittest.main()
