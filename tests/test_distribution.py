from importlib.metadata import distribution

import reporting_system_financial_analyst


def test_distribution_includes_importable_package() -> None:
    package = distribution("reporting-system-financial-analyst")

    assert package.metadata["Name"] == "reporting-system-financial-analyst"
    assert reporting_system_financial_analyst.__spec__ is not None
