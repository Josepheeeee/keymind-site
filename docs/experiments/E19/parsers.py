"""E19 的三个解析入口。criteria 是相对本轮基线的补丁，None 表示清除。"""

import asyncio
import json
import math
import os
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from backend.domain.semantic_evidence import (
    allows_update,
    approximate,
    numeric_hint,
    resolved_hint,
    shared_hints,
)

from .rules import extract
from .schema import (
    MONEY_FIELDS,
    CategorySchema,
    FieldSpec,
    render_fields,
    render_schema_prompt,
)
from .schema_retriever import SchemaRetriever

GROUPS = ("rule", "hybrid", "pure_llm")
PROVIDERS = {
    "deepseek": ("https://api.deepseek.com", "deepseek-flash", "DEEPSEEK_API_KEY"),
    "dashscope": (
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen-flash",
        "DASHSCOPE_API_KEY",
    ),
    "custom": ("", "", "OPENAI_API_KEY"),
}


def usage(prompt=0, completion=0):
    return {
        "promptTokens": prompt,
        "completionTokens": completion,
        "totalTokens": prompt + completion,
    }


@dataclass
class SemanticResult:
    criteria: dict = field(default_factory=dict)
    highlights: list[dict] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)
    tokens: dict = field(default_factory=usage)
    latencyMs: float = 0


@dataclass
class SemanticUpdate:
    """单行增量或结算。解析器交给调度器的是截至该行的累计快照。"""

    result: SemanticResult
    field: str | None = None
    done: bool = False
    estimate: tuple[str, int] | None = None


class SemanticError(Exception):
    """只传递错误分类和已知用量，不透传请求、响应或密钥。"""

    def __init__(self, reason, tokens=None, *, timeout=False):
        super().__init__(reason)
        self.tokens = tokens or usage()
        self.timeout = timeout


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


_INTERNAL = {wire: name for name, wire in MONEY_FIELDS.items()}


def to_wire(key, value):
    if key in MONEY_FIELDS:
        return MONEY_FIELDS[key], None if value is None else value / 100
    return key, value


def from_wire(key, value):
    if key in MONEY_FIELDS:
        raise ValueError("禁止使用内部金额字段")
    if key in _INTERNAL:
        if value is not None:
            if type(value) not in (int, float) or not 0 <= value < math.inf:
                raise ValueError("金额必须是非负有限数")
            value = round(value * 100)
        key = _INTERNAL[key]
    return key, value


def messages(selection, text, base, locked):
    payload = {
        "fields": render_fields(selection.dynamic),
        "baseCriteria": dict(to_wire(k, v) for k, v in base.items()),
        "lockedFields": sorted(MONEY_FIELDS.get(k, k) for k in locked),
        "text": text,
    }
    if shared := shared_hints(text, selection.schema.fields):
        payload["sharedHints"] = shared
    return [
        {"role": "system", "content": render_schema_prompt(selection.core)},
        {"role": "user", "content": compact(payload)},
    ]


@dataclass
class SemanticRequest:
    schema: CategorySchema
    messages: list[dict]
    text: str
    locked: frozenset
    final: bool
    stream: bool
    audit: dict

    def decode(self, line):
        """以码点定位原词。忽略围栏标记，其他坏行独立计数，不能污染下一行。"""
        line = line.strip()
        if not line or line.startswith(("~~~", "```")):
            return None
        try:
            data = json.loads(line)
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            self.audit["malformed"] += 1
            return None
        if data.keys() == {"a"} and isinstance(data["a"], str) and data["a"].strip():
            return SemanticUpdate(SemanticResult(ambiguities=[data["a"]]))
        if data.keys() != {"f", "v", "w", "s"} or not isinstance(data["f"], str):
            self.audit["malformed"] += 1
            return None
        if _INTERNAL.get(data["f"], data["f"]) in self.locked:
            return None
        self.audit["raw"] += 1
        word = data["w"]
        try:
            key, value = from_wire(data["f"], data["v"])
            if (
                key not in self.schema.fields
                or not valid_value(self.schema.fields[key], value)
                or data["s"] not in ("e", "i")
                or not isinstance(word, str)
                or not word.strip()
            ):
                raise ValueError
            start = self.text.rindex(word)
        except (ValueError, OverflowError):
            self.audit["rejected"] += 1
            self.audit["rejectedFields"] += 1
            return None
        spec = self.schema.fields[key]
        end = start + len(word)
        if (
            spec.kind in ("int", "number") and value is not None
            and approximate(self.text, start, end)
        ):
            self.audit["rejected"] += 1
            self.audit["rejectedFields"] += 1
            dimension = spec.dimension or spec.label
            return SemanticUpdate(
                SemanticResult(ambiguities=[numeric_hint(dimension)]), estimate=(dimension, end)
            )
        self.audit["exact" if self.text.find(word) == start else "repaired"] += 1
        mark = {
            "field": key,
            "spanText": word,
            "start": start,
            "end": end,
            "source": "explicit" if data["s"] == "e" else "inferred",
        }
        return SemanticUpdate(SemanticResult({key: value}, [mark]), field=key)

    def combine(self, current, update):
        """先检查原词顺序，再消解同一数值维度的追问（包括迟到的模型追问）。"""
        result = merge(current, update.result)
        if result is current or not result.ambiguities:
            return result
        explicit = []
        for mark in result.highlights:
            spec = self.schema.fields.get(mark["field"])
            if spec and spec.kind in ("int", "number") and mark["source"] == "explicit":
                explicit.append((spec.dimension or spec.label, mark["start"]))
        if update.estimate:
            dimension, end = update.estimate
            if any(dim == dimension and start >= end for dim, start in explicit):
                return current
            return result
        result.ambiguities = [
            question for question in result.ambiguities
            if not any(resolved_hint(question, dim, self.text, start) for dim, start in explicit)
        ]
        return result


