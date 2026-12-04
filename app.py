from flask import Flask, jsonify, render_template, request
from flask_cors import CORS
import yfinance as yf
from datetime import datetime
from email.utils import parsedate_to_datetime
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from urllib.parse import quote_plus
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from market_data import (
    UNIVERSE,
    cache_status,
    find_stock,
    get_signal,
    calculate_rsi,
    indices_payload,
    is_market_open,
    now_iso,
    get_detail,
    refresh_stock,
    safe_http_url,
    stocks_payload,
)

app = Flask(__name__)
CORS(app)

NEWS_TTL = 60
NEWS_CACHE = {"data": None, "expires_at": 0}
_news_lock = threading.Lock()


def _no_store(payload, status=200):
    response = jsonify(payload)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response


FORCE_MIN_INTERVAL = 15  # seconds between forced refreshes per endpoint
_last_force = {}
_force_lock = threading.Lock()


def _wants_force():
    """True for ?force=1, but at most once per FORCE_MIN_INTERVAL per endpoint.

    Without this limit anyone could bypass the cache and hammer Yahoo.
    """
    if request.args.get("force", "").lower() not in ("1", "true", "yes"):
        return False
    now = time.time()
    with _force_lock:
        if now - _last_force.get(request.path, 0) < FORCE_MIN_INTERVAL:
            return False
        _last_force[request.path] = now
    return True


@app.route("/")
def index():
    return render_template("index.html", universe=UNIVERSE)


@app.route("/health")
def health():
    return _no_store({
        "status": "ok",
        "service": "MarketPulse IN",
        "time": now_iso(),
        "market_open": is_market_open(),
        "cache": cache_status(),
    })


@app.route("/api/universe")
def get_universe():
    return _no_store({"stocks": UNIVERSE})


@app.route("/api/indices")
def get_indices():
    return _no_store(indices_payload(force=_wants_force()))


@app.route("/api/stocks")
def get_stocks():
    return _no_store(stocks_payload(force=_wants_force()))


@app.route("/api/quote/<path:stock_name>")
def get_quote(stock_name):
    item = refresh_stock(stock_name, force=_wants_force())
    if item is None:
        return _no_store({"error": "Stock not found"}, 404)
    return _no_store(item)


@app.route("/api/detail/<path:stock_name>")
def get_detail_route(stock_name):
    data = get_detail(stock_name)
    if data is None:
        return _no_store({"error": "Stock not found"}, 404)
    return _no_store(data)


CHART_TTL = {"1m": 10, "5m": 20, "15m": 30, "1h": 60}
_chart_cache = {}


@app.route("/api/chart/<path:stock_name>")
def get_chart(stock_name):
    """Chart data with a short server cache so live polling cannot hammer Yahoo."""
    period = request.args.get("period", "1D")
    key, ttl = (stock_name, period), CHART_TTL.get(period, 120)
    hit = _chart_cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return _no_store(hit[1])
    response = _chart_uncached(stock_name)
    if response.status_code == 200:
        _chart_cache[key] = (time.time(), response.get_json())
    return response


def _chart_uncached(stock_name):
    """Return OHLC chart data for a stock."""
    period = request.args.get("period", "1D")
    pmap = {"1m": ("1d", "1m"), "5m": ("5d", "5m"), "15m": ("1mo", "15m"), "1h": ("3mo", "1h"),
            "1D": ("1y", "1d"), "1W": ("5y", "1wk"), "1M": ("1mo", "1d"), "3M": ("3mo", "1d"),
            "6M": ("6mo", "1d"), "1Y": ("1y", "1d"), "5Y": ("5y", "1wk")}
    yf_period, yf_interval = pmap.get(period, ("1y", "1d"))

    entry = find_stock(stock_name)
    if not entry:
        return _no_store({"error": "Stock not found"}, 404)

    try:
        ticker = yf.Ticker(entry["symbol"])
        hist = ticker.history(period=yf_period, interval=yf_interval, auto_adjust=True)
        if hist.empty:
            return _no_store({"error": "No chart data available", "status": "unavailable"}, 404)
        labels = [str(t.strftime("%H:%M") if yf_interval in ("1m", "5m", "15m", "1h") else t.strftime("%d %b"))
                  for t in hist.index]
        opens = [round(float(v), 2) for v in hist["Open"].tolist()]
        closes = [round(float(v), 2) for v in hist["Close"].tolist()]
        highs = [round(float(v), 2) for v in hist["High"].tolist()]
        lows = [round(float(v), 2) for v in hist["Low"].tolist()]
        if not closes or closes[-1] <= 0:
            return _no_store({"error": "No chart data available", "status": "unavailable"}, 404)
        candles = [
            {
                "x": int(t.timestamp() * 1000),
                "o": opens[i],
                "h": highs[i],
                "l": lows[i],
                "c": closes[i],
                "v": float(hist["Volume"].iloc[i]) if "Volume" in hist.columns and hist["Volume"].iloc[i] == hist["Volume"].iloc[i] else 0,
            }
            for i, t in enumerate(hist.index)
        ]

        recent = closes[-20:] if len(closes) >= 20 else closes
        hi = max(recent)
        lo = min(recent)
        r1 = round(hi, 2)
        r2 = round(hi + (hi - lo) * 0.236, 2)
        s1 = round(lo, 2)
        s2 = round(lo - (hi - lo) * 0.236, 2)

        ema = closes[-1]
        k = 2 / (20 + 1)
        for close in closes[-20:]:
            ema = close * k + ema * (1 - k)

        rsi = calculate_rsi(closes)
        chg_pct = round(((closes[-1] - closes[0]) / closes[0]) * 100, 2) if closes[0] else None

        return _no_store({
            "status": "ok",
            "labels": labels,
            "candles": candles,
            "opens": opens,
            "closes": closes,
            "highs": highs,
            "lows": lows,
            "s1": s1, "s2": s2, "r1": r1, "r2": r2,
            "rsi": rsi,
            "ema": round(ema, 2),
            "signal": get_signal(rsi, chg_pct),
        })
    except Exception:
        app.logger.exception("chart failed for %s", stock_name)
        return _no_store({"error": "No chart data available", "status": "unavailable"}, 500)


