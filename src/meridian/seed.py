"""Deterministic Benelux B2B industrial wholesale dataset generator for Meridian Ops."""

from __future__ import annotations

import json
import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from meridian.db import DEFAULT_ANCHOR_DATE, get_connection, init_schema

ANCHOR = date.fromisoformat(DEFAULT_ANCHOR_DATE)
ANCHOR_TS = f"{DEFAULT_ANCHOR_DATE} 08:00:00"
FIXED_SEED = 20261228

WAREHOUSES = [
    ("RTM", "Rotterdam Maasvlakte Hub", "Rotterdam", "NL", 1800, 0.21),
    ("EIN", "Eindhoven High-Tech Hub", "Eindhoven", "NL", 1200, 0.22),
    ("ANR", "Antwerp Scheldt Hub", "Antwerp", "BE", 1400, 0.20),
]

# 8 EU + 4 Asia suppliers; SUP-06 (EU) & SUP-09 (ASIA) deliberately underperform <88% OTIF
SUPPLIERS = [
    ("SUP-01", "Rijnmond Fasteners B.V.", "EU", "NL", 4, 0.8, 750, 30, 0.97, "orders@rijnmond-fasteners.example"),
    ("SUP-02", "Bavaria Hydraulics GmbH", "EU", "DE", 6, 1.1, 1200, 30, 0.96, "dispatch@bavaria-hydraulics.example"),
    ("SUP-03", "Vlaamse Lagering N.V.", "EU", "BE", 5, 0.9, 900, 30, 0.98, "supply@vlaamse-lagering.example"),
    ("SUP-04", "Milano Pneumatica S.r.l.", "EU", "IT", 9, 1.8, 1500, 45, 0.94, "export@milanopneumatica.example"),
    ("SUP-05", "Nordic Sensorik AB", "EU", "SE", 7, 1.2, 1100, 30, 0.96, "sales@nordicsensorik.example"),
    ("SUP-06", "Silesia SteelWorks Sp. z o.o.", "EU", "PL", 10, 3.2, 1000, 45, 0.81, "ops@silesiasteel.example"),
    ("SUP-07", "Lyon Safety Equip SAS", "EU", "FR", 6, 1.0, 800, 30, 0.95, "orders@lyonsafety.example"),
    ("SUP-08", "Dortmund Controls GmbH", "EU", "DE", 5, 0.8, 1000, 30, 0.97, "logistik@dortmund-controls.example"),
    ("SUP-09", "Ningbo Precision Cast Co.", "ASIA", "CN", 34, 7.5, 3500, 60, 0.76, "export@ningboprecision.example"),
    ("SUP-10", "Taichung Drive Systems Ltd.", "ASIA", "TW", 28, 4.2, 2800, 45, 0.93, "orders@taichungdrive.example"),
    ("SUP-11", "Busan SealTech Corp.", "ASIA", "KR", 30, 4.0, 2600, 45, 0.94, "logistics@busansealtech.example"),
    ("SUP-12", "Shenzhen Industrial Optics", "ASIA", "CN", 32, 4.8, 3000, 60, 0.92, "b2b@sz-optics.example"),
]

CATEGORIES = [
    ("Fasteners & Fixings", ["M12 Hex Bolt", "M10 Lock Nut", "Anchor Wedge", "Flange Washer", "Torx Cap Screw", "Threaded Rod", "Rivet Sleeve", "T-Slot Nut", "U-Bolt Clamp", "Dowel Pin", "Spring Washer", "Blind Rivet"]),
    ("Hydraulics & Pneumatics", ["Check Valve", "Hydraulic Hose", "Piston Seal Kit", "Pressure Gauge", "Quick Coupling", "Solenoid Valve", "Air Filter Reg", "Brass Manifold", "Ball Valve", "Relief Valve", "Flow Restrictor", "Swivel Elbow"]),
    ("Bearings & Power Transmission", ["Deep Groove Bearing", "Taper Roller Bearing", "V-Belt Profile", "Roller Chain", "Shaft Coupling", "Pillow Block", "Timing Pulley", "Linear Rail Block", "Flange Unit", "Thrust Bearing", "Keyed Bushing", "Cam Follower"]),
    ("Electrical & Sensors", ["Inductive Sensor", "M12 Cable Assembly", "DIN Terminal Block", "Proximity Switch", "Relay Module 24V", "PLC I/O Card", "Limit Switch", "Photoelectric Eye", "Shielded Conduit", "Circuit Breaker", "Power Supply 24V", "Encoder Disk"]),
    ("Safety & PPE", ["Cut-5 Work Glove", "Safety Goggles", "Ear Muff Pro", "Steel-Toe Boot", "Hi-Vis Shell Jacket", "Hard Hat Vented", "FFP3 Respirator", "Harness Lanyard", "Spill Absorbent Pad", "Lockout Tag Kit", "Chemical Apron", "Face Shield Visor"]),
]

