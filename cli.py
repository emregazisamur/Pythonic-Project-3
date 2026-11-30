# Module: cli.py
# Open task pool: Any team member can implement reporting formatters, scheduler loop, or CLI handlers.
# Covered PDF Topics: Week 10 - @singledispatch, @overload, default params, Duck typing (write()), CLI entry point
#                     Mandatory topics - Automation & Scheduling

import argparse
import logging
import os
import sys
import time
from collections.abc import Sequence
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import singledispatch
from pathlib import Path
from typing import Protocol, overload

import psycopg
from dotenv import load_dotenv

from database import (
    GameTrackerRepository,
    PostgresRepository,
    apply_schema_file,
    export_sql_backup,
    get_database_url,
    get_db_connection,
)
from models import FxRate, Game, Money, PriceSnapshot, User, WishlistItem
from notifiers import ConsoleNotifier, Notifier, TelegramNotifier, dispatch_alerts
from rules import RuleContext, evaluate_rules
from sources import (
    CheapSharkSource,
    FixturePriceSource,
    PriceSource,
    SteamSaleScraper,
    SteamStoreSource,
    fetch_usd_try_rate,
)

logger = logging.getLogger(__name__)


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
    cent = Decimal("0.01")
    if isinstance(value, Money):
        if value.currency != "USD":
            raise ValueError(f"{prefix}expected a USD amount, got {value.currency}")
        return Money((value.amount * fx_rate.selling).quantize(cent), "TRY")
    return (value * fx_rate.selling).quantize(cent)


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
    stream.write(f"{title}\n{'=' * len(title)}\n")
    if not rows:
        stream.write("(no rows)\n")
        return
    columns = list(dict.fromkeys(key for row in rows for key in row))  # keeps first-seen order
    cells = [[format_cell(row.get(column, "")) for column in columns] for row in rows]
    widths = [max(len(column), *(len(line[i]) for line in cells)) for i, column in enumerate(columns)]

    def line(values: list[str]) -> str:
        return "  ".join(value.ljust(width) for value, width in zip(values, widths)).rstrip() + "\n"

    stream.write(line(columns))
    stream.write(line(["-" * width for width in widths]))
    for values in cells:
        stream.write(line(values))


# ---------------------------------------------------------------------------
# Price-check cycle helpers (private)
# ---------------------------------------------------------------------------

def _get_fx_rate(repo: GameTrackerRepository, now: datetime) -> FxRate | None:
    """Cache-aside lookup: fresh cached rate, else fetch and store, else fall back to a stale rate."""
    cached = repo.get_latest_fx_rate("USD")
    if cached is not None and not cached.is_expired(now):
        return cached
    try:
        return repo.save_fx_rate(fetch_usd_try_rate())
    except ConnectionError as exc:
        logger.warning("Could not refresh the USD/TRY rate: %s", exc)
        return cached  # an old rate is better than none (None if the cache was empty)


def _refresh_stores(repo: GameTrackerRepository, sources: list[PriceSource]) -> None:
    """Loads storefronts from the first source that offers them (prices reference stores by foreign key)."""
    for source in sources:
        fetch_stores = getattr(source, "fetch_stores", None)  # duck typing: only CheapShark has it
        if fetch_stores is None:
            continue
        try:
            repo.upsert_stores(fetch_stores())
            return
        except (ConnectionError, ValueError) as exc:
            logger.warning("Could not refresh stores from %s: %s", source.source_name, exc)


