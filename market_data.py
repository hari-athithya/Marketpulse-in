"""Market data fetch, cache, and signal helpers for MarketPulse IN.

Good quotes are cached in memory. A failed fetch is never stored as a zero
price, and it never produces a buy/sell/hold signal.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import threading
import time
from urllib.parse import urlparse

import pandas as pd
import pytz
import yfinance as yf

log = logging.getLogger("marketpulse")

IST = pytz.timezone("Asia/Kolkata")
CACHE_SECONDS = 45
CLOSED_CACHE_SECONDS = 600          # longer cache when the market is closed
STALE_MAX_SECONDS = 2 * 24 * 3600   # last good quote is dropped after 2 days
MAX_BAR_AGE_DAYS = 7                # a last bar older than this is not a quote
FAIL_BACKOFF_SECONDS = 30           # do not re-fetch a failing ticker every request
MARKET_OPEN_MIN = 9 * 60 + 15
MARKET_CLOSE_MIN = 15 * 60 + 30

# Verified against the Yahoo chart API on 2026-12-03:
# WIPRO.NS is WIPRO LTD, ZENSARTECH.NS is ZENSAR TECHNOLOGIES LTD.
# ZENSAR.NS returns 404, so the older symbol stays.
UNIVERSE = [
    {"name": "TCS", "symbol": "TCS.NS", "sector": "IT", "kind": "stock"},
    {"name": "Infosys", "symbol": "INFY.NS", "sector": "IT", "kind": "stock"},
    {"name": "Wipro", "symbol": "WIPRO.NS", "sector": "IT", "kind": "stock"},
    {"name": "HCL Tech", "symbol": "HCLTECH.NS", "sector": "IT", "kind": "stock"},
    {"name": "Tech Mahindra", "symbol": "TECHM.NS", "sector": "IT", "kind": "stock"},
    {"name": "Coforge", "symbol": "COFORGE.NS", "sector": "IT", "kind": "stock"},
    {"name": "Happiest Minds", "symbol": "HAPPSTMNDS.NS", "sector": "IT", "kind": "stock"},
    {"name": "Zensar Tech", "symbol": "ZENSARTECH.NS", "sector": "IT", "kind": "stock"},
    {"name": "Mphasis", "symbol": "MPHASIS.NS", "sector": "IT", "kind": "stock"},
    {"name": "Adani Power", "symbol": "ADANIPOWER.NS", "sector": "Power", "kind": "stock"},
    {"name": "Reliance", "symbol": "RELIANCE.NS", "sector": "Energy", "kind": "stock"},
    {"name": "SBI", "symbol": "SBIN.NS", "sector": "Banking", "kind": "stock"},
    {"name": "HDFC Bank", "symbol": "HDFCBANK.NS", "sector": "Banking", "kind": "stock"},
    {"name": "ICICI Bank", "symbol": "ICICIBANK.NS", "sector": "Banking", "kind": "stock"},
    # Demerged in Oct/Nov 2025: TATAMOTORS became TMPV; the commercial arm lists as TMCV.
    {"name": "Tata Motors", "symbol": "TMPV.NS", "sector": "Auto", "kind": "stock"},
    {"name": "Tata Motors CV", "symbol": "TMCV.NS", "sector": "Auto", "kind": "stock"},
    {"name": "Tata Steel", "symbol": "TATASTEEL.NS", "sector": "Metals", "kind": "stock"},
    {"name": "Vodafone Idea", "symbol": "IDEA.NS", "sector": "Telecom", "kind": "stock"},
    {"name": "ONGC", "symbol": "ONGC.NS", "sector": "Energy", "kind": "stock"},
    {"name": "GoldBeES", "symbol": "GOLDBEES.NS", "sector": "ETF", "kind": "etf"},
    {"name": "SBI Gold ETF", "symbol": "SETFGOLD.NS", "sector": "ETF", "kind": "etf"},
    {"name": "HDFC Gold ETF", "symbol": "HDFCGOLD.NS", "sector": "ETF", "kind": "etf"},
    {"name": "SilverBeES", "symbol": "SILVERBEES.NS", "sector": "ETF", "kind": "etf"},
    {"name": "NiftyBeES", "symbol": "NIFTYBEES.NS", "sector": "ETF", "kind": "etf"},
    {"name": "BankBeES", "symbol": "BANKBEES.NS", "sector": "ETF", "kind": "etf"},
    {"name": "JuniorBeES", "symbol": "JUNIORBEES.NS", "sector": "ETF", "kind": "etf"},
    {"name": "Motilal Nasdaq 100 ETF", "symbol": "MON100.NS", "sector": "ETF", "kind": "etf"},
    {"name": "LiquidBeES", "symbol": "LIQUIDBEES.NS", "sector": "ETF", "kind": "etf"},
    {"name": "CPSE ETF", "symbol": "CPSEETF.NS", "sector": "ETF", "kind": "etf"},
]

for _e in UNIVERSE:
    _e.setdefault("market", "India")
    _e.setdefault("currency", "INR")


def _x(name, symbol, sector, market, currency):
    return {"name": name, "symbol": symbol, "sector": sector, "kind": "stock",
            "market": market, "currency": currency}


# Extra markets (Yahoo symbols): US stocks, crypto, forex, commodities.
UNIVERSE += [
    _x("Apple", "AAPL", "US Tech", "US", "USD"),
    _x("Microsoft", "MSFT", "US Tech", "US", "USD"),
    _x("NVIDIA", "NVDA", "US Tech", "US", "USD"),
    _x("Alphabet", "GOOGL", "US Tech", "US", "USD"),
    _x("Amazon", "AMZN", "US Consumer", "US", "USD"),
    _x("Tesla", "TSLA", "US Auto", "US", "USD"),
    _x("Meta", "META", "US Tech", "US", "USD"),
    _x("Bitcoin", "BTC-USD", "Crypto", "Crypto", "USD"),
    _x("Ethereum", "ETH-USD", "Crypto", "Crypto", "USD"),
    _x("Solana", "SOL-USD", "Crypto", "Crypto", "USD"),
    _x("XRP", "XRP-USD", "Crypto", "Crypto", "USD"),
    _x("Dogecoin", "DOGE-USD", "Crypto", "Crypto", "USD"),
    _x("USD-INR", "USDINR=X", "Currency", "Forex", "FX"),
    _x("EUR-INR", "EURINR=X", "Currency", "Forex", "FX"),
    _x("GBP-INR", "GBPINR=X", "Currency", "Forex", "FX"),
    _x("EUR-USD", "EURUSD=X", "Currency", "Forex", "FX"),
    _x("Gold", "GC=F", "Metals", "Commodities", "USD"),
    _x("Silver", "SI=F", "Metals", "Commodities", "USD"),
    _x("Crude Oil", "CL=F", "Energy", "Commodities", "USD"),
    _x("Natural Gas", "NG=F", "Energy", "Commodities", "USD"),
]

INDICES = [
    {"name": "NIFTY 50", "symbol": "^NSEI"},
    {"name": "SENSEX", "symbol": "^BSESN"},
    {"name": "NIFTY IT", "symbol": "^CNXIT"},
    {"name": "BANKNIFTY", "symbol": "^NSEBANK"},
]

_stock_lock = threading.Lock()
_index_lock = threading.Lock()


def now_iso():
    return datetime.now(IST).isoformat(timespec="seconds")


def is_market_open(now=None):
    """Weekday session, 09:15–15:30 IST. Exchange holidays are not listed."""
    if now is None:
        now = datetime.now(IST)
    elif now.tzinfo is None:
        now = IST.localize(now)
    else:
        now = now.astimezone(IST)
    minutes = now.hour * 60 + now.minute
    return now.weekday() < 5 and MARKET_OPEN_MIN <= minutes < MARKET_CLOSE_MIN


def calculate_rsi(prices, period=14):
    """Simplified RSI from a list of closes. None when there is not enough history."""
    if len(prices) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def get_signal(rsi, chg_pct):
    """Buy/sell/hold from RSI and percent change. None when either input is missing."""
    if rsi is None or chg_pct is None:
        return None
    if rsi < 35 and chg_pct > 0:
        return "buy"
    if rsi > 70:
        return "hold"
    if rsi < 50 and chg_pct < -1.5:
        return "sell"
    if chg_pct > 1.5 and rsi < 65:
        return "buy"
    if chg_pct < -1.5:
        return "sell"
    return "hold"


def safe_http_url(url):
    """Return url when it is http(s) with a host, otherwise None."""
    if not isinstance(url, str):
        return None
    candidate = url.strip()
    parsed = urlparse(candidate)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return candidate
    return None


def find_stock(name):
    for entry in UNIVERSE:
        if entry["name"] == name:
            return entry
    return None


def unavailable(entry):
    return {
        "name": entry["name"],
        "symbol": entry["symbol"],
        "sector": entry.get("sector"),
        "kind": entry.get("kind"),
        "status": "unavailable",
        "price": None,
        "prev_close": None,
        "change": None,
        "change_abs": None,
        "rsi": None,
        "signal": None,
        "avg_volume_3m": None,
        "as_of": None,
        "stale": False,
    }


class QuoteBook:
    """In-memory book of the last good quote per name. Failures are not stored."""

    def __init__(self, ttl=CACHE_SECONDS, closed_ttl=None):
        self.ttl = ttl
        self.closed_ttl = closed_ttl
        self._entries = {}
        self._failed = {}
        self._lock = threading.Lock()

    def _ttl_now(self):
        if self.closed_ttl and not is_market_open():
            return self.closed_ttl
        return self.ttl

    def fresh(self, name, now=None):
        now = time.time() if now is None else now
        ttl = self._ttl_now()
        with self._lock:
            entry = self._entries.get(name)
            if entry and now - entry["fetched_at"] < ttl:
                return entry["data"]
            return None

    def last(self, name, max_age=None, now=None):
        """Last good quote, or None when missing or older than max_age seconds."""
        now = time.time() if now is None else now
        with self._lock:
            entry = self._entries.get(name)
            if not entry:
                return None
            if max_age is not None and now - entry["fetched_at"] > max_age:
                return None
            return entry["data"]

    def mark_failed(self, name, now=None):
        with self._lock:
            self._failed[name] = time.time() if now is None else now

    def recently_failed(self, name, window=FAIL_BACKOFF_SECONDS, now=None):
        now = time.time() if now is None else now
        with self._lock:
            return now - self._failed.get(name, -1e12) < window

    def remember(self, name, data, now=None):
        if not data or data.get("status") != "ok":
            return False
        price = data.get("price")
        if price is None or price <= 0:
            return False
        if data.get("signal") not in (None, "buy", "sell", "hold"):
            return False
        with self._lock:
            self._entries[name] = {
                "data": data,
                "fetched_at": time.time() if now is None else now,
            }
            self._failed.pop(name, None)
        return True

    def cached_count(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            names = list(self._entries)
        return sum(1 for name in names if self.fresh(name, now))


_stock_book = QuoteBook(closed_ttl=CLOSED_CACHE_SECONDS)
_index_book = QuoteBook(closed_ttl=CLOSED_CACHE_SECONDS)


def _history_frame(df, symbol, allow_flat=False):
    if df is None or getattr(df, "empty", True):
        return None
    columns = df.columns
    if isinstance(columns, pd.MultiIndex):
        level0 = set(map(str, columns.get_level_values(0)))
        level1 = set(map(str, columns.get_level_values(1)))
        if symbol in level0:
            frame = df[symbol]
        elif symbol in level1:
            frame = df.xs(symbol, axis=1, level=1)
        else:
            return None
    elif allow_flat and "Close" in columns:
        frame = df
    else:
        return None
    if getattr(frame, "empty", True) or "Close" not in getattr(frame, "columns", []):
        return None
    return frame


def _price_fields(frame):
    """Shared close-to-close math. None when the bar is missing or non-positive."""
    try:
        close = pd.to_numeric(frame["Close"], errors="coerce").dropna()
        close = close[close > 0]
        if len(close) < 2:
            return None
        if isinstance(close.index, pd.DatetimeIndex):
            last_bar = pd.Timestamp(close.index[-1])
            if last_bar.tzinfo is not None:
                last_bar = last_bar.tz_convert(IST)
            if (datetime.now(IST).date() - last_bar.date()).days > MAX_BAR_AGE_DAYS:
                return None
        price = round(float(close.iloc[-1]), 2)
        prev = round(float(close.iloc[-2]), 2)
        if price <= 0 or prev <= 0:
            return None
        change_abs = round(price - prev, 2)
        change = round((change_abs / prev) * 100, 2)
        avg_volume = None
        if "Volume" in frame.columns:
            volume = pd.to_numeric(frame["Volume"], errors="coerce").dropna()
            volume = volume[volume > 0]
            if not volume.empty:
                avg_volume = int(round(float(volume.tail(63).mean())))
        return {
            "price": price,
            "prev_close": prev,
            "change": change,
            "change_abs": change_abs,
            "avg_volume_3m": avg_volume,
            "closes": [float(v) for v in close.tolist()],
        }
    except Exception:
        log.exception("could not read price fields")
        return None


def snapshot_from_frame(frame, entry, with_signal=True):
    fields = _price_fields(frame) if frame is not None else None
    if not fields:
        return None
    rsi = calculate_rsi(fields["closes"]) if with_signal else None
    signal = get_signal(rsi, fields["change"]) if with_signal else None
    return {
        "name": entry["name"],
        "symbol": entry["symbol"],
        "sector": entry.get("sector"),
        "kind": entry.get("kind"),
        "status": "ok",
        "price": fields["price"],
        "prev_close": fields["prev_close"],
        "change": fields["change"],
        "change_abs": fields["change_abs"],
        "rsi": rsi,
        "signal": signal,
        "avg_volume_3m": fields["avg_volume_3m"],
        "as_of": now_iso(),
        "stale": False,
    }


def _download(symbols):
    if not symbols:
        return None
    return yf.download(
        list(symbols),
        period="3mo",
        interval="1d",
        group_by="ticker",
        auto_adjust=True,
        threads=True,
        progress=False,
    )


def _fetch_one(entry, with_signal=True):
    try:
        hist = yf.Ticker(entry["symbol"]).history(period="3mo", interval="1d", auto_adjust=True)
    except Exception:
        log.exception("single-symbol fetch failed for %s", entry["symbol"])
        return None
    return snapshot_from_frame(hist, entry, with_signal=with_signal)


def fetch_entries(entries, with_signal=True):
    """One batched download, then a single retry for symbols that came back empty."""
    if not entries:
        return {}
    by_name = {entry["name"]: None for entry in entries}
    try:
        frame = _download([entry["symbol"] for entry in entries])
    except Exception:
        log.exception("batched download failed")
        frame = None
    allow_flat = len(entries) == 1
    for entry in entries:
        snapshot = snapshot_from_frame(
            _history_frame(frame, entry["symbol"], allow_flat=allow_flat),
            entry,
            with_signal=with_signal,
        )
        by_name[entry["name"]] = snapshot

    failed = [entry for entry in entries if by_name[entry["name"]] is None]
    if not failed:
        return by_name

    workers = min(4, len(failed))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_fetch_one, entry, with_signal): entry for entry in failed}
        for future in as_completed(futures):
            entry = futures[future]
            try:
                by_name[entry["name"]] = future.result()
            except Exception:
                log.exception("retry failed for %s", entry["symbol"])
                by_name[entry["name"]] = None
    return by_name


def _publish(data, stale):
    posted = dict(data)
    posted["stale"] = stale
    if posted.get("status") != "ok":
        posted["signal"] = None
        posted["price"] = None
    return posted


def collect_payload(entries, book, force, with_signal, now=None):
    now = time.time() if now is None else now
    if force:
        needed = list(entries)
    else:
        needed = [
            entry for entry in entries
            if book.fresh(entry["name"], now) is None
            and not book.recently_failed(entry["name"], now=now)
        ]
    if needed:
        fetched = fetch_entries(needed, with_signal=with_signal)
        for entry in needed:
            if not book.remember(entry["name"], fetched.get(entry["name"]), now):
                book.mark_failed(entry["name"], now)

    items = {}
    for entry in entries:
        fresh = book.fresh(entry["name"], now)
        if fresh is not None:
            items[entry["name"]] = _publish(fresh, stale=False)
            continue
        last = book.last(entry["name"], max_age=STALE_MAX_SECONDS, now=now)
        if last is not None:
            items[entry["name"]] = _publish(last, stale=True)
            continue
        items[entry["name"]] = unavailable(entry)

    as_of_values = [item["as_of"] for item in items.values() if item.get("status") == "ok" and item.get("as_of")]
    return {
        "as_of": max(as_of_values) if as_of_values else None,
        "market_open": is_market_open(),
        "items": items,
    }


def stocks_payload(force=False):
    with _stock_lock:
        return collect_payload(UNIVERSE, _stock_book, force, with_signal=True)


def indices_payload(force=False):
    with _index_lock:
        return collect_payload(INDICES, _index_book, force, with_signal=False)


def detail_from_frame(frame):
    """52-week range, returns and moving averages from ~1y of daily bars."""
    if frame is None or getattr(frame, "empty", True) or "Close" not in frame.columns:
        return None
    close = pd.to_numeric(frame["Close"], errors="coerce")
    keep = close > 0
    frame, close = frame[keep], close[keep]
    if len(close) < 20:
        return None

    def col(name):
        return pd.to_numeric(frame[name], errors="coerce").dropna() if name in frame.columns else close

    last, hi, lo = float(close.iloc[-1]), float(col("High").max()), float(col("Low").min())

    def back(n):
        return round((last / float(close.iloc[-1 - n]) - 1) * 100, 2) if len(close) > n else None

    ytd = None
    if isinstance(close.index, pd.DatetimeIndex):
        year = close.index[-1].year
        before, this = close[close.index.year < year], close[close.index.year == year]
        base = float(before.iloc[-1]) if len(before) else float(this.iloc[0])
        ytd = round((last / base - 1) * 100, 2)

    def sma(n):
        return round(float(close.tail(n).mean()), 2) if len(close) >= n else None

    volume = pd.to_numeric(frame["Volume"], errors="coerce").dropna() if "Volume" in frame.columns else None
    volume = volume[volume > 0] if volume is not None else None
    return {
        "price": round(last, 2), "high_52w": round(hi, 2), "low_52w": round(lo, 2),
        "from_high_pct": round((last / hi - 1) * 100, 2), "from_low_pct": round((last / lo - 1) * 100, 2),
        "returns": {"1W": back(5), "1M": back(21), "3M": back(63), "6M": back(126),
                    "1Y": round((last / float(close.iloc[0]) - 1) * 100, 2) if len(close) >= 200 else None,
                    "YTD": ytd},
        "sma20": sma(20), "sma50": sma(50), "sma200": sma(200),
        "avg_volume": int(volume.tail(63).mean()) if volume is not None and len(volume) else None,
    }


DETAIL_TTL = 600
_detail_cache = {}
_detail_lock = threading.Lock()


def get_detail(name):
    """Key stats for one tracked name (cached 10 min). None when the name is unknown."""
    entry = find_stock(name)
    if entry is None:
        return None
    with _detail_lock:
        hit = _detail_cache.get(name)
        if hit and time.time() - hit[0] < DETAIL_TTL:
            return hit[1]
    try:
        frame = yf.Ticker(entry["symbol"]).history(period="1y", interval="1d", auto_adjust=True)
    except Exception:
        log.exception("detail fetch failed for %s", entry["symbol"])
        frame = None
    data = detail_from_frame(frame)
    if data is None:
        return {"status": "unavailable", "name": name}
    data.update(status="ok", name=name, symbol=entry["symbol"])
    with _detail_lock:
        _detail_cache[name] = (time.time(), data)
    return data


def refresh_stock(name, force=False):
    """One tracked name. Uses the cache unless force is set. Unknown names return None."""
    entry = find_stock(name)
    if entry is None:
        return None
    with _stock_lock:
        if not force:
            fresh = _stock_book.fresh(entry["name"])
            if fresh is not None:
                return _publish(fresh, stale=False)
        snapshot = _fetch_one(entry, with_signal=True)
        if snapshot is not None and _stock_book.remember(entry["name"], snapshot):
            return _publish(snapshot, stale=False)
        last = _stock_book.last(entry["name"], max_age=STALE_MAX_SECONDS)
        if last is not None:
            return _publish(last, stale=True)
        return unavailable(entry)


def cache_status():
    return {
        "stocks_fresh": _stock_book.cached_count(),
        "indices_fresh": _index_book.cached_count(),
        "ttl_seconds": CACHE_SECONDS,
        "closed_ttl_seconds": CLOSED_CACHE_SECONDS,
    }
