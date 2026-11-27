"""Quick Start's web option (2026-11-27): companies found by Brave searches, anywhere in the world, kept only when the
result is a business's own website, and what a run with no Apify at all asks of its settings."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest

from dependencies import get_company_repo, get_optional_brave, get_provider_call_repo
from main import app
from services.websearch import BraveSearch, Hit, SearchError, companies_from_hits
from tests.conftest import WORKSPACE_ID
from tests.test_pipeline_api import FakeCompanies
from tests.test_stakeholders_api import FakeCalls

WS = {"X-Workspace-Id": str(WORKSPACE_ID)}

# What Brave answered for "screen printing Karachi" on 2026-11-27: two shops, a shop whose name is the second part of
# its title, a Facebook page and a directory's top-10 list.
KARACHI = [
    Hit("https://shakilprint.com/", "ShakilPrint | Screen Printing & Custom Apparel Experts", ""),
    Hit("https://www.facebook.com/lakhaniscreenprinting/", "Lakhani screen printing and supplies | Karachi | Facebook", ""),
    Hit("https://maprinters.co/", "MA Printers – Shirts and Custom Printing Services in Karachi", ""),
    Hit("https://www.nextgraphics.pk/screen-printing/", "Screen Printing – Next Graphics", ""),
    Hit("https://www.businesslist.pk/category/screen-printing/city:karachi", "Top 10 Screen Printing Companies in Karachi, Pakistan", ""),
]


def test_only_a_businesss_own_website_is_kept_and_named_from_its_title() -> None:
    found = companies_from_hits(KARACHI)
    assert [(c.name, c.domain) for c in found] == [
        ("ShakilPrint", "shakilprint.com"), ("MA Printers", "maprinters.co"), ("Next Graphics", "nextgraphics.pk"),
    ]  # fmt: skip


def test_results_that_are_lists_platforms_or_repeats_are_skipped() -> None:
    hits = [
        Hit("https://example.com/", "Top 10 printers", ""), Hit("https://inkco.com/", "Ink Co", ""),
        Hit("https://inkco.com/about", "About | Ink Co", ""),  # the same domain again
        Hit("https://blog.printers.com/blog/tips", "Printing tips", ""), Hit("https://yelp.com/biz/ink-co", "Ink Co - Yelp", ""),
        Hit("https://inkco.wixsite.com/shop", "Ink Co", ""),  # a platform's sub-site is not its own domain
        Hit("https://www.shop.long-company-name.co.uk/", "Welcome to our amazing store where we sell many wonderful things to everyone everywhere", ""),
    ]  # fmt: skip
    found = companies_from_hits(hits)
    assert [c.domain for c in found] == ["inkco.com", "long-company-name.co.uk"]
    assert found[1].name == "Long Company Name"  # a title too long to be a name falls back to the domain's


def test_brave_pages_with_offset_and_can_search_any_country() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"web": {"results": [{"url": "https://inkco.com/", "title": "Ink Co", "description": ""}]}})

    brave = BraveSearch("key", pause=0, transport=httpx.MockTransport(handler))
    asyncio.run(brave.search("screen printing Karachi", 20, page=2, country="ALL"))
    asyncio.run(brave.search("Ink Co Austin"))
    assert seen[0]["offset"] == "2" and seen[0]["country"] == "ALL" and seen[0]["count"] == "20"
    assert "offset" not in seen[1] and seen[1]["country"] == "us"  # what it did before: unchanged


class WebCompanies(FakeCompanies):
    async def known_keys(self, ws):
        return {("domain", r.domain) for r in self.rows.values() if r.domain}

    async def add_web(self, ws, icp_id, found):
        ids, dupes, known = [], 0, await self.known_keys(ws)
        for c in found:
            if ("domain", c.domain) in known:
                dupes += 1
                continue
            ids.append(self._row(source="web", name=c.name, domain=c.domain, website_url=f"https://{c.domain}", status="found").id)
            known.add(("domain", c.domain))
        return ids, dupes


class Calls(FakeCalls):
    used = 0

    async def used_this_month(self, provider):
        return self.used


class FakeBrave:
    def __init__(self, pages=None, error: SearchError | None = None) -> None:
        self.pages, self.error, self.asked = pages or {}, error, []

    async def search(self, query, limit=10, page=0, country="us"):
        self.asked.append((query, page, country))
        if self.error and len(self.asked) > 1:
            raise self.error
        return self.pages.get((query, page), [])


@pytest.fixture
def web(client):
    repo, calls = WebCompanies(), Calls()
    app.dependency_overrides |= {get_company_repo: lambda: repo, get_provider_call_repo: lambda: calls}
    return SimpleNamespace(repo=repo, calls=calls)


def find_web(client, **body):
    from tests.conftest import ICP_ID

    return client.post("/api/v1/pipeline/find-web", json={"icpId": str(ICP_ID), "searchTerms": ["screen printing"], **body}, headers=WS)


def test_it_finds_companies_anywhere_and_counts_the_searches(client, web) -> None:
    brave = FakeBrave({("screen printing Karachi", 0): KARACHI})
    app.dependency_overrides[get_optional_brave] = lambda: brave
    r = find_web(client, places=["Karachi"], maxSearches=3)
    assert r.status_code == 200, r.text
    body = r.json()
    # Page 1 answers nothing, so the search stops there instead of spending the third.
    assert (body["found"], body["added"], body["duplicates"], body["searches"]) == (3, 3, 0, 2)
    assert sorted(c.name for c in web.repo.rows.values()) == ["MA Printers", "Next Graphics", "ShakilPrint"]
    assert all(c.source == "web" and c.status == "found" for c in web.repo.rows.values())
    assert ("brave", "web/search", "succeeded") in web.calls.records and web.calls.details[-1]["credits"] == 2
    # Not narrowed to the US, and no Apify anywhere.
    assert {a[2] for a in brave.asked} == {"ALL"}


def test_companies_already_here_are_left_alone(client, web) -> None:
    web.repo._row(source="google_maps", name="MA Printers", domain="maprinters.co")
    app.dependency_overrides[get_optional_brave] = lambda: FakeBrave({("screen printing", 0): KARACHI})
    body = find_web(client, maxSearches=1).json()
    assert (body["found"], body["added"], body["duplicates"]) == (3, 2, 1)


def test_every_search_gets_a_page_before_any_gets_the_next_and_dry_ones_stop(client, web) -> None:
    pages = {("a", 0): KARACHI[:1], ("a", 1): KARACHI[2:3]}
    brave = FakeBrave(pages)
    app.dependency_overrides[get_optional_brave] = lambda: brave
    body = find_web(client, searchTerms=["a", "b"], maxSearches=20).json()
    assert brave.asked == [("a", 0, "ALL"), ("b", 0, "ALL"), ("a", 1, "ALL"), ("a", 2, "ALL")]  # b answered nothing: not asked again
    assert (body["searches"], body["added"]) == (4, 2)


def test_it_never_uses_more_than_the_runs_searches_or_the_months_free_ones(client, web) -> None:
    app.dependency_overrides[get_optional_brave] = lambda: FakeBrave({("screen printing", p): KARACHI for p in range(5)})
    assert find_web(client, maxSearches=2).json()["searches"] == 2
    web.calls.used = 999  # one of the month's 1,000 free searches is left
    body = find_web(client, maxSearches=10).json()
    assert body["searches"] == 1 and "Only 1 of this month's 1,000" in body["notes"][0]
    web.calls.used = 1000
    out = find_web(client, maxSearches=10).json()
    assert out["searches"] == 0 and out["error"] == "This month's 1,000 free web searches are used up."


def test_a_refusal_keeps_what_was_found_before_it(client, web) -> None:
    pages = {("screen printing", 0): KARACHI}
    err = SearchError("Brave Search refused more searches (its limit or credit is used up). Choose Google (Apify) for web search on the next run.")
    app.dependency_overrides[get_optional_brave] = lambda: FakeBrave(pages, error=err)
    body = find_web(client, searchTerms=["screen printing", "dtf"], maxSearches=10).json()
    assert body["added"] == 3 and body["notes"] == ["Brave Search refused more searches (its limit or credit is used up)."]
    assert body["error"] is None  # something was found: the run goes on


def test_no_brave_key_says_so(client, web) -> None:
    app.dependency_overrides[get_optional_brave] = lambda: None
    r = find_web(client)
    assert r.status_code == 503 and "BRAVE_API_KEY" in r.json()["detail"]
