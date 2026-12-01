# Module: cli.py
# Covered PDF Topics: Week 10 - @singledispatch, @overload, default params, Duck typing (write()), CLI entry point
#                     Mandatory topics - Automation & Scheduling

import argparse
import logging
import os
import sys
import time
import difflib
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
    """

    def write(self, text: str) -> int:
        ...


@singledispatch
def format_cell(value: object) -> str:
    """
    Purpose: Formats a report cell value based on its runtime type.
    """
    return str(value)


@format_cell.register(Money)
def _format_money_cell(value: Money) -> str:
    symbols = {"USD": "$", "TRY": "₺"}
    symbol = symbols.get(value.currency, f"{value.currency} ")
    return f"{symbol}{value.amount:.2f}"


@format_cell.register(datetime)
@format_cell.register(date)
def _format_date_cell(value: date | datetime) -> str:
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
    """
    stream.write(f"{title}\n{'=' * len(title)}\n")
    if not rows:
        stream.write("(no rows)\n")
        return
    columns = list(dict.fromkeys(key for row in rows for key in row))
    cells = [[format_cell(row.get(column, "")) for column in columns] for row in rows]
    widths = [max(len(column), *(len(line[i]) for line in cells)) for i, column in enumerate(columns)]

    def line(values: list[str]) -> str:
        return "  ".join(value.ljust(width) for value, width in zip(values, widths)).rstrip() + "\n"

    stream.write(line(columns))
    stream.write(line(["-" * width for width in widths]))
    for values in cells:
        stream.write(line(values))


# ---------------------------------------------------------------------------
# Price-check cycle helpers
# ---------------------------------------------------------------------------

def _get_fx_rate(repo: GameTrackerRepository, now: datetime) -> FxRate | None:
    cached = repo.get_latest_fx_rate("USD")
    if cached is not None and not cached.is_expired(now):
        return cached
    try:
        return repo.save_fx_rate(fetch_usd_try_rate())
    except ConnectionError as exc:
        logger.warning("Could not refresh the USD/TRY rate: %s", exc)
        return cached


def _refresh_stores(repo: GameTrackerRepository, sources: list[PriceSource]) -> None:
    for source in sources:
        fetch_stores = getattr(source, "fetch_stores", None)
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
    known = {snap.store_id: snap for _, snap in repo.get_latest_snapshots_by_store(game.id)}
    current_snapshots: dict[int, PriceSnapshot] = {}
    current_game = game
    for source in sources:
        try:
            current_game, fetched = source.fetch_game_prices(current_game)
        except (ConnectionError, ValueError, OSError) as exc:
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
    if current_game != game:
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
    """
    now = now if now is not None else datetime.now(timezone.utc)
    rate = _get_fx_rate(repo, now)
    if rate is None:
        logger.error("No USD/TRY rate available (empty cache and both sources failed); cycle skipped")
        return 0
    _refresh_stores(repo, sources)

    fetched: dict[int, tuple[Game, list[PriceSnapshot]] | None] = {}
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
            best = min(snapshots, key=lambda s: (s.sale_price, s.store_id))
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
    """
    if interval_minutes < 1:
        raise ValueError("interval_minutes must be at least 1")
    print(f"Scheduler started: checking every {interval_minutes} minute(s). Press Ctrl+C to stop.")
    try:
        while True:
            try:
                with get_db_connection() as conn:
                    count = run_price_check_cycle(PostgresRepository(conn), sources, notifiers)
                print(f"[{datetime.now():%d/%m/%Y %H:%M}] cycle finished: {count} new alert(s)")
            except Exception as exc:
                logger.error("Price check cycle failed: %s", exc)
            time.sleep(interval_minutes * 60)
    except KeyboardInterrupt:
        print("\nScheduler stopped.")


# ---------------------------------------------------------------------------
# Helpers & Simplified Command Handlers
# ---------------------------------------------------------------------------

