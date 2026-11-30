"""Identifier normalisation and extraction.

Pure functions that decide whether two records are the same work and whether a pasted
reference finds a stored item. No I/O, no database.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urlsplit

SCHEMES = (
    "arxiv",
    "doi",
    "github",
    "url",
    "hn",
    "ietf",
    "nsf_award",
    "nih_appl",
    "se",
    "gh_issue",
    "gh_release",
    "fr",
    "cpsc",
)

Id = tuple[str, str]

_ARXIV_NEW = r"\d{2}(?:0[1-9]|1[0-2])\.\d{4,5}"
_ARXIV_OLD = r"[a-z]+(?:-[a-z]+)*(?:\.[a-z]{2})?/\d{2}(?:0[1-9]|1[0-2])\d{3}"
_ARXIV_ID = re.compile(rf"^({_ARXIV_NEW}|{_ARXIV_OLD})(?:v\d+)?$", re.IGNORECASE)
_ARXIV_URL = re.compile(
    r"^(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/(.+?)(?:\.pdf)?/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_ARXIV_IN_TEXT = re.compile(
    rf"(?:(?<![\w/.-])arxiv\s*:\s*(?:abs/)?|(?<![\w.-])arxiv\.org/(?:abs|pdf)/)"
    rf"((?:{_ARXIV_NEW}|{_ARXIV_OLD})(?:v\d+)?)(?!\d)",
    re.IGNORECASE,
)
_VERSION_SUFFIX = re.compile(r"v\d+$")
_ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$")

_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_DOI_PREFIX = re.compile(r"^(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)", re.IGNORECASE)
_DOI_IN_TEXT = re.compile(r"(?<![\w.$])10\.\d{4,9}/[^\s<>\"'`]+")

_GITHUB_PREFIX = re.compile(
    r"^(?:(?:https?|ssh)://)?(?:git@)?(?:www\.)?github\.com[/:](.*)$", re.IGNORECASE
)
_GITHUB_IN_TEXT = re.compile(
    r"(?<![\w.@-])(?:https?://(?:www\.)?|git@|www\.)?github\.com[/:]"
    r"([A-Za-z0-9-]+/[A-Za-z0-9._-]+)",
    re.IGNORECASE,
)
_GITHUB_OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")
_GITHUB_REPO = re.compile(r"^[A-Za-z0-9._-]+$")
_GITHUB_RESERVED = frozenset(
    {
        "about", "apps", "collections", "enterprise", "explore", "features", "login",
        "marketplace", "notifications", "orgs", "pricing", "search", "settings",
        "sponsors", "topics", "users",
    }
)  # fmt: skip

_ISSUE = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
_RELEASE = re.compile(r"^([\w.-]+/[\w.-]+)@(\S+)$")
_IETF_REVISION = re.compile(r"-\d{2}$")

_TRACKING_KEYS = frozenset({"ref", "fbclid", "gclid"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_HOST_LIKE = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?/\S*$", re.IGNORECASE)
_SE_HOSTS = {
    "stackoverflow.com": "stackoverflow",
    "superuser.com": "superuser",
    "serverfault.com": "serverfault",
    "askubuntu.com": "askubuntu",
    "mathoverflow.net": "mathoverflow",
}
# bioRxiv/medRxiv content URLs carry the DOI. The `/content/<server>/early/YYYY/MM/DD/<id>`
# form carries no DOI, so it is out of scope and gives only the url id.
_BIORXIV = re.compile(r"^/content/(10\.\d{4,9})/([^/]+)(?:/.*)?$")
_BIORXIV_VERSION = re.compile(r"v\d+(?:\..*)?$")
_BIORXIV_EXT = re.compile(r"\.(?:full|abstract|pdf|article-info|supplementary-material).*$")
_FR_DOCUMENT = re.compile(r"^/(?:documents/\d{4}/\d{2}/\d{2}|d)/(\w+(?:-\w+)+)(?:/|$)")
_TRAILING = ".,;:!?'\"’”‘“…"


def canonical_url(url: str) -> str | None:
    """Canonical form of an http(s) URL, or None for anything else."""
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return None
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        netloc += f":{port}"
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_KEYS
    ]
    out = f"{scheme}://{netloc}{parts.path.rstrip('/')}"
    if query:
        out += "?" + urlencode(query)
    return out


def _normalize_arxiv(value: str) -> str | None:
    text = value.strip()
    match = _ARXIV_URL.match(text)
    if match:
        text = match.group(1)
    text = re.sub(r"^arxiv\s*:\s*", "", text, flags=re.IGNORECASE).removesuffix(".pdf")
    found = _ARXIV_ID.match(text)
    return found.group(1).lower() if found else None


def _normalize_doi(value: str) -> str | None:
    text = _DOI_PREFIX.sub("", value.strip())
    if value.strip() != text:
        text = unquote(text)
    text = text.strip().rstrip(".,;").lower()
    if text.startswith("10.48550/arxiv."):
        text = _VERSION_SUFFIX.sub("", text)
    return text if _DOI.match(text) else None


def _normalize_github(value: str) -> str | None:
    text = value.strip()
    match = _GITHUB_PREFIX.match(text)
    rest = match.group(1) if match else text
    segments = [seg for seg in re.split(r"[?#]", rest)[0].split("/") if seg]
    if len(segments) < 2 or (match is None and len(segments) != 2):
        return None
    owner, repo = segments[0], segments[1]
    repo = repo.removesuffix(".git").rstrip(".")
    if (
        not _GITHUB_OWNER.match(owner)
        or owner.lower() in _GITHUB_RESERVED
        or not _GITHUB_REPO.match(repo)
    ):
        return None
    return f"{owner}/{repo}".lower()


def normalize_id(scheme: str, value: str) -> str | None:
    """Normal form of `value` for `scheme`, or None when it is not a valid id of that scheme."""
    text = value.strip()
    if scheme == "arxiv":
        return _normalize_arxiv(text)
    if scheme == "doi":
        return _normalize_doi(text)
    if scheme == "github":
        return _normalize_github(text)
    if scheme == "url":
        return canonical_url(text)
    if scheme == "gh_issue":
        issue = _ISSUE.match(text)
        return f"{issue.group(1).lower()}#{issue.group(2)}" if issue else None
    if scheme == "gh_release":
        release = _RELEASE.match(text)
        return f"{release.group(1).lower()}@{release.group(2)}" if release else None
    if scheme == "ietf":
        return _IETF_REVISION.sub("", text) or None
    if scheme in SCHEMES:
        return text or None
    return None


def _dedupe(ids: Iterable[Id]) -> list[Id]:
    return list(dict.fromkeys(ids))


def _github_url_ids(segments: list[str]) -> list[Id]:
    repo = normalize_id("github", "/".join(segments[:2]))
    if repo is None:
        return []
    rest = segments[2:]
    if len(rest) >= 2 and rest[0] == "issues" and rest[1].isdigit():
        return [("gh_issue", f"{repo}#{rest[1]}")]
    if len(rest) >= 3 and rest[0] == "releases" and rest[1] == "tag":
        return [("gh_release", f"{repo}@{unquote('/'.join(rest[2:]))}")]
    return [("github", repo)]


def _ids_from_parts(host: str, path: str, query: dict[str, list[str]]) -> list[Id]:
    segments = [seg for seg in path.split("/") if seg]
    found: list[Id | None] = []
    if host in {"arxiv.org", "export.arxiv.org"}:
        if len(segments) >= 2 and segments[0] in {"abs", "pdf"}:
            found.append(("arxiv", normalize_id("arxiv", "/".join(segments[1:])) or ""))
    elif host in {"doi.org", "dx.doi.org"}:
        found.append(("doi", normalize_id("doi", unquote(path.lstrip("/"))) or ""))
    elif host in {"biorxiv.org", "medrxiv.org"}:
        match = _BIORXIV.match(path)
        if match:
            seg = match.group(2)
            stripped = _BIORXIV_VERSION.sub("", seg)
            if stripped == seg:
                stripped = _BIORXIV_EXT.sub("", seg)
            found.append(("doi", normalize_id("doi", f"{match.group(1)}/{stripped}") or ""))
    elif host == "huggingface.co":
        if len(segments) >= 2 and segments[0] == "papers":
            found.append(("arxiv", normalize_id("arxiv", segments[1]) or ""))
    elif host == "github.com":
        return _github_url_ids(segments)
    elif host.endswith(".stackexchange.com") or host in _SE_HOSTS:
        site = _SE_HOSTS.get(host) or host.removesuffix(".stackexchange.com")
        if len(segments) >= 2 and segments[0] in {"questions", "q"} and segments[1].isdigit():
            found.append(("se", f"{site}:{segments[1]}"))
    elif host == "news.ycombinator.com":
        item = query.get("id", [""])[0]
        if path == "/item" and item.isdigit():
            found.append(("hn", item))
    elif host == "datatracker.ietf.org":
        names = segments[1:] if segments[:1] == ["doc"] else []
        if names[:1] == ["html"]:
            names = names[1:]
        if names:
            found.append(("ietf", normalize_id("ietf", names[0]) or ""))
    elif host == "federalregister.gov":
        match = _FR_DOCUMENT.match(path)
        if match:
            found.append(("fr", match.group(1)))
    elif host == "nsf.gov":
        award = {k.lower(): v for k, v in query.items()}.get("awd_id", [""])[0]
        if path.lower() == "/awardsearch/showaward" and award.isdigit():
            found.append(("nsf_award", award))
    elif host == "reporter.nih.gov":
        if len(segments) >= 2 and segments[0] == "project-details" and segments[1].isdigit():
            found.append(("nih_appl", segments[1]))
    return [pair for pair in found if pair is not None and pair[1]]


def ids_from_url(url: str) -> list[Id]:
    """Ids a page URL carries: specific ids first, then ("url", canonical_url)."""
    canonical = canonical_url(url)
    if canonical is None:
        return []
    parts = urlsplit(canonical)
    host = (parts.hostname or "").removeprefix("www.")
    specific = _ids_from_parts(host, parts.path, parse_qs(parts.query))
    return _dedupe([*specific, ("url", canonical)])


_CLOSERS = {")": "(", "]": "[", "}": "{"}


def _strip_doi_tail(doi: str) -> str:
    doi = doi.rstrip(_TRAILING)
    while doi and doi[-1] in _CLOSERS and doi.count(doi[-1]) > doi.count(_CLOSERS[doi[-1]]):
        doi = doi[:-1].rstrip(_TRAILING)
    return doi


def ids_from_text(text: str) -> list[Id]:
    """Ids found in prose: marked arXiv ids, DOIs and github.com/owner/repo.

    A bare number such as `2611.01234` is never taken as an arXiv id; it needs `arXiv:` or an
    arxiv.org URL. DOIs need the `10.` prefix, GitHub repositories need `github.com`.
    """
    found: list[tuple[int, Id]] = []
    for match in _ARXIV_IN_TEXT.finditer(text):
        arxiv = normalize_id("arxiv", match.group(1))
        if arxiv:
            found.append((match.start(), ("arxiv", arxiv)))
    for match in _DOI_IN_TEXT.finditer(text):
        doi = normalize_id("doi", _strip_doi_tail(match.group(0)))
        if doi:
            found.append((match.start(), ("doi", doi)))
    for match in _GITHUB_IN_TEXT.finditer(text):
        repo = normalize_id("github", match.group(1))
        if repo:
            found.append((match.start(), ("github", repo)))
    found.sort(key=lambda item: item[0])
    return _dedupe(pair for _, pair in found)


def expand_ids(ids: Iterable[Id]) -> list[Id]:
    """Add aliases: a 10.48550/arxiv.<id> DOI also gives ("arxiv", <id>)."""
    out: list[Id] = []
    for scheme, value in ids:
        out.append((scheme, value))
        if scheme == "doi":
            match = _ARXIV_DOI.match(value.lower())
            arxiv = normalize_id("arxiv", match.group(1)) if match else None
            if arxiv:
                out.append(("arxiv", arxiv))
    return _dedupe(out)


def parse_reference(text: str) -> list[Id]:
    """Ids a person's pasted reference points at (what "Why not?" accepts)."""
    ref = text.strip()
    if not ref:
        return []
    if re.match(r"^https?://\S+$", ref, re.IGNORECASE):
        return expand_ids(ids_from_url(ref))
    if not re.search(r"\s", ref):
        for scheme in ("arxiv", "doi"):
            value = normalize_id(scheme, ref)
            if value:
                return expand_ids([(scheme, value)])
        if _HOST_LIKE.match(ref):
            return expand_ids(ids_from_url(f"https://{ref}"))
        for scheme in ("gh_issue", "gh_release", "github"):
            value = normalize_id(scheme, ref)
            if value:
                return [(scheme, value)]
        if ref.lower().startswith("draft-"):
            return [("ietf", normalize_id("ietf", ref) or ref)]
    return expand_ids(ids_from_text(ref))
