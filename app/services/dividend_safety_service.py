from typing import Any

import numpy as np
import pandas as pd

from fastapi import HTTPException

from .common import _ticker, ttl_cache


def _get_statement_value(
    statement: pd.DataFrame,
    row_names: list[str],
    column=None
) -> float | None:
    """
    Retrieve a financial statement value while accounting
    for variations in Yahoo Finance row names.
    """

    if statement is None or statement.empty:
        return None

    normalized_rows = {
        str(index).lower().replace(" ", "").replace("_", ""): index
        for index in statement.index
    }

    for row_name in row_names:
        key = row_name.lower().replace(" ", "").replace("_", "")
        actual_row = normalized_rows.get(key)

        if actual_row is None:
            continue

        values = statement.loc[actual_row]

        if column is not None:
            value = values.get(column)

            if pd.notna(value):
                return float(value)

        else:
            values = pd.to_numeric(values, errors="coerce").dropna()

            if not values.empty:
                return float(values.iloc[0])

    return None


def _get_latest_statement_columns(
    statement: pd.DataFrame,
    limit: int = 5
) -> list:
    """
    Return the latest annual statement columns.
    """

    if statement is None or statement.empty:
        return []

    columns = list(statement.columns)

    try:
        columns = sorted(columns, key=lambda x: pd.Timestamp(x))
    except Exception:
        pass

    return columns[-limit:]


def _score_payout_ratio(ratio: float) -> float:
    """
    Score payout ratios from 0 to 100.
    """

    if ratio < 0:
        return 0

    if ratio <= 40:
        return 100

    if ratio <= 50:
        return 90

    if ratio <= 60:
        return 80

    if ratio <= 70:
        return 70

    if ratio <= 80:
        return 55

    if ratio <= 90:
        return 40

    if ratio <= 100:
        return 20

    return 0


def _score_debt_leverage(ratio: float) -> float:
    """
    Debt / EBITDA scoring.
    """

    if ratio < 0:
        return 0

    if ratio <= 1:
        return 100

    if ratio <= 2:
        return 85

    if ratio <= 3:
        return 70

    if ratio <= 4:
        return 50

    if ratio <= 5:
        return 30

    return 0


def _score_dividend_history(
    dividends: pd.Series
) -> tuple[float | None, dict]:
    """
    Evaluate dividend continuity and changes in the regular
    per-share dividend over the last five completed calendar years.

    A change is counted only when the new per-share amount is
    confirmed by the following dividend record. This helps avoid
    treating one-off/special distributions or isolated data anomalies
    as permanent dividend increases or cuts.
    """

    if dividends is None or dividends.empty:
        return None, {}

    history = dividends.dropna().copy()

    if history.empty:
        return None, {}

    # Normalize dates so calendar-year filtering is consistent.
    history.index = pd.DatetimeIndex(history.index)

    if history.index.tz is not None:
        history.index = history.index.tz_localize(None)

    history.index = history.index.normalize()
    history = history.sort_index()

    # Use the last five completed calendar years.
    current_year = pd.Timestamp.today().year
    first_year = current_year - 5
    last_completed_year = current_year - 1

    analysis_start = pd.Timestamp(year=first_year, month=1, day=1)
    analysis_end = pd.Timestamp(year=last_completed_year, month=12, day=31)

    analysis_period = history.loc[
        (history.index >= analysis_start)
        & (history.index <= analysis_end)
    ]

    if analysis_period.empty:
        return None, {}

    # Count a year as covered when at least one positive dividend
    # record exists in that calendar year.
    years_with_dividends = {
        int(date.year)
        for date, amount in analysis_period.items()
        if pd.notna(amount) and float(amount) > 0
    }

    years_analyzed = 5
    paid_years = len(years_with_dividends)

    if paid_years < 3:
        return None, {
            "years_analyzed": years_analyzed,
            "years_with_dividends": paid_years,
            "dividend_increases": 0,
            "dividend_cuts": 0,
            "status": "Insufficient dividend history",
            "minimum_years_required": 3
        }

    # Detect sustained changes in the per-share dividend amount.
    # Include records after the analysis window so the final change
    # in the last completed year can be confirmed by the next payment.
    confirmation_period = history.loc[history.index >= analysis_start]

    confirmation_period = confirmation_period[
        pd.to_numeric(confirmation_period, errors="coerce") > 0
    ]

    amounts = confirmation_period.astype(float).tolist()
    event_dates = confirmation_period.index

    increases = 0
    cuts = 0

    if len(amounts) >= 3:
        baseline = amounts[0]
        tolerance = 0.005  # Ignore differences smaller than 0.5%.

        for index in range(1, len(amounts) - 1):
            # Do not count changes occurring in the current, incomplete year.
            if event_dates[index] > analysis_end:
                break

            current = amounts[index]
            following = amounts[index + 1]

            if baseline <= 0:
                baseline = current
                continue

            increase_threshold = baseline * (1 + tolerance)
            decrease_threshold = baseline * (1 - tolerance)

            # Count an increase only if the next record confirms
            # that the higher regular dividend amount is sustained.
            if (
                current > increase_threshold
                and following >= current * (1 - tolerance)
            ):
                increases += 1
                baseline = current

            # Count a cut only if the next record confirms
            # that the lower regular dividend amount is sustained.
            elif (
                current < decrease_threshold
                and following <= current * (1 + tolerance)
            ):
                cuts += 1
                baseline = current

    # Factor scores must use the same 0-100 scale as the other factors.
    # Continuity contributes up to 60 points; sustained increases
    # contribute up to 40 points; cuts reduce the score.
    continuity_points = (paid_years / years_analyzed) * 60
    increase_points = min(increases * 10, 40)
    cut_penalty = min(cuts * 20, 60)

    score = continuity_points + increase_points - cut_penalty
    score = max(0, min(score, 100))

    return round(float(score), 2), {
        "years_analyzed": years_analyzed,
        "years_with_dividends": paid_years,
        "dividend_increases": increases,
        "dividend_cuts": cuts
    }

