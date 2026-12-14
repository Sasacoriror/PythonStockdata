from fastapi import APIRouter

from .health import router as health_router
from .stocks import router as stocks_router
from .dividends import router as dividends_router
from .history import router as history_router
from .financials import router as financials_router
from .routes import router as stock_search_router
from .etf_diversification import router as divirsification_router

router = APIRouter()
for child_router in (
    health_router, stocks_router, dividends_router, history_router, financials_router, stock_search_router, divirsification_router
):
    router.include_router(child_router)
