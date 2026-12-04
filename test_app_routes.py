import unittest

import market_data
from market_data import QuoteBook, snapshot_from_frame
from test_market_data import _bars

import app as app_module


def fake_fetch_factory(calls):
    def fake_fetch(entries, with_signal=True):
        calls.append([e["name"] for e in entries])
        return {
            e["name"]: snapshot_from_frame(_bars([100 + i for i in range(20)]), e, with_signal)
            for e in entries
        }
    return fake_fetch


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()
        market_data._stock_book = QuoteBook(ttl=30)
        market_data._index_book = QuoteBook(ttl=30)
        app_module._last_force.clear()
        self.calls = []
        self._original = market_data.fetch_entries
        market_data.fetch_entries = fake_fetch_factory(self.calls)

    def tearDown(self):
        market_data.fetch_entries = self._original

    def test_health_does_not_hit_yahoo(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "ok")
        self.assertEqual(self.calls, [])

    def test_universe_lists_every_name_once(self):
        names = [item["name"] for item in self.client.get("/api/universe").get_json()["stocks"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("Tata Steel", names)

    def test_stocks_returns_ok_items_and_caches(self):
        data = self.client.get("/api/stocks").get_json()
        self.assertTrue(all(item["status"] == "ok" for item in data["items"].values()))
        self.client.get("/api/stocks")
        self.assertEqual(len(self.calls), 1)

    def test_force_is_rate_limited(self):
        self.client.get("/api/stocks")
        self.client.get("/api/stocks?force=1")
        self.client.get("/api/stocks?force=1")
        self.assertEqual(len(self.calls), 2)  # first load + one forced refresh

    def test_unknown_quote_is_404(self):
        self.assertEqual(self.client.get("/api/quote/Nope").status_code, 404)

    def test_unknown_detail_is_404(self):
        self.assertEqual(self.client.get("/api/detail/Nope").status_code, 404)

    def test_known_quote_is_ok(self):
        original = market_data._fetch_one
        market_data._fetch_one = lambda entry, with_signal=True: snapshot_from_frame(
            _bars([100 + i for i in range(20)]), entry, with_signal
        )
        try:
            res = self.client.get("/api/quote/TCS")
        finally:
            market_data._fetch_one = original
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
