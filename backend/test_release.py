import copy
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.infrastructure import store
from backend.infrastructure.knowledge import Knowledge
from backend.release import check


class Gate(unittest.TestCase):
    def test_blocks(self):
        bad = dict(
            versionId="bad",
            category="keyboard",
            simulated=True,
            evidence={"recording": {"versionId": "other"}},
        )
        failures = " ".join(check(["bad", "missing"], [bad], Path.cwd()))
        for message in ["bad 虚构", "bad 官方", "bad recording", "missing 缺失"]:
            self.assertIn(message, failures)


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "releases"
        self.ids = ["K", "C", "S"]
        self.rows = []
        for key, category, fields in [
            (
                "K",
                "keyboard",
                dict(
                    layout="75%",
                    wireless=True,
                    numpad=False,
                    switchName="测试",
                    quiet=False,
                ),
            ),
            ("C", "keycap", dict(material="PBT", coverage="测试覆盖")),
            ("S", "switch", dict(packSize=35, switchName="测试", quiet=True)),
        ]:
            common = dict(versionId=key, configuration="测试台")
            evidence = {}
            for kind in ["recording", "photo"] + (["curve"] if key == "S" else []):
                name = key + kind + (".wav" if kind == "recording" else ".png")
                (self.base / name).write_bytes(name.encode())
                evidence[kind] = dict(**common, verified=True, file=name)
            evidence["recording"]["playbackPassed"] = True
            evidence["level"] = dict(
                **common,
                verified=True,
                dba=40,
                device="仪器",
                distance="30 cm",
                environment="室内",
            )
            offers = [
                dict(
                    source=src,
                    priceFen=price,
                    verifiedAt="2020-01-01",
                    expires="2099-12-31",
                    verified=True,
                    available=True,
                )
                for src, price in [("flagship", 7000), ("website", 9000)]
            ]
            self.rows.append(
                dict(
                    **common,
                    category=category,
                    name="测试" + key,
                    simulated=False,
                    offers=offers,
                    evidence=evidence,
                    **fields,
                )
            )
        self.cards = [
            dict(
                status="published",
                revoked=False,
                category="键盘",
                title="测试",
                keywords=["测试", "音量"],
                summary="临时条款",
                sourceId="doc",
                passageId="part",
                claimIds=["claim"],
            )
        ]
        self.enterContext(
            patch.dict(
                os.environ,
                KEYMIND_STARTUP_WARMUP="0",
                KEYMIND_SNAPSHOT_DIR=str(self.root),
                KEYMIND_MODEL="",
                KEYMIND_VOICE="0",
            )
        )

    def cli(self, *args, ok=True):
        proc = subprocess.run(
            [sys.executable, "-m", "backend.release", *args],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf8",
            env=dict(os.environ, PYTHONIOENCODING="utf8"),
        )
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def build(self, rev, ok=True):
        paths = []
        for key, data in zip(
            ["frozen", "evidence", "knowledge"], [self.ids, self.rows, self.cards]
        ):
            path = self.base / (key + ".json")
            path.write_text(json.dumps(data))
            paths.append(path)
        return self.cli("build", *paths, self.root, rev, ok=ok)

    def test_v09(self):
        for index, field, bad in [
            (0, "offers", []),
            (0, "offers.0.source", "third"),
            (0, "offers.1.expires", "2000-01-01"),
            (0, "offers.1.verified", 1),
            (0, "offers.1.verifiedAt", "2098-12-31"),
            (0, "wireless", "未知"),
            (0, "evidence.recording.versionId", "C"),
            (0, "evidence.recording.playbackPassed", 1),
            (0, "evidence.recording.file", "../outside.wav"),
            (1, "evidence.level.distance", ""),
            (1, "coverage", []),
            (2, "evidence.curve", None),
            (2, "simulated", True),
            (2, "packSize", False),
            (0, "configuration", " "),
        ]:
            with self.subTest(field=field):
                rows = copy.deepcopy(self.rows)
                obj = rows[index]
                *parts, last = field.split(".")
                for part in parts:
                    obj = obj[int(part) if part.isdigit() else part]
                obj[last] = bad
                errors = check(self.ids, rows, self.base)
                self.assertTrue(
                    any(e.startswith(self.ids[index] + " ") for e in errors), errors
                )
        self.assertTrue(check(self.ids * 2, self.rows, self.base))
        self.assertTrue(check(self.ids[:2], self.rows[:2], self.base))
        self.rows[0]["offers"].pop()
        self.assertTrue(check(self.ids, self.rows, self.base))
        self.rows[0]["siteAbsent"] = True
        self.assertFalse(check(self.ids, self.rows, self.base))
        (self.base / "Kphoto.png").write_bytes(b"")
        self.assertTrue(check(self.ids, self.rows, self.base))

    def test_rejected_build_never_overwrites(self):
        self.build("one")
        db = self.root / "one/catalog.db"
        before = db.read_bytes()
        for key, val in [
            ("status", "draft"),
            ("sourceId", ""),
            ("passageId", None),
            ("claimIds", []),
            ("revoked", True),
        ]:
            with patch.dict(self.cards[0], {key: val}):
                self.assertIn(key, self.build("two", ok=False))
                self.assertFalse((self.root / "two").exists())
        self.rows[0]["simulated"] = True
        self.assertIn("K 虚构", self.build("one", ok=False))
        self.assertEqual(db.read_bytes(), before)

    def test_service_and_rollback(self):
        self.assertIn("one", self.build("one"))
        with self.assertRaises(OSError):
            store.snapshot()
        self.cli("switch", self.root, "one")
        from backend.composition import build

        with TestClient(build()) as client:
            flags = client.get("/api/v1/features").json()
            self.assertFalse(flags["simulatedCatalog"])
            self.assertEqual(flags["catalogRevision"], "one")
            data = client.post(
                "/api/v1/catalog/browse",
                json=dict(
                    requestId="test", category="switch", criteria=dict(requiredQty=87)
                ),
            ).json()
            item = data["items"][0]
            self.assertEqual((item["source"], item["subtotalFen"]), ("website", 27000))
            self.assertIn("测试台", item["condition"])
            for kind in ("photo", "recording", "curve"):
                url = item[kind]
                self.assertTrue(
                    client.get(url).content.startswith(("S" + kind).encode())
                )
                self.assertEqual(client.put(url).status_code, 405)
            self.assertEqual(
                client.get(
                    item["recording"], headers={"Range": "bytes=0-2"}
                ).status_code,
                206,
            )
            for path in ["%2e%2e%2fcatalog.db", "catalog.db", "%2e%2e%5ccatalog.db"]:
                self.assertEqual(
                    client.get("/api/v1/media/one/" + path).status_code, 404
                )
        self.rows[0]["name"] = "第二版"
        self.build("two")
        self.cli("switch", self.root, "two")
        rev, versions, cards = store.snapshot()
        self.assertEqual((rev, versions[0].name), ("two", "第二版"))
        kb = Knowledge(cards)
        self.assertEqual(kb.search("测试", "键盘"), self.cards)
        self.cli("revoke", self.root, "doc")
        self.assertFalse(kb.valid(cards[0]))
        self.assertFalse(kb.search("测试", "键盘"))
        self.assertIn("doc", self.build("three", ok=False))
        self.cli("rollback", self.root)
        rev, versions, cards = store.snapshot()
        self.assertEqual((rev, versions[0].name), ("one", "测试K"))
        self.assertFalse(Knowledge(cards).search("测试", "键盘"))
        self.assertEqual(TestClient(build()).get(item["photo"]).status_code, 200)

    def test_atomic_failure_and_isolation(self):
        self.build("first")
        self.cli(self.base / "frozen.json", self.base / "evidence.json")
        self.cli("switch", self.root, "first")
        self.build("second")
        (self.root / "second" / "report.json").write_text("{}")
        self.cli("switch", self.root, "second", ok=False)
        self.cli("rollback", self.root, ok=False)
        self.assertEqual(store.snapshot()[0], "first")
        self.cli("switch", self.root, "../first", ok=False)
        self.assertEqual(store.snapshot()[0], "first")
        with patch.dict(os.environ, KEYMIND_SNAPSHOT_DIR=""):
            rev, rows, _ = store.snapshot()
            self.assertTrue(
                rev.startswith("sample-") and all(v.simulated for v in rows)
            )

    def test_reference_recheck(self):
        self.build("first")
        self.cli("switch", self.root, "first")
        from backend.composition import build

        from backend.test_agents import ModelStub

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), ModelStub))
        server.fake = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        with patch.dict(
            os.environ,
            KEYMIND_MODEL="mock",
            KEYMIND_API_KEY="offline",
            KEYMIND_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1",
            KEYMIND_EMBEDDING_MODEL="",
            NO_PROXY="127.0.0.1,localhost",
        ):
            with TestClient(build()) as client:
                url = "/api/v1/knowledge/reference?sourceId=doc&passageId=part"
                self.assertEqual(client.get(url).json()["claimIds"], ["claim"])
                turn = dict(
                    sessionId="test-session",
                    requestId="test",
                    turnId="turn",
                    message="预算改到450，解释试听音量",
                    pageSnapshot={"category": "keyboard"},
                )

                def run():
                    response = client.post("/api/v1/ag-ui/run", json=turn)
                    events = [
                        json.loads(line[6:])
                        for line in response.text.splitlines()
                        if line.startswith("data: ")
                    ]
                    return next(
                        e["value"]["refs"]
                        for e in events
                        if e.get("name") == "evidence.refs"
                    )

                self.assertEqual(run(), self.cards)
                self.cli("revoke", self.root, "doc")
                self.assertEqual(client.get(url).status_code, 404)
                self.assertEqual(run(), [])
                turn["turnId"] = "second"
                self.assertEqual(run(), [])
