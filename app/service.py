from __future__ import annotations

from functools import wraps
from threading import RLock
from copy import deepcopy
from cachetools import TTLCache



import math
import re
from datetime import date, datetime
from numbers import Number
from typing import Any

import pandas as pd
import numpy as np
import yfinance as yf
from fastapi import HTTPException



def ttl_cache(ttl_seconds: int, maxsize: int = 512):

    def decorator(func):

        cache = TTLCache(
            maxsize=maxsize,
            ttl=ttl_seconds
        )

        lock = RLock()

        @wraps(func)
        def wrapper(*args, **kwargs):

            # Build a consistent cache key
            key = (
                func.__name__,
                args,
                tuple(sorted(kwargs.items()))
            )

            # Check whether a valid cached result exists
            with lock:
                try:
                    cached_result = cache[key]
                    return deepcopy(cached_result)

                except KeyError:
                    pass

            # Execute the original function if not cached
            result = func(*args, **kwargs)

            # Cache successful results only
            with lock:
                cache[key] = deepcopy(result)

            return deepcopy(result)

        # Allow manual cache clearing
        wrapper.cache_clear = cache.clear

        return wrapper

    return decorator



# --------------------------------------------------
# General helpers
# --------------------------------------------------

def safe(value: Any) -> Any:
    """Convert pandas/numpy values into JSON-safe Python values."""

    if value is None:
        return None

    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()

    if isinstance(value, dict):
        return {str(k): safe(v) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [safe(v) for v in value]

    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass

    if value is None or value is pd.NA:
        return None

    if isinstance(value, Number):
        try:
            number = float(value)
            if not math.isfinite(number):
                return None
            return int(value) if isinstance(value, int) else number
        except (ValueError, TypeError, OverflowError):
            return None

    try:
        missing = pd.isna(value)
        if isinstance(missing, bool) and missing:
            return None
    except (ValueError, TypeError):
        pass

    return value


def _ticker(symbol: str) -> yf.Ticker:
    """Validate and initialize a Yahoo Finance ticker."""

    normalized = symbol.strip().upper()

    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.^=-]{0,19}", normalized):
        raise HTTPException(
            status_code=400,
            detail="Invalid ticker symbol"
        )

    try:
        return yf.Ticker(normalized)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not initialize ticker: {exc}"
        )


def _get_info(stock: yf.Ticker) -> dict:
    try:
        return stock.info or {}
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve stock information: {exc}"
        )


def _price_series(downloaded: pd.DataFrame) -> pd.Series:
    """Extract a closing price series from yfinance download results."""

    if downloaded is None or downloaded.empty:
        return pd.Series(dtype="float64")

    for column in ("Close", "Adj Close"):
        if isinstance(downloaded.columns, pd.MultiIndex):
            for col in downloaded.columns:
                if column in col:
                    result = downloaded[col]
                    if isinstance(result, pd.DataFrame):
                        result = result.iloc[:, 0]
                    return result.dropna().sort_index()

        elif column in downloaded.columns:
            result = downloaded[column]
            if isinstance(result, pd.DataFrame):
                result = result.iloc[:, 0]
            return result.dropna().sort_index()

    return pd.Series(dtype="float64")


def _download_prices(
    symbol: str,
    period: str = "max",
    interval: str = "1d"
) -> pd.DataFrame:
    try:
        return yf.download(
            symbol,
            period=period,
            interval=interval,
            auto_adjust=False,
            progress=False,
            threads=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not download historical prices: {exc}"
        )


def _price_on_or_before(
    prices: pd.Series,
    target: pd.Timestamp
) -> float | None:
    available = prices.loc[prices.index <= target]

    if available.empty:
        return None

    return float(available.iloc[-1])


def _percentage_change(
    current: float,
    previous: float | None
) -> float | None:

    if previous is None or previous == 0:
        return None

    return round((current - previous) / previous * 100, 2)


