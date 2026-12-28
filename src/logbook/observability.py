"""结构化日志、请求关联与敏感字段保护。

日志同时保留标准 ``LogRecord`` 字段和 ``logbook_fields`` 扩展字段。应用入口可
调用 :func:`configure_logging` 将日志统一输出为 JSON，测试也可以直接检查
``caplog`` 中的结构化字段。
"""

from __future__ import annotations

import contextvars
import functools
import json
import logging
import os
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, TypeVar


logger = logging.getLogger("logbook.observability")

_REQUEST_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "logbook_request_id", default=None
)

_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "password",
    "passwd",
    "secret",
    "token",
    "credential",
)
_CONTENT_KEYS = {"payload", "records", "text", "content", "body"}
_REDACTED = "[REDACTED]"

F = TypeVar("F", bound=Callable[..., Any])


def new_request_id(prefix: str = "req") -> str:
    """生成适合跨阶段关联的短请求 ID。"""

    safe_prefix = "".join(ch for ch in prefix if ch.isalnum() or ch in "-_") or "req"
    return f"{safe_prefix}-{uuid.uuid4().hex[:16]}"


def current_request_id() -> str | None:
    """返回当前异步上下文绑定的请求 ID。"""

    return _REQUEST_ID.get()


@contextmanager
def bind_request_id(request_id: str | None = None, prefix: str = "req") -> Iterator[str]:
    """在当前异步上下文中绑定请求 ID，退出时恢复上一层值。"""

    value = request_id or new_request_id(prefix)
    token = _REQUEST_ID.set(value)
    try:
        yield value
    finally:
        _REQUEST_ID.reset(token)


def request_scope(prefix: str = "req") -> Callable[[F], F]:
    """为异步工具入口自动创建并清理请求关联 ID。"""

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            with bind_request_id(prefix=prefix):
                return await fn(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


class _StageElapsed:
    def __init__(self) -> None:
        self.started = time.perf_counter()

    def ms(self) -> float:
        return round((time.perf_counter() - self.started) * 1000, 3)


def stage_timer() -> _StageElapsed:
    """创建一个单调时钟计时器，调用 ``ms()`` 读取累计毫秒数。"""

    return _StageElapsed()


def _redact_value(key: str, value: Any) -> Any:
    lowered = key.strip().lower()
    if any(part in lowered for part in _SENSITIVE_KEY_PARTS) or lowered in _CONTENT_KEYS:
        return _REDACTED
    if isinstance(value, dict):
        return {str(k): _redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_value(key, item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def structured_fields(**fields: Any) -> dict[str, Any]:
    """返回可安全写入日志的字段副本。"""

    return {key: _redact_value(key, value) for key, value in fields.items()}


def log_event(
    target: logging.Logger,
    level: int,
    event: str,
    *,
    exc_info: bool = False,
    **fields: Any,
) -> None:
    """输出一条带事件名和请求关联 ID 的结构化日志。"""

    payload = structured_fields(**fields)
    request_id = current_request_id()
    if request_id:
        payload.setdefault("request_id", request_id)
    payload["event"] = event
    target.log(level, event, extra={"logbook_fields": payload}, exc_info=exc_info)


class JsonFormatter(logging.Formatter):
    """向日志采集器输出单行 JSON，不依赖第三方日志库。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = getattr(record, "logbook_fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str, separators=(",", ":"))


def configure_logging(
    level: int | str | None = None,
    *,
    stream: Any | None = None,
    force: bool = False,
) -> None:
    """配置应用根日志。

    默认输出 JSON 到 stderr，适合 Docker 与集中日志采集。设置
    ``LOGBOOK_LOG_FORMAT=text`` 可恢复原有文本格式。
    """

    resolved_level = level or os.getenv("LOGBOOK_LOG_LEVEL", "INFO").upper()
    log_format = os.getenv("LOGBOOK_LOG_FORMAT", "json").strip().lower()
    root = logging.getLogger()
    if root.handlers and not force:
        return
    if force:
        for handler in list(root.handlers):
            root.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stderr)
    if log_format == "text":
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
    else:
        handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(resolved_level if isinstance(resolved_level, int) else getattr(logging, resolved_level, logging.INFO))