def _score_earnings_stability(
    income_statement: pd.DataFrame
) -> tuple[float | None, dict]:
    """
    Evaluate net income consistency over the latest
    five annual reporting periods.
    """

    columns = _get_latest_statement_columns(
        income_statement,
        limit=5
    )

    earnings = []

    for column in columns:

        value = _get_statement_value(
            income_statement,
            ["Net Income", "Net Income Common Stockholders"],
            column
        )

        if value is not None:
            earnings.append(value)

    if len(earnings) < 3:
        return None, {}

    positive_years = sum(value > 0 for value in earnings)

    if positive_years < len(earnings):
        return 0.0, {
            "years_analyzed": len(earnings),
            "positive_earnings_years": positive_years,
            "earnings_volatility": None
        }

    mean_earnings = float(np.mean(earnings))

    if mean_earnings <= 0:
        return 0.0, {}

    coefficient_variation = (
        float(np.std(earnings, ddof=0)) / mean_earnings
    )

    if coefficient_variation <= 0.10:
        score = 100

    elif coefficient_variation <= 0.20:
        score = 90

    elif coefficient_variation <= 0.30:
        score = 80

    elif coefficient_variation <= 0.40:
        score = 65

    elif coefficient_variation <= 0.50:
        score = 50

    elif coefficient_variation <= 0.75:
        score = 30

    else:
        score = 10

    return score, {
        "years_analyzed": len(earnings),
        "positive_earnings_years": positive_years,
        "earnings_volatility": round(
            coefficient_variation * 100, 2
        )
    }


def _get_dividend_letter_grade(score: int | None) -> str:

    if score is None:
        return "N/A"

    if score >= 90:
        return "A"

    elif score >= 80:
        return "A-"

    elif score >= 70:
        return "B"

    elif score >= 60:
        return "B-"

    elif score >= 50:
        return "C"

    elif score >= 40:
        return "D"

    else:
        return "F"

