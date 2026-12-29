"""Governance rules CRUD and Maker-Checker Separation of Duties (SoD) enforcement."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from meridian.db import get_anchor_date
from meridian.sql_sandbox import SandboxError

VALID_ROLES = ("Ops Coordinator", "Procurement Approver", "Systems Admin")


def validate_role(actor_role: str | None) -> str:
    role = (actor_role or "Ops Coordinator").strip()
    if role not in VALID_ROLES:
        raise SandboxError("VALIDATION_ERROR", f"Unknown role '{role}'. Expected one of {VALID_ROLES}.")
    return role


def get_rule_value(conn: sqlite3.Connection, rule_key: str, default: float = 0.0) -> float:
    row = conn.execute(
        "SELECT rule_value FROM governance_rules WHERE rule_key = ?",
        (rule_key,),
    ).fetchone()
    return float(row[0]) if row is not None else default


def list_rules(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT rule_key, label, rule_value, rule_text, unit, min_val, max_val,
               description, updated_by_role, updated_ts
        FROM governance_rules
        WHERE rule_key != 'sim_business_date'
        ORDER BY rule_key ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def log_audit(
    conn: sqlite3.Connection,
    actor_role: str,
    action_type: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any],
    run_id: str | None = None,
    event_ts: str | None = None,
) -> None:
    ts = event_ts or f"{get_anchor_date(conn)} 12:00:00"
    conn.execute(
        """
        INSERT INTO audit_log (event_ts, actor_role, action_type, entity_type, entity_id, details_json, run_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (ts, actor_role, action_type, entity_type, entity_id, json.dumps(details), run_id),
    )


def update_rule(
    conn: sqlite3.Connection,
    actor_role: str,
    rule_key: str,
    rule_value: Any,
) -> dict[str, Any]:
    role = validate_role(actor_role)
    if role != "Systems Admin":
        log_audit(
            conn,
            role,
            "SOD_BLOCKED_RULE_EDIT",
            "GOVERNANCE_RULE",
            rule_key,
            {"rule": "SOD-GOV-01", "attempted_value": rule_value},
        )
        conn.commit()
        raise SandboxError(
            "SOD_GOV_01",
            f"Governance SoD (SOD-GOV-01): {role} cannot modify '{rule_key}'. Switch to Systems Admin.",
        )

    row = conn.execute(
        "SELECT rule_key, rule_value, min_val, max_val, label FROM governance_rules WHERE rule_key = ?",
        (rule_key,),
    ).fetchone()
    if row is None or rule_key == "sim_business_date":
        raise SandboxError("NOT_FOUND", f"Editable governance rule '{rule_key}' was not found.")

    try:
        new_val = float(rule_value)
    except (TypeError, ValueError) as exc:
        raise SandboxError("VALIDATION_ERROR", f"Rule value '{rule_value}' must be numeric.") from exc

    mn, mx = float(row["min_val"]), float(row["max_val"])
    if new_val < mn or new_val > mx:
        raise SandboxError(
            "VALIDATION_ERROR",
            f"Value {new_val} for '{row['label']}' must be between {mn} and {mx}.",
        )

    old_val = float(row["rule_value"])
    rule_text: str | None = None
    if rule_key == "demand_source":
        new_val = 1.0 if new_val >= 0.5 else 0.0
        rule_text = "EXPONENTIAL_SMOOTHING" if new_val == 1.0 else "ROLLING_MEAN_90D"

    ts = f"{get_anchor_date(conn)} 12:15:00"
    with conn:
        conn.execute(
            """
            UPDATE governance_rules
            SET rule_value = ?, rule_text = ?, updated_by_role = ?, updated_ts = ?
            WHERE rule_key = ?
            """,
            (new_val, rule_text, role, ts, rule_key),
        )
        log_audit(
            conn,
            role,
            "RULE_UPDATED",
            "GOVERNANCE_RULE",
            rule_key,
            {"old_value": old_val, "new_value": new_val},
            event_ts=ts,
        )

    return dict(
        conn.execute("SELECT * FROM governance_rules WHERE rule_key = ?", (rule_key,)).fetchone()
    )


def check_po_approval_sod(
    conn: sqlite3.Connection,
    actor_role: str,
    po_row: sqlite3.Row,
) -> None:
    """Enforce Maker-Checker (SOD-MC-01) and approval authority (SOD-PO-01)."""
    role = validate_role(actor_role)
    po_id = str(po_row["po_id"])
    created_by = str(po_row["created_by_role"])
    amount = float(po_row["total_excl_vat_eur"])
    cap = get_rule_value(conn, "po_auto_approve_eur", 2500.0)

    if str(po_row["status"]) != "PENDING_APPROVAL":
        raise SandboxError(
            "VALIDATION_ERROR",
            f"PO {po_id} has status '{po_row['status']}' and is not awaiting approval.",
        )

    if created_by == role:
        log_audit(
            conn,
            role,
            "SOD_BLOCKED_SELF_APPROVAL",
            "PURCHASE_ORDER",
            po_id,
            {"rule": "SOD-MC-01", "created_by_role": created_by, "amount_eur": amount},
        )
        conn.commit()
        raise SandboxError(
            "SOD_MC_01",
            f"Maker-Checker SoD (SOD-MC-01): {role} created {po_id} and cannot self-approve it. Switch to a different authorized role.",
        )

    # POs >= cap require Procurement Approver (or Systems Admin countersigning a Procurement Approver draft).
    authorized = role == "Procurement Approver" or (
        role == "Systems Admin" and created_by == "Procurement Approver"
    )
    if amount >= cap and not authorized:
        log_audit(
            conn,
            role,
            "SOD_BLOCKED_PO_APPROVAL",
            "PURCHASE_ORDER",
            po_id,
            {"rule": "SOD-PO-01", "amount_eur": amount, "cap_eur": cap},
        )
        conn.commit()
        raise SandboxError(
            "SOD_PO_01",
            f"Approval Authority SoD (SOD-PO-01): {role} cannot approve {po_id} (€{amount:,.2f} >= €{cap:,.0f} cap). Switch to Procurement Approver.",
        )