def _refresh_game(
    repo: GameTrackerRepository,
    sources: list[PriceSource],
    game: Game,
) -> tuple[Game, list[PriceSnapshot]] | None:
    """
    Fetches current prices for one game from every source and stores the ones that changed.
    Returns (updated game, one stored snapshot per store with a current deal), or None if nothing was fetched.
    A price that did not change keeps its old snapshot, so its alerts are not repeated on every cycle.
    """
    known = {snap.store_id: snap for _, snap in repo.get_latest_snapshots_by_store(game.id)}
    current_snapshots: dict[int, PriceSnapshot] = {}
    current_game = game
    for source in sources:
        try:
            current_game, fetched = source.fetch_game_prices(current_game)
        except (ConnectionError, ValueError, OSError) as exc:  # one failing source/game must not stop the rest
            logger.warning("%s failed for %r: %s", source.source_name, game.title, exc)
            continue
        for snap in fetched:
            previous = known.get(snap.store_id)
            if (
                previous is not None
                and previous.sale_price == snap.sale_price
                and previous.normal_price == snap.normal_price
            ):
                current_snapshots[snap.store_id] = previous
                continue
            known[snap.store_id] = repo.insert_price_snapshot(snap)
            current_snapshots[snap.store_id] = known[snap.store_id]
    if not current_snapshots:
        return None
    if current_game != game:  # e.g. cheapest_price_ever learned from the API
        current_game = repo.upsert_game(current_game)
    return current_game, list(current_snapshots.values())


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
    now = now if now is not None else datetime.now(timezone.utc)
    rate = _get_fx_rate(repo, now)
    if rate is None:
        logger.error("No USD/TRY rate available (empty cache and both sources failed); cycle skipped")
        return 0
    _refresh_stores(repo, sources)

    fetched: dict[int, tuple[Game, list[PriceSnapshot]] | None] = {}  # each game is fetched once per cycle
    new_alerts = 0
    for user in repo.get_all_users():
        user_alerts = []
        for game, item in repo.get_wishlist_for_user(user.id):
            if game.id not in fetched:
                fetched[game.id] = _refresh_game(repo, sources, game)
            fresh = fetched[game.id]
            if fresh is None:
                continue
            fresh_game, snapshots = fresh
            best = min(snapshots, key=lambda s: (s.sale_price, s.store_id))  # rules judge the best current deal
            ctx = RuleContext(repo, user, fresh_game, item, best, snapshots, rate, now)
            user_alerts.extend(evaluate_rules(ctx))
        if user_alerts:
            dispatch_alerts(notifiers, user, user_alerts)
            new_alerts += len(user_alerts)
    return new_alerts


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
    if interval_minutes < 1:
        raise ValueError("interval_minutes must be at least 1")
    print(f"Scheduler started: checking every {interval_minutes} minute(s). Press Ctrl+C to stop.")
    try:
        while True:
            try:
                # A new connection (and transaction) per cycle: a failed cycle rolls back cleanly.
                with get_db_connection() as conn:
                    count = run_price_check_cycle(PostgresRepository(conn), sources, notifiers)
                print(f"[{datetime.now():%d/%m/%Y %H:%M}] cycle finished: {count} new alert(s)")
            except Exception as exc:  # database down etc.: report it and try again next interval
                logger.error("Price check cycle failed: %s", exc)
            time.sleep(interval_minutes * 60)
    except KeyboardInterrupt:
        print("\nScheduler stopped.")


# ---------------------------------------------------------------------------
# Command handlers (private): each takes (args, repo) and returns an exit code
# ---------------------------------------------------------------------------

def _user_agent() -> str:
    return os.environ.get("CHEAPSHARK_USER_AGENT", "GameHunt/1.0 (university course project)")


def _build_sources(args: argparse.Namespace) -> list[PriceSource]:
    if getattr(args, "offline", None):
        return [FixturePriceSource(Path(args.offline))]
    sources: list[PriceSource] = [CheapSharkSource(_user_agent())]
    if getattr(args, "steam", False):
        sources.append(SteamStoreSource())
    return sources


def _build_notifiers(console_only: bool = False) -> list[Notifier]:
    notifiers: list[Notifier] = [ConsoleNotifier()]
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if token and not console_only:
        notifiers.append(TelegramNotifier(token))
    return notifiers


