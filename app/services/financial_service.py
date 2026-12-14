from typing import Any, Literal

import pandas as pd
from fastapi import HTTPException

from .common import _get_info, _ticker, safe


def getFinancialStatements(
    symbol: str,
    period: str = "annual",
    include_statements: bool = False
) -> dict[str, Any]:

    normalized = symbol.strip().upper()

    if period not in ("annual", "quarterly"):
        raise HTTPException(
            status_code=400,
            detail="Period must be annual or quarterly"
        )

    try:
        ticker = _ticker(normalized)

        if period == "annual":
            income = ticker.income_stmt
            cashflow = ticker.cashflow
            balance = ticker.balance_sheet
        else:
            income = ticker.quarterly_income_stmt
            cashflow = ticker.quarterly_cashflow
            balance = ticker.quarterly_balance_sheet

        # Handle missing statement data
        income = income if income is not None else pd.DataFrame()
        cashflow = cashflow if cashflow is not None else pd.DataFrame()
        balance = balance if balance is not None else pd.DataFrame()

        metrics = _metric_records(
            income,
            cashflow,
            balance
        )

        result = {
            "ticker": normalized,
            "period": period,
            "currency": safe(_get_info(ticker).get("currency")),
            "count": len(metrics),
            "metrics": metrics,
            "data_source": "Yahoo Finance via yfinance",
            "disclaimer": (
                "Financial data may be delayed, incomplete or unavailable. "
                "Calculated metrics are estimates based on reported statement values."
            ),
        }

        if include_statements:
            result["statements"] = {
                "income_statement": _period_records(
                    income, "income_statement"
                ),
                "cash_flow": _period_records(
                    cashflow, "cash_flow"
                ),
                "balance_sheet": _period_records(
                    balance, "balance_sheet"
                ),
            }

        if not metrics:
            result["warning"] = (
                "No financial statement history was returned "
                "for this ticker and period."
            )

        return result


    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve financial statements: {exc}"
        )


def _find_row(
    dataframe: pd.DataFrame,
    candidates: list[str]
) -> pd.Series | None:
    """Find a financial statement row using alternative names."""

    if dataframe is None or dataframe.empty:
        return None

    normalized = {
        str(index).strip().lower(): index
        for index in dataframe.index
    }

    for candidate in candidates:
        original = normalized.get(candidate.lower())

        if original is not None:
            return dataframe.loc[original]

    return None


def _series_for(
    dataframe: pd.DataFrame,
    candidates: list[str]
) -> pd.Series:
    result = _find_row(dataframe, candidates)

    if result is None:
        return pd.Series(dtype="float64")

    if isinstance(result, pd.DataFrame):
        result = result.iloc[0]

    return result


def _period_records(
    dataframe: pd.DataFrame,
    statement_name: str
) -> list[dict[str, Any]]:
    """Convert a financial statement into JSON-friendly period records."""

    if dataframe is None or dataframe.empty:
        return []

    records = []

    for column in dataframe.columns:
        values = {}

        for metric in dataframe.index:
            value = dataframe.loc[metric, column]

            if isinstance(value, pd.Series):
                value = value.iloc[0]

            values[str(metric)] = safe(value)

        records.append({
            "date": safe(pd.Timestamp(column)),
            "statement": statement_name,
            "values": values,
        })

    return records


def _metric_records(
    income: pd.DataFrame,
    cashflow: pd.DataFrame,
    balance: pd.DataFrame
) -> list[dict[str, Any]]:
    """Combine important financial metrics by reporting period."""

    metrics = {
        "revenue": (income, ["Total Revenue", "Operating Revenue"]),
        "gross_profit": (income, ["Gross Profit"]),
        "operating_income": (income, ["Operating Income"]),
        "net_income": (income, ["Net Income"]),
        "diluted_eps": (income, ["Diluted EPS"]),
        "operating_cash_flow": (
            cashflow,
            ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]
        ),
        "free_cash_flow": (cashflow, ["Free Cash Flow"]),
        "capital_expenditure": (
            cashflow,
            ["Capital Expenditure", "Capital Expenditures"]
        ),
        "total_assets": (balance, ["Total Assets"]),
        "total_liabilities": (balance, ["Total Liabilities Net Minority Interest"]),
        "stockholders_equity": (
            balance,
            ["Stockholders Equity", "Total Equity Gross Minority Interest"]
        ),
    }

    dates = set()

    for dataframe, _ in metrics.values():
        if dataframe is not None and not dataframe.empty:
            dates.update(dataframe.columns)

    records = []

    for period_date in sorted(dates, reverse=True):
        record = {"date": safe(pd.Timestamp(period_date))}

        for metric_name, (dataframe, candidates) in metrics.items():
            series = _series_for(dataframe, candidates)

            value = None

            if period_date in series.index:
                value = safe(series.loc[period_date])

            record[metric_name] = value

        records.append(record)

    return records


