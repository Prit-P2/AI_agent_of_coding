"""Download daily NSE bhavcopy history for the supported symbols."""

import argparse
import io
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

from symbols import SUPPORTED_SYMBOLS, SYMBOL_SET


BASE_URL = "https://nsearchives.nseindia.com"
OUTPUT_FILE = Path("stocks_history.csv")
HEADERS = {"User-Agent": "Mozilla/5.0"}
RENAME_COLUMNS = {
    "DATE1": "Date",
    "SYMBOL": "Symbol",
    "SERIES": "Series",
    "OPEN_PRICE": "Open",
    "HIGH_PRICE": "High",
    "LOW_PRICE": "Low",
    "CLOSE_PRICE": "Close",
    "TTL_TRD_QNTY": "Volume",
    "NO_OF_TRADES": "Trades",
    "DELIV_QTY": "DeliveryQty",
    "DELIV_PER": "DeliveryPct",
}
HISTORY_COLUMNS = [column for column in RENAME_COLUMNS.values() if column != "Series"]


def bhavcopy_url(day: date) -> str:
    """Build the NSE archive URL for one calendar date."""
    return f"{BASE_URL}/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv"


def download_day(session: requests.Session, day: date, symbols: set[str]) -> pd.DataFrame:
    """Download and clean one day's rows for selected NSE symbols."""
    response = session.get(bhavcopy_url(day), timeout=30)
    if response.status_code != 200:
        print(f"{day}: skipped (HTTP {response.status_code}; likely holiday or unavailable)")
        return pd.DataFrame(columns=HISTORY_COLUMNS)

    frame = pd.read_csv(io.StringIO(response.text), skipinitialspace=True)
    frame.columns = frame.columns.str.strip()
    missing_columns = set(RENAME_COLUMNS) - set(frame.columns)
    if missing_columns:
        raise ValueError(f"Bhavcopy is missing columns: {', '.join(sorted(missing_columns))}")

    frame = frame.rename(columns=RENAME_COLUMNS)
    selected = frame[
        frame["Symbol"].astype(str).str.strip().isin(symbols)
        & (frame["Series"].astype(str).str.strip() == "EQ")
    ][HISTORY_COLUMNS].copy()
    if selected.empty:
        return selected

    selected["Date"] = pd.to_datetime(
        selected["Date"].astype(str).str.strip(), format="%d-%b-%Y", errors="coerce"
    )
    numeric_columns = [column for column in HISTORY_COLUMNS if column not in {"Date", "Symbol"}]
    for column in numeric_columns:
        selected[column] = pd.to_numeric(selected[column], errors="coerce")
    selected = selected.dropna(subset=HISTORY_COLUMNS)
    selected["Symbol"] = selected["Symbol"].astype(str).str.strip().str.upper()
    return selected


def _symbol_start_dates(
    symbols: list[str], requested_start: date | None, end_date: date
) -> dict[str, date]:
    """Use an explicit start or increment each symbol from its latest saved row."""
    if requested_start is not None:
        return {symbol: requested_start for symbol in symbols}

    if not OUTPUT_FILE.exists():
        default_start = end_date - timedelta(days=365)
        return {symbol: default_start for symbol in symbols}

    try:
        history = pd.read_csv(OUTPUT_FILE, usecols=["Date", "Symbol"], parse_dates=["Date"])
    except (ValueError, pd.errors.ParserError) as exc:
        raise ValueError(f"Could not read {OUTPUT_FILE}: {exc}. Use --start to rebuild history.") from exc

    history = history.dropna(subset=["Date", "Symbol"])
    latest_by_symbol = history.groupby(history["Symbol"].str.upper())["Date"].max()
    default_start = end_date - timedelta(days=365)
    return {
        symbol: (
            (latest_by_symbol[symbol].date() + timedelta(days=1))
            if symbol in latest_by_symbol.index
            else default_start
        )
        for symbol in symbols
    }


def fetch_history(
    symbols: list[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> pd.DataFrame:
    """Fetch and merge history; by default only fetch dates missing locally."""
    source_symbols = SUPPORTED_SYMBOLS if symbols is None else symbols
    selected_symbols = list(dict.fromkeys(symbol.upper().strip() for symbol in source_symbols))
    if not selected_symbols:
        raise ValueError("Provide at least one NSE symbol.")
    unsupported = set(selected_symbols) - SYMBOL_SET
    if unsupported:
        raise ValueError(f"Unsupported symbol(s): {', '.join(sorted(unsupported))}.")

    end_date = end_date or date.today()
    if start_date and start_date > end_date:
        raise ValueError("start_date must be on or before end_date.")
    starts = _symbol_start_dates(selected_symbols, start_date, end_date)
    earliest_start = min(starts.values())
    if earliest_start > end_date:
        print("History is already current for the selected symbols.")
        return pd.read_csv(OUTPUT_FILE, parse_dates=["Date"])

    new_rows = []
    with requests.Session() as session:
        session.headers.update(HEADERS)
        day = earliest_start
        while day <= end_date:
            active_symbols = {symbol for symbol in selected_symbols if starts[symbol] <= day}
            if day.weekday() < 5 and active_symbols:
                try:
                    rows = download_day(session, day, active_symbols)
                    if not rows.empty:
                        new_rows.append(rows)
                    print(f"{day}: checked")
                except (requests.RequestException, pd.errors.ParserError, ValueError) as exc:
                    print(f"{day}: failed: {exc}")
                time.sleep(1)
            day += timedelta(days=1)

    if OUTPUT_FILE.exists():
        existing = pd.read_csv(OUTPUT_FILE, parse_dates=["Date"])
    else:
        existing = pd.DataFrame(columns=HISTORY_COLUMNS)
    pieces = [existing, *new_rows]
    history = pd.concat(pieces, ignore_index=True)
    if history.empty:
        raise RuntimeError("No history is available. Check the date range and NSE access.")

    history["Date"] = pd.to_datetime(history["Date"], errors="coerce")
    history = history.dropna(subset=HISTORY_COLUMNS)
    history["Symbol"] = history["Symbol"].astype(str).str.strip().str.upper()
    history = (
        history.drop_duplicates(subset=["Symbol", "Date"], keep="last")
        .sort_values(["Symbol", "Date"])
        .reset_index(drop=True)
    )
    history.to_csv(OUTPUT_FILE, index=False, date_format="%Y-%m-%d")
    print(
        f"Saved {len(history)} row(s) for {history['Symbol'].nunique()} symbol(s) "
        f"to {OUTPUT_FILE}."
    )
    return history


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, help="Inclusive start date (YYYY-MM-DD).")
    parser.add_argument("--end", type=date.fromisoformat, help="Inclusive end date (YYYY-MM-DD).")
    parser.add_argument("--symbols", nargs="+", choices=SUPPORTED_SYMBOLS, help="Symbols to download.")
    args = parser.parse_args()
    end_date = args.end or date.today()
    if args.start and args.start > end_date:
        parser.error("--start must be on or before --end.")
    fetch_history(args.symbols, args.start, end_date)


if __name__ == "__main__":
    main()
