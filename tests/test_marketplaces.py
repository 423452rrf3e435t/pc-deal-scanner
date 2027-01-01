import asyncio
import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pcdeal import scanner
from pcdeal.crawling import CrawlEngine
from pcdeal.marketplaces.osta import OstaAdapter
from pcdeal.marketplaces.olx_pl import OlxPlAdapter
from pcdeal.marketplaces.query_plan import expand_model_query
from pcdeal.marketplaces.skelbiu import SkelbiuAdapter
from pcdeal.marketplaces.ss_lv import SsLvAdapter
from pcdeal.marketplaces.vinted import VintedAdapter
from pcdeal.notifications import notify_deals


ROOT = Path(__file__).resolve().parents[1]
SEARCH_FIXTURE = (ROOT / "tests" / "fixtures" / "ss_lv_search.html").read_text(encoding="utf-8")
DETAIL_FIXTURE = (ROOT / "tests" / "fixtures" / "ss_lv_detail.html").read_text(encoding="utf-8")


class FixtureResponse:
    def __init__(self, status_code, text="", headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self.encoding = "utf-8"


class MarketplaceAdapterTests(unittest.TestCase):
    def test_ss_listing_and_search_url_validation(self):
        self.assertTrue(SsLvAdapter.is_listing_url(
            "https://www.ss.lv/msg/lv/electronics/computers/pc/lpigp.html"
        ))
        self.assertFalse(SsLvAdapter.is_listing_url("https://www.ss.lv/lv/search-result/?q=rtx"))
        self.assertFalse(SsLvAdapter.is_listing_url("https://www.ss.lv/msg/lv/"))
        self.assertTrue(SsLvAdapter.is_search_url("https://www.ss.lv/lv/search-result/?q=videokarte"))
        self.assertFalse(SsLvAdapter.is_search_url("https://evil.example/lv/search-result/?q=videokarte"))

    def test_ss_search_extracts_direct_urls_prices_deduplicates_and_follows_page_links(self):
        adapter = SsLvAdapter()
        listings, pages = adapter.parse_search(
            SEARCH_FIXTURE,
            "https://www.ss.lv/lv/search-result/?q=videokarte",
        )
        self.assertEqual(len(listings), 1)
        self.assertEqual(listings[0]["url"], "https://ss.lv/msg/lv/electronics/computers/pc/abc123.html")
        self.assertEqual((listings[0]["price"], listings[0]["currency"]), (300, "EUR"))
        self.assertEqual(listings[0]["model"], "RTX 3090")
        self.assertEqual(pages, [2])

    def test_ss_detail_extracts_public_fields_without_seller_contact(self):
        adapter = SsLvAdapter()
        item = adapter.parse_detail(
            DETAIL_FIXTURE,
            {
                "url": "https://ss.lv/msg/lv/electronics/computers/pc/abc123.html",
                "title": "MSI GeForce 3090 24GB",
                "price": 300,
                "currency": "EUR",
            },
        )
        self.assertEqual((item["price"], item["currency"]), (280, "EUR"))
        self.assertEqual(item["model"], "RTX 3090")
        self.assertEqual(item["manufacturer"], "MSI")
        self.assertEqual(item["condition"], "Used")
        self.assertEqual(item["location"], "Testa pilsēta")
        self.assertEqual(item["listing_date"], "2026-06-01")
        self.assertEqual(item["image_url"], "https://i.ss.lv/images/test-fixture.jpg")
        self.assertIn("Delivery mentioned", item["delivery"])
        self.assertNotIn("Fixture only", str(item))

    def test_marketplace_access_policies_fail_closed(self):
        adapters = [
            SkelbiuAdapter(),
            VintedAdapter(),
            OstaAdapter(),
            OlxPlAdapter(),
        ]
        self.assertTrue(all(not adapter.active for adapter in adapters))
        statuses = [adapter.report_status() for adapter in adapters]
        self.assertEqual(len(statuses), 4)
        self.assertTrue(all(status["attempted"] == 0 for status in statuses))
        self.assertIn("terms", statuses[0]["disabled_reason"].lower())
        self.assertIn("terms", statuses[1]["disabled_reason"].lower())
        self.assertIn("fail-closed", statuses[2]["disabled_reason"].lower())
        self.assertIn("approval", statuses[3]["disabled_reason"].lower())

    def test_rtx_3090_watchlist_expands_aliases_and_board_brands(self):
        terms = {term.casefold() for term in expand_model_query("RTX 3090")}
        self.assertTrue({
            "rtx 3090", "geforce 3090", "nvidia 3090", "rtx3090",
            "3090 24gb", "asus rtx 3090", "msi rtx 3090", "gigabyte rtx 3090",
        }.issubset(terms))
        next_gen = {term.casefold() for term in expand_model_query("RTX 5090")}
        self.assertIn("5090 32gb", next_gen)

    def test_fixture_expired_page_signal_is_explicit(self):
        self.assertTrue(SsLvAdapter.is_expired("<div>Sludinājums nav atrasts</div>"))
        self.assertFalse(SsLvAdapter.is_expired(DETAIL_FIXTURE))

    def test_windows_notification_is_optional_and_bounded(self):
        created = []

        class FakeNotification:
            def __init__(self, **values):
                created.append(values)

            def show(self):
                return None

        module = SimpleNamespace(Notification=FakeNotification)
        settings = {"desktop_notifications": {
            "enabled": True, "minimum_verdict": "GOOD DEAL", "max_per_scan": 1,
        }}
        items = [
            {
                "title": "Good listing", "verdict": "GOOD DEAL", "deal_score": 80,
                "price_eur": 100, "marketplace": "ss.lv",
                "url": "https://ss.lv/msg/lv/electronics/computers/pc/good123.html",
            },
            {
                "title": "Excellent listing", "verdict": "EXCELLENT DEAL", "deal_score": 95,
                "price_eur": 90, "marketplace": "ss.lv",
                "url": "https://ss.lv/msg/lv/electronics/computers/pc/best123.html",
            },
        ]
        with tempfile.TemporaryDirectory() as directory, \
                patch("pcdeal.notifications.platform.system", return_value="Windows"), \
                patch.dict(sys.modules, {"winotify": module}):
            self.assertEqual(notify_deals(items, settings, Path(directory) / "notices.sqlite3"), 1)
        self.assertEqual(created[0]["title"], "Excellent listing")

    def test_windows_notification_deduplicates_same_listing_and_rating(self):
        created = []

        class FakeNotification:
            def __init__(self, **values):
                created.append(values)

            def show(self):
                return None

        item = {
            "title": "RTX 3090 price drop",
            "verdict": "EXCELLENT DEAL",
            "deal_score": 95,
            "price_eur": 300,
            "marketplace": "ss.lv",
            "category": "GPU",
            "url": "https://ss.lv/msg/lv/electronics/computers/pc/rtx3090.html",
        }
        settings = {"desktop_notifications": {
            "enabled": True,
            "minimum_verdict": "GOOD DEAL",
            "minimum_deal_score": 80,
            "repeat_after_hours": 72,
        }}
        with tempfile.TemporaryDirectory() as directory, \
                patch("pcdeal.notifications.platform.system", return_value="Windows"), \
                patch.dict(sys.modules, {"winotify": SimpleNamespace(Notification=FakeNotification)}):
            database = Path(directory) / "notices.sqlite3"
            self.assertEqual(notify_deals([item], settings, database), 1)
            self.assertEqual(notify_deals([item], settings, database), 0)
        self.assertEqual(len(created), 1)


class CrawlEngineTests(unittest.TestCase):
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
        scanner.setup_db()
        self.config = {
            "simulation": True,
            "min_comparables": 3,
            "max_listing_age_days": 90,
            "currencies": {"EUR": 1.0, "PLN": 0.232},
            "crawl": {
                "enabled": True,
                "request_timeout_seconds": 5,
                "max_retries": 0,
                "backoff_seconds": 1,
                "max_response_bytes": 1000000,
                "max_search_pages_per_run": 1,
                "max_listing_details_per_run": 1,
                "max_pages_per_query": 2,
                "listing_refresh_hours": 24,
                "model_watchlist": [],
                "category_queries": {"GPU": ["videokarte"]},
            },
            "marketplaces": {
                "ss.lv": {
                    "enabled": True,
                    "interval_minutes": 60,
                    "concurrency": 1,
                    "min_interval_seconds": 0.1,
                    "max_pages_per_query": 2,
                },
            },
        }

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def _fake_client(self, calls, search_status=200):
        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def get(self, url, headers=None, **_kwargs):
                calls.append((url, headers or {}))
                if url == "https://ss.lv/robots.txt":
                    return FixtureResponse(200, "User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"})
                if "/search-result/" in url:
                    if "page2.html" in url:
                        return FixtureResponse(200, "<html><body>No more results</body></html>")
                    if search_status == 304:
                        return FixtureResponse(304, "", {"ETag": '"fixture-v1"'})
                    if search_status != 200:
                        return FixtureResponse(search_status, "")
                    return FixtureResponse(200, SEARCH_FIXTURE, {"Content-Type": "text/html", "ETag": '"fixture-v1"'})
                return FixtureResponse(200, DETAIL_FIXTURE, {"Content-Type": "text/html", "ETag": '"fixture-detail"'})

        return FakeClient

    def test_deterministic_offline_scan_persists_queue_history_and_report(self):
        calls = []
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: self._fake_client(calls)()):
            with contextlib.redirect_stdout(io.StringIO()):
                items = scanner.run_once(self.config)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["model"], "RTX 3090")
        self.assertEqual(items[0]["price_eur"], 280)
        self.assertTrue(items[0]["newly_discovered"])
        self.assertTrue(self.report.is_file())
        report = self.report.read_text(encoding="utf-8")
        self.assertIn("SIMULATED DATA", report)
        self.assertIn("vinted.lt", report)
        self.assertIn("terms restrict unauthorized bots", report)
        self.assertIn("Testa pilsēta", report)
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            listing_count = connection.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
            history_count = connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
            queue = connection.execute(
                "SELECT kind,status FROM crawl_queue ORDER BY kind,status"
            ).fetchall()
        self.assertEqual(listing_count, 1)
        self.assertEqual(history_count, 1)
        self.assertIn(("search", "pending"), queue)
        self.assertIn(("detail", "done"), queue)
        self.assertEqual(sum("/search-result/" in url for url, _ in calls), 1)

    def test_incremental_second_scan_uses_local_dashboard_without_redownloading(self):
        calls = []
        client = self._fake_client(calls)
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: client()):
            with contextlib.redirect_stdout(io.StringIO()):
                scanner.run_once(self.config)
                items = scanner.run_once(self.config)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0]["newly_discovered"])
        self.assertEqual(sum(url.endswith("/lv/search-result/?q=videokarte") for url, _ in calls), 1)
        self.assertEqual(sum("page2.html" in url for url, _ in calls), 1)
        self.assertEqual(sum("/msg/" in url for url, _ in calls), 1)
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            history_count = connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
        self.assertEqual(history_count, 1)

    def test_pagination_fetches_newly_queued_pages_within_run_limit(self):
        calls = []

        class PagedClient(self._fake_client(calls)):
            async def get(self, url, headers=None, **kwargs):
                calls.append((url, headers or {}))
                if url == "https://ss.lv/robots.txt":
                    return FixtureResponse(200, "User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"})
                if "/page2.html" in url:
                    return FixtureResponse(
                        200,
                        SEARCH_FIXTURE.replace("abc123", "def456"),
                        {"Content-Type": "text/html"},
                    )
                if "/search-result/" in url:
                    return FixtureResponse(200, SEARCH_FIXTURE, {"Content-Type": "text/html"})
                return FixtureResponse(200, DETAIL_FIXTURE)

        config = dict(self.config)
        config["crawl"] = dict(
            self.config["crawl"],
            max_search_pages_per_run=2,
            max_listing_details_per_run=0,
        )
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: PagedClient()):
            outcome = asyncio.run(CrawlEngine(config, self.db).run())
        self.assertEqual(outcome.marketplace_status["ss.lv"]["succeeded"], 2)
        self.assertEqual(outcome.marketplace_status["ss.lv"]["candidates"], 2)
        self.assertEqual(len({item["url"] for item in outcome.items}), 2)
        self.assertEqual(sum("/search-result/" in url for url, _ in calls), 2)

    def test_rate_limit_stops_further_site_requests_without_retry(self):
        calls = []
        client = self._fake_client(calls, search_status=429)
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: client()):
            outcome = asyncio.run(CrawlEngine(self.config, self.db).run())
        status = outcome.marketplace_status["ss.lv"]
        self.assertEqual(status["status"], "blocked")
        self.assertEqual(status["failed"], 1)
        self.assertEqual(sum("/search-result/" in url for url, _ in calls), 1)
        self.assertEqual(sum("/msg/" in url for url, _ in calls), 0)
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            cooldown = connection.execute(
                "SELECT cooldown_until FROM source_state WHERE source='ss.lv'"
            ).fetchone()[0]
        self.assertTrue(cooldown)
        calls.clear()
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: client()):
            paused = asyncio.run(CrawlEngine(self.config, self.db).run())
        self.assertEqual(paused.marketplace_status["ss.lv"]["status"], "rate_limited")
        self.assertEqual(calls, [])

    def test_robots_disallow_prevents_search_request(self):
        calls = []

        class BlockedRobotsClient(self._fake_client(calls)):
            async def get(self, url, headers=None, **kwargs):
                calls.append((url, headers or {}))
                if url == "https://ss.lv/robots.txt":
                    return FixtureResponse(200, "User-agent: *\nDisallow: /lv/search-result/\n", {"Content-Type": "text/plain"})
                return FixtureResponse(200, SEARCH_FIXTURE)

        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: BlockedRobotsClient()):
            outcome = asyncio.run(CrawlEngine(self.config, self.db).run())
        self.assertEqual(outcome.marketplace_status["ss.lv"]["status"], "robots_disallowed")
        self.assertEqual(sum("/search-result/" in url for url, _ in calls), 0)

    def test_same_host_robots_redirect_is_followed_safely(self):
        calls = []

        class RedirectRobotsClient(self._fake_client(calls)):
            async def get(self, url, headers=None, **kwargs):
                calls.append((url, headers or {}))
                if url == "https://ss.lv/robots.txt":
                    return FixtureResponse(301, "", {
                        "Location": "https://www.ss.lv/robots.txt",
                    })
                if url == "https://www.ss.lv/robots.txt":
                    return FixtureResponse(200, "User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"})
                if "/search-result/" in url:
                    return FixtureResponse(200, SEARCH_FIXTURE)
                return FixtureResponse(200, DETAIL_FIXTURE)

        config = dict(self.config)
        config["crawl"] = dict(self.config["crawl"], max_listing_details_per_run=0)
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: RedirectRobotsClient()):
            outcome = asyncio.run(CrawlEngine(config, self.db).run())
        self.assertEqual(outcome.marketplace_status["ss.lv"]["status"], "active")
        self.assertIn("https://www.ss.lv/robots.txt", [url for url, _ in calls])
        self.assertEqual(outcome.marketplace_status["ss.lv"]["candidates"], 1)

    def test_temporary_server_failure_is_reported_without_aborting_scan(self):
        calls = []
        client = self._fake_client(calls, search_status=500)
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: client()):
            outcome = asyncio.run(CrawlEngine(self.config, self.db).run())
        self.assertEqual(outcome.marketplace_status["ss.lv"]["failed"], 1)
        self.assertEqual(outcome.items, [])
        self.assertTrue(any("HTTP 500" in error for error in outcome.errors))

    def test_manual_verification_pauses_until_configured_confirmation(self):
        calls = []

        class ChallengeClient(self._fake_client(calls)):
            async def get(self, url, headers=None, **kwargs):
                calls.append((url, headers or {}))
                if url == "https://ss.lv/robots.txt":
                    return FixtureResponse(200, "User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"})
                if "/search-result/" in url:
                    return FixtureResponse(
                        200,
                        "<html><title>CAPTCHA verification</title><body>Verify you are human</body></html>",
                    )
                return FixtureResponse(200, DETAIL_FIXTURE)

        config = dict(self.config)
        config["marketplaces"] = {"ss.lv": dict(self.config["marketplaces"]["ss.lv"])}
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: ChallengeClient()):
            first = asyncio.run(CrawlEngine(config, self.db).run())
        self.assertEqual(first.marketplace_status["ss.lv"]["status"], "manual_attention")
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            job_status = connection.execute(
                "SELECT status FROM crawl_queue WHERE source='ss.lv' AND kind='search'"
            ).fetchone()[0]
            source_status, review_url = connection.execute(
                "SELECT status,review_url FROM source_state WHERE source='ss.lv'"
            ).fetchone()
        self.assertEqual((job_status, source_status), ("paused", "manual_attention"))
        self.assertIn("https://www.ss.lv/lv/search-result/", review_url)
        scanner.make_report(
            first.items,
            "2027-01-01T00:00:00+00:00",
            first.errors,
            marketplace_status=first.marketplace_status,
        )
        self.assertIn("Open public page for manual review", self.report.read_text(encoding="utf-8"))

        calls.clear()
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: ChallengeClient()):
            paused = asyncio.run(CrawlEngine(config, self.db).run())
        self.assertEqual(paused.marketplace_status["ss.lv"]["status"], "manual_attention")
        self.assertFalse(any("/search-result/" in url for url, _ in calls))

        config["marketplaces"]["ss.lv"]["confirm_manual_review"] = True
        calls.clear()
        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: ChallengeClient()):
            resumed = asyncio.run(CrawlEngine(config, self.db).run())
        self.assertEqual(resumed.marketplace_status["ss.lv"]["status"], "manual_attention")
        self.assertTrue(any("/search-result/" in url for url, _ in calls))

    def test_expired_previously_saved_listing_updates_availability_history(self):
        url = "https://ss.lv/msg/lv/electronics/computers/pc/abc123.html"
        scanner.save([{
            "url": url,
            "title": "Used MSI GeForce RTX 3090",
            "model": "RTX 3090",
            "category": "GPU",
            "price": 300,
            "currency": "EUR",
            "price_eur": 300,
            "condition": "Used",
            "source": "ss.lv",
            "marketplace": "ss.lv",
            "availability": "Listing page reachable",
            "detail_checked_at": "2000-01-01T00:00:00+00:00",
        }])
        calls = []

        class ExpiredClient(self._fake_client(calls)):
            async def get(self, requested_url, headers=None, **kwargs):
                calls.append((requested_url, headers or {}))
                if requested_url == "https://ss.lv/robots.txt":
                    return FixtureResponse(200, "User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"})
                if "/search-result/" in requested_url:
                    return FixtureResponse(200, SEARCH_FIXTURE, {"Content-Type": "text/html"})
                return FixtureResponse(410, "")

        with patch("pcdeal.crawling.httpx.AsyncClient", side_effect=lambda **_kwargs: ExpiredClient()):
            outcome = asyncio.run(CrawlEngine(self.config, self.db).run())
        self.assertEqual(outcome.marketplace_status["ss.lv"]["unavailable"], 1)
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            availability = connection.execute(
                "SELECT availability FROM listings WHERE url=?", (url,)
            ).fetchone()[0]
            event = connection.execute(
                "SELECT event_type,new_value FROM listing_events WHERE url=? ORDER BY id DESC LIMIT 1",
                (url,),
            ).fetchone()
        self.assertEqual(availability, "Unavailable: HTTP 410")
        self.assertEqual(event, ("availability_changed", "Unavailable: HTTP 410"))

    def test_manual_entries_are_excluded_from_periodic_detail_queue(self):
        url = "https://ss.lv/msg/lv/electronics/computers/pc/manual123.html"
        scanner.save([{
            "url": url,
            "title": "Manually entered RTX 3090",
            "model": "RTX 3090",
            "category": "GPU",
            "condition": "Used",
            "price_eur": 300,
            "source": "ss.lv",
            "manual_entry": True,
            "availability": "User-provided link; not fetched by the scanner.",
        }])
        engine = CrawlEngine(self.config, self.db)
        adapter = SsLvAdapter()
        engine._enqueue_due_database_details(adapter, 24)
        engine.candidates[url] = {"url": url}
        engine._enqueue_due_details(adapter, 24)
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            detail_jobs = connection.execute(
                "SELECT COUNT(*) FROM crawl_queue WHERE kind='detail' AND url=?", (url,)
            ).fetchone()[0]
        self.assertEqual(detail_jobs, 0)

    def test_streaming_http_response_size_limit_stops_body_read(self):
        engine = CrawlEngine(self.config, self.db)
        engine.max_body_bytes = 5

        class StreamingResponse:
            status_code = 200
            headers = {"Content-Type": "text/html"}
            encoding = "utf-8"

            async def aiter_bytes(self):
                yield b"123456"

        class StreamContext:
            async def __aenter__(self):
                return StreamingResponse()

            async def __aexit__(self, *_args):
                return None

        class StreamingClient:
            def stream(self, *_args, **_kwargs):
                return StreamContext()

        engine.client = StreamingClient()
        response, body, error = asyncio.run(engine._request_body("https://ss.lv/page", {}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body, "")
        self.assertEqual(error, "response exceeded configured size limit")

    def test_interrupted_queue_jobs_are_recovered_on_database_startup(self):
        with contextlib.closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute(
                """INSERT INTO crawl_queue(
                    source,kind,url,status,attempts,next_attempt_at,queued_at,updated_at
                ) VALUES('ss.lv','search','https://ss.lv/lv/search-result/?q=x',
                         'in_progress',1,'2026-01-01T00:00:00+00:00',
                         '2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')"""
            )
        scanner.setup_db()
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            status = connection.execute(
                "SELECT status FROM crawl_queue WHERE source='ss.lv'"
            ).fetchone()[0]
        self.assertEqual(status, "pending")


if __name__ == "__main__":
    unittest.main()
