import os
from pathlib import Path
from unittest import TestCase

from reporting_system_financial_analyst import analyze


def evidence(key):
    return [{"blob": "source.xlsx", "version_id": "v1", "sheet": "Facts", "row_id": key}]


def sale(month, key, units, value):
    return {"month": month, "product_id": "A", "net_units": units, "net_revenue_pln": value, "evidence": evidence(key)}


def request(rows):
    return {
        "period": {"from_month": "2026-01", "through_month": "2026-06"},
        "comparison": {"from_month": "2025-01", "through_month": "2025-06"},
        "sales": {"run_id": "run", "rows": rows},
        "production": {"run_id": "run", "rows": [], "plant_investments": []},
    }


def lookup(report):
    return {m["metric_id"]: m for m in report["metrics"]}


class FinanceTests(TestCase):
    def test_partitions_weighted_ratio_and_zero_denominator(self):
        data = request([sale("2026-01", "l1", 1, 0.1), sale("2026-01", "l2", 9, 8.90), sale("2025-01", "l3", 0, 0)])
        metrics = lookup(analyze(data))
        self.assertEqual(metrics["month/2026-01/A/net_revenue_pln"]["value"], 9)
        self.assertEqual(metrics["period/price_pln"]["value"], 0.90)
        self.assertIsNone(metrics["comparison/price_pln"]["value"])
        self.assertIsNone(metrics["change_pct/net_revenue_pln"]["value"])
        self.assertEqual(len(metrics["delta/net_revenue_pln"]["evidence"]), 3)

    def test_windows_and_bounds(self):
        for start, finish in (
            ("2026-01", "2026-03"),
            ("2026-01", "2026-06"),
            ("2026-01", "2026-12"),
            ("2026-01", "2028-12"),
        ):
            data = request([sale(start, "first", 1, 5), sale(finish, "last", 1, 6)])
            data["period"] = {"from_month": start, "through_month": finish}
            self.assertEqual(lookup(analyze(data))["period/net_revenue_pln"]["value"], 11)
        data["period"] = {"from_month": finish, "through_month": start}
        with self.assertRaisesRegex(ValueError, "reversed"):
            analyze(data)

    def test_empty_and_mismatched_handoffs(self):
        data = request([])
        self.assertEqual(analyze(data)["metrics"], [])
        data["production"]["run_id"] = "other"
        with self.assertRaisesRegex(ValueError, "run IDs"):
            analyze(data)
        with self.assertRaisesRegex(ValueError, "Repeated"):
            analyze(request([sale("2026-01", "same", 1, 20)] * 2))

    def test_real_department_workbooks(self):
        from reference_input import source

        report = analyze(source(Path(os.environ["RS_CONTRACT_DIR"])))
        metrics = lookup(report)
        expected = {
            "period/net_revenue_pln": 10510,
            "comparison/net_revenue_pln": 8000,
            "delta/net_revenue_pln": 2510,
            "change_pct/net_revenue_pln": 31.38,
            "period/production_cost_pln": 18620,
            "period/good_units": 193,
            "period/unit_cost_pln": 96.48,
            "period/investment_pln": 83000,
            "period/plant_investment_pln": 65000,
            "month/2026-05/P-1002/production_cost_pln": 120,
        }
        for key, value in expected.items():
            self.assertEqual(metrics[key]["value"], value, key)
            self.assertTrue(metrics[key]["evidence"])
        self.assertNotIn("month/2026-05/P-1002/net_revenue_pln", metrics)
        self.assertFalse(any("margin" in key for key in metrics))
        self.assertEqual({f["classification"] for f in report["findings"]}, {"observation", "unresolved"})
        for f in report["findings"]:
            self.assertLessEqual(set(f["metric_ids"]), metrics.keys())
