"""日志、语音留存和回放共用的脱敏规则，导入时不改变全局日志配置。"""

import logging
import os
import re

_HIDDEN = "[已隐藏]"
_CREDENTIAL = re.compile(
    r"(?i)bearer[ \t]+(?:\[已隐藏\]|[a-z0-9._~+/=-]+)|sk-[a-z0-9_.-]+"
)
_PHONE = re.compile(r"(?<!\d)(?:\+?86[ -]?)?1[3-9][0-9]{9}(?!\d)")
_EMAIL = re.compile(r"(?i)(?<![a-z0-9_+.-])[a-z0-9_+.-]+@[a-z0-9.-]+\.[a-z]{2,}")
# POSIX 路径须从词边界开始并包含目录，保留 PBT/ABS、K01/K02 等口述内容。
_HOST_PATH = re.compile(
    r"""(?<=['"])(?:[a-zA-Z]:[\\/]|\\\\|/)[^'"\r\n]*(?=['"])"""
    r"""|(?:(?<![a-zA-Z])[a-zA-Z]:[\\/]|\\\\|(?<![\w./%-])/[\w.-]+/)"""
    r"""(?:Program Files(?: \(x86\))?[\\/])?"""
    r"""[^\s，。；,;'"><]+"""
)
_STANDARD_FIELDS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", (), None)))


def redact(text: str) -> str:
    # 配置可能在进程启动后才注入。长值先替换，避免短值只遮住公共前缀。
    secrets = {
        value for key, value in os.environ.items()
        if value and key.upper().endswith(("API_KEY", "SECRET", "TOKEN"))
    }
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(secret, _HIDDEN)
    for pattern in (_CREDENTIAL, _PHONE, _EMAIL, _HOST_PATH):
        text = pattern.sub(_HIDDEN, text)
    return text


def redact_fields(value):
    if isinstance(value, dict):
        return {key: redact_fields(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_fields(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_fields(item) for item in value)
    return redact(value) if isinstance(value, str) else value


class RedactingLogFilter(logging.Filter):
    """处理格式化后的消息和异常栈，防止独立参数及异常正文绕过清洗。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if record.name == "uvicorn.access" and len(record.args or ()) == 5:
                # AccessFormatter 仍需解包五个位置参数来生成 request_line。
                record.msg = redact(record.msg)
                record.args = redact_fields(record.args)
            else:
                record.msg = redact(record.getMessage())
                record.args = ()
            if record.exc_info:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
                record.exc_info = None
            fields = vars(record).keys() - _STANDARD_FIELDS
            for field in fields | {"exc_text", "stack_info", "pathname"}:
                setattr(record, field, redact_fields(getattr(record, field)))
            return True
        except Exception:
            # 格式化失败时丢弃该条，避免 logging 的错误分支回显原始参数。
            return False


def install_global_log_redaction(
    loggers=("", "uvicorn", "httpx", "agentscope", "keymind.harness"),
) -> None:
    """在配置日志后安装。子日志传播时只经过父级 Handler，不经过父级 Filter。"""
    loggers = tuple(loggers)
    targets = {logging.getLogger(name) for name in loggers}
    if "" in loggers and logging.lastResort is not None:
        targets.add(logging.lastResort)
    # uvicorn.access 等子记录器可能独立输出且禁止向上传播。
    for logger in (logging.getLogger(), *logging.root.manager.loggerDict.copy().values()):
        if isinstance(logger, logging.Logger) and any(
            not name or logger.name == name or logger.name.startswith(name + ".") for name in loggers
        ):
            targets.update(logger.handlers)
    for target in targets:
        if not any(isinstance(f, RedactingLogFilter) for f in target.filters):
            target.addFilter(RedactingLogFilter())
