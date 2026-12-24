import json
import logging
import os
import re
import secrets
import threading
import time
import wave
from datetime import datetime, timezone

from .store import LOCAL


class TraceStore:
    def __init__(self, root=LOCAL / "voice-traces"):
        self.root = root
        self.active = {}

    def begin(self, mode):
        if mode != "normal":
            return None
        now = time.monotonic()
        self.active = {key: t for key, t in self.active.items() if t.expires > now}
        try:
            trace = Trace(self.root)
        except OSError:
            logging.warning("语音记录目录不可用")
            return None
        self.active[trace.id] = trace
        return trace

    def lookup(self, request):
        if request.mode == "normal":
            trace = self.active.get(request.voiceTraceId)
            if trace and trace.expires > time.monotonic():
                return trace


class Trace:
    def __init__(self, root):
        self.id = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.expires = time.monotonic() + 900
        self.path = root / self.id
        self.path.mkdir(parents=True, mode=0o700)
        for name in ["asr_events", "turn_trace"]:
            (self.path / (name + ".jsonl")).touch()
        self.wav = wave.open(str(self.path / "audio.wav"), "wb")
        self.wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))

    def audio(self, pcm):
        try:
            self.wav.writeframesraw(pcm)
        except OSError:
            logging.warning("录音写入失败")

    def close(self):
        try:
            self.wav.close()
        except OSError:
            logging.warning("录音关闭失败")

    def append(self, name, **fields):
        fields["timestamp"] = datetime.now(timezone.utc).isoformat()
        line = json.dumps(fields, ensure_ascii=False)
        for key, value in os.environ.items():
            if key.endswith("API_KEY") and value:
                line = line.replace(
                    json.dumps(value, ensure_ascii=False)[1:-1], "[已隐藏]"
                )
        line = re.sub(r"(?i)sk-[a-z0-9_.-]+", "[已隐藏]", line)
        try:
            with (
                self.lock,
                (self.path / (name + ".jsonl")).open("a", encoding="utf8") as file,
            ):
                file.write(line + "\n")
        except OSError:
            logging.warning("语音事件写入失败")

    def asr(self, event):
        self.append(
            "asr_events",
            **{
                k: event[k]
                for k in ("type", "segmentId", "revision", "text", "audioSpan")
            },
        )

    def preview(self, request, result):
        self.append(
            "turn_trace",
            type="preview",
            criteriaRevision=request.criteriaRevision,
            viewActionRevision=request.viewActionRevision,
            hasHint=bool(result["hint"]),
            versions=[item["versionId"] for item in result["items"]],
        )

    def completed(self, run):
        g = run.guard
        status = (
            "error" if any(e["type"] == "RUN_ERROR" for e in run.events) else run.status
        )
        self.append(
            "turn_trace",
            type="agent",
            status="cancelled" if g.cancelled else status,
            criteriaRevision=g.criteria,
            viewActionRevision=g.view,
            steps=[e["stepName"] for e in run.events if e["type"] == "STEP_FINISHED"],
            harness=dict(
                calls=dict(g.calls),
                failed=sorted(g.failed),
                verified_version_ids=sorted(g.verified_version_ids),
                verified_evidence_refs=sorted(g.verified_evidence_refs),
            ),
        )
