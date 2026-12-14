from __future__ import annotations

import math
import re
from copy import deepcopy
from datetime import date, datetime
from functools import wraps
from numbers import Number
from threading import RLock
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf
from cachetools import TTLCache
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


