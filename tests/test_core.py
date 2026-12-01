# Module: tests/test_core.py
# Covered PDF Topics: Week 10 - Database-free rule testing with InMemoryRepository, OOP invariants,
#                     @singledispatch, Duck typing, and multi-cycle price-drop alerting

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import pytest

from cli import format_cell, run_price_check_cycle, write_wishlist_report
from database import InMemoryRepository
from models import FxRate, Game, Money, PriceSnapshot, SaleEvent, Store, User, WishlistItem
from notifiers import Notifier
from sources import PriceSource


class FakeSequencePriceSource(PriceSource):
    """Simulates changing prices across consecutive scheduler cycles."""

    def __init__(self, prices_per_cycle: list[Decimal]) -> None:
        self._prices = list(prices_per_cycle)
        self._index = 0

    @property
    def source_name(self) -> str:
        return "fake_live"

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        price = self._prices[min(self._index, len(self._prices) - 1)]
        self._index += 1
        snap = PriceSnapshot(
            id=None,
            game_id=game.id,
            store_id=1,
            sale_price=price,
            normal_price=Decimal("24.99"),
            savings_pct=((Decimal("24.99") - price) / Decimal("24.99") * 100).quantize(Decimal("0.01")),
            source=self.source_name,
            fetched_at=datetime.now(timezone.utc),
        )
        return game, [snap]


class RecordingNotifier(Notifier):
    """Captures sent alerts in memory to verify Telegram/Notifier dispatch without network calls."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, user: User, alert) -> str:
        self.sent.append((user.name, alert.rule_type, alert.message))
        return f"recorded:{alert.rule_type}"


def test_scheduler_cycle_alerts_only_when_price_drops() -> None:
    """
    Verifies:
      Cycle 1 ($24.99 full price) -> 0 alerts
      Cycle 2 ($7.49 historical low) -> alerts triggered & sent to Notifier
      Cycle 3 ($7.49 unchanged) -> 0 duplicate alerts
    """
    repo = InMemoryRepository()
    repo.upsert_stores([Store(1, "Steam", True)])
    user = repo.upsert_user(User(None, "Emre", 6697879819, Decimal("5000.00")))
    game = repo.upsert_game(Game(None, "146771", "Hades", steam_app_id=1145360, cheapest_price_ever=Decimal("7.49")))
    repo.add_wishlist_item(WishlistItem(user.id, game.id, target_price_usd=Decimal("10.00")))
    repo.save_fx_rate(FxRate(None, "USD", Decimal("34.00"), Decimal("34.50"), "test", datetime.now(timezone.utc)))

    source = FakeSequencePriceSource([Decimal("24.99"), Decimal("7.49"), Decimal("7.49")])
    notifier = RecordingNotifier()

    # Cycle 1: No discount yet -> no alert
    assert run_price_check_cycle(repo, [source], [notifier]) == 0
    assert len(notifier.sent) == 0

    # Cycle 2: Price drops to $7.49 -> buy_now & target_price alerts fire
    count_cycle_2 = run_price_check_cycle(repo, [source], [notifier])
    assert count_cycle_2 >= 2
    triggered_rules = {rule for _, rule, _ in notifier.sent}
    assert "buy_now" in triggered_rules
    assert "target_price" in triggered_rules

    # Cycle 3: Price stays $7.49 -> idempotency prevents duplicate Telegram messages
    sent_before = len(notifier.sent)
    assert run_price_check_cycle(repo, [source], [notifier]) == 0
    assert len(notifier.sent) == sent_before


def test_decision_flips_when_upcoming_sale_is_near() -> None:
    """Week 11 criterion: changing input (upcoming sale date) changes the rule decision."""
    repo = InMemoryRepository()
    repo.upsert_stores([Store(1, "Steam", True)])
    user = repo.upsert_user(User(None, "Emre", 6697879819, Decimal("5000.00")))
    game = repo.upsert_game(Game(None, "146771", "Hades", steam_app_id=1145360, cheapest_price_ever=Decimal("7.49")))
    repo.add_wishlist_item(WishlistItem(user.id, game.id))
    now = datetime.now(timezone.utc)
    repo.save_fx_rate(FxRate(None, "USD", Decimal("34.00"), Decimal("34.50"), "test", now))
    repo.upsert_sale_events([
        SaleEvent(None, "Steam Winter Sale", now.date() + timedelta(days=4), now.date() + timedelta(days=14), "https://example.com")
    ])

    source = FakeSequencePriceSource([Decimal("12.49")])
    notifier = RecordingNotifier()
    run_price_check_cycle(repo, [source], [notifier], now=now)

    assert any(rule == "wait_for_sale" for _, rule, _ in notifier.sent)


def test_money_and_user_oop_invariants() -> None:
    """Verifies Money.__add__ currency safety and User read-only @property encapsulation."""
    m1 = Money(Decimal("10.00"), "USD")
    m2 = Money(Decimal("5.50"), "USD")
    assert (m1 + m2) == Money(Decimal("15.50"), "USD")

    with pytest.raises(TypeError):
        _ = m1 + Money(Decimal("100.00"), "TRY")

    user = User(1, "Emre", 6697879819, Decimal("5000.00"), Decimal("1200.00"))
    assert user.remaining_budget_try == Decimal("3800.00")
    with pytest.raises(AttributeError):
        user.monthly_budget_try = Decimal("9999.00")  # type: ignore[misc]


def test_singledispatch_and_duck_typing_report() -> None:
    """Verifies @singledispatch cell formatting and StringIO duck typing."""
    assert format_cell(Money(Decimal("7.49"), "USD")) == "$7.49"
    assert format_cell(date(2026, 12, 1)) == "01/12/2026"

    buffer = StringIO()
    write_wishlist_report(buffer, [{"Game": "Hades", "Best price": Money(Decimal("7.49"), "USD")}], title="Test Report")
    output = buffer.getvalue()
    assert "Hades" in output
    assert "$7.49" in output