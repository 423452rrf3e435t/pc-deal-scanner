# PC Deal Scanner 2.0.0

**A local Windows dashboard for finding and cautiously evaluating PC hardware listings across the Baltic states and Poland.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release 2.0.0](https://img.shields.io/badge/release-v2.0.0-brightgreen)](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/tag/v2.0.0)

[**Download PC-Deal-Scanner-Windows-v2.0.0.zip**](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/download/v2.0.0/PC-Deal-Scanner-Windows-v2.0.0.zip) · [All releases](https://github.com/423452rrf3e435t/pc-deal-scanner/releases)

PC Deal Scanner searches public Bing results for marketplace listings, keeps only recognized direct listing URLs, extracts listing details when accessible, and creates a local HTML report with EUR-normalized prices and SQLite price history. It does not bypass login pages, CAPTCHAs, or marketplace access controls.

## What’s new in 2.0.0

- Fixed database initialization and added schema migration for existing local data.
- Added canonical URL deduplication and retained first-seen and last-seen listing history.
- Detects price increases, drops, and unchanged prices between scans.
- Reports Bing query success/failure and candidate/page status per configured marketplace.
- Classifies listings as **New**, **Used**, **Damaged**, **Incomplete**, or **Unknown**; damaged or incomplete products require manual verification.
- Expands GPU, CPU, RAM, motherboard, and storage model recognition; model matching stays conservative when details are unclear.
- Adds interactive dashboard search, category/marketplace/condition/rating filters, sortable prices and ratings, and a scan summary.
- Uses a local Python virtual environment from the Windows installer.

## Supported marketplaces

| Marketplace | Country | How it is searched |
|---|---|---|
| [Skelbiu.lt](https://www.skelbiu.lt/) | Lithuania | Public Bing result queries |
| [Vinted.lt](https://www.vinted.lt/) | Lithuania | Public Bing result queries |
| [SS.lv](https://www.ss.lv/) | Latvia | Public Bing result queries |
| [Osta.ee](https://www.osta.ee/) | Estonia | Public Bing result queries |
| [OLX.pl](https://www.olx.pl/) | Poland | Public Bing result queries |

The configured search order prioritizes Lithuania, followed by Latvia, Estonia, and Poland. The report distinguishes successful Bing requests from failed/blocked searches and notes when no direct candidates were recognized. A successful search request is **not** proof that a marketplace listing page was accessible.

## Hardware coverage

Searches cover new and used:

- NVIDIA GeForce/RTX and AMD Radeon graphics cards, including selected workstation GPUs.
- Intel Core and AMD Ryzen processors, plus selected EPYC/Xeon server CPUs.
- DDR4, DDR5, and ECC memory.
- Motherboards and server boards.
- NVMe/SATA SSDs and HDDs.
- Power supplies, coolers, and cases.
- Complete gaming PCs, servers, workstations, and enterprise components.

Search terms and recognizable model families are configurable and are not an exhaustive catalog. Items without a clear, specific model are shown for manual verification rather than compared as if equivalent.

## Deal ratings

Prices with a recognized currency are converted to EUR using rates from `config.yaml`. Comparisons use only a recognized model and the same stated condition (**New** with **New**, or **Used** with **Used**). Damaged/incomplete/unknown-condition items are not rated as bargains.

| Rating | Price relative to reference |
|---|---:|
| **SUSPICIOUS** | Below 50% |
| **EXCELLENT DEAL** | 50%–65% |
| **GOOD DEAL** | Above 65%–80% |
| **FAIR PRICE** | Above 80%–110% |
| **OVERPRICED** | Above 110% |
| **NEEDS VERIFICATION** | Unclear model/condition/price, stale listing, or insufficient comparison evidence |

The reference is a condition-specific benchmark you provide, or a median from at least three *other* exact-model listings spanning at least two marketplaces. This is a screening heuristic, not a valuation or recommendation. Unusually low prices are marked suspicious; verify the item and seller yourself.

## Install on Windows

1. Download the [2.0.0 Windows ZIP](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/download/v2.0.0/PC-Deal-Scanner-Windows-v2.0.0.zip) and extract it to a folder, for example `C:\PC-Deal-Scanner`.
2. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/). Enable **Add Python to PATH**.
3. Double-click `INSTALL.bat`. It creates a project-local `.venv` and installs the listed dependencies.
4. Start a single scan with `RUN_SCAN.bat`. The dashboard is written to `output\latest.html`.
5. Start continuous monitoring with `WATCH.bat`; press **Ctrl+C** in its console to stop.

The launchers locate the project from their own file path, so the current working directory can be elsewhere. Output and data folders are created automatically. PowerShell users can run `.\.venv\Scripts\python.exe main.py` or add `--watch`.

## Dashboard and history

The dark local dashboard reports the scan time, unique listings, removed duplicates, good/excellent deal count, price changes, failed search requests, and per-marketplace search status. Filter listings by text, marketplace, hardware category, condition, or rating; sort by rating, price, or listing age. Listing links are clickable only when their URLs pass the supported direct-listing checks.

SQLite data is local to the project:

- `data\listings.sqlite3`: current listing records and observations.
- `output\latest.html`: most recent dashboard.
- `output\scanner.log`: scan and error log.

Each later scan records an observation and compares it with the most recent known EUR price for that URL. Do not delete the database if you want to retain history.

## Configuration and benchmarks

Edit `config.yaml` in a text editor:

- `search_queries`: each entry has a `marketplace`, `country`, and Bing `query`.
- `scan_interval_minutes`: watch-mode interval.
- `max_results_per_query` and `request_timeout_seconds`: bounded search settings.
- `listing_delay_seconds` and `query_delay_seconds`: request pacing.
- `min_comparables` and `max_listing_age_days`: comparison safeguards.
- `currencies`: EUR-per-unit conversion rates. Review PLN/USD values for your own use before comparing.

Add reviewed references to `benchmarks.csv` using the exact recognized model key and condition:

```csv
model,currency,reference_price,condition
RTX 4070,EUR,450,Used
```

Only `New` and `Used` benchmarks are used. Do not add credentials or private information; no API key is required.

## Troubleshooting and limitations

- A scan can return zero candidates because Bing does not index the listings or its markup has changed.
- CAPTCHA, anti-bot responses, HTTP errors, or marketplace access restrictions are reported; the scanner does not circumvent them.
- A listing page that is inaccessible is retained only when the direct URL is valid and is marked for manual checking.
- A listing URL pattern can become outdated. A recognized direct URL is not proof that the item remains available.
- Search snippets and marketplace descriptions may be incomplete or misleading. Confirm exact model, included parts, condition, seller, shipping, and payment protections.
- Exchange rates are user-configurable estimates and are not refreshed from a financial service.

## Tests

From the extracted folder, run the deterministic offline suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Test fixtures run in temporary directories and are marked as simulated; they are not inserted into a normal user report.

## License and contributions

Released under the [MIT License](LICENSE). Contributions are welcome via focused pull requests. Please include tests for behavior changes and never commit `.venv`, local databases, credentials, or real sellers’ private information.
