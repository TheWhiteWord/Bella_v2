"""Shared pytest configuration for the Bella test suite.

Import path setup lives in pyproject.toml ([tool.pytest.ini_options]
pythonpath), so no sys.path manipulation is needed here.

The tests under tests/ui run headless (QT_QPA_PLATFORM=offscreen, set in
tests/ui/conftest.py) and need no display, audio device or endpoint.
"""
