# Module: database.py
# Open task pool: Any team member can implement the connection helpers or repository methods.
# Covered PDF Topics: Week 9 - Psycopg (%s), transactions, JOIN, AVG, ON CONFLICT DO NOTHING RETURNING, pg_dump
#                     Week 10 - Repository pattern (InMemoryRepository vs PostgresRepository)

import copy
import itertools
import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import psycopg
from models import Alert, FxRate, Game, PriceSnapshot, SaleEvent, Store, User, WishlistItem


def get_database_url(env_var: str = "DATABASE_URL") -> str:
    """
    Purpose: Reads and validates the PostgreSQL connection URI from environment variables.
    Args:
        env_var (str): Name of the environment variable (default 'DATABASE_URL').
    Returns:
        str: Valid PostgreSQL connection string.
    Raises:
        EnvironmentError: If the variable is missing or empty.
        ValueError: If the URI does not start with 'postgres://' or 'postgresql://'.
    PDF Topic: Week 9 Slide 36 (Environment-based DATABASE_URL configuration).
    """
    ...
    url = os.environ.get(env_var, "").strip()
    if not url:
        raise EnvironmentError(f"Environment variable {env_var} is missing or empty")
    if not url.startswith(("postgres://", "postgresql://")):
        raise ValueError(f"{env_var} must start with 'postgres://' or 'postgresql://'")
    return url


@contextmanager
def get_db_connection(dsn: str | None = None) -> Iterator[psycopg.Connection]:
    """
    Purpose: Opens a Psycopg v3 connection that commits on block exit and rolls back on exception.
    Args:
        dsn (str | None): Optional connection string; defaults to get_database_url().
    Returns:
        Iterator[psycopg.Connection]: Active transactional database connection.
    Raises:
        psycopg.OperationalError: If the database server cannot be reached.
    PDF Topic: Week 9 Slides 16-17 & 36 (Context manager transaction safety).
    """
    ...
    url = dsn if dsn is not None else get_database_url()
    # Psycopg 3: leaving the "with" block commits, an exception rolls back, and the connection is closed.
    with psycopg.connect(url) as conn:
        yield conn


def apply_schema_file(conn: psycopg.Connection, schema_path: Path) -> None:
    """
    Purpose: Executes schema.sql inside a single transaction to initialize tables, indexes, and views.
    Args:
        conn (psycopg.Connection): Active PostgreSQL connection.
        schema_path (Path): Path to schema.sql.
    Returns: None.
    Raises:
        FileNotFoundError: If schema_path does not exist.
        psycopg.Error: Rolls back and re-raises if any DDL statement fails.
    PDF Topic: Week 9 Slides 5 & 23 (Explicit schema contract).
    """
    ...
    if not schema_path.is_file():
        raise FileNotFoundError(f"Schema file not found: {schema_path}")
    sql = schema_path.read_text(encoding="utf-8")
    # Without parameters, Psycopg 3 accepts multiple statements in one execute().
    # transaction() rolls back everything and re-raises if any statement fails.
    with conn.transaction():
        conn.execute(sql)


def export_sql_backup(dsn: str, output_path: Path) -> Path:
    """
    Purpose: Runs pg_dump to export a full SQL reconstruction script of schema and data.
    Args:
        dsn (str): PostgreSQL connection string.
        output_path (Path): Destination .sql file path.
    Returns:
        Path: Path to the generated backup file.
    Raises:
        RuntimeError: If pg_dump is not installed or exits with a non-zero code.
    PDF Topic: Week 9 Slides 22 & 25 (Database backup and SQL dump).
    """
    ...


