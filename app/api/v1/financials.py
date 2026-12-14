from typing import Literal

from fastapi import APIRouter, Query

from ...services.financial_service import getFinancialStatements

router = APIRouter()
Period = Literal["annual", "quarterly"]


@router.get("/api/v1/stocks/{ticker}/financials")
def financials(
    ticker: str,
    period: Period = Query("annual", description="annual or quarterly"),
    include_statements: bool = Query(
        False,
        description="Include raw income statement, balance sheet and cash flow",
    ),
):
    return getFinancialStatements(
        symbol=ticker,
        period=period,
        include_statements=include_statements,
    )