def _news_time(value):
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    if isinstance(value, str) and value:
        try:
            return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except Exception:
            return 0
    return 0


def fetch_rss_items(url, stock, limit=6):
    """Fetch a small RSS feed without adding another dependency."""
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=12) as response:
        root = ET.fromstring(response.read())

    items = []
    for item in root.findall("./channel/item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = safe_http_url(item.findtext("link") or "")
        publisher = (item.findtext("source") or item.findtext("author") or "Market news").strip()
        published = item.findtext("pubDate") or ""
        published_ts = 0
        if published:
            try:
                published_ts = int(parsedate_to_datetime(published).timestamp())
            except Exception:
                published_ts = 0
        if title:
            items.append({
                "title": title,
                "publisher": publisher,
                "link": link,
                "time": published_ts,
                "stock": stock,
            })
    return items


NEWS_NAMES = [
    "TCS", "Infosys", "Adani Power", "Reliance", "SBI", "HDFC Bank", "ICICI Bank",
    "GoldBeES", "SilverBeES", "NiftyBeES", "Motilal Nasdaq 100 ETF",
]
NEWS_BUDGET_SECONDS = 20


def _news_for_name(name):
    """News items for one tracked name: Yahoo first, then RSS fallbacks."""
    entry = find_stock(name)
    if not entry:
        return []
    symbol = entry["symbol"]
    items = []

    try:
        ticker = yf.Ticker(symbol)
        for item in (ticker.news or [])[:3]:
            content = item.get("content", item)
            if not isinstance(content, dict):
                content = item
            title = (content.get("title") or item.get("title") or "").strip()
            provider = content.get("provider", {})
            click_url = content.get("clickThroughUrl", {})
            raw_link = click_url.get("url") if isinstance(click_url, dict) else ""
            raw_link = raw_link or item.get("link") or ""
            publish_time = content.get("pubDate") or item.get("providerPublishTime", 0)
            if title:
                items.append({
                    "title": title,
                    "publisher": (provider.get("displayName") if isinstance(provider, dict) else None)
                    or item.get("publisher")
                    or "Yahoo Finance",
                    "link": safe_http_url(raw_link),
                    "time": _news_time(publish_time),
                    "stock": name,
                })
    except Exception:
        app.logger.info("news lookup failed for %s", symbol)

    if len(items) >= 2:
        return items

    rss_urls = [
        f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(symbol)}&region=IN&lang=en-IN",
        f"https://news.google.com/rss/search?q={quote_plus(name + ' stock NSE India')}&hl=en-IN&gl=IN&ceid=IN:en",
    ]
    for url in rss_urls:
        try:
            items.extend(fetch_rss_items(url, name))
        except Exception:
            app.logger.info("rss fallback failed for %s", name)
        if len(items) >= 2:
            break
    return items


def _collect_news():
    """Fetch all names in parallel, within a fixed time budget."""
    results = {}
    pool = ThreadPoolExecutor(max_workers=6)
    futures = {pool.submit(_news_for_name, name): name for name in NEWS_NAMES}
    try:
        for future in as_completed(futures, timeout=NEWS_BUDGET_SECONDS):
            try:
                results[futures[future]] = future.result()
            except Exception:
                app.logger.info("news worker failed for %s", futures[future])
    except FuturesTimeout:
        app.logger.warning("news fetch hit the %ss budget; using partial results", NEWS_BUDGET_SECONDS)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    all_news, seen = [], set()
    for name in NEWS_NAMES:
        for item in results.get(name, []):
            key = item["title"].lower()
            if key not in seen:
                seen.add(key)
                all_news.append(item)

    if not all_news:
        try:
            all_news.extend(fetch_rss_items(
                "https://news.google.com/rss/search?q=NSE%20BSE%20Indian%20stock%20market&hl=en-IN&gl=IN&ceid=IN:en",
                "Market",
                limit=15,
            ))
        except Exception:
            app.logger.info("market rss fallback failed")

    all_news.sort(key=lambda x: x["time"] or 0, reverse=True)
    return all_news[:15]


def news_payload(force=False):
    """Cached news. While one request refreshes, others get the old copy."""
    cached = NEWS_CACHE["data"]
    if cached is not None and time.time() < NEWS_CACHE["expires_at"] and not force:
        return cached

    got_lock = _news_lock.acquire(blocking=cached is None)
    if not got_lock:
        return cached
    try:
        cached = NEWS_CACHE["data"]
        if cached is not None and time.time() < NEWS_CACHE["expires_at"] and not force:
            return cached
        items = _collect_news()
        if not items:
            if cached:
                return cached
            return {
                "as_of": now_iso(),
                "market_open": is_market_open(),
                "status": "unavailable",
                "items": [],
            }
        payload = {
            "as_of": now_iso(),
            "market_open": is_market_open(),
            "status": "ok",
            "items": items,
        }
        NEWS_CACHE["data"] = payload
        NEWS_CACHE["expires_at"] = time.time() + NEWS_TTL
        return payload
    finally:
        _news_lock.release()


@app.route("/api/news")
def get_news():
    return _no_store(news_payload(force=_wants_force()))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes")
    print(f"\nMarketPulse IN - starting locally on http://127.0.0.1:{port}\n")
    app.run(host="127.0.0.1", debug=debug, port=port)
