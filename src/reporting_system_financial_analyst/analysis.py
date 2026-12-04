"""Financial comparisons from reconciled departmental handoffs."""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from importlib.resources import files
from urllib.parse import quote

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


def schema(name):
    return json.loads(files(__package__).joinpath(name).read_text(), parse_float=Decimal)


SCHEMA = schema("handoffs.schema.json")
INPUT = Draft202012Validator({**SCHEMA, "$ref": "#/$defs/FinanceInput"})
OUTPUT = Draft202012Validator({**SCHEMA, "$ref": "#/$defs/FinanceOutput"})
HR_FINANCE = schema("hr-finance.schema.json")
REGISTRY = Registry().with_resources(
    (
        ("urn:reporting-system:handoffs:v1", Resource.from_contents(SCHEMA)),
        ("urn:reporting-system:hr:handoffs:v1", Resource.from_contents(schema("hr-handoffs.schema.json"))),
    )
)
HR_INPUT = Draft202012Validator({**HR_FINANCE, "$ref": "#/$defs/FinanceInput"}, registry=REGISTRY)
HR_OUTPUT = Draft202012Validator({**HR_FINANCE, "$ref": "#/$defs/FinanceOutput"}, registry=REGISTRY)
PERSONNEL = ("personnel_cost_pln", "included_in_production_pln", "additional_personnel_cost_pln")
CENT = Decimal("0.01")
SALES = ("net_units", "net_revenue_pln")
PRODUCTION = ("good_units", "production_cost_pln", "direct_investment_pln")
LABELS = {
    "personnel_cost_pln": ("Total personnel cost", "PLN"),
    "included_in_production_pln": ("Personnel cost in production", "PLN"),
    "additional_personnel_cost_pln": ("Additional personnel cost", "PLN"),
    "combined_cost_pln": ("Combined production and personnel cost", "PLN"),
    "net_units": ("Net units sold", "units"),
    "net_revenue_pln": ("Net revenue", "PLN"),
    "good_units": ("Good units produced", "units"),
    "production_cost_pln": ("Production cost", "PLN"),
    "direct_investment_pln": ("Product investment", "PLN"),
    "plant_investment_pln": ("Plant investment", "PLN"),
    "investment_pln": ("Total investment", "PLN"),
    "price_pln": ("Revenue per net unit", "PLN/unit"),
    "unit_cost_pln": ("Cost per good unit", "PLN/unit"),
}


def in_window(month, window):
    return window["from_month"] <= month <= window["through_month"]


@dataclass
class Amount:
    value: Decimal = Decimal(0)
    sources: dict = field(default_factory=dict)

    def add(self, value, sources):
        self.value += value
        self.sources.update(sources)


def source_map(refs):
    return {(r["blob"], r["version_id"], r["sheet"], r["row_id"]): r for r in refs}


def rounded(value):
    if value is None:
        return None
    cents = Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
    result = int(cents) if cents == cents.to_integral_value() else float(cents)
    if Decimal(str(result)) != cents:
        raise ValueError("Amount exceeds lossless JSON numeric precision")
    return result


def summarize(group):
    values = {key: (a.value, a.sources) for key, a in group.items()}
    for key, numerator, denominator in (
        ("price_pln", "net_revenue_pln", "net_units"),
        ("unit_cost_pln", "production_cost_pln", "good_units"),
    ):
        if numerator in group:
            n, d = group[numerator], group[denominator]
            values[key] = (n.value / d.value if d.value else None, n.sources | d.sources)
    if "direct_investment_pln" in group or "plant_investment_pln" in group:
        direct = group.get("direct_investment_pln", Amount())
        plant = group.get("plant_investment_pln", Amount())
        values["investment_pln"] = (direct.value + plant.value, direct.sources | plant.sources)
    return values


