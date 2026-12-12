from typing import Literal, Any

from fastapi import APIRouter, HTTPException, Query

from .service import (
    getStockData,
    getDividendPayout,
    getStockInfo,
    getDividendHistory,
    getPriceHistory,
    getFinancialStatements,
    getHistoricalDividendYield,
    getDividendSafetyRating,
)


router = APIRouter()


Period = Literal["annual", "quarterly"]


# --------------------------------------------------
# Basic endpoints
# --------------------------------------------------

@router.get("/health")
def health():
    return {
        "status": "ok",
        "service": "dividend-tracker-financial-api"
    }


@router.get("/stock/{symbol}")
def get_stock(symbol: str):
    return getStockData(symbol)


@router.get("/dividend_payout/{symbol}")
def get_dividend_payout(symbol: str):
    return getDividendPayout(symbol)


# --------------------------------------------------
# Versioned stock endpoints
# --------------------------------------------------

@router.get("/api/v1/stocks/{ticker}/info")
def stock_info(ticker: str):
    return getStockInfo(ticker)


@router.get("/api/v1/stocks/{ticker}/dividends")
def dividends(ticker: str):
    return getDividendHistory(ticker)


@router.get("/api/v1/stocks/{ticker}/price-history")
def price_history(
    ticker: str,
    period: str = Query("5y"),
    interval: str = Query("1d"),
):
    return getPriceHistory(
        symbol=ticker,
        period=period,
        interval=interval,
    )


@router.get("/api/v1/stocks/{ticker}/financials")
def financials(
    ticker: str,
    period: Period = Query(
        "annual",
        description="annual or quarterly"
    ),
    include_statements: bool = Query(
        False,
        description="Include raw income statement, balance sheet and cash flow"
    ),
):
    return getFinancialStatements(
        symbol=ticker,
        period=period,
        include_statements=include_statements,
    )


@router.get("/api/v1/stocks/{ticker}/dividend-yield-history")
def dividend_yield_history(
    ticker: str,
    years: int = Query(default=5, ge=1, le=10),
    interval: Literal["1mo", "1wk"] = Query(default="1wk")
):
    return getHistoricalDividendYield(ticker, years, interval)


# --------------------------------------------------
# Dividend Safety Rating
# --------------------------------------------------

@router.get("/api/v1/stocks/{ticker}/dividend-safety")
def dividend_safety(ticker: str):
    return getDividendSafetyRating(ticker)