# --------------------------------------------------
# Financial statement helpers
# --------------------------------------------------

def _find_row(
    dataframe: pd.DataFrame,
    candidates: list[str]
) -> pd.Series | None:
    """Find a financial statement row using alternative names."""

    if dataframe is None or dataframe.empty:
        return None

    normalized = {
        str(index).strip().lower(): index
        for index in dataframe.index
    }

    for candidate in candidates:
        original = normalized.get(candidate.lower())

        if original is not None:
            return dataframe.loc[original]

    return None


def _series_for(
    dataframe: pd.DataFrame,
    candidates: list[str]
) -> pd.Series:
    result = _find_row(dataframe, candidates)

    if result is None:
        return pd.Series(dtype="float64")

    if isinstance(result, pd.DataFrame):
        result = result.iloc[0]

    return result


def _period_records(
    dataframe: pd.DataFrame,
    statement_name: str
) -> list[dict[str, Any]]:
    """Convert a financial statement into JSON-friendly period records."""

    if dataframe is None or dataframe.empty:
        return []

    records = []

    for column in dataframe.columns:
        values = {}

        for metric in dataframe.index:
            value = dataframe.loc[metric, column]

            if isinstance(value, pd.Series):
                value = value.iloc[0]

            values[str(metric)] = safe(value)

        records.append({
            "date": safe(pd.Timestamp(column)),
            "statement": statement_name,
            "values": values,
        })

    return records


def _metric_records(
    income: pd.DataFrame,
    cashflow: pd.DataFrame,
    balance: pd.DataFrame
) -> list[dict[str, Any]]:
    """Combine important financial metrics by reporting period."""

    metrics = {
        "revenue": (income, ["Total Revenue", "Operating Revenue"]),
        "gross_profit": (income, ["Gross Profit"]),
        "operating_income": (income, ["Operating Income"]),
        "net_income": (income, ["Net Income"]),
        "diluted_eps": (income, ["Diluted EPS"]),
        "operating_cash_flow": (
            cashflow,
            ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]
        ),
        "free_cash_flow": (cashflow, ["Free Cash Flow"]),
        "capital_expenditure": (
            cashflow,
            ["Capital Expenditure", "Capital Expenditures"]
        ),
        "total_assets": (balance, ["Total Assets"]),
        "total_liabilities": (balance, ["Total Liabilities Net Minority Interest"]),
        "stockholders_equity": (
            balance,
            ["Stockholders Equity", "Total Equity Gross Minority Interest"]
        ),
    }

    dates = set()

    for dataframe, _ in metrics.values():
        if dataframe is not None and not dataframe.empty:
            dates.update(dataframe.columns)

    records = []

    for period_date in sorted(dates, reverse=True):
        record = {"date": safe(pd.Timestamp(period_date))}

        for metric_name, (dataframe, candidates) in metrics.items():
            series = _series_for(dataframe, candidates)

            value = None

            if period_date in series.index:
                value = safe(series.loc[period_date])

            record[metric_name] = value

        records.append(record)

    return records


# --------------------------------------------------
# Stock overview
# --------------------------------------------------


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



# --------------------------------------------------
# Dividend payout
# --------------------------------------------------

def getDividendPayout(symbol: str) -> dict[str, Any]:
    normalized = symbol.strip().upper()

    try:
        ticker = _ticker(normalized)
        info = _get_info(ticker)

        eps = info.get("trailingEps")
        dividend_per_share = info.get("dividendRate")
        free_cash_flow = info.get("freeCashflow")
        shares_outstanding = info.get("sharesOutstanding")

        eps_payout = None
        fcf_payout = None
        total_dividend = None

        if eps is not None and dividend_per_share is not None:
            if float(eps) != 0:
                eps_payout = float(dividend_per_share) / float(eps)

        if (
            free_cash_flow is not None
            and float(free_cash_flow) > 0
            and shares_outstanding is not None
            and dividend_per_share is not None
        ):
            total_dividend = (
                float(dividend_per_share) * float(shares_outstanding)
            )

            fcf_payout = total_dividend / float(free_cash_flow)

        dividend = {
            "Symbol": normalized,
            "annual_dividend_per_share": safe(dividend_per_share),
            "trailing_eps": safe(eps),
            "free_cash_flow": safe(free_cash_flow),
            "shares_outstanding": safe(shares_outstanding),
            "estimated_annual_dividend_total": safe(total_dividend),
            "payout_ratio_eps": safe(eps_payout),
            "payout_ratio_fcf": safe(fcf_payout),
        }

        return {"Dividend_payout": dividend}

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Dividend payout retrieval failed: {exc}"
        )


