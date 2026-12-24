import json
import os
import queue
import secrets
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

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
        self.secret = secrets.token_urlsafe()
        self.enterContext(
            patch.dict(
                os.environ,
                KEYMIND_ASR_PROVIDER="dashscope",
                KEYMIND_ASR_MODEL=QWEN,
                DASHSCOPE_API_KEY=self.secret,
                KEYMIND_VOICE="1",
                KEYMIND_VOICE_LOG="1",
                KEYMIND_MODEL="",
                KEYMIND_EMBEDDING_URL="",
                KEYMIND_EMBEDDING_MODEL="text-embedding-v4",
            )
        )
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

    def connect(self, client, mode):
        features = client.get("/api/v1/features").json()
        self.assertEqual(
            (features["voiceMode"], features["voiceModel"]), ("cloud", QWEN)
        )
        auth = client.post(
            "/api/v1/voice/ticket", json=dict(mode=mode, requestId="test")
        ).json()
        ws = client.websocket_connect("/api/v1/voice/stream")
        return ws, auth

    def test_trace(self):
        with TestClient(build()) as client:
            ws, auth = self.connect(client, "normal")
            with ws:
                ws.send_json(auth)
                token = ws.receive_json()["voiceTraceId"]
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
            for mode in ("normal", "temporary"):
                response = client.post(
                    "/api/v1/catalog/preview",
                    json=dict(
                        requestId=self.secret,
                        voiceTraceId=token,
                        mode=mode,
                        category="keyboard",
                        transcript="静音轴",
                    ),
                )
                self.assertEqual(response.status_code, 200)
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
            self.traces.active[token].asr({**event, "text": self.secret})
            self.assertEqual(records("asr_events")[-1]["text"], "[已隐藏]")

    def test_cancel_temporary(self):
        with TestClient(build()) as client:
            ws, auth = self.connect(client, "temporary")
            with ws:
                ws.send_json(auth)
                self.assertIsNone(ws.receive_json()["voiceTraceId"])
                ws.send_bytes(bytes(3200))
                self.assertEqual(ws.receive_json()["type"], "partial")
                ws.send_text("cancel")
                self.assertEqual(ws.receive()["code"], 1000)
            self.assertTrue(self.stream.closed.is_set())
            self.assertFalse(self.root.exists())

    def test_disconnect_disabled_logging(self):
        os.environ["KEYMIND_VOICE_LOG"] = "0"
        with TestClient(build()) as client:
            ws, auth = self.connect(client, "normal")
            with ws:
                ws.send_json(auth)
                ws.receive_json()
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
