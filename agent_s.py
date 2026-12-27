"""Interactive stock assistant using Ollama, NSE predictions, and Telegram."""
import logging
from zoneinfo import ZoneInfo
from typing import Annotated, Sequence, TypedDict

from apscheduler.schedulers.background import BackgroundScheduler
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from fetch_today import main as fetch_today_data
from message_t import sendmessage
from predictor import classify_open_move, predict_open
from symbols import SUPPORTED_SYMBOLS, SYMBOL_SET, normalize_text, resolve_symbol


logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], add_messages]


@tool
def predict_tool(
    symbol: str,
    high: float,
    low: float,
    close: float,
    volume: int,
    trades: int,
    delivery_qty: int,
    delivery_pct: float,
) -> float:
    """Predict the next open from the latest completed session values.
    Args:
        symbol: NSE ticker symbol.
        high: High price from the latest completed session.
        low: Low price from the latest completed session.
        close: Close price from the latest completed session.
        volume: Volume from the latest completed session.
        trades: Number of trades from the latest completed session.
        delivery_qty: Delivery quantity from the latest completed session.
        delivery_pct: Delivery percentage from the latest completed session."""
    return predict_open(
        symbol, high, low, close, volume, trades, delivery_qty, delivery_pct
    )


@tool
def fetch_today_tool(symbol: str) -> dict:
    """Fetch and return the latest opening prediction for one supported NSE symbol."""
    symbol = symbol.upper().strip()
    if symbol not in SYMBOL_SET:
        raise ValueError(f"Unsupported symbol {symbol}. Choose one of: {', '.join(SUPPORTED_SYMBOLS)}.")
    try:
        predictions = fetch_today_data(symbols=[symbol])
    except SystemExit as exc:
        raise RuntimeError(str(exc)) from exc
    matches = predictions[predictions["Symbol"].str.upper() == symbol]
    if matches.empty:
        raise ValueError(f"No prediction is available for {symbol}.")
    return matches.iloc[0].to_dict()


@tool
def predict_all_stocks_tool(symbols: list[str]) -> list[dict]:
    """Predict the next open for every symbol supplied in the symbols list."""
    normalized_symbols = list(dict.fromkeys(symbol.strip().upper() for symbol in symbols))
    if not normalized_symbols:
        raise ValueError("Provide at least one supported NSE symbol.")
    unsupported = set(normalized_symbols) - SYMBOL_SET
    if unsupported:
        raise ValueError(f"Unsupported symbol(s): {', '.join(sorted(unsupported))}.")
    try:
        predictions = fetch_today_data(symbols=normalized_symbols)
    except SystemExit as exc:
        raise RuntimeError(str(exc)) from exc

    results = predictions.to_dict(orient="records")
    for result in results:
        result["Move"] = classify_open_move(
            float(result["ReferenceClose"]), float(result["PredictedOpen"])
        )
    return results


@tool
def send_message_tool(message: str) -> str:
    """Send a message to the configured Telegram chat."""
    sendmessage(message)
    return "Telegram message sent successfully."

@tool
def classify_open_move_tool(reference_close: float, predicted_open: float) -> str:
    """Classify the predicted open relative to the previous session close.
    Args:
        reference_close: Most recent completed-session close.
        predicted_open: Predicted next-session opening price."""
    return classify_open_move(reference_close, predicted_open)


TOOLS = [
    predict_tool,
    fetch_today_tool,
    predict_all_stocks_tool,
    send_message_tool,
    classify_open_move_tool,
]
MODEL_NAME = "qwen3.5:0.8b"
llm = ChatOllama(
    model=MODEL_NAME,
    base_url="http://127.0.0.1:11434",
    temperature=0,
    num_predict=250,
).bind_tools(TOOLS)

SYSTEM_PROMPT = SystemMessage(
    content=(
        "You are a stock assistant. For a request to predict a supported NSE "
        "symbol's next opening price, call fetch_today_tool with that symbol. "
        "For a request covering all supported stocks, call predict_all_stocks_tool "
        f"and pass every supported symbol in its symbols list: {', '.join(SUPPORTED_SYMBOLS)}. "
        "Use classify_open_move_tool to classify the opening gap as Bullish or Bearish. "
        "Use predict_tool only when the user provides all required completed-session "
        "market values. After every successful prediction, call send_message_tool "
        "with the predicted price and Bullish or Bearish result. Never claim a tool "
        "succeeded if it returned an error."
    )
)


def process(state: AgentState) -> AgentState:
    response = llm.invoke([SYSTEM_PROMPT, *state["messages"]])
    return {"messages": [response]}


def should_continue(state: AgentState) -> str:
    return "continue" if state["messages"][-1].tool_calls else "end"


graph = StateGraph(AgentState)
graph.add_node("process", process)
graph.add_node("tool_node", ToolNode(tools=TOOLS))
graph.add_edge(START, "process")
graph.add_conditional_edges("process", should_continue, {"continue": "tool_node", "end": END})
graph.add_edge("tool_node", "process")
agent = graph.compile()