# --------------------------------------------------
# Stock information
# --------------------------------------------------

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


# --------------------------------------------------
# Dividend history
# --------------------------------------------------

def getDividendHistory(symbol: str) -> dict[str, Any]:
    ticker = _ticker(symbol)

    try:
        dividends = ticker.dividends

        records = []

        if dividends is not None and not dividends.empty:
            for payment_date, amount in dividends.items():
                records.append({
                    "date": safe(pd.Timestamp(payment_date)),
                    "amount": safe(amount),
                })

        records.sort(key=lambda item: item["date"] or "", reverse=True)

        return {
            "ticker": symbol.upper(),
            "count": len(records),
            "dividends": records,
            "data_source": "Yahoo Finance via yfinance",
        }

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve dividend history: {exc}"
        )


# --------------------------------------------------
# Historical stock prices
# --------------------------------------------------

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



def getFinancialStatements(
    symbol: str,
    period: str = "annual",
    include_statements: bool = False
) -> dict[str, Any]:

    normalized = symbol.strip().upper()

    if period not in ("annual", "quarterly"):
        raise HTTPException(
            status_code=400,
            detail="Period must be annual or quarterly"
        )

    try:
        ticker = _ticker(normalized)

        if period == "annual":
            income = ticker.income_stmt
            cashflow = ticker.cashflow
            balance = ticker.balance_sheet
        else:
            income = ticker.quarterly_income_stmt
            cashflow = ticker.quarterly_cashflow
            balance = ticker.quarterly_balance_sheet

        # Handle missing statement data
        income = income if income is not None else pd.DataFrame()
        cashflow = cashflow if cashflow is not None else pd.DataFrame()
        balance = balance if balance is not None else pd.DataFrame()

        metrics = _metric_records(
            income,
            cashflow,
            balance
        )

        result = {
            "ticker": normalized,
            "period": period,
            "currency": safe(_get_info(ticker).get("currency")),
            "count": len(metrics),
            "metrics": metrics,
            "data_source": "Yahoo Finance via yfinance",
            "disclaimer": (
                "Financial data may be delayed, incomplete or unavailable. "
                "Calculated metrics are estimates based on reported statement values."
            ),
        }

        if include_statements:
            result["statements"] = {
                "income_statement": _period_records(
                    income, "income_statement"
                ),
                "cash_flow": _period_records(
                    cashflow, "cash_flow"
                ),
                "balance_sheet": _period_records(
                    balance, "balance_sheet"
                ),
            }

        if not metrics:
            result["warning"] = (
                "No financial statement history was returned "
                "for this ticker and period."
            )

        return result


    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve financial statements: {exc}"
        )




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






# --------------------------------------------------
# Historical dividend yield
# --------------------------------------------------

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



# --------------------------------------------------
# Dividend Safety Rating
# --------------------------------------------------

