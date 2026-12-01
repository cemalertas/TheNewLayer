"""Every record of the IETF, NSF and NIH connectors has the public address of its page.

The id of the record is exactly what ``ids_from_url`` gives back for that address, so a pasted
address finds the item."""

from __future__ import annotations

import pytest

from tests.connectors.support import fixture
from tnl.connectors import ietf, nih, nsf
from tnl.connectors.base import WindowAnswer
from tnl.ids import canonical_url, ids_from_url
from tnl.ingest import RawRecord


def records_of(parse_page: object, name: str) -> list[RawRecord]:
    answer: WindowAnswer = parse_page(fixture(name))  # type: ignore[operator]
    assert answer.records and answer.rejected == []
    return answer.records


@pytest.mark.parametrize(
    ("parse_page", "name"),
    [
        (ietf.parse_page, "ietf_page.json"),
        (nsf.parse_page, "nsf_page.json"),
        (nih.parse_page, "nih_page.json"),
    ],
    ids=["ietf", "nsf", "nih"],
)
def test_every_record_has_a_public_url(parse_page: object, name: str) -> None:
    for record in records_of(parse_page, name):
        assert record.url.startswith("https://")
        (own,) = record.ids
        assert own[1] == record.external_id
        assert ids_from_url(record.url) == [own, ("url", canonical_url(record.url))]
