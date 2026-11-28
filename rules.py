# Module: rules.py
# Open task pool: Any team member can implement individual business rule functions.
# Covered PDF Topics: Week 10 - Strategy pattern (function dictionary dispatch), Repository-backed rules
#                     Week 9 - Set difference & bidirectional relationship checks

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from models import Alert, FxRate, Game, PriceSnapshot, User, WishlistItem
from database import GameTrackerRepository


@dataclass(frozen=True)
class RuleContext:
    """
    Purpose: Bundles all domain inputs required for evaluating business rules on a price snapshot.
    PDF Topic: Week 10 Slide 70 (@dataclass).
    """
    repo: GameTrackerRepository
    user: User
    game: Game
    wishlist_item: WishlistItem
    latest_snapshot: PriceSnapshot
    all_store_snapshots: list[PriceSnapshot]
    usd_try_rate: FxRate
    now: datetime


RuleStrategy = Callable[[RuleContext], Alert | None]


def rule_buy_now(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers 'buy_now' alert if current sale_price is within 5% of (or below) cheapest_price_ever.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: Candidate Alert if triggered, otherwise None.
    Raises: None.
    PDF Topic: Week 10 Slide 74 (Strategy function).
    """
    ...


def rule_fake_discount(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers 'fake_discount' warning if a deal claims savings but exceeds the 30-day SQL AVG price.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: Warning Alert if fake discount detected, otherwise None.
    Raises: None.
    PDF Topic: Week 9 SQL AVG + Week 10 Slide 74 (Strategy function).
    """
    ...


def rule_cheapest_store(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Compares active stores and alerts when latest_snapshot offers the lowest price across all stores.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: Alert highlighting the cheapest store, or None.
    Raises: None.
    PDF Topic: Week 10 Slide 74 (Strategy function).
    """
    ...


def rule_budget_exceeded(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Converts USD sale price to TRY and warns if it exceeds user.remaining_budget_try.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: Budget warning Alert if exceeded, otherwise None.
    Raises: None.
    PDF Topic: Week 10 Slides 59-60 (Encapsulated remaining_budget_try) & Slide 74.
    """
    ...


def rule_wait_for_sale(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Advises waiting if a scraped major Steam sale starts within 10 days and price is not at all-time low.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: 'wait_for_sale' Alert if major sale is imminent, otherwise None.
    Raises: None.
    PDF Topic: Week 10 Slide 74 (Strategy) & Web Scraping integration.
    """
    ...


def rule_group_deal(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers a shared group alert when at least 3 group members wish for the same discounted game.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: 'group_deal' Alert if threshold >= 3 is met, otherwise None.
    Raises: None.
    PDF Topic: Week 9 Slide 28 (Set membership) & Slide 31 (Reverse wishlist JOIN).
    """
    ...


def rule_target_price(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers 'target_price' alert when sale_price <= wishlist_item.target_price_usd.
    Args:
        ctx (RuleContext): Evaluation context.
    Returns:
        Alert | None: Target-reached Alert or None.
    Raises: None.
    PDF Topic: Week 10 Slide 74 (Strategy function).
    """
    ...


# Strategy lookup table matching Slide 75: choices = {"pickup": pickup, ...}
RULES: dict[str, RuleStrategy] = {
    "buy_now": rule_buy_now,
    "fake_discount": rule_fake_discount,
    "cheapest_store": rule_cheapest_store,
    "budget_exceeded": rule_budget_exceeded,
    "wait_for_sale": rule_wait_for_sale,
    "group_deal": rule_group_deal,
    "target_price": rule_target_price,
}


def evaluate_rules(
    ctx: RuleContext,
    selected_rule_names: list[str] | None = None,
) -> list[Alert]:
    """
    Purpose: Executes selected rule strategies from RULES and persists non-duplicate alerts via repository.
    Args:
        ctx (RuleContext): Evaluation context.
        selected_rule_names (list[str] | None): Subset of rule keys to run (runs all RULES if None).
    Returns:
        list[Alert]: Newly persisted, deduplicated Alert objects.
    Raises:
        KeyError: If an unknown rule name is passed in selected_rule_names.
    PDF Topic: Week 10 Slides 75 & 77 (Dictionary strategy dispatch + repository-backed rule execution).
    """
    ...