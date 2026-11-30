"""Source connectors. Importing this package registers every connector that is built.

A connector task adds one import line here, so that its connector registers itself.
"""

from tnl.connectors import arxiv as _arxiv  # noqa: F401  (registers "arxiv")
from tnl.connectors import selftest as _selftest  # noqa: F401  (registers "selftest")
from tnl.connectors.base import (
    CONNECTORS,
    Connector,
    Page,
    RawRecord,
    Rejected,
    SourceError,
    convert_rows,
    raise_if_every_partition_failed,
    register,
)

__all__ = [
    "CONNECTORS",
    "Connector",
    "Page",
    "RawRecord",
    "Rejected",
    "SourceError",
    "convert_rows",
    "raise_if_every_partition_failed",
    "register",
]
