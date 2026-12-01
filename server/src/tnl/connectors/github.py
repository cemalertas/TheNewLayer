"""The GitHub connectors: ``github_releases`` (technology) and ``github_issues`` (problems).

Both read the ``repos`` list of their config (``owner/name``) and page one repository after
the other; the repository is the connector's partition. Releases come from
``GET /repos/{repo}/releases?per_page=100``. Issues come from
``GET /repos/{repo}/issues?state=all&sort=created&direction=desc&since=<cursor>&per_page=100``
(the issues endpoint also lists pull requests, which are skipped; a pull request still counts
as read). Every HTTP answer is one ``Page``.

Cursor: ``{"repos": {<repo>: <ISO time>}}``, the newest creation (issues) or publication
(releases) time read in that repository. It moves for one repository only on the page that
ends it, and then it is written whole, with the other repositories' entries (also those the
config no longer lists) as they were. A repository never read starts ``first_lookback_days``
(config, default 7) before now; when nothing at all is found, its entry becomes the start of
that window, which is only what was read. Resume, on every page but the run's last:
``{"repo", "next", "newest", "since", "pages", "validators"}``: the repository, the ``next``
link to request (``None``: start that repository), the newest time read in it so far, the start
of its window, the pages read so far and the validators of its first answer. A resume that
names a repository the config no longer has, whose link does not point at that repository's
listing on ``api.github.com``, or whose other fields do not read, is ignored and the run
starts from the cursor (P3).

A repository ends when a page has no ``next`` link, or when the listing has reached entries
older than the window's start (inclusive: an entry at exactly that time is read). Both listings
are newest first. Issues are ordered by the time they are compared by, so the first older issue
ends the repository. Releases are ordered by ``created_at`` (the date of the commit), which is
not the ``published_at`` they are compared by, so a release page ends the repository only when
every release on it is older. Only the entries at or after the window's start are yielded. A
page that is empty or holds only drafts ends nothing, whatever it claims; a ``next`` link that
leaves the repository's listing, or that repeats, is a failure of the repository, and so are
more than ``MAX_REPO_PAGES`` pages.

Conditional requests (releases only): the first request of a repository asks with the stored
ETag unless a resume with a ``next`` link names that repository. A 304 ends the repository with
no records. A 304 says only that the first page is unchanged: a new release always appears
there, and the edit of a release further down the list is not seen. The ETag and Last-Modified
of that first answer are written only with the page that ends the repository, carried in the
resume until then: a run cut after the first page must not leave validators that turn the next
run's first request into a 304 for pages that were never read. A repository that fails writes
none.

A repository that fails (404, 410 or any other error answer, an answer that is not a list, a bad
``next`` link) is a warning on a page of its own, and the other repositories go on. When every
repository the run attempted failed, the run ends with a ``SourceError`` after those pages.
``BudgetExhaustedError`` (the fetcher's budget of 50 requests an hour without a token, or
GitHub's own ``x-ratelimit-remaining: 0``) is never a warning: the page in hand is yielded
first, and the run goes on from its resume when the budget opens.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from tnl.config import Settings
from tnl.connectors.base import (
    SourceError,
    convert_rows,
    raise_if_every_partition_failed,
    register,
)
from tnl.fetch.client import BudgetExhaustedError, Fetcher, FetchError
from tnl.ids import ids_from_text, normalize_id
from tnl.ingest import Evidence, Obs, Page, RawRecord, Rejected

API = "https://api.github.com"
PER_PAGE = 100
DEFAULT_LOOKBACK_DAYS = 7
MAX_REPO_PAGES = 300  # 30,000 entries of one repository in one window: a link that never ends
MAX_WARNING_CHARS = 300
MAX_BODY_CHARS = 20_000
QUOTE_BODY_CHARS = 1_000

_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+$")
_LISTING_PATH = re.compile(r"^/(?:repos/(?P<repo>[^/]+/[^/]+)|repositories/\d+)/(?P<end>\w+)$")
_LINK_ITEM = re.compile(r"<([^<>]*)>((?:\s*;\s*[^;,<>]*)*)")
_REL = re.compile(r'rel\s*=\s*"?([^";,]*)"?', re.IGNORECASE)
_RELEASE_PAGE = re.compile(r"^https://github\.com/([^/]+/[^/]+)/releases/")
_RELEASE_API = re.compile(r"^https://api\.github\.com/repos/([^/]+/[^/]+)/releases/")
_ISSUE_PAGE = re.compile(r"^https://github\.com/([^/]+/[^/]+)/(?:issues|pull)/\d+$")

Validators = tuple[str, str | None, str | None]


# --- parsing --------------------------------------------------------------------------------


def _when(value: Any) -> datetime | None:
    """An ISO time with a zone as UTC; anything else is None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None