def handle_stock_prediction(user_text: str) -> str | None:
    """Directly route clear symbol prediction requests without relying on tool choice."""
    lower_text = user_text.lower()
    normalized_text = normalize_text(user_text)
    all_stocks_request = any(
        phrase in normalized_text
        for phrase in (
            "all stock", "every stock", "all symbol", "every symbol",
            "all compan", "every compan",
        )
    )
    if all_stocks_request:
        results = predict_all_stocks_tool.invoke({"symbols": list(SUPPORTED_SYMBOLS)})
        if not results:
            return "No stock predictions were available. Check that the models and market data are ready."
        lines = [
            f"{row['Symbol']}: predicted open {row['PredictedOpen']} | "
            f"reference close {row['ReferenceClose']} | {row['Move']}"
            for row in results
        ]
        response = "All stock predictions:\n" + "\n".join(lines)
        try:
            send_message_tool.invoke({"message": response})
            response += "\nSent to Telegram."
        except Exception as exc:
            logger.exception("Could not send all-stock prediction to Telegram")
            response += f"\nTelegram send failed ({type(exc).__name__}): {exc}"
        return response

    # Route ticker and company-name requests directly so results do not depend
    # on whether the local language model chooses to call a tool.
    prediction_request = any(
        word in lower_text for word in ("predict", "opening", "open price")
    )
    symbol = resolve_symbol(user_text)
    if symbol is None and not prediction_request:
        return None
    if symbol is None:
        return f"Please include one supported company name or ticker. Supported tickers: {', '.join(SUPPORTED_SYMBOLS)}."
    result = fetch_today_tool.invoke({"symbol": symbol})
    move = classify_open_move(
        float(result["ReferenceClose"]), float(result["PredictedOpen"])
    )
    response = (
        f"{result['Symbol']} predicted open: {result['PredictedOpen']} "
        f"(reference close: {result['ReferenceClose']}, data date: {result['ReferenceDate']}; "
        f"for {result['PredictionFor']}). Move: {move}."
    )
    # Stock lookups are also Telegram alerts, as requested for this assistant.
    try:
        send_message_tool.invoke({"message": response})
        response += " Sent to Telegram."
    except Exception as exc:
        logger.exception("Could not send %s prediction to Telegram", symbol)
        response += f" Telegram send failed ({type(exc).__name__}): {exc}"
    return response


def handle_greeting(user_text: str) -> str | None:
    """Reply to common greetings without requiring the local model to be running."""
    greeting = normalize_text(user_text).strip(" .,!?")
    if greeting in {"hi", "hello", "hey", "good morning", "good afternoon", "good evening"}:
        return "Hi! Ask me for a stock prediction, such as 'predict RELIANCE' or 'all stocks'."
    return None


def send_scheduled_all_stock_predictions() -> None:
    """Send all supported stock opening predictions to Telegram."""
    try:
        response = handle_stock_prediction("all stocks")
        logger.info("Scheduled all-stock prediction completed: %s", response)
    except Exception:
        logger.exception("Scheduled all-stock prediction failed")


def main() -> None:
    scheduler = BackgroundScheduler(timezone=ZoneInfo("Asia/Kolkata"))
    scheduler.add_job(
        send_scheduled_all_stock_predictions,
        trigger="cron",
        hour=15,
        minute=45,
        id="daily_all_stock_predictions",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    logger.info("Daily all-stock Telegram predictions scheduled for 3:45 PM IST.")

    messages: list[BaseMessage] = []
    try:
        while True:
            user_text = input("Enter: ").strip()
            if user_text.lower() == "exit":
                break
            if not user_text:
                continue

            try:
                direct_response = handle_stock_prediction(user_text)
                if direct_response is None:
                    direct_response = handle_greeting(user_text)
                if direct_response is not None:
                    print(direct_response)
                    messages.extend(
                        [HumanMessage(content=user_text), AIMessage(content=direct_response)]
                    )
                    continue

                result = agent.invoke(
                    {"messages": [*messages, HumanMessage(content=user_text)]}
                )
                messages = list(result["messages"])
                answer = messages[-1]
                if isinstance(answer, AIMessage) and answer.content:
                    print(answer.content)
                else:
                    print("The model returned no text. Try asking with a supported stock symbol.")
            except (ValueError, RuntimeError, FileNotFoundError) as exc:
                logger.warning("Request failed: %s", exc)
                print(f"Request failed: {exc}")
            except Exception as exc:
                if type(exc).__name__ == "ConnectError":
                    logger.warning("Ollama is unavailable; start Ollama and retry.")
                    print("The AI assistant is unavailable right now. Start Ollama, then try again.")
                else:
                    logger.exception("Unexpected assistant failure")
                    print(f"Unexpected error ({type(exc).__name__}): {exc}. See the log above.")
    finally:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()
