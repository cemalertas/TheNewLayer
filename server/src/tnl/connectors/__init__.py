"""Source connectors. Importing this package registers every connector that is built.

A connector task adds one import line here, so that its connector registers itself.
"""

from tnl.connectors import arxiv as _arxiv  # noqa: F401  (registers "arxiv")
from tnl.connectors import biorxiv as _biorxiv  # noqa: F401  (registers "biorxiv")
from tnl.connectors import cpsc as _cpsc  # noqa: F401  (registers "cpsc_recalls")
from tnl.connectors import federal_register as _federal_register  # noqa: F401  (registers "federal_register")
from tnl.connectors import github as _github  # noqa: F401  (registers GitHub releases, issues)
from tnl.connectors import hackernews as _hackernews  # noqa: F401  (registers "hackernews")
from tnl.connectors import hf_papers as _hf_papers  # noqa: F401  (registers "hf_daily_papers")
from tnl.connectors import ietf as _ietf  # noqa: F401  (registers "ietf_drafts")
from tnl.connectors import nih as _nih  # noqa: F401  (registers "nih_reporter")
from tnl.connectors import nsf as _nsf  # noqa: F401  (registers "nsf_awards")
from tnl.connectors import scraper as _scraper  # noqa: F401  (registers "scraper")
from tnl.connectors import selftest as _selftest  # noqa: F401  (registers "selftest")
from tnl.connectors import stackexchange as _stackexchange  # noqa: F401  (registers "stackexchange")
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
