"""
Shared HTML extraction helpers used by the RSS and HTML scrapers.

Everything in here is pure (BeautifulSoup in → text/values out) so it can be
unit-tested without any network access.
"""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, Tag

# ── Default selectors to try when extracting article body ──────────
# Ordered by specificity: the first match wins.
ARTICLE_BODY_SELECTORS = [
    "article .post-content",
    "article .entry-content",
    "article .article-body",
    "article .article-content",
    ".post-content",
    ".entry-content",
    ".article-body",
    ".article-content",
    ".blog-post-content",
    ".prose",
    "[itemprop='articleBody']",
    "article",
    "main",
    "#content",
    ".content",
]

# Tags that never contain useful article text
STRIP_TAGS = {
    "script",
    "style",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "button",
    "iframe",
    "noscript",
    "svg",
    "figure",
    "figcaption",
    "menu",
    "dialog",
}

# Common class/id patterns for non-content blocks
NOISE_PATTERNS = re.compile(
    r"(comment|sidebar|widget|related|share|social|newsletter|subscribe|"
    r"promo|advert|popup|modal|cookie|consent|footer|header|nav|menu|"
    r"breadcrumb|pagination|signup|login)",
    re.IGNORECASE,
)

# ISO-ish date embedded in a longer string, e.g. "Published 2026-02-28 by ..."
_EMBEDDED_ISO = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?")

_DATE_FORMATS = [
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%d %b %Y",
    "%m/%d/%Y",
    "%d.%m.%Y",
]


def parse_date(date_str: str | None) -> datetime | None:
    """Best-effort date parsing from the formats seen in the wild."""
    if not date_str:
        return None
    date_str = date_str.strip()
    if not date_str:
        return None

    # 1) ISO 8601 (Python 3.11+ handles "Z", offsets, fractional seconds)
    try:
        return datetime.fromisoformat(date_str)
    except ValueError:
        pass

    # 2) RFC 2822 ("Sat, 28 Feb 2026 15:09:03 +0000") — common in RSS
    try:
        return parsedate_to_datetime(date_str)
    except (ValueError, TypeError):
        pass

    # 3) Explicit format list
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue

    # 4) Last resort: an ISO date embedded in surrounding text
    match = _EMBEDDED_ISO.search(date_str)
    if match and match.group(0) != date_str:
        return parse_date(match.group(0))

    return None


