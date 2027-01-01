import base64
import contextlib
import io
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from pcdeal import scanner

REPO_ROOT = Path(__file__).resolve().parents[1]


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
        self.assertIsNone(scanner.to_eur(-10, "EUR"))
        self.assertIsNone(scanner.to_eur(10, "INVALID"))

    def test_model_identification_keeps_gpu_variants_distinct(self):
        self.assertEqual(scanner.norm_model("Used ASUS RTX 4070 Ti Super 16GB"), "RTX 4070 TI SUPER")
        self.assertEqual(scanner.norm_model("GeForce RTX 4070 12GB"), "RTX 4070")
        self.assertNotEqual(
            scanner.norm_model("RTX 4070 Ti"),
            scanner.norm_model("RTX 4070"),
        )
        self.assertEqual(scanner.norm_model("ECC DDR5 64GB 4800MHz"), "ECC DDR5 64GB 4800MHZ")
        self.assertEqual(scanner.norm_model("AMD Ryzen 5 5500"), "RYZEN 5 5500")
        self.assertEqual(scanner.norm_model("Ryzen 5 5600G"), "RYZEN 5 5600G")
        self.assertEqual(scanner.norm_model("Intel Core i5-12400F"), "CORE I5-12400F")
        self.assertEqual(scanner.norm_model("Samsung 990 PRO 2TB SSD"), "SAMSUNG 990 PRO 2TB")
        self.assertNotEqual(
            scanner.norm_model("Samsung 990 PRO 1TB"),
            scanner.norm_model("Samsung 990 PRO 2TB"),
        )
        self.assertEqual(scanner.norm_model("Gaming computer, great deal"), "")

    def test_condition_and_category_classification(self):
        self.assertEqual(scanner._condition("Used RTX 4070, broken fan"), "Damaged")
        self.assertEqual(scanner._condition("Incomplete PC, missing parts"), "Incomplete")
        self.assertEqual(scanner._condition("Brand new Ryzen 5"), "New")
        self.assertEqual(scanner._condition("Pre-owned PC"), "Used")
        self.assertEqual(scanner._condition("For sale, details on request"), "Unknown")
        self.assertEqual(scanner.identify_category("Complete gaming PC with RTX 4070"), "Complete PC")
        self.assertEqual(scanner.identify_category("EPYC server board with ECC"), "Server hardware")
        self.assertEqual(scanner.identify_category("WD Black SN850X NVMe SSD"), "Storage")

    def test_expired_listing_response_is_rejected(self):
        url = "https://www.skelbiu.lt/skelbimai/geforce-rtx-4070-12345678.html"
        with patch.object(scanner.requests, "get", return_value=SimpleNamespace(status_code=410, url=url)):
            self.assertIsNone(scanner.page_details({"url": url}, {}))

    def test_inaccessible_listing_is_retained_for_manual_verification(self):
        url = "https://www.skelbiu.lt/skelbimai/geforce-rtx-4070-12345678.html"
        response = scanner.requests.Response()
        response.status_code = 403
        response.url = url
        with patch.object(scanner.requests, "get", return_value=response):
            item = scanner.page_details({"url": url, "title": "Used RTX 4070"}, {})
        self.assertIsNotNone(item)
        self.assertIn("Page could not be verified", item["availability"])
        self.assertEqual(item["condition"], "Unknown")

    def test_bing_search_filters_links_and_detects_challenge_pages(self):
        html = """
        <ul><li class="b_algo"><h2><a href="https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html">Used RTX 4070</a></h2>
        <div class="b_caption"><p>Price €450.00</p></div></li>
        <li class="b_algo"><h2><a href="https://www.bing.com/ck/a?url=https%3A%2F%2Fskelbiu.lt%2F">Homepage</a></h2></li></ul>
        """
        response = SimpleNamespace(text=html, raise_for_status=lambda: None)
        with patch.object(scanner.requests, "get", return_value=response):
            results = scanner.search_bing("graphics card", {})
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["price"], 450)
        self.assertEqual(results[0]["currency"], "EUR")
        blocked = SimpleNamespace(
            text="<html><title>CAPTCHA verification</title><body>Verify you are human</body></html>",
            raise_for_status=lambda: None,
        )
        with patch.object(scanner.requests, "get", return_value=blocked):
            with self.assertRaisesRegex(RuntimeError, "anti-bot challenge"):
                scanner.search_bing("graphics card", {})

    def test_canonical_duplicate_detection_merges_search_snippets(self):
        items = scanner.deduplicate_items([
            {
                "url": "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html?utm_source=bing",
                "title": "GPU",
                "snippet": "",
            },
            {
                "url": "http://skelbiu.lt/skelbimai/rtx-4070-12345678.html",
                "title": "RTX 4070",
                "snippet": "Used item",
            },
        ])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://skelbiu.lt/skelbimai/rtx-4070-12345678.html")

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

    def test_stale_listings_do_not_support_deal_comparisons(self):
        listings = [
            ("https://www.skelbiu.lt/skelbimai/a-12345678.html", 300, "skelbiu.lt", 10),
            ("https://www.vinted.lt/items/123456789012345", 400, "vinted.lt", 10),
            ("https://www.ss.lv/msg/lv/electronics/computers/parts/a-1234567.html", 500, "ss.lv", 10),
            ("https://www.olx.pl/d/oferta/a-ID123Abc.html", 600, "olx.pl", 120),
        ]
        items = [{
            "url": url, "model": "RTX 4070", "condition": "Used", "price_eur": price,
            "marketplace": market, "age_days": age,
        } for url, price, market, age in listings]
        with patch.object(scanner, "load_benchmarks", return_value={}):
            scanner.verdicts(items, {"max_listing_age_days": 90})
        self.assertEqual([item["verdict"] for item in items], ["NEEDS VERIFICATION"] * 4)

    def test_damaged_and_incomplete_items_are_never_scored_as_deals(self):
        items = [
            {
                "model": "RTX 4070", "condition": "Damaged", "price_eur": 100,
                "url": "https://skelbiu.lt/skelbimai/damaged-12345678.html",
            },
            {
                "model": "RTX 4070", "condition": "Incomplete", "price_eur": 100,
                "url": "https://skelbiu.lt/skelbimai/incomplete-12345679.html",
            },
        ]
        with patch.object(scanner, "load_benchmarks", return_value={("RTX 4070", "Damaged"): 500}):
            scanner.verdicts(items)
        self.assertEqual([item["verdict"] for item in items], ["NEEDS VERIFICATION"] * 2)
        self.assertTrue(all(item.get("comparison_note") for item in items))

    def test_database_price_history_and_change_detection(self):
        url = "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html"
        item = {
            "url": url, "title": "Used RTX 4070", "model": "RTX 4070", "category": "GPU",
            "original_price": 500, "original_currency": "EUR", "price_eur": 500,
            "condition": "Used", "source": "skelbiu.lt", "verdict": "FAIR PRICE",
        }
        scanner.save([item], "2026-01-01T10:00:00+00:00")
        item["original_price"] = 450
        item["price_eur"] = 450
        scanner.save([item], "2026-01-02T10:00:00+00:00")
        self.assertEqual(item["price_history"], [500, 450])
        self.assertEqual(item["price_change_eur"], -50)
        self.assertEqual(item["price_change_direction"], "Down")
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            listings = connection.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
            history = connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
        self.assertEqual(listings, 1)
        self.assertEqual(history, 2)

    def test_database_refuses_non_listing_urls(self):
        with self.assertRaisesRegex(ValueError, "valid direct marketplace URL"):
            scanner.save([{"url": "https://www.bing.com/search?q=rtx"}])
        self.assertFalse(self.db.exists())

    def test_database_migrates_and_merges_legacy_www_urls(self):
        self.db.parent.mkdir(parents=True, exist_ok=True)
        stamp1 = "2026-01-01T10:00:00+00:00"
        stamp2 = "2026-01-02T10:00:00+00:00"
        with contextlib.closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute("""
                CREATE TABLE listings (
                    url TEXT PRIMARY KEY,title TEXT,model TEXT,price REAL,currency TEXT,
                    condition TEXT,source TEXT,snippet TEXT,first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,verdict TEXT
                )
            """)
            connection.execute("""
                CREATE TABLE price_history (
                    id INTEGER PRIMARY KEY,url TEXT NOT NULL,seen_at TEXT NOT NULL,
                    price_eur REAL,currency TEXT,original_price REAL,original_currency TEXT
                )
            """)
            urls = [
                "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html",
                "https://skelbiu.lt/skelbimai/rtx-4070-12345678.html",
            ]
            for index, (url, stamp) in enumerate(zip(urls, (stamp1, stamp2)), 1):
                connection.execute(
                    "INSERT INTO listings(url,title,first_seen,last_seen) VALUES(?,?,?,?)",
                    (url, "RTX 4070", stamp, stamp),
                )
                connection.execute(
                    "INSERT INTO price_history(url,seen_at,price_eur,currency) VALUES(?,?,?,?)",
                    (url, stamp, 500 - index * 10, "EUR"),
                )
        scanner.setup_db()
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            listings = connection.execute("SELECT url,category FROM listings").fetchall()
            history = connection.execute(
                "SELECT COUNT(*) FROM price_history WHERE url=?",
                ("https://skelbiu.lt/skelbimai/rtx-4070-12345678.html",),
            ).fetchone()[0]
        self.assertEqual(listings, [("https://skelbiu.lt/skelbimai/rtx-4070-12345678.html", None)])
        self.assertEqual(history, 2)

    def test_offline_scan_continues_after_partial_search_failure(self):
        urls = [
            "https://www.skelbiu.lt/skelbimai/rtx-4070-12345678.html",
            "https://www.vinted.lt/items/123456789012345",
            "https://www.ss.lv/msg/lv/electronics/computers/parts/rtx-4070-1234567.html",
            "https://www.olx.pl/d/oferta/rtx-4070-ID123Abc.html",
            "https://www.osta.ee/rtx-4070-used-12345678.html",
        ]
        query_count = 0

        def fake_search(query, _config):
            nonlocal query_count
            query_count += 1
            if query["query"] == "osta failure":
                raise OSError("offline test failure")
            if query["query"] == "first":
                return [
                    {"url": urls[0], "title": "Used RTX 4070", "price": 500, "currency": "EUR"},
                    {"url": urls[0].replace("https://www.", "http://").replace(".html", ".html?utm_source=test"),
                     "title": "Duplicate RTX 4070", "snippet": "Used", "price": 500, "currency": "EUR"},
                ]
            marketplace_index = {
                "vinted": 1,
                "ss.lv": 2,
                "olx.pl": 3,
            }.get(query["query"])
            if marketplace_index is not None:
                url = urls[marketplace_index]
                return [{"url": url, "title": "Used RTX 4070", "price": 500, "currency": "EUR"}]
            return []

        def fake_details(item, _config):
            item.update(
                model="RTX 4070", condition="Used", marketplace=item["source"],
                age_days=2, availability="Listing page reachable",
            )
            return item

        with contextlib.redirect_stdout(io.StringIO()):
            items = scanner.run_once(
                config={
                    "search_queries": [
                        {"query": "first", "marketplace": "skelbiu.lt", "country": "Lithuania"},
                        {"query": "vinted", "marketplace": "vinted.lt", "country": "Lithuania"},
                        {"query": "ss.lv", "marketplace": "ss.lv", "country": "Latvia"},
                        {"query": "olx.pl", "marketplace": "olx.pl", "country": "Poland"},
                        {"query": "osta failure", "marketplace": "osta.ee", "country": "Estonia"},
                    ],
                    "simulation": True,
                },
                # The marketplace labels let the dashboard distinguish actual source outcomes.
                search_fn=fake_search,
                detail_fn=fake_details,
                sleep_fn=lambda _: None,
            )
        self.assertEqual(query_count, 5)
        self.assertEqual(len(items), 4)
        contents = self.report.read_text(encoding="utf-8")
        self.assertIn("Search failures<b>1</b>", contents)
        self.assertIn("Total listings<b>4</b>", contents)
        self.assertIn("Duplicates removed<b>1</b>", contents)
        self.assertIn("Marketplace search status", contents)
        self.assertIn("osta.ee", contents)
        self.assertIn("vinted.lt", contents)
        self.assertIn("SIMULATED DATA", contents)
        self.assertIn('href="https://skelbiu.lt/skelbimai/rtx-4070-12345678.html"', contents)
        self.assertEqual(sum(bool(item.get("price_history")) for item in items), 4)
        self.assertEqual({item["verdict"] for item in items}, {"FAIR PRICE"})

    def test_all_search_failures_still_write_a_report(self):
        def unavailable(_query, _config):
            raise OSError("offline")

        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "All 2 configured"):
                scanner.run_once(
                    config={"search_queries": [
                        {"query": "one", "marketplace": "skelbiu.lt"},
                        {"query": "two", "marketplace": "olx.pl"},
                    ]},
                    search_fn=unavailable,
                    sleep_fn=lambda _: None,
                )
        report = self.report.read_text(encoding="utf-8")
        self.assertIn("Search failures<b>2</b>", report)
        self.assertIn("Search blocked/failed", report)

    def test_report_filters_and_real_report_has_no_simulation_banner(self):
        scanner.make_report(
            [{
                "url": "https://www.olx.pl/d/oferta/rtx-4070-ID123Abc.html",
                "title": "Used RTX 4070", "model": "RTX 4070", "category": "GPU",
                "marketplace": "olx.pl", "condition": "Used", "verdict": "NEEDS VERIFICATION",
                "price_eur": 400, "age_days": 3,
            }],
            "2027-01-01T00:00:00+00:00",
            [],
            marketplace_status={"olx.pl": {
                "country": "Poland", "attempted": 1, "succeeded": 0, "failed": 1,
                "candidates": 0, "pages_reachable": 0, "manual_check": 0,
            }},
        )
        report = self.report.read_text(encoding="utf-8")
        self.assertIn('id="marketFilter"', report)
        self.assertIn('id="sortOrder"', report)
        self.assertIn("Search blocked/failed", report)
        self.assertNotIn("SIMULATED DATA", report)

    def test_config_validation_and_cli_help(self):
        with self.assertRaisesRegex(ValueError, "query string"):
            scanner._validate_config({"search_queries": [{"query": ""}]})
        with self.assertRaisesRegex(ValueError, "positive finite"):
            scanner._validate_config({"currencies": {"PLN": float("nan")}})
        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "main.py"), "--help"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PC Deal Scanner 2.0.0", result.stdout)

    def test_windows_launchers_use_project_root_and_local_environment(self):
        for launcher in ("INSTALL.bat", "RUN_SCAN.bat", "WATCH.bat"):
            text = (REPO_ROOT / launcher).read_text(encoding="utf-8")
            with self.subTest(launcher=launcher):
                self.assertIn("%~dp0", text)
                self.assertIn("pause", text.lower())
        self.assertIn(".venv\\Scripts\\python.exe", (REPO_ROOT / "INSTALL.bat").read_text(encoding="utf-8"))
        self.assertIn("if exist", (REPO_ROOT / "RUN_SCAN.bat").read_text(encoding="utf-8").lower())

    def test_watch_continues_after_cycle_failure_until_interrupted(self):
        with patch.object(scanner, "_load_config", return_value={"scan_interval_minutes": 1}), \
                patch.object(scanner, "run_once", side_effect=[OSError("one cycle failed"), KeyboardInterrupt]), \
                patch.object(scanner.time, "sleep", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            scanner.watch()
        self.assertIn("Scan cycle failed: OSError", output.getvalue())
        self.assertIn("Watch stopped", output.getvalue())


if __name__ == "__main__":
    unittest.main()
