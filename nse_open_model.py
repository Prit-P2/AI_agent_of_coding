"""Train one open-price model per symbol in stocks_history.csv.

Install first: pip install catboost pandas numpy
Run fetch_n.py first and collect enough history for each symbol.
"""
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostRegressor


HISTORY_FILE = Path("stocks_history.csv")
PREDICTIONS_FILE = Path("stocks_open_predictions.csv")
MODEL_DIR = Path("models")
MINIMUM_ROWS = 100
FEATURES = [
    "High",
    "Low",
    "Close",
    "Volume",
    "Trades",
    "DeliveryQty",
    "DeliveryPct",
]


def make_features(
    history: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """Use only the previous trading day's values to predict the open gap."""
    previous = history[FEATURES].shift(1).add_prefix("Prev_")
    previous["Prev_Range"] = (
        previous["Prev_High"] - previous["Prev_Low"]
    ) / previous["Prev_Close"].replace(0, np.nan)
    target = history["Open"] / previous["Prev_Close"] - 1

    valid = previous.notna().all(axis=1) & target.notna()
    valid &= np.isfinite(previous).all(axis=1) & np.isfinite(target)
    actual_open = history.loc[valid, "Open"]
    return (
        previous.loc[valid].reset_index(drop=True),
        target.loc[valid].reset_index(drop=True),
        actual_open.reset_index(drop=True),
    )


def main() -> None:
    if not HISTORY_FILE.exists():
        raise SystemExit(f"{HISTORY_FILE} not found. Run fetch_n.py first.")

    data = pd.read_csv(HISTORY_FILE, parse_dates=["Date"])
    required = {"Date", "Symbol", "Open", *FEATURES}
    missing = required - set(data.columns)
    if missing:
        raise SystemExit(f"{HISTORY_FILE} is missing columns: {', '.join(sorted(missing))}")

    predictions = []
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for symbol, history in data.groupby("Symbol", sort=True):
        history = history.sort_values("Date").drop_duplicates("Date").reset_index(drop=True)
        if len(history) < MINIMUM_ROWS:
            print(f"Skipping {symbol}: found {len(history)} rows; need {MINIMUM_ROWS}.")
            continue

        X, y, actual_open = make_features(history)
        if len(X) < MINIMUM_ROWS - 1:
            print(f"Skipping {symbol}: not enough complete rows after cleaning.")
            continue

        # Keep validation and test periods later than training to avoid
        # training on prices that occur after the rows being evaluated.
        train_end = int(len(X) * 0.70)
        validation_end = int(len(X) * 0.85)
        if train_end < 2 or validation_end <= train_end or validation_end >= len(X):
            print(f"Skipping {symbol}: not enough rows for chronological evaluation.")
            continue

        model = CatBoostRegressor(
            iterations=1000,
            learning_rate=0.02,
            depth=4,
            loss_function="MAE",
            random_seed=42,
            verbose=0,
        )
        model.fit(
            X.iloc[:train_end],
            y.iloc[:train_end],
            eval_set=(X.iloc[train_end:validation_end], y.iloc[train_end:validation_end]),
            early_stopping_rounds=50,
        )

        test_X = X.iloc[validation_end:]
        test_open = actual_open.iloc[validation_end:].reset_index(drop=True)
        previous_close = test_X["Prev_Close"].reset_index(drop=True)
        predicted_open = previous_close * (1 + model.predict(test_X))
        model_mae = float(np.mean(np.abs(test_open.to_numpy() - predicted_open)))
        baseline_mae = float(np.mean(np.abs(test_open.to_numpy() - previous_close.to_numpy())))

        # Keep the held-out metrics honest, then fit the deployed model using
        # every usable row so its next-session forecast uses the newest data.
        best_iteration = model.get_best_iteration()
        production_iterations = best_iteration + 1 if best_iteration >= 0 else 1000
        production_model = CatBoostRegressor(
            iterations=production_iterations,
            learning_rate=0.02,
            depth=4,
            loss_function="MAE",
            random_seed=42,
            verbose=0,
        )
        production_model.fit(X, y)

        latest = history.iloc[-1]
        latest_features = pd.DataFrame(
            [{f"Prev_{column}": latest[column] for column in FEATURES}]
        )
        latest_features["Prev_Range"] = (
            latest["High"] - latest["Low"]
        ) / latest["Close"]
        latest_features = latest_features[X.columns]
        next_open = float(
            latest["Close"] * (1 + production_model.predict(latest_features)[0])
        )
        predictions.append(
            {
                "Symbol": symbol,
                "AsOfDate": latest["Date"].strftime("%Y-%m-%d"),
                "PredictedOpen": round(next_open, 2),
                "TestMAE": round(model_mae, 2),
                "PreviousCloseBaselineMAE": round(baseline_mae, 2),
                "HistoryRows": len(history),
            }
        )

        production_model.save_model(str(MODEL_DIR / f"{symbol}_open_model.cbm"))
        print(
            f"{symbol}: predicted next open {next_open:.2f}; "
            f"test MAE {model_mae:.2f}, baseline MAE {baseline_mae:.2f}"
        )

    if predictions:
        pd.DataFrame(predictions).to_csv(PREDICTIONS_FILE, index=False)
        print(f"Saved {len(predictions)} prediction(s) to {PREDICTIONS_FILE}")
    else:
        print("No predictions created. Collect more trading-day history and run again.")


if __name__ == "__main__":
    main()
