"""E19 的三个解析入口。criteria 是相对本轮基线的补丁，None 表示清除。"""

import asyncio
import json
import math
import os
from dataclasses import dataclass, field, replace
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from .rules import extract
from .schema import CategorySchema, FieldSpec, render_schema_prompt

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


class SemanticError(Exception):
    """只传递可公开的错误分类和已知用量，不透传请求、响应或密钥。"""

    def __init__(self, reason, tokens=None):
        super().__init__(reason)
        self.tokens = tokens or usage()


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def messages(prompt, text, base, locked):
    payload = {"baseCriteria": base, "lockedFields": sorted(locked), "text": text}
    return [{"role": "system", "content": prompt}, {"role": "user", "content": compact(payload)}]


class LiveClient:
    def __init__(self, provider, base_url=None, model=None, api_key_env=None, *, transport=None):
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
        self.http = httpx.AsyncClient(
            base_url=url + "/",
            headers={"Authorization": "Bearer " + key},
            timeout=30,
            transport=transport,
            follow_redirects=False,
        )

    async def aclose(self):
        await self.http.aclose()

    async def complete(self, schema, prompt, text, base, locked):
        request = {
            "model": self.model,
            "messages": messages(prompt, text, base, locked),
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "stream": False,
        }
        if self.provider == "deepseek":
            request["thinking"] = {"type": "disabled"}
        elif self.provider == "dashscope":
            request["enable_thinking"] = False
        tokens = usage()
        try:
            response = await self.http.post("chat/completions", json=request)
            if not response.is_success:
                raise SemanticError(f"HTTP {response.status_code}")
            data = response.json()
            counts = data.get("usage") or {}
            tokens = usage(
                int(counts.get("prompt_tokens", 0)), int(counts.get("completion_tokens", 0))
            )
            return json.loads(data["choices"][0]["message"]["content"]), tokens
        except httpx.HTTPError as exc:
            raise SemanticError(type(exc).__name__) from None
        except (ValueError, AttributeError, TypeError, KeyError, IndexError) as exc:
            raise SemanticError("响应格式错误 " + type(exc).__name__, tokens) from None


class MockClient:
    """用 Schema 的示例词与单位模拟结构化输出。没有网络、用例 ID 或标准答案。"""

    def __init__(self, sleep=asyncio.sleep, delay_ms=0):
        self.sleep = sleep
        self.delay_ms = delay_ms

    async def complete(self, schema, prompt, text, base, locked):
        await self.sleep(self.delay_ms / 1000)
        patch, marks, hints, _ = extract(schema, text, simulate=True)
        body = {"criteriaPatch": patch, "highlights": marks, "ambiguities": hints}

        # 仅用 UTF-8 字节数 / 3 作相对成本代理。
        def size(data):
            return math.ceil(len(compact(data).encode()) / 3)

        return body, usage(size(messages(prompt, text, base, locked)), size(body))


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


def merge(fast, semantic):
    """同一快照内语义结果可纠正规则，推断不替换显式约束。"""
    if not fast:
        return semantic
    explicit = {m["field"] for m in semantic.highlights if m["source"] == "explicit"}
    changed = (semantic.criteria.keys() - fast.criteria.keys()) | explicit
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
    def __init__(self, schema: CategorySchema, group: str, client=None, *, now=None):
        if group not in GROUPS:
            raise ValueError("未知实验组")
        self.schema = schema
        self.group = group
        self.client = client or MockClient()
        self.now = now or (lambda: perf_counter() * 1000)
        self.prompt = render_schema_prompt(schema) if group != "rule" else ""
        self.audit = {"raw": 0, "exact": 0, "repaired": 0, "rejected": 0, "rejectedFields": 0}

    def _validate(self, text, body, locked, tokens, started):
        if not isinstance(body, dict) or not (
            isinstance(body.get("criteriaPatch"), dict)
            and isinstance(body.get("highlights"), list)
            and isinstance(body.get("ambiguities"), list)
            and all(isinstance(a, str) for a in body["ambiguities"])
        ):
            raise SemanticError("语义 JSON 结构错误", tokens)
        patch = {k: v for k, v in body["criteriaPatch"].items() if k not in locked}
        marks = []
        for mark in body["highlights"]:
            if (
                isinstance(mark, dict)
                and isinstance(mark.get("field"), str)
                and mark["field"] in locked
            ):
                continue
            self.audit["raw"] += 1
            if not isinstance(mark, dict) or not isinstance(mark.get("field"), str):
                self.audit["rejected"] += 1
                continue
            key, word, source = mark["field"], mark.get("spanText"), mark.get("source")
            if (
                key not in patch
                or key not in self.schema.fields
                or not valid_value(self.schema.fields[key], patch[key])
                or source not in ("explicit", "inferred")
                or not isinstance(word, str)
                or not word.strip()
            ):
                self.audit["rejected"] += 1
                continue
            if aligned(text, mark):
                start = mark["start"]
                self.audit["exact"] += 1
            else:
                # 模型常数错中文下标。仅在原词唯一时重定位，重复词不猜。
                start = text.find(word)
                if start < 0 or text.find(word, start + 1) >= 0:
                    self.audit["rejected"] += 1
                    continue
                self.audit["repaired"] += 1
            marks.append(
                {
                    "field": key,
                    "spanText": word,
                    "start": start,
                    "end": start + len(word),
                    "source": source,
                }
            )
        evidenced = {m["field"] for m in marks}
        self.audit["rejectedFields"] += len(patch) - len(evidenced)
        return SemanticResult(
            {k: v for k, v in patch.items() if k in evidenced},
            marks,
            body["ambiguities"],
            tokens,
            round(self.now() - started, 3),
        )

    def fast_path(self, text, locked=(), base=None):
        if self.group == "pure_llm":
            return None, True
        started = self.now()
        patch, marks, hints, residual = extract(self.schema, text)
        body = {"criteriaPatch": patch, "highlights": marks, "ambiguities": hints}
        fast = self._validate(text, body, locked, usage(), started)
        return reconcile(self.schema, fast, base or {}, locked), self.group == "hybrid" and residual

    async def semantic(self, text, base, locked, fast=None):
        started = self.now()
        body, tokens = await self.client.complete(self.schema, self.prompt, text, base, locked)
        semantic = self._validate(text, body, locked, tokens, started)
        return reconcile(self.schema, merge(fast, semantic), base, locked, semantic.criteria)

    async def parse(self, text, baseCriteria=None, lockedFields=()):
        fast, needed = self.fast_path(text, lockedFields, baseCriteria)
        if needed:
            return await self.semantic(text, baseCriteria or {}, lockedFields, fast)
        return fast