GOVERNANCE_RULES_SEED = [
    ("po_auto_approve_eur", "Auto-Approve PO Cap", 2500.0, None, "EUR", 0.0, 25000.0, "POs below this excl-VAT value auto-approve via SYSTEM_RULE; above require Procurement Approver.", "SYSTEM_SEED"),
    ("target_service_level_pct", "Target Service Level", 95.0, None, "%", 85.0, 99.0, "Drives Z-score multiplier inside dynamic Safety Stock and Reorder Point SQL views.", "SYSTEM_SEED"),
    ("erp_wms_variance_pct", "ERP-WMS Variance Tolerance", 2.0, None, "%", 0.5, 15.0, "Flags stock discrepancy when physical WMS count deviates beyond this % from ERP ledger.", "SYSTEM_SEED"),
    ("erp_wms_variance_eur", "ERP-WMS Critical Exposure", 500.0, None, "EUR", 100.0, 10000.0, "Escalates inventory variance to CRITICAL when euro value exceeds this threshold.", "SYSTEM_SEED"),
    ("invoice_price_tolerance_pct", "3-Way Match Price Tolerance", 3.0, None, "%", 0.5, 10.0, "Places supplier invoices on PRICE_HOLD if billed unit price exceeds PO price beyond tolerance.", "SYSTEM_SEED"),
    ("supplier_otif_alert_pct", "Supplier OTIF Alert Threshold", 88.0, None, "%", 60.0, 99.0, "Flags underperforming vendors in the scorecard and queues escalation email drafts.", "SYSTEM_SEED"),
    ("stale_sync_hours", "WMS Stale Scan Alert", 48.0, None, "h", 6.0, 168.0, "Flags bin counts older than this threshold as STALE_SYNC exceptions.", "SYSTEM_SEED"),
    ("review_cycle_days", "MRP Review Cycle", 14.0, None, "d", 7.0, 45.0, "Target order-up-to days of demand added on top of ROP when sizing MRP recommendations.", "SYSTEM_SEED"),
    ("demand_source", "Demand Source (1=SES, 0=90d)", 1.0, "EXPONENTIAL_SMOOTHING", "flag", 0.0, 1.0, "Switches v_inventory_health between Exponential Smoothing forecast (1) and 90-day rolling mean (0).", "SYSTEM_SEED"),
    ("sim_business_date", "Simulated Business Date", 0.0, DEFAULT_ANCHOR_DATE, "date", 0.0, 0.0, "Evergreen clock anchor updated automatically by shift_dates_to_today and Advance 1 Day batch.", "SYSTEM_SEED"),
]


def _forecast_series(daily_vals: list[float], is_lumpy: bool) -> dict[str, Any]:
    """Compute pure-stdlib weekly SES / smoothed-rate forecast scored with 12-week WAPE & Bias."""
    # Aggregate to 52 full weeks so zero-demand weekend/intermittent days do not distort accuracy
    weekly = [sum(daily_vals[i : i + 7]) for i in range(0, min(len(daily_vals) - (len(daily_vals) % 7), 364), 7)]
    nw = len(weekly)
    # Use lower smoothing alpha on intermittent SKUs (no naive lag-copying of random spikes)
    alpha = 0.12 if is_lumpy else 0.18
    model_name = "SES"
    holdout = 12

    if nw >= holdout + 8:
        # Bi-weekly smoothed initialization to avoid cold-start drift
        init_w = sum(weekly[:8]) / 8.0
        level = init_w
        preds: list[float] = []
        actuals: list[float] = []
        # Score on 4-week rolling demand bucket for lumpy SKUs, weekly for steady SKUs
        if is_lumpy:
            for t in range(1, nw):
                if t >= nw - holdout and t >= 3:
                    actual_block = sum(weekly[t - 3 : t + 1])
                    pred_block = 4.0 * max(0.0, level)
                    preds.append(pred_block)
                    actuals.append(actual_block)
                level = alpha * weekly[t] + (1.0 - alpha) * level
            next_week_fc = max(0.35, level)
        else:
            for t in range(1, nw):
                if t >= nw - holdout:
                    preds.append(max(0.0, level))
                    actuals.append(weekly[t])
                level = alpha * weekly[t] + (1.0 - alpha) * level
            next_week_fc = max(0.35, level)
    else:
        avg_w = sum(weekly) / max(1, nw)
        preds, actuals, next_week_fc = [avg_w], [avg_w], max(0.35, avg_w)

    total_actual = sum(actuals)
    if total_actual > 0:
        wape = min(120.0, 100.0 * sum(abs(a - p) for a, p in zip(actuals, preds)) / total_actual)
        bias = max(-99.0, min(99.0, 100.0 * sum(p - a for a, p in zip(actuals, preds)) / total_actual))
    else:
        wape, bias = 18.0, 0.0

    scale = 4.0 if is_lumpy else 1.0
    residuals_w = [(a - p) / scale for a, p in zip(actuals, preds)]
    mean_r = sum(residuals_w) / max(1, len(residuals_w))
    var_r = sum((r - mean_r) ** 2 for r in residuals_w) / max(1, len(residuals_w))
    fc_std_daily = math.sqrt(max(0.0, var_r)) / math.sqrt(7.0)

    return {
        "forecast_daily_qty": round(next_week_fc / 7.0, 3),
        "forecast_std_daily": round(max(0.15, fc_std_daily), 3),
        "mape_pct": round(wape, 2),
        "bias_pct": round(bias, 2),
        "model_name": model_name,
        "alpha_param": alpha,
    }