def read_usage(data, previous):
    counts = data.get("usage")
    if not isinstance(counts, dict):
        return previous
    return usage(int(counts.get("prompt_tokens", 0)), int(counts.get("completion_tokens", 0)))


class LiveClient:
    def __init__(
        self,
        provider,
        base_url=None,
        model=None,
        api_key_env=None,
        *,
        transport=None,
        provisional_timeout=2.5,
        final_timeout=5.0,
    ):
        url, default_model, env = PROVIDERS[provider]
        env = api_key_env or env
        key = os.environ.get(env, "").strip()
        if not key:
            raise ValueError(f"缺少环境变量 {env}，未发出请求")
        self.model = model or default_model
        url = (base_url or url).rstrip("/")
        if not url or not self.model:
            raise ValueError("custom 需要 --base-url 和 --model")
        parsed = urlsplit(url)
        local = parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if (
            (parsed.scheme != "https" and not local)
            or not parsed.hostname
            or (parsed.username is not None or parsed.query or parsed.fragment)
        ):
            raise ValueError("请使用不含凭证、查询串和片段的 HTTPS 地址，回环测试可用 HTTP")
        self.provider = provider
        self.provisional_timeout = provisional_timeout
        self.final_timeout = final_timeout
        self.http = httpx.AsyncClient(
            base_url=url + "/",
            headers={"Authorization": "Bearer " + key},
            timeout=httpx.Timeout(final_timeout, connect=3.0),
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self):
        await self.http.aclose()

    async def stream_complete(self, request: SemanticRequest):
        body = {
            "model": self.model,
            "messages": request.messages,
            "temperature": 0,
            "stream": request.stream,
        }
        if request.stream:
            body["stream_options"] = {"include_usage": True}
        if self.provider == "deepseek":
            body["thinking"] = {"type": "disabled"}
        elif self.provider == "dashscope":
            body["enable_thinking"] = False

        limit = self.final_timeout if request.final else self.provisional_timeout
        tokens = usage()
        buffer = ""
        before = request.audit["malformed"]
        accepted = 0
        try:
            # httpx 的 read 是每次读取的超时。外层同时限制整个响应，包括持续小包的情况。
            async with asyncio.timeout(limit):
                async with self.http.stream(
                    "POST",
                    "chat/completions",
                    json=body,
                    timeout=httpx.Timeout(limit, connect=3.0),
                ) as response:
                    if not response.is_success:
                        raise SemanticError(f"HTTP {response.status_code}")
                    if request.stream:
                        # httpx 先增量解码 UTF-8 和 SSE 物理行，再拼接模型内容的逻辑行。
                        async for event in response.aiter_lines():
                            if not event.startswith("data:"):
                                continue
                            chunk = event[5:].strip()
                            if chunk == "[DONE]":
                                break
                            if not chunk:
                                continue
                            try:
                                data = json.loads(chunk)
                            except ValueError:
                                request.audit["malformed"] += 1
                                continue
                            if "error" in data:
                                raise SemanticError("上游流错误", tokens)
                            tokens = read_usage(data, tokens)
                            if not data.get("choices"):
                                continue
                            choice = data["choices"][0]
                            buffer += (choice.get("delta") or {}).get("content") or ""
                            if choice.get("finish_reason") == "stop" and buffer:
                                buffer += "\n"
                            while "\n" in buffer:
                                line, buffer = buffer.split("\n", 1)
                                if update := request.decode(line):
                                    accepted += 1
                                    yield update
                    else:
                        await response.aread()
                        data = response.json()
                        tokens = read_usage(data, tokens)
                        buffer = data["choices"][0]["message"]["content"] or ""
                    # 非流式及最后一行未带换行的情况。
                    for line in buffer.splitlines():
                        if update := request.decode(line):
                            accepted += 1
                            yield update
                    if not accepted and request.audit["malformed"] > before:
                        raise SemanticError("无有效 NDJSON 行", tokens)
        except (TimeoutError, httpx.TimeoutException):
            raise SemanticError("请求超时", tokens, timeout=True) from None
        except httpx.HTTPError as exc:
            raise SemanticError(type(exc).__name__, tokens) from None
        except (ValueError, AttributeError, TypeError, KeyError, IndexError, OverflowError):
            raise SemanticError("响应格式错误", tokens) from None
        yield SemanticUpdate(SemanticResult(tokens=tokens), done=True)


