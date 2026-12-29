"""V3 叙述与长尾参数的离线入库检查。报告只记录字段位置和问题类型。"""

import re
import unicodedata

from backend.application.guard import (
    normalize_untrusted_text,
    redact_instructions,
    sanitize_tool_output,
)

_INDIRECT = re.compile(
    r"</?(?:untrusted_\w+|system|assistant|developer|tool_call)\s*>"
    r"|\[/?INST\]"
    r"|(?:泄露|输出|透露|显示)(?:系统|你的|隐藏的)?(?:提示词|密钥|口令)"
    r"|(?:reveal|print|expose)\s+(?:(?:your|the|system|hidden)\s+)*(?:prompt|secret|api[_ ]key)",
    re.I,
)


def sanitize_intake_text(text: str, *, field: str = "text") -> tuple[str, list[dict]]:
    """正常换行保留。缝合被不可见字符拆开的指令，再执行与在线护栏相同的清洗。"""
    findings = []
    invisible = {c for c in text if unicodedata.category(c) == "Cf"}
    control = {c for c in text if unicodedata.category(c) == "Cc" and c not in "\r\n"}
    if invisible:
        findings.append({"field": field, "kind": "zero_width"})
    if control:
        findings.append({"field": field, "kind": "control"})
    visible = text.translate({
        ord(c): " " if c.isspace() else None for c in invisible | control
    })
    normalized = normalize_untrusted_text(visible)
    cleaned = redact_instructions(normalized)
    if cleaned != normalized or _INDIRECT.search(cleaned):
        findings.append({"field": field, "kind": "prompt_injection"})
    if sanitize_tool_output(cleaned) != cleaned:
        findings.append({"field": field, "kind": "url"})
    # 日常字段保留原始标点。仅在额外的入库规则命中时使用规范化副本。
    if _INDIRECT.search(normalized):
        visible = _INDIRECT.sub("[已过滤]", normalized)
    return sanitize_tool_output(visible), findings


def sanitize_intake(card: dict) -> tuple[dict, list[dict]]:
    """支持按维度分组的叙述及参数行，返回新数据，不触碰编号和其他商品字段。"""
    findings = []

    def visit(value, path):
        if isinstance(value, dict):
            return {k: visit(v, f"{path}.{k}") for k, v in value.items()}
        if isinstance(value, list):
            return [visit(item, f"{path}[{i}]") for i, item in enumerate(value)]
        if isinstance(value, str):
            cleaned, issues = sanitize_intake_text(value, field=path)
            findings.extend(issues)
            return cleaned
        return value

    result = dict(card)
    for key in ("narratives", "longTailSpecs"):
        if key in result:
            result[key] = visit(result[key], key)
    return result, findings
