from fastapi import APIRouter, HTTPException
from ...services.etf_diverification_service import getETFdiversification

router = APIRouter()

@router.get("/api/v1/etfs/{ticker}/diversification")
def get_etf_diversification(ticker: str):

    try:
        return getETFdiversification(ticker)

    except ValueError as e:
        raise HTTPException(
            status_code=404,
            detail=str(e)
        )

    except Exception as e:
        raise HTTPException(
            status_code=502,
            detail=f"ETF diversification request failed: {str(e)}"
        )