def _rows(payload: bytes | str) -> list[Mapping[str, Any]]:
    """The entries of one answer. Raises ``SourceError`` unless it is a JSON list (P9).

    An empty list is a valid answer; an error document (``{"message": ...}``, which GitHub
    also sends with some 200 answers), an HTML page or JSON that stops half way is an error,
    never an empty page. An entry that is not an object is kept whole as ``{"row": entry}``.
    """
    try:
        data = json.loads(payload)
    except ValueError as exc:  # JSONDecodeError and UnicodeDecodeError
        raise SourceError(f"the answer is not JSON: {type(exc).__name__}") from exc
    if not isinstance(data, list):
        shown = json.dumps(data)[:MAX_WARNING_CHARS]
        raise SourceError(f"the answer is not a list: {shown}")
    return [row if isinstance(row, Mapping) else {"row": row} for row in data]


def _repo_in(raw: Mapping[str, Any], *patterns: tuple[str, re.Pattern[str]]) -> str:
    """The normal form of the repository a row belongs to, read from the URL fields it has."""
    for field_name, pattern in patterns:
        found = pattern.match(str(raw.get(field_name, "")))
        repo = normalize_id("github", found.group(1)) if found else None
        if repo is not None:
            return repo
    raise ValueError("the row names no repository in its URLs")


def _mentions(title: str, body: str) -> tuple[tuple[str, str, str], ...]:
    return tuple(("mentions", scheme, value) for scheme, value in ids_from_text(f"{title}\n{body}"))


def release_record(raw: Mapping[str, Any]) -> RawRecord:
    repo = _repo_in(raw, ("html_url", _RELEASE_PAGE), ("url", _RELEASE_API))
    tag = str(raw["tag_name"])
    release_id = normalize_id("gh_release", f"{repo}@{tag}")
    if release_id is None:
        raise ValueError(f"not a release id: {repo}@{tag!r}")
    published = _when(raw["published_at"])
    if published is None:
        raise ValueError(f"published_at is not a time with a zone: {raw['published_at']!r}")
    url = str(raw["html_url"])
    title = str(raw.get("name") or "").strip() or tag
    body = str(raw.get("body") or "")
    return RawRecord(
        external_id=release_id,
        kind="release",
        url=url,
        title=title,
        body=body,
        published_at=published,
        ids=(("gh_release", release_id),),
        links=(("release_of", "github", repo), *_mentions(title, body)),
        observations=(Obs(kind="prerelease", value=True),) if raw.get("prerelease") is True else (),
        raw=raw,
    )


