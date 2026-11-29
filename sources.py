# Module: sources.py
# Week 10: ABC, polymorphism, API extraction and web scraping.
import json
import re
import time
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from models import FxRate, Game, PriceSnapshot, SaleEvent, Store

CHEAPSHARK_URL = 'https://www.cheapshark.com/api/1.0'


def _utc_now():
    return datetime.now(timezone.utc)


def _get(url, timeout, params=None, headers=None, retries=0):
    for attempt in range(retries + 1):
        try:
            response = requests.get(url, timeout=timeout, params=params, headers=headers)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < retries:
                    delay = response.headers.get('Retry-After', 2 ** attempt)
                    delay = int(delay) if str(delay).isdigit() else 2 ** attempt
                    time.sleep(min(delay, 60))
                    continue
            response.raise_for_status()
            return response
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise ConnectionError(f'Request failed: {url}') from exc
        except requests.RequestException as exc:
            raise ConnectionError(f'Request failed: {url}') from exc


def _snapshot(game, store_id, sale, normal, source, raw, stamp):
    if any(not p.is_finite() or p < 0 for p in (sale, normal)):
        raise ValueError('Invalid price')
    if game.id is None:
        raise ValueError('Save the game before fetching prices')
    savings = max(Decimal(0), (normal - sale) / normal * 100) if normal else Decimal(0)
    return PriceSnapshot(None, game.id, store_id, sale, normal,
                         savings.quantize(Decimal('0.01')), source, stamp, raw)


def _parse_prices(game, data, source, stamp):
    info = data['info']
    lowest = data.get('cheapestPriceEver') or {}
    game = replace(game, title=info.get('title') or game.title,
                   steam_app_id=int(info.get('steamAppID') or 0) or game.steam_app_id)
    if lowest.get('price') is not None:
        game = replace(game, cheapest_price_ever=Decimal(str(lowest['price'])),
                       cheapest_ever_date=datetime.fromtimestamp(int(lowest['date']), timezone.utc)
                       if lowest.get('date') else None)
    snapshots = [_snapshot(game, int(d['storeID']), Decimal(str(d['price'])),
                           Decimal(str(d['retailPrice'])), source, d, stamp) for d in data['deals']]
    return game, snapshots


class PriceSource(ABC):
    @property
    @abstractmethod
    def source_name(self) -> str:
        ...

    @abstractmethod
    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        ...


class CheapSharkSource(PriceSource):
    def __init__(self, user_agent: str, timeout_sec: float = 10.0, max_retries: int = 3):
        if not user_agent.strip() or user_agent.lower().startswith(('python-requests', 'curl', 'mozilla', 'wget')):
            raise ValueError('Use a descriptive User-Agent')
        if timeout_sec <= 0 or max_retries < 0:
            raise ValueError('Invalid timeout or retries')
        self.user_agent, self.timeout_sec, self.max_retries = user_agent.strip(), timeout_sec, max_retries

    @property
    def source_name(self) -> str:
        return 'cheapshark'

    def _json(self, endpoint, params=None):
        return _get(f'{CHEAPSHARK_URL}/{endpoint}', self.timeout_sec, params,
                    {'User-Agent': self.user_agent}, self.max_retries).json()

    def fetch_stores(self) -> list[Store]:
        return [Store(int(s['storeID']), s['storeName'], int(s['isActive']) == 1)
                for s in self._json('stores')]

    def search_game(self, title: str) -> list[Game]:
        if not title.strip():
            raise ValueError('Game title cannot be empty')
        return [Game(None, str(g['gameID']), g['external'], int(g.get('steamAppID') or 0) or None)
                for g in self._json('games', {'title': title.strip()})]

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        try:
            return _parse_prices(game, self._json('games', {'id': game.cheapshark_game_id}),
                                 self.source_name, _utc_now())
        except (KeyError, TypeError, ArithmeticError) as exc:
            raise ValueError('Invalid CheapShark response') from exc


class SteamStoreSource(PriceSource):
    def __init__(self, country_code: str = 'tr', timeout_sec: float = 10.0):
        self.country_code, self.timeout_sec = country_code, timeout_sec

    @property
    def source_name(self) -> str:
        return 'steam'

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        if not game.steam_app_id:
            return game, []
        app_id = str(game.steam_app_id)
        response = _get('https://store.steampowered.com/api/appdetails', self.timeout_sec,
                        {'appids': app_id, 'cc': self.country_code})
        try:
            entry = response.json()[app_id]
            if entry['success'] is False:
                return game, []
            if entry['success'] is not True:
                raise ValueError('Invalid Steam success flag')
            data = entry['data']
            price = data.get('price_overview')
            if price is None:
                if not data.get('is_free'):
                    return game, []
                price = {'currency': 'USD', 'initial': 0, 'final': 0, 'is_free': True}
            # The database and business rules expect USD prices.
            if price['currency'] != 'USD':
                raise ValueError('Steam price is not in USD')
            snap = _snapshot(game, 1, Decimal(str(price['final'])) / 100,
                             Decimal(str(price['initial'])) / 100,
                             self.source_name, price, _utc_now())
            return game, [snap]
        except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
            raise ValueError('Invalid Steam response') from exc


