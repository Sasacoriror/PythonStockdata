from fastapi import APIRouter

from ...services.dividend_service import getDividendPayout, getDividendHistory
from ...services.dividend_safety_service import getDividendSafetyRating

router = APIRouter()


@router.get("/dividend_payout/{symbol}")
def get_dividend_payout(symbol: str):
    return getDividendPayout(symbol)


@router.get("/api/v1/stocks/{ticker}/dividends")
def dividends(ticker: str):
    return getDividendHistory(ticker)


@router.get("/api/v1/stocks/{ticker}/dividend-safety")
def dividend_safety(ticker: str):
    return getDividendSafetyRating(ticker)
