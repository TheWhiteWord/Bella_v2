"""Shared presentation helpers for the human-readable HTML reports
written to evaluation/human_result/. Pure style, no suite logic.
"""
from pathlib import Path

REPORT_CSS = """
body{font-family:-apple-system,'Segoe UI',Roboto,sans-serif;max-width:920px;margin:24px auto;padding:0 18px;color:#222;background:#fafafa}
h1{font-size:1.5rem;margin-bottom:2px}
h2{font-size:1.05rem;margin-top:30px;border-bottom:1px solid #ddd;padding-bottom:4px}
.sub{color:#777;margin-top:0}
.bar{display:inline-block;width:180px;height:14px;background:#e4e4e4;border-radius:4px;vertical-align:middle;margin:0 10px}
.fill{height:100%;border-radius:4px}
.overall .bar{width:320px;height:22px}
.score{font-weight:600;font-size:1.1em}
.grade{font-weight:800;font-size:1.15em;margin-left:8px}
ul.assessment{list-style:none;padding-left:0}
ul.assessment li{margin:10px 0}
.chip{display:inline-block;padding:1px 8px;border-radius:10px;color:#fff;font-size:.75em;font-weight:700;margin:0 6px}
.chip.pass{background:#58b04c}
.chip.fail{background:#c62828}
.note{color:#555}
table.units{border-collapse:collapse;margin-top:8px}
table.units td,table.units th{padding:4px 10px;border-bottom:1px solid #e4e4e4;text-align:left;font-size:.9em}
.msg{background:#eef3ff;padding:8px 12px;border-radius:6px;margin:8px 0}
.hist{color:#888;font-size:.9em;margin:2px 0}
.run{margin:12px 0;padding:10px 12px;background:#fff;border:1px solid #e4e4e4;border-radius:6px}
.reply{margin:0 0 6px 0}
.marks{margin:0}
.um{margin-right:12px;font-size:.85em;color:#555}
.yes{color:#1a8a3c;font-weight:800}
.no{color:#c62828;font-weight:800}
.na{color:#aaa}
"""


def bar(pct: float, color: str) -> str:
    return (f'<div class="bar"><div class="fill" '
            f'style="width:{pct:.0f}%;background:{color}"></div></div>')


def human_dir(here: Path):
    """evaluation/human_result — the shared output folder for every
    suite's human-readable report. `here` is the suite module's dir."""
    return here.parent / "human_result"
