"""Append-only audit log: one JSON line per tool call (who, what, outcome, how long)."""

from __future__ import annotations

import functools
import json
import os
import sys
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .config import get_settings

_lock = threading.Lock()
_MAX_ARG_CHARS = 2000


def _principal() -> str | None:
    """Subject of the bearer token on HTTP transports; None on stdio (local user)."""
    try:
        from mcp.server.auth.middleware.auth_context import get_access_token

        token = get_access_token()
    except Exception:  # pragma: no cover - auth context unavailable
        return None
    if token is None:
        return None
    return token.subject or token.client_id


def _clip(value: Any) -> Any:
    if isinstance(value, str) and len(value) > _MAX_ARG_CHARS:
        return value[:_MAX_ARG_CHARS] + "...[truncated]"
    return value


def write_event(event: dict[str, Any], path: str | None = None) -> None:
    path = path or get_settings().audit_log_path
    line = json.dumps(event, default=str, ensure_ascii=False)
    if path in ("-", "stderr"):
        # Container platforms (Render, Cloud Run, Fly) collect stderr into their log viewer and drains.
        # stderr, not stdout: stdout carries the protocol in the stdio transport.
        with _lock:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
        return
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with _lock, open(path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def audited(tool_name: str | None = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator for MCP tool functions. Keeps the signature intact so the tool schema is unchanged."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        name = tool_name or fn.__name__

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            event: dict[str, Any] = {
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "event_id": uuid.uuid4().hex,
                "tool": name,
                "args": {k: _clip(v) for k, v in kwargs.items()},
                "principal": _principal(),
            }
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                event.update(status="error", error=f"{type(exc).__name__}: {exc}")
                raise
            else:
                status = "ok"
                if isinstance(result, dict):
                    if result.get("denied"):
                        status = "denied"
                        event["reason"] = result.get("reason")
                    elif result.get("error"):
                        status = "error"
                        event["error"] = result.get("error")
                    if "row_count" in result:
                        event["rows"] = result["row_count"]
                    elif isinstance(result.get("results"), list):
                        event["rows"] = len(result["results"])
                event["status"] = status
                return result
            finally:
                event["duration_ms"] = round((time.perf_counter() - started) * 1000, 1)
                try:
                    write_event(event)
                except OSError:  # never let audit I/O break a tool call
                    pass

        return wrapper

    return decorator