def analyze(payload: dict) -> dict:
    """Return a schema-valid FinanceOutput. Period bounds are inclusive calendar months."""
    # Parse decimal-valued JSON numbers once, preserving cent arithmetic during validation and summation.
    data = json.loads(json.dumps(payload, allow_nan=False), parse_float=Decimal)
    has_hr = "hr" in data
    (HR_INPUT if has_hr else INPUT).validate(data)
    run_id = data["sales"]["run_id"]
    if data["production"]["run_id"] != run_id:
        raise ValueError("Sales and Production run IDs differ")
    if has_hr and data["hr"]["run_id"] != run_id:
        raise ValueError("HR and Finance run IDs differ")
    windows = {key: data[key] for key in ("period", "comparison")}
    if any(w["from_month"] > w["through_month"] for w in windows.values()):
        raise ValueError("A reporting window is reversed")

    monthly = defaultdict(lambda: defaultdict(Amount))
    totals = {key: defaultdict(Amount) for key in windows}
    products = {key: defaultdict(lambda: defaultdict(Amount)) for key in windows}
    seen = set()

    def ingest(row, fields, product):
        month = row["month"]
        selected = [key for key, w in windows.items() if in_window(month, w)]
        if not selected:
            raise ValueError(f"Month {month} outside both windows")
        refs = source_map(row["evidence"])
        if seen.intersection(refs) or len(refs) != len(row["evidence"]):
            raise ValueError("Repeated source row in departmental handoffs")
        seen.update(refs)
        for key, value in fields.items():
            value = Decimal(value)
            if product is not None:
                monthly[month, product][key].add(value, refs)
            for scope in selected:
                totals[scope][key].add(value, refs)
                if product is not None:
                    products[scope][product][key].add(value, refs)

    for name, fields in (("sales", SALES), ("production", PRODUCTION)):
        for row in data[name]["rows"]:
            ingest(row, {k: row[k] for k in fields}, row["product_id"])
    for row in data["production"]["plant_investments"]:
        ingest(row, {"plant_investment_pln": row["amount_pln"]}, None)

    personnel = {}
    if has_hr:
        for row in data["hr"]["rows"]:
            key = row["month"], row["cost_center_id"], row["cost_category"]
            if key in personnel:
                raise ValueError("Duplicate HR month, cost center and category")
            if row["personnel_cost_pln"] != row["included_in_production_pln"] + row["additional_personnel_cost_pln"]:
                raise ValueError("Personnel cost split does not reconcile")
            personnel[key] = row
            ingest(row, {k: row[k] for k in PERSONNEL}, None)
        for group in totals.values():
            production = group.get("production_cost_pln", Amount())
            additional = group.get("additional_personnel_cost_pln", Amount())
            if production.sources or additional.sources:
                group["combined_cost_pln"].add(
                    production.value + additional.value, production.sources | additional.sources
                )

    metrics = {}
    findings = []

    def emit(prefix, field_name, caption, value, sources, *, percent=False):
        key = f"{prefix}/{field_name}"
        label, unit = LABELS[field_name]
        metrics[key] = {
            "metric_id": key,
            "label": f"{caption} · {label}",
            "unit": "percent" if percent else unit,
            "value": rounded(value),
            "evidence": [sources[k] for k in sorted(sources)],
        }
        return key

    def finding(text, ids, classification="observation"):
        refs = source_map([r for key in ids for r in metrics[key]["evidence"]])
        findings.append(
            {
                "text": text,
                "metric_ids": ids,
                "classification": classification,
                "evidence": [refs[k] for k in sorted(refs)],
            }
        )

    for (month, product), group in sorted(monthly.items()):
        for key, (value, refs) in summarize(group).items():
            emit(f"month/{month}/{quote(product, safe='')}", key, f"{month} · {product}", value, refs)
    for (month, center, category), row in sorted(personnel.items()):
        for measure in PERSONNEL:
            emit(
                f"hr/{month}/{center}/{category}",
                measure,
                f"{month} · {center} · {category}",
                row[measure],
                source_map(row["evidence"]),
            )
    summary = {scope: summarize(group) for scope, group in totals.items()}
    for scope, values in summary.items():
        for key, (value, refs) in values.items():
            emit(scope, key, scope.title(), value, refs)
    for key in LABELS:
        current = summary["period"].get(key)
        previous = summary["comparison"].get(key)
        if current is None and previous is None:
            continue
        # A reconciled window with no postings contributes zero to additive measures.
        fallback = None if key in ("price_pln", "unit_cost_pln") else Decimal(0)
        a, a_refs = current or (fallback, {})
        b, b_refs = previous or (fallback, {})
        delta = a - b if a is not None and b is not None else None
        emit("delta", key, "Change", delta, a_refs | b_refs)
        emit(
            "change_pct",
            key,
            "Change (%)",
            100 * delta / b if b and delta is not None else None,
            a_refs | b_refs,
            percent=True,
        )

    contributors = []
    for product in sorted(products["period"].keys() | products["comparison"].keys()):
        a = products["period"].get(product, {}).get("net_revenue_pln", Amount())
        b = products["comparison"].get(product, {}).get("net_revenue_pln", Amount())
        if a.sources or b.sources:
            diff = a.value - b.value
            key = emit(
                f"contribution/{quote(product, safe='')}", "net_revenue_pln", product, diff, a.sources | b.sources
            )
            contributors.append((abs(diff), product, key))
    if contributors:
        _, product, key = sorted(contributors, key=lambda x: (-x[0], x[1]))[0]
        total_key = "delta/net_revenue_pln"
        finding(f"Net revenue changed by PLN {metrics[total_key]['value']:,}.", [total_key])
        finding(f"{product} had the largest absolute contribution, PLN {metrics[key]['value']:,}.", [key])
        if metrics[key]["value"]:
            finding(
                "The departmental handoffs do not establish an operational cause for this change.", [key], "unresolved"
            )
    report = {"run_id": run_id, **windows, "metrics": list(metrics.values()), "findings": findings}
    if has_hr:
        report["departments"] = ["Sales", "Production", "HR"]
    (HR_OUTPUT if has_hr else OUTPUT).validate(report)
    return report