def _parse_decimal(text: str, label: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{label} must be a number, got {text!r}") from None
    if not value.is_finite():
        raise ValueError(f"{label} must be a finite number, got {text!r}")
    return value


def _require_user(repo: GameTrackerRepository, name: str) -> User:
    user = repo.get_user_by_name(name)
    if user is None:
        raise LookupError(f"unknown user {name!r}; create it first with the 'user' command")
    return user


def _cmd_init_db(args: argparse.Namespace, _repo: GameTrackerRepository | None) -> int:
    with get_db_connection() as conn:
        apply_schema_file(conn, Path(args.schema))
        print("Schema applied.")
        if not args.skip_stores:
            try:
                stores = CheapSharkSource(_user_agent()).fetch_stores()
                print(f"Loaded {PostgresRepository(conn).upsert_stores(stores)} stores.")
            except (ConnectionError, ValueError) as exc:
                print(f"Warning: could not load stores ({exc}); 'fetch' and 'check' will load them later.")
    return 0


def _cmd_user(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    budget = _parse_decimal(args.budget, "budget")
    user = repo.upsert_user(User(None, args.name, args.chat_id, budget))
    print(f"Saved user {user.name} (id={user.id}), monthly budget {format_cell(Money(budget, 'TRY'))}")
    return 0


def _cmd_wish(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    user = _require_user(repo, args.user)
    title = args.title.strip()
    if args.remove:
        wished = [game for game, _ in repo.get_wishlist_for_user(user.id) if title.casefold() in game.title.casefold()]
        exact = [game for game in wished if game.title.casefold() == title.casefold()]
        matches = exact or wished
        if not matches:
            raise LookupError(f"{title!r} is not on {user.name}'s wishlist")
        if len(matches) > 1:
            raise ValueError("ambiguous title, matches: " + ", ".join(game.title for game in matches))
        repo.remove_wishlist_item(user.id, matches[0].id)
        print(f"Removed {matches[0].title} from {user.name}'s wishlist")
        return 0

    target = _parse_decimal(args.target, "target price") if args.target is not None else None
    if target is not None and target <= 0:
        raise ValueError("target price must be greater than 0")
    try:
        candidates = CheapSharkSource(_user_agent()).search_game(title)
    except ConnectionError as exc:
        logger.warning("CheapShark search failed (%s); searching saved games only", exc)
        candidates = repo.search_games_by_title(title)
    if not candidates:
        raise LookupError(f"no game found for {title!r}")
    chosen = next((g for g in candidates if g.title.casefold() == title.casefold()), candidates[0])
    saved = next(
        (g for g in repo.search_games_by_title(chosen.title, limit=50)
         if g.cheapshark_game_id == chosen.cheapshark_game_id),
        None,
    )
    game = saved if saved is not None else repo.upsert_game(chosen)  # keep stored price metadata if we have it
    repo.add_wishlist_item(WishlistItem(user.id, game.id, target))
    print(f"Added {game.title} to {user.name}'s wishlist" + (f" (target {format_cell(Money(target, 'USD'))})" if target else ""))
    others = [g.title for g in candidates if g is not chosen][:3]
    if others:
        print("Other matches (refine the title to pick one): " + "; ".join(others))
    return 0


def _cmd_fetch(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    sources = _build_sources(args)
    _refresh_stores(repo, sources)
    seen: set[int] = set()
    for user in repo.get_all_users():
        for game, _item in repo.get_wishlist_for_user(user.id):
            if game.id in seen:
                continue
            seen.add(game.id)
            fresh = _refresh_game(repo, sources, game)
            if fresh is None:
                print(f"{game.title}: no prices fetched")
                continue
            fresh_game, snapshots = fresh
            best = min(snapshots, key=lambda s: s.sale_price)
            print(f"{fresh_game.title}: {len(snapshots)} store price(s), best {format_cell(Money(best.sale_price, 'USD'))}")
    if not seen:
        print("Nothing to fetch: no wishlist items yet.")
    return 0


def _cmd_check(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    count = run_price_check_cycle(repo, _build_sources(args), _build_notifiers(args.console))
    print(f"Check finished: {count} new alert(s)")
    return 0


def _cmd_report(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    user = _require_user(repo, args.user)
    rate = repo.get_latest_fx_rate("USD")
    rows: list[dict[str, object]] = []
    for game, item in repo.get_wishlist_for_user(user.id):
        latest = repo.get_latest_snapshots_by_store(game.id)
        best_store, best = min(latest, key=lambda pair: pair[1].sale_price) if latest else (None, None)
        price = Money(best.sale_price, "USD") if best is not None else "-"
        rows.append({
            "Game": game.title,
            "Best price": price,
            "Store": best_store.name if best_store is not None else "-",
            "In TRY": convert_usd_to_try(price, rate) if best is not None and rate is not None else "-",
            "Target": Money(item.target_price_usd, "USD") if item.target_price_usd is not None else "-",
            "Added": item.added_at or "-",
        })
    title = f"Wishlist report for {user.name}"
    if args.output:
        with open(args.output, "w", encoding="utf-8") as stream:  # a file works just like sys.stdout
            write_wishlist_report(stream, rows, title)
        print(f"Report written to {args.output}")
    else:
        write_wishlist_report(sys.stdout, rows, title)
    return 0


def _cmd_scrape_sales(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    url = args.url or os.environ.get("STEAM_SALES_URL", "")
    if not url and not args.fallback:
        raise ValueError("give --url (or set STEAM_SALES_URL) and/or --fallback FILE")
    events = SteamSaleScraper(url, Path(args.fallback) if args.fallback else None).scrape_events()
    repo.upsert_sale_events(events)
    for event in events:
        print(f"{event.name}: {format_cell(event.start_date)} - {format_cell(event.end_date)}")
    print(f"Saved {len(events)} sale event(s)")
    return 0


def _cmd_run_scheduler(args: argparse.Namespace, _repo: GameTrackerRepository | None) -> int:
    start_periodic_scheduler(args.interval, _build_sources(args), _build_notifiers(args.console))
    return 0


def _cmd_backup(args: argparse.Namespace, _repo: GameTrackerRepository | None) -> int:
    output = Path(args.output) if args.output else Path("backups") / f"gamehunt_{datetime.now():%Y%m%d_%H%M%S}.sql"
    print(f"Backup written to {export_sql_backup(get_database_url(), output)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """
    Purpose: Builds CLI subcommands (init-db, user, wish, fetch, check, report, scrape-sales, run-scheduler, backup).
    Args: None.
    Returns:
        argparse.ArgumentParser: Configured CLI parser.
    Raises: None.
    PDF Topic: Week 10 Slides 80-81 (CLI entry point).
    """
    parser = argparse.ArgumentParser(prog="cli.py", description="Game price tracker")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    source_options = argparse.ArgumentParser(add_help=False)
    source_options.add_argument("--offline", metavar="DIR", help="read prices from JSON fixtures in DIR instead of the internet")
    source_options.add_argument("--steam", action="store_true", help="also query the Steam store API (experimental)")
    notify_options = argparse.ArgumentParser(add_help=False)
    notify_options.add_argument("--console", action="store_true", help="print alerts only, do not send Telegram messages")

    def add(name: str, handler, needs_db: bool, help_text: str, parents=()):
        sub = commands.add_parser(name, help=help_text, description=help_text, parents=list(parents))
        sub.set_defaults(handler=handler, needs_db=needs_db)
        return sub

    sub = add("init-db", _cmd_init_db, False, "create the tables from schema.sql and load the store list")
    sub.add_argument("--schema", default="schema.sql", help="path to the schema file (default: schema.sql)")
    sub.add_argument("--skip-stores", action="store_true", help="do not download the store list")

    sub = add("user", _cmd_user, True, "create a user or update their budget")
    sub.add_argument("name")
    sub.add_argument("chat_id", type=int, help="Telegram chat ID")
    sub.add_argument("budget", help="monthly budget in TRY")

    sub = add("wish", _cmd_wish, True, "add a game to a user's wishlist (or remove it)")
    sub.add_argument("user")
    sub.add_argument("title")
    sub.add_argument("--target", help="target price in USD")
    sub.add_argument("--remove", action="store_true", help="remove the game instead of adding it")

    add("fetch", _cmd_fetch, True, "download current prices and save them (no alerts)", [source_options])
    add("check", _cmd_check, True, "fetch prices, evaluate the rules and send alerts once", [source_options, notify_options])

    sub = add("report", _cmd_report, True, "show a user's wishlist with the best current prices")
    sub.add_argument("user")
    sub.add_argument("--output", metavar="FILE", help="write the report to FILE instead of the screen")

    sub = add("scrape-sales", _cmd_scrape_sales, True, "read upcoming Steam sale dates from a web page")
    sub.add_argument("--url", help="sale calendar page (default: STEAM_SALES_URL from .env)")
    sub.add_argument("--fallback", metavar="FILE", help="local HTML file used if the page cannot be downloaded")

    sub = add("run-scheduler", _cmd_run_scheduler, False, "run 'check' repeatedly until Ctrl+C", [source_options, notify_options])
    sub.add_argument("--interval", type=int, default=60, metavar="MINUTES", help="minutes between checks (default: 60)")

    sub = add("backup", _cmd_backup, False, "save the whole database as a .sql file with pg_dump")
    sub.add_argument("--output", metavar="FILE", help="backup file (default: backups/gamehunt_<time>.sql)")
    return parser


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
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:  # argparse exits for --help (code 0) and for bad arguments
        return 0 if exc.code in (0, None) else 1
    try:
        if args.needs_db:
            with get_db_connection() as conn:  # commits when the command succeeds, rolls back on error
                return args.handler(args, PostgresRepository(conn))
        return args.handler(args, None)
    except (ValueError, LookupError, ConnectionError, RuntimeError, OSError, psycopg.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())