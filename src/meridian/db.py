"""SQLite connection factory, deterministic UDFs, schema init, and evergreen date-shift."""

from __future__ import annotations

import math
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

DEFAULT_ANCHOR_DATE = "2026-12-28"


def _sql_sqrt(value: Any) -> float | None:
    if value is None:
        return None
    v = float(value)
    return math.sqrt(v if v > 0.0 else 0.0)


def _sql_ceil(value: Any) -> int | None:
    if value is None:
        return None
    return math.ceil(float(value))


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    """Open SQLite with FK enforcement, DELETE journal mode, and deterministic math UDFs."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.create_function("SQRT", 1, _sql_sqrt, deterministic=True)
    conn.create_function("CEIL", 1, _sql_ceil, deterministic=True)
    return conn


def init_schema(conn: sqlite3.Connection, sql_dir: str | Path) -> None:
    """Execute schema DDL, analytical views, and saved queries SQL files."""
    base = Path(sql_dir)
    for filename in ("01_schema.sql", "02_views.sql", "03_saved_queries.sql"):
        sql_path = base / filename
        conn.executescript(sql_path.read_text(encoding="utf-8"))
    conn.commit()


def export_db_bytes(db_path: str | Path) -> bytes:
    """Emscripten-safe binary SQLite export using direct file bytes."""
    return Path(db_path).read_bytes()


def import_db_bytes(db_path: str | Path, raw: bytes) -> None:
    """Emscripten-safe binary SQLite import writing directly to file path."""
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)


def get_anchor_date(conn: sqlite3.Connection) -> str:
    """Read current simulated business date from governance_rules."""
    row = conn.execute(
        "SELECT rule_text FROM governance_rules WHERE rule_key = 'sim_business_date'"
    ).fetchone()
    if row and row[0]:
        return str(row[0])
    return DEFAULT_ANCHOR_DATE


def shift_dates_to_today(
    conn: sqlite3.Connection, target_date: date | None = None
) -> dict[str, Any]:
    """Shift all seeded date/timestamp columns so 'Data as of' stays evergreen."""
    goal = target_date or date.today()
    anchor_str = get_anchor_date(conn)
    anchor = date.fromisoformat(anchor_str)
    delta_days = (goal - anchor).days
    if delta_days == 0:
        return {"shifted": False, "delta_days": 0, "as_of_date": anchor_str}

    mod = f"{delta_days:+d} days"

    with conn:
        conn.execute(
            "UPDATE inventory_erp SET last_sync_ts = datetime(last_sync_ts, ?)",
            (mod,),
        )
        conn.execute(
            "UPDATE inventory_wms SET last_scan_ts = datetime(last_scan_ts, ?)",
            (mod,),
        )
        conn.execute(
            "UPDATE sales_orders_daily SET order_date = date(order_date, ?)",
            (mod,),
        )
        conn.execute(
            "UPDATE sku_forecasts SET as_of_date = date(as_of_date, ?)",
            (mod,),
        )
        conn.execute(
            """
            UPDATE purchase_orders
            SET created_ts = datetime(created_ts, ?),
                expected_date = date(expected_date, ?),
                approved_ts = CASE WHEN approved_ts IS NOT NULL THEN datetime(approved_ts, ?) ELSE NULL END
            """,
            (mod, mod, mod),
        )
        conn.execute(
            """
            UPDATE asn_receipts
            SET promised_date = date(promised_date, ?),
                actual_receipt_date = date(actual_receipt_date, ?)
            """,
            (mod, mod),
        )
        conn.execute(
            "UPDATE supplier_invoices SET invoice_date = date(invoice_date, ?)",
            (mod,),
        )
        conn.execute(
            "UPDATE pipeline_runs SET started_ts = datetime(started_ts, ?)",
            (mod,),
        )
        conn.execute(
            """
            UPDATE reconciliation_exceptions
            SET detected_ts = datetime(detected_ts, ?),
                resolved_ts = CASE WHEN resolved_ts IS NOT NULL THEN datetime(resolved_ts, ?) ELSE NULL END
            """,
            (mod, mod),
        )
        conn.execute(
            "UPDATE outbound_dispatches SET created_ts = datetime(created_ts, ?)",
            (mod,),
        )
        conn.execute(
            "UPDATE audit_log SET event_ts = datetime(event_ts, ?)",
            (mod,),
        )
        conn.execute(
            "UPDATE governance_rules SET updated_ts = datetime(updated_ts, ?)",
            (mod,),
        )
        conn.execute(
            """
            UPDATE governance_rules
            SET rule_text = ?
            WHERE rule_key = 'sim_business_date'
            """,
            (goal.isoformat(),),
        )

    return {"shifted": True, "delta_days": delta_days, "as_of_date": goal.isoformat()}


def get_view_sql_map(sql_dir: str | Path) -> dict[str, str]:
    """Parse exact CREATE VIEW SQL text from 02_views.sql for View SQL drawers."""
    views_file = Path(sql_dir) / "02_views.sql"
    content = views_file.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(CREATE\s+VIEW\s+(\w+)\s+AS\s+.*?;)",
        re.IGNORECASE | re.DOTALL,
    )
    result: dict[str, str] = {}
    for match in pattern.finditer(content):
        full_sql = match.group(1).strip()
        view_name = match.group(2)
        result[view_name] = full_sql
    return result