class FixturePriceSource(PriceSource):
    def __init__(self, fixtures_dir: Path):
        self.fixtures_dir = Path(fixtures_dir)
        if not self.fixtures_dir.is_dir():
            raise FileNotFoundError(fixtures_dir)

    @property
    def source_name(self) -> str:
        return 'fixture'

    def fetch_game_prices(self, game: Game) -> tuple[Game, list[PriceSnapshot]]:
        if not re.fullmatch(r'[A-Za-z0-9_-]+', game.cheapshark_game_id):
            raise ValueError('Invalid game ID')
        data = json.loads((self.fixtures_dir / f'{game.cheapshark_game_id}.json').read_text(encoding='utf-8'))
        stamp = datetime.fromisoformat(data.get('fetched_at', '2000-01-01T00:00:00+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return _parse_prices(game, data, self.source_name, stamp)


def fetch_usd_try_rate(timeout_sec: float = 8.0,
                       fallback_xml_url: str = 'https://www.tcmb.gov.tr/kurlar/today.xml') -> FxRate:
    def rate(value):
        text = str(value)
        return Decimal(text.replace('.', '').replace(',', '.') if ',' in text else text)

    try:
        usd = _get('https://finans.truncgil.com/today.json', timeout_sec).json()['USD']
        buying = rate(usd.get('Alış', usd.get('Buying')))
        selling = rate(usd.get('Satış', usd.get('Selling')))
        if any(not v.is_finite() or v <= 0 for v in (buying, selling)):
            raise ValueError('Invalid exchange rate')
        return FxRate(None, 'USD', buying, selling, 'truncgil', _utc_now())
    except (ConnectionError, ValueError, KeyError, TypeError, ArithmeticError):
        try:
            usd = ET.fromstring(_get(fallback_xml_url, timeout_sec).content).find(".//Currency[@CurrencyCode='USD']")
            unit = rate(usd.findtext('Unit', '1'))
            buying, selling = rate(usd.findtext('ForexBuying')) / unit, rate(usd.findtext('ForexSelling')) / unit
            if any(not v.is_finite() or v <= 0 for v in (buying, selling)):
                raise ValueError('Invalid exchange rate')
            return FxRate(None, 'USD', buying, selling, 'tcmb', _utc_now())
        except (ConnectionError, ValueError, ET.ParseError, AttributeError, ArithmeticError) as exc:
            raise ConnectionError('Both exchange-rate sources failed') from exc


class SteamSaleScraper:
    def __init__(self, target_url: str, fallback_html_path: Path | None = None):
        self.target_url = target_url
        self.fallback_html_path = Path(fallback_html_path) if fallback_html_path else None

    def scrape_events(self) -> list[SaleEvent]:
        try:
            return self._parse(_get(self.target_url, 10).text)
        except (ConnectionError, ValueError) as exc:
            if not self.fallback_html_path:
                if isinstance(exc, ConnectionError):
                    raise RuntimeError('Could not download sale calendar') from exc
                raise
            try:
                return self._parse(self.fallback_html_path.read_text(encoding='utf-8'))
            except OSError as error:
                raise RuntimeError('Could not read fallback HTML') from error

    def _parse(self, html):
        soup = BeautifulSoup(html, 'html.parser')
        months = 'January February March April May June July August September October November December'.split()
        month = {key.lower(): i for i, name in enumerate(months, 1) for key in (name, name[:3])}
        pattern = '|'.join(sorted(month, key=len, reverse=True))
        # Support both 17 December and December 17, including abbreviated months.
        endpoint = rf'(?:(?:{pattern})\.?\s+\d{{1,2}}|\d{{1,2}}(?:\s+(?:{pattern})\.?)?)(?:,?\s+20\d{{2}})?'
        date_range = re.compile(rf'(?<!\w)({endpoint})\s*(?:[-–—]|\bto\b)\s*({endpoint})(?!\w)', re.I)
        sale_name = re.compile(r'\b(?:Steam\s+)?(?:Spring|Summer|Autumn|Fall|Winter)\s+Sale(?:\s+20\d{2})?\b', re.I)
        today = _utc_now().date()
        events = {}

        def parts(value):
            words = re.findall(r'[A-Za-z]+|\d+', value)
            day = next(int(w) for w in words if w.isdigit() and len(w) <= 2)
            mon = next((month[w.lower()] for w in words if w.lower() in month), None)
            year = next((int(w) for w in words if w.isdigit() and len(w) == 4), None)
            return day, mon, year

        headings = ('h2', 'h3', 'h4', 'h5')
        for tag in soup.select('h2, h3, h4, h5, tr'):
            name = sale_name.search(tag.get_text(' ', strip=True))
            if not name:
                continue
            match = date_range.search(tag.get_text(' ', strip=True))
            # Only look at nearby content before the next sale heading.
            if not match and tag.name in headings:
                for sibling in tag.next_siblings:
                    if getattr(sibling, 'name', None) in headings:
                        break
                    if getattr(sibling, 'name', None):
                        if sibling.find(headings) or sale_name.search(sibling.get_text(' ', strip=True)):
                            break
                        match = date_range.search(sibling.get_text(' ', strip=True))
                        if match:
                            break
            if not match:
                continue
            d1, m1, y1 = parts(match[1])
            d2, m2, y2 = parts(match[2])
            m1, m2 = m1 or m2, m2 or m1
            if not m1:
                continue
            year = re.search(r'20\d{2}', name.group())
            y1 = y1 or (y2 - (m1 > m2) if y2 else int(year.group()) if year else today.year)
            y2 = y2 or y1 + (m1 > m2)
            try:
                start, end = date(y1, m1, d1), date(y2, m2, d2)
            except ValueError:
                continue
            if end < start or start < today:
                continue
            label = name.group()
            events[label.lower(), start] = SaleEvent(None, label, start, end, self.target_url)
        if not events:
            raise ValueError('No upcoming sale dates found')
        return sorted(events.values(), key=lambda event: event.start_date)