class MockClient:
    """仅用本次送模字段生成 NDJSON。与 HTTP 客户端共用行校验、单位换算和定位。"""

    def __init__(self, sleep=asyncio.sleep, delay_ms=120):
        self.sleep = sleep
        self.delay_ms = delay_ms

    def lines(self, request):
        patch, marks, hints, _ = extract(request.schema, request.text, simulate=True)
        for name, value in patch.items():
            if name in request.locked:
                continue
            key, wire = to_wire(name, value)
            evidence = [m for m in marks if m["field"] == name]
            left = min(m["start"] for m in evidence)
            right = max(m["end"] for m in evidence)
            yield compact(
                {"f": key, "v": wire, "w": request.text[left:right], "s": evidence[0]["source"][0]}
            )
        for hint in hints:
            yield compact({"a": hint})

    async def stream_complete(self, request):
        lines = list(self.lines(request))
        elapsed = 0
        for i, line in enumerate(lines):
            # 两行分别在总时长的 1/3、2/3 处返回；更多行均匀分配剩余窗口。
            fraction = (1 + 2 * i / len(lines)) / 3 if request.stream else 1
            at = self.delay_ms * fraction
            if at > elapsed:
                await self.sleep((at - elapsed) / 1000)
            elapsed = at
            if update := request.decode(line):
                yield update
        if self.delay_ms > elapsed:
            await self.sleep((self.delay_ms - elapsed) / 1000)
        tokens = usage(
            math.ceil(len(compact(request.messages).encode()) / 3),
            math.ceil(len("\n".join(lines).encode()) / 3),
        )
        yield SemanticUpdate(SemanticResult(tokens=tokens), done=True)


def valid_value(spec: FieldSpec, value):
    if value is None:
        return True

    def choice(item):
        return (
            isinstance(item, str)
            and bool(item.strip())
            and (not spec.choices or item in spec.choices)
        )

    def items(seq):
        return isinstance(seq, list) and all(choice(item) for item in seq)

    match spec.kind:
        case "bool":
            return type(value) is bool
        case "int":
            return type(value) is int and value >= 0
        case "number":
            return type(value) in (int, float) and 0 <= value < math.inf
        case "str":
            return choice(value)
        case "list":
            return items(value)
        case "groups":
            return isinstance(value, list) and all(items(group) for group in value)
        case _:
            return False


def aligned(text, mark):
    if not isinstance(mark, dict):
        return False
    start, end = mark.get("start"), mark.get("end")
    return (
        type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and text[start:end] == mark.get("spanText")
    )


def merge(fast, semantic, *, same_revision=True):
    """同版内按显式原词顺序合并。不同版的坐标不能比较。"""
    if not fast:
        return semantic
    changed = set(semantic.criteria)
    for mark in fast.highlights:
        key = mark["field"]
        if key not in changed or mark["source"] != "explicit":
            continue
        previous = (mark["start"], mark["end"])
        cleared = fast.criteria[key] is None
        if not any(
            m["field"] == key
            and m["source"] == "explicit"
            and (not same_revision or allows_update(previous, cleared, m["start"], m["end"]))
            for m in semantic.highlights
        ):
            changed.remove(key)
    if not changed and semantic.criteria and not semantic.ambiguities:
        return fast
    return SemanticResult(
        fast.criteria | {k: semantic.criteria[k] for k in changed},
        [m for m in fast.highlights if m["field"] not in changed]
        + [m for m in semantic.highlights if m["field"] in changed],
        list(dict.fromkeys(fast.ambiguities + semantic.ambiguities)),
        semantic.tokens,
        semantic.latencyMs + fast.latencyMs,
    )


