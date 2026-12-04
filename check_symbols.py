"""Run: python check_symbols.py
Lists which Yahoo symbols in the app return data, so broken tickers are easy to spot."""
import yfinance as yf

from market_data import INDICES, UNIVERSE

bad = 0
for item in UNIVERSE + INDICES:
    try:
        close = yf.Ticker(item["symbol"]).history(period="5d", interval="1d")["Close"].dropna()
        good = len(close) > 0 and float(close.iloc[-1]) > 0
    except Exception:
        good = False
    bad += 0 if good else 1
    print(("OK   " if good else "FAIL ") + item["symbol"].ljust(16) + item["name"])
print(f"\n{bad} symbol(s) failed" if bad else "\nAll symbols returned data")
