"""Synthetic spreadsheet injection fixtures; no real project data."""

import csv
from io import StringIO
from uuid import uuid4

import pytest

from seo_optimus_backend.audit.export import issue_csv, safe_cell
from seo_optimus_backend.audit.models import Issue


@pytest.mark.parametrize(
    "cell",
    [
        "=1+1",
        "+SUM(A1)",
        "-1+2",
        "@SUM(A1)",
        " \t=1",
        "\r=1",
        "\n@x",
        "\ufeff=1",
        "\u00a0=1",
        " \ufeff@x",
    ],
)
def test_formula_prefix_is_escaped(cell: str) -> None:
    assert safe_cell(cell) == "'" + cell


def test_csv_quoting_does_not_create_cells_or_rows() -> None:
    row = Issue(
        id=uuid4(),
        workspace_id=uuid4(),
        project_id=uuid4(),
        audit_id=uuid4(),
        finding_id=uuid4(),
        rule_id='=cmd,"\nnext',
        rule_version="v1",
        fingerprint="f",
        severity="high",
        priority="P1",
        score=75,
        confidence=1,
        affected_count=1,
        components={},
    )
    parsed = list(csv.reader(StringIO(issue_csv([row]), newline="")))
    assert len(parsed) == 2 and len(parsed[1]) == 7
    assert parsed[1][1] == "'" + row.rule_id
    assert safe_cell("normal") == "normal"
