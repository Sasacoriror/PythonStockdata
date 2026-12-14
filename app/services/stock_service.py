from typing import Any

import pandas as pd
from fastapi import HTTPException

from .common import (
    _download_prices, _get_info, _percentage_change, _price_on_or_before,
    _price_series, _ticker, safe,
)
from .analyst_service import getAnalystRecommendations


def getStockData(symbol: str) -> dict[str, Any]:
    normalized = symbol.strip().upper()

    try:
        ticker = _ticker(normalized)
        info = _get_info(ticker)

        current = info.get("currentPrice") or info.get("regularMarketPrice")
        mean_target = info.get("targetMeanPrice")

        metrics = {
            "symbol": safe(info.get("symbol") or normalized),
            "market_cap": safe(info.get("marketCap")),
            "trailing_eps": safe(info.get("trailingEps")),
            "forward_eps": safe(info.get("forwardEps")),
            "pe_ratio": safe(info.get("trailingPE")),
            "forward_pe": safe(info.get("forwardPE")),
            "beta": safe(info.get("beta")),
            "price": safe(current),
            "currency": safe(info.get("currency")),
        }

        upside = None

        if current is not None and mean_target is not None:
            if float(current) != 0:
                upside = (
                    (float(mean_target) - float(current))
                    / float(current) * 100
                )

        # Retrieve analyst recommendation breakdown
        recommendations = getAnalystRecommendations(ticker)

        targets = {
            "symbol": normalized,
            "current_price": safe(current),
            "target_mean": safe(mean_target),
            "target_low": safe(info.get("targetLowPrice")),
            "target_high": safe(info.get("targetHighPrice")),
            "analyst_count": safe(info.get("numberOfAnalystOpinions")),
            "recommendation_mean": safe(info.get("recommendationMean")),
            "recommendation_key": safe(info.get("recommendationKey")),
            "implied_upside_pct": safe(
                round(upside, 2) if upside is not None else None
            ),

            # Analyst recommendation breakdown
            "recommendations": recommendations,
        }

        downloaded = _download_prices(normalized)
        prices = _price_series(downloaded)

        if len(prices) < 2:
            raise HTTPException(
                status_code=404,
                detail=f"Not enough historical price data for {normalized}"
            )

        today_price = float(prices.iloc[-1])
        today_date = pd.Timestamp(prices.index[-1])

        def change_from_position(offset: int):
            if len(prices) <= offset:
                return None

            return _percentage_change(
                today_price,
                float(prices.iloc[-(offset + 1)])
            )

        price_changes = {
            "one_Day": safe(change_from_position(1)),
            "five_Day": safe(change_from_position(5)),
            "one_Month": safe(change_from_position(21)),
            "six_Month": safe(change_from_position(126)),
            "year_To_Date": safe(_percentage_change(
                today_price,
                _price_on_or_before(
                    prices,
                    pd.Timestamp(
                        year=today_date.year,
                        month=1,
                        day=1
                    )
                )
            )),
            "one_Year": safe(_percentage_change(
                today_price,
                _price_on_or_before(
                    prices,
                    today_date - pd.DateOffset(years=1)
                )
            )),
            "three_Year": safe(_percentage_change(
                today_price,
                _price_on_or_before(
                    prices,
                    today_date - pd.DateOffset(years=3)
                )
            )),
            "five_Year": safe(_percentage_change(
                today_price,
                _price_on_or_before(
                    prices,
                    today_date - pd.DateOffset(years=5)
                )
            )),
            "ten_Year": safe(_percentage_change(
                today_price,
                _price_on_or_before(
                    prices,
                    today_date - pd.DateOffset(years=10)
                )
            )),
        }

        return {
            "Metrics": metrics,
            "Target": targets,
            "priceChangePercentage": price_changes,
        }

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Stock data retrieval failed: {exc}"
        )


def getStockInfo(symbol: str) -> dict[str, Any]:
    ticker = _ticker(symbol)
    info = _get_info(ticker)

    fields = [
        "symbol",
        "longName",
        "shortName",
        "sector",
        "industry",
        "website",
        "country",
        "currency",
        "exchange",
        "quoteType",
        "marketCap",
        "fullTimeEmployees",
        "longBusinessSummary",
        "city",
        "state",
        "address1",
        "phone",
    ]

    return {
        "ticker": symbol.upper(),
        "company_info": {
            field: safe(info.get(field))
            for field in fields
        },
        "data_source": "Yahoo Finance via yfinance",
    }


