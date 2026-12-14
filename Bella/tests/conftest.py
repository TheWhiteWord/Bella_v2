"""Shared pytest configuration for the Bella test suite.

Import path setup lives in pyproject.toml ([tool.pytest.ini_options]
pythonpath), so no sys.path manipulation is needed here.

The files under tests/ui are manual GUI smoke scripts (they open floating
windows and play audio); they are excluded from automated collection.
"""

collect_ignore = ["ui"]
