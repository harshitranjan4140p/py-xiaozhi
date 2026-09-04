import pytest

from ren_core.research import WebResearchService


def test_duckduckgo_results_are_normalized() -> None:
    html = """
    <div class="result">
      <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fguide">Guide</a>
      <div class="result__snippet">A useful public guide.</div>
    </div>
    """
    results = WebResearchService._parse_duckduckgo(html, 5)
    assert results == [{
        "title": "Guide",
        "url": "https://example.com/guide",
        "snippet": "A useful public guide.",
    }]


def test_bing_results_are_normalized() -> None:
    html = """
    <li class="b_algo">
      <h2><a href="https://example.org/reference">Reference</a></h2>
      <div class="b_caption"><p>A second useful public reference.</p></div>
    </li>
    """
    results = WebResearchService._parse_bing(html, 5)
    assert results == [{
        "title": "Reference",
        "url": "https://example.org/reference",
        "snippet": "A second useful public reference.",
    }]


def test_bing_tracking_results_are_decoded_to_source_url() -> None:
    html = """
    <li class="b_algo">
      <h2><a href="https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9leGFtcGxlLmNvbS9ndWlkZQ&amp;ntb=1">Guide</a></h2>
      <div class="b_caption"><p>Useful evidence.</p></div>
    </li>
    """
    assert WebResearchService._parse_bing(html, 5) == [{
        "title": "Guide",
        "url": "https://example.com/guide",
        "snippet": "Useful evidence.",
    }]


def test_page_cleaning_reports_extractor() -> None:
    service = WebResearchService()
    result = service._clean_page(
        b"<html><head><title>Example</title></head><body><main>Hello world</main></body></html>",
        {"content-type": "text/html; charset=utf-8"},
        "https://example.com",
        500,
        "Scrapling Fetcher",
    )
    assert result["title"] == "Example"
    assert result["text"] == "Hello world"
    assert result["extractor"] == "Scrapling Fetcher"


@pytest.mark.asyncio
async def test_private_research_urls_are_blocked() -> None:
    with pytest.raises(ValueError, match="Local network"):
        await WebResearchService._validate_public_url("http://localhost:8765/health")


def test_oversized_public_pages_are_rejected_before_download() -> None:
    with pytest.raises(ValueError, match="4 MB"):
        WebResearchService._reject_oversized_content_length(
            {"content-length": "4000001"}
        )
