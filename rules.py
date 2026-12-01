# Module: rules.py
# Open task pool: Any team member can implement individual business rule functions.
# Covered PDF Topics: Week 10 - Strategy pattern (function dictionary dispatch), Repository-backed rules
#                     Week 9 - Set difference & bidirectional relationship checks

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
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
    """
    ...
    snap = ctx.latest_snapshot
    lowest = ctx.game.cheapest_price_ever
    if lowest is None:
        return None
    if snap.sale_price > lowest * Decimal("1.05"):
        return None
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="buy_now",
        message=(
            f"{ctx.game.title} is now ${snap.sale_price:.2f} "
            f"(historical lowest: ${lowest:.2f}). Great time to buy!"
        ),
    )


def rule_fake_discount(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers 'fake_discount' warning if a deal claims savings but exceeds the 30-day SQL AVG price.
    """
    ...
    snap = ctx.latest_snapshot
    if snap.discount_ratio <= 0:
        return None  # the deal does not claim any savings
    average = ctx.repo.get_average_price_last_days(ctx.game.id, 30)
    if average is None or snap.sale_price <= average:
        return None
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="fake_discount",
        message=(
            f"{ctx.game.title} shows a discount at ${snap.sale_price:.2f}, "
            f"but this is higher than its 30-day average (${average:.2f}). Possible fake discount."
        ),
    )


def rule_cheapest_store(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Compares active stores and alerts when latest_snapshot offers the lowest price across all stores.
    """
    ...
    snap = ctx.latest_snapshot
    if len(ctx.all_store_snapshots) < 2:
        return None  # nothing to compare against
    if snap.sale_price > min(s.sale_price for s in ctx.all_store_snapshots):
        return None
    store_names = {
        store.id: store.name
        for store, _ in ctx.repo.get_latest_snapshots_by_store(ctx.game.id)
    }
    store_name = store_names.get(snap.store_id, f"mağaza #{snap.store_id}")
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="cheapest_store",
        message=f"{ctx.game.title} is cheapest on {store_name} right now at ${snap.sale_price:.2f}.",
    )


def rule_budget_exceeded(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Converts USD sale price to TRY and warns if it exceeds user.remaining_budget_try.
    """
    ...
    snap = ctx.latest_snapshot
    price_try = (snap.sale_price * ctx.usd_try_rate.selling).quantize(Decimal("0.01"))
    remaining = ctx.user.remaining_budget_try
    if price_try <= remaining:
        return None
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="budget_exceeded",
        message=(
            f"{ctx.game.title} costs ~₺{price_try:.2f}, exceeding your remaining "
            f"monthly budget of ₺{remaining:.2f}."
        ),   
    )


def rule_wait_for_sale(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Advises waiting if a scraped major Steam sale starts within 10 days and price is not at all-time low.
    """
    ...
    snap = ctx.latest_snapshot
    lowest = ctx.game.cheapest_price_ever
    if lowest is None or snap.sale_price <= lowest:
        return None  # already at the all-time low (or unknown), no reason to wait
    today = ctx.now.date()
    # The repository also returns sales that are already running; only upcoming ones matter here.
    upcoming = [
        e for e in ctx.repo.get_upcoming_sale_events(ctx.now, within_days=10)
        if e.start_date > today
    ]
    if not upcoming:
        return None
    event = min(upcoming, key=lambda e: e.start_date)
    days_left = (event.start_date - today).days
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="wait_for_sale",
        message=(
            f"{ctx.game.title}: {event.name} starts in {days_left} day(s) "
            f"({event.start_date:%d/%m/%Y}). Consider waiting for a deeper discount."
        ),
    )


def rule_group_deal(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers a shared group alert when at least 3 group members wish for the same discounted game.
    """
    ...
    snap = ctx.latest_snapshot
    if snap.discount_ratio <= 0:
        return None  # not discounted
    wanting_user_ids = {user.id for user, _ in ctx.repo.get_users_wanting_game(ctx.game.id)}
    if len(wanting_user_ids) < 3:
        return None
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="group_deal",
        message=(
            f"{ctx.game.title} is wanted by {len(wanting_user_ids)} group members and is "
            f"on sale now for ${snap.sale_price:.2f}!"
        ),
    )


def rule_target_price(ctx: RuleContext) -> Alert | None:
    """
    Purpose: Triggers 'target_price' alert when sale_price <= wishlist_item.target_price_usd.
    """
    ...
    snap = ctx.latest_snapshot
    target = ctx.wishlist_item.target_price_usd
    if target is None or snap.sale_price > target:
        return None
    return Alert(
        id=None,
        user_id=ctx.user.id,
        game_id=ctx.game.id,
        snapshot_id=snap.id,
        rule_type="target_price",
        message=(
            f"{ctx.game.title} reached your target price of ${target:.2f} "
            f"(current price: ${snap.sale_price:.2f})."
        ),
    )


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
    """
    ...
    names = list(RULES) if selected_rule_names is None else selected_rule_names
    # Look every name up first so an unknown name fails before any rule runs or any alert is saved.
    strategies = [RULES[name] for name in names]
    persisted: list[Alert] = []
    for strategy in strategies:
        candidate = strategy(ctx)
        if candidate is None:
            continue
        saved = ctx.repo.record_alert_if_new(candidate)
        if saved is not None:
            persisted.append(saved)
    return persisted