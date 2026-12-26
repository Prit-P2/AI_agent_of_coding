# NSE Stock Prediction Assistant

A Python project that downloads NSE daily market data, trains a CatBoost model per supported stock, predicts the next session's opening price, and can send results to Telegram.

## Risk disclosure

Predictions may be wrong and do not guarantee future results. This project is for informational and educational purposes only; it does not provide investment advice or a recommendation to buy or sell securities. Verify information independently and consult a qualified financial adviser before making investment decisions. Investing involves risk, including loss of capital. This disclosure does not guarantee legal protection or remove any obligations that may apply to you.

## Setup

Use Python 3.10 or newer. From the project folder, create a virtual environment and install the pinned Python dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your Telegram bot token and destination chat ID:

```dotenv
API_KEY=your_telegram_bot_api_token
CHAT_ID=your_telegram_chat_id
```

Keep `.env` private; it is excluded from Git.

### Find your Telegram chat ID

Temporarily add this line inside the `start(message)` function in `message_t.py`:

```python
bot.send_message(message.chat.id, f"Your chat ID is {message.chat.id}")
```

Start the bot with `python message_t.py`, open it in Telegram, and send `/start`. Copy the reply into `CHAT_ID` in `.env`, remove the temporary line, and restart the bot or assistant.

### Install Ollama

The interactive assistant uses Ollama in addition to the Python packages. Install and start Ollama, then download the model configured in `agent_s.py`:

```powershell
ollama pull qwen3.5:0.8b
```

## Collect data and train models

Run:

```powershell
python fetch_n.py
python nse_open_model.py
```

On a new checkout, `fetch_n.py` collects roughly the last year of history. On later runs, it fetches dates after each symbol's latest saved row and merges the new data into `stocks_history.csv`. To rebuild or collect a different range, pass dates in ISO format:

```powershell
python fetch_n.py --start 2024-01-01
```

Each symbol needs at least 100 usable rows to train. Symbols with insufficient data are skipped. Training reports chronological holdout MAE and a previous-close baseline MAE, then refits the saved production model using all available rows.

## Run predictions

Start the interactive assistant:

```powershell
python agent_s.py
```

Enter a supported ticker or company name, or ask for all stock predictions. Predictions include the expected opening price and whether it is above or below the reference close. This label describes the predicted opening gap; it does not predict the rest of the trading day. If Telegram is configured, results are sent there. Type `exit` to stop.

To fetch predictions without the assistant and save them to `todays_open_predictions.csv`, run:

```powershell
python fetch_today.py
```

To fetch current quotes from NSE with Yahoo Finance as a fallback and save them to `stock_data.json`, run:

```powershell
python stock_scrab_data.py
```

## Customize supported symbols

Edit `SUPPORTED_SYMBOLS` in `symbols.py` to maintain the ticker list in one place. Update `COMPANY_ALIASES` in the same file when users should be able to enter a company name. Run `python fetch_n.py --start YYYY-MM-DD` to collect history for newly added tickers, then run `python nse_open_model.py` to train their models.

## Tests

Run the local unit tests with Python's built-in test runner:

```powershell
python -m unittest discover -s tests
```
