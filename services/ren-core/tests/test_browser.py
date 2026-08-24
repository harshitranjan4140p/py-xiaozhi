from pathlib import Path

import pytest

from ren_core.browser import BrowserController


@pytest.mark.parametrize(
    ("instruction", "expected_url", "expected_kind", "expected_query"),
    [
        ("Amazon", "https://www.amazon.in/", "india-home-page", ""),
        ("please open up Amazon", "https://www.amazon.in/", "india-home-page", ""),
        ("open the Amazon website", "https://www.amazon.in/", "india-home-page", ""),
        ("open amazon.in", "https://amazon.in", "website", ""),
        (
            "open a browser",
            "https://www.bing.com/?cc=IN&setlang=en-IN",
            "india-browser-home",
            "",
        ),
        (
            "open https://www.amazon.in/deals",
            "https://www.amazon.in/deals",
            "explicit-url",
            "",
        ),
        (
            "open a browser and go to Amazon",
            "https://www.amazon.in/",
            "india-home-page",
            "",
        ),
        (
            "open Amazon and search for USB C cable",
            "https://www.amazon.in/s?k=usb+c+cable",
            "amazon-india-search",
            "usb c cable",
        ),
        (
            "open Amazon and inside Amazon search for USB C cable",
            "https://www.amazon.in/s?k=usb+c+cable",
            "amazon-india-search",
            "usb c cable",
        ),
        (
            "open Amazon, then search for USB C cable",
            "https://www.amazon.in/s?k=usb+c+cable",
            "amazon-india-search",
            "usb c cable",
        ),
        (
            "search Amazon for running shoes",
            "https://www.amazon.in/s?k=running+shoes",
            "amazon-india-search",
            "running shoes",
        ),
        (
            "search for running shoes inside Amazon",
            "https://www.amazon.in/s?k=running+shoes",
            "amazon-india-search",
            "running shoes",
        ),
        (
            "open browser and search for weather in Guwahati",
            "https://www.bing.com/search?q=weather+in+guwahati&cc=IN&setlang=en-IN",
            "india-web-search",
            "weather in guwahati",
        ),
        ("github", "https://github.com/", "india-home-page", ""),
        ("example.org/guide", "https://example.org/guide", "website", ""),
        ("example.org:8443/guide", "https://example.org:8443/guide", "website", ""),
        (
            "https://www.amazon.com/s?k=explicit",
            "https://www.amazon.com/s?k=explicit",
            "explicit-url",
            "",
        ),
    ],
)
def test_natural_destinations_are_resolved_for_india(
    instruction: str,
    expected_url: str,
    expected_kind: str,
    expected_query: str,
) -> None:
    resolved = BrowserController.resolve_destination(instruction)
    assert resolved == {
        "url": expected_url,
        "kind": expected_kind,
        "query": expected_query,
    }


@pytest.mark.parametrize("destination", ["", "file:///C:/secret.txt", "javascript:alert(1)"])
def test_invalid_or_non_web_destinations_are_rejected(destination: str) -> None:
    with pytest.raises(ValueError):
        BrowserController.resolve_destination(destination)


class FakeResponse:
    status = 200


class FakeLocator:
    def __init__(self, *, fail_fill: bool = False) -> None:
        self.fail_fill = fail_fill
        self.calls: list[tuple] = []

    async def count(self) -> int:
        return 1

    async def scroll_into_view_if_needed(self, **kwargs) -> None:
        self.calls.append(("scroll", kwargs))

    async def click(self, **kwargs) -> None:
        self.calls.append(("click", kwargs))

    async def fill(self, text: str, **kwargs) -> None:
        self.calls.append(("fill", text, kwargs))
        if self.fail_fill:
            raise RuntimeError("custom textbox")

    async def press(self, key: str) -> None:
        self.calls.append(("press", key))

    async def type(self, text: str, **kwargs) -> None:
        self.calls.append(("type", text, kwargs))


