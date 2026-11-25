"""JSON structured logging with a correlation-id contextvar and secret redaction."""
from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="-")

_SECRET_RE = re.compile(r"(?i)([A-Z0-9_]*(?:KEY|SECRET|TOKEN)[A-Z0-9_]*\s*[=:]\s*)(\S+)")
_SK_RE = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")
_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def redact(text: str) -> str:
    text = _SECRET_RE.sub(r"\1***", text)
    return _SK_RE.sub("sk-***", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
            "correlation_id": correlation_id_var.get(),
        }
        for k, v in record.__dict__.items():
            if k in _RESERVED or k.startswith("_"):
                continue
            if "key" in k.lower() or "secret" in k.lower() or "token" in k.lower() and not k.startswith("tokens_"):
                payload[k] = "***"
            else:
                payload[k] = v
        if record.exc_info:
            payload["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_aoa", False):
            root.removeHandler(h)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._aoa = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)
