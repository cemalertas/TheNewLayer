import pytest

from tnl.ids import (
    SCHEMES,
    canonical_url,
    expand_ids,
    ids_from_text,
    ids_from_url,
    normalize_id,
    parse_reference,
)


@pytest.mark.parametrize(
    "raw",
    [
        "2611.01234",
        "arXiv:2611.01234v2",
        "https://arxiv.org/abs/2611.01234",
        "http://arxiv.org/pdf/2611.01234v3.pdf",
        "https://doi.org/10.48550/arXiv.2611.01234",
        "10.48550/ARXIV.2611.01234",
    ],
)
def test_every_arxiv_form_gives_one_id(raw: str) -> None:
    assert ("arxiv", "2611.01234") in parse_reference(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "https://github.com/Espressif/esp-idf",
        "github.com/espressif/esp-idf.git",
        "https://github.com/espressif/esp-idf/tree/master/components",
        "git@github.com:espressif/esp-idf.git",
    ],
)
def test_every_github_form_gives_one_id(raw: str) -> None:
    assert ("github", "espressif/esp-idf") in parse_reference(raw)


@pytest.mark.parametrize(
    "url, expected",
    [
        (
            "https://www.biorxiv.org/content/10.1101/2026.11.20.123456v2",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        (
            "https://www.medrxiv.org/content/10.1101/2026.11.20.123456v1.full",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        (
            "https://www.biorxiv.org/content/10.1101/2026.11.20.123456v1.full-text",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        (
            "https://www.biorxiv.org/content/10.1101/2026.11.20.123456v1.figures-only",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        (
            "https://www.biorxiv.org/content/10.1101/2026.11.20.123456v3.full.pdf+html",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        (
            "https://www.biorxiv.org/content/10.1101/2026.11.20.123456",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        (
            "https://www.biorxiv.org/content/10.1101/2026.11.20.123456.full",
            ("doi", "10.1101/2026.11.20.123456"),
        ),
        ("https://huggingface.co/papers/2611.01234", ("arxiv", "2611.01234")),
        (
            "https://github.com/zephyrproject-rtos/zephyr/issues/123",
            ("gh_issue", "zephyrproject-rtos/zephyr#123"),
        ),
        (
            "https://github.com/espressif/esp-idf/releases/tag/v6.0",
            ("gh_release", "espressif/esp-idf@v6.0"),
        ),
        (
            "https://electronics.stackexchange.com/questions/123456/some-title",
            ("se", "electronics:123456"),
        ),
        ("https://news.ycombinator.com/item?id=42", ("hn", "42")),
        (
            "https://datatracker.ietf.org/doc/draft-ietf-core-coap-09/",
            ("ietf", "draft-ietf-core-coap"),
        ),
        (
            "https://www.federalregister.gov/documents/2026/11/30/2026-12345/some-rule",
            ("fr", "2026-12345"),
        ),
        ("https://arxiv.org/abs/2611.01234v2", ("arxiv", "2611.01234")),
        ("https://arxiv.org/pdf/2611.01234", ("arxiv", "2611.01234")),
        ("https://doi.org/10.1000/ABC.1", ("doi", "10.1000/abc.1")),
        (
            "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2611234",
            ("nsf_award", "2611234"),
        ),
        ("https://reporter.nih.gov/project-details/10876543", ("nih_appl", "10876543")),
    ],
)
def test_page_urls_of_stored_items_parse_to_their_id(url: str, expected: tuple[str, str]) -> None:
    assert expected in ids_from_url(url)


def test_ids_from_url_puts_specific_ids_before_the_url_id() -> None:
    ids = ids_from_url("https://arxiv.org/abs/2611.01234v2?utm_source=x#top")
    assert ids == [("arxiv", "2611.01234"), ("url", "https://arxiv.org/abs/2611.01234v2")]


def test_cpsc_recall_page_gives_only_the_url_id() -> None:
    url = "https://www.cpsc.gov/Recalls/2026/Some-Product-Recalled"
    assert ids_from_url(url) == [("url", "https://www.cpsc.gov/Recalls/2026/Some-Product-Recalled")]


def test_doi_is_lower_cased_and_unwrapped() -> None:
    expected = ("doi", "10.1101/2026.11.20.123456")
    assert expected in parse_reference("DOI: 10.1101/2026.11.20.123456")
    assert normalize_id("doi", "https://doi.org/10.1101/2026.11.20.123456") == expected[1]
    assert normalize_id("doi", "doi:10.1101/ABC.") == "10.1101/abc"


def test_old_style_arxiv_id() -> None:
    assert ("arxiv", "hep-th/9901001") in parse_reference("hep-th/9901001v2")
    assert normalize_id("arxiv", "arXiv:hep-th/9901001v2") == "hep-th/9901001"
    assert normalize_id("arxiv", "https://arxiv.org/abs/hep-th/9901001") == "hep-th/9901001"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("2611.01234", "2611.01234"),
        ("2611.01234v7", "2611.01234"),
        ("arXiv:2611.01234v2", "2611.01234"),
        ("ARXIV:2611.01234", "2611.01234"),
        ("https://arxiv.org/abs/2611.01234v2", "2611.01234"),
        ("https://arxiv.org/abs/2611.01234", "2611.01234"),
        ("https://arxiv.org/pdf/2611.01234v3.pdf", "2611.01234"),
        ("https://arxiv.org/pdf/2611.01234.pdf", "2611.01234"),
        ("https://arxiv.org/pdf/2611.01234", "2611.01234"),
        ("9901.12345", "9901.12345"),
        ("0704.0001", "0704.0001"),
        ("2611.0123", "2611.0123"),
        ("2613.01234", None),
        ("2600.01234", None),
        ("2611.123", None),
        ("2611.123456", None),
        ("firmware 2611.01234", None),
        ("", None),
    ],
)
def test_normalize_arxiv(raw: str, expected: str | None) -> None:
    assert normalize_id("arxiv", raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Espressif/ESP-IDF", "espressif/esp-idf"),
        ("https://github.com/Espressif/esp-idf/", "espressif/esp-idf"),
        ("https://github.com/espressif/esp-idf.git", "espressif/esp-idf"),
        ("https://github.com/espressif/esp-idf?tab=readme#top", "espressif/esp-idf"),
        ("https://github.com/orgs/espressif/people", None),
        ("a/b/c", None),
        ("justone", None),
    ],
)
def test_normalize_github(raw: str, expected: str | None) -> None:
    assert normalize_id("github", raw) == expected


def test_normalize_issue_release_and_ietf() -> None:
    assert normalize_id("gh_issue", "Zephyr/Zephyr#12") == "zephyr/zephyr#12"
    assert normalize_id("gh_issue", "zephyr/zephyr#x") is None
    assert normalize_id("gh_release", "Espressif/ESP-IDF@v6.0-RC1") == "espressif/esp-idf@v6.0-RC1"
    assert normalize_id("gh_release", "espressif/esp-idf") is None
    assert normalize_id("ietf", "draft-ietf-core-coap-09") == "draft-ietf-core-coap"
    assert normalize_id("ietf", "draft-ietf-core-coap") == "draft-ietf-core-coap"


def test_other_schemes_are_the_trimmed_value() -> None:
    for scheme in ("hn", "se", "nsf_award", "nih_appl", "fr", "cpsc"):
        assert normalize_id(scheme, "  abc-1  ") == "abc-1"
        assert normalize_id(scheme, "   ") is None
    assert normalize_id("nonsense", "x") is None
    assert normalize_id("url", "HTTPS://Example.com/a/") == canonical_url("HTTPS://Example.com/a/")
    assert set(SCHEMES) >= {"arxiv", "doi", "github", "url", "cpsc"} and len(SCHEMES) == 13


def test_canonical_url_drops_tracking_and_fragment() -> None:
    raw = "HTTPS://Example.COM:443/Path/?utm_source=a&b=1&ref=x&fbclid=z&gclid=q&UTM_x=1#frag"
    assert canonical_url(raw) == "https://example.com/Path?b=1"
    assert canonical_url("http://example.com:80/") == "http://example.com"
    assert canonical_url("http://example.com:8080/a/") == "http://example.com:8080/a"
    assert canonical_url("https://example.com/a?x=1&x=2") == "https://example.com/a?x=1&x=2"


def test_non_http_url_is_rejected() -> None:
    assert canonical_url("javascript:alert(1)") is None
    assert canonical_url("ftp://example.com/a") is None
    assert canonical_url("https://") is None
    assert canonical_url("not a url") is None
    assert ids_from_url("javascript:alert(1)") == []


def test_ids_from_text_finds_ids_inside_an_abstract() -> None:
    text = "Code: https://github.com/a/b. See arXiv:2501.00001. Data at doi:10.5281/ZENODO.123."
    found = ids_from_text(text)
    assert ("github", "a/b") in found
    assert ("arxiv", "2501.00001") in found
    assert ("doi", "10.5281/zenodo.123") in found
    assert len(found) == len(set(found))


def test_ids_from_text_accepts_only_marked_ids() -> None:
    assert ids_from_text("firmware 2024.10345 build") == []
    assert ids_from_text("version 2611.01234 shipped, 3.14159 pi, 10 items") == []
    assert ("arxiv", "2611.01234") in ids_from_text("see https://arxiv.org/abs/2611.01234v2)")
    assert ("arxiv", "hep-th/9901001") in ids_from_text("as in arXiv:hep-th/9901001v2,")
    assert ("doi", "10.1000/abc(1)") in ids_from_text("ref (10.1000/abc(1)).")
    assert ("doi", "10.1000/abc") in ids_from_text("ref (10.1000/abc).")


def test_ids_from_text_ignores_look_alike_hosts() -> None:
    assert ids_from_text("see notgithub.com/a/b") == []
    assert ids_from_text("see https://github.com/orgs/foo/people") == []


def test_arxiv_doi_expands_to_both_ids() -> None:
    out = expand_ids([("doi", "10.48550/arxiv.2611.01234")])
    assert ("arxiv", "2611.01234") in out and ("doi", "10.48550/arxiv.2611.01234") in out
    assert expand_ids([("doi", "10.1000/x"), ("doi", "10.1000/x")]) == [("doi", "10.1000/x")]


def test_garbage_gives_nothing() -> None:
    assert parse_reference("   ") == [] and normalize_id("doi", "not a doi") is None
    assert parse_reference("just some words about 2024") == []


def test_parse_reference_pasted_url_without_scheme_and_other_forms() -> None:
    assert ("github", "espressif/esp-idf") in parse_reference("github.com/Espressif/esp-idf")
    assert ("arxiv", "2611.01234") in parse_reference("arxiv.org/abs/2611.01234")
    assert ("gh_issue", "a/b#5") in parse_reference("A/B#5")
    assert ("ietf", "draft-ietf-core-coap") in parse_reference("draft-ietf-core-coap-09")
    assert ("github", "espressif/esp-idf") in parse_reference("espressif/esp-idf")
    assert ("arxiv", "2501.00001") in parse_reference("I read arXiv:2501.00001 yesterday")


def test_versioned_arxiv_doi_loses_its_version_other_dois_keep_theirs() -> None:
    assert normalize_id("doi", "10.48550/arXiv.2611.01234v2") == "10.48550/arxiv.2611.01234"
    assert ("arxiv", "2611.01234") in parse_reference("10.48550/arXiv.2611.01234v2")
    assert normalize_id("doi", "10.1000/abcv2") == "10.1000/abcv2"


def test_doi_in_text_balances_all_brackets_and_strips_unicode_tail() -> None:
    assert ("doi", "10.1000/abc") in ids_from_text("see [10.1000/abc]")
    assert ("doi", "10.1000/abc") in ids_from_text("see {10.1000/abc}.")
    assert ("doi", "10.1000/a[1]") in ids_from_text("see 10.1000/a[1].")
    assert ("doi", "10.1000/abc") in ids_from_text("“10.1000/abc”…")
    assert ("doi", "10.1000/abc") in ids_from_text("it’s 10.1000/abc’")


def test_dollar_amount_is_not_a_doi() -> None:
    assert ids_from_text("pays $10.1000/hr") == []
