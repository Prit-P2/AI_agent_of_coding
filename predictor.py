"""Predict a stock's next opening price with a saved CatBoost model."""
from pathlib import Path
import math
from numbers import Real

import pandas as pd
from catboost import CatBoostRegressor


DEFAULT_MODEL_DIR = Path("models")


def classify_open_move(reference_close: float, predicted_open: float) -> str:
    """Classify the predicted open relative to the previous session close."""
    if not math.isfinite(reference_close) or not math.isfinite(predicted_open):
        raise ValueError("Prices must be finite numbers.")
    return "Bullish" if predicted_open >= reference_close else "Bearish"


def predict_open(
    symbol: str,
    high: float,
    low: float,
    close: float,
    volume: int,
    trades: int,
    delivery_qty: int,
    delivery_pct: float,
    model_dir: str | Path = DEFAULT_MODEL_DIR,
) -> float:
    """Predict the next open using the latest completed trading day's data.

    The arguments must describe the same most recent trading day. The matching
    model is loaded from ``<model_dir>/<symbol>_open_model.cbm``. The return
    value is the predicted opening price in the stock's currency (INR for NSE).

    Args:
        symbol: NSE ticker symbol whose saved model should be used, such as
            ``"IDEA"``. The model filename is made from this symbol.
        high: High price from the latest completed trading day.
        low: Low price from the latest completed trading day.
        close: Closing price from the latest completed trading day. Must be
            greater than zero.
        volume: Total traded quantity for the latest completed trading day.
        trades: Number of trades for the latest completed trading day.
        delivery_qty: Delivery quantity for the latest completed trading day.
        delivery_pct: Delivery percentage for the latest completed trading
            day, using the same scale as the history CSV (for example, 41.7).
        model_dir: Directory containing the saved ``*_open_model.cbm`` files.
            Defaults to ``models``.

    Returns:
        Predicted next opening price as a float.

    Raises:
        ValueError: If a numeric input is non-finite, close is not positive,
            or high is lower than low.
        FileNotFoundError: If the saved model for the symbol is missing.
    """
    values = {
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "trades": trades,
        "delivery_qty": delivery_qty,
        "delivery_pct": delivery_pct,
    }
    for name, value in values.items():
        if not isinstance(value, Real) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
    if close <= 0:
        raise ValueError("close must be greater than zero")
    if high < low:
        raise ValueError("high must be greater than or equal to low")

    model_path = Path(model_dir) / f"{symbol.upper()}_open_model.cbm"
    if not model_path.is_file():
        raise FileNotFoundError(
            f"Model for {symbol.upper()} not found at {model_path}. "
            "Run nse_open_model.py first and ensure that symbol has enough history."
        )

    model = CatBoostRegressor()
    model.load_model(str(model_path))
    features = pd.DataFrame(
        [
            {
                "Prev_High": high,
                "Prev_Low": low,
                "Prev_Close": close,
                "Prev_Volume": volume,
                "Prev_Trades": trades,
                "Prev_DeliveryQty": delivery_qty,
                "Prev_DeliveryPct": delivery_pct,
                "Prev_Range": (high - low) / close,
            }
        ]
    )
    predicted_gap = float(model.predict(features)[0])
    return close * (1 + predicted_gap)
