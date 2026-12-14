"""Spreadsheet-safe, bounded CSV output for one authorized audit page."""

import csv
from io import StringIO

from seo_optimus_backend.audit.models import Issue


def safe_cell(value: object) -> str:
    """Escape spreadsheet formulas even after leading whitespace/control characters."""
    result = str(value)
    stripped = result
    while stripped and (stripped[0].isspace() or stripped[0] == "\ufeff"):
        stripped = stripped[1:]
    if result.startswith(("\t", "\r", "\n")) or stripped.startswith(
        ("=", "+", "-", "@")
    ):
        return "'" + result
    return result


def issue_csv(rows: list[Issue]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(
        [
            "issue_id",
            "rule_id",
            "rule_version",
            "severity",
            "priority",
            "score",
            "affected_count",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                safe_cell(value)
                for value in (
                    row.id,
                    row.rule_id,
                    row.rule_version,
                    row.severity,
                    row.priority,
                    row.score,
                    row.affected_count,
                )
            ]
        )
    return output.getvalue()
