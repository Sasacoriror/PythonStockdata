from typing import Literal

from fastapi import APIRouter, Query

from ...services.history_service import getPriceHistory, getHistoricalDividendYield

router = APIRouter()


@router.get("/api/v1/stocks/{ticker}/price-history")
def price_history(ticker: str, period: str = Query("5y"), interval: str = Query("1d")):
    return getPriceHistory(symbol=ticker, period=period, interval=interval)


@router.get("/api/v1/stocks/{ticker}/dividend-yield-history")
def dividend_yield_history(
    ticker: str,
    years: int = Query(default=5, ge=1, le=10),
    interval: Literal["1mo", "1wk"] = Query(default="1wk"),
):
    return getHistoricalDividendYield(ticker, years, interval)
