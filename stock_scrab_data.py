"""Fetch a stock quote from NSE India."""

from pathlib import Path

import json
import requests

from symbols import SUPPORTED_SYMBOLS

# NSE symbols read from the supplied workbook. Keep the NSE codes here; the
# descriptive company names in the workbook are not accepted by the quote API.
SYMBOLS = SUPPORTED_SYMBOLS
BASE_URL = "https://www.nseindia.com"
QUOTE_API = f"{BASE_URL}/api/quote-equity"
YAHOO_CHART_API = "https://query1.finance.yahoo.com/v8/finance/chart"


def get_stock_quote(symbol: str) -> dict:
    """Get quote JSON from NSE using a session initialized with NSE cookies."""
    quote_page = f"{BASE_URL}/get-quote/equity/{symbol}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": BASE_URL,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }

    with requests.Session() as session:
        session.headers.update(headers)
        # NSE may require cookies created by visiting its home and quote pages.
        session.get(BASE_URL, headers={"Accept": "text/html,*/*"}, timeout=20).raise_for_status()
        session.get(
            quote_page,
            headers={"Accept": "text/html,*/*", "Referer": BASE_URL + "/"},
            timeout=20,
        ).raise_for_status()
        response = session.get(
            QUOTE_API,
            params={"symbol": symbol},
            headers={"Referer": quote_page},
            timeout=20,
        )
        if response.status_code == 403:
            raise RuntimeError(
                "NSE blocked this automated request (HTTP 403). NSE's site may "
                "require a browser challenge or restrict your network/IP. Try "
                "again later, or use an approved market-data API."
            )
        response.raise_for_status()
        try:
            data = response.json()
        except requests.exceptions.JSONDecodeError as exc:
            raise RuntimeError(
                "NSE did not return JSON. The request may have been blocked; "
                "try again later or use an approved market-data provider."
            ) from exc

    if not isinstance(data, dict) or "priceInfo" not in data:
        raise RuntimeError(
            f"NSE returned an unexpected response for {symbol}: "
            f"{json.dumps(data)[:300]}"
        )
    return data


def get_yahoo_quote(symbol: str) -> dict:
    """Fallback quote from Yahoo Finance (NSE ticker suffix is .NS)."""
    response = requests.get(
        f"{YAHOO_CHART_API}/{symbol}.NS",
        params={"range": "1d", "interval": "1m"},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    results = payload.get("chart", {}).get("result") or []
    if not results:
        error = payload.get("chart", {}).get("error")
        raise RuntimeError(f"Yahoo Finance returned no quote data: {error}")

    meta = results[0].get("meta", {})
    price = meta.get("regularMarketPrice")
    previous_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    if price is None:
        raise RuntimeError("Yahoo Finance response did not include a current price.")

    change = price - previous_close if previous_close is not None else None
    change_percent = (change / previous_close * 100) if change is not None and previous_close else None
    return {
        "source": "Yahoo Finance",
        "symbol": meta.get("symbol", f"{symbol}.NS"),
        "last_price": price,
        "change": change,
        "change_percent": change_percent,
        "currency": meta.get("currency"),
    }


def get_stock_result(symbol: str) -> dict:
    result = None
    nse_error = None

    try:
        data = get_stock_quote(symbol)
    except requests.exceptions.RequestException as exc:
        nse_error = str(exc)
    except RuntimeError as exc:
        nse_error = str(exc)
    else:
        price_info = data["priceInfo"]
        result = {
            "source": "NSE India",
            "symbol": (data.get("info") or {}).get("symbol", symbol),
            "last_price": price_info.get("lastPrice"),
            "change": price_info.get("change"),
            "change_percent": price_info.get("pChange"),
            "currency": "INR",
        }

    if result is None:
        try:
            result = get_yahoo_quote(symbol)
        except (requests.exceptions.RequestException, RuntimeError) as exc:
            raise SystemExit(
                f"NSE failed: {nse_error}\nYahoo Finance fallback failed: {exc}"
            ) from exc

    print(f"Stock quote for {symbol} from {result['source']}: {result['last_price']}")
    return result


def main(symbols: list[str] | None = None) -> list[dict]:
    symbols = SYMBOLS if symbols is None else symbols
    results = []
    for symbol in symbols:
        try:
            results.append(get_stock_result(symbol))
        except SystemExit as exc:
            # Keep processing the remaining workbook symbols when one quote
            # cannot be fetched.
            print(f"Stock quote for {symbol} failed: {exc}")

    output_path = Path("stock_data.json")
    output_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(results)} quote(s) to {output_path}")
    return results


if __name__ == "__main__":
    main()
