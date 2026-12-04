# MarketPulse IN
https://marketpulse-in.onrender.com

A TradingView-inspired market dashboard for Indian and global markets. Track NSE stocks and ETFs, US stocks, crypto, forex and commodities, with candlestick charts, technical indicators, 52-week stats, a watchlist, a portfolio and price alerts.

Built with **Flask** and **yfinance**. No database and no frontend build step.

> **Disclaimer:** This project is for learning and information only. It is not investment advice, and it cannot place trades. Yahoo Finance data is unofficial and may be delayed or incomplete.

<!-- Add screenshots to a docs/ folder and link them here, for example:
![Dashboard](docs/dashboard.png)
![Chart](docs/chart.png)
-->

## Features

**Markets**
- India stocks and ETFs, US stocks, crypto, forex pairs and commodities
- Live index ticker: Nifty 50, Sensex, Nifty IT, Bank Nifty
- Top gainers and top losers for the selected market
- Search, sector chips, signal filter, sorting and CSV export
- Presets: Oversold (RSI < 35), Overbought (RSI > 70), Big movers (±2%), Buy signals

**Charts (click any row)**
- Candlestick or line chart with volume bars, drawn on canvas
- Timeframes: 1m, 5m, 15m, 1h, 1D, 1W, with auto-refresh for intraday charts
- SMA 20/50 overlay, RSI (14) and MACD (12, 26, 9) panels
- Crosshair with exact open, high, low, close and volume, plus a last-price line

**Stock details**
- 52-week low-to-high range and distance from each end
- Returns: 1W, 1M, 3M, 6M, 1Y and year-to-date
- 20, 50 and 200-day moving averages and average volume

**Your tools**
- Watchlist (saved in your browser)
- Portfolio with profit and loss, totals per currency
- Price alerts with browser notifications (work while the page is open)
- News feed with simple keyword-based sentiment tags
- Dark and light themes, responsive layout, keyboard shortcuts (`/` search, `t` theme)

**Reliability**
- A failed quote is shown as "Data unavailable", never as a fake ₹0.00, and never gets a signal
- All symbols are fetched in one batched Yahoo download, with a single retry for failures
- Server-side caching protects Yahoo from repeated requests

## Tech stack

| Layer | Tools |
|---|---|
| Backend | Python, Flask, flask-cors, gunicorn |
| Data | yfinance (Yahoo Finance), Yahoo and Google News RSS |
| Frontend | Vanilla JavaScript, HTML canvas, CSS |
| Tests | unittest |

## Project structure

```
app.py                 Flask routes and news
market_data.py         Symbols, fetching, caching, signals, 52-week stats
templates/index.html   Page shell
static/css/style.css   Styles and animations
static/js/app.js       UI, charts and indicators
test_market_data.py    Data layer tests
test_app_routes.py     API route tests
check_symbols.py       Checks which Yahoo symbols return data
Procfile               gunicorn start command for hosting
```

## Run locally

Requires Python 3.10 or newer.

**Windows (PowerShell)**
```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

**macOS / Linux**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open http://127.0.0.1:5000/. The first load can take 10-20 seconds while the app downloads data for all symbols.

## Run the tests

```powershell
.\.venv\Scripts\python -m unittest -v
```

The tests need no network. Yahoo calls are replaced with fakes. A logged `KeyError: 'Close'` during the tests is expected: one test deliberately feeds in bad data.

To check which symbols currently return data from Yahoo:

```powershell
.\.venv\Scripts\python check_symbols.py
```

## API

| Endpoint | Description |
|---|---|
| `GET /health` | Quick health check, does not call Yahoo |
| `GET /api/universe` | List of tracked symbols with market, sector and currency |
| `GET /api/stocks` | Quotes, RSI and signals for every symbol |
| `GET /api/indices` | Index quotes |
| `GET /api/quote/<name>` | One symbol |
| `GET /api/chart/<name>?period=5m` | OHLCV candles. Periods: `1m`, `5m`, `15m`, `1h`, `1D`, `1W` |
| `GET /api/detail/<name>` | 52-week range, returns, moving averages, average volume |
| `GET /api/news` | Market news |

Add `?force=1` to bypass the cache. Forced refreshes are limited to one per 15 seconds per endpoint.

## How the data is handled

- Quotes are cached for 45 seconds while the Indian market is open and 10 minutes while it is closed.
- A ticker that fails is not retried for 30 seconds.
- If a refresh fails, the last good price is shown marked as stale for up to 2 days, then the symbol becomes unavailable.
- Chart and key-stat responses are cached briefly on the server.
- Volume in the table is the 3-month average daily volume.
- "Market open" means weekdays 09:15-15:30 IST. Exchange holidays are not in a calendar yet.

## Deploy

The `Procfile` starts the app with gunicorn using one worker and four threads, so the in-memory cache is shared and the page stays responsive during a slow Yahoo call.

On Render: create a Web Service from this repo, set the build command to `pip install -r requirements.txt`, and leave the start command empty.

Free hosting plans usually sleep when idle. A free uptime monitor pinging `/health` every 5 minutes helps keep the app awake.

## Known limitations

- Yahoo Finance is an unofficial source. It can rate-limit, change or delay data.
- 1-minute data is only available for about the last week.
- Signals are a simple RSI and momentum rule, not a trading strategy.
- Alerts and the watchlist live in your browser only, and alerts fire only while the page is open.
- There is no database, login or order placement.
- Symbols change over time. For example, Tata Motors became `TMPV` after its 2025 demerger, and the commercial arm lists as `TMCV`.

## Roadmap

- Compare multiple stocks on one chart
- 52-week high and low columns in the main table
- Market heatmap
- Drawing tools on the chart
- Exchange holiday calendar
- Saved watchlists and alerts with optional MongoDB Atlas storage

## Author

Built by [Your Name](https://github.com/YOUR-USERNAME). Feedback and pull requests are welcome.

## License

Add a license before sharing widely. [MIT](https://choosealicense.com/licenses/mit/) is a common choice for projects like this.
