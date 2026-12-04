import unittest
from datetime import datetime

import pandas as pd

from market_data import (
    INDICES,
    UNIVERSE,
    QuoteBook,
    _history_frame,
    _price_fields,
    calculate_rsi,
    collect_payload,
    get_signal,
    is_market_open,
    safe_http_url,
    snapshot_from_frame,
    unavailable,
)
from market_data import IST
import market_data


def _bars(closes, volumes=None):
    volumes = volumes or [1000 + i for i in range(len(closes))]
    return pd.DataFrame({"Close": closes, "Volume": volumes})


class SignalTests(unittest.TestCase):
    def test_missing_inputs_do_not_invent_hold(self):
        self.assertIsNone(get_signal(None, 1))
        self.assertIsNone(get_signal(40, None))

    def test_thresholds(self):
        self.assertEqual(get_signal(30, 0.2), "buy")
        self.assertEqual(get_signal(80, -3), "hold")
        self.assertEqual(get_signal(40, -2), "sell")
        self.assertEqual(get_signal(60, 2), "buy")
        self.assertEqual(get_signal(60, -2), "sell")
        self.assertEqual(get_signal(55, 0.2), "hold")

    def test_rsi_needs_fifteen_closes(self):
        self.assertIsNone(calculate_rsi([1, 2, 3]))
        rising = list(range(1, 20))
        self.assertEqual(calculate_rsi(rising), 100)


class SessionTests(unittest.TestCase):
    def test_weekday_window(self):
        open_at = IST.localize(datetime(2026, 12, 3, 10, 0))
        before = IST.localize(datetime(2026, 12, 3, 9, 14))
        at_close = IST.localize(datetime(2026, 12, 3, 15, 30))
        saturday = IST.localize(datetime(2026, 12, 5, 11, 0))
        self.assertTrue(is_market_open(open_at))
        self.assertFalse(is_market_open(before))
        self.assertFalse(is_market_open(at_close))
        self.assertFalse(is_market_open(saturday))


class QuoteTests(unittest.TestCase):
    def test_universe_is_the_only_list_and_symbols_resolve_names(self):
        names = [item["name"] for item in UNIVERSE]
        self.assertEqual(len(names), len(set(names)))
        by_name = {item["name"]: item for item in UNIVERSE}
        self.assertEqual(by_name["Tata Steel"]["sector"], "Metals")
        self.assertEqual(by_name["Wipro"]["symbol"], "WIPRO.NS")
        self.assertEqual(by_name["Zensar Tech"]["symbol"], "ZENSARTECH.NS")
        self.assertNotIn("ZENSAR.NS", [item["symbol"] for item in UNIVERSE])
        self.assertEqual([item["name"] for item in INDICES], ["NIFTY 50", "SENSEX", "NIFTY IT", "BANKNIFTY"])

    def test_zero_and_empty_bars_are_not_quotes(self):
        entry = UNIVERSE[0]
        self.assertIsNone(_price_fields(_bars([0, 0, 0])))
        self.assertIsNone(snapshot_from_frame(_bars([10]), entry))
        self.assertIsNone(snapshot_from_frame(pd.DataFrame(), entry))
        failed = unavailable(entry)
        self.assertEqual(failed["status"], "unavailable")
        self.assertIsNone(failed["signal"])
        self.assertIsNone(failed["price"])

    def test_snapshot_uses_last_two_closes_and_three_month_volume(self):
        entry = {"name": "TCS", "symbol": "TCS.NS", "sector": "IT", "kind": "stock"}
        closes = [100 + i for i in range(20)]
        snap = snapshot_from_frame(_bars(closes, volumes=[10] * 20), entry)
        self.assertEqual(snap["status"], "ok")
        self.assertEqual(snap["price"], 119)
        self.assertEqual(snap["prev_close"], 118)
        self.assertEqual(snap["avg_volume_3m"], 10)
        self.assertIn(snap["signal"], ("buy", "sell", "hold"))

    def test_multiindex_extracts_one_symbol(self):
        columns = pd.MultiIndex.from_product([["TCS.NS", "INFY.NS"], ["Close", "Volume"]])
        frame = pd.DataFrame([[100, 5, 200, 8], [110, 5, 0, 8]], columns=columns)
        extracted = _history_frame(frame, "TCS.NS")
        fields = _price_fields(extracted)
        self.assertEqual(fields["price"], 110)
        self.assertIsNone(_history_frame(frame, "MISSING.NS"))

    def test_book_never_stores_failures_and_serves_last_good(self):
        book = QuoteBook(ttl=30)
        entry = {"name": "Infosys", "symbol": "INFY.NS", "sector": "IT", "kind": "stock"}
        good = {
            "name": "Infosys", "symbol": "INFY.NS", "sector": "IT", "kind": "stock",
            "status": "ok", "price": 100, "prev_close": 90, "change": 11.11, "change_abs": 10,
            "rsi": 40, "signal": "hold", "avg_volume_3m": 5, "as_of": "2026-12-03T10:00:00+05:30",
            "stale": False,
        }
        self.assertFalse(book.remember("Infosys", unavailable(entry), now=0))
        self.assertTrue(book.remember("Infosys", good, now=0))

        calls = []

        def fetch(entries, with_signal=True):
            calls.append([item["name"] for item in entries])
            return {item["name"]: None for item in entries}

        import market_data
        previous = market_data.fetch_entries
        market_data.fetch_entries = fetch
        try:
            fresh = collect_payload([entry], book, force=False, with_signal=True, now=10)
            self.assertEqual(calls, [])
            self.assertEqual(fresh["items"]["Infosys"]["status"], "ok")
            self.assertFalse(fresh["items"]["Infosys"]["stale"])

            stale = collect_payload([entry], book, force=False, with_signal=True, now=10 + 31)
            self.assertEqual(stale["items"]["Infosys"]["price"], 100)
            self.assertTrue(stale["items"]["Infosys"]["stale"])
            self.assertIsNotNone(stale["items"]["Infosys"]["signal"])
            self.assertEqual(book.last("Infosys")["price"], 100)
            self.assertEqual(calls, [["Infosys"]])
        finally:
            market_data.fetch_entries = previous