def _build_skus(rng: random.Random) -> list[dict[str, Any]]:
    skus: list[dict[str, Any]] = []
    supplier_map = {
        "Fasteners & Fixings": ["SUP-01", "SUP-06"],
        "Hydraulics & Pneumatics": ["SUP-02", "SUP-04", "SUP-09"],
        "Bearings & Power Transmission": ["SUP-03", "SUP-10", "SUP-11"],
        "Electrical & Sensors": ["SUP-05", "SUP-08", "SUP-12"],
        "Safety & PPE": ["SUP-07", "SUP-01", "SUP-09"],
    }
    sku_idx = 1
    for cat_idx, (cat_name, names) in enumerate(CATEGORIES):
        sup_choices = supplier_map[cat_name]
        for item_idx, base_name in enumerate(names):
            sku_id = f"MRD-{sku_idx:03d}"
            primary_sup = sup_choices[item_idx % len(sup_choices)]
            backup_choices = [s[0] for s in SUPPLIERS if s[0] != primary_sup]
            backup_sup = backup_choices[(cat_idx * 3 + item_idx) % len(backup_choices)]

            # Wide realistic EUR pricing for Pareto ABC distribution
            tier_roll = (sku_idx % 12)
            if tier_roll in (1, 2):  # High-value A SKUs
                unit_cost = round(rng.uniform(48.0, 185.0), 2)
                base_daily = rng.uniform(5.0, 11.0)
                is_critical = 1
                moq = rng.choice([20, 25, 40])
                mult = 5
            elif tier_roll in (3, 4, 5, 6):  # Mid-value B SKUs
                unit_cost = round(rng.uniform(14.0, 52.0), 2)
                base_daily = rng.uniform(5.2, 7.2) if tier_roll == 3 else rng.uniform(2.5, 6.5)
                is_critical = 1 if tier_roll in (3, 4) else 0
                moq = rng.choice([25, 50, 100])
                mult = rng.choice([5, 10])
            else:  # Low-value / intermittent C SKUs (tier_roll == 7 steady low-cost consumable)
                if tier_roll == 7:
                    unit_cost = round(rng.uniform(2.6, 4.4), 2)
                    base_daily = rng.uniform(7.0, 9.0)
                else:
                    unit_cost = round(rng.uniform(3.2, 18.0), 2)
                    base_daily = rng.uniform(0.45, 2.2)
                is_critical = 0
                moq = rng.choice([50, 100, 200])
                mult = rng.choice([10, 25])

            margin = rng.uniform(1.32, 1.62)
            unit_price = round(unit_cost * margin, 2)
            # Include project-driven intermittent demand in A, B, and C tiers so all 9 ABC/XYZ cells populate
            is_lumpy = tier_roll in (0, 2, 6, 8, 11)
            spec = f"{(item_idx + 1) * 10}mm" if cat_idx in (0, 1, 2) else f"Series-{item_idx + 10}"
            skus.append({
                "sku_id": sku_id,
                "sku_name": f"{base_name} {spec}",
                "category": cat_name,
                "primary_supplier_id": primary_sup,
                "backup_supplier_id": backup_sup,
                "unit_cost_eur": unit_cost,
                "unit_price_eur": unit_price,
                "moq_units": moq,
                "order_multiple": mult,
                "vat_rate": 0.21,
                "is_critical": is_critical,
                "base_daily": base_daily,
                "is_lumpy": is_lumpy,
                "is_moderate": sku_idx in (13, 25, 37),
            })
            sku_idx += 1
    return skus


