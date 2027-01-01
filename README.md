# PC Deal Scanner 3.0.0

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Windows 11](https://img.shields.io/badge/Windows-11-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/423452rrf3e435t/pc-deal-scanner?display_name=tag)](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/latest)

> **Get the stable release:** [Download PC-Deal-Scanner-Windows-v3.0.0.zip](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/download/v3.0.0/PC-Deal-Scanner-Windows-v3.0.0.zip) · [Release notes](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/tag/v3.0.0)

PC Deal Scanner is a local Windows application for discovering PC-hardware listings from marketplaces that permit automated access. It keeps crawl queues and price history in SQLite and generates a searchable offline dashboard. It uses no paid scraping API, cloud service, proxy rotation, CAPTCHA workaround, or login automation.

## Features

- Asynchronous `httpx` crawling with per-site pacing, robots checks, pagination, bounded retries, durable queues, and incremental listing refresh.
- Marketplace-specific adapters that fail closed when access is prohibited or cannot be verified.
- Hardware model recognition, condition-aware comparison, EUR price history, suspicious-price safeguards, and evidence-based deal confidence.
- Local HTML dashboard for new listings, price drops, marketplace status, filters, availability, and historical prices.
- Optional Windows notifications, explicit manual-review handoff, CSV import of user-provided links, and graceful watch-mode stop.
- Windows installation and run scripts; no development tools are required.

## Marketplace access

Only SS.lv is enabled for direct crawling. The other adapters remain disabled; the scanner does not use a search engine to work around marketplace restrictions.

| Marketplace | Country | Status |
|---|---|---|
| [SS.lv](https://www.ss.lv/) | Latvia | **Active, read-only.** Public search and listing pages; robots checks and conservative request pacing apply. |
| [Skelbiu.lt](https://www.skelbiu.lt/) | Lithuania | **Disabled.** Published rules restrict automated scraping without authorization. |
| [Vinted.lt](https://www.vinted.lt/) | Lithuania | **Disabled.** Unauthorized crawling is restricted; no public marketplace-search API was identified. |
| [Osta.ee](https://www.osta.ee/) | Estonia | **Disabled.** Automated-access rules could not be verified. |
| [OLX.pl](https://www.olx.pl/) | Poland | **Disabled.** Public search access is restricted; its partner API requires approval. |

A bounded live SS.lv check returned 60 distinct direct listing URLs across two result pages; one listing detail page was separately verified. These are test observations, not a promise of availability or complete coverage. No live crawling was performed against the four disabled marketplaces. If a site denies access, returns a rate limit, or requires verification, the scanner pauses that source rather than attempting to bypass controls.

## Hardware and deal analysis

Searches cover GPUs (including selected workstation models), Intel Core, Ryzen, EPYC and Xeon CPUs, DDR4/DDR5/ECC RAM, motherboards, NVMe/SATA SSDs, HDDs, power supplies, coolers, cases, complete PCs, workstations, servers and components.

Deal comparisons require the same recognized model, category and condition, with sufficient comparable listings or a configured benchmark. Damaged, incomplete, stale, suspiciously cheap, or unclear listings are not presented as verified bargains. Cross-market comparisons are limited while only one marketplace is enabled. Ratings are screening hints, not valuations or purchase recommendations; verify seller, item condition, delivery, and availability yourself.

## Install on Windows 11

1. Install Python 3.11 or newer and enable **Add Python to PATH**.
2. Download and extract the [Windows ZIP](https://github.com/423452rrf3e435t/pc-deal-scanner/releases/download/v3.0.0/PC-Deal-Scanner-Windows-v3.0.0.zip).
3. Run `INSTALL.bat` once.
4. Run `RUN_SCAN.bat` for one scan or `WATCH.bat` for continuous monitoring. Press **Ctrl+C** to stop watch mode.

The report is written to `output\latest.html`; local listing and price history is kept in `data\listings.sqlite3`. Edit `config.yaml` for watchlists, pacing, and notification settings. The release includes the full README, source, configuration, and offline tests.

## Safety and limitations

The crawler is read-only and respects site access rules. It does not solve CAPTCHAs, automate login, collect seller contact details, rotate proxies, or evade blocks. A manual-review link may be shown when a source requires a human to inspect access; retry is explicit and must be permitted. Marketplace HTML and listing availability can change, and the dashboard is not a guarantee that a listing remains live. Test fixtures are synthetic and are never inserted into a normal scan report.

## License

[MIT](LICENSE)