import asyncio
import json
import os
import queue
import secrets
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from backend.composition import build
from backend.infrastructure.config import load_config
from backend.infrastructure.dashscope_asr import (
    MODELS,
    PREFIXES,
    QWEN,
    QWEN_STREAMING,
    DashScope,
)
from backend.infrastructure.knowledge import Embeddings
from backend.infrastructure.voice_trace import TraceStore


class RealtimeStub:
    def __init__(self):
        self.queue = queue.Queue()
        self.closed = threading.Event()

    def connect(self):
        pass

    def send_event(self, event):
        self.settings = event["session"]

    def append_audio(self, pcm):
        self.queue.put(
            dict(
                type="conversation.item.input_audio_transcription.text",
                text="静音",
                stash="轴",
            )
        )

    def end_session(self):
        self.queue.put(
            dict(
                type="conversation.item.input_audio_transcription.completed",
                transcript="静音轴，说完了",
            )
        )
        self.queue.put(dict(type="session.finished"))

    def events(self):
        yield from iter(self.queue.get, None)

    def close(self):
        self.closed.set()
        self.queue.put(None)


class Phase3(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("backend.composition.load_config"))
        self.secret = secrets.token_urlsafe()
        self.enterContext(
            patch.dict(
                os.environ,
                KEYMIND_STARTUP_WARMUP="0",  # 假密钥只用于校验配置，禁止后台向量请求。
                KEYMIND_ASR_PROVIDER="dashscope",
                KEYMIND_ASR_MODEL=QWEN,
                DASHSCOPE_API_KEY=self.secret,
                KEYMIND_VOICE="1",
                KEYMIND_MODEL="",
                KEYMIND_EMBEDDING_URL="",
                KEYMIND_EMBEDDING_MODEL="text-embedding-v4",
            )
        )
        os.environ.pop("KEYMIND_VOICE_LOG", None)
        self.root = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "voice-traces"
        )
        self.traces = TraceStore(self.root)
        self.enterContext(
            patch(
                "backend.infrastructure.voice_trace.TraceStore",
                return_value=self.traces,
            )
        )
        self.sdk = self.enterContext(
            patch("backend.infrastructure.dashscope_asr.Client")
        ).return_value
        self.stream = RealtimeStub()
        self.sdk.audio.realtime.connect.return_value = self.stream

    def test_environment(self):
        config = self.root.parent / "config"
        config.write_text(
            "KEYMIND_ASR_MODEL=other\nKEYMIND_PHASE_TEST=loaded\n", encoding="utf8"
        )
        load_config(config)
        self.assertEqual(os.environ["KEYMIND_PHASE_TEST"], "loaded")
        self.assertEqual(os.environ["KEYMIND_ASR_MODEL"], QWEN)
        self.assertEqual(
            Embeddings.configured().url,
            "https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings",
        )
        os.environ["DASHSCOPE_API_KEY"] = ""
        self.assertIsNone(Embeddings.configured())
        with TestClient(build()) as client:
            self.assertIsNone(client.get("/api/v1/features").json()["voiceMode"])

    def connect(self, client):
        features = client.get("/api/v1/features").json()
        self.assertEqual(
            (features["voiceMode"], features["voiceModel"]), ("cloud", QWEN)
        )
        auth = client.post("/api/v1/voice/ticket", json=dict(requestId="test")).json()
        self.assertNotIn("mode", auth)
        ws = client.websocket_connect("/api/v1/voice/stream")
        return ws, auth

    def metadata(self, token):
        text = (self.root / token / "meta.json").read_text(encoding="utf8")
        self.assertNotIn(self.secret, text)
        self.assertNotIn(self.root.as_posix(), text)
        return json.loads(text)

    def test_voice_log_default_and_explicit_override(self):
        for value, enabled in [(None, True), ("1", True), ("", True), ("0", False)]:
            with self.subTest(value=value):
                if value is not None:
                    os.environ["KEYMIND_VOICE_LOG"] = value
                with TestClient(build()) as client:
                    self.assertIs(
                        client.get("/api/v1/features").json()["voiceLog"], enabled
                    )
                self.assertFalse(self.root.exists())

    def test_trace(self):
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                token = ws.receive_json()["voiceTraceId"]
                self.assertRegex(token, "^[a-f0-9]{32}$")
                self.assertEqual(self.metadata(token)["status"], "recording")
                self.assertIn(
                    "TKL",
                    self.stream.settings["input_audio_transcription"]["corpus"]["text"],
                )
                ws.send_bytes(bytes(3200))
                event = ws.receive_json()
                self.assertEqual((event["type"], event["text"]), ("partial", "静音轴"))
                ws.send_text("finish")
                self.assertEqual(ws.receive_json()["type"], "final")
                self.assertEqual(ws.receive_json()["type"], "finished")
                self.assertEqual(ws.receive()["code"], 1000)
            self.assertTrue(self.stream.closed.is_set())
            response = client.post(
                "/api/v1/catalog/preview",
                json=dict(
                    requestId=self.secret,
                    voiceTraceId=token,
                    category="keyboard",
                    transcript="静音轴",
                ),
            )
            self.assertEqual(response.status_code, 200)
            meta = self.metadata(token)
            self.assertEqual(meta["traceId"], token)
            self.assertTrue(meta["createdAt"])
            self.assertEqual(meta["status"], "completed")
            self.assertEqual(meta["durationMs"], 100)
            self.assertEqual((meta["provider"], meta["model"]), ("cloud", QWEN))
            self.assertEqual(meta["finalTranscript"], "静音轴，说完了")
            self.assertEqual(meta["criteriaSummary"], "静音轴")
            folder = self.root / token
            with wave.open(str(folder / "audio.wav")) as wav:
                self.assertEqual(wav.getparams()[:4], (1, 2, 16000, 1600))

            def records(name):
                data = (folder / (name + ".jsonl")).read_text(encoding="utf8")
                self.assertFalse(self.secret in data)
                return [json.loads(row) for row in data.splitlines()]

            events = records("asr_events")
            self.assertTrue(all(e["timestamp"] for e in events))
            self.assertEqual([e["type"] for e in events], ["partial", "final"])
            self.assertEqual([e["type"] for e in records("turn_trace")], ["preview"])

    def test_cancel_retains_partial_trace(self):
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                token = ws.receive_json()["voiceTraceId"]
                ws.send_bytes(bytes(3200))
                self.assertEqual(ws.receive_json()["type"], "partial")
                # 队尾已收到，但引擎未返回第二次转写。
                self.stream.append_audio = Mock()
                ws.send_bytes(bytes(3200))
                ws.send_text("cancel")
                self.assertEqual(ws.receive()["code"], 1000)
            self.assertTrue(self.stream.closed.is_set())
            meta = self.metadata(token)
            self.assertEqual(meta["status"], "cancelled")
            self.assertEqual(meta["finalTranscript"], "静音轴")
            self.assertEqual(meta["durationMs"], 200)
            with wave.open(str(self.root / token / "audio.wav")) as wav:
                self.assertEqual(wav.getnframes(), 3200)
            self.assertGreater(
                (self.root / token / "asr_events.jsonl").stat().st_size, 0
            )
            self.assertTrue((self.root / token / "turn_trace.jsonl").is_file())

    def test_cancel_during_connection(self):
        connecting = threading.Event()

        def wait_for_close():
            connecting.set()
            self.stream.closed.wait(3)

        self.stream.connect = wait_for_close
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                self.assertTrue(connecting.wait(2))
                ws.send_text("cancel")
                self.assertEqual(ws.receive()["code"], 1000)
            self.assertTrue(self.stream.closed.is_set())
        (token,) = self.traces.active
        meta = self.metadata(token)
        self.assertEqual((meta["status"], meta["durationMs"]), ("cancelled", 0))

    def test_cancel_and_immediate_browser_close(self):
        # Chrome 发 cancel 后会立即断开，服务端回送关闭帧时连接可能已消失。
        app = build()
        with TestClient(app) as client:
            _, auth = self.connect(client)
        receive = AsyncMock(side_effect=[
            {"type": "websocket.connect"},
            {"type": "websocket.receive", "text": json.dumps(auth)},
            {"type": "websocket.receive", "text": "cancel"},
        ])
        closes = []

        async def send(message):
            if message["type"] == "websocket.close":
                closes.append(message["code"])
                raise OSError("connection closed")

        scope = dict(
            type="websocket", path="/api/v1/voice/stream", headers=[], query_string=b""
        )
        asyncio.run(app(scope, receive, send))
        self.assertEqual(closes, [1000])
        (token,) = self.traces.active
        self.assertEqual(self.metadata(token)["status"], "cancelled")

    def test_disconnect_retains_error_trace(self):
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                token = ws.receive_json()["voiceTraceId"]
                ws.send_bytes(bytes(3200))
                self.assertEqual(ws.receive_json()["type"], "partial")
                ws.close()
                self.assertTrue(self.stream.closed.wait(2))
            self.assertEqual(self.metadata(token)["status"], "error")
            self.assertEqual(self.metadata(token)["durationMs"], 100)

    def test_asr_error_retains_audio_without_secret(self):
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                token = ws.receive_json()["voiceTraceId"]
                ws.send_bytes(bytes(3200))
                self.assertEqual(ws.receive_json()["type"], "partial")
                self.stream.queue.put(dict(type="error", message=self.secret))
                self.assertEqual(ws.receive()["code"], 1011)
            self.assertEqual(self.metadata(token)["status"], "error")
            with wave.open(str(self.root / token / "audio.wav")) as wav:
                self.assertEqual(wav.getnframes(), 1600)

    def test_transcript_merges_latest_segments_and_redacts(self):
        trace = self.traces.begin("cloud", QWEN)
        terms = "PBT/ABS 区别，2.4G/蓝牙/有线，K01/K02，75%/98%"
        for revision, (segment, text) in enumerate(
            [
                (0, "静音"),
                (0, "静音轴"),
                (1, rf"预算 {self.secret} sk-abcd C:\Users\alice\secret.txt {terms}"),
                (2, r"文件 /Users/alice/keymind/audio.wav 和 \\server\share\file"),
            ]
        ):
            trace.asr(
                dict(
                    type="final" if revision == 1 else "partial",
                    segmentId=segment,
                    revision=revision,
                    text=text,
                    audioSpan=[0, 100],
                )
            )
        trace.close("cancelled")
        meta = self.metadata(trace.id)
        expected = f"预算 [已隐藏] [已隐藏] [已隐藏] {terms}"
        paths = "文件 [已隐藏] 和 [已隐藏]"
        self.assertEqual(meta["finalTranscript"], f"静音轴，{expected}，{paths}")
        events = (trace.path / "asr_events.jsonl").read_text(encoding="utf8")
        self.assertEqual(
            [json.loads(line)["text"] for line in events.splitlines()],
            ["静音", "静音轴", expected, paths],
        )

    def test_preview_keeps_latest_valid_summary(self):
        trace = self.traces.begin("local", "Zipformer")
        trace.close("completed")
        with TestClient(build()) as client:
            for rev, transcript in [
                (3, "450以内，必须无线"),
                (2, "500以内"),
                (4, "500左右"),
            ]:
                result = client.post(
                    "/api/v1/catalog/preview",
                    json=dict(
                        requestId="test",
                        voiceTraceId=trace.id,
                        criteriaRevision=rev,
                        category="keyboard",
                        transcript=transcript,
                    ),
                )
                self.assertEqual(result.status_code, 200)
        self.assertEqual(
            self.metadata(trace.id)["criteriaSummary"], "≤ 450 元 · 必须无线"
        )

    # TEMP_TEST_ONLY: 上线前随回听模块移除以下四项。
    def test_review_requires_voice_log(self):
        url = "/api/v1/dev/voice-traces"
        with TestClient(build()) as client:
            self.assertEqual(client.get(url).json(), {"items": []})
        os.environ["KEYMIND_VOICE_LOG"] = "0"
        with TestClient(build()) as client:
            self.assertEqual(client.get(url).status_code, 404)
            self.assertFalse(
                any(route.path.startswith(url) for route in client.app.routes)
            )

    def test_review_list_range_delete_and_clear(self):
        url = "/api/v1/dev/voice-traces"
        first = self.traces.begin("local", "Zipformer")
        first.close("cancelled")
        second = self.traces.begin("cloud", QWEN)
        second.audio(bytes(3200))
        second.asr(
            dict(
                type="final",
                segmentId=0,
                revision=1,
                text="450以内",
                audioSpan=[0, 100],
            )
        )
        second.close("completed")
        with TestClient(build()) as client:
            client.post(
                "/api/v1/catalog/preview",
                json=dict(
                    requestId="test",
                    voiceTraceId=second.id,
                    category="keyboard",
                    transcript="450以内",
                ),
            )
            rows = client.get(url).json()["items"]
            self.assertEqual([r["traceId"] for r in rows], [second.id, first.id])
            self.assertEqual(
                rows[0],
                dict(
                    traceId=second.id,
                    createdAt=self.metadata(second.id)["createdAt"],
                    durationMs=100,
                    status="completed",
                    provider="cloud",
                    model=QWEN,
                    transcript="450以内",
                    criteriaSummary="≤ 450 元",
                    hasAudio=True,
                ),
            )
            self.assertFalse(rows[1]["hasAudio"])
            audio = f"{url}/{second.id}/audio"
            response = client.get(audio, headers={"Range": "bytes=0-3"})
            self.assertEqual((response.status_code, response.content), (206, b"RIFF"))
            self.assertEqual(response.headers["Content-Type"], "audio/wav")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(
                client.get(audio).content, (second.path / "audio.wav").read_bytes()
            )
            self.assertEqual(client.delete(f"{url}/{second.id}").json(), {"deleted": 1})
            self.assertNotIn(second.id, self.traces.active)
            self.assertFalse(second.path.exists())
            self.assertEqual(client.get(audio).status_code, 404)
            self.assertEqual(client.delete(f"{url}/{second.id}").status_code, 404)
            self.traces.active.clear()  # 重启后仍能列出磁盘记录。
            (remaining,) = client.get(url).json()["items"]
            self.assertEqual(remaining["traceId"], first.id)
            self.assertEqual(client.delete(url).json(), {"deleted": 1})
            self.assertEqual(client.get(url).json()["items"], [])
            self.assertFalse(self.traces.active or first.path.exists())

    def test_review_rejects_active_recording(self):
        url = "/api/v1/dev/voice-traces"
        saved = self.traces.begin("cloud", QWEN)
        saved.close("completed")
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                token = ws.receive_json()["voiceTraceId"]
                ws.send_bytes(bytes(3200))
                self.assertEqual(ws.receive_json()["type"], "partial")
                recent = client.get(url).json()["items"][0]
                self.assertEqual(recent["status"], "recording")
                self.assertEqual(recent["durationMs"], 100)
                self.assertEqual(recent["transcript"], "静音轴")
                self.assertFalse(recent["hasAudio"])
                self.assertEqual(client.get(f"{url}/{token}/audio").status_code, 409)
                self.assertEqual(client.delete(f"{url}/{token}").status_code, 409)
                self.assertEqual(client.delete(url).status_code, 409)
                self.assertTrue(saved.path.exists())
                ws.send_text("cancel")
                self.assertEqual(ws.receive()["code"], 1000)
            self.assertEqual(client.delete(url).json(), {"deleted": 2})

    def test_review_rejects_foreign_origin_and_unsafe_paths(self):
        url = "/api/v1/dev/voice-traces"
        trace = self.traces.begin("cloud", QWEN)
        trace.audio(bytes(3200))
        trace.close("completed")
        unknown = self.root / "notes"
        unknown.mkdir()
        unsafe = self.root / ("a" * 32)
        unsafe.mkdir()
        (unsafe / "meta.json").write_text("{", encoding="utf8")
        outside = unknown / "outside"
        outside.write_bytes(bytes(256))
        (unsafe / "audio.wav").hardlink_to(outside)
        with TestClient(build()) as client:
            foreign = {"Origin": "https://elsewhere.invalid"}
            embedded = {"Sec-Fetch-Site": "cross-site"}
            for target in [url, f"{url}/{trace.id}/audio"]:
                self.assertEqual(client.get(target, headers=foreign).status_code, 403)
                self.assertEqual(client.get(target, headers=embedded).status_code, 403)
            for target in [url, f"{url}/{trace.id}"]:
                self.assertEqual(
                    client.delete(target, headers=foreign).status_code, 403
                )
            for token in (
                "",
                "x" * 32,
                "a" * 31,
                "a" * 33,
                "..%5Cabc",
                "%2E%2E%2Fnotes",
            ):
                self.assertEqual(client.get(f"{url}/{token}/audio").status_code, 404)
                self.assertEqual(client.delete(f"{url}/{token}").status_code, 404)
            for token in ("x" * 32, trace.id + "a", "../notes"):
                response = client.post(
                    "/api/v1/catalog/preview",
                    json=dict(
                        requestId="invalid",
                        category="keyboard",
                        voiceTraceId=token,
                    ),
                )
                self.assertEqual(response.status_code, 422)
            self.assertEqual(client.get(f"{url}/{unsafe.name}/audio").status_code, 404)
            rows = client.get(url, headers={"Origin": "http://testserver"}).json()[
                "items"
            ]
            self.assertEqual([row["traceId"] for row in rows], [trace.id])
            self.assertEqual(client.delete(url).status_code, 200)
            self.assertEqual(outside.read_bytes(), bytes(256))

    def test_review_works_under_symlinked_local_dir(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        link = Path(self.enterContext(tempfile.TemporaryDirectory())) / ".local"
        try:
            link.symlink_to(target, target_is_directory=True)
            root = link / "voice-traces"
        except OSError:
            # Windows 无符号链接权限时用非规范父路径（含 ..）验证规范化逻辑；Linux CI 覆盖真实符号链接。
            sub = target / "nested"
            sub.mkdir()
            root = sub / ".." / "voice-traces"
        store = TraceStore(root)
        self.assertEqual(store.root, target / "voice-traces")
        trace = store.begin("cloud", QWEN)
        self.assertIsNotNone(trace)
        trace.audio(bytes(3200))
        trace.asr(
            dict(
                type="final",
                segmentId=0,
                revision=1,
                text="500以内",
                audioSpan=[0, 100],
            )
        )
        trace.close("completed")
        self.enterContext(
            patch("backend.infrastructure.voice_trace.TraceStore", return_value=store)
        )
        with TestClient(build()) as client:
            rows = client.get("/api/v1/dev/voice-traces").json()["items"]
            self.assertEqual([r["traceId"] for r in rows], [trace.id])
            self.assertEqual(rows[0]["transcript"], "500以内")
            self.assertTrue(rows[0]["hasAudio"])

    def test_disconnect_disabled_logging(self):
        os.environ["KEYMIND_VOICE_LOG"] = "0"
        with TestClient(build()) as client:
            ws, auth = self.connect(client)
            with ws:
                ws.send_json(auth)
                self.assertIsNone(ws.receive_json()["voiceTraceId"])
                ws.send_bytes(bytes(3200))
                self.assertEqual(ws.receive_json()["type"], "partial")
                ws.close()
                self.assertTrue(self.stream.closed.wait(2))
            self.assertFalse(self.root.exists())

    def test_cloud_default(self):
        os.environ["KEYMIND_ASR_MODEL"] = ""
        with TestClient(build()) as client:
            features = client.get("/api/v1/features").json()
            self.assertEqual((features["voiceMode"], features["voiceModel"]), ("cloud", QWEN_STREAMING))

    def test_other_models(self):
        self.assertIn(QWEN_STREAMING, MODELS)
        for model in MODELS[1:]:
            connection = Mock()
            self.sdk.audio.asr.recognize.return_value = connection
            self.sdk.audio.vocabularies.list.return_value.vocabularies = []
            self.sdk.audio.vocabularies.create.return_value.vocabulary_id = "keyboard"
            connection.events.return_value = [
                dict(
                    header=dict(event="result-generated"),
                    payload=dict(output=dict(sentence=dict(text="无线", end_time=end))),
                )
                for end in (None, 100)
            ] + [dict(header=dict(event="task-finished"))]
            stream = DashScope(model, self.secret).open()
            stream.start()
            params = self.sdk.audio.asr.recognize.call_args.kwargs.get("parameters")
            self.assertEqual(params, {"max_sentence_silence": 300} if model == QWEN_STREAMING else None)
            stream.send(bytes(3200))
            stream.finish()
            self.assertEqual(list(stream.events()), [("无线", False), ("无线", True)])
            self.assertEqual(
                self.sdk.audio.vocabularies.create.call_args.kwargs["prefix"],
                PREFIXES[model],
            )
            self.assertEqual(
                self.sdk.audio.vocabularies.create.call_args.kwargs["target_model"],
                model,
            )
            self.assertEqual(
                self.sdk.audio.asr.recognize.call_args.kwargs["vocabulary_id"],
                "keyboard",
            )
            stream.close()
            connection.close.assert_called_once()
        os.environ["KEYMIND_ASR_MODEL"] = QWEN_STREAMING
        with TestClient(build()) as client:
            features = client.get("/api/v1/features").json()
            self.assertEqual(
                (features["voiceMode"], features["voiceModel"]),
                ("cloud", QWEN_STREAMING),
            )
