"""Hardened read-only SQL Workbench authorizer with timeout and row cap."""

from __future__ import annotations

import re
import sqlite3
import time
from typing import Any

ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}

ACTION_NAMES = {
    sqlite3.SQLITE_INSERT: "INSERT",
    sqlite3.SQLITE_UPDATE: "UPDATE",
    sqlite3.SQLITE_DELETE: "DELETE",
    sqlite3.SQLITE_DROP_TABLE: "DROP TABLE",
    sqlite3.SQLITE_DROP_VIEW: "DROP VIEW",
    sqlite3.SQLITE_DROP_INDEX: "DROP INDEX",
    sqlite3.SQLITE_CREATE_TABLE: "CREATE TABLE",
    sqlite3.SQLITE_CREATE_VIEW: "CREATE VIEW",
    sqlite3.SQLITE_CREATE_INDEX: "CREATE INDEX",
    sqlite3.SQLITE_ALTER_TABLE: "ALTER TABLE",
    sqlite3.SQLITE_ATTACH: "ATTACH",
    sqlite3.SQLITE_DETACH: "DETACH",
    sqlite3.SQLITE_PRAGMA: "PRAGMA",
    sqlite3.SQLITE_REINDEX: "REINDEX",
    sqlite3.SQLITE_TRANSACTION: "TRANSACTION",
}

# Mask SQL comments and quoted string literals before checking for stacked statements.
_LITERAL_OR_COMMENT_RE = re.compile(
    r"--[^\n]*|/\*[\s\S]*?\*/|'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\""
)


class SandboxError(Exception):
    """Structured sandbox rejection carrying API contract error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _strip_leading_comments(sql: str) -> str:
    text = sql.strip()
    while text:
        if text.startswith("--"):
            nl = text.find("\n")
            text = "" if nl == -1 else text[nl + 1 :].strip()
        elif text.startswith("/*"):
            end = text.find("*/")
            if end == -1:
                break
            text = text[end + 2 :].strip()
        else:
            break
    return text


def _has_stacked_statement(sql: str) -> bool:
    """Return True if SQL contains a semicolon outside comments/literals before the end."""
    masked = _LITERAL_OR_COMMENT_RE.sub(" ", sql).strip()
    if masked.endswith(";"):
        masked = masked[:-1].strip()
    return ";" in masked


def run_readonly_sql(
    conn: sqlite3.Connection,
    sql: str,
    max_rows: int = 500,
    timeout_ms: int = 2000,
) -> dict[str, Any]:
    """Execute a single read-only SQL query safely against SQLite."""
    cleaned = _strip_leading_comments(sql)
    if not cleaned:
        raise SandboxError("VALIDATION_ERROR", "SQL query cannot be empty.")

    if _has_stacked_statement(cleaned):
        raise SandboxError(
            "SQL_FORBIDDEN",
            "Only a single SELECT/WITH statement is permitted in the read-only SQL Workbench.",
        )

    body = cleaned.rstrip()
    if body.endswith(";"):
        body = body[:-1].strip()

    cap = max(1, min(int(max_rows), 500))
    denied_reasons: list[str] = []

    def authorizer(action_code: int, arg1: Any, arg2: Any, dbname: Any, source: Any) -> int:
        if action_code in ALLOWED_ACTIONS:
            return sqlite3.SQLITE_OK
        label = ACTION_NAMES.get(action_code, f"ACTION_{action_code}")
        if not denied_reasons:
            denied_reasons.append(label)
        return sqlite3.SQLITE_DENY

    start = time.perf_counter()
    deadline = start + (timeout_ms / 1000.0)
    timed_out = False

    def progress() -> int:
        nonlocal timed_out
        if time.perf_counter() > deadline:
            timed_out = True
            return 1
        return 0

    conn.set_authorizer(authorizer)
    conn.set_progress_handler(progress, 10000)
    try:
        cursor = conn.execute(body)
        columns = [desc[0] for desc in (cursor.description or [])]
        fetched = cursor.fetchmany(cap + 1)
        truncated = len(fetched) > cap
        rows = [list(r) for r in fetched[:cap]]
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "max_rows": cap,
            "elapsed_ms": elapsed_ms,
        }
    except sqlite3.DatabaseError as exc:
        if denied_reasons or "not authorized" in str(exc).lower():
            reason = denied_reasons[0] if denied_reasons else "RESTRICTED_OPERATION"
            raise SandboxError(
                "SQL_FORBIDDEN",
                f"Read-only SQL Workbench blocked statement action: {reason}. Only SELECT/WITH queries are allowed.",
            ) from exc
        if timed_out or "interrupted" in str(exc).lower():
            raise SandboxError(
                "SQL_TIMEOUT",
                f"Query exceeded the {timeout_ms} ms sandbox timeout limit.",
            ) from exc
        raise SandboxError("SQL_ERROR", f"SQLite error: {exc}") from exc
    finally:
        conn.set_progress_handler(None, 0)
        conn.set_authorizer(None)