class GameTrackerRepository(ABC):
    """
    Purpose: Abstract repository interface decoupling business rules from storage engines.
    PDF Topic: Week 10 Slides 76-79 (Repository pattern).
    """

    @abstractmethod
    def upsert_user(self, user: User) -> User:
        """
        Purpose: Inserts a new user or updates an existing user by telegram_chat_id.
        Args:
            user (User): User entity to persist.
        Returns:
            User: Persisted User with assigned database ID.
        Raises:
            ValueError: If database constraints are violated.
        PDF Topic: Week 9 Slide 34 & Week 10 Slide 77.
        """
        ...

    @abstractmethod
    def get_user_by_name(self, name: str) -> User | None:
        """
        Purpose: Fetches a user by exact name, returning None if not found.
        Args:
            name (str): Username to look up.
        Returns:
            User | None: Matching User or None.
        Raises: None.
        PDF Topic: Week 10 Slide 77 (Returning None on missing record).
        """
        ...

    @abstractmethod
    def upsert_stores(self, stores: list[Store]) -> int:
        """
        Purpose: Bulk inserts or updates storefront metadata.
        Args:
            stores (list[Store]): List of Store records.
        Returns:
            int: Number of processed store records.
        Raises: None.
        PDF Topic: Week 9 Slide 7 (Parameterized batch writes).
        """
        ...

    @abstractmethod
    def upsert_game(self, game: Game) -> Game:
        """
        Purpose: Inserts a game or updates its metadata via unique cheapshark_game_id.
        Args:
            game (Game): Game record to persist.
        Returns:
            Game: Persisted Game with database ID.
        Raises: None.
        PDF Topic: Week 9 Slide 34 (UNIQUE entity identity).
        """
        ...

    @abstractmethod
    def search_games_by_title(self, pattern: str, limit: int = 10) -> list[Game]:
        """
        Purpose: Searches tracked games by case-insensitive title pattern with ordering and limit.
        Args:
            pattern (str): Substring search term.
            limit (int): Maximum number of rows to return.
        Returns:
            list[Game]: Matching games ordered by title.
        Raises: None.
        PDF Topic: Week 9 Slides 11-12 (LIKE pattern matching, ORDER BY, LIMIT).
        """
        ...

    @abstractmethod
    def add_wishlist_item(self, item: WishlistItem) -> None:
        """
        Purpose: Adds a game to a user's wishlist (many-to-many link).
        Args:
            item (WishlistItem): User-game association with optional target price.
        Returns: None.
        Raises:
            LookupError: If user_id or game_id does not exist.
        PDF Topic: Week 9 Slides 19 & 29 (FOREIGN KEY integrity).
        """
        ...

    @abstractmethod
    def remove_wishlist_item(self, user_id: int, game_id: int) -> bool:
        """
        Purpose: Deletes a single wishlist row without affecting user or game records.
        Args:
            user_id (int): User ID.
            game_id (int): Game ID.
        Returns:
            bool: True if a row was deleted, False if no matching row existed.
        Raises: None.
        PDF Topic: Week 9 Slide 15 (DELETE specific record, not table).
        """
        ...

    @abstractmethod
    def get_wishlist_for_user(self, user_id: int) -> list[tuple[Game, WishlistItem]]:
        """
        Purpose: Retrieves all games wished by a given user (forward join direction).
        Args:
            user_id (int): User ID.
        Returns:
            list[tuple[Game, WishlistItem]]: List of (Game, WishlistItem) pairs.
        Raises: None.
        PDF Topic: Week 9 Slides 21 & 31 (INNER JOIN and bidirectional relationship query).
        """
        ...

    @abstractmethod
    def get_users_wanting_game(self, game_id: int) -> list[tuple[User, WishlistItem]]:
        """
        Purpose: Retrieves all users who have a given game on their wishlist (reverse join direction).
        Args:
            game_id (int): Game ID.
        Returns:
            list[tuple[User, WishlistItem]]: List of (User, WishlistItem) pairs.
        Raises: None.
        PDF Topic: Week 9 Slide 31 (Reverse relationship query for group deal rule).
        """
        ...

    @abstractmethod
    def insert_price_snapshot(self, snapshot: PriceSnapshot) -> PriceSnapshot:
        """
        Purpose: Appends a new price observation row and returns it with its generated snapshot ID.
        Args:
            snapshot (PriceSnapshot): Price observation to record.
        Returns:
            PriceSnapshot: Persisted snapshot with ID.
        Raises: None.
        PDF Topic: Week 9 Slide 18 (Store repeated events as rows).
        """
        ...

    @abstractmethod
    def get_average_price_last_days(self, game_id: int, days: int = 30) -> Decimal | None:
        """
        Purpose: Computes the average sale price of a game over the last N days.
        Args:
            game_id (int): Game ID.
            days (int): Lookback window in days (default 30).
        Returns:
            Decimal | None: Average price or None if no historical rows exist.
        Raises: None.
        PDF Topic: Week 9 Slides 10 & 13 (Indexed time-window filtering and SQL AVG).
        """
        ...

    @abstractmethod
    def get_latest_snapshots_by_store(self, game_id: int) -> list[tuple[Store, PriceSnapshot]]:
        """
        Purpose: Fetches the most recent price snapshot per active store for a game.
        Args:
            game_id (int): Game ID.
        Returns:
            list[tuple[Store, PriceSnapshot]]: Store and latest snapshot pairs.
        Raises: None.
        PDF Topic: Week 9 Slides 20-21 (View / JOIN query).
        """
        ...

    @abstractmethod
    def save_fx_rate(self, rate: FxRate) -> FxRate:
        """
        Purpose: Persists a freshly fetched exchange rate record.
        Args:
            rate (FxRate): Exchange rate data.
        Returns:
            FxRate: Persisted FxRate with ID.
        Raises: None.
        PDF Topic: Week 9 Slide 41 (Refreshing cached data).
        """
        ...

    @abstractmethod
    def get_latest_fx_rate(self, currency_code: str = "USD") -> FxRate | None:
        """
        Purpose: Retrieves the latest cached exchange rate for a currency code.
        Args:
            currency_code (str): Currency code (default 'USD').
        Returns:
            FxRate | None: Most recent FxRate or None if empty.
        Raises: None.
        PDF Topic: Week 9 Slides 12 & 41 (ORDER BY DESC LIMIT 1 cache lookup).
        """
        ...

    @abstractmethod
    def upsert_sale_events(self, events: list[SaleEvent]) -> int:
        """
        Purpose: Inserts or updates scraped seasonal sale windows.
        Args:
            events (list[SaleEvent]): Scraped sale events.
        Returns:
            int: Number of upserted records.
        Raises: None.
        PDF Topic: Week 9 Slide 7.
        """
        ...

    @abstractmethod
    def get_upcoming_sale_events(self, from_date: datetime, within_days: int = 10) -> list[SaleEvent]:
        """
        Purpose: Returns major sales starting within the next N days or currently active.
        Args:
            from_date (datetime): Reference timestamp.
            within_days (int): Lookahead window in days (default 10).
        Returns:
            list[SaleEvent]: Matching upcoming or active sale events.
        Raises: None.
        PDF Topic: Week 9 Slide 9 (Date-range WHERE filtering).
        """
        ...

    @abstractmethod
    def record_alert_if_new(self, alert: Alert) -> Alert | None:
        """
        Purpose: Atomically inserts an alert; returns None if (user_id, rule_type, snapshot_id) already exists.
        Args:
            alert (Alert): Candidate alert to record.
        Returns:
            Alert | None: Persisted Alert with ID if newly inserted, None if duplicate.
        Raises: None.
        PDF Topic: Week 9 Slide 35 ("Two buyers, one item" - ON CONFLICT DO NOTHING RETURNING).
        """
        ...