def _get_statement_value(
    statement: pd.DataFrame,
    row_names: list[str],
    column=None
) -> float | None:
    """
    Retrieve a financial statement value while accounting
    for variations in Yahoo Finance row names.
    """

    if statement is None or statement.empty:
        return None

    normalized_rows = {
        str(index).lower().replace(" ", "").replace("_", ""): index
        for index in statement.index
    }

    for row_name in row_names:
        key = row_name.lower().replace(" ", "").replace("_", "")
        actual_row = normalized_rows.get(key)

        if actual_row is None:
            continue

        values = statement.loc[actual_row]

        if column is not None:
            value = values.get(column)

            if pd.notna(value):
                return float(value)

        else:
            values = pd.to_numeric(values, errors="coerce").dropna()

            if not values.empty:
                return float(values.iloc[0])

    return None


def _get_latest_statement_columns(
    statement: pd.DataFrame,
    limit: int = 5
) -> list:
    """
    Return the latest annual statement columns.
    """

    if statement is None or statement.empty:
        return []

    columns = list(statement.columns)

    try:
        columns = sorted(columns, key=lambda x: pd.Timestamp(x))
    except Exception:
        pass

    return columns[-limit:]


def _score_payout_ratio(ratio: float) -> float:
    """
    Score payout ratios from 0 to 100.
    """

    if ratio < 0:
        return 0

    if ratio <= 40:
        return 100

    if ratio <= 50:
        return 90

    if ratio <= 60:
        return 80

    if ratio <= 70:
        return 70

    if ratio <= 80:
        return 55

    if ratio <= 90:
        return 40

    if ratio <= 100:
        return 20

    return 0


def _score_debt_leverage(ratio: float) -> float:
    """
    Debt / EBITDA scoring.
    """

    if ratio < 0:
        return 0

    if ratio <= 1:
        return 100

    if ratio <= 2:
        return 85

    if ratio <= 3:
        return 70

    if ratio <= 4:
        return 50

    if ratio <= 5:
        return 30

    return 0


def _score_dividend_history(
    dividends: pd.Series
) -> tuple[float | None, dict]:
    """
    Evaluate the last five completed calendar years
    of dividend payments.
    """

    if dividends is None or dividends.empty:
        return None, {}

    current_year = pd.Timestamp.today().year

    annual_dividends = (
        dividends
        .resample("YE")
        .sum()
    )

    annual_dividends = annual_dividends[
        annual_dividends.index.year < current_year
    ].tail(5)

    if len(annual_dividends) < 3:
        return None, {}

    paid_years = int((annual_dividends > 0).sum())

    values = annual_dividends.tolist()

    increases = 0
    cuts = 0

    for previous, current in zip(values[:-1], values[1:]):

        if previous <= 0 or current <= 0:
            continue

        if current > previous:
            increases += 1

        elif current < previous:
            cuts += 1

    score = min(paid_years * 3, 15)

    score += min(increases * 2, 5)

    score -= min(cuts * 6, 20)

    score = max(0, min(score, 100))

    return float(score), {
        "years_analyzed": len(annual_dividends),
        "years_with_dividends": paid_years,
        "dividend_increases": increases,
        "dividend_cuts": cuts
    }


def _score_earnings_stability(
    income_statement: pd.DataFrame
) -> tuple[float | None, dict]:
    """
    Evaluate net income consistency over the latest
    five annual reporting periods.
    """

    columns = _get_latest_statement_columns(
        income_statement,
        limit=5
    )

    earnings = []

    for column in columns:

        value = _get_statement_value(
            income_statement,
            ["Net Income", "Net Income Common Stockholders"],
            column
        )

        if value is not None:
            earnings.append(value)

    if len(earnings) < 3:
        return None, {}

    positive_years = sum(value > 0 for value in earnings)

    if positive_years < len(earnings):
        return 0.0, {
            "years_analyzed": len(earnings),
            "positive_earnings_years": positive_years,
            "earnings_volatility": None
        }

    mean_earnings = float(np.mean(earnings))

    if mean_earnings <= 0:
        return 0.0, {}

    coefficient_variation = (
        float(np.std(earnings, ddof=0)) / mean_earnings
    )

    if coefficient_variation <= 0.10:
        score = 100

    elif coefficient_variation <= 0.20:
        score = 90

    elif coefficient_variation <= 0.30:
        score = 80

    elif coefficient_variation <= 0.40:
        score = 65

    elif coefficient_variation <= 0.50:
        score = 50

    elif coefficient_variation <= 0.75:
        score = 30

    else:
        score = 10

    return score, {
        "years_analyzed": len(earnings),
        "positive_earnings_years": positive_years,
        "earnings_volatility": round(
            coefficient_variation * 100, 2
        )
    }


