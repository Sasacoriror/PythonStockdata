from yfinance import Search

from .common import ttl_cache


# --------------------------------------------------
# Search stocks through Yahoo Finance
# --------------------------------------------------

@ttl_cache(ttl_seconds=3600, maxsize=500)
def search_stocks(
    query: str,
    limit: int = 15
) -> dict:

    query = query.strip().upper()

    if not query:
        return {
            "query": query,
            "total_matches": 0,
            "results": []
        }

    try:
        search = Search(
            query,
            max_results=250,
            news_count=0,
            lists_count=0,
            include_cb=False,
            include_nav_links=False,
            include_research=False,
            enable_fuzzy_query=False
        )

        matches = {}

        for quote in search.quotes:

            symbol = quote.get("symbol", "").upper()

            company_name = (
                quote.get("longname")
                or quote.get("shortname")
                or ""
            ).upper()

            if not (
                symbol.startswith(query)
                or company_name.startswith(query)
            ):
                continue

            if quote.get("quoteType") != "EQUITY":
                continue

            if symbol in matches:
                continue

            matches[symbol] = {
                "symbol": symbol,
                "name": (
                    quote.get("longname")
                    or quote.get("shortname")
                    or symbol
                ),
                "exchange": quote.get("exchange")
            }

        results = sorted(
            matches.values(),
            key=lambda stock: stock["symbol"]
        )

        return {
            "query": query,
            "total_matches": len(results),
            "results": results[:limit]
        }

    except Exception as error:

        print(f"Yahoo Finance search error: {error}")

        return {
            "query": query,
            "total_matches": 0,
            "results": [],
            "error": "Stock search is currently unavailable"
        }