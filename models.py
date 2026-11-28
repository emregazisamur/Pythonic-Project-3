# Module: models.py
# Open task pool: Any team member can implement the method bodies below.
# Covered PDF Topics: Week 10 - @dataclass, __add__ operator overloading, encapsulation, @property

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any



@dataclass(frozen=True)
class Money:
    """
    Purpose: Represents a monetary amount with Decimal precision and currency code.
    Args:
        amount (Decimal): Non-negative monetary value.
        currency (str): ISO currency code ('USD' or 'TRY').
    PDF Topic: Week 9 Slide 34 (exact numeric money) & Week 10 Slide 70 (@dataclass + __add__).
    """
    amount: Decimal
    currency: str = "USD"

    def __post_init__(self) -> None:
        """
        Purpose: Validates that amount is non-negative and currency is supported upon instantiation.
        Args: None.
        Returns: None.
        Raises:
            ValueError: If amount < 0 or currency is not in {'USD', 'TRY'}.
        PDF Topic: Week 10 Slide 54 & 59 (validation on initialization).
        """
        ...
        if self.amount < 0:
            raise ValueError("amount must be non-negative")
        if self.currency not in {"USD", "TRY"}:
            raise ValueError(f"unsupported currency: {self.currency!r}")

    def __add__(self, other: object) -> "Money":
        """
        Purpose: Adds two Money instances sharing the same currency.
        Args:
            other (object): Another Money instance to add.
        Returns:
            Money: New Money instance holding the summed amount.
        Raises:
            TypeError: Automatically raised by Python when NotImplemented is returned for mismatched currencies.
        PDF Topic: Week 10 Slide 70 (Operator overloading with __add__).
        """
        ...
        if not isinstance(other, Money) or other.currency != self.currency:
            return NotImplemented
        return Money(self.amount + other.amount, self.currency)


class User:
    """
    Purpose: Represents a group member and encapsulates monthly budget mutation rules.
    PDF Topic: Week 10 Slides 57-60 (Encapsulation, private attributes, read-only @property).
    """

    def __init__(
        self,
        id: int | None,
        name: str,
        telegram_chat_id: int,
        monthly_budget_try: Decimal,
        spent_this_month_try: Decimal = Decimal("0.00"),
    ) -> None:
        """
        Purpose: Initializes a User with encapsulated budget tracking.
        Args:
            id (int | None): Database primary key.
            name (str): Display name of the user.
            telegram_chat_id (int): Unique Telegram chat ID for notifications.
            monthly_budget_try (Decimal): Monthly gaming budget in TRY (must be > 0).
            spent_this_month_try (Decimal): Amount already spent in TRY (must be >= 0).
        Returns: None.
        Raises:
            ValueError: If monthly_budget_try <= 0 or spent_this_month_try < 0.
        PDF Topic: Week 10 Slides 54, 58, 59 (__init__ and encapsulation).
        """
        ...
        if monthly_budget_try <= 0:
            raise ValueError("monthly_budget_try must be greater than 0")
        if spent_this_month_try < 0:
            raise ValueError("spent_this_month_try must be non-negative")
        self.id = id
        self.name = name
        self.telegram_chat_id = telegram_chat_id
        self._monthly_budget_try = monthly_budget_try
        self._spent_this_month_try = spent_this_month_try

    @property
    def monthly_budget_try(self) -> Decimal:
        """
        Purpose: Exposes the monthly TRY budget as a read-only attribute.
        Args: None.
        Returns:
            Decimal: Monthly budget in TRY.
        Raises:
            AttributeError: Raised automatically if external code attempts direct assignment.
        PDF Topic: Week 10 Slide 60 (Read-only @property).
        """
        ...
        return self._monthly_budget_try

    @property
    def remaining_budget_try(self) -> Decimal:
        """
        Purpose: Computes the remaining TRY budget for the current month.
        Args: None.
        Returns:
            Decimal: Remaining budget floored at Decimal('0.00').
        Raises: None.
        PDF Topic: Week 10 Slide 60 (Computed @property).
        """
        ...
        remaining = self._monthly_budget_try - self._spent_this_month_try
        return max(remaining, Decimal("0.00"))

    def update_budget(self, new_budget_try: Decimal) -> None:
        """
        Purpose: Updates the monthly budget while enforcing positive-value business validation.
        Args:
            new_budget_try (Decimal): New monthly budget in TRY.
        Returns: None.
        Raises:
            ValueError: If new_budget_try <= 0.
        PDF Topic: Week 10 Slide 59 (Keeping state mutation rules inside one method).
        """
        ...
        if new_budget_try <= 0:
            raise ValueError("new_budget_try must be greater than 0")
        self._monthly_budget_try = new_budget_try


