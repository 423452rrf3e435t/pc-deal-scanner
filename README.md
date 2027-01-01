# PC Deal Scanner 3.0.0

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Windows 11](https://img.shields.io/badge/Windows-11-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Latest public release](https://img.shields.io/github/v/release/423452rrf3e435t/pc-deal-scanner)](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest)

> **Stable release:** download the Windows package from [PC Deal Scanner 3.0.0](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/tag/v3.0.0).

PC Deal Scanner is a local Windows application that discovers PC-hardware listings from marketplace pages that permit automated access, records price history in SQLite, and creates a searchable offline HTML dashboard. It does not use stealth, proxy rotation, CAPTCHA workarounds, login automation, or paid scraping services.

## Highlights

- An asynchronous `httpx` crawler with a persistent SQLite crawl queue, resumable jobs, conditional HTTP caching, bounded retries, per-source schedules, pagination, and incremental listing refresh.
- Dedicated marketplace adapters and per-site status reporting. Only SS.lv is enabled for direct crawling after its public search pages, robots rules, and listing structure were checked.
- Exact-model alias normalization, product manufacturer/category/condition/completeness extraction, EUR and PLN support, price history, duplicate detection, and conservative deal ratings.
- A dark local dashboard with filters for model/text, marketplace, country, category, condition, rating, EUR price and listing age; sorting; confidence and evidence; price history sparklines; availability; and manual-review links.
- SQLite history for price and availability changes; new listings and price reductions are surfaced separately.
- Optional Windows deal notifications with minimum score, price/category/marketplace filters and repeat suppression, disabled by default.
- Human verification challenges pause the source and persist a same-site review link. Open that public page in your regular browser; after confirming access is permitted, opt back in with `marketplaces.ss.lv.confirm_manual_review`. The app does not open an authenticated browser profile, store cookies, solve CAPTCHAs or bypass controls.
- Optional Windows logon startup, `STOP.bat` graceful stop request, and local CSV import for links the user enters by hand. Manual imports are never fetched automatically.
- Synthetic, explicitly labeled HTML parser fixtures and deterministic offline end-to-end tests. Fixtures are never seeded into a normal user database or report.

## Marketplace access status

The adapters fail closed where automated discovery is prohibited, cannot be authorized, or has not had its rules verified. A source shown as supported in this project is not necessarily active for crawling.

| Marketplace | Country | Current scanner status | Basis |
|---|---|---|---|
| [Skelbiu.lt](https://www.skelbiu.lt/) | Lithuania | **Disabled** | Published terms prohibit automated bots, scraping, indexing, and text/data mining without authorization. The scanner does not use Bing as a workaround. See the [site rules](https://www.skelbiu.lt/taisykles.html). |
| [Vinted.lt](https://www.vinted.lt/) | Lithuania | **Disabled** | Vinted terms restrict unauthorized bots, scraping, and crawling; no public marketplace-search API was found. See [Vinted terms](https://www.vinted.com/terms_and_conditions). |
| [SS.lv](https://www.ss.lv/) | Latvia | **Active, read-only** | Direct public search-result and listing pages; each request is checked against [`robots.txt`](https://www.ss.lv/robots.txt), rate-limited, and restricted to the site's own search/listing paths. The public [site rules](https://www.ss.lv/lv/rules/) were reviewed; seller contact/profile details are not collected. |
| [Osta.ee](https://www.osta.ee/) | Estonia | **Disabled** | The robots and terms pages denied access during review, so automated access rules could not be verified. The adapter fails closed. |
| [OLX.pl](https://www.olx.pl/) | Poland | **Disabled** | Robots excludes public `q=` search URLs, general terms could not be verified, and the [Partner API](https://developer.olx.pl/api/doc) requires approval and does not provide public cross-market catalog search. |

The active SS.lv adapter uses ordinary HTTP/HTML because the tested search and listing pages expose the necessary fields without JavaScript rendering. It follows result pagination links, deduplicates canonical listing URLs, parses result prices, and fetches listing details only when new or due for refresh. A 403, 429, robots denial, or anti-bot/access-restriction page pauses that source; the scanner does not try to evade it. A human-review request is retained in SQLite and presented as a link in the dashboard. The user can open it in a normal visible browser, complete any legitimate interaction, and explicitly confirm a permitted retry in configuration; successful public access is checked on the next scan. No Playwright browser or saved login session is included. Temporary network and server errors are retried conservatively. Search engines are not the primary discovery method and are not enabled in the default configuration.

**Bounded live check:** a low-rate real SS.lv `videokarte` crawl returned 30 direct listing URLs from page 1 and 30 from page 2 (60 distinct URLs across the two pages), with one detail page separately verified and no request failures. These are counts from that live check, not guaranteed coverage or a claim that all 60 listings remain available. No live crawling was attempted against the four disabled services.

## Crawler technology decision

This is a Python-first Windows application with one currently authorized public source. A small `asyncio` + `httpx` engine and SQLite queue are a better fit than bringing in a general spider framework and browser runtime:

| Technology | Strengths | Fit here |
|---|---|---|
| [Scrapy](https://docs.scrapy.org/en/latest/) | Mature asynchronous crawling, selectors, pipelines, extensions, and broad ecosystem. | A good choice for a large multi-site spider fleet; heavier than needed for one active adapter and would still need custom SQLite scheduling, per-site policy gates, and application packaging. |
| [Playwright](https://playwright.dev/python/) | Reliable browser automation for pages that genuinely require JavaScript. | Not used: the permitted SS.lv pages tested here are readable as HTML. A full browser per listing would add resource and packaging cost without an extraction benefit. |
| [Crawlee for Python](https://crawlee.dev/python/) | HTTP/browser crawlers, queues, retries, and concurrency controls. | Capable, but its broader browser and anti-blocking features are unnecessary for this local use case. No proxy rotation, stealth, or anti-bot bypass is used. |
| `asyncio` + `httpx` + SQLite | Small async HTTP client, transparent per-domain controls, local durable queue/cache, easy Windows install. | **Selected.** It supports the current static-page adapter and keeps policy enforcement and storage local and explicit. |

If a future marketplace requires JavaScript, the adapter should first be shown to permit that access; only then should a browser be considered for that source.

## Hardware and listing details

Searches cover GPUs (including selected workstation/enterprise models), Intel Core and AMD Ryzen CPUs, EPYC/Xeon/Threadripper, DDR4/DDR5/ECC RAM, motherboards and server boards, NVMe/SATA SSDs, HDDs, PSUs, coolers, cases, complete PCs, servers, and workstations. Configure exact products in `crawl.model_watchlist`; known GPU/CPU/RAM families are expanded into common spelling and board-partner variants.

The active adapter extracts the direct listing URL, visible title, price/currency, recognized model and manufacturer, condition, location and date when exposed, description, image URL, and an indication when delivery is mentioned. Seller names, phone numbers, emails, and profile/contact fields are intentionally not stored. Missing or ambiguous fields stay unknown and require manual review.

## Deal ratings and comparisons

The scanner compares only the same normalized model, hardware category and stated condition. Complete PCs, workstations and servers require an exact system model and are never compared against component prices. It needs at least three other exact-model, same-condition listings spanning two marketplaces, or a condition-specific benchmark from `benchmarks.csv`. Price conversions use the rates in `config.yaml`; review those estimates before relying on them. Incomplete or damaged items, stale listings, unverified availability, suspiciously low prices and unknown facts are flagged instead of being called bargains.

| Rating | Price compared with reference |
|---|---:|
| **SUSPICIOUS** | Below 50% |
| **EXCELLENT DEAL** | 50%–65% |
| **GOOD DEAL** | Above 65%–80% |
| **FAIR PRICE** | Above 80%–110% |
| **OVERPRICED** | Above 110% |
| **NEEDS VERIFICATION** | Insufficient comparables, unclear model/condition/price, stale listing, or incomplete/damaged item |

Because only one marketplace is currently enabled, cross-market comparables will normally be insufficient; results should say **NEEDS VERIFICATION** unless you provide a benchmark. An unusually low price is flagged **SUSPICIOUS**, not automatically treated as a bargain. These ratings are a screening heuristic, not a valuation or purchase recommendation.

## Install and run on Windows 11

1. Install Python 3.11 or newer and enable **Add Python to PATH**.
2. Download `PC-Deal-Scanner-Windows-v3.0.0.zip` from the [v3.0.0 release](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/tag/v3.0.0), then extract it into a writable folder.
3. Double-click `INSTALL.bat`. It creates a project-local `.venv` and installs `requirements.txt`.
4. Edit `config.yaml` if desired, then run `RUN_SCAN.bat` for one scan or `WATCH.bat` for continuous monitoring. Press **Ctrl+C** to stop watch mode.

The launchers change to their own project directory, so they work regardless of the current working directory. `output\latest.html`, `output\scanner.log`, and `data\listings.sqlite3` are created automatically. The application opens the HTML report after a scan when the file exists.

Manual commands:

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py --watch
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Configuration and local data

- `crawl.enabled`: pause or resume the local crawler.
- `crawl.category_queries`: category-specific terms searched on active sources.
- `crawl.model_watchlist`: exact models expanded into common aliases.
- Watchlist terms are queued before broad category terms; newly discovered details are fetched before scheduled refreshes where the per-scan limits permit.
- `crawl.max_search_pages_per_run`, `max_listing_details_per_run`, and `max_pages_per_query`: bound the work per scan while queued pages remain resumable.
- `crawl.listing_refresh_hours`: how often known detail pages are revisited.
- `marketplaces.ss.lv.interval_minutes`, `concurrency`, and `min_interval_seconds`: per-source schedule and conservative request pacing. The other adapters remain disabled in code regardless of config toggles.
- `marketplaces.ss.lv.confirm_manual_review`: remains false by default. Change it only after manually reviewing the source and confirming that continued automated access is permitted.
- `desktop_notifications.enabled`: enable Windows toast notifications for qualifying deals. Notifications are off by default.
- `verification_notifications.enabled`: enable a separate Windows toast when a marketplace pauses for required human review.
- `min_comparables`, `max_listing_age_days`, and `currencies`: comparison thresholds and currency rates.
- `manual_listings_file`: optional local CSV; start from `manual_listings.example.csv`. Entered listing pages are not fetched by the scanner.

SQLite stores listing observations, price history, crawl jobs, conditional-cache validators, and per-source status. Keep `data\listings.sqlite3` to retain local history. Do not share it publicly; it may contain marketplace descriptions and locations. This repository does not ship a user database or scan output.

## Tests and verification

The offline suite uses synthetic, clearly labeled SS.lv-shaped HTML fixtures under `tests\fixtures`. It checks adapter parsing and URL validation, model alias expansion, access-policy fail-closed behavior, database/history, duplicate handling, robots denial, rate-limit stopping, incremental scheduling, interruption recovery, manual-review pause/resume, streaming response limits, notifications, dashboard generation, and deterministic offline/manual-import scans. Run it with the command above. These fixtures are test-only, not real marketplace results.

Live access is environment-dependent. The scanner report records actual request success/failure, listing counts, and each disabled source's reason; a Python import or passing fixture test is not evidence that a marketplace was reached. Do not infer access for the four disabled services from their adapter stubs.

## Known limitations

- Only SS.lv is currently crawled. Other marketplaces require authorization, verified access rules, or an approved public discovery endpoint before activation.
- Human review is an explicit handoff, not browser automation: the dashboard exposes the same-site page link, but the user opens it in their regular browser and confirms any permitted retry. The scanner does not capture authentication state or verify login itself.
- SS.lv categories, labels, result ordering, and HTML may change. The scanner does not promise complete coverage or a price-sorted search if the site does not expose that control.
- A reachable listing page is not proof that an item remains available or that its description is accurate. Confirm condition, included parts, delivery, seller, and payment protections yourself.
- With no current comparables across multiple active marketplaces, ratings depend on user-provided exact-condition benchmarks or remain **NEEDS VERIFICATION**.
- Exchange rates are local estimates and are not updated from a financial service.

## License

MIT. See [LICENSE](LICENSE).