class FakePage:
    def __init__(self, *, fail_navigation: bool = False, usable_after_failure: bool = True) -> None:
        self.url = "about:blank"
        self.fail_navigation = fail_navigation
        self.usable_after_failure = usable_after_failure
        self.goto_calls: list[tuple] = []
        self.locator_instance = FakeLocator()

    async def goto(self, url: str, **kwargs):
        self.goto_calls.append((url, kwargs))
        if self.fail_navigation:
            if self.usable_after_failure:
                self.url = url
            raise TimeoutError("busy page")
        self.url = url
        return FakeResponse()

    async def bring_to_front(self) -> None:
        return None

    async def title(self) -> str:
        return "Visible test page"

    async def wait_for_load_state(self, *args, **kwargs) -> None:
        return None

    async def wait_for_timeout(self, milliseconds: int) -> None:
        return None

    async def evaluate(self, script: str, arguments: dict):
        snapshot_id = arguments["snapshotId"]
        return {
            "text": "Page body",
            "controls": [
                {
                    "ref": f"s{snapshot_id}-e1",
                    "tag": "input",
                    "role": "",
                    "type": "search",
                    "name": "Search",
                    "text": "Search Amazon.in",
                    "href": "",
                    "bounds": {"x": 1, "y": 2, "width": 100, "height": 20},
                }
            ],
        }

    def locator(self, selector: str) -> FakeLocator:
        return self.locator_instance


class RedirectingFakePage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.evaluate_attempts = 0

    async def evaluate(self, script: str, arguments: dict):
        self.evaluate_attempts += 1
        if self.evaluate_attempts == 1:
            raise RuntimeError("Execution context was destroyed because of a navigation")
        return await super().evaluate(script, arguments)


class HydratingFakePage(FakePage):
    def __init__(self) -> None:
        super().__init__()
        self.evaluate_attempts = 0

    async def evaluate(self, script: str, arguments: dict):
        self.evaluate_attempts += 1
        if self.evaluate_attempts < 3:
            return {"text": "", "controls": []}
        return await super().evaluate(script, arguments)


class ManyControlsFakePage(FakePage):
    async def evaluate(self, script: str, arguments: dict):
        snapshot_id = arguments["snapshotId"]
        return {
            "text": "Large retail page",
            "controls": [
                {
                    "ref": f"s{snapshot_id}-e{index + 1}",
                    "tag": "a",
                    "role": "link",
                    "type": "",
                    "name": f"Product {index + 1}",
                    "text": f"Product {index + 1}",
                    "href": "https://example.test/product/" + ("x" * 500),
                    "bounds": {"x": 1, "y": 2, "width": 100, "height": 20},
                }
                for index in range(140)
            ],
        }


class FakeBrowserController(BrowserController):
    def __init__(self, page: FakePage) -> None:
        super().__init__(Path("fake-browser-profile"))
        self.fake_page = page

    async def _ensure_page(self):
        return self.fake_page


@pytest.mark.asyncio
async def test_navigation_opens_visible_isolated_amazon_india_search() -> None:
    page = FakePage()
    controller = FakeBrowserController(page)

    result = await controller.navigate("open Amazon and search for mechanical keyboard")

    assert page.goto_calls == [
        (
            "https://www.amazon.in/s?k=mechanical+keyboard",
            {"wait_until": "domcontentloaded", "timeout": 45_000},
        )
    ]
    assert result["ok"] is True
    assert result["visible"] is True
    assert result["isolated_profile"] is True
    assert result["resolved_as"] == "amazon-india-search"
    assert result["query"] == "mechanical keyboard"
    assert result["url"] == "https://www.amazon.in/s?k=mechanical+keyboard"
    assert "snapshot" in result["next_step"].lower()


@pytest.mark.asyncio
async def test_slow_but_visible_page_is_not_reported_as_false_failure() -> None:
    controller = FakeBrowserController(FakePage(fail_navigation=True))

    result = await controller.navigate("Amazon")

    assert result["ok"] is True
    assert result["url"] == "https://www.amazon.in/"
    assert "TimeoutError" in result["warning"]