@dataclass(frozen=True)
class Store:
    """
    Purpose: Represents a digital game storefront from CheapShark.
    PDF Topic: Week 10 Slide 70 (@dataclass).
    """
    id: int
    name: str
    is_active: bool = True


@dataclass(frozen=True)
class Game:
    """
    Purpose: Represents a tracked game and its historical lowest price metadata.
    PDF Topic: Week 10 Slide 70 (@dataclass).
    """
    id: int | None
    cheapshark_game_id: str
    title: str
    steam_app_id: int | None = None
    cheapest_price_ever: Decimal | None = None
    cheapest_ever_date: datetime | None = None


@dataclass(frozen=True)
class WishlistItem:
    """
    Purpose: Links a User and a Game in a many-to-many wishlist with an optional target price.
    PDF Topic: Week 9 Slide 29 (Many-to-many relationship record) & Week 10 Slide 70.
    """
    user_id: int
    game_id: int
    target_price_usd: Decimal | None = None
    added_at: datetime | None = None


@dataclass(frozen=True)
class PriceSnapshot:
    """
    Purpose: Stores a single point-in-time price observation and raw JSON API payload.
    PDF Topic: Week 9 Slide 18 (Store repeated events as rows) & Slide 48 (JSONB payload).
    """
    id: int | None
    game_id: int
    store_id: int
    sale_price: Decimal
    normal_price: Decimal
    savings_pct: Decimal
    source: str
    fetched_at: datetime
    raw_payload: dict[str, Any] = field(default_factory=dict)

    @property
    def discount_ratio(self) -> Decimal:
        """
        Purpose: Calculates the discount ratio between 0.00 and 1.00.
        Args: None.
        Returns:
            Decimal: Ratio of discount relative to normal_price (Decimal('0') if normal_price == 0).
        Raises: None.
        PDF Topic: Week 10 Slide 60 (@property).
        """
        ...
        if self.normal_price == 0:
            return Decimal("0")
        ratio = (self.normal_price - self.sale_price) / self.normal_price
        return min(max(ratio, Decimal("0")), Decimal("1"))


@dataclass(frozen=True)
class FxRate:
    """
    Purpose: Represents an exchange rate record with TTL cache expiration checking.
    PDF Topic: Week 9 Slides 41-42 (Cache-aside TTL expiration).
    """
    id: int | None
    currency_code: str
    buying: Decimal
    selling: Decimal
    source: str
    fetched_at: datetime

    def is_expired(self, now: datetime, ttl_seconds: int = 3600) -> bool:
        """
        Purpose: Checks whether this cached exchange rate has exceeded its TTL window.
        Args:
            now (datetime): Current timestamp.
            ttl_seconds (int): Cache lifetime in seconds (default 3600).
        Returns:
            bool: True if expired, False if still fresh.
        Raises: None.
        PDF Topic: Week 9 Slides 41-42 (TTL invalidation).
        """
        ...
        return (now - self.fetched_at).total_seconds() > ttl_seconds


@dataclass(frozen=True)
class SaleEvent:
    """
    Purpose: Represents a major Steam seasonal sale window extracted via web scraping.
    PDF Topic: Week 10 Slide 70 (@dataclass).
    """
    id: int | None
    name: str
    start_date: date
    end_date: date
    source_url: str


@dataclass(frozen=True)
class Alert:
    """
    Purpose: Represents a triggered business-rule notification record for a user.
    PDF Topic: Week 9 Slide 34 (UNIQUE-constrained alert) & Week 10 Slide 70.
    """
    id: int | None
    user_id: int
    game_id: int
    snapshot_id: int
    rule_type: str
    message: str
    sent_at: datetime | None = None