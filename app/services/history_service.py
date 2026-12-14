from typing import Any, Literal

import pandas as pd
from fastapi import HTTPException

from .common import (
    _download_prices, _ticker, safe, ttl_cache,
)


def getPriceHistory(
    symbol: str,
    period: str = "5y",
    interval: str = "1d"
) -> dict[str, Any]:

    ticker = _ticker(symbol)

    allowed_periods = {
        "1d", "5d", "1mo", "3mo", "6mo",
        "1y", "2y", "5y", "10y", "ytd", "max"
    }

    allowed_intervals = {
        "1m", "2m", "5m", "15m", "30m",
        "60m", "90m", "1h", "1d", "5d",
        "1wk", "1mo", "3mo"
    }

    if period not in allowed_periods:
        raise HTTPException(
            status_code=400,
            detail="Unsupported historical price period"
        )

    if interval not in allowed_intervals:
        raise HTTPException(
            status_code=400,
            detail="Unsupported historical price interval"
        )

    try:
        downloaded = _download_prices(
            ticker.ticker,
            period=period,
            interval=interval
        )

        if downloaded.empty:
            raise HTTPException(
                status_code=404,
                detail=f"No historical prices found for {symbol.upper()}"
            )

        # Normalize yfinance MultiIndex columns.
        if isinstance(downloaded.columns, pd.MultiIndex):
            downloaded.columns = downloaded.columns.get_level_values(0)

        records = []

        for timestamp, row in downloaded.iterrows():
            records.append({
                "date": safe(pd.Timestamp(timestamp)),
                "open": safe(row.get("Open")),
                "high": safe(row.get("High")),
                "low": safe(row.get("Low")),
                "close": safe(row.get("Close")),
                "adjusted_close": safe(row.get("Adj Close")),
                "volume": safe(row.get("Volume")),
            })

        return {
            "ticker": symbol.upper(),
            "period": period,
            "interval": interval,
            "count": len(records),
            "prices": records,
            "data_source": "Yahoo Finance via yfinance",
        }

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve price history: {exc}"
        )


@ttl_cache(ttl_seconds=12 * 60 * 60)
def getHistoricalDividendYield(
    symbol: str,
    years: int = 5,
    interval: str = "1mo"
) -> dict[str, Any]:

    try:
        ticker = _ticker(symbol)

        if interval not in ("1mo", "1wk"):
            raise HTTPException(
                status_code=400,
                detail="Interval must be 1mo or 1wk"
            )

        # Retrieve daily historical prices
        history = ticker.history(
            period=f"{years}y",
            interval="1d",
            auto_adjust=False
        )

        if history.empty:
            raise HTTPException(
                status_code=404,
                detail=f"No price history found for {symbol}"
            )

        dividends = ticker.dividends

        if dividends is None or dividends.empty:
            raise HTTPException(
                status_code=404,
                detail=f"No dividend history found for {symbol}"
            )

        prices = history["Close"].dropna().copy()
        dividends = dividends.dropna().copy()

        # Normalize dates to avoid timezone comparison problems
        if prices.index.tz is not None:
            prices.index = prices.index.tz_localize(None)

        if dividends.index.tz is not None:
            dividends.index = dividends.index.tz_localize(None)

        prices.index = prices.index.normalize()
        dividends.index = dividends.index.normalize()

        prices = prices.sort_index()
        dividends = dividends.sort_index()

        # Select weekly or monthly closing prices
        if interval == "1mo":
            sampled_prices = prices.resample("ME").last().dropna()

        else:
            sampled_prices = prices.resample("W-FRI").last().dropna()

        results = []

        for date, price in sampled_prices.items():

            if price <= 0:
                continue

            # Only use dividends available on or before this date
            historical_dividends = dividends[
                dividends.index <= date
            ]

            # ------------------------------------------
            # 1. Trailing twelve-month dividend yield
            # ------------------------------------------

            start_date = date - pd.DateOffset(years=1)

            ttm_dividends = historical_dividends[
                historical_dividends.index > start_date
            ].sum()

            ttm_yield = (
                float(ttm_dividends) / float(price)
            ) * 100

            # ------------------------------------------
            # 2. Historical annualized dividend yield
            # ------------------------------------------

            # Use up to the previous 3 years of dividend
            # dates to estimate payment frequency.
            frequency_start = date - pd.DateOffset(years=3)

            recent_dividends = historical_dividends[
                historical_dividends.index >= frequency_start
            ]

            annualized_dividend = None
            annualized_yield = None
            dividend_frequency = None

            # Need at least 3 payment dates to estimate
            # frequency using at least 2 intervals.
            if len(recent_dividends) >= 3:

                recent_dates = recent_dividends.index[-6:]

                intervals = [
                    (recent_dates[i] - recent_dates[i - 1]).days
                    for i in range(1, len(recent_dates))
                ]

                average_interval = float(
                    pd.Series(intervals).median()
                )

                # Estimate annual payment frequency
                if 25 <= average_interval <= 40:
                    payments_per_year = 12
                    dividend_frequency = "monthly"

                elif 70 <= average_interval <= 110:
                    payments_per_year = 4
                    dividend_frequency = "quarterly"

                elif 140 <= average_interval <= 220:
                    payments_per_year = 2
                    dividend_frequency = "semi-annual"

                elif 300 <= average_interval <= 430:
                    payments_per_year = 1
                    dividend_frequency = "annual"

                else:
                    payments_per_year = None

                if payments_per_year is not None:

                    latest_dividend = float(
                        recent_dividends.iloc[-1]
                    )

                    annualized_dividend = (
                        latest_dividend * payments_per_year
                    )

                    annualized_yield = (
                        annualized_dividend / float(price)
                    ) * 100

            # ------------------------------------------
            # 3. Build response
            # ------------------------------------------

            results.append({
                "date": date.strftime("%Y-%m-%d"),
                "price": safe(round(float(price), 2)),

                "ttm_dividend": safe(
                    round(float(ttm_dividends), 4)
                ),
                "ttm_dividend_yield": safe(
                    round(float(ttm_yield), 4)
                ),

                "annualized_dividend": safe(
                    round(annualized_dividend, 4)
                    if annualized_dividend is not None
                    else None
                ),
                "annualized_dividend_yield": safe(
                    round(annualized_yield, 4)
                    if annualized_yield is not None
                    else None
                )
            })

        return {
            "symbol": symbol.upper(),
            "period": f"{years}y",
            "interval": interval,
            "calculations": [
                "Trailing twelve-month dividend yield",
                "Historical annualized dividend yield"
            ],
            "data": results
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Historical dividend yield retrieval failed: {exc}"
        )