@pytest.mark.asyncio
async def test_navigation_failure_before_a_page_opens_has_clear_error() -> None:
    controller = FakeBrowserController(
        FakePage(fail_navigation=True, usable_after_failure=False)
    )

    with pytest.raises(RuntimeError, match="Ren Browser could not open"):
        await controller.navigate("Amazon")


@pytest.mark.asyncio
async def test_navigation_does_not_mistake_an_old_page_for_the_requested_page() -> None:
    page = FakePage(fail_navigation=True, usable_after_failure=False)
    page.url = "https://example.org/old-page"
    controller = FakeBrowserController(page)

    with pytest.raises(RuntimeError, match="Ren Browser could not open"):
        await controller.navigate("Amazon")


@pytest.mark.asyncio
async def test_snapshot_references_expire_monotonically() -> None:
    controller = FakeBrowserController(FakePage())

    first = await controller.snapshot()
    second = await controller.snapshot()

    assert first["elements"][0]["ref"] == "s1-e1"
    assert second["elements"][0]["ref"] == "s2-e1"
    with pytest.raises(LookupError, match="stale"):
        controller._current_ref("s1-e1")
    assert controller._current_ref("s2-e1") == "s2-e1"

    clicked = await controller.click("s2-e1")
    assert clicked["ok"] is True
    with pytest.raises(LookupError, match="stale"):
        await controller.click("s2-e1")


@pytest.mark.asyncio
async def test_snapshot_retries_a_client_side_redirect() -> None:
    page = RedirectingFakePage()
    controller = FakeBrowserController(page)

    snapshot = await controller.snapshot()

    assert page.evaluate_attempts == 2
    assert snapshot["text"] == "Page body"
    assert snapshot["elements"][0]["ref"] == "s1-e1"


@pytest.mark.asyncio
async def test_snapshot_waits_for_a_hydrating_page_body() -> None:
    page = HydratingFakePage()
    controller = FakeBrowserController(page)

    snapshot = await controller.snapshot()

    assert page.evaluate_attempts == 3
    assert snapshot["text"] == "Page body"
    assert snapshot["element_count"] == 1


@pytest.mark.asyncio
async def test_snapshot_output_is_bounded_for_large_retail_pages() -> None:
    controller = FakeBrowserController(ManyControlsFakePage())

    snapshot = await controller.snapshot(max_text_chars=9_000, max_elements=12)

    assert snapshot["element_limit"] == 12
    assert snapshot["element_count"] == 12
    assert len(snapshot["elements"]) == 12


@pytest.mark.asyncio
async def test_custom_search_box_uses_keyboard_fallback_and_submits() -> None:
    page = FakePage()
    page.locator_instance = FakeLocator(fail_fill=True)
    controller = FakeBrowserController(page)
    snapshot = await controller.snapshot()
    ref = snapshot["elements"][0]["ref"]

    result = await controller.type_text(ref, "wireless headphones", submit=True)

    call_names = [call[0] for call in page.locator_instance.calls]
    assert call_names == ["scroll", "fill", "click", "press", "type", "press"]
    assert page.locator_instance.calls[-1] == ("press", "Enter")
    assert result["submitted"] is True
    assert result["characters"] == len("wireless headphones")
    with pytest.raises(LookupError, match="stale"):
        controller._current_ref(ref)


@pytest.mark.asyncio
async def test_typing_without_submit_still_requires_a_fresh_snapshot() -> None:
    controller = FakeBrowserController(FakePage())
    snapshot = await controller.snapshot()
    ref = snapshot["elements"][0]["ref"]

    result = await controller.type_text(ref, "headphones", submit=False)

    assert result["submitted"] is False
    assert "fresh browser snapshot" in result["next_step"].lower()
    with pytest.raises(LookupError, match="stale"):
        controller._current_ref(ref)
