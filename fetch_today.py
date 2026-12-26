"""Predict the current or next NSE session's opening prices.

During the trading session, use the latest completed session (normally
yesterday) because today's full OHLC and delivery data is not yet available.
After the session, use today's bhavcopy when NSE has published it; otherwise
fall back to the most recent available trading day.

Requires the per-symbol CatBoost models created by nse_open_model.py.
"""
import io
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from predictor import predict_open
from symbols import SUPPORTED_SYMBOLS, SYMBOL_SET


BASE = "https://nsearchives.nseindia.com"
HEADERS = {"User-Agent": "Mozilla/5.0"}
OUTPUT_FILE = Path("todays_open_predictions.csv")
INDIA_TZ = ZoneInfo("Asia/Kolkata")
MAX_LOOKBACK_DAYS = 14
SYMBOLS = SUPPORTED_SYMBOLS


def bhavcopy_url(day: date) -> str:
    """Return the NSE full bhavcopy URL for a calendar date."""
    return f"{BASE}/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv"


def is_regular_market_session(now: datetime) -> bool:
    """Return whether local time falls within NSE's regular weekday session."""
    return now.weekday() < 5 and time(9, 15) <= now.time().replace(tzinfo=None) < time(15, 30)


def get_latest_completed_data(
    now: datetime | None = None,
) -> tuple[date, pd.DataFrame]:
    """Fetch the newest available daily bhavcopy and keep the selected stocks."""
    now = now or datetime.now(INDIA_TZ)
    first_day = now.date() - timedelta(days=1) if is_regular_market_session(now) else now.date()

    with requests.Session() as session:
        session.headers.update(HEADERS)
        for days_back in range(MAX_LOOKBACK_DAYS + 1):
            day = first_day - timedelta(days=days_back)
            if day.weekday() >= 5:
                continue
            try:
                response = session.get(bhavcopy_url(day), timeout=30)
                if response.status_code != 200:
                    continue
                raw = pd.read_csv(io.StringIO(response.text), skipinitialspace=True)
                raw.columns = raw.columns.str.strip()
                required = {
                    "DATE1", "SYMBOL", "SERIES", "HIGH_PRICE", "LOW_PRICE",
                    "CLOSE_PRICE", "TTL_TRD_QNTY", "NO_OF_TRADES", "DELIV_QTY",
                    "DELIV_PER",
                }
                missing = required - set(raw.columns)
                if missing:
                    continue

                selected = raw[
                    raw["SYMBOL"].astype(str).str.strip().isin(SYMBOLS)
                    & (raw["SERIES"].astype(str).str.strip() == "EQ")
                ].copy()
                if selected.empty:
                    continue

                selected = selected.rename(
                    columns={
                        "HIGH_PRICE": "High",
                        "LOW_PRICE": "Low",
                        "CLOSE_PRICE": "Close",
                        "TTL_TRD_QNTY": "Volume",
                        "NO_OF_TRADES": "Trades",
                        "DELIV_QTY": "DeliveryQty",
                        "DELIV_PER": "DeliveryPct",
                    }
                )
                for column in [
                    "High", "Low", "Close", "Volume", "Trades", "DeliveryQty", "DeliveryPct"
                ]:
                    selected[column] = pd.to_numeric(selected[column], errors="coerce")
                selected = selected.dropna(
                    subset=["High", "Low", "Close", "Volume", "Trades", "DeliveryQty", "DeliveryPct"]
                )
                if not selected.empty:
                    selected["Symbol"] = selected["SYMBOL"].astype(str).str.strip()
                    return day, selected
            except (requests.RequestException, pd.errors.ParserError, ValueError) as exc:
                print(f"Could not read NSE data for {day}: {exc}")

    raise RuntimeError(
        f"No NSE bhavcopy with selected stock data found in the last {MAX_LOOKBACK_DAYS} days."
    )


def main(symbols: list[str] | None = None) -> pd.DataFrame:
    now = datetime.now(INDIA_TZ)
    market_open = is_regular_market_session(now)
    reference_date, data = get_latest_completed_data(now)
    if symbols is not None:
        requested = {symbol.strip().upper() for symbol in symbols}
        unsupported = requested - SYMBOL_SET
        if unsupported:
            raise ValueError(f"Unsupported symbol(s): {', '.join(sorted(unsupported))}.")
        if not requested:
            raise ValueError("Provide at least one supported NSE symbol.")
        data = data[data["Symbol"].str.upper().isin(requested)]
        found = set(data["Symbol"].str.upper())
        missing = requested - found
        if missing:
            print(f"No completed-session data for: {', '.join(sorted(missing))}")
        if data.empty:
            raise RuntimeError(
                f"No completed-session market data is available for {', '.join(sorted(requested))}."
            )
    target = "Today (market session in progress)" if market_open else "Next trading session"

    results = []
    for _, row in data.iterrows():
        symbol = row["Symbol"]
        try:
            predicted_open = predict_open(
                symbol=symbol,
                high=float(row["High"]),
                low=float(row["Low"]),
                close=float(row["Close"]),
                volume=int(row["Volume"]),
                trades=int(row["Trades"]),
                delivery_qty=int(row["DeliveryQty"]),
                delivery_pct=float(row["DeliveryPct"]),
            )
        except (FileNotFoundError, ValueError) as exc:
            print(f"Skipping {symbol}: {exc}")
            continue

        results.append(
            {
                "Symbol": symbol,
                "ReferenceDate": reference_date.isoformat(),
                "PredictionFor": target,
                "PredictedOpen": round(predicted_open, 2),
                "ReferenceClose": float(row["Close"]),
            }
        )

    if not results:
        raise RuntimeError("No predictions created. Train the per-symbol models first.")

    output = pd.DataFrame(results).sort_values("Symbol").reset_index(drop=True)
    output.to_csv(OUTPUT_FILE, index=False)
    print(f"Using completed-session data from {reference_date}.")
    print(f"Saved {len(output)} prediction(s) to {OUTPUT_FILE}")
    return output


if __name__ == "__main__":
    main()