class PostgresRepository(GameTrackerRepository):
    """
    Purpose: PostgreSQL implementation of GameTrackerRepository using Psycopg v3 (%s placeholders).
    PDF Topic: Week 9 Slide 36 & Week 10 Slide 78 (SqlOrders pattern).
    """

    def __init__(self, conn: psycopg.Connection) -> None:
        """
        Purpose: Binds an active Psycopg connection to the repository instance.
        Args:
            conn (psycopg.Connection): Open database connection.
        Returns: None.
        Raises: None.
        PDF Topic: Week 10 Slide 78.
        """
        ...

    # Implement all abstract methods from GameTrackerRepository using parameterized SQL (%s).
    ...


class InMemoryRepository(GameTrackerRepository):
    """
    Purpose: In-memory dictionary/list repository for offline unit testing without a database server.
    PDF Topic: Week 10 Slides 76-79 (Testing business rules on a laptop without a database).
    """

    def __init__(self) -> None:
        """
        Purpose: Initializes fresh per-instance collections (avoiding shared mutable class attributes).
        Args: None.
        Returns: None.
        Raises: None.
        PDF Topic: Week 10 Slides 57-58 (Per-instance mutable collections).
        """
        ...

    # Implement all abstract methods from GameTrackerRepository using in-memory structures.
        self._users: dict[int, User] = {}
        self._stores: dict[int, Store] = {}
        self._games: dict[int, Game] = {}
        self._wishlist: dict[tuple[int, int], WishlistItem] = {}
        self._snapshots: list[PriceSnapshot] = []
        self._fx_rates: list[FxRate] = []
        self._sale_events: dict[tuple[str, date], SaleEvent] = {}
        self._alerts: dict[tuple[int, str, int], Alert] = {}
        self._ids = {
            name: itertools.count(1)
            for name in ("user", "game", "snapshot", "fx_rate", "sale_event", "alert")
        }

    # Implements all abstract methods from GameTrackerRepository using in-memory structures.
    # Behaviour mirrors schema.sql (UNIQUE keys, foreign keys) so rule tests match PostgreSQL.

    def upsert_user(self, user: User) -> User:
        for other in self._users.values():
            if other.name == user.name and other.telegram_chat_id != user.telegram_chat_id:
                raise ValueError(f"user name already taken: {user.name!r}")
        existing = next(
            (u for u in self._users.values() if u.telegram_chat_id == user.telegram_chat_id),
            None,
        )
        saved = copy.copy(user)  # copies, so later changes on the caller's object do not leak in
        saved.id = existing.id if existing is not None else next(self._ids["user"])
        self._users[saved.id] = saved
        return copy.copy(saved)

    def get_user_by_name(self, name: str) -> User | None:
        for user in self._users.values():
            if user.name == name:
                return copy.copy(user)
        return None

    def upsert_stores(self, stores: list[Store]) -> int:
        for store in stores:
            self._stores[store.id] = store
        return len(stores)

    def upsert_game(self, game: Game) -> Game:
        existing = next(
            (g for g in self._games.values() if g.cheapshark_game_id == game.cheapshark_game_id),
            None,
        )
        game_id = existing.id if existing is not None else next(self._ids["game"])
        saved = replace(game, id=game_id)
        self._games[game_id] = saved
        return saved

    def search_games_by_title(self, pattern: str, limit: int = 10) -> list[Game]:
        needle = pattern.lower()
        matches = [g for g in self._games.values() if needle in g.title.lower()]
        return sorted(matches, key=lambda g: g.title.lower())[:limit]

    def add_wishlist_item(self, item: WishlistItem) -> None:
        if item.user_id not in self._users:
            raise LookupError(f"unknown user_id: {item.user_id}")
        if item.game_id not in self._games:
            raise LookupError(f"unknown game_id: {item.game_id}")
        key = (item.user_id, item.game_id)
        existing = self._wishlist.get(key)
        added_at = item.added_at or (
            existing.added_at if existing is not None else datetime.now(timezone.utc)
        )
        self._wishlist[key] = replace(item, added_at=added_at)

    def remove_wishlist_item(self, user_id: int, game_id: int) -> bool:
        return self._wishlist.pop((user_id, game_id), None) is not None

    def get_wishlist_for_user(self, user_id: int) -> list[tuple[Game, WishlistItem]]:
        rows = [
            (self._games[gid], item)
            for (uid, gid), item in self._wishlist.items()
            if uid == user_id
        ]
        return sorted(rows, key=lambda row: row[0].title.lower())

    def get_users_wanting_game(self, game_id: int) -> list[tuple[User, WishlistItem]]:
        rows = [
            (copy.copy(self._users[uid]), item)
            for (uid, gid), item in self._wishlist.items()
            if gid == game_id
        ]
        return sorted(rows, key=lambda row: row[0].id)

    def insert_price_snapshot(self, snapshot: PriceSnapshot) -> PriceSnapshot:
        saved = replace(snapshot, id=next(self._ids["snapshot"]))
        self._snapshots.append(saved)
        return saved

    def get_average_price_last_days(self, game_id: int, days: int = 30) -> Decimal | None:
        recent = [
            s
            for s in self._snapshots
            if s.game_id == game_id
            # "now" uses the snapshot's own timezone style (naive or aware), like a DB clock
            and s.fetched_at >= datetime.now(s.fetched_at.tzinfo) - timedelta(days=days)
        ]
        if not recent:
            return None
        return sum((s.sale_price for s in recent), Decimal("0")) / len(recent)

    def get_latest_snapshots_by_store(self, game_id: int) -> list[tuple[Store, PriceSnapshot]]:
        latest: dict[int, PriceSnapshot] = {}
        for snap in self._snapshots:
            if snap.game_id != game_id:
                continue
            current = latest.get(snap.store_id)
            if current is None or (snap.fetched_at, snap.id) >= (current.fetched_at, current.id):
                latest[snap.store_id] = snap
        return [
            (self._stores[store_id], snap)
            for store_id, snap in sorted(latest.items())
            if store_id in self._stores and self._stores[store_id].is_active
        ]

    def save_fx_rate(self, rate: FxRate) -> FxRate:
        saved = replace(rate, id=next(self._ids["fx_rate"]))
        self._fx_rates.append(saved)
        return saved

    def get_latest_fx_rate(self, currency_code: str = "USD") -> FxRate | None:
        candidates = [r for r in self._fx_rates if r.currency_code == currency_code]
        return max(candidates, key=lambda r: (r.fetched_at, r.id), default=None)

    def upsert_sale_events(self, events: list[SaleEvent]) -> int:
        for event in events:
            key = (event.name, event.start_date)  # same uniqueness as schema.sql
            existing = self._sale_events.get(key)
            event_id = existing.id if existing is not None else next(self._ids["sale_event"])
            self._sale_events[key] = replace(event, id=event_id)
        return len(events)

    def get_upcoming_sale_events(self, from_date: datetime, within_days: int = 10) -> list[SaleEvent]:
        window_start = from_date.date()
        window_end = window_start + timedelta(days=within_days)
        rows = [
            e
            for e in self._sale_events.values()
            if e.end_date >= window_start and e.start_date <= window_end
        ]
        return sorted(rows, key=lambda e: e.start_date)

    def record_alert_if_new(self, alert: Alert) -> Alert | None:
        key = (alert.user_id, alert.rule_type, alert.snapshot_id)
        if key in self._alerts:
            return None
        saved = replace(alert, id=next(self._ids["alert"]))
        self._alerts[key] = saved
        return saved