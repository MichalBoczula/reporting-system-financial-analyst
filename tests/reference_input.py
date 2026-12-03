import json
from zipfile import ZipFile

from reporting_system_production_analyst import analyze as production
from reporting_system_sales_analyst import analyze as sales


def source(directory):
    period = {"from_month": "2026-01", "through_month": "2026-06"}
    comparison = {"from_month": "2025-01", "through_month": "2025-06"}
    handoff = {"period": period, "comparison": comparison}
    with ZipFile(directory / "fixtures/h1-reference.zip") as archive:
        manifest = json.loads(archive.read("manifests/complete.json"))

        def read_blob(name, version):
            assert version == "frozen-v1"
            return archive.read(name)

        for name, analyst in (("Sales", sales), ("Production", production)):
            request = {
                "period": period,
                "comparison": comparison,
                "department": name,
                "run_id": "h1-reference",
                "products": {"blob": manifest["products"], "version_id": "frozen-v1"},
                "workbooks": [
                    {"blob": p, "version_id": "frozen-v1"} for p in manifest["workbooks"] if p.startswith(name + "/")
                ],
            }
            handoff[name.lower()] = analyst(request, read_blob).handoff
    return handoff