@ttl_cache(ttl_seconds=24 * 60 * 60)
def getDividendSafetyRating(symbol: str) -> dict[str, Any]:

    try:

        ticker = _ticker(symbol)

        cashflow = ticker.cashflow
        income_statement = ticker.income_stmt
        balance_sheet = ticker.balance_sheet
        dividends = ticker.dividends

        if dividends is not None and not dividends.empty:
            dividends = dividends.dropna().copy()

            if dividends.index.tz is not None:
                dividends.index = dividends.index.tz_localize(None)

            dividends.index = dividends.index.normalize()
            dividends = dividends.sort_index()

        # --------------------------------------------------
        # Scoring weights
        # --------------------------------------------------

        weights = {
            "free_cash_flow_payout": 30,
            "earnings_payout": 20,
            "debt_and_leverage": 20,
            "dividend_history": 20,
            "earnings_stability": 10
        }

        factors = {}

        # --------------------------------------------------
        # 1. Free Cash Flow Payout
        # --------------------------------------------------

        fcf_score = None
        fcf_payout = None

        operating_cash_flow = _get_statement_value(
            cashflow,
            [
                "Operating Cash Flow",
                "Cash Flow From Continuing Operating Activities",
                "Total Cash From Operating Activities"
            ]
        )

        capital_expenditure = _get_statement_value(
            cashflow,
            [
                "Capital Expenditure",
                "Capital Expenditures",
                "Purchase Of PPE"
            ]
        )

        free_cash_flow = None

        if operating_cash_flow is not None:

            if capital_expenditure is not None:
                # Yahoo Finance normally reports capex as negative.
                free_cash_flow = (
                    operating_cash_flow + capital_expenditure
                    if capital_expenditure < 0
                    else operating_cash_flow - capital_expenditure
                )
            else:
                free_cash_flow = _get_statement_value(
                    cashflow,
                    ["Free Cash Flow"]
                )

        dividends_paid = _get_statement_value(
            cashflow,
            [
                "Cash Dividends Paid",
                "Common Stock Dividend Paid",
                "Payment Of Dividends",
                "Dividends Paid"
            ]
        )

        if dividends_paid is not None and free_cash_flow is not None:

            dividends_paid = abs(dividends_paid)

            if free_cash_flow > 0:

                fcf_payout = (
                    dividends_paid / free_cash_flow
                ) * 100

                fcf_score = _score_payout_ratio(fcf_payout)

            else:
                fcf_score = 0

        factors["free_cash_flow_payout"] = {
            "score": fcf_score,
            "weight": weights["free_cash_flow_payout"],
            "metric": (
                round(fcf_payout, 2)
                if fcf_payout is not None else None
            ),
            "unit": "%",
            "description": "Dividend payments as a percentage of free cash flow"
        }

        # --------------------------------------------------
        # 2. Earnings Payout
        # --------------------------------------------------

        earnings_score = None
        earnings_payout = None

        net_income = _get_statement_value(
            income_statement,
            ["Net Income", "Net Income Common Stockholders"]
        )

        if dividends_paid is not None and net_income is not None:

            if net_income > 0:

                earnings_payout = (
                    dividends_paid / net_income
                ) * 100

                earnings_score = _score_payout_ratio(
                    earnings_payout
                )

            else:
                earnings_score = 0

        factors["earnings_payout"] = {
            "score": earnings_score,
            "weight": weights["earnings_payout"],
            "metric": (
                round(earnings_payout, 2)
                if earnings_payout is not None else None
            ),
            "unit": "%",
            "description": "Dividend payments as a percentage of net income"
        }

        # --------------------------------------------------
        # 3. Debt and Leverage
        # --------------------------------------------------

        debt_score = None
        debt_ebitda = None

        total_debt = _get_statement_value(
            balance_sheet,
            ["Total Debt"]
        )

        if total_debt is None:

            short_term_debt = _get_statement_value(
                balance_sheet,
                ["Current Debt", "Short Term Debt"]
            )

            long_term_debt = _get_statement_value(
                balance_sheet,
                ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"]
            )

            if short_term_debt is not None or long_term_debt is not None:
                total_debt = (
                    (short_term_debt or 0)
                    + (long_term_debt or 0)
                )

        ebitda = _get_statement_value(
            income_statement,
            ["EBITDA", "Normalized EBITDA"]
        )

        if total_debt is not None and ebitda is not None and ebitda > 0:

            debt_ebitda = total_debt / ebitda

            debt_score = _score_debt_leverage(debt_ebitda)

        factors["debt_and_leverage"] = {
            "score": debt_score,
            "weight": weights["debt_and_leverage"],
            "metric": (
                round(debt_ebitda, 2)
                if debt_ebitda is not None else None
            ),
            "unit": "x",
            "description": "Total debt divided by EBITDA"
        }

        # --------------------------------------------------
        # 4. Dividend History
        # --------------------------------------------------

        history_score, history_metrics = _score_dividend_history(
            dividends
        )

        factors["dividend_history"] = {
            "score": history_score,
            "weight": weights["dividend_history"],
            "metric": history_metrics,
            "unit": None,
            "description": "Dividend payment consistency and historical changes"
        }

        # --------------------------------------------------
        # 5. Earnings Stability
        # --------------------------------------------------

        stability_score, stability_metrics = _score_earnings_stability(
            income_statement
        )

        factors["earnings_stability"] = {
            "score": stability_score,
            "weight": weights["earnings_stability"],
            "metric": stability_metrics,
            "unit": None,
            "description": "Consistency of annual net income"
        }

        # --------------------------------------------------
        # Calculate final score
        # --------------------------------------------------

        available_weight = sum(
            factor["weight"]
            for factor in factors.values()
            if factor["score"] is not None
        )

        available_factors = sum(
            factor["score"] is not None
            for factor in factors.values()
        )

        weighted_score = sum(
            factor["score"] * factor["weight"]
            for factor in factors.values()
            if factor["score"] is not None
        )

        # Require at least 3 factors and 70% data coverage.
        if available_factors < 3 or available_weight < 70:

            final_score = None
            rating = "Not Rated"

        else:

            final_score = round(
                weighted_score / available_weight
            )

            if final_score >= 80:
                rating = "Very Safe"

            elif final_score >= 65:
                rating = "Safe"

            elif final_score >= 50:
                rating = "Moderate"

            elif final_score >= 35:
                rating = "Weak"

            else:
                rating = "At Risk"

        # --------------------------------------------------
        # Final response
        # --------------------------------------------------

        letter_grade = _get_dividend_letter_grade(final_score)

        return {
            "symbol": symbol.upper(),
            "dividend_safety": {
                "score": final_score,
                "rating": rating,
                "letter_grade": letter_grade,
                "data_coverage": available_weight,
                "factors": factors
            }
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Dividend safety calculation failed: {exc}"
        )

# --------------------------------------------------
# Dividend Safety Letter Grade
# --------------------------------------------------

def _get_dividend_letter_grade(score: int | None) -> str:

    if score is None:
        return "N/A"

    if score >= 90:
        return "A"

    elif score >= 80:
        return "A-"

    elif score >= 70:
        return "B"

    elif score >= 60:
        return "B-"

    elif score >= 50:
        return "C"

    elif score >= 40:
        return "D"

    else:
        return "F"