def _user_agent() -> str:
    return os.environ.get("USER_AGENT") or os.environ.get(
        "CHEAPSHARK_USER_AGENT", "GameSalesHunter/1.0 (university course project)"
    )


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
        value = Decimal(text.strip())
    except InvalidOperation:
        raise ValueError(f"{label} must be a number, got {text!r}") from None
    if not value.is_finite():
        raise ValueError(f"{label} must be a finite number, got {text!r}")
    return value


def _resolve_user(repo: GameTrackerRepository, name: str | None) -> User:
    """Finds user by name, auto-selects if only 1 user exists, or prompts interactively."""
    if name:
        user = repo.get_user_by_name(name.strip())
        if user is None:
            raise LookupError(f"unknown user {name!r}; run 'python cli.py register' first")
        return user

    users = repo.get_all_users()
    if not users:
        raise LookupError("no users registered yet; run 'python cli.py register' first")
    if len(users) == 1:
        return users[0]

    names = ", ".join(u.name for u in users)
    chosen = input(f"Select user ({names}): ").strip()
    user = repo.get_user_by_name(chosen)
    if user is None:
        raise LookupError(f"unknown user {chosen!r}")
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


def _cmd_register(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    """Simplified user registration with interactive prompts and automatic Telegram chat_id linking."""
    name = (args.name or input("Enter your name: ")).strip()
    if not name:
        raise ValueError("name cannot be empty")

    budget_raw = args.budget if args.budget is not None else input("Monthly gaming budget (TRY): ")
    budget = _parse_decimal(budget_raw, "budget")

    chat_id = args.chat_id
    if chat_id is None:
        existing = repo.get_user_by_name(name)
        if existing is not None:
            chat_id = existing.telegram_chat_id
            print(f"Using existing linked Telegram chat_id={chat_id} for {name}.")
        else:
            token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            if not token:
                raise EnvironmentError("TELEGRAM_BOT_TOKEN is missing in .env; pass --chat-id manually.")
            chat_id = TelegramNotifier(token).link_chat_id(timeout_sec=args.timeout)

    user = repo.upsert_user(User(None, name, chat_id, budget))
    print(f"Saved profile: {user.name} (budget: {format_cell(Money(budget, 'TRY'))}, chat_id: {user.telegram_chat_id})")
    return 0


def _cmd_legacy_user(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    """Backward-compatible handler for: python cli.py user <name> <chat_id> <budget>."""
    budget = _parse_decimal(args.budget, "budget")
    user = repo.upsert_user(User(None, args.name, args.chat_id, budget))
    print(f"Saved user {user.name} (id={user.id}), monthly budget {format_cell(Money(budget, 'TRY'))}")
    return 0

def _search_with_typo_fallback(
    title: str,
    repo: GameTrackerRepository,
) -> tuple[Game, list[Game]]:
    """Searches CheapShark; if empty, retries with longest token and fuzzy-matches via difflib."""
    source = CheapSharkSource(_user_agent())
    try:
        candidates = source.search_game(title)
    except ConnectionError as exc:
        logger.warning("CheapShark search failed (%s); searching saved games only", exc)
        candidates = repo.search_games_by_title(title)

    if candidates:
        chosen = next((g for g in candidates if g.title.casefold() == title.casefold()), candidates[0])
        return chosen, candidates

    tokens = [w for w in title.split() if len(w) >= 3]
    if tokens:
        longest_word = max(tokens, key=len)
        try:
            broad = source.search_game(longest_word)
        except ConnectionError:
            broad = repo.search_games_by_title(longest_word)

        if broad:
            title_map = {g.title.casefold(): g for g in broad}
            close = difflib.get_close_matches(title.casefold(), title_map.keys(), n=4, cutoff=0.45)
            ranked = [title_map[k] for k in close] if close else broad[:4]
            suggestion = ranked[0]
            answer = input(
                f"No exact match for {title!r}. Did you mean '{suggestion.title}'? [Y/n]: "
            ).strip().lower()
            if answer in ("", "y", "yes", "e", "evet"):
                return suggestion, ranked

    raise LookupError(f"no game found for {title!r}")


def _cmd_add(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    """Simplified command to add a game to a user's wishlist."""
    user = _resolve_user(repo, args.user)
    title = (args.title or input("Game title to add: ")).strip()
    if not title:
        raise ValueError("game title cannot be empty")

    target = _parse_decimal(args.target, "target price") if args.target is not None else None
    if target is not None and target <= 0:
        raise ValueError("target price must be greater than 0")

    chosen, candidates = _search_with_typo_fallback(title, repo)

    saved = next(
        (g for g in repo.search_games_by_title(chosen.title, limit=50)
         if g.cheapshark_game_id == chosen.cheapshark_game_id),
        None,
    )
    game = saved if saved is not None else repo.upsert_game(chosen)
    repo.add_wishlist_item(WishlistItem(user.id, game.id, target))
    print(f"Added '{game.title}' to {user.name}'s wishlist" + (f" (target: {format_cell(Money(target, 'USD'))})" if target else ""))
    others = [g.title for g in candidates if g is not chosen][:3]
    if others:
        print("Other matches: " + "; ".join(others))
    return 0


def _cmd_remove(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    """Simplified command to remove a game from a user's wishlist."""
    user = _resolve_user(repo, args.user)
    title = (args.title or input("Game title to remove: ")).strip()
    wished = [game for game, _ in repo.get_wishlist_for_user(user.id) if title.casefold() in game.title.casefold()]
    exact = [game for game in wished if game.title.casefold() == title.casefold()]
    matches = exact or wished
    if not matches:
        raise LookupError(f"{title!r} is not on {user.name}'s wishlist")
    if len(matches) > 1:
        raise ValueError("ambiguous title, matches: " + ", ".join(game.title for game in matches))
    repo.remove_wishlist_item(user.id, matches[0].id)
    print(f"Removed '{matches[0].title}' from {user.name}'s wishlist")
    return 0


def _cmd_wish(args: argparse.Namespace, repo: GameTrackerRepository) -> int:
    """Backward-compatible wrapper around add/remove."""
    if args.remove:
        return _cmd_remove(args, repo)
    return _cmd_add(args, repo)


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
    user = _resolve_user(repo, args.user)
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
        with open(args.output, "w", encoding="utf-8") as stream:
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


def _interactive_menu() -> int:
    """Friendly interactive menu when 'python cli.py' is launched with no arguments."""
    while True:
        print("\n=== Game Sales Hunter ===")
        print("1) Register / Update Profile (Auto Telegram Link)")
        print("2) Add Game to Wishlist")
        print("3) Remove Game from Wishlist")
        print("4) Check Prices & Send Alerts Now")
        print("5) Start Auto-Watcher (Periodic Alerts)")
        print("6) Show Wishlist Report")
        print("0) Exit")
        try:
            choice = input("Choose an option: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting Game Sales Hunter. Goodbye!")
            return 0

        if choice == "0":
            print("Goodbye!")
            return 0
        try:
            if choice == "1":
                main(["register"])
            elif choice == "2":
                title = input("Game title: ").strip()
                target = input("Target price in USD (optional, press Enter to skip): ").strip()
                cmd = ["add", title] + (["--target", target] if target else [])
                main(cmd)
            elif choice == "3":
                title = input("Game title to remove: ").strip()
                main(["remove", title])
            elif choice == "4":
                main(["check"])
            elif choice == "5":
                mins = input("Check interval in minutes [15]: ").strip() or "15"
                main(["watch", "--interval", mins])
            elif choice == "6":
                main(["report"])
            else:
                print("Invalid choice, try again.")
        except (KeyboardInterrupt, EOFError):
            print("\nAction cancelled. Returned to main menu.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cli.py", description="Game Sales Hunter CLI")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    source_options = argparse.ArgumentParser(add_help=False)
    source_options.add_argument("--offline", metavar="DIR", help="read prices from JSON fixtures in DIR")
    source_options.add_argument("--steam", action="store_true", help="also query Steam Store API")
    notify_options = argparse.ArgumentParser(add_help=False)
    notify_options.add_argument("--console", action="store_true", help="print alerts only, skip Telegram")

    def add_cmd(name: str, handler, needs_db: bool, help_text: str, parents=()):
        sub = commands.add_parser(name, help=help_text, description=help_text, parents=list(parents))
        sub.set_defaults(handler=handler, needs_db=needs_db)
        return sub

    # Simplified primary commands
    sub = add_cmd("register", _cmd_register, True, "register or update your profile with automatic Telegram linking")
    sub.add_argument("--name", help="your display name")
    sub.add_argument("--budget", help="monthly gaming budget in TRY")
    sub.add_argument("--chat-id", type=int, help="optional manual Telegram chat ID")
    sub.add_argument("--timeout", type=int, default=90, help="seconds to wait for Telegram Start click (default: 90)")

    sub = add_cmd("add", _cmd_add, True, "add a game to your wishlist")
    sub.add_argument("title", nargs="?", help="game title to search and add")
    sub.add_argument("--user", help="username (optional if only one user exists)")
    sub.add_argument("--target", help="optional target price in USD")

    sub = add_cmd("remove", _cmd_remove, True, "remove a game from your wishlist")
    sub.add_argument("title", nargs="?", help="game title to remove")
    sub.add_argument("--user", help="username (optional if only one user exists)")

    add_cmd("check", _cmd_check, True, "fetch prices, evaluate rules and send alerts", [source_options, notify_options])
    add_cmd("fetch", _cmd_fetch, True, "download current prices without sending alerts", [source_options])

    sub = add_cmd("watch", _cmd_run_scheduler, False, "monitor prices automatically at intervals", [source_options, notify_options])
    sub.add_argument("--interval", type=int, default=15, metavar="MINUTES", help="minutes between checks (default: 15)")

    sub = add_cmd("report", _cmd_report, True, "show wishlist report with TRY conversion")
    sub.add_argument("user", nargs="?", help="username (optional if only one user exists)")
    sub.add_argument("--output", metavar="FILE", help="write report to FILE")

    sub = add_cmd("init-db", _cmd_init_db, False, "create database tables and load stores")
    sub.add_argument("--schema", default="schema.sql", help="path to schema.sql")
    sub.add_argument("--skip-stores", action="store_true", help="skip downloading stores")

    sub = add_cmd("scrape-sales", _cmd_scrape_sales, True, "scrape upcoming Steam sale dates")
    sub.add_argument("--url", help="sale calendar URL (or set STEAM_SALES_URL)")
    sub.add_argument("--fallback", metavar="FILE", help="local HTML backup file")

    sub = add_cmd("backup", _cmd_backup, False, "export full database backup via pg_dump")
    sub.add_argument("--output", metavar="FILE", help="output .sql file path")

    # Backward-compatible aliases
    sub = add_cmd("user", _cmd_legacy_user, True, "legacy command: user <name> <chat_id> <budget>")
    sub.add_argument("name")
    sub.add_argument("chat_id", type=int)
    sub.add_argument("budget")

    sub = add_cmd("wish", _cmd_wish, True, "legacy command: wish <user> <title>")
    sub.add_argument("user")
    sub.add_argument("title")
    sub.add_argument("--target")
    sub.add_argument("--remove", action="store_true")

    sub = add_cmd("run-scheduler", _cmd_run_scheduler, False, "alias for 'watch'", [source_options, notify_options])
    sub.add_argument("--interval", type=int, default=60, metavar="MINUTES")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if argv is None and len(sys.argv) == 1:
        try:
            return _interactive_menu()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting Game Sales Hunter. Goodbye!")
            return 0
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code in (0, None) else 1
    try:
        if args.needs_db:
            with get_db_connection() as conn:
                return args.handler(args, PostgresRepository(conn))
        return args.handler(args, None)
    except (ValueError, LookupError, ConnectionError, RuntimeError, OSError, psycopg.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled by user.")
        return 0


if __name__ == "__main__":
    sys.exit(main())