@ttl_cache(ttl_seconds=24 * 60 * 60)
def getDividendSafetyRating(symbol: str) -> dict[str, Any]:
    """Calculate a weighted dividend-safety score for a stock."""

    try:
        symbol = symbol.strip().upper()
        ticker = _ticker(symbol)

        cashflow = ticker.cashflow
        income_statement = ticker.income_stmt
        balance_sheet = ticker.balance_sheet
        dividends = ticker.dividends

        if dividends is not None and not dividends.empty:
            dividends = dividends.dropna().copy()

            if dividends.index.tz is not None:
                dividends.index = dividends.index.tz_localize(None)

            dividends.index = dividends.index.normalize()
            dividends = dividends.sort_index()

        # --------------------------------------------------
        # Scoring weights
        # --------------------------------------------------

        weights = {
            "free_cash_flow_payout": 30,
            "earnings_payout": 20,
            "debt_and_leverage": 20,
            "dividend_history": 20,
            "earnings_stability": 10
        }

        factors = {}

        # --------------------------------------------------
        # 1. Free Cash Flow Payout
        # --------------------------------------------------

        fcf_score = None
        fcf_payout = None

        operating_cash_flow = _get_statement_value(
            cashflow,
            [
                "Operating Cash Flow",
                "Cash Flow From Continuing Operating Activities",
                "Total Cash From Operating Activities"
            ]
        )

        capital_expenditure = _get_statement_value(
            cashflow,
            [
                "Capital Expenditure",
                "Capital Expenditures",
                "Purchase Of PPE"
            ]
        )

        free_cash_flow = None

        if operating_cash_flow is not None:

            if capital_expenditure is not None:
                # Yahoo Finance normally reports capex as negative.
                free_cash_flow = (
                    operating_cash_flow + capital_expenditure
                    if capital_expenditure < 0
                    else operating_cash_flow - capital_expenditure
                )
            else:
                # Prefer Yahoo's reported FCF when capex is unavailable.
                free_cash_flow = _get_statement_value(
                    cashflow,
                    ["Free Cash Flow"]
                )

        dividends_paid = _get_statement_value(
            cashflow,
            [
                "Cash Dividends Paid",
                "Common Stock Dividend Paid",
                "Payment Of Dividends",
                "Dividends Paid"
            ]
        )

        if dividends_paid is not None and free_cash_flow is not None:

            dividends_paid = abs(dividends_paid)

            if free_cash_flow > 0:

                fcf_payout = (
                    dividends_paid / free_cash_flow
                ) * 100

                fcf_score = _score_payout_ratio(fcf_payout)

            else:
                fcf_score = 0

        factors["free_cash_flow_payout"] = {
            "score": fcf_score,
            "weight": weights["free_cash_flow_payout"],
            "metric": (
                round(fcf_payout, 2)
                if fcf_payout is not None else None
            ),
            "unit": "%",
            "description": "Dividend payments as a percentage of free cash flow"
        }

        # --------------------------------------------------
        # 2. Earnings Payout
        # --------------------------------------------------

        earnings_score = None
        earnings_payout = None

        net_income = _get_statement_value(
            income_statement,
            ["Net Income", "Net Income Common Stockholders"]
        )

        if dividends_paid is not None and net_income is not None:

            if net_income > 0:

                earnings_payout = (
                    dividends_paid / net_income
                ) * 100

                earnings_score = _score_payout_ratio(
                    earnings_payout
                )

            else:
                earnings_score = 0

        factors["earnings_payout"] = {
            "score": earnings_score,
            "weight": weights["earnings_payout"],
            "metric": (
                round(earnings_payout, 2)
                if earnings_payout is not None else None
            ),
            "unit": "%",
            "description": "Dividend payments as a percentage of net income"
        }

        # --------------------------------------------------
        # 3. Debt and Leverage
        # --------------------------------------------------

        debt_score = None
        debt_ebitda = None

        total_debt = _get_statement_value(
            balance_sheet,
            ["Total Debt"]
        )

        if total_debt is None:

            short_term_debt = _get_statement_value(
                balance_sheet,
                ["Current Debt", "Short Term Debt"]
            )

            long_term_debt = _get_statement_value(
                balance_sheet,
                ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"]
            )

            if short_term_debt is not None or long_term_debt is not None:
                total_debt = (
                    (short_term_debt or 0)
                    + (long_term_debt or 0)
                )

        ebitda = _get_statement_value(
            income_statement,
            ["EBITDA", "Normalized EBITDA"]
        )

        if total_debt is not None and ebitda is not None and ebitda > 0:

            debt_ebitda = total_debt / ebitda

            debt_score = _score_debt_leverage(debt_ebitda)

        factors["debt_and_leverage"] = {
            "score": debt_score,
            "weight": weights["debt_and_leverage"],
            "metric": (
                round(debt_ebitda, 2)
                if debt_ebitda is not None else None
            ),
            "unit": "x",
            "description": "Total debt divided by EBITDA"
        }

        # --------------------------------------------------
        # 4. Dividend History
        # --------------------------------------------------

        history_score, history_metrics = _score_dividend_history(
            dividends
        )

        factors["dividend_history"] = {
            "score": history_score,
            "weight": weights["dividend_history"],
            "metric": history_metrics,
            "unit": None,
            "description": "Dividend payment consistency and historical changes"
        }

        # --------------------------------------------------
        # 5. Earnings Stability
        # --------------------------------------------------

        stability_score, stability_metrics = _score_earnings_stability(
            income_statement
        )

        factors["earnings_stability"] = {
            "score": stability_score,
            "weight": weights["earnings_stability"],
            "metric": stability_metrics,
            "unit": None,
            "description": "Consistency of annual net income"
        }

        # --------------------------------------------------
        # Calculate final score
        # --------------------------------------------------

        available_weight = sum(
            factor["weight"]
            for factor in factors.values()
            if factor["score"] is not None
        )

        available_factors = sum(
            factor["score"] is not None
            for factor in factors.values()
        )

        weighted_score = sum(
            factor["score"] * factor["weight"]
            for factor in factors.values()
            if factor["score"] is not None
        )

        # Require at least 3 factors and 70% data coverage.
        if available_factors < 3 or available_weight < 70:

            final_score = None
            rating = "Not Rated"

        else:

            final_score = round(
                weighted_score / available_weight
            )

            if final_score >= 80:
                rating = "Very Safe"

            elif final_score >= 65:
                rating = "Safe"

            elif final_score >= 50:
                rating = "Moderate"

            elif final_score >= 35:
                rating = "Weak"

            else:
                rating = "At Risk"

        # --------------------------------------------------
        # Final response
        # --------------------------------------------------

        letter_grade = _get_dividend_letter_grade(final_score)

        return {
            "symbol": symbol,
            "dividend_safety": {
                "score": final_score,
                "rating": rating,
                "letter_grade": letter_grade,
                "data_coverage": available_weight,
                "factors": factors
            }
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Dividend safety calculation failed: {exc}"
        )


