import httpx

from scripts.find_receipt_examples import SEARCH_API, build_queries, collect_links


def test_search_keeps_unique_official_links_without_query_strings():
    sent = []

    def search(request: httpx.Request) -> httpx.Response:
        assert str(request.url.copy_with(query=None)) == SEARCH_API
        assert request.headers["X-Subscription-Token"] == "test-key"
        sent.append(request.url.params["q"])
        return httpx.Response(200, json={"web": {"results": [
            {"url": "https://guide.kaspi.kz/example?ticket=example"},
            {"url": "https://guide.kaspi.kz/example#details"},
            {"url": "https://guide.kaspi.kz.example.com/other"},
            {"url": "https://guide.kaspi.kz@example.com/other"},
        ]}})

    with httpx.Client(transport=httpx.MockTransport(search)) as client:
        links = collect_links(client, "kaspi", "test-key", count=5)

    assert sent == build_queries("kaspi")
    assert links == ["https://guide.kaspi.kz/example"]