def issue_record(raw: Mapping[str, Any]) -> RawRecord:
    if "pull_request" in raw:
        raise ValueError("a pull request is not an issue")
    repo = _repo_in(raw, ("html_url", _ISSUE_PAGE))
    number = raw["number"]
    if isinstance(number, bool) or not isinstance(number, int):
        raise ValueError(f"number is not a whole number: {number!r}")
    issue_id = normalize_id("gh_issue", f"{repo}#{number}")
    if issue_id is None:
        raise ValueError(f"not an issue id: {repo}#{number}")
    created = _when(raw["created_at"])
    if created is None:
        raise ValueError(f"created_at is not a time with a zone: {raw['created_at']!r}")
    title = str(raw["title"])
    whole_body = str(raw.get("body") or "")
    user = raw.get("user")
    login = user.get("login") if isinstance(user, Mapping) else None
    observations = []
    comments = raw.get("comments")
    if isinstance(comments, int) and not isinstance(comments, bool):
        observations.append(Obs(kind="comments", value_num=float(comments), only_on_change=True))
    reactions = raw.get("reactions")
    plus = reactions.get("+1") if isinstance(reactions, Mapping) else None
    if isinstance(plus, int) and not isinstance(plus, bool):
        observations.append(
            Obs(kind="reactions_plus_one", value_num=float(plus), only_on_change=True)
        )
    start = whole_body[:QUOTE_BODY_CHARS]
    return RawRecord(
        external_id=issue_id,
        kind="issue",
        url=str(raw["html_url"]),
        title=title,
        body=whole_body[:MAX_BODY_CHARS],
        published_at=created,
        ids=(("gh_issue", issue_id),),
        links=(("about", "github", repo), *_mentions(title, whole_body[:MAX_BODY_CHARS])),
        observations=tuple(observations),
        evidence=Evidence(
            quote=f"{title}\n\n{start}" if start else title,
            author_key=f"github:{login}" if isinstance(login, str) and login else None,
        ),
        raw=raw,
    )


def _is_draft(row: Mapping[str, Any]) -> bool:
    return row.get("draft") is True


def _is_pull_request(row: Mapping[str, Any]) -> bool:
    return "pull_request" in row


