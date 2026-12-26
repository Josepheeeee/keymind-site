import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import wave
from datetime import datetime, timezone

from .store import LOCAL

TRACE_ID = r"^[0-9a-fA-F]{32}$"
# POSIX 路径须从词边界开始并包含目录，保留 PBT/ABS、K01/K02 等口述内容。
_HOST_PATH = re.compile(
    r"(?:[a-zA-Z]:[\\/]|\\\\)[^\s，。；]+"
    r"|(?<![\w./%-])/[\w.-]+/[^\s，。；]+"
)


def redact(text):
    for key, value in os.environ.items():
        if key.endswith("API_KEY") and value:
            text = text.replace(value, "[已隐藏]")
    text = re.sub(r"(?i)sk-[a-z0-9_.-]+", "[已隐藏]", text)
    return _HOST_PATH.sub("[已隐藏]", text)


def _redact_fields(value):
    if isinstance(value, dict):
        return {key: _redact_fields(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_fields(item) for item in value]
    return redact(value) if isinstance(value, str) else value


def criteria_summary(c):
    parts = []
    for key, sign in [("minFen", "≥"), ("maxFen", "≤")]:
        if c.get(key) is not None:
            amount = f"{c[key] / 100:.2f}".rstrip("0").rstrip(".")
            parts.append(f"{sign} {amount} 元")
    if c.get("wireless"):
        parts.append("必须无线" if c["wireless"] == "must" else "仅有线")
    for key, label in [("numpad", "数字区"), ("quiet", "静音轴")]:
        if c.get(key) is not None:
            parts.append(label if c[key] else "无" + label)
    if c.get("requiredQty", 1) != 1:
        parts.append(f"{c['requiredQty']} 颗")
    for value in [c.get("layout"), c.get("material"), *c.get("colors", [])]:
        if value:
            parts.append(value)
    if c.get("equalPriorityGroups"):
        parts.append("安静与便宜并列")
    elif c.get("preference"):
        labels = {"quiet": "安静优先", "price": "低价优先", "price_desc": "高价优先"}
        parts.append(labels.get(c["preference"], "低价优先"))
    return redact(" · ".join(parts))


class TraceStore:
    def __init__(self, root=LOCAL / "voice-traces"):
        # 部署环境允许 .local 软链指向持久化数据目录；先规范根路径，子目录仍禁止重定向。
        self.root = root.resolve()
        self.active = {}
        self.lock = threading.Lock()

    def begin(self, provider, model):
        with self.lock:
            now = time.monotonic()
            self.active = {key: t for key, t in self.active.items() if t.expires > now}
            try:
                if self.root.resolve() != self.root:
                    raise ValueError("语音记录目录不可重定向")
                trace = Trace(self.root, self.lock, provider, model)
            except (OSError, ValueError, RuntimeError):
                logging.warning("语音记录目录不可用")
                return None
            self.active[trace.id] = trace
            return trace

    def lookup(self, request):
        with self.lock:
            trace = self.active.get(request.voiceTraceId)
            if trace and trace.expires > time.monotonic():
                return trace


class Trace:
    def __init__(self, root, lock, provider, model):
        self.id = secrets.token_hex(16)
        self.lock = lock
        self.expires = time.monotonic() + 900
        self.segments = {}
        self.revision = -1
        self.meta = dict(
            traceId=self.id,
            createdAt=datetime.now(timezone.utc).isoformat(),
            status="recording",
            durationMs=0,
            provider=redact(provider),
            model=redact(model),
            finalTranscript="",
            criteriaSummary="",
        )
        self.path = root / self.id
        self.path.mkdir(parents=True, mode=0o700)
        for name in ["asr_events", "turn_trace"]:
            (self.path / (name + ".jsonl")).touch()
        self.wav = wave.open(str(self.path / "audio.wav"), "wb")
        self.wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        self._save()

    def _save(self):
        # 仅同目录原子替换，避免读到截断的 JSON。删除后迟到的回调不得重建目录。
        try:
            if not self.path.is_dir() or self.path.resolve() != self.path:
                return
            with tempfile.NamedTemporaryFile(
                dir=self.path, mode="w", encoding="utf8", delete_on_close=False
            ) as file:
                json.dump(self.meta, file, ensure_ascii=False)
                file.close()
                os.replace(file.name, self.path / "meta.json")
        except OSError:
            logging.warning("语音元信息写入失败")

    def audio(self, pcm):
        try:
            self.wav.writeframesraw(pcm)
            self.meta["durationMs"] = self.wav.getnframes() // 16
        except OSError:
            logging.warning("录音写入失败")

    def close(self, status):
        with self.lock:
            try:
                self.wav.close()
            except OSError:
                logging.warning("录音关闭失败")
                status = "error"
            self.meta["status"] = status
            self._save()

    def _append(self, name, **fields):
        fields["timestamp"] = datetime.now(timezone.utc).isoformat()
        path = self.path / (name + ".jsonl")
        try:
            if (
                not path.is_file()
                or path.resolve() != path
                or path.stat().st_nlink != 1
            ):
                return
            with path.open("a", encoding="utf8") as file:
                file.write(
                    json.dumps(_redact_fields(fields), ensure_ascii=False) + "\n"
                )
        except OSError:
            logging.warning("语音事件写入失败")

    def asr(self, event):
        with self.lock:
            text = redact(event["text"])
            self.segments[event["segmentId"]] = text
            self.meta["finalTranscript"] = "，".join(
                filter(None, self.segments.values())
            )
            self._save()
            self._append(
                "asr_events",
                text=text,
                **{k: event[k] for k in ("type", "segmentId", "revision", "audioSpan")},
            )

    def _update_summary(self, revision, criteria):
        if criteria is not None and revision >= self.revision:
            self.revision = revision
            self.meta["criteriaSummary"] = criteria_summary(criteria)
            self._save()

    def preview(self, request, result):
        with self.lock:
            if not result["hint"]:
                self._update_summary(request.criteriaRevision, result["criteria"])
            self._append(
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
        with self.lock:
            if not g.cancelled and status != "error":
                for event in reversed(run.events):
                    if event.get("name") == "ui.patch":
                        self._update_summary(g.criteria, event["value"].get("criteria"))
                        break
            self._append(
                "turn_trace",
                type="agent",
                status="cancelled" if g.cancelled else status,
                criteriaRevision=g.criteria,
                viewActionRevision=g.view,
                steps=[
                    e["stepName"] for e in run.events if e["type"] == "STEP_FINISHED"
                ],
                harness=dict(
                    calls=dict(g.calls),
                    failed=sorted(g.failed),
                    verified_version_ids=sorted(g.verified_version_ids),
                    verified_evidence_refs=sorted(g.verified_evidence_refs),
                ),
            )