def seed_database(db_path: str | Path, sql_dir: str | Path, force: bool = True) -> dict[str, Any]:
    """Create and deterministically populate Meridian Ops SQLite database."""
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if force and target.exists():
        target.unlink()

    rng = random.Random(FIXED_SEED)
    conn = get_connection(target)
    try:
        init_schema(conn, sql_dir)

        # 1. Warehouses & Suppliers
        conn.executemany(
            "INSERT INTO warehouses VALUES (?, ?, ?, ?, ?, ?)",
            WAREHOUSES,
        )
        conn.executemany(
            "INSERT INTO suppliers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            SUPPLIERS,
        )
        sup_lookup = {s[0]: s for s in SUPPLIERS}

        # 2. Governance rules
        conn.executemany(
            "INSERT INTO governance_rules VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(k, lbl, val, txt, unit, mn, mx, desc, actor, ANCHOR_TS) for (k, lbl, val, txt, unit, mn, mx, desc, actor) in GOVERNANCE_RULES_SEED],
        )

        # 3. SKUs
        skus = _build_skus(rng)
        conn.executemany(
            """INSERT INTO skus (
                sku_id, sku_name, category, primary_supplier_id, backup_supplier_id,
                unit_cost_eur, unit_price_eur, moq_units, order_multiple, vat_rate, is_critical
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    s["sku_id"], s["sku_name"], s["category"], s["primary_supplier_id"],
                    s["backup_supplier_id"], s["unit_cost_eur"], s["unit_price_eur"],
                    s["moq_units"], s["order_multiple"], s["vat_rate"], s["is_critical"],
                )
                for s in skus
            ],
        )

        # 4. 365 Days of sales_orders_daily + forecast computation per SKU x Hub
        hub_weights = {"RTM": 0.44, "EIN": 0.31, "ANR": 0.25}
        sales_rows: list[tuple[Any, ...]] = []
        forecast_rows: list[tuple[Any, ...]] = []
        recent_mu: dict[tuple[str, str], float] = {}
        recent_std: dict[tuple[str, str], float] = {}

        start_date = ANCHOR - timedelta(days=364)
        for s in skus:
            for hub_code, weight in hub_weights.items():
                daily_series: list[float] = []
                for day_i in range(365):
                    d = start_date + timedelta(days=day_i)
                    dow = d.weekday()
                    # Seasonal multiplier (Q4 peak, Aug dip)
                    month = d.month
                    season = 1.22 if month in (10, 11) else (0.78 if month == 8 else 1.0)
                    dow_mult = 1.15 if dow in (0, 1, 2, 3) else (0.95 if dow == 4 else 0.18)
                    lam = s["base_daily"] * weight * season * dow_mult

                    if s["is_lumpy"]:
                        if rng.random() < 0.22:
                            qty = max(1, int(round(rng.gauss(lam * 3.8, lam * 1.4))))
                        else:
                            qty = 0
                    else:
                        if dow >= 5 and rng.random() < 0.72:
                            qty = 0
                        elif s.get("is_moderate") and rng.random() < 0.25:
                            qty = 0
                        else:
                            noise = 0.65 if s.get("is_moderate") else 0.28
                            qty = max(0, int(round(rng.gauss(lam, max(0.7, lam * noise)))))

                    daily_series.append(float(qty))
                    if qty > 0:
                        # Realistic 96.4% average fill rate with occasional stockout backorders
                        if rng.random() < 0.045:
                            shipped = max(0, qty - rng.randint(1, max(1, qty // 3)))
                        else:
                            shipped = qty
                        vat_amt = round(shipped * s["unit_price_eur"] * 0.21, 2)
                        tier = rng.choices(["ENTERPRISE", "MID_MARKET", "SME"], weights=[0.42, 0.36, 0.22])[0]
                        sales_rows.append((
                            d.isoformat(), hub_code, s["sku_id"], qty, shipped,
                            s["unit_price_eur"], vat_amt, tier,
                        ))

                fc = _forecast_series(daily_series, s["is_lumpy"])
                forecast_rows.append((
                    s["sku_id"], hub_code, DEFAULT_ANCHOR_DATE,
                    fc["forecast_daily_qty"], fc["forecast_std_daily"],
                    fc["mape_pct"], fc["bias_pct"], fc["model_name"], fc["alpha_param"],
                ))
                recent_mu[(s["sku_id"], hub_code)] = fc["forecast_daily_qty"]
                recent_std[(s["sku_id"], hub_code)] = fc["forecast_std_daily"]

        conn.executemany(
            """INSERT INTO sales_orders_daily (
                order_date, hub_code, sku_id, ordered_qty, shipped_qty,
                unit_price_eur, vat_amount_eur, customer_tier
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            sales_rows,
        )
        conn.executemany(
            "INSERT INTO sku_forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            forecast_rows,
        )

        # 5. Inventory ERP & WMS (180 rows) with controlled anomalies & ROP candidates
        erp_rows: list[tuple[Any, ...]] = []
        wms_rows: list[tuple[Any, ...]] = []
        variance_cases: list[dict[str, Any]] = []
        stale_cases: list[dict[str, Any]] = []

        # Pick 12 deliberate replenishment candidates (mix of low/high EUR PO values)
        low_cand_pairs = {
            ("MRD-006", "EIN"), ("MRD-009", "RTM"), ("MRD-012", "ANR"),
            ("MRD-018", "EIN"), ("MRD-024", "ANR"), ("MRD-030", "RTM"),
        }
        high_cand_pairs = {
            ("MRD-001", "RTM"), ("MRD-002", "EIN"), ("MRD-013", "RTM"),
            ("MRD-014", "ANR"), ("MRD-025", "RTM"), ("MRD-037", "EIN"),
        }
        stockout_pairs = {
            ("MRD-001", "RTM"), ("MRD-002", "EIN"), ("MRD-013", "RTM"),
            ("MRD-025", "RTM"), ("MRD-006", "EIN"), ("MRD-037", "EIN"),
        }
        variance_pairs = [
            ("MRD-001", "RTM", -38, "PHANTOM_STOCK"),
            ("MRD-004", "EIN", -24, "PHANTOM_STOCK"),
            ("MRD-013", "ANR", -19, "PHANTOM_STOCK"),
            ("MRD-019", "RTM", +22, "UNRECORDED_SURPLUS"),
            ("MRD-028", "EIN", -11, "PHANTOM_STOCK"),
            ("MRD-033", "ANR", +14, "UNRECORDED_SURPLUS"),
            ("MRD-042", "RTM", -9, "PHANTOM_STOCK"),
            ("MRD-051", "EIN", -6, "PHANTOM_STOCK"),
        ]
        variance_map = {(sk, hb): (dqty, etype) for sk, hb, dqty, etype in variance_pairs}
        stale_pairs = {
            ("MRD-008", "RTM"): 74,
            ("MRD-022", "EIN"): 62,
            ("MRD-045", "ANR"): 91,
        }

        for i_s, s in enumerate(skus):
            sup = sup_lookup[s["primary_supplier_id"]]
            lead_days = sup[4]
            lead_std = sup[5]
            for i_h, (hub_code, *_rest) in enumerate(WAREHOUSES):
                pair = (s["sku_id"], hub_code)
                mu_d = recent_mu[pair]
                sig_d = recent_std[pair]
                ss = math.ceil(1.65 * math.sqrt(max(0.0, lead_days * sig_d * sig_d + mu_d * mu_d * lead_std * lead_std)))
                rop = math.ceil(mu_d * lead_days) + ss

                if pair in stockout_pairs:
                    on_hand = max(2, int(mu_d * rng.uniform(5, 11)))
                    allocated = min(on_hand, max(1, int(mu_d * 2.0)))
                    on_order = 0
                elif pair in high_cand_pairs or pair in low_cand_pairs:
                    on_hand = max(5, int(rop * rng.uniform(0.55, 0.85)))
                    allocated = min(on_hand // 2, max(1, int(mu_d * 1.5)))
                    on_order = 0
                elif (i_s + i_h) % 10 == 0:
                    # Deliberate excess stock for working capital visibility (~10-18% of network)
                    on_hand = max(rop + 110, int(mu_d * max(115.0, lead_days * 2.8 + 15.0)))
                    allocated = int(mu_d * 1.5)
                    on_order = 0
                else:
                    # Keep healthy items comfortably above 30-day cover yet below excess cutoff
                    base_cover = max(rop + 12, int(mu_d * max(36.0, lead_days + 16.0)))
                    on_hand = max(base_cover, int(base_cover + mu_d * rng.uniform(4, 16)))
                    allocated = min(on_hand // 4, int(mu_d * 1.8))
                    on_order = s["moq_units"] if (i_s + i_h) % 4 == 0 else 0

                physical = on_hand
                if pair in variance_map:
                    delta_qty, exc_type = variance_map[pair]
                    physical = max(0, on_hand + delta_qty)
                    actual_delta = physical - on_hand
                    var_eur = round(abs(actual_delta) * s["unit_cost_eur"], 2)
                    severity = "CRITICAL" if var_eur > 500 else ("HIGH" if abs(actual_delta) > 10 else "MEDIUM")
                    variance_cases.append({
                        "exc_type": exc_type,
                        "severity": severity,
                        "hub_code": hub_code,
                        "sku_id": s["sku_id"],
                        "erp_qty": on_hand,
                        "wms_qty": physical,
                        "variance_eur": var_eur,
                        "note": f"ERP ledger ({on_hand}) vs WMS scan ({physical}); delta {actual_delta:+d} units (€{var_eur:,.2f}).",
                    })

                scan_dt = datetime.fromisoformat(ANCHOR_TS) - timedelta(hours=stale_pairs.get(pair, rng.randint(1, 18)))
                if pair in stale_pairs:
                    stale_cases.append({
                        "hub_code": hub_code,
                        "sku_id": s["sku_id"],
                        "hours": stale_pairs[pair],
                        "erp_qty": on_hand,
                        "wms_qty": physical,
                    })

                damaged = rng.choice([0, 0, 0, 0, 1, 2])
                quarantine = rng.choice([0, 0, 0, 0, 0, 3])
                bin_loc = f"{hub_code}-{chr(65 + (i_s % 6))}-{(i_s % 18) + 1:02d}"

                erp_rows.append((s["sku_id"], hub_code, on_hand, allocated, on_order, s["unit_cost_eur"], ANCHOR_TS))
                wms_rows.append((s["sku_id"], hub_code, physical, damaged, quarantine, bin_loc, scan_dt.strftime("%Y-%m-%d %H:%M:%S")))

        conn.executemany("INSERT INTO inventory_erp VALUES (?, ?, ?, ?, ?, ?, ?)", erp_rows)
        conn.executemany("INSERT INTO inventory_wms VALUES (?, ?, ?, ?, ?, ?, ?)", wms_rows)

        # 6. Historical + Active POs, ASN Goods Receipts & Supplier Invoices
        po_rows: list[tuple[Any, ...]] = []
        asn_rows: list[tuple[Any, ...]] = []
        inv_rows: list[tuple[Any, ...]] = []
        dup_asn_cases: list[dict[str, Any]] = []
        twm_cases: list[dict[str, Any]] = []

        po_num = 1
        asn_num = 1
        inv_num = 1
        closed_po_refs: list[dict[str, Any]] = []

        # 288 closed historical POs across 12 suppliers (~24 per supplier)
        for sup_idx, sup in enumerate(SUPPLIERS):
            sup_id = sup[0]
            lead_days = sup[4]
            reliability = sup[8]
            sup_skus = [s for s in skus if s["primary_supplier_id"] == sup_id] or skus[:3]
            for j in range(24):
                s = sup_skus[j % len(sup_skus)]
                hub_code = WAREHOUSES[(sup_idx + j) % 3][0]
                po_id = f"PO-2026-{po_num:04d}"
                po_num += 1

                order_day = ANCHOR - timedelta(days=rng.randint(15, 330))
                promised = order_day + timedelta(days=lead_days)
                qty = s["moq_units"] * rng.randint(1, 4)
                excl = round(qty * s["unit_cost_eur"], 2)
                incl = round(excl * 1.21, 2)
                auto = excl < 2500.0
                status = "CLOSED"
                created_by = "Ops Coordinator"
                approved_by = "SYSTEM_RULE" if auto else "Procurement Approver"
                created_ts = f"{order_day.isoformat()} 09:15:00"
                approved_ts = f"{order_day.isoformat()} 10:30:00"

                po_rows.append((
                    po_id, created_ts, hub_code, s["sku_id"], sup_id, qty, s["unit_cost_eur"],
                    excl, incl, status, "AUTO_ROP", promised.isoformat(),
                    created_by, approved_by, approved_ts,
                    "Auto-approved below €2,500 threshold" if auto else "Approved via P2P workflow",
                ))

                # ASN / Goods Receipt: sqrt(reliability) per leg so compounded OTIF matches target baseline
                p_leg = math.sqrt(reliability)
                is_on_time = rng.random() < p_leg
                drift = rng.randint(-2, 0) if is_on_time else rng.randint(2, 9 if sup[2] == "ASIA" else 5)
                actual_dt = promised + timedelta(days=drift)
                is_in_full = rng.random() < p_leg
                recv_qty = qty if is_in_full else max(1, qty - max(1, qty // rng.randint(5, 10)))
                passed_qty = recv_qty if is_in_full else max(1, recv_qty - rng.randint(0, 2))
                asn_status = "RECEIVED" if passed_qty >= qty else "PARTIAL"
                asn_id = f"ASN-2026-{asn_num:04d}"
                asn_num += 1
                asn_rows.append((
                    asn_id, po_id, sup_id, hub_code, s["sku_id"],
                    promised.isoformat(), actual_dt.isoformat(), qty, recv_qty, passed_qty,
                    asn_status, 0,
                ))

                ref = {
                    "po_id": po_id, "asn_id": asn_id, "sup_id": sup_id, "hub_code": hub_code,
                    "sku_id": s["sku_id"], "po_qty": qty, "passed_qty": passed_qty,
                    "po_cost": s["unit_cost_eur"], "actual_dt": actual_dt,
                }
                closed_po_refs.append(ref)

        # Inject 2 duplicate ASNs
        for d_idx in (12, 65):
            ref = closed_po_refs[d_idx]
            dup_asn_id = f"ASN-2026-{asn_num:04d}"
            asn_num += 1
            asn_rows.append((
                dup_asn_id, ref["po_id"], ref["sup_id"], ref["hub_code"], ref["sku_id"],
                ref["actual_dt"].isoformat(), ref["actual_dt"].isoformat(),
                ref["po_qty"], ref["po_qty"], ref["po_qty"], "DUPLICATE_FLAGGED", 1,
            ))
            dup_asn_cases.append({
                "asn_id": dup_asn_id, "po_id": ref["po_id"], "hub_code": ref["hub_code"],
                "sku_id": ref["sku_id"], "variance_eur": round(ref["po_qty"] * ref["po_cost"], 2),
            })

        # Create 280 supplier invoices (6 deliberate 3-Way Match holds: 2 PRICE, 2 QTY, 2 NO_GR)
        price_hold_idx = {5, 19}
        qty_hold_idx = {33, 47}
        no_gr_idx = {61, 75}

        for idx, ref in enumerate(closed_po_refs[:280]):
            inv_id = f"INV-2026-{inv_num:04d}"
            inv_num += 1
            inv_date = (ref["actual_dt"] + timedelta(days=2)).isoformat()
            billed_qty = ref["passed_qty"]
            billed_cost = ref["po_cost"]
            asn_link: str | None = ref["asn_id"]
            m_status = "MATCHED"
            reason = None

            if idx in price_hold_idx:
                pct_bump = 1.048 if idx == 5 else 1.072
                billed_cost = round(ref["po_cost"] * pct_bump, 2)
                m_status = "PRICE_HOLD"
                reason = f"Unit cost +{round((pct_bump - 1) * 100, 1)}% vs PO (exceeds 3.0% tolerance)"
            elif idx in qty_hold_idx:
                # Bill full PO qty + extra units vs GR passed qty
                billed_qty = ref["po_qty"] + 8
                m_status = "QTY_HOLD"
                reason = f"Billed {billed_qty} units vs {ref['passed_qty']} quality-passed GR units"
            elif idx in no_gr_idx:
                asn_link = None
                billed_qty = ref["po_qty"]
                m_status = "NO_GR_HOLD"
                reason = "Supplier invoice received before matching Goods Receipt (GR/ASN)"

            excl = round(billed_qty * billed_cost, 2)
            vat_amt = round(excl * 0.21, 2)
            incl = round(excl + vat_amt, 2)
            inv_rows.append((
                inv_id, ref["po_id"], asn_link, ref["sup_id"], inv_date,
                billed_qty, billed_cost, excl, vat_amt, incl, m_status, reason,
            ))

            if m_status != "MATCHED":
                exp_eur = round(abs(excl - ref["passed_qty"] * ref["po_cost"]), 2)
                exc_type = {
                    "PRICE_HOLD": "INVOICE_PRICE_VARIANCE",
                    "QTY_HOLD": "INVOICE_QTY_VARIANCE",
                    "NO_GR_HOLD": "INVOICE_WITHOUT_GR",
                }[m_status]
                twm_cases.append({
                    "exc_type": exc_type,
                    "severity": "HIGH" if exp_eur > 400 else "MEDIUM",
                    "hub_code": ref["hub_code"],
                    "sku_id": ref["sku_id"],
                    "ref_id": inv_id,
                    "erp_qty": ref["passed_qty"],
                    "wms_qty": billed_qty,
                    "variance_eur": exp_eur,
                    "note": reason,
                })

        # 12 active workflow POs (6 AUTO_APPROVED, 6 PENDING_APPROVAL created by Ops Coordinator)
        active_low = list(low_cand_pairs)
        active_high = list(high_cand_pairs)
        sku_lookup = {s["sku_id"]: s for s in skus}

        for sku_id, hub_code in active_low:
            s = sku_lookup[sku_id]
            po_id = f"PO-2026-{po_num:04d}"
            po_num += 1
            qty = max(s["moq_units"], min(int(2000 / s["unit_cost_eur"]), 120))
            qty = max(s["order_multiple"], (qty // s["order_multiple"]) * s["order_multiple"])
            excl = round(qty * s["unit_cost_eur"], 2)
            if excl >= 2500.0:
                qty = max(s["order_multiple"], int(2100 / s["unit_cost_eur"] // s["order_multiple"]) * s["order_multiple"])
                excl = round(qty * s["unit_cost_eur"], 2)
            incl = round(excl * 1.21, 2)
            exp = (ANCHOR + timedelta(days=sup_lookup[s["primary_supplier_id"]][4])).isoformat()
            po_rows.append((
                po_id, ANCHOR_TS, hub_code, sku_id, s["primary_supplier_id"],
                qty, s["unit_cost_eur"], excl, incl,
                "AUTO_APPROVED", "AUTO_ROP", exp, "Ops Coordinator", "SYSTEM_RULE", ANCHOR_TS,
                "Earned-Autonomy auto-approval (< €2,500 cap)",
            ))

        for sku_id, hub_code in active_high:
            s = sku_lookup[sku_id]
            po_id = f"PO-2026-{po_num:04d}"
            po_num += 1
            qty = max(s["moq_units"], math.ceil(3600.0 / s["unit_cost_eur"] / s["order_multiple"]) * s["order_multiple"])
            excl = round(qty * s["unit_cost_eur"], 2)
            incl = round(excl * 1.21, 2)
            exp = (ANCHOR + timedelta(days=sup_lookup[s["primary_supplier_id"]][4])).isoformat()
            po_rows.append((
                po_id, ANCHOR_TS, hub_code, sku_id, s["primary_supplier_id"],
                qty, s["unit_cost_eur"], excl, incl,
                "PENDING_APPROVAL", "AUTO_ROP", exp, "Ops Coordinator", None, None,
                "Held for Procurement Approver (Maker-Checker SoD >= €2,500)",
            ))

        conn.executemany("INSERT INTO purchase_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", po_rows)
        conn.executemany("INSERT INTO asn_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", asn_rows)
        conn.executemany("INSERT INTO supplier_invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", inv_rows)

        # 7. Baseline Pipeline Run + Exceptions + Dispatches + Audit Log
        base_run_id = "RUN-BASE-0001"
        total_exc = len(variance_cases) + len(stale_cases) + len(dup_asn_cases) + len(twm_cases)
        conn.execute(
            "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                base_run_id, ANCHOR_TS, "INITIAL_SEED", "benelux-baseline-sync",
                "seed-sha256-20261228-baseline", 180 + len(asn_rows) + len(inv_rows),
                180 + len(asn_rows) + len(inv_rows) - len(dup_asn_cases),
                0, total_exc, "SUCCESS_WITH_WARNINGS", "SYSTEM_SEED",
                json.dumps({"variances": len(variance_cases), "stale": len(stale_cases), "dup_asns": len(dup_asn_cases), "three_way_holds": len(twm_cases)}),
            ),
        )

        exc_rows: list[tuple[Any, ...]] = []
        exc_idx = 1
        for vc in variance_cases:
            exc_rows.append((
                f"EXC-{exc_idx:04d}", base_run_id, ANCHOR_TS, vc["exc_type"], vc["severity"],
                vc["hub_code"], vc["sku_id"], None, vc["erp_qty"], vc["wms_qty"],
                vc["variance_eur"], "OPEN", None, None, None, vc["note"],
            ))
            exc_idx += 1
        for sc in stale_cases:
            exc_rows.append((
                f"EXC-{exc_idx:04d}", base_run_id, ANCHOR_TS, "STALE_SYNC", "MEDIUM",
                sc["hub_code"], sc["sku_id"], None, sc["erp_qty"], sc["wms_qty"],
                0.0, "OPEN", None, None, None, f"Last WMS bin scan {sc['hours']}h ago (threshold 48h).",
            ))
            exc_idx += 1
        for dc in dup_asn_cases:
            exc_rows.append((
                f"EXC-{exc_idx:04d}", base_run_id, ANCHOR_TS, "DUPLICATE_ASN", "HIGH",
                dc["hub_code"], dc["sku_id"], dc["asn_id"], None, None,
                dc["variance_eur"], "OPEN", None, None, None, f"Duplicate ASN {dc['asn_id']} referencing {dc['po_id']} blocked from double-receiving.",
            ))
            exc_idx += 1
        for tc in twm_cases:
            exc_rows.append((
                f"EXC-{exc_idx:04d}", base_run_id, ANCHOR_TS, tc["exc_type"], tc["severity"],
                tc["hub_code"], tc["sku_id"], tc["ref_id"], tc["erp_qty"], tc["wms_qty"],
                tc["variance_eur"], "OPEN", None, None, None, tc["note"],
            ))
            exc_idx += 1

        conn.executemany(
            "INSERT INTO reconciliation_exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            exc_rows,
        )

        # Sample baseline outbound dispatches
        dispatch_rows = [
            (
                "DSP-0001", ANCHOR_TS, "ERP_WEBHOOK", "PO", po_rows[-7][0],
                "https://erp.meridian.example/webhooks/po", "SENT_SIMULATED",
                json.dumps({"event": "po.auto_approved", "po_id": po_rows[-7][0], "vat_rate": 0.21, "total_incl_vat_eur": po_rows[-7][8]}),
            ),
            (
                "DSP-0002", ANCHOR_TS, "SLACK_ALERT", "EXCEPTION", "EXC-0001",
                "#ops-control-tower", "QUEUED",
                json.dumps({"channel": "#ops-control-tower", "severity": "CRITICAL", "text": "Phantom stock alert at RTM on MRD-001 (-38 units)"}),
            ),
            (
                "DSP-0003", ANCHOR_TS, "SUPPLIER_EMAIL", "SUPPLIER", "SUP-09",
                "export@ningboprecision.example", "QUEUED",
                json.dumps({"subject": "OTIF Corrective Action Notice — Ningbo Precision Cast Co.", "threshold_pct": 88.0}),
            ),
        ]
        conn.executemany("INSERT INTO outbound_dispatches VALUES (?, ?, ?, ?, ?, ?, ?, ?)", dispatch_rows)

        audit_rows = [
            (ANCHOR_TS, "SYSTEM_SEED", "SEED_INITIALIZED", "DATABASE", "meridian_ops", json.dumps({"seed": FIXED_SEED, "sales_rows": len(sales_rows), "exceptions": total_exc}), base_run_id),
            (ANCHOR_TS, "SYSTEM_RULE", "AUTO_APPROVE_BATCH", "PURCHASE_ORDER", "6-POs", json.dumps({"threshold_eur": 2500.0}), base_run_id),
            (ANCHOR_TS, "Ops Coordinator", "PO_DRAFT_SUBMITTED", "PURCHASE_ORDER", "6-POs", json.dumps({"routed_to": "Procurement Approver", "rule": "SOD-PO-01"}), base_run_id),
        ]
        conn.executemany(
            "INSERT INTO audit_log (event_ts, actor_role, action_type, entity_type, entity_id, details_json, run_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            audit_rows,
        )

        conn.commit()
        return {
            "db_path": str(target),
            "sales_rows": len(sales_rows),
            "po_rows": len(po_rows),
            "asn_rows": len(asn_rows),
            "invoice_rows": len(inv_rows),
            "exception_rows": len(exc_rows),
            "anchor_date": DEFAULT_ANCHOR_DATE,
        }
    finally:
        conn.close()
