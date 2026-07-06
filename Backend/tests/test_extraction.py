"""Unit tests for the shared extraction helpers (pure, no network)."""

from datetime import datetime, timezone

from bs4 import BeautifulSoup

from app.scrapers import extraction


def soup_of(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


# ══════════════════════════════════════════════════════════════════
# parse_date
# ══════════════════════════════════════════════════════════════════

class TestParseDate:
    def test_iso_with_offset(self):
        dt = extraction.parse_date("2026-02-28T15:09:03+00:00")
        assert dt == datetime(2026, 2, 28, 15, 9, 3, tzinfo=timezone.utc)

    def test_iso_with_z_suffix(self):
        dt = extraction.parse_date("2026-02-28T15:09:03Z")
        assert dt is not None
        assert dt.year == 2026 and dt.tzinfo is not None

    def test_iso_with_fractional_seconds_and_z(self):
        dt = extraction.parse_date("2026-02-28T15:09:03.123456Z")
        assert dt is not None
        assert dt.microsecond == 123456

    def test_iso_date_only(self):
        assert extraction.parse_date("2026-02-28") == datetime(2026, 2, 28)

    def test_rfc_2822(self):
        dt = extraction.parse_date("Sat, 28 Feb 2026 15:09:03 +0000")
        assert dt == datetime(2026, 2, 28, 15, 9, 3, tzinfo=timezone.utc)

    def test_long_month_name(self):
        assert extraction.parse_date("February 28, 2026") == datetime(2026, 2, 28)

    def test_short_month_name(self):
        assert extraction.parse_date("28 Feb 2026") == datetime(2026, 2, 28)

    def test_us_slash_format(self):
        assert extraction.parse_date("02/28/2026") == datetime(2026, 2, 28)

    def test_embedded_iso_date(self):
        dt = extraction.parse_date("Published on 2026-02-28 by staff")
        assert dt == datetime(2026, 2, 28)

    def test_garbage_returns_none(self):
        assert extraction.parse_date("not a date at all") is None

    def test_empty_and_none(self):
        assert extraction.parse_date("") is None
        assert extraction.parse_date(None) is None
        assert extraction.parse_date("   ") is None


class TestToUtc:
    def test_naive_assumed_utc(self):
        dt = extraction.to_utc(datetime(2026, 2, 28, 12, 0, 0))
        assert dt.tzinfo == timezone.utc

    def test_aware_converted(self):
        from datetime import timedelta
        src = datetime(2026, 2, 28, 12, 0, 0, tzinfo=timezone(timedelta(hours=3)))
        dt = extraction.to_utc(src)
        assert dt.hour == 9 and dt.tzinfo == timezone.utc

    def test_none_passthrough(self):
        assert extraction.to_utc(None) is None


# ══════════════════════════════════════════════════════════════════
# html_to_text
# ══════════════════════════════════════════════════════════════════

class TestHtmlToText:
    def test_strips_tags(self):
        assert extraction.html_to_text("<p>Hello <b>world</b></p>") == "Hello world"

    def test_removes_scripts_and_styles(self):
        text = extraction.html_to_text(
            "<p>Real</p><script>alert(1)</script><style>p{}</style>"
        )
        assert text == "Real"

    def test_decodes_entities(self):
        assert extraction.html_to_text("<p>Fish &amp; Chips</p>") == "Fish & Chips"

    def test_collapses_whitespace(self):
        assert extraction.html_to_text("plain   text\n\n here") == "plain text here"

    def test_empty_input(self):
        assert extraction.html_to_text("") == ""
        assert extraction.html_to_text(None) == ""


# ══════════════════════════════════════════════════════════════════
# strip_site_suffix / extract_title
# ══════════════════════════════════════════════════════════════════

class TestTitles:
    def test_strips_pipe_suffix(self):
        assert extraction.strip_site_suffix("Big News | Example Blog") == "Big News"

    def test_strips_dash_suffix(self):
        assert extraction.strip_site_suffix("Big News - Example Blog") == "Big News"

    def test_hyphenated_words_survive(self):
        # Regression: the old regex split "Sci-Fi" into "Sci"
        assert extraction.strip_site_suffix("Sci-Fi Rundown") == "Sci-Fi Rundown"

    def test_og_title_preferred(self):
        soup = soup_of(
            "<head><meta property='og:title' content='OG Title'></head>"
            "<body><h1>H1 Title</h1></body>"
        )
        assert extraction.extract_title(soup) == "OG Title"

    def test_h1_fallback(self):
        soup = soup_of("<body><h1>H1 Title</h1><title>Doc Title</title></body>")
        assert extraction.extract_title(soup) == "H1 Title"

    def test_title_tag_fallback_with_suffix_stripped(self):
        soup = soup_of("<head><title>Doc Title - Site</title></head>")
        assert extraction.extract_title(soup) == "Doc Title"


# ══════════════════════════════════════════════════════════════════
# extract_body
# ══════════════════════════════════════════════════════════════════

LONG_P = (
    "<p>This paragraph carries enough characters to count as genuine article "
    "prose for the extraction thresholds used by the scraper module.</p>"
)


class TestExtractBody:
    def test_custom_selector_wins(self):
        soup = soup_of(
            f"<div class='custom-box'>{LONG_P * 2}</div>"
            f"<article>{LONG_P}</article>"
        )
        body = extraction.extract_body(soup, ".custom-box")
        assert "genuine article prose" in body

    def test_auto_detects_post_content(self):
        soup = soup_of(f"<article><div class='post-content'>{LONG_P * 2}</div></article>")
        assert "genuine article prose" in extraction.extract_body(soup)

    def test_noise_is_removed(self):
        soup = soup_of(
            "<div class='post-content'>"
            + LONG_P * 2
            + "<div class='newsletter-box'>Subscribe now!</div>"
            + "<script>track()</script>"
            + "<nav>Home About</nav>"
            + "</div>"
        )
        body = extraction.extract_body(soup)
        assert "Subscribe now!" not in body
        assert "track()" not in body
        assert "Home About" not in body

    def test_nested_noise_elements_do_not_crash(self):
        """Regression: decomposing a noisy parent used to crash when the
        loop later visited its already-decomposed descendants."""
        soup = soup_of(
            "<div class='post-content'>"
            + LONG_P * 2
            + "<div class='sidebar'>"
            + "  <div class='widget'><p class='promo'>Buy now!</p></div>"
            + "</div>"
            + "</div>"
        )
        body = extraction.extract_body(soup)
        assert "Buy now!" not in body
        assert "genuine article prose" in body

    def test_empty_document(self):
        assert extraction.extract_body(soup_of("")) == ""

    def test_falls_back_to_full_text_when_no_paragraphs(self):
        text = "Word " * 60
        soup = soup_of(f"<body><div class='post-content'>{text}</div></body>")
        assert "Word" in extraction.extract_body(soup)


# ══════════════════════════════════════════════════════════════════
# extract_author / extract_published_date / extract_meta_description
# ══════════════════════════════════════════════════════════════════

class TestMetadata:
    def test_author_from_meta(self):
        soup = soup_of("<head><meta name='author' content='Jane Doe'></head>")
        assert extraction.extract_author(soup) == "Jane Doe"

    def test_author_from_byline_class(self):
        soup = soup_of("<body><span class='byline'>John Roe</span></body>")
        assert extraction.extract_author(soup) == "John Roe"

    def test_author_absent(self):
        assert extraction.extract_author(soup_of("<body><p>hi</p></body>")) is None

    def test_date_from_meta(self):
        soup = soup_of(
            "<head><meta property='article:published_time' "
            "content='2026-02-28T15:09:03+00:00'></head>"
        )
        dt = extraction.extract_published_date(soup)
        assert dt == datetime(2026, 2, 28, 15, 9, 3, tzinfo=timezone.utc)

    def test_date_from_time_element(self):
        soup = soup_of("<body><time datetime='2026-02-27'>yesterday</time></body>")
        assert extraction.extract_published_date(soup) == datetime(2026, 2, 27)

    def test_unparseable_meta_falls_through_to_time_element(self):
        soup = soup_of(
            "<head><meta name='date' content='whenever'></head>"
            "<body><time datetime='2026-02-27'>x</time></body>"
        )
        assert extraction.extract_published_date(soup) == datetime(2026, 2, 27)

    def test_description_from_og(self):
        soup = soup_of(
            "<head><meta property='og:description' "
            "content='A description easily longer than thirty characters.'></head>"
        )
        assert "thirty characters" in extraction.extract_meta_description(soup)

    def test_short_description_rejected(self):
        soup = soup_of("<head><meta name='description' content='too short'></head>")
        assert extraction.extract_meta_description(soup) is None


# ══════════════════════════════════════════════════════════════════
# extract_image / extract_video
# ══════════════════════════════════════════════════════════════════

class TestExtractImage:
    def test_og_image_wins(self):
        soup = soup_of(
            '<meta property="og:image" content="https://x.com/lead.jpg">'
            '<article><img src="https://x.com/other.jpg" width="800"></article>'
        )
        assert extraction.extract_image(soup) == "https://x.com/lead.jpg"

    def test_relative_og_image_resolved_against_base(self):
        soup = soup_of('<meta property="og:image" content="/img/lead.jpg">')
        assert (
            extraction.extract_image(soup, "https://site.com/post")
            == "https://site.com/img/lead.jpg"
        )

    def test_falls_back_to_article_img(self):
        soup = soup_of(
            '<article><img src="https://x.com/photo.jpg" width="800"></article>'
        )
        assert extraction.extract_image(soup) == "https://x.com/photo.jpg"

    def test_skips_icons_and_data_uris(self):
        soup = soup_of(
            "<article>"
            '<img src="data:image/gif;base64,AAAA">'
            '<img src="https://x.com/logo.png" width="800">'
            '<img src="https://x.com/tiny.jpg" width="32">'
            "</article>"
        )
        assert extraction.extract_image(soup) is None

    def test_none_when_no_image(self):
        assert extraction.extract_image(soup_of("<p>text</p>")) is None


class TestExtractVideo:
    def test_og_video(self):
        soup = soup_of(
            '<meta property="og:video" content="https://youtube.com/watch?v=abc">'
        )
        assert (
            extraction.extract_video(soup) == "https://youtube.com/watch?v=abc"
        )

    def test_youtube_iframe(self):
        soup = soup_of(
            '<iframe src="https://www.youtube.com/embed/dQw4w9WgXcQ"></iframe>'
        )
        assert (
            extraction.extract_video(soup)
            == "https://www.youtube.com/embed/dQw4w9WgXcQ"
        )

    def test_ignores_non_video_iframes(self):
        soup = soup_of('<iframe src="https://ads.example.com/frame"></iframe>')
        assert extraction.extract_video(soup) is None


class TestExtractFigures:
    def test_figures_in_document_order_resolved(self):
        soup = soup_of(
            "<figure><img src='x1.png'></figure>"
            "<p>text</p>"
            "<figure><img src='x2.png'></figure>"
        )
        assert extraction.extract_figures(
            soup, "https://arxiv.org/html/1234.5v1/"
        ) == [
            "https://arxiv.org/html/1234.5v1/x1.png",
            "https://arxiv.org/html/1234.5v1/x2.png",
        ]

    def test_dedupes_and_respects_limit(self):
        html = "".join(
            f"<figure><img src='https://x.com/f{i % 3}.png'></figure>"
            for i in range(9)
        )
        assert len(extraction.extract_figures(soup_of(html))) == 3

    def test_falls_back_to_article_imgs(self):
        soup = soup_of(
            "<article><img src='https://x.com/plot.png'></article>"
        )
        assert extraction.extract_figures(soup) == ["https://x.com/plot.png"]
