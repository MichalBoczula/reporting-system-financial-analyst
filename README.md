# Reporting System Financial Analyst

The two-department path converts the supervisor's validated v1 FinanceInput into FinanceOutput. The input contains two inclusive month windows and the reconciled Sales and Production handoffs from the same run.

```python
from reporting_system_financial_analyst import analyze

report = analyze(finance_input)
```

Metrics use stable IDs. The period and comparison prefixes identify totals, delta identifies an absolute difference, and change_pct identifies the relative change expressed as a percentage (31.38 means 31.38%). Monthly metrics use month/YYYY-MM/<URL-escaped product ID>/<measure>. Contribution metrics carry a product's signed change in net revenue. Each finding cites metric IDs and every reported value carries source row and blob version references.

Period windows can cover a quarter, half-year, year or multiple years. The supervisor owns completeness checks. The analyst retains rows from either department, aggregates disjoint partitions and rejects repeated source postings. Monthly metrics are emitted for observed measures. Deltas treat absent additive activity in an already reconciled window as zero. Ratios divide totals before rounding half-up. A zero denominator yields null. A pair of empty handoffs produces an empty report. Plant investments are added once at portfolio level.

The current handoff contains observed postings. Findings report contributors and identify unresolved causes. Gross margin requires a future cost-of-goods-sold input.

## Development

Use Python 3.14 and uv. Run `uv sync --locked`, `uv run ruff check src tests`, `uv run ruff format --check src tests` and `uv build`. The golden integration test also needs the Sales and Production packages and the reference workbooks. Use the exact source revisions in the CI workflow, install the two packages with `uv pip install /path/to/sales /path/to/production`, set `RS_CONTRACT_DIR` to the supervisor's contracts/v1 directory, and run `uv run --no-sync pytest`. CI checks the packaged schema against the pinned supervisor schema and imports the wheel in a fresh environment.

## HR consolidation in 0.3.0

Supply an hr handoff together with Sales and Production to create a three-department edition. The output declares its departments. The combined cost is Production cost plus additional personnel cost. The full payroll and the portion already included in Production are visible separately. Comparisons use the same calculation in each window. HR metrics carry monthly cost-center and category breakdowns with immutable source references. An empty reconciled window contributes zero additive cost. Omitting hr selects the original two-department contract.
