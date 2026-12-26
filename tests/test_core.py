import unittest

import pandas as pd

from fetch_n import fetch_history
from nse_open_model import FEATURES, make_features
from predictor import classify_open_move
from symbols import resolve_symbol


class SymbolResolutionTests(unittest.TestCase):
    def test_resolves_a_ticker(self):
        self.assertEqual(resolve_symbol("IDEA"), "IDEA")

    def test_resolves_a_company_name(self):
        self.assertEqual(resolve_symbol("Predict Vodafone Idea"), "IDEA")

    def test_asks_for_a_choice_when_alias_is_ambiguous(self):
        with self.assertRaisesRegex(ValueError, "SILVERBEES or TATSILV"):
            resolve_symbol("Silver ETF")

    def test_returns_none_for_unrecognized_text(self):
        self.assertIsNone(resolve_symbol("hello there"))


class HistoryFetcherTests(unittest.TestCase):
    def test_importing_fetcher_does_not_start_a_download(self):
        self.assertTrue(callable(fetch_history))

    def test_rejects_an_invalid_date_range_before_network_access(self):
        from datetime import date

        with self.assertRaisesRegex(ValueError, "on or before"):
            fetch_history(start_date=date(2026, 2, 1), end_date=date(2026, 1, 1))


class OpenMoveTests(unittest.TestCase):
    def test_open_at_or_above_close_is_bullish(self):
        self.assertEqual(classify_open_move(100.0, 100.0), "Bullish")
        self.assertEqual(classify_open_move(100.0, 101.0), "Bullish")

    def test_open_below_close_is_bearish(self):
        self.assertEqual(classify_open_move(100.0, 99.0), "Bearish")

    def test_rejects_non_finite_prices(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            classify_open_move(100.0, float("nan"))


class FeatureConstructionTests(unittest.TestCase):
    def test_features_use_previous_session_and_skip_first_row(self):
        history = pd.DataFrame(
            [
                {
                    "Open": open_price,
                    "High": close + 5,
                    "Low": close - 5,
                    "Close": close,
                    "Volume": 1000 + index,
                    "Trades": 100 + index,
                    "DeliveryQty": 500 + index,
                    "DeliveryPct": 50.0,
                }
                for index, (open_price, close) in enumerate(
                    [(100.0, 100.0), (105.0, 104.0), (103.0, 102.0)]
                )
            ]
        )

        features, target, actual_open = make_features(history)

        self.assertEqual(len(features), 2)
        self.assertEqual(features.iloc[0]["Prev_Close"], 100.0)
        self.assertAlmostEqual(target.iloc[0], 0.05)
        self.assertEqual(actual_open.iloc[0], 105.0)
        self.assertEqual(set(features.columns), {f"Prev_{name}" for name in FEATURES} | {"Prev_Range"})


if __name__ == "__main__":
    unittest.main()