class FreshnessTests(unittest.TestCase):
    def _dated(self, days_ago_last):
        end = pd.Timestamp(datetime.now(IST).date()) - pd.Timedelta(days=days_ago_last)
        index = pd.date_range(end=end, periods=20, freq="D")
        return pd.DataFrame({"Close": [100 + i for i in range(20)], "Volume": [10] * 20}, index=index)

    def test_recent_bar_is_a_quote(self):
        self.assertIsNotNone(_price_fields(self._dated(0)))
        self.assertIsNotNone(_price_fields(self._dated(3)))

    def test_old_bar_is_not_a_quote(self):
        self.assertIsNone(_price_fields(self._dated(30)))


class BookPolicyTests(unittest.TestCase):
    ENTRY = {"name": "Infosys", "symbol": "INFY.NS", "sector": "IT", "kind": "stock"}

    def _good(self):
        return {
            "name": "Infosys", "symbol": "INFY.NS", "sector": "IT", "kind": "stock",
            "status": "ok", "price": 100, "prev_close": 90, "change": 11.11, "change_abs": 10,
            "rsi": 40, "signal": "hold", "avg_volume_3m": 5, "as_of": "2026-12-03T10:00:00+05:30",
            "stale": False,
        }

    def _patch_fetch(self, fn):
        previous = market_data.fetch_entries
        market_data.fetch_entries = fn
        self.addCleanup(setattr, market_data, "fetch_entries", previous)

    def test_stale_quote_expires(self):
        book = QuoteBook(ttl=30)
        book.remember("Infosys", self._good(), now=0)
        self._patch_fetch(lambda entries, with_signal=True: {e["name"]: None for e in entries})
        late = market_data.STALE_MAX_SECONDS + 100
        result = collect_payload([self.ENTRY], book, force=False, with_signal=True, now=late)
        self.assertEqual(result["items"]["Infosys"]["status"], "unavailable")
        self.assertIsNone(result["items"]["Infosys"]["signal"])

    def test_failing_ticker_is_not_refetched_every_request(self):
        book = QuoteBook(ttl=30)
        calls = []

        def fetch(entries, with_signal=True):
            calls.append(1)
            return {e["name"]: None for e in entries}

        self._patch_fetch(fetch)
        collect_payload([self.ENTRY], book, force=False, with_signal=True, now=100)
        collect_payload([self.ENTRY], book, force=False, with_signal=True, now=110)
        self.assertEqual(len(calls), 1)
        collect_payload([self.ENTRY], book, force=False, with_signal=True, now=100 + market_data.FAIL_BACKOFF_SECONDS + 1)
        self.assertEqual(len(calls), 2)

    def test_success_clears_failure_mark(self):
        book = QuoteBook(ttl=30)
        book.mark_failed("Infosys", now=0)
        self.assertTrue(book.recently_failed("Infosys", now=5))
        book.remember("Infosys", self._good(), now=6)
        self.assertFalse(book.recently_failed("Infosys", now=7))

    def test_closed_market_uses_longer_ttl(self):
        book = QuoteBook(ttl=30, closed_ttl=600)
        book.remember("Infosys", self._good(), now=0)
        original = market_data.is_market_open
        market_data.is_market_open = lambda now=None: False
        try:
            self.assertIsNotNone(book.fresh("Infosys", now=300))
        finally:
            market_data.is_market_open = original
        market_data.is_market_open = lambda now=None: True
        try:
            self.assertIsNone(book.fresh("Infosys", now=300))
        finally:
            market_data.is_market_open = original

    def test_refresh_stock_uses_cache_unless_forced(self):
        market_data._stock_book = QuoteBook(ttl=30)
        calls = []
        original = market_data._fetch_one

        def fake_fetch(entry, with_signal=True):
            calls.append(entry["name"])
            return snapshot_from_frame(_bars([100 + i for i in range(20)]), entry, with_signal)

        market_data._fetch_one = fake_fetch
        try:
            first = market_data.refresh_stock("TCS")
            second = market_data.refresh_stock("TCS")
            forced = market_data.refresh_stock("TCS", force=True)
        finally:
            market_data._fetch_one = original
        self.assertEqual(first["status"], "ok")
        self.assertEqual(second["status"], "ok")
        self.assertEqual(forced["status"], "ok")
        self.assertEqual(calls, ["TCS", "TCS"])
        self.assertIsNone(market_data.refresh_stock("Not A Stock"))