def to_utc(dt: datetime | None) -> datetime | None:
    """Normalise a datetime to UTC (naive datetimes are assumed UTC)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def html_to_text(html: str | None) -> str:
    """Convert an HTML fragment (e.g. RSS <description>) to clean plain text."""
    if not html:
        return ""
    # Cheap path: no markup at all
    if "<" not in html:
        return re.sub(r"\s+", " ", html).strip()

    soup = BeautifulSoup(html, "html.parser")
    for tag_name in ("script", "style"):
        for tag in soup.find_all(tag_name):
            tag.decompose()

    text = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def clean_element(element: Tag) -> None:
    """Remove noise elements (nav, ads, comments, etc.) in-place."""
    # Remove HTML comments
    for comment in element.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()

    # Remove known non-content tags
    for tag_name in STRIP_TAGS:
        for tag in element.find_all(tag_name):
            tag.decompose()

    # Remove elements whose class or id matches noise patterns.
    # find_all() materialises the list up front, so decomposing a noisy
    # parent leaves its (already decomposed) descendants in the list —
    # touching their attributes would raise, so skip them.
    for tag in element.find_all(True):
        if tag.decomposed or tag.attrs is None:
            continue
        classes = " ".join(tag.get("class") or [])
        tag_id = tag.get("id") or ""
        if NOISE_PATTERNS.search(classes) or NOISE_PATTERNS.search(tag_id):  # type: ignore[arg-type]
            tag.decompose()


def extract_body(soup: BeautifulSoup, content_selector: str | None = None) -> str:
    """
    Find the main article body and return clean text.
    Tries a custom selector first, then falls back to common patterns.
    """
    container = None

    # 1) Try custom selector from the source config
    if content_selector:
        container = soup.select_one(content_selector)

    # 2) Auto-detect using common selectors
    if not container:
        for selector in ARTICLE_BODY_SELECTORS:
            candidate = soup.select_one(selector)
            if candidate and len(candidate.get_text(strip=True)) > 200:
                container = candidate
                break
        else:
            # Last resort: use <body>
            container = soup.find("body")

    if not container:
        return ""

    # Clean the container before extracting text
    clean_element(container)

    # Extract text with paragraph separation
    paragraphs = []
    for element in container.find_all(
        ["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre"]
    ):
        text = element.get_text(separator=" ", strip=True)
        if text and len(text) > 20:  # skip tiny fragments
            paragraphs.append(text)

    # If paragraph-based extraction is too short, fall back to full text
    body = "\n\n".join(paragraphs)
    if len(body) < 200:
        body = container.get_text(separator="\n", strip=True)

    # Final cleanup: collapse excessive whitespace
    body = re.sub(r"\n{3,}", "\n\n", body)
    body = re.sub(r"[ \t]{2,}", " ", body)

    return body.strip()


def extract_title(soup: BeautifulSoup) -> str | None:
    """Try og:title → <h1> → <title>."""
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        return og["content"].strip()  # type: ignore[union-attr]

    h1 = soup.find("h1")
    if h1:
        text = h1.get_text(strip=True)
        if text:
            return text

    title_tag = soup.find("title")
    if title_tag:
        return strip_site_suffix(title_tag.get_text(strip=True))

    return None


def strip_site_suffix(title: str) -> str:
    """
    Drop trailing " | Site Name" / " - Site Name" from a <title>.
    Separators only count when surrounded by whitespace, so hyphenated
    titles like "Sci-Fi Rundown" survive intact.
    """
    return re.split(r"\s+[|\-–—]\s+", title)[0].strip()


def extract_author(soup: BeautifulSoup) -> str | None:
    """Try meta tags → schema.org → common class names."""
    # Meta tags
    for attr in [
        {"name": "author"},
        {"property": "article:author"},
        {"name": "dc.creator"},
    ]:
        tag = soup.find("meta", attrs=attr)  # type: ignore[arg-type]
        if tag and tag.get("content"):
            return tag["content"].strip()  # type: ignore[union-attr]

    # Common class patterns
    for selector in [
        "[rel='author']",
        ".author-name",
        ".byline",
        ".post-author",
        "[itemprop='author']",
    ]:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(strip=True)
            if text and len(text) < 100:
                return text

    return None


def extract_published_date(soup: BeautifulSoup) -> datetime | None:
    """Try meta tags → <time datetime>."""
    for attr in [
        {"property": "article:published_time"},
        {"name": "date"},
        {"name": "dc.date"},
        {"property": "og:article:published_time"},
    ]:
        tag = soup.find("meta", attrs=attr)  # type: ignore[arg-type]
        if tag and tag.get("content"):
            parsed = parse_date(tag["content"])  # type: ignore[arg-type]
            if parsed:
                return parsed

    time_el = soup.find("time", datetime=True)
    if time_el:
        return parse_date(time_el["datetime"])  # type: ignore[arg-type]

    return None


_VIDEO_EMBED_HOSTS = re.compile(
    r"(youtube\.com/embed/|youtube-nocookie\.com/embed/|"
    r"youtube\.com/watch|youtu\.be/|player\.vimeo\.com/video/|"
    r"vimeo\.com/\d+)",
    re.IGNORECASE,
)


def _valid_media_url(url: str | None, base_url: str = "") -> str | None:
    """Normalise a candidate media URL; None if unusable."""
    url = (url or "").strip()
    if not url or url.startswith("data:"):
        return None
    if base_url:
        url = urljoin(base_url, url)
    if not url.startswith(("http://", "https://")):
        return None
    return url


def extract_image(soup: BeautifulSoup, base_url: str = "") -> str | None:
    """Lead image: og:image → twitter:image → first sizeable article <img>."""
    for attr in [
        {"property": "og:image"},
        {"property": "og:image:secure_url"},
        {"name": "twitter:image"},
        {"name": "twitter:image:src"},
    ]:
        tag = soup.find("meta", attrs=attr)  # type: ignore[arg-type]
        if tag and tag.get("content"):
            url = _valid_media_url(tag["content"], base_url)  # type: ignore[arg-type]
            if url:
                return url

    # Fall back to the first real image inside the article body
    container = soup.find("article") or soup
    for img in container.find_all("img", src=True)[:10]:
        src = _valid_media_url(img.get("src"), base_url)  # type: ignore[arg-type]
        if not src:
            continue
        # Skip obvious icons/trackers by size hints when present
        width = img.get("width")
        try:
            if width is not None and int(width) < 200:  # type: ignore[arg-type]
                continue
        except ValueError:
            pass
        if re.search(r"(logo|icon|avatar|badge|pixel|spacer)", src, re.I):
            continue
        return src
    return None


def extract_figures(soup: BeautifulSoup, base_url: str = "", limit: int = 12) -> list[str]:
    """All figure images in document order (papers, illustrated articles).

    Prefers <figure><img> pairs; falls back to images inside <article>.
    Skips icons, trackers and data: URIs; deduplicates."""
    candidates = [img for fig in soup.find_all("figure") for img in fig.find_all("img", src=True)]
    if not candidates:
        container = soup.find("article")
        if container:
            candidates = container.find_all("img", src=True)

    figures: list[str] = []
    seen: set[str] = set()
    for img in candidates:
        src = _valid_media_url(img.get("src"), base_url)  # type: ignore[arg-type]
        if not src or src in seen:
            continue
        if re.search(r"(logo|icon|avatar|badge|pixel|spacer)", src, re.I):
            continue
        seen.add(src)
        figures.append(src)
        if len(figures) >= limit:
            break
    return figures


def extract_video(soup: BeautifulSoup, base_url: str = "") -> str | None:
    """Embedded video: og:video → twitter:player → YouTube/Vimeo iframes."""
    for attr in [
        {"property": "og:video"},
        {"property": "og:video:url"},
        {"property": "og:video:secure_url"},
        {"name": "twitter:player"},
    ]:
        tag = soup.find("meta", attrs=attr)  # type: ignore[arg-type]
        if tag and tag.get("content"):
            url = _valid_media_url(tag["content"], base_url)  # type: ignore[arg-type]
            if url:
                return url

    for iframe in soup.find_all("iframe", src=True)[:20]:
        src = _valid_media_url(iframe.get("src"), base_url)  # type: ignore[arg-type]
        if src and _VIDEO_EMBED_HOSTS.search(src):
            return src
    return None


def extract_meta_description(soup: BeautifulSoup) -> str | None:
    """Extract summary from meta description or og:description."""
    for attr in [
        {"property": "og:description"},
        {"name": "description"},
        {"name": "twitter:description"},
    ]:
        tag = soup.find("meta", attrs=attr)  # type: ignore[arg-type]
        if tag and tag.get("content"):
            desc = tag["content"].strip()  # type: ignore[union-attr]
            if len(desc) > 30:
                return desc
    return None