def parse_releases(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer of the releases listing; drafts are left out."""
    return convert_rows([r for r in _rows(payload) if not _is_draft(r)], release_record)


def parse_issues(payload: bytes | str) -> tuple[list[RawRecord], list[Rejected]]:
    """The records and rejected rows of one answer of the issues listing; no pull requests."""
    return convert_rows([r for r in _rows(payload) if not _is_pull_request(r)], issue_record)


# --- the two listings -----------------------------------------------------------------------


@dataclass(frozen=True)
class _Kind:
    endpoint: str
    time_key: str  # the field a row is compared to the window's start by
    skip: Callable[[Mapping[str, Any]], bool]  # rows that are never records
    convert: Callable[[Mapping[str, Any]], RawRecord]
    conditional: bool  # the first request of a repository asks "has it changed?"
    any_older_ends: bool  # False: only a page of which every row is older ends the repository

    def params(self, since: datetime) -> dict[str, str]:
        out = {"per_page": str(PER_PAGE)}
        if self.endpoint == "issues":
            out = {
                "state": "all",
                "sort": "created",
                "direction": "desc",
                "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                **out,
            }
        return out


_RELEASES = _Kind("releases", "published_at", _is_draft, release_record, True, False)
_ISSUES = _Kind("issues", "created_at", _is_pull_request, issue_record, False, True)


# --- config, links, cursor and resume -------------------------------------------------------


def repos_of(config: Mapping[str, Any]) -> list[str]:
    """The repositories of the config, in its order; a bad list is a ``SourceError``."""
    raw = config.get("repos")
    if not isinstance(raw, list | tuple) or not raw:
        raise SourceError("config error: repos must list at least one owner/name")
    bad = [r for r in raw if not isinstance(r, str) or not _REPO.match(r)]
    if bad:
        raise SourceError(f"config error: invalid repositories: {bad!r}")
    if len({r.lower() for r in raw}) != len(raw):
        raise SourceError("config error: a repository is listed twice")
    return list(raw)


def _lookback(config: Mapping[str, Any]) -> timedelta:
    days = config.get("first_lookback_days", DEFAULT_LOOKBACK_DAYS)
    if isinstance(days, bool) or not isinstance(days, int | float) or days <= 0:
        raise SourceError(f"config error: first_lookback_days must be positive, not {days!r}")
    return timedelta(days=days)


def _next_link(headers: Mapping[str, str]) -> str | None:
    """The target of the ``rel="next"`` link of a ``Link`` header, as sent."""
    for target, params in _LINK_ITEM.findall(headers.get("link", "")):
        rel = _REL.search(params)
        if rel and "next" in rel.group(1).lower().split():
            return str(target).strip()
    return None


def _valid_link(link: str, repo: str, endpoint: str) -> bool:
    """A link is followed only when it is this repository's listing on api.github.com.

    GitHub names a repository by its number in a link (``/repositories/<id>/...``), so that
    form cannot be compared with the name; the host, the scheme and the listing are checked.
    """
    try:
        url = httpx.URL(link)
    except httpx.InvalidURL:
        return False
    if url.scheme != "https" or url.host != "api.github.com" or url.port is not None:
        return False
    if url.userinfo or url.fragment:
        return False
    found = _LISTING_PATH.match(url.path)
    if found is None or found.group("end") != endpoint:
        return False
    return found.group("repo") is None or found.group("repo").lower() == repo.lower()


def _cursor_entries(cursor: Mapping[str, Any] | None) -> dict[str, Any]:
    """The cursor's repository entries as stored, so that they are written back unchanged."""
    repos = cursor.get("repos") if isinstance(cursor, Mapping) else None
    return dict(repos) if isinstance(repos, Mapping) else {}


@dataclass(frozen=True)
class _Position:
    index: int  # of the repository to read first
    link: str | None  # the next link to request; None: start the repository
    newest: datetime | None
    since: datetime | None
    pages: int
    validators: Validators | None


def _validators(value: Any) -> tuple[bool, Validators | None]:
    """The validators of a resume as (readable, validators); None is readable and means none."""
    if value is None:
        return True, None
    if not isinstance(value, list | tuple) or len(value) != 3:
        return False, None
    key, etag, modified = value
    if not isinstance(key, str) or not key.startswith(f"{API}/"):
        return False, None
    if not all(v is None or isinstance(v, str) for v in (etag, modified)):
        return False, None
    return True, (key, etag, modified)


def _position(resume: Mapping[str, Any] | None, repos: list[str], endpoint: str) -> _Position:
    """Where an unfinished run goes on; a resume that does not fit the config is ignored (P3)."""
    begin = _Position(0, None, None, None, 0, None)
    if not isinstance(resume, Mapping):
        return begin
    name = resume.get("repo")
    if not isinstance(name, str) or name not in repos:
        return begin
    index = repos.index(name)
    link = resume.get("next")
    if link is None:
        return _Position(index, None, None, None, 0, None)
    if not isinstance(link, str) or not _valid_link(link, name, endpoint):
        return begin
    newest, since, pages = resume.get("newest"), _when(resume.get("since")), resume.get("pages")
    readable, validators = _validators(resume.get("validators"))
    if (
        not readable
        or since is None
        or (newest is not None and _when(newest) is None)
        or isinstance(pages, bool)
        or not isinstance(pages, int)
        or not 0 <= pages < MAX_REPO_PAGES
    ):
        return begin
    return _Position(index, link, _when(newest), since, pages, validators)


def _resume(
    repo: str,
    link: str | None,
    newest: datetime | None,
    since: datetime | None,
    pages: int,
    validators: Validators | None,
) -> dict[str, Any]:
    return {
        "repo": repo,
        "next": link,
        "newest": None if newest is None else newest.isoformat(),
        "since": None if since is None else since.isoformat(),
        "pages": pages,
        "validators": None if validators is None else list(validators),
    }


# --- paging ---------------------------------------------------------------------------------


async def _pages(
    kind: _Kind,
    *,
    config: Mapping[str, Any],
    cursor: Mapping[str, Any] | None,
    resume: Mapping[str, Any] | None,
    fetcher: Fetcher,
    now: datetime,
) -> AsyncIterator[Page]:
    repos = repos_of(config)
    lookback = _lookback(config)
    entries = _cursor_entries(cursor)  # the whole cursor: every repository, unchanged
    where = _position(resume, repos, kind.endpoint)
    attempted: list[str] = []
    failed: list[str] = []

    for index in range(where.index, len(repos)):
        name = repos[index]
        attempted.append(name)
        following = (
            None
            if index == len(repos) - 1
            else _resume(repos[index + 1], None, None, None, 0, None)
        )
        resumed = index == where.index and where.link is not None
        known = _when(entries.get(name))
        newest = where.newest if resumed else None
        held: Validators | None = where.validators if resumed else None
        count = where.pages if resumed else 0
        if resumed and where.since is not None and where.link is not None:
            since, url, params = where.since, where.link, None
        else:
            since = known or (now - lookback).replace(microsecond=0)
            url, params = f"{API}/repos/{name}/{kind.endpoint}", kind.params(since)
        conditional = kind.conditional and not resumed
        first = not resumed
        followed: set[str] = set()

        while True:
            problem: str | None = None
            link: str | None = None
            rows: list[Mapping[str, Any]] | None = None
            try:
                result = await fetcher.get(url, params=params, conditional=conditional)
                if not result.not_modified:
                    rows = _rows(result.body)
                    link = _next_link(result.headers)
                    if link is not None:
                        if not _valid_link(link, name, kind.endpoint):
                            raise SourceError("the next link leaves the repository's listing")
                        if link in followed:
                            raise SourceError("the next link repeats one that was followed")
                        if count + 1 >= MAX_REPO_PAGES:
                            raise SourceError(f"more than {MAX_REPO_PAGES} pages")
            except BudgetExhaustedError:
                raise  # P8: never a warning; the run closes as partial and is deferred
            except (FetchError, SourceError) as exc:
                problem = f"repository {name}: {exc}"[:MAX_WARNING_CHARS]
            if problem is not None:
                failed.append(name)
                # The cursor entry and the validators stay as they were; the next repository
                # goes on.
                yield Page(warnings=(problem,), resume=following)
                break

            if first and kind.conditional:
                etag, modified = result.validators
                held = (result.cache_key, etag, modified) if etag or modified else None
            first = False
            written = (held,) if held is not None else ()

            if rows is None:  # 304: the first page is as it was; the repository is read
                yield Page(resume=following, validators=written)
                break

            count += 1
            times: list[datetime] = []
            wanted: list[Mapping[str, Any]] = []
            for row in rows:
                moment = _when(row.get(kind.time_key))
                if moment is not None:
                    times.append(moment)
                if not kind.skip(row) and (moment is None or moment >= since):
                    wanted.append(row)  # a row with no time is converted, and so rejected
            older = [moment < since for moment in times]
            reached = bool(times) and (any(older) if kind.any_older_ends else all(older))
            fresh = [moment for moment in times if moment >= since]
            if fresh:  # a time in the future must not move the cursor past now
                newest = max([min(max(fresh), now), *([newest] if newest else [])])
            records, rejected = convert_rows(wanted, kind.convert)

            if link is None or reached:
                base = known or since
                entries[name] = (max(base, newest) if newest else base).isoformat()
                yield Page(
                    records=records,
                    rejected=rejected,
                    cursor={"repos": dict(entries)},
                    resume=following,
                    validators=written,
                )
                break
            yield Page(
                records=records,
                rejected=rejected,
                resume=_resume(name, link, newest, since, count, held),
            )
            followed.add(link)
            url, params, conditional = link, None, False

    raise_if_every_partition_failed(attempted, failed)


class GithubReleasesConnector:
    name = "github_releases"
    snapshot = False

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return release_record(raw)

    def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]:
        return _pages(
            _RELEASES, config=config, cursor=cursor, resume=resume, fetcher=fetcher, now=now
        )


class GithubIssuesConnector:
    name = "github_issues"
    snapshot = False

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        return issue_record(raw)

    def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]:
        return _pages(
            _ISSUES, config=config, cursor=cursor, resume=resume, fetcher=fetcher, now=now
        )


register(GithubReleasesConnector())
register(GithubIssuesConnector())
