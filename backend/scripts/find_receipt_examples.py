"""Поиск публичной документации и демонстрационных чеков для интеграций ОФД."""

import argparse
import json
import os
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx

SEARCH_API = "https://api.search.brave.com/res/v1/web/search"
PORTALS = {
    "kaspi": ("guide.kaspi.kz",),
    "ttc": ("ofd.ttc.kz", "ofd1.kz"),
    "webkassa": ("promo.webkassa.kz", "my.webkassa.kz"),
    "kazakhtelecom": ("oofd.kz",),
}
TOPICS = ('"фискальный чек" пример QR', 'чек QR документация API', 'чек руководство filetype:pdf')


def build_queries(operator: str) -> list[str]:
    return [f"site:{host} {topic}" for host in PORTALS[operator] for topic in TOPICS]


def collect_links(client: httpx.Client, operator: str, key: str, count: int) -> list[str]:
    links = set()
    for query in build_queries(operator):
        response = client.get(
            SEARCH_API,
            headers={"X-Subscription-Token": key},
            params={"q": query, "count": count, "safesearch": "strict", "search_lang": "ru"},
        )
        response.raise_for_status()
        for result in response.json().get("web", {}).get("results", []):
            try:
                url = urlsplit(result.get("url", ""))
                if url.scheme != "https" or url.netloc.lower() not in PORTALS[operator]:
                    continue
            except ValueError:
                continue
            links.add(urlunsplit((url.scheme, url.netloc, url.path, "", "")))
    return sorted(links)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operator", choices=PORTALS)
    parser.add_argument("--links", action="store_true", help="вывести ссылки на поиск без API-ключа")
    parser.add_argument("--count", type=int, choices=range(1, 21), default=5, metavar="1–20")
    args = parser.parse_args()

    if args.links:
        for query in build_queries(args.operator):
            print("https://search.brave.com/search?" + urlencode({"q": query}))
        return

    key = os.environ.get("BRAVE_SEARCH_API_KEY")
    if not key:
        parser.error("задайте BRAVE_SEARCH_API_KEY или используйте --links")
    try:
        with httpx.Client(timeout=15) as client:
            links = collect_links(client, args.operator, key, args.count)
    except httpx.HTTPStatusError as error:
        parser.exit(1, f"Поиск завершился ошибкой HTTP {error.response.status_code}.\n")
    except (httpx.RequestError, ValueError):
        parser.exit(1, "Сервис поиска недоступен или вернул некорректный ответ.\n")
    print(json.dumps({"operator": args.operator, "links": links}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
