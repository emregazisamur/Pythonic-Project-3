# Module: notifiers.py
# Open task pool: Any team member can implement the Notifier hierarchy and alert dispatcher.
# Covered PDF Topics: Week 10 - ABC & @abstractmethod (Notice example), super(), Polymorphism, LSP

from abc import ABC, abstractmethod
import logging
import secrets
import time
import requests
from models import Alert, User

logger = logging.getLogger(__name__)

class Notifier(ABC):
    """
    Purpose: Abstract notification contract providing shared message sanitization and polymorphic send().
    """

    def clean_message(self, text: str, max_length: int = 4000) -> str:
        """
        Purpose: Strips whitespace and safely truncates messages to channel limits.
        """
        ...
        text = text.strip()
        if len(text) <= max_length:
            return text
        return text[: max_length - 1].rstrip() + "…"  # the ellipsis counts towards max_length

    @abstractmethod
    def send(self, user: User, alert: Alert) -> str:
        """
        Purpose: Delivers an alert to the target user and returns a delivery acknowledgment string.
        """
        ...


class TelegramNotifier(Notifier):
    """
    Purpose: Sends notifications via Telegram Bot API sendMessage endpoint.
    """

    def __init__(self, bot_token: str, timeout_sec: float = 8.0) -> None:
        if not bot_token or not bot_token.strip():
            raise ValueError("bot_token must not be empty")
        self._bot_token = bot_token.strip()
        self._timeout_sec = timeout_sec

    def _api_get(self, method: str, params: dict[str, object] | None = None, timeout: float | None = None) -> dict:
        url = f"https://api.telegram.org/bot{self._bot_token}/{method}"
        try:
            response = requests.get(url, params=params, timeout=timeout or self._timeout_sec)
        except requests.RequestException as exc:
            raise ConnectionError(f"Telegram request failed: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise ConnectionError(f"Telegram API returned HTTP {response.status_code}")
        data = response.json()
        if not data.get("ok"):
            raise ConnectionError("Telegram API returned ok=false")
        return data["result"]

    def get_bot_username(self) -> str:
        """
        Purpose: Fetches the bot's public @username via getMe to build a clickable t.me deep link.
        """
        result = self._api_get("getMe")
        username = result.get("username")
        if not username:
            raise ConnectionError("Bot username could not be retrieved from Telegram")
        return str(username)

    def link_chat_id(self, timeout_sec: int = 90) -> int:
        """
        Purpose: Generates a t.me deep link, listens for any message or /start from the user,
                 sends a confirmation reply on Telegram, and returns the numeric chat_id.
        """
        username = self.get_bot_username()
        pairing_code = secrets.token_hex(4)

        existing = self._api_get("getUpdates", params={"timeout": 0})
        offset = max((u["update_id"] for u in existing), default=-1) + 1

        print("\n--- Telegram Auto-Link ---")
        print(f"1. Open this link in Telegram: https://t.me/{username}?start={pairing_code}")
        print("2. Press 'Start' (or send any message like 'hi' in the bot chat).")
        print(f"Waiting up to {timeout_sec} seconds for confirmation...\n")

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            remaining = max(1, min(5, int(deadline - time.monotonic())))
            updates = self._api_get(
                "getUpdates",
                params={"offset": offset, "timeout": remaining},
                timeout=remaining + 4.0,
            )
            for update in updates:
                offset = update["update_id"] + 1
                msg = update.get("message") or update.get("edited_message")
                if not msg or "chat" not in msg:
                    continue
                chat = msg["chat"]
                if chat.get("type") != "private":
                    continue

                chat_id = int(chat["id"])
                # Send instant confirmation back to Telegram so the user sees it worked
                try:
                    requests.post(
                        f"https://api.telegram.org/bot{self._bot_token}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Connected to Game Sales Hunter! You will receive price alerts here.",
                        },
                        timeout=self._timeout_sec,
                    )
                except requests.RequestException:
                    pass

                print(f"Telegram linked successfully! (chat_id={chat_id})")
                return chat_id

        raise TimeoutError("Timed out waiting for Telegram message. You can also pass --chat-id manually.")

    def send(self, user: User, alert: Alert) -> str:
        """
        Purpose: Cleans message via super().clean_message() and sends POST request to Telegram API.
        """
        text = super().clean_message(alert.message)
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        try:
            response = requests.post(
                url,
                json={"chat_id": user.telegram_chat_id, "text": text},
                timeout=self._timeout_sec,
            )
        except requests.RequestException as exc:
            raise ConnectionError(f"Telegram request failed: {type(exc).__name__}") from None

        if response.status_code != 200:
            description = ""
            try:
                description = str(response.json().get("description", ""))
            except ValueError:
                pass
            raise ConnectionError(
                f"Telegram API returned HTTP {response.status_code} {description}".strip()
            )
        try:
            message_id = response.json()["result"]["message_id"]
        except (ValueError, KeyError, TypeError):
            raise ConnectionError("Telegram API returned an unexpected response") from None
        return f"telegram: sent to {user.name} (message_id={message_id})"

class ConsoleNotifier(Notifier):
    """
    Purpose: Prints formatted 'ALERT: ...' messages to stdout for local testing and offline demos.
    """

    def send(self, user: User, alert: Alert) -> str:
        """
        Purpose: Outputs alert text to terminal and returns confirmation string.
        """
        ...
        print(f"ALERT: [{alert.rule_type}] {user.name} - {self.clean_message(alert.message)}")
        return f"console: printed alert for {user.name}"


def dispatch_alerts(notifiers: list[Notifier], user: User, alerts: list[Alert]) -> list[str]:
    """
    Purpose: Iterates over a polymorphic list[Notifier] to deliver all new alerts across channels.
    """
    acknowledgments: list[str] = []
    for alert in alerts:
        for notifier in notifiers:
            try:
                acknowledgments.append(notifier.send(user, alert))
            except Exception as exc:
                logger.warning(
                    "%s failed for alert %s (%s): %s",
                    type(notifier).__name__, alert.id, alert.rule_type, exc,
                )
    return acknowledgments