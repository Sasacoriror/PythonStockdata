from fastapi import APIRouter

from ...services.stock_service import getStockData, getStockInfo

router = APIRouter()


@router.get("/stock/{symbol}")
def get_stock(symbol: str):
    return getStockData(symbol)


@router.get("/api/v1/stocks/{ticker}/info")
def stock_info(ticker: str):
    return getStockInfo(ticker)
