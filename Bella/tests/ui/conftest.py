"""UI tests run Qt headless; no display or compositor is required."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("BELLA_UI_SETTINGS", "/nonexistent/bella-ui-test.json")
