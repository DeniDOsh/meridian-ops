"""RPC facade contract tests for Meridian Ops v0.1."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from meridian import api  # noqa: E402
from meridian.seed import seed_database  # noqa: E402

SQL_DIR = ROOT / "src" / "sql"


class ApiV01Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "api_test.sqlite"
        seed_database(self.db_path, SQL_DIR, force=True)
        api.configure(self.db_path, SQL_DIR)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_bootstrap_and_schema_catalog(self) -> None:
        resp = api.dispatch("bootstrap", {"shift_to_today": True, "target_date": "2027-01-02"})
        self.assertTrue(resp["ok"])
        data = resp["data"]
        self.assertEqual(data["as_of_date"], "2027-01-02")
        self.assertEqual(data["db_stats"]["table_count"], 16)
        self.assertEqual(data["db_stats"]["view_count"], 10)
        self.assertEqual(len(data["saved_queries"]), 8)

        cat = api.dispatch("get_schema_catalog", {})
        self.assertTrue(cat["ok"])
        self.assertEqual(len(cat["data"]["tables"]), 16)
        self.assertEqual(len(cat["data"]["views"]), 10)

    def test_hub_filter_executive_bi(self) -> None:
        all_resp = api.dispatch("get_executive_bi", {"hub_code": "ALL"})
        rtm_resp = api.dispatch("get_executive_bi", {"hub_code": "RTM"})
        bad_resp = api.dispatch("get_executive_bi", {"hub_code": "XYZ"})
        self.assertTrue(all_resp["ok"])
        self.assertTrue(rtm_resp["ok"])
        self.assertFalse(bad_resp["ok"])
        self.assertEqual(bad_resp["error"]["code"], "VALIDATION_ERROR")
        self.assertLess(
            rtm_resp["data"]["kpis"]["annual_revenue_eur"],
            all_resp["data"]["kpis"]["annual_revenue_eur"],
        )
        # Honest auditable ROI fields replace legacy magic multipliers
        roi = all_resp["data"]["impact_roi"]
        self.assertIn("three_way_exposure_eur", roi)
        self.assertIn("excess_inventory_eur", roi)
        self.assertNotIn("stockout_risk_avoided_eur", roi)
        self.assertNotIn("working_capital_freed_eur", roi)

    def test_run_sql_and_security_block(self) -> None:
        ok_resp = api.dispatch("run_sql", {"sql": "SELECT COUNT(*) AS n FROM supplier_invoices;"})
        self.assertTrue(ok_resp["ok"])
        self.assertEqual(ok_resp["data"]["rows"][0][0], 280)

        deny_resp = api.dispatch("run_sql", {"sql": "DELETE FROM skus;"})
        self.assertFalse(deny_resp["ok"])
        self.assertEqual(deny_resp["error"]["code"], "SQL_FORBIDDEN")

    def test_export_csv_has_bom(self) -> None:
        resp = api.dispatch(
            "export_query_csv",
            {"columns": ["sku_id", "note"], "rows": [["MRD-001", "€120,50"]]},
        )
        self.assertTrue(resp["ok"])
        self.assertTrue(resp["data"]["csv_text"].startswith("\ufeff"))
        self.assertIn("MRD-001", resp["data"]["csv_text"])

    def test_reset_demo_universal(self) -> None:
        resp = api.dispatch("reset_demo", {"actor_role": "Ops Coordinator", "target_date": "2027-02-01"})
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["data"]["as_of_date"], "2027-02-01")
        self.assertEqual(resp["data"]["slice_counts"]["three_way_holds"], 6)


if __name__ == "__main__":
    unittest.main()
