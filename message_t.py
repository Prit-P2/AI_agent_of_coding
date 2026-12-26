"""Send Telegram messages or run the bot's optional polling loop."""
import os

import telebot
from dotenv import load_dotenv


load_dotenv()
API_KEY = os.getenv("API_KEY")
CHAT_ID = os.getenv("CHAT_ID")


def _make_bot() -> telebot.TeleBot:
    if not API_KEY:
        raise RuntimeError("API_KEY is missing from the .env file.")
    return telebot.TeleBot(API_KEY)


def sendmessage(message: str) -> None:
    """Send a message to the CHAT_ID configured in .env."""
    if not CHAT_ID:
        raise RuntimeError("CHAT_ID is missing from the .env file.")
    _make_bot().send_message(CHAT_ID, message)


def start(message) -> None:
    """Reply to /start when the optional polling loop is running."""
    bot = _make_bot()
    bot.send_message(message.chat.id, f"Hello! {message.from_user.first_name}, I am your bot.")
    bot.send_message(message.chat.id, "Please enter the stock symbol you want to query:")


def main() -> None:
    """Start listening for Telegram updates when this file is run directly."""
    bot = _make_bot()
    bot.message_handler(commands=["start"])(start)
    if CHAT_ID:
        bot.send_message(CHAT_ID, "Bot has started and is ready to receive messages.")
    bot.infinity_polling()


if __name__ == "__main__":
    main()
