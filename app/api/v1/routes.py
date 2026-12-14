from fastapi import APIRouter, Query

from ...services.stock_search_service import search_stocks

router = APIRouter()


@router.get("/api/v1/stocks/search")
def search_stocks_endpoint(
    q: str = Query(..., min_length=1),
    limit: int = Query(15, ge=1, le=15)
):
    return search_stocks(
        query=q,
        limit=limit
    )