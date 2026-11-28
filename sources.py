# Module: sources.py
# Open task pool: Any team member can implement the API clients, fixture loader, or web scraper.
# Covered PDF Topics: Week 10 - ABC & Polymorphism (PriceSource), API extraction, HTTP 429 retry, Web Scraping (BeautifulSoup)

from abc import ABC, abstractmethod
from pathlib import Path
from models import FxRate, Game, PriceSnapshot, SaleEvent, Store


class PriceSource(ABC):
    """
    Purpose: Abstract base class unifying live APIs and offline JSON fixtures under one interface.
    PDF Topic: Week 10 Slides 61-63 (ABC, Polymorphism, Liskov Substitution Principle).
    """

    @property
    @abstractmethod
    def source_name(self) -> str:
        """
        Purpose: Returns the identifier of the data source ('cheapshark', 'steam', or 'fixture').
        Args: None.
        Returns:
            str: Source identifier string.
        Raises: None.
        PDF Topic: Week 10 Slides 60-61.
        """
        ...

    @abstractmethod
    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        """
        Purpose: Fetches current store prices and historical lowest price metadata for a game.
        Args:
            game (Game): Target game entity.
        Returns:
            tuple[Game, list[PriceSnapshot]]: Updated Game metadata and extracted PriceSnapshots.
        Raises:
            ConnectionError: If network request fails or rate-limit retries are exhausted.
            ValueError: If response payload cannot be parsed.
        PDF Topic: Week 10 Slides 62-63 (Polymorphic contract).
        """
        ...


class CheapSharkSource(PriceSource):
    """
    Purpose: Fetches storefront lists, game search results, and multi-store prices from CheapShark REST API.
    PDF Topic: Week 10 Slide 63 & Robustness (custom User-Agent, HTTP 429 Retry-After backoff).
    """

    def __init__(self, user_agent: str, timeout_sec: float = 10.0, max_retries: int = 3) -> None:
        """
        Purpose: Configures CheapShark client with a mandatory descriptive User-Agent header.
        Args:
            user_agent (str): Descriptive identifier, e.g., 'OyunIndirimAvcisi/1.0 (team@uni.edu.tr)'.
            timeout_sec (float): HTTP request timeout in seconds.
            max_retries (int): Maximum retry attempts on HTTP 429 / 5xx responses.
        Returns: None.
        Raises:
            ValueError: If user_agent is empty or generic.
        PDF Topic: Week 10 Slide 54 & API Robustness.
        """
        ...

    def fetch_stores(self) -> list[Store]:
        """
        Purpose: Retrieves all 35 digital stores from GET /api/1.0/stores.
        Args: None.
        Returns:
            list[Store]: List of Store objects with active status.
        Raises:
            ConnectionError: On HTTP error or timeout.
        PDF Topic: REST API JSON extraction.
        """
        ...

    def search_game(self, title: str) -> list[Game]:
        """
        Purpose: Searches games by title via GET /api/1.0/games?title=...
        Args:
            title (str): Game title query.
        Returns:
            list[Game]: Candidate Game objects.
        Raises:
            ValueError: If title is blank.
            ConnectionError: On HTTP failure.
        PDF Topic: REST API JSON extraction.
        """
        ...

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        """
        Purpose: Fetches store deals and cheapestPriceEver from GET /api/1.0/games?id=<gameID>.
        Args:
            game (Game): Game containing cheapshark_game_id.
        Returns:
            tuple[Game, list[PriceSnapshot]]: Updated Game and per-store PriceSnapshots.
        Raises:
            ConnectionError: If HTTP 429 Retry-After backoff exceeds max_retries.
        PDF Topic: Week 10 Slide 63 (Polymorphic override).
        """
        ...


class SteamStoreSource(PriceSource):
    """
    Purpose: Fetches official Steam store pricing (cc=tr) as a secondary verification source.
    PDF Topic: Week 10 Slide 63 (Second concrete PriceSource implementation).
    """

    def __init__(self, country_code: str = "tr", timeout_sec: float = 10.0) -> None:
        """
        Purpose: Initializes Steam Store API client with region code and timeout.
        Args:
            country_code (str): Steam region code (default 'tr').
            timeout_sec (float): Request timeout in seconds.
        Returns: None.
        Raises: None.
        PDF Topic: Week 10 Slide 54.
        """
        ...

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        """
        Purpose: Queries Steam appdetails API if game.steam_app_id is set and converts cents to Decimal.
        Args:
            game (Game): Game entity with optional steam_app_id.
        Returns:
            tuple[Game, list[PriceSnapshot]]: Game and single-item Steam snapshot list (empty if no steam_app_id).
        Raises:
            ConnectionError: If Steam Store API fails.
        PDF Topic: Week 10 Slide 63 (Polymorphism).
        """
        ...


class FixturePriceSource(PriceSource):
    """
    Purpose: Loads recorded JSON responses from disk for deterministic offline demos and testing.
    PDF Topic: Week 10 Slide 76 (Offline deterministic execution).
    """

    def __init__(self, fixtures_dir: Path) -> None:
        """
        Purpose: Sets the directory path containing offline JSON fixture files.
        Args:
            fixtures_dir (Path): Directory with sample API JSON files.
        Returns: None.
        Raises:
            FileNotFoundError: If fixtures_dir does not exist.
        PDF Topic: Robustness & offline testing.
        """
        ...

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        """
        Purpose: Parses local fixture JSON for the given game into PriceSnapshot objects.
        Args:
            game (Game): Target game.
        Returns:
            tuple[Game, list[PriceSnapshot]]: Game and fixture snapshots.
        Raises:
            FileNotFoundError: If no fixture file matches the game ID.
        PDF Topic: Week 10 Slide 63 (LSP-compliant offline substitute).
        """
        ...


def fetch_usd_try_rate(
    timeout_sec: float = 8.0,
    fallback_xml_url: str = "https://www.tcmb.gov.tr/kurlar/today.xml",
) -> FxRate:
    """
    Purpose: Fetches USD/TRY rate from Truncgil JSON API, falling back to TCMB XML feed on failure.
    Args:
        timeout_sec (float): HTTP timeout in seconds.
        fallback_xml_url (str): Backup TCMB XML endpoint URL.
    Returns:
        FxRate: Latest USD/TRY buying and selling rates.
    Raises:
        ConnectionError: If both primary JSON and backup XML sources fail.
    PDF Topic: JSON & XML Data Extraction + multi-source fallback robustness.
    """
    ...


class SteamSaleScraper:
    """
    Purpose: Scrapes upcoming major Steam seasonal sale dates using BeautifulSoup with local HTML fallback.
    PDF Topic: Mandatory course topic - Web Scraping & HTML Data Extraction.
    """

    def __init__(self, target_url: str, fallback_html_path: Path | None = None) -> None:
        """
        Purpose: Configures target sale-calendar URL and optional offline HTML backup file.
        Args:
            target_url (str): Web page URL listing Steam sale dates.
            fallback_html_path (Path | None): Local HTML file used if network access is blocked.
        Returns: None.
        Raises: None.
        PDF Topic: Web Scraping setup.
        """
        ...

    def scrape_events(self) -> list[SaleEvent]:
        """
        Purpose: Downloads HTML (or reads fallback file) and extracts SaleEvent date ranges via BeautifulSoup.
        Args: None.
        Returns:
            list[SaleEvent]: Parsed Steam seasonal sale windows.
        Raises:
            RuntimeError: If neither live URL nor fallback HTML can be read.
            ValueError: If expected date entries cannot be parsed from HTML.
        PDF Topic: Web Scraping & Data Extraction.
        """
        ...