class MarketsTests(unittest.TestCase):
    def test_extra_markets_present_with_currency(self):
        markets = {item["market"] for item in UNIVERSE}
        self.assertTrue({"India", "US", "Crypto", "Forex", "Commodities"} <= markets)
        self.assertTrue(all(item.get("currency") for item in UNIVERSE))
        names = [item["name"] for item in UNIVERSE]
        self.assertEqual(len(names), len(set(names)))


class TataMotorsTests(unittest.TestCase):
    def test_demerger_symbols(self):
        symbols = {item["name"]: item["symbol"] for item in UNIVERSE}
        self.assertEqual(symbols["Tata Motors"], "TMPV.NS")
        self.assertEqual(symbols["Tata Motors CV"], "TMCV.NS")
        self.assertNotIn("TATAMOTORS.NS", symbols.values())


class DetailTests(unittest.TestCase):
    def test_detail_stats(self):
        end = pd.Timestamp(datetime.now(IST).date())
        index = pd.date_range(end=end, periods=260, freq="B")
        frame = pd.DataFrame({"Close": [100 + i for i in range(260)], "High": [101 + i for i in range(260)],
                              "Low": [99 + i for i in range(260)], "Volume": [50] * 260}, index=index)
        d = market_data.detail_from_frame(frame)
        self.assertEqual(d["high_52w"], 360)
        self.assertEqual(d["low_52w"], 99)
        self.assertEqual(d["price"], 359)
        self.assertIsNotNone(d["sma200"])
        self.assertIsNotNone(d["returns"]["1Y"])
        self.assertIsNotNone(d["returns"]["YTD"])
        self.assertEqual(d["avg_volume"], 50)
        self.assertIsNone(market_data.detail_from_frame(_bars([1, 2, 3])))
        self.assertIsNone(market_data.detail_from_frame(None))


class UrlTests(unittest.TestCase):
    def test_links(self):
        self.assertEqual(safe_http_url("https://news.example/a"), "https://news.example/a")
        self.assertEqual(safe_http_url(" http://news.example/a "), "http://news.example/a")
        self.assertIsNone(safe_http_url("javascript:alert(1)"))
        self.assertIsNone(safe_http_url("data:text/html,hi"))
        self.assertIsNone(safe_http_url("/relative"))
        self.assertIsNone(safe_http_url(None))


if __name__ == "__main__":
    unittest.main()
