# Module: notifiers.py
# Open task pool: Any team member can implement the Notifier hierarchy and alert dispatcher.
# Covered PDF Topics: Week 10 - ABC & @abstractmethod (Notice example), super(), Polymorphism, LSP

from abc import ABC, abstractmethod
from models import Alert, User
import logging
import requests
logger = logging.getLogger(__name__)


class Notifier(ABC):
    """
    Purpose: Abstract notification contract providing shared message sanitization and polymorphic send().
    PDF Topic: Week 10 Slides 61-64 (Notice ABC, shared clean helper, MRO, and super()).
    """

    def clean_message(self, text: str, max_length: int = 4000) -> str:
        """
        Purpose: Strips whitespace and safely truncates messages to channel limits.
        Args:
            text (str): Raw alert message.
            max_length (int): Maximum allowed character length.
        Returns:
            str: Sanitized message string.
        Raises: None.
        PDF Topic: Week 10 Slides 61 & 64 (Inherited concrete helper invoked via super()).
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
        Args:
            user (User): Recipient user entity.
            alert (Alert): Triggered alert record.
        Returns:
            str: Delivery confirmation summary.
        Raises:
            ConnectionError: If external delivery fails.
        PDF Topic: Week 10 Slides 61-63 (Abstract method and Liskov Substitution Principle).
        """
        ...


class TelegramNotifier(Notifier):
    """
    Purpose: Sends notifications via Telegram Bot API sendMessage endpoint.
    PDF Topic: Week 10 Slide 63 (Concrete Notifier subclass).
    """

    def __init__(self, bot_token: str, timeout_sec: float = 8.0) -> None:
        """
        Purpose: Initializes Telegram notifier with bot token loaded from environment.
        Args:
            bot_token (str): Secret token from BotFather.
            timeout_sec (float): HTTP timeout in seconds.
        Returns: None.
        Raises:
            ValueError: If bot_token is empty.
        PDF Topic: Week 10 Slide 54 & secret management.
        """
        ...
        if not bot_token or not bot_token.strip():
            raise ValueError("bot_token must not be empty")
        self._bot_token = bot_token.strip()
        self._timeout_sec = timeout_sec

    def send(self, user: User, alert: Alert) -> str:
        """
        Purpose: Cleans message via super().clean_message() and sends POST request to Telegram API.
        Args:
            user (User): Recipient user containing telegram_chat_id.
            alert (Alert): Alert to deliver.
        Returns:
            str: Acknowledgment string including Telegram message ID.
        Raises:
            ConnectionError: If Telegram API responds with a non-200 status.
        PDF Topic: Week 10 Slides 63-64 (Polymorphism and super()).
        """
        ...
        text = super().clean_message(alert.message)
        # The bot token is part of this URL, so it must never end up in an error message or log line.
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        try:
            response = requests.post(
                url,
                json={"chat_id": user.telegram_chat_id, "text": text},
                timeout=self._timeout_sec,
            )
        except requests.RequestException as exc:
            # "from None" hides the original exception, whose text contains the URL (and the token).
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
    PDF Topic: Week 10 Slide 63 (Polymorphic console channel) & Slide 80 (CLI ALERT output).
    """

    def send(self, user: User, alert: Alert) -> str:
        """
        Purpose: Outputs alert text to terminal and returns confirmation string.
        Args:
            user (User): Recipient user.
            alert (Alert): Alert to display.
        Returns:
            str: Console delivery confirmation.
        Raises: None.
        PDF Topic: Week 10 Slide 63.
        """
        ...
        print(f"ALERT: [{alert.rule_type}] {user.name} - {self.clean_message(alert.message)}")
        return f"console: printed alert for {user.name}"


def dispatch_alerts(notifiers: list[Notifier], user: User, alerts: list[Alert]) -> list[str]:
    """
    Purpose: Iterates over a polymorphic list[Notifier] to deliver all new alerts across channels.
    Args:
        notifiers (list[Notifier]): Active notification channels.
        user (User): Recipient user.
        alerts (list[Alert]): Newly generated alerts.
    Returns:
        list[str]: Acknowledgment strings from all successful deliveries.
    Raises: None (logs channel failures without blocking remaining notifiers).
    PDF Topic: Week 10 Slide 63 (Single loop over list[Notice]).
    """
    ...
    acknowledgments: list[str] = []
    for alert in alerts:
        for notifier in notifiers:
            try:
                acknowledgments.append(notifier.send(user, alert))
            except Exception as exc:  # one broken channel must not stop the others
                logger.warning(
                    "%s failed for alert %s (%s): %s",
                    type(notifier).__name__, alert.id, alert.rule_type, exc,
                )
    return acknowledgments