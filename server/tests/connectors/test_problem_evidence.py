"""Every problem-side record that carries evidence has a quote, an author and an address."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from tests.connectors.support import fixture
from tnl.connectors import cpsc, github, stackexchange
from tnl.ingest import RawRecord, Rejected

Parser = Callable[[bytes], tuple[list[RawRecord], list[Rejected]]]


@pytest.mark.parametrize(
    ("parse", "name", "author_prefix"),
    [
        (github.parse_issues, "github_issues.json", "github:"),
        (stackexchange.parse, "se_page.json", "se:electronics:"),
        (cpsc.parse, "cpsc_page.json", "cpsc"),
    ],
    ids=["issue", "question", "recall"],
)
def test_every_problem_record_with_evidence_has_quote_author_and_url(
    parse: Parser, name: str, author_prefix: str
) -> None:
    records, rejected = parse(fixture(name))
    assert records and rejected == []
    for record in records:
        assert record.evidence is not None, record.external_id
        assert record.evidence.quote.strip()
        assert record.evidence.author_key and record.evidence.author_key.startswith(author_prefix)
        assert record.url.startswith("https://")
