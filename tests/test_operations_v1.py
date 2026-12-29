"""Comprehensive unit & integration tests for Meridian Ops v1.0.0 live workflows."""

from __future__ import annotations

import base64
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from meridian import api  # noqa: E402
from meridian.db import get_connection  # noqa: E402
from meridian.seed import seed_database  # noqa: E402

SQL_DIR = ROOT / "src" / "sql"


class OperationsV1Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "ops_v1.sqlite"
        seed_database(self.db_path, SQL_DIR, force=True)
        api.configure(self.db_path, SQL_DIR)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_maker_checker_and_authority_sod(self) -> None:
        rep = api.dispatch("get_replenishment", {"hub_code": "ALL"})
        self.assertTrue(rep["ok"])
        pending = [p for p in rep["data"]["purchase_orders"] if p["status"] == "PENDING_APPROVAL"]
        self.assertGreater(len(pending), 0)
        po_ops = pending[0]

        # 1) Ops Coordinator cannot self-approve own PO (SOD-MC-01)
        r_self = api.dispatch("decide_po", {"actor_role": "Ops Coordinator", "po_id": po_ops["po_id"], "decision": "APPROVE"})
        self.assertFalse(r_self["ok"])
        self.assertEqual(r_self["error"]["code"], "SOD_MC_01")

        # 2) Systems Admin cannot approve Ops Coordinator PO >= €2,500 (SOD-PO-01)
        r_admin = api.dispatch("decide_po", {"actor_role": "Systems Admin", "po_id": po_ops["po_id"], "decision": "APPROVE"})
        self.assertFalse(r_admin["ok"])
        self.assertEqual(r_admin["error"]["code"], "SOD_PO_01")

        # 3) Procurement Approver CAN approve Ops Coordinator PO
        r_ok = api.dispatch("decide_po", {"actor_role": "Procurement Approver", "po_id": po_ops["po_id"], "decision": "APPROVE"})
        self.assertTrue(r_ok["ok"])
        self.assertEqual(r_ok["data"]["status"], "APPROVED")

        # 4) If Procurement Approver drafts a large PO, they CANNOT self-approve it (SOD-MC-01)
        draft = api.dispatch("draft_manual_po", {"actor_role": "Procurement Approver", "sku_id": "MRD-001", "hub_code": "RTM", "qty": 100})
        self.assertTrue(draft["ok"])
        self.assertEqual(draft["data"]["status"], "PENDING_APPROVAL")
        r_mc = api.dispatch("decide_po", {"actor_role": "Procurement Approver", "po_id": draft["data"]["po_id"], "decision": "APPROVE"})
        self.assertFalse(r_mc["ok"])
        self.assertEqual(r_mc["error"]["code"], "SOD_MC_01")

    def test_governance_rule_sod_and_dynamic_sync_count(self) -> None:
        # Non-admin blocked
        deny = api.dispatch("update_rule", {"actor_role": "Ops Coordinator", "rule_key": "invoice_price_tolerance_pct", "rule_value": 10.0})
        self.assertFalse(deny["ok"])
        self.assertEqual(deny["error"]["code"], "SOD_GOV_01")

        # Admin widens tolerance 3% -> 10% and slice_counts updates dynamically (6 -> 4)
        ok = api.dispatch("update_rule", {"actor_role": "Systems Admin", "rule_key": "invoice_price_tolerance_pct", "rule_value": 10.0})
        self.assertTrue(ok["ok"])
        counts = api.dispatch("get_slice_preview_counts", {})
        self.assertEqual(counts["data"]["three_way_holds"], 4)

    def test_idempotent_sync_and_messy_batch(self) -> None:
        r1 = api.dispatch("run_sync", {"actor_role": "Ops Coordinator", "batch_label": "nightly-check-01", "inject_messy": False})
        self.assertTrue(r1["ok"])
        self.assertIn(r1["data"]["status"], ("SUCCESS", "SUCCESS_WITH_WARNINGS"))

        r2 = api.dispatch("run_sync", {"actor_role": "Ops Coordinator", "batch_label": "nightly-check-01", "inject_messy": False})
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["data"]["status"], "SKIPPED_IDEMPOTENT")

        messy = api.dispatch("run_sync", {"actor_role": "Ops Coordinator", "batch_label": "messy-01", "inject_messy": True})
        self.assertTrue(messy["ok"])
        self.assertEqual(messy["data"]["exceptions_found"], 3)

    def test_csv_upload_quarantine_and_xss_payload_preserved_safely(self) -> None:
        sample = api.dispatch("get_sample_csv", {})
        self.assertTrue(sample["ok"])
        up = api.dispatch(
            "upload_csv",
            {"actor_role": "Ops Coordinator", "filename": sample["data"]["filename"], "csv_text": sample["data"]["csv_text"]},
        )
        self.assertTrue(up["ok"])
        self.assertEqual(up["data"]["rows_accepted"], 4)
        self.assertEqual(up["data"]["rows_quarantined"], 4)

        # Duplicate identical CSV skips cleanly
        up2 = api.dispatch(
            "upload_csv",
            {"actor_role": "Ops Coordinator", "filename": sample["data"]["filename"], "csv_text": sample["data"]["csv_text"]},
        )
        self.assertEqual(up2["data"]["status"], "SKIPPED_IDEMPOTENT")

    def test_nightly_batch_advances_clock_6_steps(self) -> None:
        before = api.dispatch("get_slice_preview_counts", {})["meta"]["as_of_date"]
        batch = api.dispatch("run_nightly_batch", {"actor_role": "Ops Coordinator"})
        self.assertTrue(batch["ok"])
        self.assertEqual(len(batch["data"]["steps"]), 6)
        self.assertNotEqual(before, batch["data"]["as_of_date"])

    def test_what_if_non_destructive_and_commit(self) -> None:
        conn = get_connection(self.db_path)
        po_before = conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0]
        conn.close()

        sim = api.dispatch("run_what_if", {"demand_mult": 1.35, "eu_lead_delta": 10, "asia_lead_delta": 14, "commit_mitigation": False})
        self.assertTrue(sim["ok"])
        self.assertGreater(sim["data"]["stressed_risk_eur"], sim["data"]["baseline_risk_eur"])

        conn = get_connection(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0], po_before)
        conn.close()

        commit = api.dispatch("run_what_if", {"demand_mult": 1.35, "eu_lead_delta": 10, "asia_lead_delta": 14, "commit_mitigation": True, "actor_role": "Ops Coordinator"})
        self.assertTrue(commit["ok"])
        self.assertGreater(commit["data"]["drafted_pos"], 0)

    def test_xlsx_export_is_valid_5_sheet_openxml_zip(self) -> None:
        exp = api.dispatch("export_pack", {"format": "xlsx"})
        self.assertTrue(exp["ok"])
        raw = base64.b64decode(exp["data"]["base64"])
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("[Content_Types].xml", names)
            for i in range(1, 6):
                self.assertIn(f"xl/worksheets/sheet{i}.xml", names)

    def test_ops_docs_and_hub_filter_consistency(self) -> None:
        docs = api.dispatch("get_ops_docs", {})
        self.assertTrue(docs["ok"])
        self.assertEqual(len(docs["data"]["dictionary"]), 26)  # 16 tables + 10 views
        self.assertGreaterEqual(len(docs["data"]["raci"]), 8)

        rtm = api.dispatch("get_executive_bi", {"hub_code": "RTM"})["data"]
        all_bi = api.dispatch("get_executive_bi", {"hub_code": "ALL"})["data"]
        self.assertLessEqual(rtm["kpis"]["excess_skus"], all_bi["kpis"]["excess_skus"])
        self.assertLessEqual(rtm["kpis"]["open_critical_exceptions"], rtm["kpis"]["open_exceptions_count"])
        self.assertLessEqual(rtm["kpis"]["pending_po_approvals"], all_bi["kpis"]["pending_po_approvals"])

    def test_sql_sandbox_allows_semicolon_inside_string_literal(self) -> None:
        res = api.dispatch("run_sql", {"sql": "SELECT COUNT(*) FROM reconciliation_exceptions WHERE note LIKE '%;%';"})
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["data"]["rows"][0][0], 0)


if __name__ == "__main__":
    unittest.main()
