# Module: cli.py
# Open task pool: Any team member can implement reporting formatters, scheduler loop, or CLI handlers.
# Covered PDF Topics: Week 10 - @singledispatch, @overload, default params, Duck typing (write()), CLI entry point
#                     Mandatory topics - Automation & Scheduling

import argparse
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from functools import singledispatch
from typing import Protocol, overload
from models import FxRate, Money
from notifiers import Notifier
from database import GameTrackerRepository
from sources import PriceSource


class TextWritable(Protocol):
    """
    Purpose: Structural protocol for any stream supporting write(str) (file, StringIO, sys.stdout).
    PDF Topic: Week 10 Slide 65 (Duck typing).
    """

    def write(self, text: str) -> int:
        ...


@singledispatch
def format_cell(value: object) -> str:
    """
    Purpose: Formats a report cell value based on its runtime type.
    Args:
        value (object): Cell value of any type.
    Returns:
        str: Formatted string representation.
    Raises: None.
    PDF Topic: Week 10 Slides 69 & 72 (@singledispatch runtime dispatch).
    """
    return str(value)


@format_cell.register(Money)
def _format_money_cell(value: Money) -> str:
    """
    Purpose: Formats Money instances with currency symbols (e.g., '$7.49' or '₺258.40').
    Args:
        value (Money): Monetary value.
    Returns:
        str: Formatted currency string.
    Raises: None.
    PDF Topic: Week 10 Slide 69 (@singledispatch registration).
    """
    symbols = {"USD": "$", "TRY": "₺"}
    symbol = symbols.get(value.currency, f"{value.currency} ")
    return f"{symbol}{value.amount:.2f}"


@format_cell.register(datetime)
@format_cell.register(date)
def _format_date_cell(value: date | datetime) -> str:
    """
    Purpose: Formats date/datetime objects as DD/MM/YYYY.
    Args:
        value (date | datetime): Date value.
    Returns:
        str: Formatted date string (e.g., '28/11/2026').
    Raises: None.
    PDF Topic: Week 10 Slide 69 (date_cell example).
    """
    return value.strftime("%d/%m/%Y")


@overload
def convert_usd_to_try(value: Money, fx_rate: FxRate, prefix: str = "") -> Money:
    ...


@overload
def convert_usd_to_try(value: Decimal, fx_rate: FxRate, prefix: str = "") -> Decimal:
    ...


def convert_usd_to_try(value: Money | Decimal, fx_rate: FxRate, prefix: str = "") -> Money | Decimal:
    """
    Purpose: Converts a USD value into TRY using fx_rate.selling while preserving input type.
    Args:
        value (Money | Decimal): USD amount to convert.
        fx_rate (FxRate): Active exchange rate.
        prefix (str): Optional label prefix (default parameter).
    Returns:
        Money | Decimal: TRY Money if input was Money, otherwise Decimal.
    Raises:
        ValueError: If Money currency is not 'USD'.
    PDF Topic: Week 10 Slides 66-68 & 72 (Default parameters + @overload static signatures).
    """
    ...


def write_wishlist_report(
    stream: TextWritable,
    rows: list[dict[str, object]],
    title: str = "Wishlist Report",
) -> None:
    """
    Purpose: Writes formatted report rows to any duck-typed text stream implementing write().
    Args:
        stream (TextWritable): Destination stream (sys.stdout, open file, or io.StringIO).
        rows (list[dict[str, object]]): Table rows to format with format_cell().
        title (str): Report header title.
    Returns: None.
    Raises:
        OSError: If writing to a file stream fails.
    PDF Topic: Week 10 Slide 65 (Duck typing with StringIO or file).
    """
    ...


def run_price_check_cycle(
    repo: GameTrackerRepository,
    sources: list[PriceSource],
    notifiers: list[Notifier],
    now: datetime | None = None,
) -> int:
    """
    Purpose: Executes one full fetch-evaluate-notify cycle with TTL exchange-rate cache check.
    Args:
        repo (GameTrackerRepository): Storage repository.
        sources (list[PriceSource]): Polymorphic price sources.
        notifiers (list[Notifier]): Polymorphic notification channels.
        now (datetime | None): Optional timestamp override for deterministic tests.
    Returns:
        int: Count of newly generated unique alerts.
    Raises: None (isolates per-game API errors so remaining games still process).
    PDF Topic: Week 9 Slides 16 & 41 (Transaction + TTL cache) & Week 10 Slide 63.
    """
    ...


def start_periodic_scheduler(
    interval_minutes: int,
    sources: list[PriceSource],
    notifiers: list[Notifier],
) -> None:
    """
    Purpose: Runs run_price_check_cycle repeatedly at fixed intervals until interrupted.
    Args:
        interval_minutes (int): Wait interval between runs (minimum 1 minute).
        sources (list[PriceSource]): Price sources.
        notifiers (list[Notifier]): Notification channels.
    Returns: None.
    Raises:
        ValueError: If interval_minutes < 1.
    PDF Topic: Mandatory topic - Automation & Scheduling.
    """
    ...


def build_parser() -> argparse.ArgumentParser:
    """
    Purpose: Builds CLI subcommands (init-db, user, wish, fetch, check, report, scrape-sales, run-scheduler, backup).
    Args: None.
    Returns:
        argparse.ArgumentParser: Configured CLI parser.
    Raises: None.
    PDF Topic: Week 10 Slides 80-81 (CLI entry point).
    """
    ...


def main(argv: Sequence[str] | None = None) -> int:
    """
    Purpose: Main CLI entry point parsing arguments and dispatching to command handlers.
    Args:
        argv (Sequence[str] | None): Optional argument list for programmatic testing.
    Returns:
        int: Process exit code (0 on success, 1 on error).
    Raises: None.
    PDF Topic: Week 10 Slides 80-81 & Week 11 demo workflow.
    """
    ...