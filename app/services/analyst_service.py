from typing import Any

from .common import _ticker, _get_info, safe


def getAnalystRecommendations(ticker):
    """
    Returns the latest analyst recommendation counts from yfinance.
    """
    empty_result = {
        "period": None,
        "strong_buy": None,
        "buy": None,
        "hold": None,
        "sell": None,
        "strong_sell": None,
        "total_recommendations": None,
    }

    try:
        recommendations = ticker.get_recommendations()

        if recommendations is None or recommendations.empty:
            return empty_result

        # Prefer the current month's recommendation data.
        if "period" in recommendations.columns:
            current = recommendations[
                recommendations["period"].astype(str) == "0m"
            ]

            row = current.iloc[0] if not current.empty else recommendations.iloc[0]
        else:
            row = recommendations.iloc[0]

        def get_count(column):
            value = row.get(column)

            if value is None or pd.isna(value):
                return 0

            return int(value)

        result = {
            "period": str(row.get("period", "latest")),
            "strong_buy": get_count("strongBuy"),
            "buy": get_count("buy"),
            "hold": get_count("hold"),
            "sell": get_count("sell"),
            "strong_sell": get_count("strongSell"),
        }

        result["total_recommendations"] = sum(
            result[key]
            for key in [
                "strong_buy",
                "buy",
                "hold",
                "sell",
                "strong_sell",
            ]
        )

        return result

    except Exception:
        return empty_result


