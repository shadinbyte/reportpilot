import html
import re
from pathlib import Path
from typing import Any

import markdown as md
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from reportpilot.features.reports.schemas import RenderedReport, ReportOut

_TEMPLATE_DIR = Path(__file__).parent / "templates"


# Characters that start links, emphasis, code or escapes in Markdown
_MD_SPECIAL = re.compile(r"([\\`*_\[\]()])")


def md_cell(value: object) -> str:
    # Python-Markdown does not sanitize raw HTML, so escape markup first
    text = html.escape(str(value), quote=False)
    # Then Markdown syntax, so a search query can never become a link or emphasis
    text = _MD_SPECIAL.sub(r"\\\1", text)
    # Finally the table separator and line breaks
    return text.replace("|", "\\|").replace("\n", " ")


def fmt_int(value: int | None) -> str:
    return "n/a" if value is None else f"{value:,}"


def fmt_pct(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def fmt_num(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def fmt_val(value: float | int | None, metric: str = "") -> str:
    if value is None:
        return "n/a"
    # CTR is a ratio, so the comparison table shows it as a percentage like the overview does
    if metric == "ctr":
        return f"{value * 100:.2f}%"
    return f"{value:,}" if isinstance(value, int) else f"{value:.2f}"


# For these metrics a smaller number is the better result
_LOWER_IS_BETTER = {"position"}


def fmt_change(row: dict[str, Any], metric: str = "") -> str:
    if row["pct"] is None:
        return "n/a"
    text = f"{row['pct']:+.1f}%"
    # A falling position is an improvement, so say so instead of leaving a bare minus
    if metric in _LOWER_IS_BETTER and row["pct"] != 0:
        text += " (improved)" if row["pct"] < 0 else " (declined)"
    return text


# StrictUndefined turns a typo in the template into an error instead of silent blanks
_env = Environment(
    loader=FileSystemLoader(_TEMPLATE_DIR),
    undefined=StrictUndefined,
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
)
_env.filters.update(
    cell=md_cell, intf=fmt_int, pct=fmt_pct, num=fmt_num, val=fmt_val, change=fmt_change
)


def render_report(report: ReportOut) -> RenderedReport:
    sections = {s.kind: s.payload for s in report.sections}
    text = _env.get_template("monthly_report.md.j2").render(report=report, s=sections)
    body = md.markdown(text, extensions=["tables"])
    page = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>SEO report {html.escape(report.month)}</title></head><body>{body}</body></html>"
    )
    return RenderedReport(markdown=text, html=page)
