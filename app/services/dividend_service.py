from typing import Any

from fastapi import HTTPException

from .common import _ticker, _get_info, safe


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