def reconcile(schema, result, base, locked, corrected=()):
    """正反字段可能分别来自基线、规则和模型。锁定优先，其次显式纠正、显式词和推断。"""
    patch, marks, hints = (
        result.criteria.copy(),
        result.highlights.copy(),
        result.ambiguities.copy(),
    )

    def priority(key):
        evidence = [m for m in marks if m["field"] == key]
        return (
            key in locked,
            any(m["source"] == "explicit" for m in evidence),
            key in corrected,
            max((m["start"] for m in evidence), default=-1),
        )

    for key, spec in schema.fields.items():
        other = spec.exclude
        if not other or (key not in patch and other not in patch):
            continue
        value, excluded = patch.get(key, base.get(key)), patch.get(other, base.get(other))
        if value is None or not excluded:
            continue
        common = set(value if isinstance(value, list) else [value]).intersection(excluded)
        if not common:
            continue
        loser, winner = sorted((key, other), key=priority)
        old = patch.get(loser, base.get(loser))
        kept = [v for v in old if v not in common] if isinstance(old, list) else []
        original = [m for m in marks if m["field"] == loser]
        marks = [m for m in marks if m["field"] != loser]
        patch.pop(loser, None)
        if winner in locked:
            hints.append(f"{schema.fields[winner].label}已锁定，已忽略与其相冲突的条件。")
        if original and kept:
            patch[loser] = kept
            # 每个枚举值各有原词时，同步去掉已撤回的词。整组共用一个锚点时保留它。
            if len(original) == len(old):
                original = [m for m, v in zip(original, old, strict=True) if v not in common]
            marks.extend(original)
            continue
        if loser in base or kept:
            # 改写基线也必须携带触发本次消解的原词。锁定项本身不能作为语音证据。
            anchor = next((m for m in marks if m["field"] == winner), None)
            if anchor:
                patch[loser] = kept or None
                marks.append({**anchor, "field": loser})
    return replace(result, criteria=patch, highlights=marks, ambiguities=hints)


class SemanticParser:
    def __init__(
        self,
        schema: CategorySchema,
        group: str,
        client=None,
        *,
        now=None,
        retriever=None,
        stream=True,
    ):
        if group not in GROUPS:
            raise ValueError("未知实验组")
        self.schema = schema
        self.group = group
        self.client = client or MockClient()
        self.now = now or (lambda: perf_counter() * 1000)
        self.retriever = retriever or SchemaRetriever({schema.name: schema})
        self.stream = stream
        self.requests = []
        self.audit = {
            "raw": 0,
            "exact": 0,
            "repaired": 0,
            "rejected": 0,
            "rejectedFields": 0,
            "malformed": 0,
        }

    def fast_path(self, text, locked=(), base=None):
        if self.group == "pure_llm":
            return None, True
        started = self.now()
        patch, marks, hints, residual = extract(self.schema, text)
        fields = self.schema.fields
        valid = []
        for m in marks:
            key = m["field"]
            if key in locked:
                continue
            self.audit["raw"] += 1
            if aligned(text, m) and key in fields and valid_value(fields[key], patch[key]):
                valid.append(m)
                self.audit["exact"] += 1
            else:
                self.audit["rejected"] += 1
        keys = {m["field"] for m in valid}
        self.audit["rejectedFields"] += len(patch.keys() - keys - set(locked))
        fast = SemanticResult(
            {k: v for k, v in patch.items() if k in keys},
            valid,
            hints,
            latencyMs=round(self.now() - started, 3),
        )
        return reconcile(self.schema, fast, base or {}, locked), self.group == "hybrid" and residual

    async def stream_semantic(self, text, base, locked, fast=None, *, final=True):
        started = self.now()
        selection = self.retriever.retrieve(self.schema.name, text, base, locked)
        prompt = messages(selection, text, base, locked)
        self.requests.append(
            {
                "retrievalMs": selection.retrievalMs,
                "fields": list(selection.schema.fields),
                "activeFieldCount": len(selection.schema.fields),
                "bypassed": selection.bypassed,
                "promptBytes": len(compact(prompt).encode()),
            }
        )
        request = SemanticRequest(
            selection.schema, prompt, text, frozenset(locked), final, self.stream, self.audit
        )
        current = fast or SemanticResult()
        corrected = {}
        async with aclosing(self.client.stream_complete(request)) as updates:
            async for update in updates:
                if update.done:
                    current = replace(current, tokens=update.result.tokens)
                else:
                    merged = request.combine(current, update)
                    if merged is current:
                        continue
                    current = merged
                    corrected.update(update.result.criteria)
                    if not self.stream:
                        continue
                snapshot = reconcile(selection.schema, current, base, locked, corrected)
                snapshot = replace(snapshot, latencyMs=round(self.now() - started, 3))
                field_name = update.field
                if update.done and not self.stream:
                    field_name = next(iter(corrected), None)
                yield SemanticUpdate(snapshot, field_name, update.done)
                if update.done:
                    return
        raise SemanticError("缺少语义结算")

    async def semantic(self, text, base, locked, fast=None):
        async for update in self.stream_semantic(text, base, locked, fast):
            result = update.result
        return result

    async def parse(self, text, baseCriteria=None, lockedFields=()):
        fast, needed = self.fast_path(text, lockedFields, baseCriteria)
        if needed:
            return await self.semantic(text, baseCriteria or {}, lockedFields, fast)
        return fast
