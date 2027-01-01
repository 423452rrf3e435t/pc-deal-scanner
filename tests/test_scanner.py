import base64
import contextlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from pcdeal import scanner


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "data" / "listings.sqlite3"
        self.report = self.root / "output" / "latest.html"
        self.patches = [
            patch.object(scanner, "ROOT", self.root),
            patch.object(scanner, "DB", self.db),
            patch.object(scanner, "OUT", self.report),
            patch.object(scanner, "LOG", self.root / "output" / "scanner.log"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_setup_db_creates_parent_and_tables(self):
        scanner.setup_db()
        self.assertTrue(self.db.is_file())
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            tables = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertTrue({"listings", "price_history"}.issubset(tables))

    def test_empty_scan_creates_output_without_preexisting_directories(self):
        with contextlib.redirect_stdout(io.StringIO()):
            result = scanner.run_once(config={"search_queries": []}, sleep_fn=lambda _: None)
        self.assertEqual(result, [])
        self.assertTrue(self.report.is_file())
        contents = self.report.read_text(encoding="utf-8")
        self.assertIn("Total listings", contents)
        self.assertIn("No verified direct listings", contents)
        self.assertIn("Search failures", contents)

    def test_bing_redirect_decodes_destination(self):
        destination = "https://www.skelbiu.lt/skelbimai/geforce-rtx-4070-12345678.html"
        token = base64.urlsafe_b64encode(destination.encode()).decode().rstrip("=")
        redirect = "https://www.bing.com/ck/a?" + urlencode({"u": "a1" + token})
        self.assertEqual(scanner.unwrap_bing_url(redirect), destination)
        self.assertTrue(scanner.is_item_url(scanner.unwrap_bing_url(redirect)))

    def test_direct_listing_url_validation(self):
        allowed = [
            "https://www.skelbiu.lt/skelbimai/rtx-4070-ti-12345678.html",
            "https://www.vinted.lt/items/123456789012345-graphics-card",
            "https://www.ss.lv/msg/lv/electronics/computers/parts/rtx-4070-1234567.html",
            "https://www.olx.pl/d/oferta/geforce-rtx-4070-ID123Abc.html",
            "https://www.osta.ee/rtx-4070-used-12345678.html",
        ]
        rejected = [
            "https://www.bing.com/ck/a?u=https://www.skelbiu.lt/",
            "https://skelbiu.lt/",
            "https://www.skelbiu.lt/skelbimai/",
            "https://www.skelbiu.lt/search?q=rtx",
            "https://evil-skelbiu.lt/skelbimai/rtx-4070-12345678.html",
            "https://www.olx.pl/d/oferta/",
        ]
        for url in allowed:
            with self.subTest(url=url):
                self.assertTrue(scanner.is_item_url(url))
        for url in rejected:
            with self.subTest(url=url):
                self.assertFalse(scanner.is_item_url(url))

    def test_price_extraction_and_pln_conversion(self):
        self.assertEqual(scanner.parse_price("Cena 1 299,99 zł"), (1299.99, "PLN"))
        self.assertEqual(scanner.parse_price("€ 1.299,99"), (1299.99, "EUR"))
        self.assertEqual(scanner.to_eur(1299.99, "PLN"), 301.6)

    def test_model_identification_keeps_gpu_variants_distinct(self):
        self.assertEqual(scanner.norm_model("Used ASUS RTX 4070 Ti Super 16GB"), "RTX 4070 TI SUPER")
        self.assertEqual(scanner.norm_model("GeForce RTX 4070 12GB"), "RTX 4070")
        self.assertNotEqual(
            scanner.norm_model("RTX 4070 Ti"),
            scanner.norm_model("RTX 4070"),
        )
        self.assertEqual(scanner.norm_model("ECC DDR5 64GB 4800MHz"), "ECC DDR5 64GB 4800MHZ")
        self.assertEqual(scanner.norm_model("AMD Ryzen 5 5500"), "RYZEN 5 5500")
        self.assertEqual(scanner.norm_model("Intel Core i5-12400F"), "CORE I5-12400F")
        self.assertEqual(scanner.norm_model("Gaming computer, great deal"), "")

    def test_expired_listing_response_is_rejected(self):
        url = "https://www.skelbiu.lt/skelbimai/geforce-rtx-4070-12345678.html"
        with patch.object(scanner.requests, "get", return_value=SimpleNamespace(status_code=410, url=url)):
            self.assertIsNone(scanner.page_details({"url": url}, {}))

    def test_deal_scoring_uses_exact_model_condition_and_benchmark(self):
        items = []
        for amount, url in [
            (600, "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html"),
            (700, "https://www.vinted.lt/items/123456789012345"),
            (1000, "https://www.ss.lv/msg/lv/electronics/computers/parts/rtx-4070-1234567.html"),
            (1300, "https://www.olx.pl/d/oferta/rtx-4070-ID123Abc.html"),
            (400, "https://www.osta.ee/rtx-4070-used-12345678.html"),
        ]:
            items.append({
                "url": url, "model": "RTX 4070", "condition": "Used",
                "price_eur": amount, "marketplace": "test", "age_days": 1,
            })
        with patch.object(scanner, "load_benchmarks", return_value={("RTX 4070", "Used"): 1000}):
            scanner.verdicts(items)
        self.assertEqual(
            [item["verdict"] for item in items],
            ["EXCELLENT DEAL", "GOOD DEAL", "FAIR PRICE", "OVERPRICED", "SUSPICIOUS"],
        )

    def test_one_cheaper_listing_is_not_enough_comparison(self):
        items = [
            {"url": "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html",
             "model": "RTX 4070", "condition": "Used", "price_eur": 300, "marketplace": "skelbiu.lt"},
            {"url": "https://www.olx.pl/d/oferta/rtx-4070-ID123Abc.html",
             "model": "RTX 4070", "condition": "Used", "price_eur": 700, "marketplace": "olx.pl"},
        ]
        with patch.object(scanner, "load_benchmarks", return_value={}):
            scanner.verdicts(items)
        self.assertEqual([item["verdict"] for item in items], ["NEEDS VERIFICATION"] * 2)

    def test_offline_scan_continues_after_partial_search_failure(self):
        urls = [
            "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html",
            "https://www.vinted.lt/items/123456789012345",
            "https://www.ss.lv/msg/lv/electronics/computers/parts/rtx-4070-1234567.html",
            "https://www.olx.pl/d/oferta/rtx-4070-ID123Abc.html",
        ]
        query_count = 0

        def fake_search(query, _config):
            nonlocal query_count
            query_count += 1
            if query == "failing query":
                raise OSError("offline test failure")
            return [{"url": url, "title": "Used RTX 4070", "price": 500, "currency": "EUR"}
                    for url in urls[:2]] if query == "first" else [
                        {"url": url, "title": "Used RTX 4070", "price": 500, "currency": "EUR"}
                        for url in urls[2:]
                    ]

        def fake_details(item, _config):
            item.update(model="RTX 4070", condition="Used", marketplace=item["source"], age_days=2)
            return item

        with contextlib.redirect_stdout(io.StringIO()):
            items = scanner.run_once(
                config={"search_queries": ["first", "failing query", "third"], "simulation": True},
                search_fn=fake_search,
                detail_fn=fake_details,
                sleep_fn=lambda _: None,
            )
        self.assertEqual(query_count, 3)
        self.assertEqual(len(items), 4)
        contents = self.report.read_text(encoding="utf-8")
        self.assertIn("Search failures<b>1</b>", contents)
        self.assertIn("Total listings<b>4</b>", contents)
        self.assertIn("SIMULATED DATA", contents)
        self.assertIn('href="https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html"', contents)
        self.assertEqual(sum(bool(item.get("price_history")) for item in items), 4)


if __name__ == "__main__":
    unittest.main()
