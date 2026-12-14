import yfinance as yf
import pandas as pd


def serialize_fund_data(value):
    """
    Convert yfinance/pandas objects into JSON-compatible data.
    """

    if value is None:
        return None

    if isinstance(value, pd.DataFrame):
        records = []

        for index, row in value.iterrows():
            record = {
                str(key): serialize_fund_data(val)
                for key, val in row.to_dict().items()
            }

            record["holding"] = str(index)
            records.append(record)

        return records

    if isinstance(value, pd.Series):
        return {
            str(key): serialize_fund_data(val)
            for key, val in value.to_dict().items()
        }

    if isinstance(value, dict):
        return {
            str(key): serialize_fund_data(val)
            for key, val in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [serialize_fund_data(item) for item in value]

    if isinstance(value, pd.Timestamp):
        return value.isoformat()

    # Convert NumPy scalar values into native Python values.
    if hasattr(value, "item") and callable(value.item):
        value = value.item()

    # Replace NaN and other missing values with None.
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(value, (str, int, float, bool)) or value is None:
        return value

    return str(value)


def getETFdiversification(symbol: str):
    """
    Retrieve ETF diversification data from Yahoo Finance.
    """

    symbol = symbol.upper().strip()

    try:
        ticker = yf.Ticker(symbol)
        fund = ticker.funds_data

    except Exception as e:
        raise RuntimeError(
            f"Failed to retrieve ETF data for {symbol}: {str(e)}"
        )

    if fund is None:
        raise ValueError(
            f"No ETF or mutual fund data found for {symbol}"
        )

    sections = [
        "description",
        "fund_overview",
        "fund_operations",
        "asset_classes",
        "top_holdings",
        "equity_holdings",
        "bond_holdings",
        "bond_ratings",
        "sector_weightings"
    ]

    result = {}
    available_sections = []
    unavailable_sections = []

    for section in sections:

        try:
            data = getattr(fund, section)

            serialized = serialize_fund_data(data)

            result[section] = serialized

            if serialized is not None and serialized != {} and serialized != []:
                available_sections.append(section)
            else:
                unavailable_sections.append(section)

        except Exception:
            result[section] = None
            unavailable_sections.append(section)

    if not available_sections:
        raise ValueError(
            f"No diversification data available for {symbol}"
        )

    return {
        "symbol": symbol,
        "source": "Yahoo Finance",
        "available_sections": available_sections,
        "unavailable_sections": unavailable_sections,
        "diversification": result
    }
