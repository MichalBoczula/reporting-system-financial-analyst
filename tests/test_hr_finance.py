from copy import deepcopy

import pytest
from jsonschema import ValidationError
from test_finance import evidence, lookup, request

from reporting_system_financial_analyst import analyze


def hr_row(month, posting, gross, included, extra, center="CC-OPS", category="Salary"):
    return {
        "month": month,
        "cost_center_id": center,
        "cost_category": category,
        "personnel_cost_pln": gross,
        "included_in_production_pln": included,
        "additional_personnel_cost_pln": extra,
        "evidence": [{"blob": "hr.xlsx", "version_id": "v2", "sheet": "PersonnelCosts", "row_id": posting}],
    }


def finance_input():
    data = request([])
    data["production"]["rows"] = [
        {
            "month": "2026-06",
            "product_id": "P-100",
            "good_units": 10,
            "production_cost_pln": 3000,
            "direct_investment_pln": 50_000,
            "evidence": evidence("factory-production"),
        }
    ]
    data["hr"] = {
        "run_id": "run",
        "rows": [
            hr_row("2026-06", "HR-001", 2500, 2500, 0),
            hr_row("2026-06", "HR-002", 1650.25, 0, 1650.25, "CC-OFFICE"),
            hr_row("2025-02", "HR-003", -10.25, 1, -11.25),
        ],
    }
    return data


def test_costs_by_window_lineage_and_product_isolation():
    result = analyze(finance_input())
    assert result["departments"] == ["Sales", "Production", "HR"]
    metrics = lookup(result)
    assert metrics["period/personnel_cost_pln"]["value"] == 4150.25
    assert metrics["period/included_in_production_pln"]["value"] == 2500
    assert metrics["period/additional_personnel_cost_pln"]["value"] == 1650.25
    combined = metrics["period/combined_cost_pln"]
    assert combined["value"] == 4650.25
    assert {r["row_id"] for r in combined["evidence"]} == {"factory-production", "HR-001", "HR-002"}
    assert metrics["comparison/combined_cost_pln"]["value"] == -11.25
    assert metrics["delta/combined_cost_pln"]["value"] == 4661.50
    assert metrics["period/unit_cost_pln"]["value"] == 300
    assert metrics["period/investment_pln"]["value"] == 50_000
    detail = metrics["hr/2026-06/CC-OFFICE/Salary/additional_personnel_cost_pln"]
    assert detail["evidence"][0]["version_id"] == "v2"
    assert detail["value"] == 1650.25


def test_empty_hr_and_legacy_editions():
    data = finance_input()
    data["hr"]["rows"] = []
    assert lookup(analyze(data))["period/combined_cost_pln"]["value"] == 3000
    data["production"]["rows"] = []
    result = analyze(data)
    assert result["metrics"] == []
    assert "HR" in result["departments"]
    del data["hr"]
    assert "departments" not in analyze(data)


def test_overlapping_windows_and_duplicate_evidence():
    data = finance_input()
    data["hr"]["rows"].pop()
    data["comparison"] = data["period"]
    assert lookup(analyze(data))["delta/combined_cost_pln"]["value"] == 0
    repeated = deepcopy(data["hr"]["rows"][0])
    repeated["cost_category"] = "Bonus"
    data["hr"]["rows"].append(repeated)
    with pytest.raises(ValueError, match="Repeated"):
        analyze(data)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("month", "2024-12", "outside both windows"),
        ("personnel_cost_pln", 100, "split does not reconcile"),
    ],
)
def test_bad_hr_group(field, value, error):
    data = finance_input()
    data["hr"]["rows"][0][field] = value
    with pytest.raises(ValueError, match=error):
        analyze(data)


def test_bad_contract_run_and_duplicate_bucket():
    data = finance_input()
    data["hr"]["run_id"] = "other"
    with pytest.raises(ValueError, match="run IDs"):
        analyze(data)
    data["hr"]["run_id"] = "run"
    data["hr"]["rows"].append(data["hr"]["rows"][0])
    with pytest.raises(ValueError, match="Duplicate HR"):
        analyze(data)
    del data["hr"]["rows"]
    with pytest.raises(ValidationError):
        analyze(data)
